"""What the manager itself does for real robots (skyrua/board/manager.py, runs.py, real/robots.py): what the lobby is told of
them, here and on machines that come and go; starts that are refused; and Stop and Close when a robot's session does not do
it.  The sessions are processes of their own, against the two-arm stand-in."""

from __future__ import annotations

import json
import os
import signal
import socket
import threading
import time
from contextlib import contextmanager

import pytest

import fake_urai as F
from skyrua.board import manager as manager_module
from skyrua.board import runs as runs_module
from skyrua.board.manager import Peer, Server
from skyrua.real import robots as robots_module
from test_manager import KEY, robodojo  # noqa: F401 - a fixture
from test_robot_sessions import begin, board, meanwhile, until  # noqa: F401 - board is a fixture

FAR, BACK = "robot.goto('left', (0.45, 0.10, 0.10))", "robot.goto('left', (0.25, 0.10, 0.25))"


def urai(robot, **more) -> dict:
    return {"kind": "urai", "url": robot.serve(), "speed_m_s": 0.05, **more}


def going(robot) -> bool:
    return robot.execution["state"] in ("running", "cancelling", "planning")


def start(v, name="piper-x", goal="Lift the red block.", **more) -> tuple[int, dict]:
    code, answer, _ = v.ask("POST", "/api/start", {"robot": name, "instruction": goal, **more})
    return code, answer


def robot_of(v, name="piper-x", machine="here") -> dict:
    return next(r for r in v.get("/api/runs")["robots"] if (r["name"], r["machine"]) == (name, machine))


def away(peer) -> None:
    """Half a minute has passed since the peer was heard."""
    peer.seen_at -= 60.0


@contextmanager
def frozen(v, url):
    """The session's processes, as if they hung; whatever is left of them goes on afterwards."""
    group = v.machine.runs[url.split("/")[2]].note["pid"]
    os.killpg(group, signal.SIGSTOP)
    try:
        yield group
    finally:
        try:
            os.killpg(group, signal.SIGCONT)
        except ProcessLookupError:
            pass


@pytest.fixture
def moving(board):  # noqa: F811
    """A session in the middle of a long motion."""
    robot = F.FakeUrai()
    v = board({"piper-x": urai(robot)})
    url = begin(v, "piper-x")
    meanwhile(v, url, FAR)
    until(lambda: robot.execution["state"] == "running")
    time.sleep(0.3)
    assert going(robot) and robot.cancel_epoch == 0
    return v, url, robot


# -- what is told of the robots ----------------------------------------------------------------------
def test_one_request_says_how_the_robots_are(board, monkeypatch):  # noqa: F811
    """Also the first one: each robot's service is asked within it.  One that does not answer is waited for once."""
    monkeypatch.setattr(robots_module, "ASK_S", 0.2)
    plain, real = F.FakeUrai(), F.FakeUrai()
    real.name, real.motion_allowed = "AgileX PiPER-X dual arm", False
    real.execution = {"state": "running", "id": "theirs", "progress": 0.1}
    with socket.create_server(("127.0.0.1", 0)) as hole:  # it takes connections, and says nothing
        v = board({"plain": urai(plain), "real": urai(real), "off": {"kind": "franka", "url": "http://127.0.0.1:9"},
                   "hole": {"kind": "franka", "url": f"http://127.0.0.1:{hole.getsockname()[1]}"}})
        t0 = time.monotonic()
        there = {r["name"]: r for r in v.get("/api/runs")["robots"]}
        assert time.monotonic() - t0 < 2.0
        assert {k: there["plain"][k] for k in ("reachable", "simulated", "read_only", "moving")} == \
            {"reachable": True, "simulated": True, "read_only": False, "moving": False}
        assert there["real"]["simulated"] is False and there["real"]["read_only"] and there["real"]["moving"]
        assert there["off"]["reachable"] is False and there["off"]["error"] and there["hole"]["reachable"] is None
        for _ in range(3):
            t0 = time.monotonic()
            v.get("/api/runs")
            assert time.monotonic() - t0 < 0.8
        # after a while in which nobody has looked, what was known counts no more
        real.motion_allowed = True
        for robot in v.machine.robots.values():
            robot.looked, robot.heard = robot.looked - 100.0, robot.heard - 100.0
        assert robot_of(v, "real")["read_only"] is False


