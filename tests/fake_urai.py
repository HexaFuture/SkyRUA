"""A stand-in for URAI, for the tests and for trying the two-arm page without a robot:

    python -m tests.fake_urai --port 7860        # from the checkout; then name http://127.0.0.1:7860 in config/robots.json

It answers the requests that :mod:`skyrua.real.client` makes, with URAI's names and refusals.  Two TCPs move over a table at
z = 0 with a red 40 mm block: a goto follows the straight line in the time that its speed gives (``motion="swing"`` bulges
up by ``bend``), fingers that close round the block hold it, and it falls onto the table when they open.  Nothing is known
of joints, so any pose within 0.7 m of an arm's base has a plan.  The pictures are ray-cast from a camera above the table
and one on each wrist, all with fx != fy.
"""

from __future__ import annotations

import argparse
import base64
import copy
import io
import json
import math
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

TABLE_Z = 0.0
EDGE_M = 0.04  # the block's edge
BLOCK_XY = (0.27, -0.12)
MAX_OPENING_MM = 70.0
REACH_M = 0.7  # farther than this from its base, an arm has no plan
ARM_GAP_M = 0.08  # closer than this, two moving TCPs would hit each other
ACCEL_M_S2 = 0.5
BASES = {"left": (0.0, 0.0, 0.0), "right": (0.0, -0.6, 0.0)}
DOWN_RPY = [180.0, 0.0, 180.0]  # pointing down, the fingers close along world x (pitch 90, yaw 0, roll 0)
START_XYZ = {"left": [0.25, 0.1, 0.25], "right": [0.25, -0.35, 0.25]}
WIDTH, HEIGHT = 320, 180
HEAD_K = [[330.0, 0.0, 159.5], [0.0, 310.0, 89.5], [0.0, 0.0, 1.0]]
WRIST_K = [[200.0, 0.0, 159.5], [0.0, 190.0, 89.5], [0.0, 0.0, 1.0]]
HEAD_AT = (0.25, -0.12, 0.8)
WRIST_FROM_TCP = (-0.04, 0.0, 0.1)  # a wrist camera, from its TCP (world axes; it looks straight down)
TABLE_RGB, BLOCK_RGB, HAND_RGB = (150, 150, 150), (200, 30, 30), (60, 60, 70)
GRIPPER_M, GRIPPER_RADIUS_M = 0.12, 0.03  # the collision capsule of each gripper, up from its TCP


class Conflict(Exception):
    """URAI's 409: it will not do that."""


def encode(array: np.ndarray) -> dict:
    stream = io.BytesIO()
    np.save(stream, array, allow_pickle=False)
    return {"encoding": "npy-base64", "data": base64.b64encode(stream.getvalue()).decode("ascii")}


def looking_down(at) -> np.ndarray:
    """The pose of a camera at ``at`` looking straight down (CV axes: image x along world x)."""
    pose = np.diag([1.0, -1.0, -1.0, 1.0])
    pose[:3, 3] = at
    return pose


def render(k, pose: np.ndarray, boxes) -> tuple[np.ndarray, np.ndarray]:
    """RGB and depth (along the optical axis; NaN where nothing is) of the table and ``boxes`` (low corner, high corner,
    colour each)."""
    k = np.asarray(k, float)
    us, vs = np.meshgrid(np.arange(WIDTH, dtype=float), np.arange(HEIGHT, dtype=float))
    rays = np.stack([(us - k[0, 2]) / k[0, 0], (vs - k[1, 2]) / k[1, 1], np.ones_like(us)], -1).reshape(-1, 3)
    d, o = rays @ pose[:3, :3].T, pose[:3, 3]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(d[:, 2] < 0, (TABLE_Z - o[2]) / d[:, 2], np.inf)
        rgb = np.empty((len(rays), 3), np.uint8)
        rgb[:] = TABLE_RGB
        for low, high, colour in boxes:
            t1, t2 = (np.asarray(low) - o) / d, (np.asarray(high) - o) / d
            near, far = np.nanmax(np.minimum(t1, t2), axis=1), np.nanmin(np.maximum(t1, t2), axis=1)
            hit = (near <= far) & (near > 0) & (near < t)
            t[hit] = near[hit]
            rgb[hit] = colour
    depth = np.where(np.isfinite(t), t, np.nan).astype(np.float32)
    return rgb.reshape(HEIGHT, WIDTH, 3), depth.reshape(HEIGHT, WIDTH)


