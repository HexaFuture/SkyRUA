"""One episode driven by cells of Python (skyrua/board/worker.py).

It runs against a FakeTable whose boxes can be picked up and put down: the same episode loop, sandboxed kernel and
HTTP server as with RoboDojo."""

from __future__ import annotations

import http.client
import json
import re
import threading
import time

import numpy as np
import pytest

from fakes import Box, FakeTable, drive
from skyrua.board import prompt
from skyrua.board.worker import clip
from skyrua.kernel import host as host_module
from skyrua.motion.chain import slide
from skyrua.robot.host import CALLS as TAKEN
from skyrua.robot.proxy import Robot
from skyrua.state import parse_obs
from skyrua.vision.cameras import cameras_for
from skyrua.world import ARMS, GAP0, GAP_PER_UNIT, GRASP_REACH, TABLE_Z
from skyrua.xpl.adapter import PolicyHost

CALLS = ["camera", "goto", "gripper", "home", "image", "look", "state", "task", "to_pixel", "to_world", "wait"]
RED, BLUE = (200, 40, 40), (40, 60, 200)


class CarryTable(FakeTable):
    """A FakeTable whose hands close on boxes, carry them and set them down on what is below."""

    def __init__(self, boxes, **kw):
        super().__init__(boxes, **{"step_limit": 2000, **kw})
        self.held: dict[str, tuple] = {}
        self.presses = 0  # of the button, each down to its stop and let go again
        self.button: Box | None = None
        self.down = False
        self.deepest = 0.0  # how far beyond the stop the arm was asked to go
        self.goal = lambda: False  # when the task is complete

    def hand(self, arm):
        return slide(self.chains[arm].flange(self.q[arm]), GRASP_REACH)

    def apply(self, action):
        goal = {arm: float(action[f"{arm}_ee_joint_state"][0]) for arm in ARMS}
        before = {arm: self.q[arm].copy() for arm in ARMS}
        super().apply(action)
        if self.button is not None:
            self.press(before, action)
        for arm in ARMS:
            pose = self.hand(arm)
            if arm in self.held:
                box, grasp, width = self.held[arm]
                if goal[arm] > 0.05:
                    self.held.pop(arm)
                    self.drop(box)
                    continue
                self.grip[arm] = (width - GAP0) / GAP_PER_UNIT
                moved = pose @ np.linalg.inv(grasp[0])
                box.center = tuple((moved @ np.append(grasp[1], 1.0))[:3])
                box.yaw_deg = grasp[2] + float(np.degrees(np.arctan2(moved[1, 0], moved[0, 0])))
            elif goal[arm] <= 0.05:
                for box in self.boxes:
                    gap = np.abs(pose[:3, 3] - np.asarray(box.center))
                    if gap[:2].max() < 0.5 * max(box.size[:2]) and gap[2] < 0.5 * box.size[2] + 0.005 and box is not self.button:
                        width = min(box.size[:2])
                        if self.grip[arm] * GAP_PER_UNIT + GAP0 <= width + 0.02:
                            self.held[arm] = (box, (pose.copy(), np.asarray(box.center, float), box.yaw_deg), width)
                        break
        self.success = self.success or self.goal()

    def press(self, before, action):
        """The button stops a hand whose tips are 4 mm below its top."""
        top = self.button.center[2] + 0.5 * self.button.size[2]
        height = lambda arm, q: slide(self.chains[arm].flange(q), GRASP_REACH)[:3, 3] - (0, 0, 0.0126 + top - 0.004)
        touched = False
        for arm in ARMS:
            at = height(arm, self.q[arm])
            if np.abs(at[:2] - self.button.center[:2]).max() > 0.5 * self.button.size[0] or at[2] > 0.0005:
                continue
            touched = True
            self.deepest = max(self.deepest, -height(arm, np.asarray(action[f"{arm}_arm_joint_state"], float))[2])
            free, blocked = before[arm], self.q[arm]
            for _ in range(12):
                middle = 0.5 * (free + blocked)
                free, blocked = (middle, blocked) if height(arm, middle)[2] > 0 else (free, middle)
            self.q[arm] = free
        self.presses += touched and not self.down
        self.down = touched

    def drop(self, box):
        below = TABLE_Z
        for other in self.boxes:
            if other is box or other in [h[0] for h in self.held.values()]:
                continue
            if all(abs(box.center[i] - other.center[i]) < 0.5 * (box.size[i] + other.size[i]) for i in (0, 1)) \
                    and other.center[2] < box.center[2]:
                below = max(below, other.center[2] + 0.5 * other.size[2])
        box.center = (box.center[0], box.center[1], below + 0.5 * box.size[2])