def test_a_machine_that_goes_away(board):  # noqa: F811
    """Its robots stay in the lobby, as out of reach; nobody says that nothing runs there; and it comes back."""
    robot = F.FakeUrai()
    lab = board({"piper-x": urai(robot, title="bench 1")}, name="lab")
    front = board({}, name="front", peers=[Peer("lab", f"http://127.0.0.1:{lab.port}", KEY)])
    peer = front.manager.peers["lab"]
    until(lambda: peer.seen)
    before = robot_of(front, machine="lab")
    assert before["reachable"] and before["simulated"] and before["run"] is None
    lab.server.shutdown()
    lab.server.server_close()
    until(lambda: peer.error)
    away(peer)
    for _ in range(2):  # the second time from what the first one left
        seen = front.get("/api/runs")
        told, machine = seen["robots"][0], next(m for m in seen["machines"] if m["name"] == "lab")
        assert told["reachable"] is False and "lab does not answer" in told["error"] and "simulated" not in told
        assert all(told[k] == before[k] for k in ("name", "machine", "kind", "title", "kind_title"))
        assert machine["error"] and machine["robodojo"] is False and seen["runs"] == []
    t0 = time.monotonic()
    code, answer = start(front)
    assert not answer["ok"] and "lab does not answer" in answer["en"] and "lab 没有应答" in answer["zh"] and time.monotonic() - t0 < 1.0
    assert "PiPER-X" in front.get("/api/prompt").decode()
    server = Server(("127.0.0.1", lab.port), lab.server.RequestHandlerClass)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        until(lambda: robot_of(front, machine="lab")["reachable"])
        assert begin(front, "piper-x").startswith("/s/lab_")
    finally:
        server.shutdown()


def test_two_machines_with_a_robot_of_the_same_name(board):  # noqa: F811
    """Nobody's robot is taken for another one: which machine is meant has to be said."""
    here, there = F.FakeUrai(), F.FakeUrai()
    lab = board({"piper-x": urai(there)}, name="lab")
    front = board({"piper-x": urai(here)}, name="front", peers=[Peer("lab", f"http://127.0.0.1:{lab.port}", KEY)])
    until(lambda: front.manager.peers["lab"].seen)
    _, answer = start(front)
    assert not answer["ok"] and "front, lab" in answer["en"] and "front、lab" in answer["zh"]
    assert front.machine.runs == lab.machine.runs == {}
    _, answer = start(front, machine="lab")
    assert answer["ok"] and answer["run"]["machine"] == "lab" and answer["url"].startswith("/s/lab_")
    _, answer = start(front, machine="front")
    assert answer["ok"] and answer["run"]["machine"] == "front"
    _, answer = start(front, machine="moon")
    assert not answer["ok"] and "on moon" in answer["en"]


def test_machines_without_robodojo_take_none_of_its_episodes(board, robodojo):  # noqa: F811
    lab = board({"piper-x": urai(F.FakeUrai())}, name="lab")
    dojo = board({}, name="dojo", robodojo=robodojo, max_runs=0, peers=[Peer("lab", f"http://127.0.0.1:{lab.port}", KEY)])
    peer = dojo.manager.peers["lab"]
    until(lambda: peer.seen)
    for _ in range(2):  # a full board says so, whatever else there is; also when the other machine has gone silent
        assert "dojo takes no further episode" in dojo.post("/api/start", {"task": "stack_blocks"})["error"]
        assert dojo.post("/api/start", {"task": "stack_blocks", "machine": "lab"})["error"] == "lab has no RoboDojo"
        away(peer)
    assert dojo.get("/api/prompt") == dojo.get("/api/prompt?kind=") and "PiPER-X" not in dojo.get("/api/prompt").decode()


def test_a_board_with_robots_only(board):  # noqa: F811
    """Asked for RoboDojo's things it says what there is."""
    one = board({"piper-x": urai(F.FakeUrai())})
    for body in ({}, {"task": "stack_blocks"}, {"task": "stack_blocks", "machine": "here"}):
        assert "piper-x" in one.post("/api/start", body)["error"]
    assert one.get("/api/prompt") == one.get("/api/prompt?kind=urai")
    assert one.get("/api/prompt?quick=1&lang=zh") == one.get("/api/prompt?kind=urai&quick=1&lang=zh")
    both = board({"piper-x": urai(F.FakeUrai()), "fr3": {"kind": "franka", "url": "http://127.0.0.1:9"}}, name="both")
    for path in ("/api/prompt", "/api/prompt?quick=1"):
        code, answer, _ = both.ask("GET", path)
        assert code == 400 and "?kind=urai (piper-x)" in answer["error"] and "?kind=franka (fr3)" in answer["error"]


