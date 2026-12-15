"""One episode driven by code from the board's page, inside the RoboDojo policy server.

The policy server's episode thread (:mod:`skyrua.xpl.adapter`) runs cells of Python, one at a time, in a sandboxed
kernel (:mod:`skyrua.kernel`); what they call as ``robot`` is :class:`skyrua.robot.proxy.Robot`.  The simulation stands
still in between.  A small HTTP server on 127.0.0.1 hands out the state and the pictures and takes the code; the page
talks to it through the manager (:mod:`.manager`).

    GET  /state?rev=N&wait=S   everything the page shows; waits up to S seconds for something newer than N
    GET  /brief                how it stands, in short (for the lobby)
    GET  /frame/<cam>.jpg      the latest picture of head, left_wrist or right_wrist (?small=1 half size, ?fast=1
                               fewer bytes: while the arms move)
    GET  /cells                the code run so far, with what it printed and the pictures it looked at
    GET  /picture/<n>.jpg      a picture that code took with robot.look
    POST /code                 {"code": "..."}: run it and answer with its output when it is done ("wait": false:
                               answer at once)
    POST /halt                 stop the code, and the motion, that is running
    POST /finish               end the episode: RoboDojo judges the scene as it is

What is told is RoboDojo's task text, the pictures and the robot's own state, and the verdict only when the episode is
over.
"""

from __future__ import annotations

import json
import os
import queue
import secrets
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

from ..kernel.host import Kernel, Stop
from ..motion.driver import display_angles
from ..records import Records
from ..robot.host import RobotHost
from ..state import CAMERAS, parse_obs
from ..vision import overlay
from ..vision.overlay import jpeg
from ..world import ARMS
from . import score_of

#: the code run so far: how many cells the page gets, the longest output kept (characters; the middle is cut) and
#: the pictures one cell may show
CELLS_SHOWN, OUTPUT_MAX, CELL_PICTURES = 30, 16_000, 8


class Halted(Exception):
    """Stop was pressed during a motion."""


class BoardHost(RobotHost):
    """A RobotHost whose motions can be stopped between two simulator steps."""

    def __init__(self, *args, **kwargs):
        self.halt = threading.Event()
        self.changed = lambda: None
        super().__init__(*args, **kwargs)

    def act(self, action: dict):
        if self.halt.is_set():
            self.halt.clear()
            raise Halted()
        snap = super().act(action)
        self.changed()
        return snap


def _setting(cfg: dict, name: str, default):
    raw = os.environ.get(f"SKYRUA_{name.upper()}")
    value = raw if raw not in (None, "") else cfg.get(name)
    return default if value is None else type(default)(value)


