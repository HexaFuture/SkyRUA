"""The host side of ``robot.*`` on a real robot.

The service plans a motion, checks it and runs it; pixels and world points are computed here, from its RGB-D pictures.
Positions are in the service's world frame (metres, z up) and of its TCP; angles are pitch, yaw and roll
(:mod:`.frames`).  Time passes while nothing runs: what a motion took is counted in steps of 0.04 s, so that its length
reads as on RoboDojo, and no budget of them runs out.

Three things end the cell, whatever its code catches (:class:`~skyrua.kernel.host.Stop`): Stop, pressed here
(:meth:`RealHost.stop`) or at the robot; a motion that did not come to its end; and anything else that moves the arms
or holds them while a cell works with them.  When a person has to look first, the robot is held (``held``): cells may
look and plan, but none moves it before :meth:`RealHost.go_on`.  A motion that was started is followed until the service
says that it has ended, however long the connection is gone: until then nothing else is done.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from ..errors import Refused
from ..geometry import angle_between
from ..kernel.host import CallFailed, Stop
from ..robot import results as R
from ..robot.arguments import degrees_of, opening_of, point_of, three_numbers
from ..robot.look import Attach, cameras_named, look
from ..vision.rgbd import DepthView, to_world
from .client import Client, NoAnswer, ServiceError
from .frames import HAND_TURN_MAX_DEG, from_rpy, hand_move, tcp_pose, to_rpy
from .observation import Observation
from .kinds import Kind, can_take_over, going_on, refuses_motion, teaching_arms, trouble_of

#: The time of a motion is counted in steps of this (s).
STEP_S = 0.04
#: path="auto": the joint swing is taken when the straight line cannot be planned, if it leaves the line by at most
#: SWING_OFF_M and dips at most SWING_DIP_M under its lower end.
SWING_OFF_M, SWING_DIP_M = 0.03, 0.01
#: both(): what each arm's dict may hold (goto's arguments, without dry_run); with together=True, how many times the arm
#: that would end first is slowed and the pair planned again, and the slowest speed there is (m/s).
BOTH_ARGS = ("xyz", "by", "pitch", "yaw", "roll", "hand_by", "hand_turn", "grip", "path", "contact", "gentle")
TOGETHER_TRIES, MIN_SPEED_M_S = 6, 0.001
#: How often the service is asked how a motion goes, and told to stop it until it has (seconds); when the session is being
#: closed, a robot that does not answer is given up after LOST_S.
POLL_S, CANCEL_S, LOST_S = 0.08, 0.25, 10.0
#: A goto has reached its goal within this, whatever the service allows (mm, degrees).
REACHED_MM, REACHED_DEG = 5.0, 2.0
#: An arm that is further than this from where the last motion left it was moved by something else (metres, degrees).
MOVED_M, MOVED_DEG = 0.01, 3.0


class NotPlanned(Exception):
    """The service will not plan a motion; the message is its reason."""


@dataclass
class Goto:
    """One arm's goto as the service is asked for it."""

    arm: str
    before: dict  # the arm as it was measured
    target: np.ndarray
    angles: tuple[float, float, float]
    rpy: list[float]  # the same angles as the service takes them
    grip: float | None  # the opening it goes to on the way
    spec: dict
    path: str
    notes: list[str] = field(default_factory=list)