# -- starting ----------------------------------------------------------------------------------------
def test_a_start_that_cannot_be_kept_leaves_the_robot_free(board, monkeypatch):  # noqa: F811
    lab = board({"piper-x": urai(F.FakeUrai())}, name="lab")
    front = board({}, name="front", peers=[Peer("lab", f"http://127.0.0.1:{lab.port}", KEY)])
    until(lambda: front.manager.peers["lab"].seen)

    def refused(words):
        for v in (lab, front):
            code, answer = start(v, goal="half of \ud83d" if words == "half a character" else "Try.")
            assert code == 400 and answer["ok"] is False and words in answer["en"] and answer["zh"] and answer["error"] == answer["en"]
            until(lambda: lab.machine.session_with("piper-x") is None)  # (a process that had begun takes a moment to end)
            until(lambda: robot_of(v, machine="lab")["run"] is None)

    refused("half a character")
    assert lab.machine.runs == {}

    def full(*args, **kw):
        raise OSError(28, "No space left on device")

    for what, where in (("_folder", runs_module.Machine), ("write_json", runs_module), ("Popen", runs_module.subprocess)):
        with monkeypatch.context() as m:
            m.setattr(where, what, full)
            refused("No space left on device")
    with monkeypatch.context() as m:  # it runs already when something fails: it is ended again
        m.setattr(runs_module.RobotRun, "_follow", property(full))
        refused("No space left on device")
    assert {r.phase() for r in lab.machine.runs.values()} == {"failed"} and not any(r.alive() for r in lab.machine.runs.values())
    begin(front, "piper-x")


def test_a_session_has_begun_once_it_was_connected(board):  # noqa: F811
    v = board({"away": {"kind": "franka", "url": "http://127.0.0.1:9"}, "piper-x": urai(F.FakeUrai())})
    url = start(v, "away")[1]["url"]
    until(lambda: v.get(url + "api/state")["run"]["phase"] == "failed")
    run = v.get(url + "api/state")["run"]
    assert run["begun"] is False and run["left_moving"] is False and run["why"]["zh"]
    url = begin(v, "piper-x")
    assert v.get(url + "api/state")["run"]["begun"] is True
    v.post(url + "api/stop")
    assert v.until(url, "stopped")["run"]["begun"] is True


def test_the_session_takes_two_threads(board, monkeypatch):  # noqa: F811
    """numpy would take every core; what the environment says counts."""
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MKL_NUM_THREADS", "5")
    v = board({"away": {"kind": "franka", "url": "http://127.0.0.1:9"}})
    run = v.machine.runs[start(v, "away")[1]["run"]["name"]]
    with open(f"/proc/{run.note['pid']}/environ", "rb") as f:
        env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
    assert (env[b"OMP_NUM_THREADS"], env[b"OPENBLAS_NUM_THREADS"], env[b"MKL_NUM_THREADS"]) == (b"2", b"2", b"5")


# -- pictures ----------------------------------------------------------------------------------------
def test_why_there_is_no_picture(board, monkeypatch):  # noqa: F811
    """What a live session answers reaches the page as it is, also by way of another machine."""
    lab = board({"piper-x": urai(F.FakeUrai())}, name="lab")
    front = board({}, name="front", peers=[Peer("lab", f"http://127.0.0.1:{lab.port}", KEY)])
    url, asked = begin(lab, "piper-x"), []
    assert front.ask("GET", url + "api/frame/head.jpg?any=1")[1][:2] == b"\xff\xd8"
    why = {"ok": False, "error": "no new picture of head"}

    def ask(method, path, body=None, timeout=30.0):
        asked.append(path)
        if path.startswith("/frame/right_wrist"):
            raise TimeoutError("timed out")
        return 503, json.dumps(why).encode(), "application/json"

    monkeypatch.setattr(lab.machine.runs[url.split("/")[2]], "ask", ask)
    for v in (lab, front):
        assert v.ask("GET", url + "api/frame/head.jpg?small=1&any=1")[:2] == (503, why)
        query = next(path for path in reversed(asked) if path.startswith("/frame/head")).partition("?")[2].split("&")
        assert "any=1" in query and "small=1" in query
        code, answer, _ = v.ask("GET", url + "api/frame/right_wrist.jpg")
        assert code == 502 and answer["ok"] is False and "does not answer" in answer["error"]
        code, answer, _ = v.ask("GET", url + "api/frame/external.jpg")
        assert code == 404 and "head, left_wrist, right_wrist" in answer["error"]