def cube(x, y, color, size=0.04, yaw=0.0, z=None, height=None):
    h = height or size
    return Box("cube", (x, y, (z or TABLE_Z) + h / 2), (size, size, h), yaw, color)


class Session:
    """An episode running in threads, driven over HTTP like the page does."""

    def __init__(self, table, tmp_path, monkeypatch, **cfg):
        monkeypatch.setenv("SKYRUA_BOARD_DIR", str(tmp_path))
        self.table = table
        self.host = PolicyHost({"poll_s": 0.5, "result_dir": str(tmp_path / "records"), **cfg})
        self.verdict = None
        self.thread = threading.Thread(target=self._drive, daemon=True)
        self.thread.start()
        end = time.time() + 30
        while not (tmp_path / "worker.json").exists():
            assert time.time() < end, "the episode did not come up"
            time.sleep(0.05)
        self.link = json.loads((tmp_path / "worker.json").read_text())

    def _drive(self):
        self.verdict = drive(self.table, self.host, timeout_s=300)

    def ask(self, method, path, body=None, token=None):
        c = http.client.HTTPConnection("127.0.0.1", self.link["port"], timeout=60)
        c.request(method, path, None if body is None else json.dumps(body), {"X-Board-Token": token or self.link["token"]})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if (r.getheader("Content-Type") or "").startswith("application/json") else data)

    def state(self):
        return self.ask("GET", "/state")[1]

    def run(self, code):
        status, answer = self.ask("POST", "/code", {"code": code})
        assert status == 200, answer
        return answer

    def idle(self, timeout=20):
        end = time.time() + timeout
        while self.state()["busy"] and time.time() < end:
            time.sleep(0.02)
        assert self.state()["busy"] is None

    def pixel(self, xyz, cam="head"):
        x, y = cameras_for(parse_obs(self.table.obs(), 0))[cam].pixel(xyz)
        return round(float(x), 1), round(float(y), 1)


@pytest.fixture
def session(tmp_path, monkeypatch):
    made = []

    def make(boxes, **cfg):
        s = Session(CarryTable(boxes), tmp_path, monkeypatch, **cfg)
        made.append(s)
        return s

    yield make
    for s in made:
        if s.thread.is_alive():
            s.ask("POST", "/halt")
            time.sleep(0.1)
            s.ask("POST", "/finish")
            s.thread.join(20)


def test_the_calls(session):
    """What the code sees as robot, what the host takes, and what it answers to anything else."""
    assert [c for c in dir(Robot) if not c.startswith("_")] == CALLS == sorted(TAKEN)
    s = session([cube(-0.2, -0.15, RED)])
    assert s.run("print([c for c in dir(robot) if not c.startswith('_')])")["output"] == str(CALLS)
    assert "AttributeError" in s.run("robot.grasp")["error"]
    assert "robot has no 'act'" in s.run("robot._call('act', (), {})")["error"]
    assert "TypeError" in s.run("robot.look('head', masks=[1])")["error"]
    assert "TypeError" in s.run("robot._call('look', (), {'masks': [1]})")["error"]
    assert "takes no function" in s.run("robot.goto('left', print.__call__ and (lambda: 1))")["error"]
    assert s.run("robot.image('head').shape")["output"] == "(480, 640, 3)" and "focal" in s.run("robot.camera()")["output"]


