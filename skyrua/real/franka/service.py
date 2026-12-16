"""The service: one owner of the robot and its cameras, answering the part of URAI's HTTP interface that
:class:`skyrua.real.client.Client` uses (a motion is a draft, a preview, an execution).

A plan belongs to the latest picture of the planning camera and to the joints it started from; executing checks
them again and runs a plan once, soon after it was made.  Without ``allow_motion`` it plans and reads, and nothing can
reach the driver's acting calls.

Stop (``cancel``) waits for nothing: it ends the motion that runs, throws away the plan that was made, and is counted in
``cancel_epoch``, so that a plan asked for before it, or an execution that arrives after it, is refused.
"""

from __future__ import annotations

import base64
import io
import threading
import time
import uuid
from dataclasses import dataclass

import numpy as np

from ...geometry import homogeneous
from ..frames import rotation_rpy, rpy_of
from .planner import JOINT_SPEED_RAD_S, Refusal, goal_of, plan_joints, plan_line

ARM = "arm"
#: The robot's modes in which it takes motions (franky's RobotMode); the others need somebody at the robot
READY_MODES = ("Idle", "Move")
#: What a finished goto may be off by; the host's Move.ok compares with these
POSE_TOLERANCE = {"position_mm": 5.0, "orientation_deg": 2.0}
#: The arm must still be this close to where a plan starts (rad)
START_TOLERANCE_RAD = 0.03
#: The arm counts as having moved since a picture beyond this (rad)
MOVED_RAD = 0.002
#: A plan is executed within this time (s), or made again
PLAN_TTL_S = 30.0
#: The page's pictures are no older than this (s)
PICTURE_AGE_S = 0.3


class Conflict(Exception):
    """A request that cannot be done now or as asked: HTTP 409 with the reason."""


class Forbidden(Exception):
    """A request a read-only service does not do: HTTP 403."""


@dataclass
class Plan:
    id: str
    actions: list
    start_q: np.ndarray
    planning_only: bool
    made: float


def encode_array(array: np.ndarray) -> dict:
    stream = io.BytesIO()
    np.save(stream, array, allow_pickle=False)
    return {"encoding": "npy-base64", "data": base64.b64encode(stream.getvalue()).decode("ascii")}


