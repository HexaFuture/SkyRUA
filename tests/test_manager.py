"""The board's manager (skyrua/board/manager.py, runs.py, cards.py): many episodes, other machines, the key.

RoboDojo is a small script here that plays a FakeTable with the board's own policy host, in processes of its own as
the real one does; everything from the HTTP server of the manager to the worker is the real thing."""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from skyrua.board import cards, score_of
from skyrua.board import manager as manager_module
from skyrua.board import runs as runs_module
from skyrua.board.manager import Handler, Manager, Peer, Server, check_robodojo, key_of
from skyrua.board.runs import Machine, NoRoom, Run, group_alive, tasks_of

ROOT = Path(__file__).resolve().parents[1]
KEY = "a-key-for-this-test"
EVAL = f"""
import os, sys
sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / "tests")!r}]
from fakes import drive
from test_board import CarryTable, cube
from skyrua.xpl.adapter import PolicyHost
table = CarryTable([cube(-0.2, -0.15, (200, 40, 40)), cube(0.1, -0.05, (40, 60, 200), size=0.05)])
host = PolicyHost({{"poll_s": 0.5, "result_dir": os.environ["SKYRUA_RESULT_DIR"]}})
drive(table, host, timeout_s=300)
"""
TASK = """class T:
    def f(self):
        self.step_lim = 550

    def gen_detailed_instruction(self, env):
        return "## Description\\nStack the blocks.\\n\\n## Scoring\\n- 100: All of them."
"""


@pytest.fixture
def robodojo(tmp_path, monkeypatch):
    """A RoboDojo checkout with one task, whose evaluation is the script above."""
    root = tmp_path / "RoboDojo"
    for folder in ("scripts", "task/RoboDojo/tasks", "Assets/Eval_Layout/RoboDojo/arx_x5/0"):
        (root / folder).mkdir(parents=True)
    (root / "task/RoboDojo/tasks/stack_blocks.py").write_text(TASK)
    for n in range(3):
        (root / f"Assets/Eval_Layout/RoboDojo/arx_x5/0/stack_blocks_{n}.json").write_text("{}")
    (root / "eval.py").write_text(EVAL)
    (root / "scripts/robodojo.sh").write_text(f"[ \"$1\" = eval ] && exec {sys.executable} eval.py\n")
    monkeypatch.setenv("POLICY_ENV", "x")
    monkeypatch.setenv("EVAL_ENV", "x")
    monkeypatch.setattr(cards, "gpus", lambda: [{"gpu": 0, "free": 24000, "total": 24564, "programs": {}},
                                                {"gpu": 1, "free": 16000, "total": 24564, "programs": {}}])
    monkeypatch.setattr(cards, "started_evals", dict)
    return root