class FakeUrai:
    def __init__(self, pace: float = 1.0, token: str = ""):
        self.pace, self.token = pace, token  # how much time a motion takes of what its speed gives
        self.lock = threading.RLock()
        self.arms = {arm: self._state(arm, xyz, DOWN_RPY, MAX_OPENING_MM) for arm, xyz in START_XYZ.items()}
        self.poses = {arm: {} for arm in self.arms}  # where an arm was, by its joints: what home goes back to
        for arm, state in self.arms.items():
            self.poses[arm][tuple(state["joints_deg"])] = (state["xyz"], state["rpy_deg"])
        self.block = np.array([*BLOCK_XY, TABLE_Z + EDGE_M / 2])  # its centre
        self.held_by: str | None = None
        self.grip_offset = np.zeros(3)
        self.frames = 0
        self.head_id: str | None = None
        self.revision = self.cancel_epoch = 0
        self.draft: dict | None = None
        self.preview: dict | None = None
        self.execution = {"state": "idle", "progress": 0.0, "elapsed_s": 0.0}
        self.stopped = threading.Event()
        self.name = "Simulated PiPER-X dual arm"
        self.blind = False  # its main camera gives no new picture, and the motion picture repeats the last
        self.motion_allowed = True
        #: what to make of the next plans and executions
        self.no_line = False  # straight lines are refused
        self.bend = 0.0  # how far a swing bulges up from the line (m; below, when negative)
        self.miss = (0.0, 0.0, 0.0)  # where a goto ends, from its goal
        self.fail_at: float | None = None  # the next execution ends in an error this far through it
        self.ending: dict = {}  # what is said besides of an execution that was cancelled
        self.plan_s = 0.0  # how long planning takes
        #: every request (method, path, body, token), the drafts, and the plans that were run
        self.requests: list[dict] = []
        self.drafts: list[dict] = []
        self.executed: list[dict] = []
        #: called with (method, path) before a request is answered: for a connection that breaks, or takes its time
        self.before = lambda method, path: None

    # -- the robot ---------------------------------------------------------------------------------
    def _state(self, arm: str, xyz, rpy, gripper_mm: float) -> dict:
        dx, dy, dz = np.subtract(xyz, BASES[arm])
        joints = [math.degrees(math.atan2(dy, dx)), 100.0 * dz, 100.0 * math.hypot(dx, dy), *rpy]
        return {"xyz": [float(v) for v in xyz], "rpy_deg": [float(v) for v in rpy],
                "joints_deg": [round(float(v), 6) for v in joints], "gripper_mm": float(gripper_mm),
                "enabled": True, "feedback_age_s": 0.0, "ctrl_mode": "CAN_CTRL(0x1)"}

    def move(self, arm: str, xyz, rpy=None) -> None:
        """Put an arm somewhere (a test may too: somebody pushed it)."""
        with self.lock:
            now = self.arms[arm]
            state = self._state(arm, xyz, now["rpy_deg"] if rpy is None else rpy, now["gripper_mm"])
            self.arms[arm] = state
            self.poses[arm][tuple(state["joints_deg"])] = (state["xyz"], state["rpy_deg"])
            if self.held_by == arm:
                self.block = np.asarray(xyz, float) + self.grip_offset

    def _grip(self, arm: str, opening_mm: float) -> None:
        tcp, width = np.asarray(self.arms[arm]["xyz"]), float(opening_mm)
        if opening_mm < EDGE_M * 1000:
            around = math.hypot(*(tcp[:2] - self.block[:2])) < 0.015 and abs(tcp[2] - self.block[2]) <= EDGE_M / 2
            if self.held_by == arm or (self.held_by is None and around):
                if self.held_by is None:
                    self.held_by, self.grip_offset = arm, self.block - tcp
                width = EDGE_M * 1000
        elif self.held_by == arm:
            self.held_by = None
            self.block[2] = TABLE_Z + EDGE_M / 2
        self.arms[arm]["gripper_mm"] = width

    def picture(self, camera: str) -> tuple[list, np.ndarray, np.ndarray, np.ndarray]:
        with self.lock:
            boxes = [(self.block - EDGE_M / 2, self.block + EDGE_M / 2, BLOCK_RGB)]
            if camera == "head":
                k, pose = HEAD_K, looking_down(HEAD_AT)
                boxes += [(np.add(s["xyz"], (-0.02, -0.02, 0.0)), np.add(s["xyz"], (0.02, 0.02, 0.1)), HAND_RGB)
                          for s in self.arms.values()]
            else:
                k = WRIST_K
                pose = looking_down(np.add(self.arms[{"hand_left": "left", "hand_right": "right"}[camera]]["xyz"], WRIST_FROM_TCP))
        return (k, pose, *render(k, pose, boxes))

    def jpeg(self, camera: str) -> bytes:
        return cv2.imencode(".jpg", cv2.cvtColor(self.picture(camera)[2], cv2.COLOR_RGB2BGR))[1].tobytes()

    # -- the service -------------------------------------------------------------------------------
    def model(self, body) -> dict:
        return {"name": self.name, "arm_names": list(self.arms), "table_z": TABLE_Z,
                "cameras": ["head", "hand_left", "hand_right"],
                "arms": {arm: {"t_world_base": [[1.0, 0.0, 0.0, x], [0.0, 1.0, 0.0, y], [0.0, 0.0, 1.0, z],
                                                [0.0, 0.0, 0.0, 1.0]],
                               "tcp_offset_mm": 142.5, "table_z": TABLE_Z, "max_opening_mm": MAX_OPENING_MM}
                         for arm, (x, y, z) in BASES.items()}}

    def _editable(self) -> None:
        if self.execution["state"] in ("running", "cancelling", "planning"):
            raise Conflict("An operation is running; wait or cancel before editing")

    def observe(self, body) -> dict:
        camera = body["camera"]
        with self.lock:
            self._editable()
            self.frames += 1
            frame_id = f"frame-{self.frames}"
            if camera == "head":
                self.head_id, self.draft, self.preview = frame_id, None, None
                self.revision += 1
                self.execution = {"state": "idle", "progress": 0.0, "elapsed_s": 0.0}
            k, pose, rgb, depth = self.picture(camera)
            capsules = {arm: [{"name": "gripper", "a": s["xyz"], "b": np.add(s["xyz"], (0, 0, GRIPPER_M)).tolist(),
                               "radius_m": GRIPPER_RADIUS_M}] for arm, s in self.arms.items()}
            return {"id": frame_id, "timestamp": time.time(), "camera": camera, "rgb": encode(rgb), "depth": encode(depth),
                    "k": k, "t_world_camera": pose.tolist(), "arms": copy.deepcopy(self.arms), "capsules": capsules}

    def status(self, body=None) -> dict:
        with self.lock:
            return {"backend": {"mode": "real", "name": self.name, "motion_allowed": self.motion_allowed},
                    "execution": copy.deepcopy(self.execution), "arms": copy.deepcopy(self.arms), "revision": self.revision,
                    "preview_id": self.preview["id"] if self.preview else None, "cancel_epoch": self.cancel_epoch,
                    "task_queue": {"active": False}}

    def put_draft(self, body) -> dict:
        with self.lock:
            self._editable()
            if body["observation_id"] != self.head_id:
                raise Conflict("Observation is not the current one; observe again")
            self.revision += 1
            self.draft = body
            self.drafts.append(copy.deepcopy(body))
            return {"revision": self.revision, "draft": body}

    def clear_draft(self, body) -> dict:
        with self.lock:
            self._editable()
            self.draft = self.preview = None
            self.revision += 1
            return {"revision": self.revision, "draft": {}}

    def make_preview(self, body) -> dict:
        with self.lock:
            self._editable()
            if self.draft is None or body.get("expected_revision") not in (None, self.revision):
                raise Conflict("草稿版本已变化，自动执行已终止")
            if body.get("expected_cancel_epoch") not in (None, self.cancel_epoch):
                raise Conflict("自动搬运已取消")
            self.stopped = threading.Event()
            self.execution = {"state": "planning", "progress": 0.0, "elapsed_s": 0.0}
        stopped = self.stopped.wait(self.plan_s)
        with self.lock:
            self.execution = {"state": "cancelled" if stopped else "idle", "progress": 0.0, "elapsed_s": 0.0}
            if stopped:
                raise Conflict("轨迹检查已取消")
            self.preview = self._planned(bool(body.get("planning_only", False)))
            return self.preview

    def _planned(self, planning_only: bool) -> dict:
        plan = {"id": uuid.uuid4().hex, "revision": self.revision, "observation_id": self.draft["observation_id"], "arms": {},
                "duration_s": 0.0, "pose_tolerance": {"position_mm": 20.0, "orientation_deg": 15.0},
                "completion": self.draft["completion"], "planning_only": planning_only,
                "input_draft": copy.deepcopy(self.draft)}
        for arm, spec in self.draft["arms"].items():
            now = np.asarray(self.arms[arm]["xyz"])
            if spec["primitive"] == "goto":
                goal = np.asarray(spec["xyz"], float)
                if np.linalg.norm(goal - BASES[arm]) > REACH_M:
                    raise Conflict(f"{arm}: 目标超出工作空间")
                if spec["motion"] == "line" and self.no_line:
                    raise Conflict(f"{arm}: 直线路径与桌面碰撞")
                s = np.linspace(0.0, 1.0, 21)
                path = now + s[:, None] * (goal - now)
                if spec["motion"] == "swing":
                    path[:, 2] += self.bend * np.sin(np.pi * s)
                length, speed = float(np.linalg.norm(goal - now)), spec["speed_m_s"]
                duration = max(0.12, length / speed + speed / ACCEL_M_S2 if length > speed ** 2 / ACCEL_M_S2
                               else 2 * math.sqrt(length / ACCEL_M_S2))
            elif spec["primitive"] == "home":
                path, duration = np.linspace(now, self.poses[arm][tuple(spec["joints_deg"])][0], 21), 0.6
            else:  # gripper, wait
                path, duration = np.array([now, now]), float(spec["duration_s"])
            plan["arms"][arm] = {"xyz": path.tolist(), "time_s": np.linspace(0.0, duration, len(path)).tolist(),
                                 "accel_m_s2": ACCEL_M_S2}
            plan["duration_s"] = max(plan["duration_s"], duration)
        moving = [arm for arm, spec in self.draft["arms"].items() if spec["primitive"] == "goto"]
        if len(moving) == 2:
            grid = np.linspace(0.0, plan["duration_s"], 50)
            at = [np.stack([np.interp(grid, plan["arms"][arm]["time_s"], np.asarray(plan["arms"][arm]["xyz"])[:, k])
                            for k in range(3)], -1) for arm in moving]
            gap = float(np.linalg.norm(at[0] - at[1], axis=1).min())
            if gap < ARM_GAP_M:
                raise Conflict(f"left would hit the right arm (clearance {gap * 1000:.0f} mm)")
        return plan

    def execute(self, body) -> dict:
        with self.lock:
            self._editable()
            if body.get("cancel_epoch") not in (None, self.cancel_epoch):
                raise Conflict("自动搬运已取消")
            plan = self.preview
            if plan is None or body["preview_id"] != plan["id"]:
                raise Conflict("Missing or stale preview; generate a new preview")
            self.preview = None
            self.executed.append(plan)
            self.stopped = threading.Event()
            self.execution = {"state": "running", "progress": 0.0, "elapsed_s": 0.0, "id": plan["id"]}
            threading.Thread(target=self._run, args=(plan, self.stopped), daemon=True).start()
            return copy.deepcopy(self.execution)

    def _run(self, plan: dict, stopped: threading.Event) -> None:
        begun, duration = time.monotonic(), plan["duration_s"]
        specs, fail_at, self.fail_at = plan["input_draft"]["arms"], self.fail_at, None
        starts = {arm: self.arms[arm]["rpy_deg"] for arm in specs}
        with self.lock:
            for arm, spec in specs.items():
                if "opening_mm" in spec:  # sent as the motion starts
                    self._grip(arm, spec["opening_mm"])
        ending = {"state": "completed", "result": {"completed": True}}
        if not self.motion_allowed:
            ending = {"state": "error", "error": "motion is not allowed on the robot (start with --allow-motion)"}
        t = 0.0
        while ending["state"] == "completed":
            t = min(duration, (time.monotonic() - begun) / self.pace if self.pace else duration)
            for arm, spec in specs.items():
                if spec["primitive"] in ("goto", "home"):
                    path = plan["arms"][arm]
                    at = [np.interp(t, path["time_s"], np.asarray(path["xyz"])[:, k]) for k in range(3)]
                    turned = spec["rpy_deg"] if spec["primitive"] == "goto" else \
                        self.poses[arm][tuple(spec["joints_deg"])][1]
                    end = path["time_s"][-1]
                    if t >= end and spec["primitive"] == "goto":
                        at = np.add(at, self.miss)
                    self.move(arm, at, turned if t > end / 2 else starts[arm])
            if stopped.is_set():
                ending = {"state": "cancelled", **self.ending}
            elif fail_at is not None and t >= fail_at * duration:
                ending = {"state": "error", "error": "关节 3 跟踪误差超限"}
            elif t >= duration:
                break
            time.sleep(0.005)
        with self.lock:
            self.execution = {"progress": 1.0, "elapsed_s": t, "id": plan["id"], "execution_time_s": t, **ending}

    def cancel(self, body=None) -> dict:
        with self.lock:
            self.cancel_epoch += 1
            self.preview = None
            if self.execution["state"] in ("running", "cancelling", "planning"):
                self.execution["state"] = "cancelling"
                self.stopped.set()
            return copy.deepcopy(self.execution)

    # -- HTTP --------------------------------------------------------------------------------------
    def serve(self, port: int = 0) -> str:
        """Answer on 127.0.0.1 from now on; the address."""
        self.server = ThreadingHTTPServer(("127.0.0.1", port), type("Handler", (_Handler,), {"urai": self}))
        self.server.daemon_threads = True
        self.server.handle_error = lambda *args: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_port}"


