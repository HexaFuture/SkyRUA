"""Sessions with real robots through the manager (skyrua/real/session.py, robots.py, board/runs.py): each in a process of its
own, as on the board, against the two-arm stand-in and the FR3's simulator."""

from __future__ import annotations

import json
import os
import re
import resource
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import fake_urai as F
from skyrua.board.manager import Peer
from skyrua.kernel.host import Stop
from skyrua.real.client import Client, NoAnswer
from skyrua.real.host import RealHost
from skyrua.real.kinds import KINDS
from skyrua.real.observation import Observation
from skyrua.real.robots import robots_of
from test_franka import served
from test_manager import KEY, Visitor, robodojo  # noqa: F401 - a fixture

ROOT = Path(__file__).resolve().parents[1]
CATCH_ALL = "while True:\n    try:\n        {}\n        {}\n    except BaseException as e:\n        print('caught', type(e).__name__)"


class Bench:
    """What a test of one kind of robot needs: its service, and motions that take a while."""

    def __init__(self, name, url, arms, stops, far, back):
        self.name, self.url, self.arms, self.stops, self.far, self.back = name, url, arms, stops, far, back

    def running(self) -> bool:
        return self.state()["execution"]["state"] in ("running", "cancelling", "planning")

    def elsewhere(self) -> None:
        """Another program moves the first arm, slowly and to its left."""
        other, kind, arm = Client(self.url), KINDS[kind_of(self)], self.arms[0]
        seen, stops = other.observe(kind.cameras[kind.plan_camera]), other.state()["cancel_epoch"]
        there = seen["arms"][arm]
        to = {"primitive": "goto", "xyz": np.add(there["xyz"], (0.0, 0.1, 0.0)).tolist(), "rpy_deg": there["rpy_deg"],
              "motion": "line", "speed_m_s": 0.04}
        other.execute(other.plan(other.draft(seen["id"], {arm: to}), stops)["id"], stops)
        assert self.running()


@pytest.fixture(params=["urai", "franka"])
def bench(request):
    if request.param == "urai":
        robot = F.FakeUrai()
        it = Bench("piper-x", robot.serve(), ["left", "right"], lambda: robot.cancel_epoch,
                   "robot.goto('left', (0.45, 0.10, 0.10))", "robot.goto('left', (0.25, 0.10, 0.25))")
        it.state, it.it = robot.status, robot
        yield it
    else:
        with served(time_scale=1.0) as (url, service, driver):
            it = Bench("fr3", url, ["arm"], lambda: service.cancel_epoch,
                       "robot.goto((0.50, 0.20, 0.25))", "robot.goto((0.40, 0.0, 0.40))")
            it.state, it.it = service.state, service
            yield it