# -- stopping ----------------------------------------------------------------------------------------
def test_stop_reaches_the_robot_when_its_session_hangs(moving, monkeypatch):
    monkeypatch.setattr(manager_module, "HALT_S", 3.0)
    v, url, robot = moving
    with frozen(v, url):
        out, t0 = [], time.monotonic()
        threading.Thread(target=lambda: out.append(v.ask("POST", url + "api/halt", {"hold": True})[:2]), daemon=True).start()
        until(lambda: not going(robot), 3.0)  # before the session is given up
        assert not out
        until(lambda: out, 6.0)
        (code, answer), took = out[0], time.monotonic() - t0
        assert code == 200 and answer["ok"] and answer["moving"] is None and answer["held"] is None and took < 5.0
        assert "does not answer" in answer["en"] and "没有应答" in answer["zh"] and "emergency stop" in answer["en"]
        # a page that is opened now is told so, and does not wait long
        t0 = time.monotonic()
        s = v.get(url + "api/state?rev=-1&wait=0")
        assert s["run"]["phase"] == "running" and s["run"]["silent"] is True and time.monotonic() - t0 < 5.0
        def refused(*args):
            raise F.Conflict("no")

        for where, what, instead in ((robot, "cancel", refused),
                                     (v.machine.robots["piper-x"].client, "_ask", lambda *args: b"<html>")):
            with monkeypatch.context() as m:
                m.setattr(manager_module, "HALT_S", 0.3)
                m.setattr(where, what, instead)
                answer = v.post(url + "api/halt", {"hold": True})
            assert answer["ok"] is False and "did NOT get through" in answer["en"] and "没有送到" in answer["zh"]
    until(lambda: v.get(url + "api/state")["run"]["silent"] is False)


def test_a_session_that_answers_stops_its_robot_itself(moving, monkeypatch):
    v, url, robot = moving
    monkeypatch.setattr(runs_module.RobotRun, "halt", lambda self: pytest.fail("the manager steps in"))
    answer = v.post(url + "api/halt", {"hold": True})
    assert answer["ok"] and answer["moving"] is False and "holds where it is" in answer["en"] and not going(robot)
    assert v.ask("POST", url + "api/halt", {})[1]["ok"]


def test_closing_a_session_that_hangs(moving, monkeypatch):
    """Its arm is stopped long before its process is given up; meanwhile STOP is answered, and reaches the robot."""
    monkeypatch.setattr(runs_module.RobotRun, "patience_s", 5.0)
    v, url, robot = moving
    with frozen(v, url):
        v.post(url + "api/stop")
        stops = robot.cancel_epoch
        code, answer, _ = v.ask("POST", url + "api/halt", {"hold": True})
        assert code == 200 and answer["ok"] and "being closed" in answer["en"] and "正在关闭" in answer["zh"] and robot.cancel_epoch > stops
        until(lambda: not going(robot), 1.0)
        assert v.get(url + "api/state")["run"]["phase"] == "stopping"
        v.until(url, "stopped")
    begin(v, "piper-x", "Again.")


def test_the_arm_of_a_hanging_session_stops_soon_after_close(moving, monkeypatch):
    monkeypatch.setattr(runs_module.RobotRun, "patience_s", 5.0)
    v, url, robot = moving
    with frozen(v, url) as group:
        v.post(url + "api/stop")
        until(lambda: not going(robot), 3.5)
        assert runs_module.group_alive(group) and v.get(url + "api/state")["run"]["phase"] == "stopping"
        s = v.until(url, "stopped")
    assert s["run"]["left_moving"] is False


def test_closing_on_a_full_disk(moving, monkeypatch):
    v, url, robot = moving

    def full(*args):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(runs_module, "write_json", full)
        assert v.post(url + "api/stop")["ok"]
        until(lambda: not going(robot), 3.0)
        v.until(url, "stopped")
    begin(v, "piper-x", "Again.")


def test_what_a_killed_session_leaves_moving_is_stopped(moving):
    """Though the note of the motion was cut off as it was written; and the robot counts as in use until it is known to stand
    still, whatever nonsense its service answers meanwhile."""
    v, url, robot = moving
    run = v.machine.runs[url.split("/")[2]]
    status, robot.status = robot.status, lambda body=None: {"execution": None}
    with frozen(v, url) as group:
        (run.dir / "moving").write_text("")
        os.killpg(group, signal.SIGKILL)
        until(lambda: v.get(url + "api/state")["run"]["phase"] == "failed")
        until(lambda: not going(robot), 3.0)
        time.sleep(0.5)
        assert v.get(url + "api/state")["run"]["left_moving"] is True
        _, answer = start(v)
        assert not answer["ok"] and "still being stopped" in answer["en"] and "还在停" in answer["zh"] and "url" not in answer
    robot.status = status
    until(lambda: not v.get(url + "api/state")["run"]["left_moving"])
    begin(v, "piper-x", "Again.")