class Broken(Exception):
    """Raised by ``FakeUrai.before``: the connection breaks before the request has been taken."""


class BrokenAfter(Exception):
    """The connection breaks when the request has been carried out, before its answer."""


class _Handler(BaseHTTPRequestHandler):
    urai: FakeUrai
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode())

    def _answer(self) -> None:
        urai, path = self.urai, self.path.partition("?")[0]
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        urai.requests.append({"method": self.command, "path": path, "body": body, "token": self.headers.get("Authorization")})
        if urai.token and self.headers.get("Authorization") != f"Bearer {urai.token}":
            return self._json(401, {"detail": "a token is needed"})
        lose = False
        try:
            urai.before(self.command, path)
        except Broken:
            self.close_connection = True
            return
        except BrokenAfter:
            lose = True
        if self.command == "GET":
            wrist = re.fullmatch("/api/wrist/(left|right)/image.jpg", path)
            if wrist or path == "/api/live.jpg":
                return self._send(200, urai.jpeg(f"hand_{wrist.group(1)}" if wrist else "head"), "image/jpeg")
            if path == "/api/live.mjpg":
                return self._stream()
        work = {("GET", "/api/harness/model"): urai.model, ("POST", "/api/harness/observe"): urai.observe,
                ("GET", "/api/state"): urai.status, ("PUT", "/api/draft"): urai.put_draft,
                ("DELETE", "/api/draft"): urai.clear_draft,
                ("POST", "/api/preview"): urai.make_preview, ("POST", "/api/execute"): urai.execute,
                ("POST", "/api/cancel"): urai.cancel}.get((self.command, path))
        if work is None:
            return self._json(404, {"detail": "Not Found"})
        try:
            code, answer = 200, work(body)
        except Conflict as exc:
            code, answer = 409, {"detail": str(exc)}
        if lose:
            self.close_connection = True
            return
        self._json(code, answer)

    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=urai-frame")
        self.end_headers()
        self.close_connection = True
        while True:
            if not self.urai.blind:  # else the last one once more
                data, taken = self.urai.jpeg("head"), time.monotonic()
            self.wfile.write(b"--urai-frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\nX-Age-Ms: %.1f\r\n\r\n"
                             % (len(data), 1000.0 * (time.monotonic() - taken)) + data + b"\r\n")
            time.sleep(0.1)

    do_GET = do_POST = do_PUT = do_DELETE = _answer  # noqa: N815 - the names http.server calls


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=7860)
    print("serving on", FakeUrai().serve(ap.parse_args().port), flush=True)
    threading.Event().wait()
