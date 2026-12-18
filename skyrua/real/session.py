"""One session with a real robot, in a process of its own that the manager starts.

It is an :class:`~skyrua.board.episode.Episode` whose ``robot`` is a :class:`.host.RealHost`: the robot moves on while nobody
looks, and it has neither step limit nor verdict.  Besides the requests of every episode it knows

    POST /halt     stops whatever moves the robot; {"hold": true}: no cell moves it afterwards, before ...
    POST /go_on    ... somebody says that cells may again (also after a fault)
    POST /finish   {"done": true, "note": "..."}: what whoever worked it says of the task; nobody else judges it

The session ends when it is asked to, when no code has run for the idle limit, and when its manager ends, however that
ends (standard input is a pipe from it).  It then stops what moves and leaves the arms where they are.  Stopping comes
before anything is written: a disk that is full keeps no arm moving.

    <run>/robot.json    which robot, and the goal (from the manager)
    <run>/moving        the plan that runs, or may, while there is one: if this process is killed the manager sees to it
    <run>/ended.json    how the session ended: finished, idle, closed or error, and why
"""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from ..board.episode import Episode, NoPicture, Refusal
from ..kernel.host import Kernel
from ..records import Records
from .client import Client, NoAnswer, ServiceError
from .eyes import Eyes
from .host import RealHost
from .kinds import KINDS, can_take_over, going_on, read_only, refuses_motion, simulated, trouble_of

#: How long Stop waits to hear that the arms stand still, and the end of a session for the same (s).
STOP_S, CLOSE_S = 4.0, 14.0
#: A cell takes this long at most (s).
CELL_S = 600.0
#: How often the robot is looked at while no code runs but somebody looks at the page, and for how long after (s).
LOOK_S, LOOKED_S = 2.0, 20.0
#: A camera that is looked at but has given no picture for this long is called blind (s).
BLIND_S = 12.0
#: A picture that is asked for is at most NEW_S old, and younger than the last motion; it is waited for FRAME_S.  For the
#: records one of RECORD_OLD_S will do; they wait RECORD_S before a cell, and FINAL_S at the end (s).
NEW_S, FRAME_S, RECORD_OLD_S, RECORD_S, FINAL_S = 1.0, 6.0, 3.0, 1.0, 4.0