class Visitor:
    """A manager on a port of its own, and requests to it."""

    def __init__(self, robodojo, results, name="here", peers=(), key=KEY, **kw):
        self.machine = Machine(name, results, robodojo, [], kw.get("per_gpu", 1), kw.get("max_runs", 4), 0.0,
                               kw.get("settings", {}), kw.get("robots"))
        self.manager = Manager(self.machine, list(peers), tasks_of(robodojo) if robodojo else {}, key)
        self.server = Server(("127.0.0.1", 0), type("H", (Handler,), {"manager": self.manager}))
        self.port = self.server.server_address[1]
        self.key = key
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def ask(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request(method, path, None if body is None else json.dumps(body), {"X-Board-Key": self.key} if headers is None else headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        if (r.getheader("Content-Type") or "").startswith("application/json"):
            data = json.loads(data)
        return r.status, data, dict(r.getheaders())

    def get(self, path):
        code, data, _ = self.ask("GET", path)
        assert code == 200, (path, code, data)
        return data

    def post(self, path, body=None):
        return self.ask("POST", path, body or {})[1]

    def until(self, url, phase, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            s = self.get(url + "api/state")
            if s["run"]["phase"] == phase:
                return s
            assert s["run"]["phase"] != "failed", s
            time.sleep(0.1)
        raise AssertionError(f"not {phase}: {s['run']}")

    def run(self, url, code):
        return self.post(url + "api/code", {"code": code})


@pytest.fixture
def visitors(robodojo, tmp_path):
    made = []

    def make(name="here", **kw):
        made.append(Visitor(robodojo, tmp_path / f"results_{name}", name=name, **kw))
        return made[-1]

    yield make
    for v in made:
        v.server.shutdown()
        for run in v.machine.active():
            run.end("the test is over")


def test_episodes_side_by_side(visitors, tmp_path, monkeypatch):
    v = visitors()
    tasks = v.get("/api/tasks")
    assert tasks["tasks"] == {"stack_blocks": {"steps": 550, "layouts": {"0": 3}}}
    assert tasks["groups"] == [{"name": "Generalization", "tasks": ["stack_blocks"]}]
    about = v.get("/api/task?name=stack_blocks")
    assert about["steps"] == 550 and about["description"] == "## Description\nStack the blocks.\n\n## Scoring\n- 100: All of them."
    assert v.ask("GET", "/api/task?name=../x")[0] == v.ask("GET", "/api/task")[0] == 404
    assert "no layout 7" in v.post("/api/start", {"task": "stack_blocks", "layout": 7})["error"]
    assert "no machine" in v.post("/api/start", {"task": "stack_blocks", "machine": "moon"})["error"]
    # three asked for, room for two: one on each GPU
    answer = v.post("/api/start", {"task": "stack_blocks", "seed": 0, "layout": 0, "count": 3})
    assert answer["ok"] and len(answer["runs"]) == 2 and "2 of 3" in answer["note"]
    assert {v.machine.runs[r["name"]].note["gpu"] for r in answer["runs"]} == {0, 1}
    check = json.loads((v.machine.runs[answer["runs"][1]["name"]].dir / "gpu_check.json").read_text())
    assert check["gpu"] == 1 and [g["mine"] for g in check["gpus"]] == [1, 0]  # looked at again for the second one
    a, b = (r["url"] for r in answer["runs"])
    assert a != b and v.ask("GET", a)[0] == 200 and b"/static/board.js" in v.ask("GET", a)[1]
    for url in (a, b):
        v.until(url, "running")
    with pytest.raises(NoRoom, match="no GPU has room"):
        v.machine.start("stack_blocks", 0, 0, 550)
    assert "no GPU has room" in v.get("/api/runs")["machines"][0]["why"]
    # code in the one, nothing happens in the other
    monkeypatch.setattr(manager_module, "HEARTBEAT_S", 0.3)
    ran = v.run(a, """robot.goto('left', (-0.2, -0.15, 0.88), pitch=90, yaw=0, grip='open')
robot.goto('left', (-0.2, -0.15, 0.785))
print(robot.gripper('left', 'close').holding)
import time
time.sleep(1.5)
robot.look('head')
3""")
    assert ran["ok"] and ran["output"].split() == ["True", "3"], ran  # it came with blanks before it, still JSON
    assert v.ask("GET", ran["pictures"][0]["url"])[1][:2] == b"\xff\xd8" and ran["pictures"][0]["url"].startswith(a)
    assert v.get(a + "api/state")["board"]["arms"]["left"]["holding"] and not v.get(b + "api/state")["board"]["arms"]["left"]["holding"]
    small, full = v.get(a + "api/frame/head.jpg?small=1&fast=1"), v.get(a + "api/frame/head.jpg")
    assert small[:2] == full[:2] == b"\xff\xd8" and len(small) < len(full)
    code, answer, _ = v.ask("GET", a + "api/frame/external.jpg")
    assert code == 404 and "head, left_wrist, right_wrist" in answer["error"]
    assert len(v.get(a + "api/cells")["cells"]) == 1
    # the lobby knows
    time.sleep(2.5)
    runs = {r["url"]: r for r in v.get("/api/runs")["runs"]}
    assert runs[a]["phase"] == runs[b]["phase"] == "running" and runs[a]["steps"] > 0 and runs[b]["steps"] == 0
    # one ends with its verdict, one is closed
    assert v.post(a + "api/finish")["ok"]
    over = v.until(a, "over")
    assert over["run"]["success"] is False and over["board"]["verdict"]["success"] is False
    assert v.post(b + "api/stop")["ok"]
    v.until(b, "stopped")
    assert v.ask("POST", b + "api/code", {"code": "1"})[0] == 409 and v.ask("POST", a + "api/nothing", {})[0] == 404
    assert not group_alive(v.machine.runs[b.split("/")[2]].note["pid"])
    # what is left to see afterwards
    end = time.time() + 20
    while v.machine.runs[a.split("/")[2]].alive() and time.time() < end:
        time.sleep(0.2)
    assert v.get(a + "api/frame/head.jpg")[:2] == b"\xff\xd8" and v.get(a + "api/state")["board"]["steps"] > 0


def test_the_next_manager_goes_on(visitors, robodojo, tmp_path):
    v = visitors()
    url = v.post("/api/start", {"task": "stack_blocks"})["url"]
    v.until(url, "running")
    after = Visitor(robodojo, tmp_path / "results_here", name="here")  # another manager on the same folder
    s = after.until(url, "running")
    assert s["board"]["phase"] == "ready" and after.run(url, "robot.home().ok")["output"] == "True"
    fresh = Visitor(robodojo, tmp_path / "results_here", name="here")
    fresh.machine.runs[url.split("/")[2]].end("the test is over")
    end = time.time() + 20
    while fresh.get(url + "api/state")["run"]["phase"] != "failed" and time.time() < end:
        time.sleep(0.2)
    assert fresh.get(url + "api/state")["run"]["phase"] == "failed"
    # its record stays, and a third one reads it as history
    later = Visitor(robodojo, tmp_path / "results_here", name="here")
    assert later.get("/api/runs")["runs"][0]["phase"] == "failed" and later.machine.active() == []
    for x in (after, fresh, later):
        x.server.shutdown()


def test_another_machine(visitors):
    """What belongs to a peer's episode is passed on to it, and a full machine hands over to the next."""
    far = visitors("far")
    near = visitors("near", max_runs=1, peers=[Peer("far", f"http://127.0.0.1:{far.port}", KEY)])
    end = time.time() + 10
    while not near.manager.peers["far"].seen and time.time() < end:
        time.sleep(0.1)
    answer = near.post("/api/start", {"task": "stack_blocks", "count": 2})
    assert [r["machine"] for r in answer["runs"]] == ["near", "far"], answer
    url = answer["runs"][1]["url"]
    near.until(url, "running")
    assert near.run(url, "print(6 * 7)")["output"] == "42"
    assert near.post(url + "api/code", {"code": "robot.wait(200)", "wait": False})["ok"] and near.post(url + "api/halt")["ok"]
    assert near.get(url + "api/frame/left_wrist.jpg")[:2] == b"\xff\xd8"
    time.sleep(3)
    listing = near.get("/api/runs")
    assert {m["name"] for m in listing["machines"]} == {"near", "far"} and {r["machine"] for r in listing["runs"]} == {"near", "far"}
    assert {r["machine"] for r in near.get("/api/runs?local=1")["runs"]} == {"near"}
    assert near.post(url + "api/stop")["ok"]
    near.until(url, "stopped")


def test_a_machine_goes_by_the_name_it_has_itself(visitors):
    """The names of its episodes begin with it: under another one none of them would be found."""
    far = visitors("far")
    near = visitors("near", peers=[Peer("fer", f"http://127.0.0.1:{far.port}", KEY)])
    end = time.time() + 10
    while not near.manager.peers["fer"].error and time.time() < end:
        time.sleep(0.1)
    told = next(m for m in near.get("/api/runs")["machines"] if m["name"] == "fer")
    assert told["slots"] == 0 and "it calls itself far" in told["error"]
    for wrong in ("http://127.0.0.1", "far one=http://127.0.0.1:1", "far=https://127.0.0.1:1", "far=127.0.0.1:1"):
        name, _, url = wrong.partition("=")
        with pytest.raises(ValueError):
            Peer(name, url, KEY)


def test_without_a_key(visitors):
    """Then the board is for this machine only: a page elsewhere whose name leads here comes with its own name."""
    v = visitors(key="")
    assert v.ask("GET", "/api/runs", headers={})[0] == 200 and v.ask("GET", "/", headers={"Host": f"localhost:{v.port}"})[0] == 200
    assert v.ask("GET", "/api/runs", headers={"Host": f"elsewhere.example:{v.port}"})[0] == 403
    assert v.ask("POST", "/api/start", {"task": "stack_blocks"}, headers={"Host": "elsewhere.example"})[0] == 403
    assert v.ask("POST", "/api/start", {"task": "stack_blocks"}, headers={"Origin": "http://elsewhere.example"})[0] == 403


def test_the_key(visitors, tmp_path):
    v = visitors()
    assert v.ask("GET", "/api/runs", headers={})[0] == 403
    assert v.ask("POST", "/api/start", {"task": "stack_blocks"}, headers={})[0] == 403
    assert v.ask("GET", "/", headers={"Accept": "text/html"})[1].startswith(b"<!DOCTYPE html>")
    assert v.ask("GET", "/api/runs?key=wrong", headers={})[0] == 403
    code, _, headers = v.ask("GET", f"/?key={KEY}&lang=en", headers={})
    assert code == 302 and headers["Location"] == "/?lang=en"  # the key leaves the address, and stays in a cookie
    cookie = headers["Set-Cookie"].split(";")[0]
    assert v.ask("GET", "/api/runs", headers={"Cookie": cookie})[0] == 200
    for others in ('a/b=1; ', 'x={"a": 1}; ', "foo bar; ", "board_key=old; "):  # cookies do not tell ports apart
        assert v.ask("GET", "/api/runs", headers={"Cookie": others + cookie})[0] == 200, others
    assert v.ask("GET", "/api/runs", headers={"Cookie": "board_key=; not_board_key=" + cookie.split("=")[1]})[0] == 403
    assert v.ask("POST", "/api/start", {"task": "nothing"}, headers={"Cookie": cookie, "Origin": "http://elsewhere"})[0] == 403
    assert v.ask("GET", "/s/here_nothing/", headers={"Cookie": cookie})[0] == 404
    assert v.ask("GET", "/static/../manager.py", headers={"Cookie": cookie})[0] == 404
    code, _, headers = v.ask("GET", f"////elsewhere.example/x?key={KEY}", headers={})
    assert code == 302 and headers["Location"] == "/elsewhere.example/x"  # never on to another site
    for length in ({"Content-Length": "2000000"}, {"Content-Length": "-1"}, {"Transfer-Encoding": "chunked"}):
        assert v.ask("POST", "/api/start", headers={"X-Board-Key": KEY, **length})[0] == 413
    file = tmp_path / "key"
    made = key_of(str(file))
    assert len(made) >= 16 and key_of(str(file)) == made and (file.stat().st_mode & 0o777) == 0o600
    os.chmod(file, 0o644)
    with pytest.raises(SystemExit):
        key_of(str(file))


def test_scores():
    """RoboDojo gives 100 for a success, whatever its process scores say."""
    assert score_of({"success": True, "progress": 0.0}) == 100.0
    assert score_of({"success": False, "progress": 15.0}) == 15.0 and score_of({}) is None


def test_prompt_and_manual_are_served(visitors):
    v = visitors()
    assert "robot.goto" in v.get("/api/prompt").decode() and "robot.goto" in v.get("/api/prompt?quick=1&lang=en").decode()
    assert "Ctrl+Enter" in v.get("/api/help?lang=zh").decode() and "without code for 60 minutes" in v.get("/api/help").decode()
    page = v.get("/two/?left=here_a&right=here_b")  # two episodes on one page: the same page, its script takes it from there
    assert b"/static/board.js" in page and page == v.get("/two")
    for name in ("board.js", "board.css", "lobby.js", "lobby.css", "start.js", "common.js", "common.css"):
        assert v.ask("GET", "/static/" + name)[0] == 200
    assert "default-src 'self'" in v.ask("GET", "/")[2]["Content-Security-Policy"]


def test_is_robodojo_ready(robodojo, tmp_path):
    """What is missing is said in so many words before the board starts."""
    def problem():
        with pytest.raises(SystemExit) as found:
            check_robodojo(robodojo, tasks_of(robodojo))
        return str(found.value)
    seeds = robodojo / "env/seed_manager/seed_manager.py"
    seeds.parent.mkdir(parents=True)
    seeds.write_text("class SeedManager: ...\n")
    assert "robodojo-layout-ids.patch" in problem()
    seeds.write_text('os.environ.get("ROBODOJO_LAYOUT_IDS")\n')
    assert "scripts/board.sh" in problem()
    policy = robodojo / "XPolicyLab/policy/SkyRUA"
    policy.parent.mkdir(parents=True)
    policy.symlink_to(ROOT / "xpolicylab/SkyRUA")
    check_robodojo(robodojo, tasks_of(robodojo))
    for path in (robodojo / "Assets/Eval_Layout/RoboDojo/arx_x5/0").iterdir():
        path.unlink()
    assert "holds no layouts" in problem()


def test_why_a_machine_is_full(visitors, monkeypatch):
    v = visitors(max_runs=0)
    assert "--max-runs" in v.machine.info()["why"]
    v.machine.max_runs = 4
    assert v.machine.info()["why"] == "" and v.machine.info()["slots"] == 2
    monkeypatch.setattr(runs_module, "ram_free_gb", lambda: 9.5)
    assert "RAM" in v.machine.info()["why"]
    monkeypatch.setattr(runs_module, "ram_free_gb", lambda: 500.0)
    monkeypatch.setattr(os, "getloadavg", lambda: (1e6, 0, 0))
    assert "busy" in v.machine.info()["why"]


def test_closing_is_finished_by_the_next_manager(visitors, robodojo, tmp_path):
    """The manager is ended while it waits for an episode's processes to go: the next one sees to it."""
    v = visitors()
    url = v.post("/api/start", {"task": "stack_blocks"})["url"]
    v.until(url, "running")
    run = v.machine.runs[url.split("/")[2]]
    run.save(ending=True)  # as stop() leaves it when nothing after it happens any more
    after = Visitor(robodojo, tmp_path / "results_here", name="here")
    after.until(url, "stopped")
    assert not group_alive(run.note["pid"])
    after.server.shutdown()


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_run_can_be_closed_whatever_fails(tmp_path, monkeypatch):
    """A disk that takes nothing any more keeps nobody from it; and after any other trouble it can be closed again."""
    def full(*args):
        raise OSError(28, "No space left on device")

    for where, what in ((runs_module, "write_json"), (Run, "judged")):
        run = Run(tmp_path / what, {"state": "queued"})
        run.dir.mkdir()
        run._begin(["sleep", "60"], tmp_path, dict(os.environ), subprocess.DEVNULL)
        done = threading.Event()
        run.after = done.set
        try:
            with monkeypatch.context() as m:
                m.setattr(where, what, full)
                run.stop()
                assert done.wait(10) and not run.stopping
            if what != "write_json":  # it did not get that far
                done.clear()
                run.stop()
                assert done.wait(10)
            assert run.phase() == "stopped" and not group_alive(run.note["pid"])
        finally:
            run.end("the test is over")


def test_order_of_the_machines(visitors):
    far = visitors("far")
    near = visitors("near", peers=[Peer("far", f"http://127.0.0.1:{far.port}", KEY)])
    near.manager.order = ["far", "near"]
    end = time.time() + 10
    while not near.manager.peers["far"].seen and time.time() < end:
        time.sleep(0.1)
    assert near.post("/api/start", {"task": "stack_blocks"})["run"]["machine"] == "far"
    assert [m["name"] for m in near.get("/api/runs")["machines"]] == ["far", "near"]


def occupied(monkeypatch, programs=(), evals=(), simulators=()):
    """One GPU of 24 GB; programs as pid -> MiB, each its own process group."""
    monkeypatch.setattr(cards, "gpus", lambda: [{"gpu": 0, "total": 24564, "free": 24564 - sum(dict(programs).values()), "programs": dict(programs)}])
    monkeypatch.setattr(cards, "started_evals", lambda: {(pid, 0): 1 for pid in evals})
    monkeypatch.setattr(cards, "who", lambda pid: (pid, pid in simulators))


def test_who_is_on_the_gpu_before_a_start(monkeypatch):
    look = lambda c, mine=(): c.look({pid: 0 for pid in mine}, max_age=-1)[0]
    occupied(monkeypatch)
    assert look(cards.Cards([], 2))["slots"] == 2 and cards.Cards([3], 2).look({}) == []
    assert look(cards.Cards([], 2), mine=[7])["slots"] == 1  # mine comes up: its memory does not show yet
    occupied(monkeypatch, {7: 8400, 8: 8100}, evals=[7, 8])
    assert look(cards.Cards([], 2), mine=[7, 8])["slots"] == 0 and look(cards.Cards([], 2), mine=[7])["evals"] == 1
    # somebody's evaluation that has just been started counts before it takes any memory, one in a container by its name
    occupied(monkeypatch, evals=[9])
    seen = look(cards.Cards([], 2))
    assert (seen["evals"], seen["programs"], seen["slots"]) == (1, 0, 1) and seen["others_mib"] == cards.EVAL_MIB
    occupied(monkeypatch, {9: 9700}, simulators=[9])
    assert look(cards.Cards([], 2))["evals"] == 1 and look(cards.Cards([], 2), mine=[7])["slots"] == 0
    # a service leaves room for one, and for none beside another program that takes much
    occupied(monkeypatch, {5: 3000})
    assert look(cards.Cards([], 2))["slots"] == 2 and look(cards.Cards([], 2))["programs"] == 1
    occupied(monkeypatch, {5: 3000, 6: 12000})
    assert look(cards.Cards([], 2))["slots"] == 0


def test_programs_that_come_and_go(monkeypatch):
    card, now = cards.Cards([], 2), time.time()
    monkeypatch.setattr(cards.time, "time", lambda: now)
    occupied(monkeypatch, {5: 16000})
    assert card.look({})[0]["slots"] == 0
    occupied(monkeypatch)
    now += 300
    assert card.look({})[0]["slots"] == 0  # it has gone, but may be back any minute
    now += cards.PEAK_S
    assert card.look({})[0]["slots"] == 2


def test_an_evaluation_that_has_ended_takes_no_room_twice(monkeypatch):
    """What was seen a moment ago still shows its process: it must not count as somebody's program for ten minutes."""
    card, now = cards.Cards([], 1), time.time()
    monkeypatch.setattr(cards.time, "time", lambda: now)
    occupied(monkeypatch, {7: 8400}, evals=[7], simulators=[7])
    assert card.look({7: 0})[0]["slots"] == 0
    occupied(monkeypatch)  # an episode of mine ends
    now += 2
    assert card.look({}, max_age=15.0)[0]["slots"] == 1
    now += 30
    occupied(monkeypatch, {9: 8400}, evals=[9], simulators=[9])  # somebody else's comes, and goes
    assert card.look({})[0]["others_mib"] == cards.EVAL_MIB
    occupied(monkeypatch)
    monkeypatch.setattr(cards, "who", lambda pid: (-1, False))
    now += 2
    assert card.look({}, max_age=15.0)[0]["others_mib"] == cards.EVAL_MIB
    now += 20
    assert card.look({}, max_age=15.0)[0]["slots"] == 1


def test_gpus_that_do_not_answer(monkeypatch):
    def broken():
        raise OSError("no nvidia-smi")
    monkeypatch.setattr(cards, "gpus", broken)
    assert cards.Cards([], 2).look({}) == []


def test_evaluations_are_found_by_their_processes(tmp_path):
    import subprocess

    (tmp_path / "robodojo.sh").write_text("sleep 60\n")
    p = subprocess.Popen(["bash", str(tmp_path / "robodojo.sh"), "eval", "--task", "x", "--env-gpu", "93"], start_new_session=True)
    try:
        time.sleep(0.2)
        assert cards.started_evals().get((p.pid, 93)) == 1 and cards.who(p.pid) == (p.pid, False)
    finally:
        os.killpg(p.pid, 9)
        p.wait()


def test_a_run_waits_for_room_on_a_gpu(visitors, monkeypatch):
    """Room when it was asked for, somebody else there when its turn comes: it waits, and starts when they have gone."""
    v = visitors(max_runs=2)
    monkeypatch.setattr(v.machine, "_launch", lambda: None)
    run = v.machine.runs[v.post("/api/start", {"task": "stack_blocks"})["run"]["name"]]
    taken = [{"gpu": 0, "free": 500, "total": 24564, "programs": {}}]
    monkeypatch.setattr(cards, "gpus", lambda: taken)
    v.machine.cards._seen = (0.0, [], {})
    Machine._launch(v.machine)
    assert run.phase() == "queued" and run.info()["gpu"] is None and v.get("/api/runs")["machines"][0]["slots"] == 0
    taken[0]["free"] = 24000
    v.machine.cards._seen, v.machine.cards._past = (0.0, [], {}), {}
    Machine._launch(v.machine)
    assert run.note["gpu"] == 0 and v.until(f"/s/{run.name}/", "running")