class RealHost:
    def __init__(self, client: Client, kind: Kind, instruction: str, *, speed_m_s: float = 0.12,
                 log: Callable[[dict], None] = lambda event: None,
                 attach: Attach = lambda kind, image, caption, region: None,
                 changed: Callable[[], None] = lambda: None,
                 seen: Callable[[str, np.ndarray, float], None] = lambda cam, image, at: None,
                 motion: Callable[[str | None], None] = lambda plan: None):
        self.client, self.kind, self.instruction, self.speed_m_s = client, kind, instruction, speed_m_s
        self.log, self.attach = log, attach
        self.changed = changed  # called when the arms have moved, or the robot cannot be heard
        self.seen = seen  # given every picture that is taken, and when it was asked for (time.monotonic)
        self.motion = motion  # told the plan that is about to run, and None when it has ended
        self.halt, self.closing = threading.Event(), threading.Event()  # Stop was pressed (for this cell); for good
        self.telling = threading.Lock()  # held while the service is told to stop
        self.planning = False  # it plans a motion for us
        self.running: str | None = None  # the plan of ours that runs, or may
        self.still_since = -math.inf  # when the last one had ended (time.monotonic)
        self.lost = ""  # why the robot cannot be heard
        self.held: dict | None = None  # nothing moves before somebody says so: why, {"by", "zh", "en"}
        self.held_lock = threading.Lock()  # held while that is set or taken back
        self.model = client.model()
        self.arm_names: list[str] = self.model["arm_names"]
        self.steps = 0
        self.hear(client.state())
        #: how often Stop was pressed, as far as is known, and whether we have pressed it since
        self.stops, self.told = self.status.get("cancel_epoch", 0), False
        self.sizes: dict[str, tuple[int, int]] = {}  # the cameras' pictures: width, height
        for cam, view in self.views(list(kind.cameras)).items():
            self.sizes[cam] = (view.camera.width, view.camera.height)
            if cam == kind.plan_camera:
                self.fixed = view.camera  # it stays where it is
        self.start = self.left = self.arms  # where the arms were at first, and where the last motion left them
        #: the angles last asked of each arm (a goto that names none keeps them), as the cells and as the service give them
        self.asked: dict[str, tuple] = {}
        self.aim: dict[str, list[float]] = {}
        #: the opening last asked of each gripper (0..1)
        self.grip_goal: dict[str, float] = {}
        self._as_measured(self.arm_names, self.arm_names)

    def max_mm(self, arm: str) -> float:
        return self.model["arms"][arm]["max_opening_mm"]

    def table_z(self, arm: str) -> float:
        return float(self.model["arms"][arm].get("table_z", self.model["table_z"]))

    def hear(self, status: dict) -> None:
        """The service's word on the robot."""
        self.status, self.arms, self.lost = status, status["arms"], ""

    def _as_measured(self, arms, grippers=()) -> None:
        """What was asked last of these arms (and grippers) is where they are."""
        for arm in arms:
            self.aim[arm] = self.arms[arm]["rpy_deg"]
            self.asked[arm] = from_rpy(self.aim[arm])
        for arm in grippers:
            self.grip_goal[arm] = min(1.0, self.arms[arm]["gripper_mm"] / self.max_mm(arm))
        self.left = {**self.left, **{arm: self.arms[arm] for arm in arms}}

    # -- cells ---------------------------------------------------------------------------------------
    def begin(self) -> None:
        """A cell begins: a Stop from before does not count any more, and the arms are where they are now."""
        with self.telling:  # one that is still on its way to the service is not taken for a new one
            self.hear(self.client.state())
        if self.status.get("cancel_epoch", 0) != self.stops and not self.told and self.held is None:
            self._stopped_there()
        self.stops, self.told = self.status.get("cancel_epoch", 0), False
        if going_on(self.status):
            return
        moved = [arm for arm in self.arm_names if self._moved_since(arm)]
        if moved and self.held is None:
            self._moved_there(moved[0])
        self._as_measured(moved, moved)

    def _moved_since(self, arm: str) -> bool:
        now, then = tcp_pose(self.arms[arm]), tcp_pose(self.left[arm])
        return float(np.linalg.norm(now[:3, 3] - then[:3, 3])) > MOVED_M or \
            math.degrees(angle_between(now[:3, :3], then[:3, :3])) > MOVED_DEG

    def _ready(self, moving: bool = True) -> None:
        """Hear how the robot is before a motion is planned; what must not be moved over ends the cell."""
        self._check_halt()
        self.hear(self.client.state())
        if self.status.get("cancel_epoch", 0) != self.stops:
            raise self._stopped_there()
        if going_on(self.status):
            raise Stop("another program is working with this robot")
        moved = next((arm for arm in self.arm_names if self._moved_since(arm)), None)
        if moved is not None:
            raise self._moved_there(moved)
        if moving:
            trouble = trouble_of(self.status)
            if trouble:
                self.hold("fault", *trouble)
            if self.held is not None:
                raise Stop(f"{self.held['en']} Until then this robot is not moved from here; looking and dry_run=True work")
            refusal = refuses_motion(self.status)
            if refusal:
                raise NotPlanned(refusal)

    # -- holding -------------------------------------------------------------------------------------
    def hold(self, by: str, zh: str, en: str, log: bool = True) -> None:
        """No cell moves the robot any more until :meth:`go_on`.  ``by``: "stop" (Stop was pressed), "fault" (the robot stopped
        by itself, or is not ready)."""
        with self.held_lock:
            self.held = {"by": by, "zh": zh, "en": en}
        if log:
            self.log({"kind": "held", "by": by, "why": en})

    def go_on(self, *, takeover: bool = False) -> tuple[str, str] | None:
        """Somebody has looked: cells may move the robot again.  What still stands in the way, if anything does."""
        looked_at = self.held
        self.hear(self.client.state())
        if takeover:
            if self.kind.name != "urai" or not can_take_over(self.status):
                return trouble_of(self.status) or ("状态已变化，请查看当前模式。", "State changed. Check the current mode.")
            self.stops = self.status["cancel_epoch"]
            arms = teaching_arms(self.status)
            self.hold("fault", "正在原位接管，请等待双臂静止。", "Taking control in place. Waiting for both arms to settle.")
            looked_at = self.held
            try:
                # URAI restores CAN at the measured joints during preview. Never execute the plan.
                plan = self._plan({a: {"primitive": "wait", "duration_s": STEP_S} for a in self.arm_names})
                self.client.discard_preview(plan["id"])
                self.hear(self.client.state())
                self._check_halt()
                if self.status["cancel_epoch"] != self.stops:
                    raise self._stopped_there()
            except (NotPlanned, Stop, ServiceError, NoAnswer) as exc:
                reason = (f"接管未完成：{exc}", f"Takeover incomplete: {exc}")
                if self.held is looked_at:
                    self.hold("fault", *reason)
                return reason
            if going_on(self.status) or refuses_motion(self.status):
                self.hold("fault", "未恢复控制，请检查服务状态。", "Control not restored. Check the service.")
                return self.held["zh"], self.held["en"]
        trouble = trouble_of(self.status)
        if trouble:
            self.hold("fault", *trouble)
            return trouble
        with self.held_lock:
            if self.held is not None and self.held is not looked_at:  # Stop was pressed while the robot was asked
                return self.held["zh"], self.held["en"]
            self.held = None
        self.stops, self.told = self.status.get("cancel_epoch", 0), False
        if takeover:
            self._as_measured(arms, arms)
        self._as_measured([arm for arm in self.arm_names if self._moved_since(arm)])
        self.log({"kind": "go_on", "takeover": arms if takeover else []})
        return None

    def _moved_there(self, arm: str) -> Stop:
        chinese, which = {"left": ("左臂", "the left arm"), "right": ("右臂", "the right arm")}.get(arm, ("手臂", "the arm"))
        self.hold("stop", f"上一个动作之后，{chinese}被别的东西挪动过。先看画面，再按「继续」。",
                  f"Something else has moved {which} since the last motion. Look at the pictures, then press Go on.")
        return Stop(f"something else has moved {which} since the last motion")

    def _stopped_there(self) -> Stop:
        self.hold("stop", "有人在机器人那边按了停止（或清除了它的错误）。先看画面，再按「继续」。",
                  "Stop was pressed at the robot itself, or an error was cleared there. Look at the pictures, then press Go on.")
        return Stop("Stop was pressed at the robot itself, or an error was cleared there")

    def _let_go(self, after_s: float) -> Stop:
        """The service stopped a motion that it did not hear anybody follow any more."""
        self.hold("fault", f"和机器人的连接断了超过 {after_s:g} 秒，机器人那边的服务就把动作停下了。先看画面，手别靠近，再按「继续」。",
                  f"The connection to the robot was lost for more than {after_s:g} s, so its service stopped the motion. Look at the "
                  "pictures, keep hands away, then press Go on.")
        return Stop(f"the connection to the robot was lost for more than {after_s:g} s, so its service stopped the motion")

    # -- stopping ------------------------------------------------------------------------------------
    def stop(self) -> None:
        """End the cell's calls, and the motion that is planned or runs (from any thread; a motion that this does not reach
        is told again by whoever follows it)."""
        self.halt.set()
        with self.telling:
            if self.planning or self.running:
                try:
                    self._cancel()
                except (NoAnswer, ServiceError) as exc:
                    self.lost = str(exc)

    def _cancel(self) -> None:
        self.told = True
        self.client.cancel()

    def close(self) -> None:
        """Stop, for good."""
        self.closing.set()
        self.stop()

    def settle(self, for_s: float) -> bool:
        """Stop what moves the robot, whoever started it, while no cell of ours waits for a motion.  Does it stand still?"""
        until = time.monotonic() + for_s
        told = self.running is None  # one that may begin yet is told to stop first
        while True:
            try:
                if told:
                    self.hear(self.client.state())
                    if not going_on(self.status):
                        if self.running is not None:
                            self._runs(None)
                        return True
                self._cancel()
                told = True
            except (NoAnswer, ServiceError) as exc:
                self.lost = str(exc)
            if time.monotonic() > until:
                return False
            time.sleep(POLL_S)

    def _runs(self, plan: str | None) -> None:
        if plan is None:
            self.running, self.still_since = None, time.monotonic()
            self.motion(None)
        else:
            self.motion(plan)  # first: without a word of it on the disk it does not begin
            self.running = plan

    def _check_halt(self) -> None:
        if self.halt.is_set() or self.closing.is_set():
            raise Stop("Stop was pressed")

    # -- dispatch ------------------------------------------------------------------------------------
    def dispatch(self, name: str, args: tuple, kwargs: dict) -> Any:
        self._check_halt()
        if name not in self.kind.calls:
            raise CallFailed("RobotError", f"robot has no '{name}'")
        try:
            return getattr(self, "_" + name)(*args, **kwargs)
        except R.NotFound as exc:
            raise CallFailed("NotFound", str(exc)) from None
        except Refused as exc:
            raise CallFailed("ValueError", str(exc)) from None
        except NotPlanned as exc:
            raise CallFailed("NotExecuted", f"{exc}\nnothing moved") from None
        except (ServiceError, NoAnswer) as exc:
            self._check_halt()
            raise CallFailed("RobotError", f"{exc}\nnothing moved") from None
        except TypeError as exc:
            if "argument" in str(exc):
                raise CallFailed("TypeError", f"robot.{name}: {exc}") from None
            raise

    # -- pictures ------------------------------------------------------------------------------------
    def views(self, cams: list[str]) -> dict[str, DepthView]:
        """New pictures of ``cams``, with the arms as they were."""
        out = {}
        for cam in cams:
            self._check_halt()
            at = time.monotonic()
            out[cam] = Observation.from_packet(self.client.observe(self.kind.cameras[cam]), cam).view
            self.seen(cam, out[cam].image, at)
        return out

    def check_cam(self, cam) -> str:
        name = {"left": "left_wrist", "right": "right_wrist"}.get(cam, cam) if isinstance(cam, str) else cam
        if name not in self.kind.cameras:
            raise Refused(f"camera must be one of {', '.join(self.kind.cameras)}, not {cam!r}")
        return name

    # -- motion --------------------------------------------------------------------------------------
    def check_arm(self, arm) -> str:
        if arm not in self.arm_names:
            raise Refused(f"arm must be {' or '.join(map(repr, self.arm_names))}, not {arm!r}")
        return arm

    def holding(self, arm: str, state: dict | None = None) -> bool | None:
        """From the opening asked and the one measured (now, or in an earlier ``state`` of the arm): False when the fingers are
        where they were sent, None when they stayed about fully open, else True."""
        width, most = (state or self.arms[arm])["gripper_mm"], self.max_mm(arm)
        if width <= most * self.grip_goal[arm] + 1.5:
            return False
        return None if width >= most - 3.0 else True

    def _plan(self, specs: dict, dry_run: bool = False) -> dict:
        """The service's plan of a motion (what each arm does), checked against a new picture."""
        try:
            self._check_halt()
            picture = self.client.observe(self.kind.cameras[self.kind.plan_camera])
            self._check_halt()
            draft = self.client.draft(picture["id"], specs)
            self.planning = True
            try:
                self._check_halt()
                return self.client.plan(draft, self.stops, planning_only=dry_run)
            finally:
                self.planning = False
        except ServiceError as exc:
            self._check_halt()
            if exc.status != 409:
                raise
            self._same_stops()
            raise NotPlanned(str(exc)) from None

    def _same_stops(self) -> None:
        """A refusal may be a Stop that somebody pressed at the robot."""
        if self.client.state().get("cancel_epoch", 0) != self.stops:
            raise self._stopped_there()

    def _run(self, plan: dict, grips: dict[str, float]) -> int:
        """Run a plan to its end (``grips``: the openings it sends the grippers to); the steps it took."""
        self._runs(plan["id"])  # before the last look at the flags: a Stop from here on tells the service
        try:
            self._check_halt()
            status = self._follow(self._send(plan["id"]))
        except (Stop, NotPlanned):
            self._runs(None)
            raise
        except NoAnswer:  # the session ends and the robot does not answer: the manager sees to it
            raise
        except Exception:  # whatever went wrong here, no motion goes on unattended
            self.settle(LOST_S)
            raise
        execution = status["execution"]
        if execution.get("id") != self.running:
            execution = {"state": "unknown"}  # another one has taken its place: nothing is known of how ours ended
        self._runs(None)
        steps = steps_of(execution.get("execution_time_s", 0.0))
        self.steps += steps
        self.log({"kind": "motion", "plan": plan["id"], "execution": execution, "arms": self.arms, "steps": self.steps})
        self.changed()
        self.left = self.arms
        if execution["state"] == "completed":
            self.grip_goal.update(grips)
            return steps
        self._as_measured(plan["arms"], grips)  # it ended on the way: what comes next goes on from where the arms are
        self._check_halt()
        if execution.get("unfollowed_s"):
            raise self._let_go(execution["unfollowed_s"])
        if execution["state"] == "cancelled":
            raise self._stopped_there()
        reason = execution.get("error") or execution.get("last_error")
        if not reason:
            reason = "the service lost the motion: another program works with this robot, or the service was started again"
        self.hold("fault", f"动作没做完就停了：{reason}。手臂停在原处，但随时还能再动：先看画面，手别靠近，再按「继续」。",
                  f"The motion ended on the way: {reason}. The arm holds where it is and can move again: look at the pictures, "
                  "keep hands away, then press Go on.")
        raise Stop(f"the motion ended on the way: {reason}")

    def _send(self, plan: str) -> str | None:
        """Start a plan; the execution's id.  None when the connection broke: the motion is stopped, if there is one."""
        try:
            execution = self.client.execute(plan, self.stops)
        except ServiceError as exc:
            self._check_halt()
            self._same_stops()
            raise NotPlanned(str(exc)) from None
        except NoAnswer as exc:
            self.lost = str(exc)
            return None
        if execution.get("id", plan) != plan:  # planned once more, as it came late
            self._runs(execution["id"])
        return self.running

    def _follow(self, execution: str | None) -> dict:
        """The service's word once an execution has ended.  With None it is stopped first, whether it runs or is yet to."""
        told = -CANCEL_S
        stopped = False  # the service has taken a Stop of ours
        closing = 0.0
        while True:
            now = time.monotonic()
            try:
                if (execution is None or self.halt.is_set() or self.closing.is_set()) and now - told >= CANCEL_S:
                    told = now
                    self._cancel()
                    stopped = True
                status = self.client.state(follow=execution or "any")
            except (NoAnswer, ServiceError) as exc:
                if not self.lost:
                    self.log({"kind": "lost", "why": str(exc)})
                self.lost = str(exc)
                self.changed()
                closing = closing or (now if self.closing.is_set() else 0.0)
                if closing and now - closing > LOST_S:
                    raise NoAnswer(f"{exc}; the arm may still be moving") from None
                time.sleep(CANCEL_S)
                continue
            self.hear(status)
            self.changed()
            if execution is None:
                if stopped and not going_on(status):
                    self._as_measured(self.arm_names, self.arm_names)
                    self._check_halt()
                    self.hold("fault", "动作刚要开始，和机器人的连接断了。动作已经停下，也可能没有开始过。先看画面，手别靠近，再按「继续」。",
                              "The connection to the robot broke as a motion began. It was stopped, if it had begun at all. Look at the "
                              "pictures, keep hands away, then press Go on.")
                    raise Stop("the connection to the robot broke as a motion began")
            elif status["execution"].get("id") != execution or not going_on(status):
                return status
            time.sleep(POLL_S)

    def _goto(self, arm, xyz=None, *, dry_run=False, **asked):
        if not isinstance(dry_run, bool):
            raise Refused("dry_run is True or False on this robot: a dry run starts from where the arm is")
        self._ready(moving=not dry_run)
        move = self._asked(arm, xyz, **asked)
        try:
            plan = self._route(move, dry_run)
        except NotPlanned as exc:
            refused = self._refused(move, str(exc), dry_run)
            if dry_run:
                return refused
            raise CallFailed("NotExecuted", str(refused)) from None
        if dry_run:
            return R.Move(arm, True, False, tuple(move.target), move.angles, tuple(move.before["xyz"]),
                          from_rpy(move.before["rpy_deg"]), steps=steps_of(plan["duration_s"]),
                          path=move.spec["motion"], dry_run=True, notes=[*move.notes, *allowed(plan)], steps_used=self.steps)
        steps = self._run(plan, {} if move.grip is None else {arm: move.grip})
        self.asked[arm], self.aim[arm] = move.angles, move.rpy
        return self._moved(move, steps)

    def _asked(self, arm, xyz=None, *, by=None, pitch=None, yaw=None, roll=None, hand_by=None, hand_turn=None, grip=None,
               path="auto", contact=False, gentle=False) -> Goto:
        """What goto's arguments ask of ``arm`` from where it is, before anything is planned."""
        self.check_arm(arm)
        if path not in ("auto", "line", "swing"):
            raise Refused("path must be 'auto', 'line' or 'swing'")
        angles = degrees_of(pitch, "pitch"), degrees_of(yaw, "yaw"), degrees_of(roll, "roll")
        unturned = angles == (None, None, None)
        hand = hand_by is not None or hand_turn is not None
        if hand and not (xyz is None and by is None and unturned):
            raise Refused("hand_by and hand_turn go from the hand's pose along its own axes: give them without xyz, by, "
                          "pitch, yaw or roll")
        before = self.arms[arm]
        if hand:
            # from the measured TCP (as by=) in the axes last asked (as angles left out)
            shift = (0.0, 0.0, 0.0) if hand_by is None else three_numbers(
                hand_by, "hand_by is three numbers (forward, left, up) in metres")
            turn = (0.0, 0.0, 0.0) if hand_turn is None else three_numbers(
                hand_turn, "hand_turn is three numbers (about forward, about left, about up) in degrees")
            if np.linalg.norm(turn) > HAND_TURN_MAX_DEG:
                raise Refused(f"hand_turn turns {np.linalg.norm(turn):.1f} degrees; one move turns at most "
                              f"{HAND_TURN_MAX_DEG:.0f}: split the turn into two moves")
            target, rpy = hand_move(before["xyz"], self.aim[arm], shift, turn)
            angles = from_rpy(rpy)
            unturned = hand_turn is None
        else:
            target = np.array(before["xyz"]) if xyz is None else point_of(xyz)
            if by is not None:
                target = target + three_numbers(by, "by is three numbers (dx, dy, dz) in metres")
            angles = tuple(old if new is None else new for old, new in zip(self.asked[arm], angles))
            rpy = to_rpy(*angles)
        if unturned:  # exactly as it was asked, not by way of the rounded angles
            angles, rpy = self.asked[arm], self.aim[arm]
        goal = None if grip is None else opening_of(grip)
        spec = {"primitive": "goto", "xyz": target.tolist(), "rpy_deg": rpy, "motion": "swing" if path == "swing" else "line",
                "speed_m_s": min(self.speed_m_s, self.kind.gentle_m_s) if gentle else self.speed_m_s}
        if goal is not None:
            spec["opening_mm"] = goal * self.max_mm(arm)
        return Goto(arm, before, target, angles, rpy, goal, spec, path)

    def _route(self, move: Goto, dry_run: bool) -> dict:
        """The service's plan of ``move`` alone; path "auto" takes the line, else a joint swing that stays near it."""
        try:
            return self._plan({move.arm: move.spec}, dry_run)
        except NotPlanned as exc:
            if move.path != "auto":
                raise
            move.notes.append(str(exc))
        move.spec["motion"] = "swing"
        plan = self._plan({move.arm: move.spec}, dry_run)
        off, dip = swing_curve(plan["arms"][move.arm]["xyz"])
        if off > SWING_OFF_M or dip > SWING_DIP_M:
            raise NotPlanned(f"no straight line ({move.notes.pop()}), and the joint swing leaves it by {1000 * off:.0f} mm and "
                             f"dips {1000 * dip:.0f} mm below its ends: go by a point in between, or give path='swing'")
        move.notes.append(f"by a joint swing, {1000 * off:.0f} mm off the straight line and {1000 * dip:.0f} mm below its ends")
        return plan

    def _refused(self, move: Goto, reason: str, dry_run: bool) -> R.Move:
        state = self.arms[move.arm]
        x, y, _ = np.linalg.inv(np.asarray(self.model["arms"][move.arm]["t_world_base"], float))[:3] @ (*move.target, 1.0)
        hint = self.kind.hint(move.angles, float(move.target[2]) - self.table_z(move.arm), math.degrees(math.atan2(y, x)))
        return R.Move(move.arm, False, False, tuple(move.target), move.angles, tuple(state["xyz"]), from_rpy(state["rpy_deg"]),
                      dry_run=dry_run, notes=[reason, *([hint] if hint else [])], steps_used=self.steps)

    def _moved(self, move: Goto, steps: int) -> R.Move:
        """Where the arm is after ``move``, against where it was sent."""
        state = self.arms[move.arm]
        actual, wanted = tcp_pose(state), tcp_pose({"xyz": move.target, "rpy_deg": move.rpy})
        err_mm = float(np.linalg.norm(actual[:3, 3] - move.target) * 1000)
        err_deg = math.degrees(angle_between(actual[:3, :3], wanted[:3, :3]))
        holding = self.holding(move.arm)
        if move.grip is None and self.holding(move.arm, move.before) and not holding:
            move.notes.append("the fingers no longer hold anything: what they held is gone")
        return R.Move(move.arm, err_mm <= REACHED_MM and err_deg <= REACHED_DEG, True, tuple(move.target),
                      move.angles, tuple(state["xyz"]), from_rpy(state["rpy_deg"]), err_mm=err_mm, err_deg=err_deg, steps=steps,
                      path=move.spec["motion"], notes=move.notes, steps_used=self.steps,
                      held_m=state["gripper_mm"] / 1000 if self.grip_goal[move.arm] <= 0.05 and holding else None)

    def _gripper(self, arm, opening):
        goal = opening_of(opening)
        self.check_arm(arm)
        self._ready()
        plan = self._plan({arm: self._grip_spec(arm, goal)})
        return self._gripped(arm, goal, self._run(plan, {arm: goal}))

    def _grip_spec(self, arm: str, goal: float) -> dict:
        return {"primitive": "gripper", "opening_mm": goal * self.max_mm(arm), "effort": 1000,
                "duration_s": self.max_mm(arm) / 100.0 + 0.3}

    def _gripped(self, arm: str, goal: float, steps: int) -> R.Grip:
        width = self.arms[arm]["gripper_mm"]
        return R.Grip(arm, width / self.max_mm(arm), width / 1000, self.holding(arm), steps, goal=goal, steps_used=self.steps)

    def _both(self, left=None, right=None, *, together=False):
        """Each arm's goto (or gripper) in one plan of both arms, which the service runs on one clock and checks for the
        arms' distance all along.  Each arm is first planned alone, as goto's dry run; a refusal moves nothing."""
        asked = {arm: given for arm, given in (("left", left), ("right", right)) if given is not None}
        for arm, given in asked.items():
            if not isinstance(given, dict):
                raise Refused(f"both(): {arm} is a dict of goto's arguments, e.g. dict(by=(0, 0, 0.1)) or dict(grip='close')")
            unknown = set(given) - set(BOTH_ARGS)
            if unknown:
                raise Refused(f"both(): {arm} has no {sorted(unknown)}; it takes {', '.join(BOTH_ARGS)}")
        if not asked:
            raise Refused("both() needs a motion for at least one arm: left=dict(...) or right=dict(...)")
        grips = {arm: opening_of(given["grip"]) for arm, given in asked.items() if set(given) == {"grip"}}
        self._ready()
        moves = {arm: self._asked(arm, **given) for arm, given in asked.items() if arm not in grips}
        for move in moves.values():
            try:
                self._route(move, True)
            except NotPlanned as exc:
                raise NotPlanned(str(self._refused(move, str(exc), False))) from None
        specs = {arm: moves[arm].spec if arm in moves else self._grip_spec(arm, grips[arm]) for arm in asked}
        plan = self._plan(specs)
        if together and len(moves) == 2:
            plan = self._together(specs, plan)
        steps = self._run(plan, {**{arm: m.grip for arm, m in moves.items() if m.grip is not None}, **grips})
        for arm, move in moves.items():
            self.asked[arm], self.aim[arm] = move.angles, move.rpy
        done = {arm: self._moved(moves[arm], own_steps(plan, arm, steps)) if arm in moves
                else self._gripped(arm, grips[arm], own_steps(plan, arm, steps)) for arm in asked}
        return R.Both(left=done.get("left"), right=done.get("right"), steps=steps, steps_used=self.steps)

    def _together(self, specs: dict, plan: dict) -> dict:
        """Slow the arm that would end first until both end in the same step.  The service times the two on one clock and
        stretches both where either needs it: a guess from its speed profile of a line is followed by a search between the
        speeds that ended the arm too early and too late."""
        ends = {arm: float(plan["arms"][arm]["time_s"][-1]) for arm in specs}
        slow = min(specs, key=ends.get)
        other = next(arm for arm in specs if arm != slow)
        fastest = specs[slow]["speed_m_s"]
        early, late = None, None  # (speed, gap) of the plans that ended the slowed arm too early (gap > 0), too late
        for attempt in range(TOGETHER_TRIES + 1):
            ends = {arm: float(plan["arms"][arm]["time_s"][-1]) for arm in specs}
            speed, gap = specs[slow]["speed_m_s"], ends[other] - ends[slow]
            if abs(gap) <= STEP_S:
                return plan
            if attempt == TOGETHER_TRIES:
                break
            if gap > 0.0:
                early = (speed, gap)
            else:
                late = (speed, gap)
            if late is None:
                arm = plan["arms"][slow]
                length, accel = path_length(arm["xyz"]), arm.get("accel_m_s2")
                slower = slowed_speed(length, accel, move_time(length, accel, speed) + gap)
                if slower is None:
                    break
            else:
                # regula falsi on 1/speed, kept inside the middle of the bracket so that it shrinks
                (va, ga), (vb, gb) = early, late
                share = min(max(ga / (ga - gb), 0.1), 0.9)
                slower = 1.0 / (1.0 / va + share * (1.0 / vb - 1.0 / va))
            slower = min(max(slower, MIN_SPEED_M_S), fastest)
            if slower == speed:
                break
            specs[slow]["speed_m_s"] = slower
            plan = self._plan(specs)
        raise NotPlanned(f"together=True: the {slow} arm, which would end first, cannot be slowed to end with the other "
                         f"({abs(gap):.2f} s apart: a turn or the joints' speed sets its pace); leave out together, or give the "
                         "two arms motions of a similar length")

    def _home(self, arm="both"):
        arms = self.arm_names if arm == "both" else [self.check_arm(arm)]
        self._ready()
        steps = self._run(self._plan({a: {"primitive": "home", "joints_deg": self.start[a]["joints_deg"],
                                          "speed_m_s": self.speed_m_s} for a in arms}), {})
        self._as_measured(arms)
        return R.Homing({a: (1000 * self.home_offset(a)[0], self.home_offset(a)[1]) for a in arms}, steps, steps_used=self.steps)

    def _wait(self, n):
        try:
            n = int(n)
        except (TypeError, ValueError, OverflowError):
            n = 0
        if not 1 <= n <= 200:
            raise Refused("wait(n): n is a whole number of steps, 1..200")
        self._ready()
        steps = self._run(self._plan({a: {"primitive": "wait", "duration_s": n * STEP_S} for a in self.arm_names}), {})
        return R.Waited(steps, step_s=STEP_S, steps_used=self.steps)

    # -- geometry --------------------------------------------------------------------------------------
    def _to_world(self, cam, xy, *, z=None, pair=None):
        cam = self.check_cam(cam)
        if z is not None and pair is not None:
            raise Refused("give z= or pair=, not both")
        if pair is not None:
            try:
                cam2, xy2 = pair
            except (TypeError, ValueError):
                raise Refused("pair is (second camera, (x, y)): the same point in another camera's picture") from None
            pair = self.check_cam(cam2), xy2
            if pair[0] == cam:
                raise Refused("pair needs the point in a different camera")
        return to_world(self.views([cam] if pair is None else [cam, pair[0]]), cam, xy, z=z, pair=pair)

    def _to_pixel(self, xyz, cam=None):
        cam = self.check_cam(cam or self.kind.plan_camera)
        px = self.views([cam])[cam].camera.pixel(point_of(xyz))
        return None if px is None else (round(px[0], 1), round(px[1], 1))

    # -- reading ---------------------------------------------------------------------------------------
    def home_offset(self, arm: str) -> tuple[float, float]:
        """How far (m) and how much turned (degrees) an arm is from where the session began."""
        actual, start = tcp_pose(self.arms[arm]), tcp_pose(self.start[arm])
        return float(np.linalg.norm(actual[:3, 3] - start[:3, 3])), math.degrees(angle_between(actual[:3, :3], start[:3, :3]))

    def facts(self) -> dict[str, list[str]]:
        """What there is to know of the robot before it is moved, a line each, in Chinese and in English."""
        arms, names = self.model["arms"], self.arm_names
        zh, en = [], []

        def line(chinese: str, english: str) -> None:
            zh.append(chinese)
            en.append(english)

        line(f"机器人：{self.model['name']}", f"Robot: {self.model['name']}")
        ahead = [np.asarray(arms[arm]["t_world_base"], float)[:3, 0] for arm in names]
        if all(v[0] > 0.97 for v in ahead):
            line("世界坐标：米，z 向上；x 从机器人指向前方，y 指向它的左边",
                 "World: metres, z up; x points away from the robot, y to its left")
        else:
            facing = ", ".join(f"({v[0]:.2f}, {v[1]:.2f})" for v in ahead)
            line(f"世界坐标：米，z 向上；底座正面朝向 {facing}（x, y）", f"World: metres, z up; the base faces {facing} (x, y)")
        heights = {f"{self.table_z(arm):.3f}" for arm in names}
        table = heights.pop() if len(heights) == 1 else ", ".join(f"{self.table_z(arm):.3f} ({arm})" for arm in names)
        line(f"桌面高度：z = {table}", f"Table top: z = {table}")
        for arm in names:
            about = arms[arm]
            base = ", ".join(f"{float(row[3]):.3f}" for row in about["t_world_base"][:3])
            tip = about.get("tip_past_tcp_mm")
            line(f"{ {'left': '左臂', 'right': '右臂'}.get(arm, '手臂')}：底座 ({base})；TCP 离法兰 {about['tcp_offset_mm']:.1f} mm"
                 + (f"，指尖再往前 {tip:.0f} mm" if tip else "（指尖）") + f"；夹爪最大张开 {about['max_opening_mm']:.0f} mm",
                 f"{'Arm' if arm == 'arm' else arm.capitalize() + ' arm'}: base at ({base}); TCP {about['tcp_offset_mm']:.1f} mm from "
                 f"the flange" + (f", the finger tips {tip:.0f} mm beyond it" if tip else " (the finger tips)")
                 + f"; the gripper opens to {about['max_opening_mm']:.0f} mm")
        main, *others = [f"{cam} {w}x{h}" for cam, (w, h) in self.sizes.items()]
        place = ", ".join(f"{v:.2f}" for v in self.fixed.position)
        line(f"相机：{main}，固定在 ({place})；装在手上、跟着手走的：{', '.join(others)}",
             f"Cameras: {main}, fixed at ({place}); on the hand{'s' if len(others) > 1 else ''}, moving with {'them' if len(others) > 1 else 'it'}: "
             f"{', '.join(others)}")
        runs = self.axes()
        if runs is not None:
            words = {"right": "向右", "left": "向左", "up": "向上", "down": "向下"}
            line(f"{self.fixed.name} 画面里：x {words.get(runs['x'], '斜着')}，y {words.get(runs['y'], '斜着')}",
                 f"In the {self.fixed.name} picture x runs {runs['x']}, y runs {runs['y']}")
        return {"zh": zh, "en": en}

    def axes(self) -> dict | None:
        """Where the world's x and y run in the fixed camera's picture: from which pixel to which (10 cm on the table each),
        and in words ("askew" when it is none of the picture's sides)."""
        origin, ray = self.fixed.ray((self.fixed.width / 2, self.fixed.height / 2))
        z = float(self.model["table_z"])
        if abs(ray[2]) < 1e-6 or (z - origin[2]) / ray[2] <= 0:
            return None  # it does not look at the table
        at = origin + ray * (z - origin[2]) / ray[2]
        pixels = [self.fixed.pixel(p) for p in (at, at + (0.1, 0.0, 0.0), at + (0.0, 0.1, 0.0))]
        if None in pixels:
            return None
        out: dict = {"from": [round(v, 1) for v in pixels[0]]}
        for name, end in zip("xy", pixels[1:]):
            du, dv = end[0] - pixels[0][0], end[1] - pixels[0][1]
            side = max((("right", du), ("left", -du), ("down", dv), ("up", -dv)), key=lambda way: way[1])
            out[name] = side[0] if side[1] > 0.9 * math.hypot(du, dv) else "askew"
            out[name + "_to"] = [round(v, 1) for v in end]
        return out

    def _task(self):
        start = {arm: (tuple(round(v, 3) for v in s["xyz"]), from_rpy(s["rpy_deg"])) for arm, s in self.start.items()}
        return R.TaskInfo(self.instruction, self.steps, start, facts=self.facts()["en"], point="TCP")

    def _state(self):
        self.hear(self.client.state())
        return R.Status(self.steps, {arm: self.arm_status(arm) for arm in self.arm_names})

    def arm_status(self, arm: str) -> R.ArmStatus:
        state, (dist, turn) = self.arms[arm], self.home_offset(arm)
        holding = self.holding(arm)
        return R.ArmStatus(arm=arm, at=tuple(round(float(v), 4) for v in state["xyz"]), angles=from_rpy(state["rpy_deg"]),
                           gripper=round(state["gripper_mm"] / self.max_mm(arm), 3), goal=self.grip_goal[arm], holding=holding,
                           joints=tuple(round(math.radians(v), 4) for v in state["joints_deg"]), home_dist_m=dist,
                           home_turn_deg=turn, width_m=state["gripper_mm"] / 1000 if holding else None, point="TCP")

    def _image(self, cam=None):
        cam = self.check_cam(cam or self.kind.plan_camera)
        return self.views([cam])[cam].image

    def _camera(self, cam=None):
        cam = self.check_cam(cam or self.kind.plan_camera)
        return self.views([cam])[cam].camera.info()

    def _look(self, cams=None, *, grid=False, marks=None, crop=None, zoom=None, tile=False, note=None):
        names = cameras_named(cams or self.kind.plan_camera, self.kind.cameras, self.check_cam)
        views = self.views(names)
        return look(names, {c: v.image for c, v in views.items()}, {c: v.camera for c, v in views.items()}, self.attach,
                    grid=grid, marks=marks, crop=crop, zoom=zoom, tile=tile, note=note)