class BoardEpisode:
    def __init__(self, bridge, info: dict[str, Any], cfg: dict[str, Any], result_dir: Path):
        self.bridge = bridge
        self.info = dict(info)
        self.idle_limit_s = _setting(cfg, "idle_limit_s", 3600.0)
        self.step_limit = _setting(cfg, "step_limit", 0) or None
        self.port = _setting(cfg, "board_port", 0)
        self.rec = Records(Path(result_dir), info)
        self.name = Path(os.environ.get("SKYRUA_BOARD_DIR") or self.rec.dir).name  # the run's, in addresses
        self.t0 = time.time()
        self.lock = threading.Condition()
        self.rev = 0
        self.phase = "opening"  # opening, ready, over
        self.ended_by: dict | None = None  # why the board, not RoboDojo, ended the episode
        self.verdict: dict | None = None
        self.jobs: queue.Queue = queue.Queue()  # the code to run; None: finish
        self.busy: dict | None = None
        self.last_job = time.time()
        self.host: BoardHost | None = None
        self.server: ThreadingHTTPServer | None = None
        self.token = secrets.token_hex(12)
        self.kernel: Kernel | None = None
        self.cells: list[dict] = []
        self.cells_rev = 0
        self.pictures = 0
        self.stopping = False  # stop was pressed
        self.in_call = False  # the code is in a robot call just now
        self.look: dict = {}  # the arguments of its robot.look call

    # -- lifetime --------------------------------------------------------------------------------------
    def run(self) -> None:
        try:
            self._open()
            self._serve()
            self._loop()
        except Exception:  # noqa: BLE001 - recorded; the scene is judged as it stands
            self._end("看板出错了，这一局到此结束", "the board failed; the episode ended here")
            self.rec.event({"kind": "error", "traceback": traceback.format_exc()})
            print(traceback.format_exc(), flush=True)
        finally:
            self._wrap_up()

    def _open(self) -> None:
        seq, obs = self.bridge.latest()
        if obs is None:
            raise RuntimeError("no observation to start from")
        first = parse_obs(obs, seq, step=0)
        self._log_state(seq, obs, None)
        self.host = BoardHost(self.bridge, first, log=self.rec.event, attach=self._attach, on_step=self._log_state)
        self.host.changed = self.touch
        self.instruction = first.instruction
        self.description = first.detailed_instruction or ""
        self.rec.write_text("task.md", f"{self.instruction}\n\n{self.description}\n")
        self.rec.frames("start", first.images)
        self.phase = "ready"

    def _serve(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), type("Handler", (_Handler,), {"board": self}))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, name="board-http", daemon=True).start()
        note = {"port": self.server.server_address[1], "pid": os.getpid(), "token": self.token,
                "record": str(self.rec.dir), "info": self.info}
        path = Path(os.environ.get("SKYRUA_BOARD_DIR") or self.rec.dir) / "worker.json"
        tmp = path.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(note, f)
        os.replace(tmp, path)
        print(f"[board] ready on 127.0.0.1:{note['port']}", flush=True)

    def _loop(self) -> None:
        while not self.bridge.over:
            try:
                code = self.jobs.get(timeout=0.5)
            except queue.Empty:
                if self.idle_s() > self.idle_limit_s:
                    minutes = f"{self.idle_limit_s / 60:.0f}"
                    return self._end(f"{minutes} 分钟没有运行代码，自动结束", f"no code was run for {minutes} minutes: ended by itself")
                continue
            if code is None:
                return self._end("按了「结束并判分」", "'Finish' was pressed")
            self._run_cell(code)

    def _end(self, zh: str, en: str) -> None:
        self.ended_by = {"zh": zh, "en": en}
        self.rec.event({"kind": "ended_by", "why": en})

    def idle_s(self) -> float:
        """How long no code has run."""
        return 0.0 if self.busy is not None else time.time() - self.last_job

    def _wrap_up(self) -> None:
        verdict = self.bridge.verdict
        if verdict is None and not self.bridge.over:
            self.bridge.finish()
            verdict = self.bridge.wait_verdict(90.0)
        self.verdict = verdict or self.bridge.verdict or {}
        result = {
            "task": self.info.get("task_name"), "seed": self.info.get("eval_seed"), "layout": self.info.get("layout"),
            "success": bool(self.verdict.get("success")), "score": score_of(self.verdict),
            "steps": self.bridge.actions_out, "cells": len(self.cells),
            "seconds": round(time.time() - self.t0, 1), "verdict": self.verdict,
            "instruction": getattr(self, "instruction", "")}
        with self.lock:  # whoever hears that it is over finds its result
            self.rec.write_json("result.json", result)
            self.phase = "over"
            self.busy = None
        self.touch()
        if self.kernel is not None:
            self.kernel.close()
        try:
            self.rec.write_json("final_state.json", self.state())
            if self.host is not None:
                self.rec.frames("final", self.host.snap.images)
        except Exception:  # noqa: BLE001
            print(traceback.format_exc(), flush=True)
        self.touch()

    def touch(self) -> None:
        with self.lock:
            self.rev += 1
            self.lock.notify_all()

    def _log_state(self, seq: int, obs: dict[str, Any], action: dict | None) -> None:
        record = {"seq": seq, "step": self.bridge.actions_out}
        for key, value in (obs.get("state") or {}).items():
            if key.endswith(("_arm_joint_state", "_ee_pose", "_ee_joint_state")):
                record[key] = [round(float(v), 5) for v in np.asarray(value, float).reshape(-1)]
        if action is not None:
            record["action"] = {k: [round(float(v), 5) for v in vals] for k, vals in action.items()}
        self.rec.state(record)

    # -- asked for over HTTP -----------------------------------------------------------------------------
    def submit(self, code: str | None) -> dict:
        """Queue a cell (None: the end of the episode), unless one is running."""
        with self.lock:
            if self.phase != "ready":
                return {"ok": False, "error": "the episode is over" if self.phase == "over" else "not ready yet"}
            if self.busy is not None:
                return {"ok": False, "error": "code is still running", "busy": self.busy}
            n = len(self.cells) + 1
            self.stopping = False
            self.host.halt.clear()
            self.busy = {"cell": n, "zh": f"第 {n} 段代码运行中", "en": f"running cell {n}"} if code is not None else \
                {"zh": "等 RoboDojo 判分", "en": "waiting for RoboDojo's verdict"}
            self.jobs.put(code)
        self.touch()
        return {"ok": True, "cell": n}

    def run_code(self, code: Any, timeout: float) -> tuple[int, dict]:
        """Run a cell and wait for what it says."""
        answer = self.submit(code)
        if not answer["ok"]:
            return 409, answer
        n = answer["cell"]
        with self.lock:
            finished = self.lock.wait_for(lambda: len(self.cells) >= n and not self.cells[n - 1]["running"] or self.phase == "over",
                                          timeout=timeout)
            cell = dict(self.cells[n - 1]) if len(self.cells) >= n else {}
            if self.bridge.over:  # the verdict comes a moment later
                self.lock.wait_for(lambda: self.phase == "over", timeout=20.0)
            out = {"ok": finished and not cell.get("error"), "finished": finished, "cell": n,
                   "output": cell.get("output", ""), "error": cell.get("error"),
                   "pictures": [dict(p, url=f"/s/{self.name}/api/picture/{p['n']}.jpg") for p in cell.get("pictures", [])],
                   "steps": cell.get("steps", 0), "steps_used": self.bridge.actions_out, "phase": self.phase}
            if self.phase == "over":
                out["verdict"] = self._verdict_json()
        return 200, out

    def halt(self) -> dict:
        if self.busy is None or self.host is None:
            return {"ok": False, "error": "nothing is running"}
        self.stopping = True
        self.host.halt.set()
        if self.cells and self.cells[-1]["running"] and not self.in_call and self.kernel is not None:
            self.kernel.interrupt()  # computing: it stops where it is
        return {"ok": True}

    # -- code ------------------------------------------------------------------------------------------
    def _run_cell(self, code: str) -> None:
        n, before, t0 = len(self.cells) + 1, self.bridge.actions_out, time.time()
        cell = {"n": n, "code": code, "output": "", "error": None, "pictures": [], "running": True, "steps": 0, "seconds": 0.0}
        with self.lock:
            self.cells.append(cell)
            self.cells_rev += 1
        self.touch()
        self.rec.frames(f"{n:03d}_before", self.host.snap.images)
        record = {"stopped": False, "restarted": False, "calls": []}
        try:
            if self.kernel is None:
                self.kernel = Kernel(self.rec.workspace, self._robot_call, log=self.rec.event)
            result = self.kernel.run(code)
            output, error = result.output, result.error
            record.update(stopped=result.stopped, restarted=result.restarted, calls=result.calls)
        except Exception as exc:  # noqa: BLE001 - the kernel itself: told like an error of the code, and the episode goes on
            output, error = "", f"{type(exc).__name__}: {exc}"
            self.rec.event({"kind": "error", "traceback": traceback.format_exc()})
            print(traceback.format_exc(), flush=True)
        if self.stopping:
            error = "Stopped: Stop was pressed. " + (
                "The code did not end, and the Python process was restarted: all variables are lost."
                if "all variables are lost" in (error or "") else "Variables defined so far are kept.")
        elif record["stopped"] and self.bridge.over:
            error = "EpisodeOver: the episode is over"
        after, seconds = self.bridge.actions_out, round(time.time() - t0, 2)
        self.rec.cell(n, code, {"output": output, "error": error, **record, "seconds": seconds, "step_before": before,
                                "step_after": after, "pictures": list(cell["pictures"])})
        self.host.cell_seen()
        self.last_job = time.time()
        with self.lock:
            cell.update(output=clip(output.strip("\n")), error=error, running=False, steps=after - before, seconds=round(seconds, 1),
                        restarted=record["restarted"])
            self.cells_rev += 1
            self.busy = None
        self.touch()

    def _robot_call(self, name: str, args: tuple, kwargs: dict):
        """A ``robot`` call of the code that runs."""
        if self.stopping:
            raise Stop("stopped")
        self.in_call = True
        n = len(self.cells)
        with self.lock:
            self.busy = {"cell": n, "call": name, "zh": f"第 {n} 段代码运行中 · robot.{name}", "en": f"running cell {n} · robot.{name}"}
        self.touch()
        try:
            if name == "look":
                self.look = kwargs
            return self.host.dispatch(name, args, kwargs)
        except Halted:
            self.stopping = True
            raise Stop("stopped") from None
        finally:
            self.in_call = False

    def _attach(self, kind: str, image: np.ndarray, caption: str) -> None:
        """A picture that the running code took with robot.look."""
        self.pictures += 1
        self.rec.picture(self.pictures, kind, jpeg(image, 92))
        shown = {"n": self.pictures, "kind": kind, "caption": caption, "width": int(image.shape[1]),
                 "height": int(image.shape[0])}
        cam = caption.split()[1].rstrip(",") if caption.startswith("look: ") else ""
        if cam in CAMERAS and not caption.endswith("(side by side)"):  # so that a click on it finds the camera's pixel
            region = overlay.View(self.host.snap.images[cam], self.look.get("crop"), self.look.get("zoom"))
            shown.update(cam=cam, x0=region.x0, y0=region.y0, zoom=round(region.zoom, 4))
        with self.lock:
            self.cells[-1]["pictures"].append(shown)
            del self.cells[-1]["pictures"][:-CELL_PICTURES]
            self.cells_rev += 1

    # -- what the page shows ---------------------------------------------------------------------------
    def cells_json(self) -> dict:
        with self.lock:
            return {"rev": self.cells_rev, "cells": [dict(c, pictures=list(c["pictures"])) for c in self.cells[-CELLS_SHOWN:]]}

    def picture(self, n: int) -> bytes | None:
        for path in (self.rec.dir / "pictures").glob(f"{n:03d}_*.jpg"):
            return path.read_bytes()
        return None

    def brief_json(self) -> dict:
        """How the episode stands, in short."""
        with self.lock:
            busy, phase = dict(self.busy) if self.busy else None, self.phase
        return {"phase": phase, "busy": busy, "steps": self.bridge.actions_out, "cells": len(self.cells),
                "seq": self.host.snap.seq if self.host is not None else None,
                "idle_s": round(self.idle_s()), "idle_limit_s": self.idle_limit_s}

    def state(self) -> dict:
        """Everything the page shows (the pictures aside)."""
        with self.lock:
            out: dict[str, Any] = {"rev": self.rev, "phase": self.phase, "busy": dict(self.busy) if self.busy else None}
        out.update({
            "task": {"name": self.info.get("task_name"), "seed": self.info.get("eval_seed"), "layout": self.info.get("layout"),
                     "instruction": getattr(self, "instruction", ""), "description": getattr(self, "description", "")},
            "steps": self.bridge.actions_out, "step_limit": self.step_limit, "cells_rev": self.cells_rev,
            "idle_left_s": round(max(0.0, self.idle_limit_s - self.idle_s()))})
        if out["phase"] == "over":
            out["verdict"], out["ended_by"] = self._verdict_json(), self.ended_by
        if self.host is not None:
            out["seq"] = self.host.snap.seq
            out["arms"] = {arm: self._arm_json(arm) for arm in ARMS}
        return out

    def _verdict_json(self) -> dict:
        v = self.verdict or {}
        return {"success": bool(v.get("success")), "score": score_of(v)}

    def _arm_json(self, arm: str) -> dict:
        driver, reading = self.host.driver, float(self.host.snap.arms[arm].gripper)
        pose = driver.grasp_pose(arm)
        dist, turn = driver.home_offset(arm)
        holding = driver.holding(arm) is True
        return {"at": [round(float(v), 3) for v in pose[:3, 3]], "angles": [round(float(v)) for v in display_angles(pose[:3, :3])],
                "gripper": round(reading, 2), "holding": holding, "closed": driver.squeezing(arm),
                "width_cm": round(100 * driver.rig.gripper.gap(reading, True), 1) if holding else None,
                "home": dist < 0.01 and turn < 3.0}

    def frame(self, cam: str, small: bool = False, fast: bool = False) -> bytes | None:
        image = self.host.snap.images.get(cam) if self.host is not None else None
        if image is None:
            return None
        if small:
            image = cv2.resize(image, (image.shape[1] // 2, image.shape[0] // 2), interpolation=cv2.INTER_AREA)
        return jpeg(image, 72 if fast else 85 if small else 92)


def clip(text: str) -> str:
    """A long output without its middle."""
    if len(text) <= OUTPUT_MAX:
        return text
    head, tail = text[:OUTPUT_MAX * 5 // 8], text[-OUTPUT_MAX * 3 // 8:]
    return f"{head}\n[... {len(text) - len(head) - len(tail)} characters cut ...]\n{tail}"


class _Handler(BaseHTTPRequestHandler):
    board: BoardEpisode
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, data: Any, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8", "backslashreplace"))  # (JSON reads that)

    def _jpeg(self, data: bytes | None) -> None:
        self._json({"ok": False, "error": "no such picture"}, 404) if data is None else self._send(200, data, "image/jpeg")

    def _allowed(self) -> bool:
        if secrets.compare_digest(self.headers.get("X-Board-Token", "").encode(), self.board.token.encode()):
            return True
        self._json({"ok": False, "error": "wrong token"}, 403)
        return False

    def do_GET(self) -> None:
        if not self._allowed():
            return
        url, board = urlparse(self.path), self.board
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/state":
            rev, wait = int(q.get("rev", -1)), min(20.0, float(q.get("wait", 0)))
            with board.lock:
                board.lock.wait_for(lambda: board.rev != rev, timeout=wait)
            return self._json(board.state())
        if url.path == "/brief":
            return self._json(board.brief_json())
        if url.path == "/cells":
            return self._json(board.cells_json())
        folder, _, name = url.path[1:].partition("/")
        if folder == "frame" and name.endswith(".jpg"):
            return self._jpeg(board.frame(name[:-4], q.get("small") == "1", q.get("fast") == "1"))
        if folder == "picture" and name.endswith(".jpg") and name[:-4].isdigit():
            return self._jpeg(board.picture(int(name[:-4])))
        self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self) -> None:
        if not self._allowed():
            return
        size = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(min(size, 1 << 20)) or b"{}")
            timeout = min(1800.0, float(body.get("timeout_s") or 1800.0))
        except (ValueError, TypeError, AttributeError):
            return self._json({"ok": False, "error": "the body is a JSON object"}, 400)
        if self.path == "/code":
            code = body.get("code")
            if not isinstance(code, str) or not code.strip():
                return self._json({"ok": False, "error": "code: the Python to run, as text"}, 400)
            if body.get("wait") is False:
                answer = self.board.submit(code)
                return self._json(answer, 200 if answer["ok"] else 409)
            status, answer = self.board.run_code(code, timeout)
            return self._json(answer, status)
        if self.path == "/halt":
            return self._json(self.board.halt())
        if self.path == "/finish":
            answer = self.board.submit(None)
            answer.pop("cell", None)
            return self._json(answer, 200 if answer["ok"] else 409)
        self._json({"ok": False, "error": "not found"}, 404)