class FrankaService:
    def __init__(self, rig, driver, cameras: dict, *, allow_motion: bool = False):
        self.rig, self.driver, self.cameras = rig, driver, cameras
        self.arm = rig.arm()
        self.joint_speed = np.minimum(JOINT_SPEED_RAD_S, driver.joint_speed_rad_s)
        self.allow_motion = allow_motion
        self.lock = threading.RLock()  # held while a picture is taken or a motion planned
        #: held for moments only: how often Stop was pressed, the plan that may run, and what runs
        self.acting = threading.RLock()
        self.cancel_epoch = 0
        self.stopped = threading.Event()  # of the motion that runs: it is to end
        self.followed = 0.0  # when its client last asked how it goes
        self.thread: threading.Thread | None = None
        self.observation_id: str | None = None
        self.observation_q: np.ndarray | None = None
        self.draft: dict | None = None
        self.revision = 0
        self.plan: Plan | None = None
        self.execution = {"id": None, "state": "idle", "execution_time_s": 0.0, "error": None, "last_error": None}
        self.still_since = time.monotonic()  # when the last motion ended

    # -- reading ---------------------------------------------------------------------------------
    def arm_state(self, q: np.ndarray, health: dict) -> dict:
        tcp, mode = self.arm.tcp(q), health["robot_mode"]
        state = {"xyz": tcp[:3, 3].tolist(), "rpy_deg": rpy_of(tcp[:3, :3]), "joints_deg": np.degrees(q).tolist(),
                 "gripper_mm": self.driver.gripper_width_m() * 1000.0, "feedback_age_s": 0.0, "mode": mode,
                 "enabled": not health["has_errors"] and (mode in READY_MODES or self._running())}
        if mode == "Guiding":
            state["ctrl_mode"] = "TEACH"  # URAI's word for an arm that somebody guides by hand
        return state

    def backend(self, health: dict) -> dict:
        return {"name": self.driver.name, "mode": self.driver.mode, "family": "franka_fr3",
                "read_only": not self.allow_motion, "cameras": list(self.cameras),
                "joint_names": self.arm.names, "pose_reference": "the rig's world frame, Franka's TCP",
                "health": health}

    def state(self, follow: str | None = None) -> dict:
        """How everything stands; ``follow`` names the execution that the caller waits for."""
        if follow is not None and follow == self.execution["id"]:
            self.followed = time.monotonic()
        execution = dict(self.execution)  # before the joints: with one that has ended go the joints it ended at
        q, health = self.driver.joints(), self.driver.health()
        stale = self.observation_q is None or float(np.max(np.abs(q - self.observation_q))) > MOVED_RAD
        return {"backend": self.backend(health), "execution": execution, "arms": {ARM: self.arm_state(q, health)},
                "task_queue": {}, "observation_id": self.observation_id, "observation_stale": stale,
                "revision": self.revision, "cancel_epoch": self.cancel_epoch}

    def model(self) -> dict:
        return {"name": self.rig.name, "arm_names": [ARM], "table_z": self.arm.table_z,
                "cameras": list(self.cameras),
                "arms": {ARM: {"t_world_base": self.arm.t_world_base.tolist(),
                               "tcp_offset_mm": self.arm.tool_length_m * 1000.0, "table_z": self.arm.table_z,
                               "tip_past_tcp_mm": self.arm.tip_past_tcp_m * 1000.0,
                               "max_opening_mm": self.driver.max_width_m * 1000.0,
                               "joint_limits_deg": np.degrees([self.arm.low, self.arm.high]).T.tolist()}}}

    def capture(self, camera: str):
        if camera not in self.cameras:
            raise ValueError(f"no camera {camera!r}; the cameras are {sorted(self.cameras)}")
        q = self.driver.joints()
        return self.cameras[camera].capture(), q

    def observe(self, camera: str) -> dict:
        with self.lock:
            picture, q = self.capture(camera)
            frame_id = uuid.uuid4().hex
            if camera == self.rig.plan_camera:
                self.observation_id, self.observation_q = frame_id, q
            capsules = {ARM: [{"name": c.name, "a": c.a.tolist(), "b": c.b.tolist(), "radius_m": c.radius_m}
                              for c in self.arm.capsules(q)]}
            return {"id": frame_id, "timestamp": picture.timestamp, "camera": camera,
                    "rgb": encode_array(picture.rgb), "depth": encode_array(picture.depth),
                    "k": picture.k.tolist(), "t_world_camera": self.rig.cameras[camera].pose(self.arm, q).tolist(),
                    "arms": {ARM: self.arm_state(q, self.driver.health())}, "capsules": capsules}

    def jpeg(self, camera: str) -> bytes:
        import cv2

        if camera not in self.cameras:
            raise ValueError(f"no camera {camera!r}; the cameras are {sorted(self.cameras)}")
        # once the arm stands still, none from its way there
        picture = self.cameras[camera].recent(min(PICTURE_AGE_S, time.monotonic() - self.still_since))
        ok, data = cv2.imencode(".jpg", cv2.cvtColor(picture.rgb, cv2.COLOR_RGB2BGR))
        if not ok:
            raise RuntimeError(f"camera {camera}: the picture could not be encoded")
        return data.tobytes()

    # -- planning --------------------------------------------------------------------------------
    def put_draft(self, body: dict) -> dict:
        with self.lock:
            if body["observation_id"] != self.observation_id:
                raise Conflict("the draft names an old picture; observe the planning camera again")
            arms = body["arms"]
            if set(arms) != {ARM}:
                raise ValueError(f"the arm is {ARM!r}, not {sorted(arms)}")
            self.revision += 1
            self.draft = {"arms": arms, "revision": self.revision}
            return {"revision": self.revision}

    def _running(self) -> bool:
        return self.execution["state"] in ("running", "cancelling")

    def preview(self, body: dict, *, full: bool) -> dict:
        with self.lock:
            planning_only = bool(body.get("planning_only", False))
            stops = self._stops(body.get("expected_cancel_epoch"))
            if self.draft is None or body.get("expected_revision") != self.draft["revision"]:
                raise Conflict("the preview does not name the latest draft")
            if self._running():
                raise Conflict("a motion is running")
            if not planning_only and not self.allow_motion:
                raise Conflict("this service is read-only (started without --allow-motion): it plans but does not move")
            q = self.driver.joints()
            actions, summary = self._compile(self.draft["arms"][ARM], q)
            plan = Plan(uuid.uuid4().hex, actions, q, planning_only, time.monotonic())
            with self.acting:
                if stops != self.cancel_epoch:
                    raise Conflict("Stop was pressed while the motion was being planned")
                self.plan = plan
            return {"id": plan.id, "duration_s": sum(self._duration(*action) for action in actions),
                    "pose_tolerance": dict(POSE_TOLERANCE), "planning_only": planning_only,
                    "arms": {ARM: summary if full else {key: value for key, value in summary.items() if key != "xyz"}}}

    def _stops(self, expected: int | None) -> int:
        """How often Stop was pressed; Conflict when the caller knows of another number."""
        if expected is not None and expected != self.cancel_epoch:
            raise Conflict("Stop was pressed since")
        return self.cancel_epoch

    def _compile(self, spec: dict, q: np.ndarray) -> tuple[list, dict]:
        primitive = spec["primitive"]
        speed = min(float(spec.get("speed_m_s", self.rig.max_speed_m_s)), self.rig.max_speed_m_s)
        try:
            if primitive == "goto":
                target = homogeneous(rotation_rpy(spec["rpy_deg"]), spec["xyz"])
                if spec["motion"] == "line":
                    path = plan_line(self.arm, q, target, speed, self.joint_speed)
                elif spec["motion"] == "swing":
                    path = plan_joints(self.arm, q, goal_of(self.arm, target, q), speed, self.joint_speed)
                else:
                    raise ValueError(f"unknown motion {spec['motion']!r}")
                grip = [("grip", self._width(spec["opening_mm"]))] if "opening_mm" in spec else []
                return [*grip, ("path", path)], self._path_summary(path)
            if primitive == "home":
                goal = np.radians(spec["joints_deg"])
                path = plan_joints(self.arm, q, goal, speed, self.joint_speed, kind="home")
                return [("path", path)], self._path_summary(path)
        except Refusal as exc:
            raise Conflict(str(exc)) from exc
        here = {"xyz": [self.arm.tcp(q)[:3, 3].tolist()], "path": primitive}
        if primitive == "gripper":
            return [("grip", self._width(spec["opening_mm"]))], here
        if primitive == "wait":
            return [("wait", float(spec["duration_s"]))], here
        raise ValueError(f"unknown primitive {primitive!r}")

    def _width(self, opening_mm: float) -> float:
        width = float(opening_mm) / 1000.0
        if not 0.0 <= width <= self.driver.max_width_m + 1e-9:
            raise Conflict(f"opening {opening_mm} mm is outside 0..{self.driver.max_width_m * 1000.0:.1f} mm")
        return min(width, self.driver.max_width_m)

    def _duration(self, kind: str, value) -> float:
        """What an action will take (s); fingers that meet something are done earlier."""
        if kind == "path":
            return value.duration_s
        if kind == "grip":
            return abs(value - self.driver.gripper_width_m()) / self.driver.gripper_speed_m_s
        return value

    def _path_summary(self, path) -> dict:
        return {"xyz": [self.arm.tcp(q)[:3, 3].tolist() for q in path.q], "path": path.kind,
                "joints_deg": np.degrees(path.q[-1]).tolist()}

    # -- acting ----------------------------------------------------------------------------------
    def execute(self, body: dict) -> dict:
        """Run the latest plan.  With ``watch_s`` the motion is stopped when nobody follows it for that long
        (``state(follow=...)``): its client has gone, or cannot reach this service, and nobody could stop it.  The execution
        then says so in ``unfollowed_s``."""
        with self.lock:
            if not self.allow_motion:
                raise Forbidden("this service is read-only (started without --allow-motion)")
            watch_s = None if body.get("watch_s") is None else float(body["watch_s"])
            health = self.driver.health()
            q = self.driver.joints()
            with self.acting:
                self._stops(body.get("cancel_epoch"))
                plan = self.plan
                if plan is None or plan.id != body["preview_id"] or plan.planning_only:
                    raise Conflict("that plan is not the latest unexecuted one")
                if self._running():
                    raise Conflict("a motion is running")
                if time.monotonic() - plan.made > PLAN_TTL_S:
                    raise Conflict(f"the plan is more than {PLAN_TTL_S:.0f} s old; plan again")
                if health["has_errors"]:
                    raise Conflict(f"the robot reports errors and an operator must recover it first: {health['errors']}")
                if health["robot_mode"] not in READY_MODES:
                    raise Conflict(f"the robot takes no motion in its mode {health['robot_mode']}: somebody must see to it there")
                moved = float(np.max(np.abs(q - plan.start_q)))
                if moved > START_TOLERANCE_RAD:
                    raise Conflict(f"the arm has moved {moved:.3f} rad since the plan was made; plan again")
                self.plan = None
                self.stopped = threading.Event()
                self.followed = time.monotonic()
                if watch_s is not None:
                    threading.Thread(target=self._watch, args=(plan.id, self.stopped, watch_s), daemon=True).start()
                self.thread = threading.Thread(target=self._run, args=(plan, self.stopped), daemon=True)
                self.thread.start()  # it writes down its end under ``acting``: not before its beginning, which follows here
                self.execution = {"id": plan.id, "state": "running", "execution_time_s": 0.0, "error": None,
                                  "last_error": None}
                return dict(self.execution)

    def _run(self, plan: Plan, stopped: threading.Event) -> None:
        start = time.monotonic()
        state, error = "completed", None
        try:
            for kind, value in plan.actions:
                if stopped.is_set():
                    break
                if kind == "path":
                    self.driver.follow(value, stopped)
                elif kind == "grip":
                    self.driver.grip(value, stopped)
                else:
                    stopped.wait(value)
            if stopped.is_set():
                state = "cancelled"
        except Exception as exc:  # noqa: BLE001 - whatever ended the motion is the execution's result
            state, error = "error", f"{type(exc).__name__}: {exc}"
        self.still_since = time.monotonic()
        with self.acting:
            self.execution = {**self.execution, "state": state, "execution_time_s": time.monotonic() - start,
                              "error": error, "last_error": error}

    def _watch(self, plan_id: str, stopped: threading.Event, watch_s: float) -> None:
        while not stopped.wait(0.1):
            with self.acting:
                if self.execution["id"] != plan_id or not self._running():
                    return
                unfollowed = time.monotonic() - self.followed > watch_s
                if unfollowed:
                    self.execution = {**self.execution, "unfollowed_s": watch_s}
                    self.cancel()
            if unfollowed:  # said outside the lock: a terminal that takes no more text must not hold up a Stop
                print(f"nobody has followed the motion for {watch_s:g} s: it is stopped", flush=True)

    def cancel(self) -> dict:
        with self.acting:
            self.cancel_epoch += 1
            self.plan = None
            if self._running():
                self.stopped.set()
                self.execution = {**self.execution, "state": "cancelling"}
            return dict(self.execution)

    def recover(self) -> dict:
        with self.lock:
            if not self.allow_motion:
                raise Forbidden("this service is read-only (started without --allow-motion)")
            with self.acting:
                if self._running():
                    raise Conflict("a motion is running")
                previous = dict(self.execution)
                self.cancel_epoch += 1  # what was going on before the error does not go on by itself
                self.plan = None
            recovered = bool(self.driver.recover())
            return {"recovered": recovered, "previous_execution": previous, "health": self.driver.health()}

    def close(self, timeout_s: float) -> bool:
        """Stop, for good: from here on nothing begins to move.  Has the motion that ran ended in time?"""
        with self.acting:
            self.allow_motion = False
            self.cancel()
        self.wait_idle(timeout_s)
        return not self._running()

    def wait_idle(self, timeout_s: float = 60.0) -> None:
        thread = self.thread
        if thread is not None:
            thread.join(timeout_s)