def test_pick_and_place_and_the_end(session, tmp_path):
    """The red block onto the blue one with the plain calls; the episode ends by itself when that is done."""
    red, blue = cube(0.22, -0.2, RED), cube(0.1, -0.05, BLUE, size=0.05)
    s = session([red, blue])
    s.table.goal = lambda: red.center[2] > TABLE_Z + 0.06 and not s.table.held
    a, b = s.pixel((0.22, -0.2, TABLE_Z + 0.04)), s.pixel((0.1, -0.05, TABLE_Z + 0.05))
    seen = s.run(f"a = robot.to_world('head', {a}, z=0.805)\nb = robot.to_world('head', {b}, z=0.815)\n"
                 "print(a, b)\nrobot.to_pixel(a, 'head')")
    assert seen["ok"] and seen["steps"] == 0 and "Spot (0.22" in seen["output"], seen
    assert np.allclose(eval(seen["output"].splitlines()[-1]), a, atol=0.2)
    up = s.run("print(robot.goto('right', (a[0], a[1], 0.88), pitch=90, yaw=0, grip='open'))\n"
               "print(robot.goto('right', (a[0], a[1], 0.785)))\ng = robot.gripper('right', 'close')\nprint(g)\n"
               "print(robot.goto('right', by=(0, 0, 0.1)))\ng.holding")
    assert up["ok"] and up["output"].splitlines()[-1] == "True" and up["steps"] > 20 and up["steps_used"] == up["steps"], up
    assert s.state()["arms"]["right"]["holding"] and s.state()["arms"]["right"]["width_cm"] == pytest.approx(4, abs=0.2)
    last = s.run("robot.goto('right', (b[0], b[1], 0.885))\nrobot.goto('right', (b[0], b[1], 0.84))\n"
                 "robot.gripper('right', 'open')\nprint('not reached')")
    assert "EpisodeOver" in last["error"] and "not reached" not in last["output"]
    assert last["phase"] == "over" and last["verdict"] == {"success": True, "score": 100.0}
    assert np.hypot(red.center[0] - 0.1, red.center[1] + 0.05) < 0.008
    s.thread.join(20)
    result = json.loads((next((tmp_path / "records").iterdir()) / "result.json").read_text())
    assert result["success"] is True and result["score"] == 100.0 and result["cells"] == 3


def test_cells(session, tmp_path):
    """Variables stay, the last expression is shown, an error stops the cell, and all of it is recorded."""
    s = session([cube(-0.2, -0.15, RED)])
    first = s.run("x = 3\nprint(robot.state().left.gripper)\nx + 1")
    assert first["ok"] and first["output"].split() == ["1.0", "4"] and first["steps"] == 0
    assert s.run("x")["output"] == "3"
    lost = s.run("robot.goto('left', (2, 2, 2))\nprint('not reached')")
    assert not lost["ok"] and "NotExecuted" in lost["error"] and "not reached" not in lost["output"]
    assert "SyntaxError" in s.run("print(")["error"]
    assert "TypeError" in s.run("robot.goto()")["error"]
    long = s.run("print('y' * 40000)")["output"]
    assert len(long) < 17_000 and "characters cut" in long and clip("short") == "short"
    half = s.run("print('half a pair: \\ud800')")  # no text that UTF-8 can hold
    assert half["ok"] and half["output"] == "half a pair: \ud800"
    got = s.ask("GET", "/cells")[1]["cells"]
    assert [c["n"] for c in got] == [1, 2, 3, 4, 5, 6, 7] and not got[-1]["running"]
    record = next((tmp_path / "records").iterdir())
    assert (record / "cells" / "001.py").read_text().startswith("x = 3")