@pytest.fixture
def board(tmp_path, monkeypatch):
    made = []
    for name in ("URAI_TOKEN", "FRANKA_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    def make(robots: dict, name="here", robodojo=None, **kw):  # noqa: F811
        path = tmp_path / f"robots_{name}.json"
        path.write_text(json.dumps(robots))
        made.append(Visitor(robodojo, tmp_path / f"results_{name}", name=name, robots=robots_of(str(path)), **kw))
        return made[-1]

    yield make
    for v in made:
        v.server.shutdown()
        for run in v.machine.active():
            run.end("the test is over")


def kind_of(bench) -> str:
    return "urai" if bench.name == "piper-x" else "franka"


def entry(bench, **more) -> dict:
    return {bench.name: {"kind": kind_of(bench), "url": bench.url, "speed_m_s": 0.05, **more}}


def begin(v, name, goal="Lift the red block.", phase="running"):
    answer = v.post("/api/start", {"robot": name, "instruction": goal})
    assert answer["ok"], answer
    url = answer["url"]
    v.until(url, phase)
    return url


def until(what, timeout=10.0):
    end = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < end, "it did not come to pass"
        time.sleep(0.01)


def meanwhile(v, url, code):
    out = []
    thread = threading.Thread(target=lambda: out.append(v.run(url, code)), daemon=True)
    thread.start()

    def give(timeout=15.0):
        thread.join(timeout)
        assert out, "the code goes on"
        return out[0]

    return give


def test_a_session_from_start_to_finish(board, bench, tmp_path):
    v = board(entry(bench))
    for goal in ("", "   ", 3):
        assert v.post("/api/start", {"robot": bench.name, "instruction": goal})["ok"] is False
    url = begin(v, bench.name)
    again = v.post("/api/start", {"robot": bench.name, "instruction": "Something else."})
    assert again["ok"] is False and again["url"] == url and "in use" in again["error"]
    s = v.get(url + "api/state")
    about = s["board"]["robot"]
    assert about["kind"] == kind_of(bench) and about["simulated"] and not about["read_only"] and about["can_move"]
    assert list(s["board"]["arms"]) == bench.arms and s["board"]["task"]["instruction"] == "Lift the red block."
    assert [c["name"] for c in s["board"]["cams"]] == list(KINDS[kind_of(bench)].cameras)
    assert s["board"]["axes"]["x"] == "right" and s["board"]["facts"]["zh"] and s["run"]["instruction"] == "Lift the red block."
    main = s["board"]["cams"][0]["name"]
    for cam in KINDS[kind_of(bench)].cameras:
        until(lambda: v.ask("GET", url + f"api/frame/{cam}.jpg")[1][:2] == b"\xff\xd8")
    first = v.run(url, f"x = 3\nprint(robot)\nprint(robot.state())\nrobot.look('{main}', grid=True)")
    assert not first["error"] and "gripper open 1.00" in first["output"] and len(first["pictures"]) == 1
    move = v.run(url, f"m = {bench.far}\nprint(m.ok, x)")
    assert move["output"].startswith("True 3")
    here = v.get(url + "api/state")["board"]
    assert here["steps"] > 0 and here["moving"] is False and here["held"] is None
    assert "os" in v.run(url, "import os")["error"]  # the code is shut in, as on RoboDojo

    code, answer, _ = v.ask("POST", url + "api/finish", {"note": "no word on how it went"})
    assert code == 400 and "done" in answer["error"]
    assert v.post(url + "api/finish", {"done": False, "note": "the block fell"})["ok"]
    s = v.until(url, "over")
    assert s["run"]["report"] == {"done": False, "note": "the block fell"} and "success" in s["run"]
    folder = next((tmp_path / "results_here").iterdir())
    until(lambda: (folder / "ended.json").exists())
    assert json.loads((folder / "ended.json").read_text())["ended"] == "finished" and not (folder / "moving").exists()
    assert json.loads(next(folder.glob("*/result.json")).read_text())["success"] is None
    until(lambda: v.get("/api/runs")["robots"][0]["run"] is None)
    assert v.post(url + "api/stop", {})["ok"] in (True, False)  # it is over: nothing happens
    url = begin(v, bench.name, "Again.")
    v.post(url + "api/stop")
    v.until(url, "stopped")


def test_stop_holds_the_robot_until_somebody_goes_on(board, bench):
    v = board(entry(bench))
    url = begin(v, bench.name)
    give = meanwhile(v, url, CATCH_ALL.format(bench.far, bench.back))  # the code catches all that can be caught
    until(bench.running)
    time.sleep(0.4)
    assert v.get(url + "api/state")["board"]["moving"]
    begun = time.monotonic()
    answer = v.post(url + "api/halt", {"hold": True})
    assert answer["ok"] and "已锁住" in answer["zh"] and "holds where it is" in answer["en"] and "is held" in answer["en"]
    assert time.monotonic() - begun < 2.0
    assert not bench.running() and answer["held"]
    cell = give()  # it says what has to be done before the next one moves anything
    assert "Stop was pressed" in cell["error"] and "press Go on" in cell["error"] and cell["held"]
    s = v.get(url + "api/state")["board"]
    assert s["held"]["by"] == "stop" and not s["robot"]["can_move"]
    refused = v.run(url, f"print({bench.back})")
    assert refused["error"].count("press Go on") == 1 and refused["held"] and not bench.running()
    assert "reachable" in v.run(url, f"print({bench.back[:-1]}, dry_run=True))")["output"]
    assert v.post(url + "api/go_on")["ok"] and v.get(url + "api/state")["board"]["held"] is None
    assert v.run(url, f"print(({bench.back}).ok)")["output"].startswith("True")
    stops = bench.stops()
    still = v.post(url + "api/halt", {})  # nothing moves, and nobody is to be held: that is said
    assert still["ok"] and "Nothing was moving" in still["en"] and "NOT held" in still["en"] and "没有锁住" in still["zh"]
    assert still["held"] is False and v.get(url + "api/state")["board"]["held"] is None
    after = v.run(url, f"print({bench.far})")
    assert bench.stops() == stops and not after["error"] and after["held"] is False


@pytest.mark.parametrize("code", [None, "import time\nfor _ in range(400): time.sleep(0.05)", "while True: robot.state()"])
def test_stop_reaches_what_another_program_moves(board, bench, code):
    """Whatever the session does itself just then."""
    v = board(entry(bench))
    url = begin(v, bench.name)
    give = meanwhile(v, url, code) if code else None
    until(lambda: bool(v.get(url + "api/state")["board"]["busy"]) == bool(code))
    bench.elsewhere()
    answer = v.post(url + "api/halt", {"hold": True})
    assert answer["ok"] and "holds where it is" in answer["en"] and answer["moving"] is False and not bench.running()
    assert give is None or "Stop was pressed" in give()["error"]
    assert v.post(url + "api/go_on")["ok"] and v.run(url, f"print(({bench.back}).ok)")["output"].startswith("True")


def test_a_cell_that_catches_everything_is_told_why_it_was_stopped(board, bench):
    v = board(entry(bench))
    url = begin(v, bench.name)
    (bench.it if kind_of(bench) == "urai" else bench.it.driver).fail_at = 0.3
    cell = v.run(url, f"try:\n    {bench.far}\nexcept BaseException:\n    print('that did not work')")
    assert "ended on the way" in cell["error"] and "press Go on" in cell["error"] and cell["held"]
    if kind_of(bench) == "franka":
        assert "recover" in cell["error"]


@pytest.mark.parametrize("end", ["api/halt", "api/stop"])
def test_a_full_disk_keeps_no_arm_moving(board, bench, tmp_path, end):
    v = board(entry(bench))
    url = begin(v, bench.name)
    meanwhile(v, url, CATCH_ALL.format(bench.far, bench.back))
    until(bench.running)
    time.sleep(0.3)
    pid = json.loads((next((tmp_path / "results_here").iterdir()) / "run.json").read_text())["pid"]
    resource.prlimit(pid, resource.RLIMIT_FSIZE, (0, resource.prlimit(pid, resource.RLIMIT_FSIZE)[1]))  # it writes nothing more
    assert v.post(url + end, {"hold": True})["ok"]
    until(lambda: not bench.running(), 3.0)
    end = time.time() + 25  # the code has 10 s to end by itself
    while v.get(url + "api/state")["run"]["phase"] in ("running", "stopping"):
        assert time.time() < end and not bench.running()
        time.sleep(0.1)


def test_a_link_that_is_gone_for_longer_than_the_watch(monkeypatch):
    """The FR3's service stops what nobody follows, and the cell hears that it was the link and not a person."""
    monkeypatch.setattr("skyrua.real.client.WATCH_S", 0.5)
    with served(time_scale=1.0) as (url, service, _):
        host, out = RealHost(Client(url), KINDS["franka"], "Try."), []

        def work():
            try:
                host.dispatch("goto", ("arm", (0.50, 0.20, 0.25)), {})
            except Stop as exc:
                out.append(str(exc))

        host.begin()
        threading.Thread(target=work, daemon=True).start()
        until(lambda: service.state()["execution"]["state"] == "running")

        def gone(*args):
            raise NoAnswer("the robot's service does not answer")

        host.client._ask = gone
        until(lambda: host.lost)
        until(lambda: service.state()["execution"]["state"] == "cancelled")
        del host.client._ask
        until(lambda: out)
        assert "lost for more than 0.5 s" in out[0] and host.held["by"] == "fault" and not host.lost


def test_pictures_show_how_things_stand(board, bench, tmp_path):
    """One that is asked for, and the records' before a cell and at the end, though nobody has the page open."""
    v = board(entry(bench, speed_m_s=0.3))
    url = begin(v, bench.name)
    cams, service = KINDS[kind_of(bench)].cameras, Client(bench.url)
    main = next(iter(cams))

    def differ(jpeg, cam):
        """How many pixels show something else than the camera sees now."""
        shown = cv2.cvtColor(cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        here = Observation.from_packet(service.observe(cams[cam]), cam).view.image
        return int((np.abs(shown.astype(int) - here).max(-1) > 60).sum())

    few, many = (8, 16) if kind_of(bench) == "urai" else (40, 4000)  # (its hands are a few pixels wide)
    _, first, _ = v.ask("GET", url + f"api/frame/{main}.jpg")
    for there in (bench.far, bench.back, bench.far):
        assert not v.run(url, there)["error"]
        assert there == bench.back or differ(first, main) > many
        for cam in cams:
            assert differ(v.ask("GET", url + f"api/frame/{cam}.jpg")[1], cam) < few
    frames = next(next((tmp_path / "results_here").iterdir()).glob("*/frames"))
    assert not v.run(url, bench.back)["error"]
    time.sleep(2.0)
    assert not v.run(url, "pass")["error"]
    assert all(differ((frames / f"005_before_{cam}.jpg").read_bytes(), cam) < few for cam in cams)
    assert differ((frames / f"004_before_{main}.jpg").read_bytes(), main) > many
    assert not v.run(url, bench.far)["error"] and v.post(url + "api/finish", {"done": True})["ok"]
    v.until(url, "over")
    until(lambda: all((frames / f"final_{cam}.jpg").exists() for cam in cams))
    assert all(differ((frames / f"final_{cam}.jpg").read_bytes(), cam) < few for cam in cams)


def test_a_picture_that_is_repeated_gets_older(board):
    robot = F.FakeUrai(pace=0.1)
    v = board({"piper-x": {"kind": "urai", "url": robot.serve()}})
    url = begin(v, "piper-x")
    head = url + "api/frame/head.jpg"
    assert v.ask("GET", head)[0] == 200
    robot.blind = True
    time.sleep(2.0)
    v.ask("GET", head + "?any=1")
    assert v.get(url + "api/state")["board"]["ages"]["head"] > 1.5
    code, answer, _ = v.ask("GET", head)
    assert code == 503 and "no new picture of head" in str(answer)
    robot.blind = False
    assert v.ask("GET", head)[0] == 200 and v.get(url + "api/state")["board"]["ages"]["head"] < 1.0


def test_a_camera_that_gives_no_picture(board):
    robot = F.FakeUrai(pace=0.1)
    v = board({"piper-x": {"kind": "urai", "url": robot.serve()}})
    url = begin(v, "piper-x")

    def before(method, path):
        if path.startswith("/api/wrist/left"):
            raise F.Broken()

    robot.before = before
    assert not v.run(url, "robot.goto('left', by=(0, 0, -0.05))")["error"]
    assert v.ask("GET", url + "api/frame/left_wrist.jpg")[0] in (404, 503)  # none, rather than one from before the motion
    assert v.ask("GET", url + "api/frame/left_wrist.jpg?any=1")[1][:2] == b"\xff\xd8"
    assert v.ask("GET", url + "api/frame/right_wrist.jpg")[1][:2] == b"\xff\xd8"


def test_urai_takeover_is_explicit_and_requires_both_arms(board):
    robot = F.FakeUrai()
    for arm in robot.arms.values():
        arm["ctrl_mode"] = "TEACHING_MODE(0x2)"
    robot.name = "AgileX PiPER-X dual arm"
    status = robot.status
    robot.status = lambda body=None: {**status(), "auto_prepare": {"restore_can": True}}
    v = board({"piper-x": {"kind": "urai", "url": robot.serve()}})
    url = begin(v, "piper-x") + "api/"
    held = v.get(url + "state")["board"]["held"]
    assert "双臂" in held["zh"] and held["takeover"]
    assert v.ask("POST", url + "go_on", {})[0] == 409 and not robot.drafts
    sides = iter(["left", "right"])

    def restore_one(method, path):
        if path == "/api/preview":
            robot.arms[next(sides)]["ctrl_mode"] = "CAN_CTRL(0x1)"

    robot.before = restore_one
    code, answer, _ = v.ask("POST", url + "go_on", {"takeover": True})
    assert code == 409 and "右臂" in answer["zh"]
    assert not v.get(url + "state")["board"]["robot"]["can_move"]
    assert v.post(url + "go_on", {"takeover": True})["ok"]
    assert v.get(url + "state")["board"]["robot"]["can_move"]
    assert not robot.executed and not robot.preview and not robot.draft
    assert len(robot.drafts) == 2 and all(spec["primitive"] == "wait" for d in robot.drafts for spec in d["arms"].values())


def test_a_fault_is_shown_and_waits_for_a_person(board, bench):
    v = board(entry(bench))
    url = begin(v, bench.name)
    if kind_of(bench) == "urai":
        bench.it.fail_at = 0.3
    else:
        bench.it.driver.fail_at = 0.3
    assert "ended on the way" in v.run(url, f"print({bench.far})")["error"]
    held = v.get(url + "api/state")["board"]["held"]
    assert held["by"] == "fault" and held["zh"]
    if kind_of(bench) == "franka":  # an FR3 that has stopped itself is recovered at the robot
        code, answer, _ = v.ask("POST", url + "api/go_on", {})
        assert code == 409 and "recover" in answer["en"] and answer["zh"]
        bench.it.recover()
    assert v.post(url + "api/go_on")["ok"]
    assert v.run(url, f"print(({bench.back}).ok)")["output"].startswith("True")


def test_closing_stops_the_motion(board, bench):
    v = board(entry(bench))
    url = begin(v, bench.name)
    meanwhile(v, url, CATCH_ALL.format(bench.far, bench.back))
    until(bench.running)
    time.sleep(0.3)
    assert v.post(url + "api/stop")["ok"]
    until(lambda: not bench.running(), 3.0)
    s = v.until(url, "stopped")
    assert not s["run"]["left_moving"]
    time.sleep(0.3)
    assert not bench.running()


def test_a_session_that_is_killed_leaves_nothing_moving(board, bench, tmp_path):
    v = board(entry(bench))
    url = begin(v, bench.name)
    meanwhile(v, url, CATCH_ALL.format(bench.far, bench.back))
    until(bench.running)
    time.sleep(0.3)
    folder = next((tmp_path / "results_here").iterdir())
    assert (folder / "moving").exists() or not bench.running()
    until(lambda: (folder / "moving").exists())
    os.killpg(json.loads((folder / "run.json").read_text())["pid"], signal.SIGKILL)
    until(lambda: not bench.running(), 2.0)
    end = time.time() + 10
    while (phase := v.get(url + "api/state")["run"])["phase"] != "failed" and time.time() < end:
        time.sleep(0.1)
    assert phase["phase"] == "failed" and phase["why"]["zh"] and phase["why"]["en"]
    until(lambda: not (folder / "moving").exists())
    assert v.post(url + "api/halt", {"hold": True})["ok"]  # STOP still goes to the robot
    begin(v, bench.name, "Once more.")


def test_the_manager_ends_and_its_sessions_with_it(bench, tmp_path):
    robots = tmp_path / "robots.json"
    robots.write_text(json.dumps(entry(bench)))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k not in ("ROBODOJO_ROOT", "URAI_TOKEN", "FRANKA_TOKEN")}
    manager = subprocess.Popen([sys.executable, "-m", "skyrua.board.manager", "--port", str(port), "--name", "here", "--robots", str(robots),
                                "--results", str(tmp_path / "results")], cwd=ROOT, env=env, start_new_session=True)
    try:
        v = Visitor.__new__(Visitor)
        v.port, v.key = port, ""

        def up():
            try:
                return v.get("/api/runs")["robots"]
            except OSError:
                return False

        until(up, 30.0)
        url = begin(v, bench.name)

        def work():
            try:
                v.run(url, CATCH_ALL.format(bench.far, bench.back))
            except OSError:
                pass

        threading.Thread(target=work, daemon=True).start()
        until(bench.running)
        time.sleep(0.3)
        folder = next((tmp_path / "results").glob("*_" + bench.name))
        session = json.loads((folder / "run.json").read_text())["pid"]
    finally:
        manager.kill()
        manager.wait()
    until(lambda: not bench.running(), 3.0)
    until(lambda: (folder / "ended.json").exists())
    assert json.loads((folder / "ended.json").read_text())["ended"] == "closed"
    until(lambda: not Path(f"/proc/{session}").exists() or "Z" in Path(f"/proc/{session}/stat").read_text().split()[2])
    assert not bench.running()


def test_a_session_ends_when_nobody_works_it(board, bench):
    v = board(entry(bench), settings={"SKYRUA_IDLE_LIMIT_S": "2"})
    url = begin(v, bench.name)
    s = v.until(url, "over", 20)
    assert s["run"]["report"] is None and s["board"]["ended"] == "idle" and not bench.running()


# -- robots that cannot be worked --------------------------------------------------------------------
def test_why_a_session_does_not_begin(board, monkeypatch):
    def why(v, name):
        url = v.post("/api/start", {"robot": name, "instruction": "Try."})["url"]
        end = time.time() + 40
        while (run := v.get(url + "api/state")["run"])["phase"] != "failed":
            assert time.time() < end, run
            time.sleep(0.1)
        assert run["why"]["zh"] and run["why"]["en"]
        return run["why"]["en"]

    closed, busy = F.FakeUrai(token="s3cret"), F.FakeUrai()
    busy.execution = {"state": "running", "id": "theirs", "progress": 0.1}
    bare = F.FakeUrai()  # a service without the requests that the board needs
    bare.model = lambda body: (_ for _ in ()).throw(KeyError)
    url = bare.serve()
    bare.server.RequestHandlerClass._answer = lambda self: self._json(404, {"detail": "Not Found"}) if "harness" in self.path else F._Handler._answer(self)
    bare.server.RequestHandlerClass.do_GET = bare.server.RequestHandlerClass.do_POST = bare.server.RequestHandlerClass._answer
    v = board({"away": {"kind": "franka", "url": "http://127.0.0.1:9"}, "closed": {"kind": "urai", "url": closed.serve()},
               "busy": {"kind": "urai", "url": busy.serve()}, "bare": {"kind": "urai", "url": url},
               "open": {"kind": "urai", "url": (o := F.FakeUrai(token="right")).serve(), "token_env": "MY_TOKEN"}})
    assert "cannot be reached" in why(v, "away")
    assert "does not accept the token" in why(v, "closed")
    assert "another program is working with this robot" in why(v, "busy") and busy.cancel_epoch == 0
    assert "does not answer what the board asks" in why(v, "bare")
    monkeypatch.setenv("MY_TOKEN", "right")
    begin(v, "open")
    assert o.requests[-1]["token"] == "Bearer right"
    v.get("/api/runs")
    time.sleep(4)
    there = {r["name"]: r for r in v.get("/api/runs")["robots"]}
    assert there["away"]["reachable"] is False and there["away"]["error"] and there["busy"]["reachable"] and there["busy"]["moving"]
    assert v.post("/api/start", {"robot": "nobody", "instruction": "Try."})["ok"] is False


def test_a_service_that_only_reads(board):
    robot = F.FakeUrai()
    robot.motion_allowed, robot.name = False, "AgileX PiPER-X dual arm"
    v = board({"piper-x": {"kind": "urai", "url": robot.serve()}})
    url = begin(v, "piper-x")
    about = v.get(url + "api/state")["board"]["robot"]
    assert about["read_only"] and not about["simulated"] and not about["can_move"]
    assert "read and plan only" in v.run(url, "robot.goto('left', by=(0, 0, 0.01))")["error"] and not robot.executed


def test_the_robots_file(tmp_path, monkeypatch):
    def read(data):
        (tmp_path / "r.json").write_text(data if isinstance(data, str) else json.dumps(data))
        return robots_of(str(tmp_path / "r.json"))

    good = {"kind": "urai", "url": "http://192.0.2.10:7860/"}
    one = read({"piper-x": {**good, "title": "bench 1", "speed_m_s": 0.08}})["piper-x"]
    assert one.url == "http://192.0.2.10:7860" and one.speed_m_s == 0.08 and one.title == "bench 1" and one.token_env == "URAI_TOKEN"
    for data, words in [("{", "not JSON"), ("[]", "a JSON object"), ({"a b": good}, "the robot's name"), ({"a": {"url": good["url"]}}, "kind is"),
                        ({"a": {"kind": "urai"}}, "url is the address"), ({"a": {**good, "url": "192.0.2.10"}}, "not the address"),
                        ({"a": {**good, "speed_m_s": 2}}, "speed_m_s"), ({"a": {**good, "tokn": "x"}}, "unknown tokn"),
                        ({"a": good, "b": {**good, "url": "http://192.0.2.10:7860"}}, "are the same robot")]:
        with pytest.raises(ValueError, match=re.escape(words)):
            read(data)
    with pytest.raises(ValueError, match="No such file"):
        robots_of(str(tmp_path / "none.json"))
    assert robots_of("") == {} and set(robots_of(str(ROOT / "config/robots.example.json"))) == {"piper-x", "fr3"}


# -- beside RoboDojo, and on other machines ----------------------------------------------------------
def test_a_robot_beside_robodojo(board, robodojo):  # noqa: F811
    robot = F.FakeUrai(pace=0.1)
    v = board({"piper-x": {"kind": "urai", "url": robot.serve()}}, robodojo=robodojo)
    a = begin(v, "piper-x")
    b = v.post("/api/start", {"task": "stack_blocks"})["url"]
    v.until(b, "running")
    assert v.get("/api/runs")["machines"][0]["active"] == 1  # a robot takes no room from the episodes
    assert "steps used" in v.run(a, "print(robot.goto('left', by=(0, 0, -0.02)))")["output"]
    assert "Move left" in v.run(b, "print(robot.goto('left', by=(0, 0, 0.02)))")["output"]
    own, theirs = v.get(a + "api/prompt").decode(), v.get(b + "api/prompt").decode()
    assert "PiPER-X" in own and "PiPER-X" not in theirs and theirs == v.get("/api/prompt").decode()
    assert "emergency stop" in v.get(a + "api/help").decode() and "emergency stop" not in v.get(b + "api/help").decode()
    assert v.post(b + "api/go_on")["ok"] is False


def test_a_robot_on_another_machine(board):
    robot = F.FakeUrai(pace=0.1)
    far = board({"piper-x": {"kind": "urai", "url": robot.serve()}}, name="lab")
    near = board({}, name="front", peers=[Peer("lab", f"http://127.0.0.1:{far.port}", KEY)])
    near.get("/api/runs")
    until(lambda: near.get("/api/runs")["robots"])
    url = begin(near, "piper-x")
    assert url == far.get("/api/runs")["robots"][0]["url"]
    assert "True" in near.run(url, "print(robot.goto('left', by=(0, 0, -0.02)).ok)")["output"]
    assert near.post(url + "api/halt", {"hold": True})["ok"] and far.get(url + "api/state")["board"]["held"]
    assert near.post(url + "api/finish", {"done": True})["ok"]
    assert near.until(url, "over")["run"]["report"] == {"done": True, "note": ""}


# -- the texts ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", list(KINDS))
def test_the_prompts_name_what_there_is(board, kind):
    robot = F.FakeUrai()
    v = board({"piper-x": {"kind": "urai", "url": robot.serve()}})
    texts = [v.get(f"/api/prompt?kind={kind}").decode(), *(v.get(f"/api/prompt?kind={kind}&quick=1&lang={lang}").decode() for lang in ("en", "zh"))]
    calls = set(KINDS[kind].calls)
    for text in texts:
        named = set(re.findall(r"robot\.([a-z_]+)", text))
        assert named <= calls, named - calls
        for cam in re.findall(r"(?:look|image|camera|to_world)\('([a-z_]+)'", text):
            assert cam in KINDS[kind].cameras or cam == "all", cam
    full = texts[0]
    assert calls - {"camera"} <= set(re.findall(r"robot\.([a-z_]+)", full))
    assert v.ask("GET", "/api/prompt?kind=other")[0] == 404
    for lang in ("en", "zh"):
        manual = v.get(f"/api/help?lang={lang}").decode()
        assert "go_on" in manual and "robots" in manual and "RoboDojo" not in manual.split("\n")[0]