def swing_curve(points) -> tuple[float, float]:
    """How far a path (samples of the TCP) leaves the straight line between its ends, and how far it dips under the lower
    end (m)."""
    points = np.asarray(points, float)
    a, b = points[0], points[-1]
    ab = b - a
    length2 = float(ab @ ab)
    t = np.zeros(len(points)) if length2 < 1e-12 else np.clip((points - a) @ ab / length2, 0, 1)
    off = np.linalg.norm(points - (a + t[:, None] * ab), axis=1).max()
    return float(off), float(max(0.0, min(a[2], b[2]) - points[:, 2].min()))


def allowed(plan: dict) -> list[str]:
    """What a plan leaves open: a service may allow its plans to end further from the goal than a goto counts as there."""
    off = plan.get("pose_tolerance") or {}
    mm, deg = off.get("position_mm", 0.0), off.get("orientation_deg", 0.0)
    return [] if mm <= REACHED_MM and deg <= REACHED_DEG else \
        [f"the service allows a plan to end up to {mm:g} mm / {deg:g}° off the target: after the motion .ok tells"]


def steps_of(seconds: float) -> int:
    return max(round(seconds / STEP_S), int(seconds > 0.0))


def own_steps(plan: dict, arm: str, steps: int) -> int:
    """The steps of one arm's own motion in a plan of both that took ``steps``: the one that ends first holds."""
    times = plan["arms"][arm].get("time_s")
    return steps if not times else min(steps, steps_of(float(times[-1])))


def path_length(points) -> float:
    return float(np.linalg.norm(np.diff(np.asarray(points, float), axis=0), axis=1).sum())


def move_time(length: float, accel: float | None, speed: float) -> float:
    """The time of a move from rest to rest, up to ``speed`` and down again at ``accel`` (a triangle when it is too short to
    reach the speed), or at ``speed`` throughout without ``accel``."""
    if not accel:
        return length / speed
    if speed * speed >= accel * length:
        return 2.0 * math.sqrt(length / accel)
    return length / speed + speed / accel


def slowed_speed(length: float, accel: float | None, duration: float) -> float | None:
    """The top speed at which a move takes ``duration`` (the inverse of :func:`move_time`); None when none does."""
    if length < 1e-4 or duration <= 0.0:
        return None
    if not accel:
        return length / duration
    disc = (accel * duration) ** 2 - 4.0 * accel * length
    return None if disc < 0.0 else (accel * duration - math.sqrt(disc)) / 2.0