def test_pictures(session):
    """What robot.look took comes with the answer; a click on it finds the camera's pixel."""
    s = session([cube(-0.2, -0.15, RED)])
    one = s.run("robot.look('head', crop=(300, 200, 400, 275), zoom=4)")["pictures"][0]
    assert (one["cam"], one["x0"], one["y0"], one["zoom"], one["width"]) == ("head", 300, 200, 4.0, 400)
    code, jpeg = s.ask("GET", f"/picture/{one['n']}.jpg")
    assert code == 200 and jpeg[:2] == b"\xff\xd8" and one["url"].endswith(f"/api/picture/{one['n']}.jpg")
    three = s.run("robot.look('all')\nrobot.look('all', tile=True, grid=True)")["pictures"]
    assert [p.get("cam") for p in three] == ["head", "left_wrist", "right_wrist", None]
    assert s.ask("GET", "/picture/99.jpg")[0] == 404


def test_a_button_is_pressed_by_plain_code(session):
    button = cube(0.2, -0.15, RED, size=0.05, height=0.025)
    s = session([button])
    s.table.button = button
    ran = s.run("""robot.gripper('right', 'close')
robot.goto('right', (0.2, -0.15, 0.86), pitch=90, yaw=0)
for _ in range(3):
    robot.goto('right', (0.2, -0.15, 0.79 + 0.005), contact=True)
    robot.goto('right', (0.2, -0.15, 0.83))""")
    assert ran["ok"], ran
    assert s.table.presses == 3 and s.table.deepest < 0.013 and s.state()["arms"]["right"]["closed"]


@pytest.mark.parametrize("code", ["for _ in range(50):\n    robot.wait(200)", "kept = 5\nwhile True:\n    pass"])
def test_code_is_stopped(session, code):
    """Stop ends a cell in a motion, and one that only computes; the next one runs, with the variables."""
    s = session([cube(-0.2, -0.15, RED)])
    assert not s.ask("POST", "/halt")[1]["ok"]
    assert s.ask("POST", "/code", {"code": code, "wait": False})[1] == {"ok": True, "cell": 1}
    time.sleep(2.5)
    t0 = time.time()
    assert s.ask("POST", "/halt")[1]["ok"]
    s.idle()
    cell = s.ask("GET", "/cells")[1]["cells"][-1]
    assert time.time() - t0 < 5 and cell["error"].startswith("Stopped"), cell
    after = s.run("print(robot.home().ok)" + ("; print(kept)" if "kept" in code else ""))
    assert after["ok"] and after["output"].startswith("True"), after


def test_the_verdict_is_kept_under_code_that_catches_everything(session, tmp_path, monkeypatch):
    """The episode ends (here: no steps are left) while the code goes on: the result is recorded all the same."""
    monkeypatch.setattr(host_module, "GRACE_S", 1.0)
    s = session([cube(-0.2, -0.15, RED)], wrap_up_s=15.0)
    s.table.step_limit = 60
    s.ask("POST", "/code", {"code": "while True:\n    try:\n        robot.wait(50)\n    except:\n        pass", "wait": False})
    s.thread.join(40)
    assert not s.thread.is_alive()
    record = next((tmp_path / "records").iterdir())
    assert json.loads((record / "result.json").read_text())["steps"] == 60
    cell = json.loads((record / "cells.jsonl").read_text().splitlines()[-1])
    assert cell["error"].startswith("EpisodeOver") and cell["restarted"]


def test_stop_under_code_that_catches_everything(session, monkeypatch):
    monkeypatch.setattr(host_module, "GRACE_S", 1.0)
    s = session([cube(-0.2, -0.15, RED)])
    s.run("kept = 5")
    s.ask("POST", "/code", {"code": "while True:\n    try:\n        robot.wait(50)\n    except:\n        pass", "wait": False})
    time.sleep(1.0)
    s.ask("POST", "/halt")
    s.idle()
    assert "all variables are lost" in s.ask("GET", "/cells")[1]["cells"][-1]["error"]
    assert "NameError" in s.run("kept")["error"]