class RobotSession(Episode):
    host: RealHost | None

    def __init__(self, robot: dict[str, Any], folder: Path, token: str, idle_limit_s: float):
        self.robot, self.folder, self.kind = robot, folder, KINDS[robot["kind"]]
        self.client = Client(robot["url"], token)
        self.closing = False  # for good
        self.report: dict | None = None
        self.ended: str | None = None
        self.looked = 0.0  # when the page last asked
        self.blind: list[str] = []
        self.axes: dict | None = None
        self.eyes = Eyes(self.client, self.kind, self._moving)
        super().__init__(Records(folder, robot["name"]), idle_limit_s=idle_limit_s)

    # -- beginning -------------------------------------------------------------------------------------
    def _open(self) -> None:
        self.instruction = self.robot["instruction"]
        try:
            if going_on(self.client.state()):
                raise Refusal("这台机器人正被别的程序使用（它自己的控制台、任务队列，或别的看板）",
                              "another program is working with this robot (its own console, a task queue, another board)")
            self.host = RealHost(self.client, self.kind, self.instruction, speed_m_s=self.robot["speed_m_s"], log=self._log,
                                 attach=self._attach, changed=self.touch, seen=self.eyes.put, motion=self._note_motion)
        except NoAnswer as exc:
            raise Refusal(f"连不上机器人的服务：它启动了吗？地址和网络对吗？（{exc}）",
                          f"the robot cannot be reached: does its service run, and is its address right? ({exc})") from None
        except ServiceError as exc:
            if exc.status == 401:
                raise Refusal("机器人的服务不认这里给的令牌", "the robot's service does not accept the token given here") from None
            if exc.status == 404:
                raise Refusal("这个服务缺少看板需要的请求（见 README 里对机器人服务的要求）",
                              "this service does not answer what the board asks (see the README: what a robot's service needs)") from None
            raise Refusal(f"机器人的服务拒绝了：{exc}", f"the robot's service refuses: {exc}") from None
        self.axes = self.host.axes()
        facts = self.host.facts()
        self.description = "\n".join(facts["en"])
        self._log({"kind": "robot", "model": self.host.model, "status": self.host.status})
        self.eyes.open()
        threading.Thread(target=self._watch, name="watch", daemon=True).start()

    def _info(self) -> dict:
        return {"robot": self.robot["name"], "kind": self.kind.name}

    def _kernel(self) -> Kernel:
        return Kernel(self.rec.workspace, self._robot_call, robot=self.kind.proxy, total_s=CELL_S, log=self._log,
                      stopped=lambda: self.stopping)

    # -- running ---------------------------------------------------------------------------------------
    def _over(self) -> bool:
        return self.closing

    def _steps(self) -> int:
        return self.host.steps if self.host is not None else 0

    def _images(self) -> dict[str, np.ndarray]:
        return {cam: image for cam, (_, image) in dict(self.eyes.newest).items()}

    def _images_now(self) -> dict[str, np.ndarray]:
        wait = 0.0 if self.host.lost else FINAL_S if self.phase == "over" else RECORD_S
        self.eyes.after(max(time.monotonic() - RECORD_OLD_S, self.host.still_since), self.kind.cameras, wait)
        return {cam: image for cam, (at, image) in dict(self.eyes.newest).items() if at > self.host.still_since}

    def _cell_seen(self) -> None:
        # taken now, while nobody waits for them: how the cell left things, for the records of the next one
        self.eyes.after(time.monotonic(), self.kind.cameras, 0.0)

    def frame(self, cam: str, small: bool = False, fast: bool = False, any_age: bool = False) -> bytes | None:
        if cam not in self.kind.cameras or self.host is None:
            return None
        self.eyes.want(cam)
        if not any_age and not self.eyes.after(max(time.monotonic() - NEW_S, self.host.still_since), [cam], FRAME_S):
            raise NoPicture(f"no new picture of {cam} " + ("while the robot moves" if self._moving() and cam in self.kind.slow_pictures
                                                          else f"came within {FRAME_S:g} s") + "; ?any=1 gives the last one, however old")
        return super().frame(cam, small, fast)

    def submit(self, code: str | None) -> dict:
        return {"ok": False, "error": "the session is being closed"} if self.closing else super().submit(code)

    def _before(self) -> str | None:
        try:
            self.host.begin()
        except (NoAnswer, ServiceError) as exc:
            self.host.lost = str(exc)
            return f"RobotError: {exc}\nthe code was not run"
        return None

    def _stopped(self, why: str) -> str:
        """... and what keeps the robot from moving now, if anything does."""
        held = (self._held() or {}).get("en", "")
        if held.lower().startswith(why.lower()):
            return f"Stopped: {held}"
        return f"Stopped: {why}." + (f" {held}" if held not in why else "")

    def _ended_early(self, error: str, why: str) -> str:
        return "Stopped: the session was closed" if self.closing else self._stopped(why)

    def run_code(self, code: Any, timeout: float) -> tuple[int, dict]:
        status, answer = super().run_code(code, timeout)
        if status == 200:
            answer["held"] = self._held() is not None  # nothing moves before somebody has pressed Go on
        return status, answer

    def _moving(self) -> bool:
        return self.host is not None and (self.host.running is not None or going_on(self.host.status))

    def _note_motion(self, plan: str | None) -> None:
        path = self.folder / "moving"
        if plan is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(plan)

    def _watch(self) -> None:
        """While no code runs: how the robot stands, for whoever looks at the page."""
        last, said = 0.0, None
        while self.phase != "over":
            time.sleep(0.5)
            now = time.monotonic()
            ages = self.eyes.ages()
            blind = [cam for cam in self.kind.cameras
                     if now - self.eyes.wanted.get(cam, -1e9) < 3.0 and ages.get(cam, 1e9) > BLIND_S]
            if blind != self.blind:
                self.blind = blind
                self.touch()
            if self.busy is not None or self.closing or now - self.looked > LOOKED_S or now - last < LOOK_S:
                continue
            last = now
            try:
                status = self.client.state()
            except (NoAnswer, ServiceError) as exc:
                if self.busy is None:
                    self.host.lost = str(exc)
            else:
                if self.busy is None:
                    self.host.hear(status)
            now_says = json.dumps([self._arms(), self.host.lost, self._held(), self._moving()])
            if now_says != said:
                said = now_says
                self.touch()

    # -- stopping --------------------------------------------------------------------------------------
    def halt(self, body: dict | None = None) -> dict:
        """Stop the code, the motion that runs and whatever else moves this robot; waits until it stands still.  With ``hold`` no
        cell moves it afterwards before :meth:`.host.RealHost.go_on`."""
        host, until = self.host, time.monotonic() + STOP_S
        if host is None:
            return {"ok": False, "error": "not ready yet"}
        hold = bool((body or {}).get("hold"))
        if hold:
            host.hold("stop", "有人按了「停」。先看画面，没问题再按「继续」。",
                      "Stop was pressed. Look at the pictures; when all is well, press Go on.", log=False)
        moved = host.running is not None
        if self.busy is not None:
            super().halt()
            host.stop()
            while (host.running is not None or host.planning) and not host.lost and time.monotonic() < until:
                time.sleep(0.05)
        if host.running is None:  # ours has ended, if there was one: does anything else move it?
            try:
                host.hear(self.client.state())
                if going_on(host.status):
                    moved = True
                    host.settle(max(0.5, until - time.monotonic()))
            except (NoAnswer, ServiceError) as exc:
                host.lost = str(exc)
        still = not (host.running is not None or host.lost or going_on(host.status))
        self.touch()
        self._log({"kind": "stop", "hold": hold, "moved": moved, "still": still, "lost": host.lost})
        held = self._held() is not None
        if not still:
            why = host.lost or "the robot has not said yet that it stands still"
            return {"ok": False, "moving": None if host.lost else True, "held": held,
                    "error": f"Stop may NOT have got through ({why}): press the emergency stop at the robot",
                    "zh": "停止可能没有送到！请按机器人旁边的急停。", "en": "Stop may NOT have got through: press the emergency stop at the robot."}
        zh, en = ("已停下，手臂停在原处。", "Stopped: the arm holds where it is.") if moved else \
            ("已停，当时没有动作在进行。", "Stopped. Nothing was moving.")
        zh, en = (zh + "机器人已锁住：点「继续」之后代码才能让它动。", en + " The robot is held: no code moves it before Go on.") if held else \
            (zh + "机器人没有锁住：下一段代码还能让它动。", en + " The robot is NOT held: the next code can move it.")
        return {"ok": True, "moving": False, "held": held, "zh": zh, "en": en}

    def _answer(self, path: str, body: dict) -> tuple[int, dict]:
        if path != "/go_on":
            return super()._answer(path, body)
        takeover = body.get("takeover") is True
        with self.lock:
            if self.host is None or self.closing or self.phase != "ready" or self.busy is not None:
                return 409, {"ok": False, "error": "not ready or busy"}
            if takeover:
                self.host.halt.clear()
                self.busy = {"zh": "正在原位接管", "en": "Taking control in place", "takeover": True}
                self.touch()
        try:
            trouble = self.host.go_on(takeover=takeover)
        except (NoAnswer, ServiceError) as exc:
            return 409, {"ok": False, "error": str(exc), "zh": f"还不能继续：{exc}", "en": f"Not yet: {exc}"}
        finally:
            if takeover:
                with self.lock:
                    self.busy = None
            self.touch()
        if trouble:
            return 409, {"ok": False, "error": trouble[1], "zh": trouble[0], "en": trouble[1]}
        return 200, {"ok": True}

    # -- ending ----------------------------------------------------------------------------------------
    def finish(self, body: dict) -> tuple[int, dict]:
        done, note = body.get("done"), body.get("note") or ""
        if not isinstance(done, bool) or not isinstance(note, str):
            return 400, {"ok": False, "error": 'say how it went: {"done": true or false, "note": "what you saw"}; nobody else judges '
                         "what a real robot did"}
        status, answer = super().finish(body)
        if answer["ok"]:
            self.report = {"done": done, "note": note[:4000].encode("utf-8", "replace").decode()}
        return status, answer

    def _failure(self, exc: Exception) -> tuple[str, str]:
        self.ended = self.ended or "error"
        return super()._failure(exc)

    def _end(self, zh: str, en: str) -> None:
        self.ended = self.ended or ("finished" if (zh, en) == self.finished else "idle")
        super()._end(zh, en)

    def close(self, zh: str, en: str) -> None:
        """End the session now, from any thread: the arms stop where they are, and the code with them."""
        with self.lock:
            if self.closing or self.phase == "over":
                return
            self.closing, self.ended, self.ended_by = True, "closed", {"zh": zh, "en": en}
        if self.host is not None:
            self.host.close()
            until = time.monotonic() + CLOSE_S
            while self.host.running is not None and time.monotonic() < until:
                time.sleep(0.05)
        if self.kernel is not None:
            self.kernel.end_now()
        self._log({"kind": "ended_by", "why": en})

    def _conclude(self) -> dict:
        if self.host is not None and self.host.running is not None and not self.closing:
            self.host.settle(CLOSE_S)
        return {"robot": self.robot["name"], "kind": self.kind.name, "success": None, "ended": self.ended, "report": self.report,
                "steps": self._steps(), "moving": self.host is not None and self.host.running is not None}

    def _last_records(self) -> None:
        (self.folder / "ended.json").write_text(json.dumps({"ended": self.ended, "report": self.report, **(self.ended_by or {})},
                                                           ensure_ascii=False))
        super()._last_records()
        self.eyes.close()

    # -- what the page shows ---------------------------------------------------------------------------
    def state(self) -> dict:
        self.looked = time.monotonic()
        return super().state()

    def _task_json(self) -> dict:
        return {"task": {"name": self.robot["name"], "instruction": self.instruction, "description": self.description}}

    def _held(self) -> dict | None:
        trouble = trouble_of(self.host.status)
        if not trouble:
            return self.host.held
        return {"by": "fault", "zh": trouble[0], "en": trouble[1],
                "takeover": self.kind.name == "urai" and can_take_over(self.host.status)}

    def _arms(self) -> dict:
        out = {}
        for arm in self.host.arm_names:
            s = self.host.arm_status(arm)
            out[arm] = {"at": [round(v, 3) for v in s.at], "angles": [round(v) for v in s.angles], "gripper": round(s.gripper, 2),
                        "holding": s.holding is True, "closed": s.goal <= 0.05,
                        "width_cm": round(100 * s.width_m, 1) if s.width_m is not None else None,
                        "home": s.home_dist_m < 0.01 and s.home_turn_deg < 3.0}
        return out

    def _robot_json(self) -> dict:
        host, status = self.host, self.host.status
        facts = host.facts()
        start = {arm: f"({', '.join(f'{v:.2f}' for v in s['xyz'])})" for arm, s in host.start.items()}
        stood = ", ".join(start.values()) if len(start) == 1 else ", ".join(f"{arm} {at}" for arm, at in start.items())
        facts["zh"].append(f"home() 回到本次会话开始时的位置：{stood}")
        facts["en"].append(f"home() goes back to where the arms stood when this session began: {stood}")
        return {"robot": {"name": self.robot["name"], "kind": self.kind.name, "title": dict(zip(("zh", "en"), self.kind.title)),
                          "model": host.model["name"], "simulated": simulated(status), "read_only": read_only(status),
                          "can_move": not (refuses_motion(status) or self._held()), "speed_m_s": host.speed_m_s,
                          "table_z": host.model["table_z"]},
                "facts": facts, "axes": self.axes,
                "cams": [{"name": cam, "width": w, "height": h, "fixed": cam == self.kind.plan_camera}
                         for cam, (w, h) in host.sizes.items()],
                "arms": self._arms(), "step_s": 0.04, "moving": self._moving(), "held": self._held(), "lost": host.lost or None,
                "blind": self.blind, "ages": self.eyes.ages()}

    def _brief(self) -> dict:
        if self.host is None:
            return {}
        return {"moving": self._moving(), "held": bool(self._held()), "lost": bool(self.host.lost),
                "simulated": simulated(self.host.status), "read_only": read_only(self.host.status)}

    def _told(self) -> dict:
        return {"report": self.report, "ended": self.ended, "left_moving": self.host is not None and self.host.running is not None}


def main() -> None:
    folder = Path(os.environ["SKYRUA_BOARD_DIR"])
    robot = json.loads((folder / "robot.json").read_text())
    session = RobotSession(robot, folder, os.environ.pop("SKYRUA_ROBOT_TOKEN", ""),
                           float(os.environ.get("SKYRUA_IDLE_LIMIT_S") or 3600.0))

    def close(zh: str, en: str) -> None:
        threading.Thread(target=session.close, args=(zh, en), name="close", daemon=True).start()

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: close("会话被关闭", "the session was closed"))

    def follow_manager() -> None:
        while os.read(0, 1):  # not sys.stdin: its lock would trouble the interpreter's end
            pass
        session.close("看板停止了，会话随之结束", "the board has ended, and the session with it")

    threading.Thread(target=follow_manager, name="manager", daemon=True).start()
    session.run()
    time.sleep(1.5)  # for the answers on their way


if __name__ == "__main__":
    main()