def test_one_cell_at_a_time(session):
    s = session([cube(-0.2, -0.15, RED)])
    assert s.ask("POST", "/code", {"code": "robot.wait(150)\nprint('done')", "wait": False})[1]["ok"]
    for path, body in (("/code", {"code": "1"}), ("/code", {"code": "1", "wait": False}), ("/finish", {})):
        status, answer = s.ask("POST", path, body)
        assert status == 409 and not answer["ok"] and "still running" in answer["error"], (path, answer)
    busy = s.state()["busy"]
    assert busy is None or busy["cell"] == 1 and busy["zh"] and busy["en"]
    s.idle()
    cells = s.ask("GET", "/cells")[1]["cells"]
    assert len(cells) == 1 and cells[0]["output"] == "done" and cells[0]["steps"] == 150
    for body in ({}, {"code": "  "}, {"code": 5}, {"code": "1", "timeout_s": "soon"}):
        assert s.ask("POST", "/code", body)[0] == 400, body
    # an answer that does not wait to the end
    answer = s.ask("POST", "/code", {"code": "import time\ntime.sleep(3)\nprint(7)", "timeout_s": 0.5})[1]
    assert not answer["finished"] and not answer["ok"] and answer["cell"] == 2
    s.idle()
    assert s.ask("GET", "/cells")[1]["cells"][-1]["output"] == "7"


def test_state_frames_and_finish(session, tmp_path):
    s = session([cube(-0.2, -0.15, RED)], step_limit=550)
    state = s.state()
    assert state["task"]["instruction"] and state["steps"] == 0 and state["step_limit"] == 550
    left = state["arms"]["left"]
    assert left["home"] and left["angles"] == [0, 0, 0] and left["gripper"] == 1.0 and not left["holding"]
    full, small = s.ask("GET", "/frame/head.jpg"), s.ask("GET", "/frame/head.jpg?small=1&fast=1")
    assert full[0] == small[0] == 200 and full[1][:2] == small[1][:2] == b"\xff\xd8" and len(small[1]) < len(full[1])
    assert s.ask("GET", "/frame/nothing.jpg")[0] == 404 and s.ask("GET", "/nonsense")[0] == 404
    assert s.ask("GET", "/state", token="wrong")[0] == 403 and s.ask("POST", "/code", {"code": "1"}, token="wrong")[0] == 403
    rev = state["rev"]
    threading.Timer(0.5, s.ask, ("POST", "/code", {"code": "1"})).start()
    t0 = time.time()
    assert s.ask("GET", f"/state?rev={rev}&wait=10")[1]["rev"] > rev and time.time() - t0 < 5
    s.idle()
    brief = s.ask("GET", "/brief")[1]
    assert brief["phase"] == "ready" and brief["cells"] == 1 and brief["idle_s"] <= 5
    assert s.ask("POST", "/finish")[1] == {"ok": True}
    s.thread.join(20)
    assert not s.thread.is_alive()
    record = next((tmp_path / "records").iterdir())
    assert json.loads((record / "result.json").read_text())["success"] is False
    final = json.loads((record / "final_state.json").read_text())
    assert final["phase"] == "over" and final["verdict"]["success"] is False and "Finish" in final["ended_by"]["en"]


def test_an_episode_without_code_ends(session, tmp_path):
    s = session([cube(-0.2, -0.15, RED)], idle_limit_s=1.0)
    s.thread.join(20)
    assert not s.thread.is_alive()
    final = json.loads((next((tmp_path / "records").iterdir()) / "final_state.json").read_text())
    assert "no code was run" in final["ended_by"]["en"]


def test_prompts():
    """The prompt and the quick reference name every call, and no other; the manual every request."""
    for text in (prompt.full(), prompt.quick("zh"), prompt.quick("en")):
        assert set(re.findall(r"robot\.([a-z_]+)", text)) == set(CALLS), text[:60]
    for lang in ("zh", "en"):
        manual = prompt.manual(lang, 45)
        for name in ("/api/start", "/api/task?name=", "/api/prompt", "/api/state", "/api/frame/", "/api/code", "/api/cells", "/api/halt",
                     "/api/finish", "X-Board-Key", *CALLS):
            assert name in manual, name
        assert "45" in manual and "{" not in manual.split("```")[0]
