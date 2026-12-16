"""The process that runs the cells (skyrua/kernel): what a cell can do there and what not, and that the host takes
nothing from it but its messages."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from skyrua.kernel import host as host_module
from skyrua.kernel import wire
from skyrua.kernel.host import CallFailed, Kernel, NotConfined, Stop, check
from skyrua.robot.results import ArmStatus, Move, Spot

OPERATION_NOT_PERMITTED, PERMISSION_DENIED, NOT_IMPLEMENTED = 1, 13, 38


@pytest.fixture
def kernel(tmp_path):
    made = []

    def make(dispatch=lambda name, args, kwargs: None, **limits):
        made.append(Kernel(tmp_path / "workspace", dispatch, **{"cpu_s": 20, "idle_s": 30, **limits}))
        return made[-1]

    yield make
    for k in made:
        k.close()


def asked(k: Kernel, calls: dict[str, str]) -> dict[str, tuple[int, int]]:
    """What system calls give in a cell: the result and the error number."""
    answer = k.run("c = np.ctypeslib.ctypes\nlibc = c.CDLL(None, use_errno=True)\nboss = libc.getppid()\ngot = {}\n" + "".join(
        f"c.set_errno(0); got[{name!r}] = ({call}, c.get_errno())\n" for name, call in calls.items()) + "print(got)")
    assert answer.error is None, answer
    return eval(answer.output)


def test_what_a_cell_cannot_do(kernel, tmp_path):
    (tmp_path / "outside.txt").write_text("not for the cells")
    k = kernel()
    refused = asked(k, {
        "tcp": "libc.socket(2, 1, 0)", "unix socket": "libc.socket(1, 1, 0)", "socket pair": "libc.socketpair(1, 1, 0, (c.c_int * 2)())",
        "fork": "libc.syscall(57)", "a process by clone": "libc.syscall(56, 17, 0, 0, 0, 0)", "a program": "libc.execve(b'/bin/true', None, None)",
        "signal": "libc.kill(boss, 0)", "queued signal": "libc.sigqueue(boss, 0, c.c_void_p(0))", "trace": "libc.ptrace(16, boss, 0, 0)",
        "limits of others": "libc.prlimit(boss, 7, None, (c.c_uint64 * 2)())", "signals by a file": "libc.fcntl(1, 8, boss)",
        "type into a terminal": "libc.ioctl(0, 0x5412, b'x')", "shared memory": "libc.shmget(0, 4096, 0o1600)",
        "file without a name": "libc.memfd_create(b'x', 0)", "pipe with a name": "libc.mkfifo(b'pipe', 0o600)",
        "outlive its host": "libc.prctl(1, 0, 0, 0, 0)", "change a mode": "libc.chmod(b'.', 0o777)", "watch a folder": "libc.inotify_init()", "namespace": "libc.unshare(0x10000000)",
    })
    assert {name: got for name, got in refused.items() if got != (-1, OPERATION_NOT_PERMITTED)} == {}
    closed = asked(k, {
        "a file": f"libc.open({str(tmp_path / 'outside.txt').encode()!r}, 0)", "a folder": f"libc.open({str(tmp_path).encode()!r}, 0)",
        "its host's settings": "libc.open(b'/proc/%d/environ' % boss, 0)", "its own process": "libc.open(b'/proc/self/mem', 2)",
        "the users": "libc.open(b'/etc/passwd', 0)", "a new file": f"libc.open({str(tmp_path / 'new').encode()!r}, 0o101, 0o600)",
    })
    assert {name: got for name, got in closed.items() if got != (-1, PERMISSION_DENIED)} == {}
    # these two keep their flags where a filter cannot read them; the C library does without them
    unknown = asked(k, {"clone3": "libc.syscall(435, None, 0)", "openat2": "libc.syscall(437, -100, b'.', None, 0)",
                        "what Linux will have one day": "libc.syscall(500)"})
    assert set(unknown.values()) == {(-1, NOT_IMPLEMENTED)}


def test_files_outside_stay_as_they_are(kernel, tmp_path):
    """Also what an older Landlock does not ask about: modes, times, cutting a file short."""
    outside = tmp_path / "outside.txt"
    outside.write_text("as it was")
    before = outside.stat()
    path = repr(str(outside).encode())
    got = asked(kernel(), {
        "read": f"libc.open({path}, 0)", "write": f"libc.open({path}, 1)", "cut short": f"libc.open({path}, 0o1000)",
        "neither": f"libc.open({path}, 3)", "truncate": f"libc.truncate({path}, 0)", "mode": f"libc.chmod({path}, 0o777)",
        "times": f"libc.utimensat(-100, {path}, None, 0)", "delete": f"libc.unlink({path})", "take": f"libc.rename({path}, b'mine')",
        "link": f"libc.link({path}, b'mine')", "replace": f"libc.rename(b'mine', {path})"})
    assert {result for result, _ in got.values()} == {-1}, got
    after = outside.stat()
    assert outside.read_text() == "as it was" and (after.st_mode, after.st_mtime_ns) == (before.st_mode, before.st_mtime_ns)


def test_every_thread_is_confined(kernel):
    """The helper threads of numpy and OpenCV, too: a lock holds for the threads started after it only."""
    k = kernel()
    assert k.run("import cv2\ncv2.GaussianBlur(np.zeros((2000, 2000, 3), np.uint8), (31, 31), 0)\n"
                 "a = np.ones((800, 800)) @ np.ones((800, 800))").error is None
    tasks = list(Path(f"/proc/{k.proc.pid}/task").iterdir())
    locks = [[line.split()[1] for line in (task / "status").read_text().splitlines() if line.startswith(("NoNewPrivs:", "Seccomp:"))]
             for task in tasks]
    assert len(tasks) > 1 and locks == [["1", "2"]] * len(tasks), locks


def test_no_cell_runs_without_the_locks(kernel, monkeypatch):
    assert "files limited" in check() and "no sockets" in check()
    monkeypatch.setattr(host_module, "BOOT", "import threading, time\n"
                        "threading.Thread(target=time.sleep, args=(20,), daemon=True).start()\n" + host_module.BOOT)
    k = kernel()
    with pytest.raises(NotConfined, match="threads run already"):
        k.run("print(1)")
    assert k.proc is None


def test_what_a_cell_can_do(kernel):
    k = kernel()
    for code, output in {
        "float((np.ones((800, 800)) @ np.ones((800, 800)))[0, 0])": "800.0",
        "import cv2\nimage = np.arange(300, dtype=np.uint8).reshape(10, 10, 3)\ncv2.imwrite('a.png', image), (cv2.imread('a.png') == image).all()":
            "(True, True)",
        "open('a.txt', 'w').write('hi'); open('a.txt').read()": "'hi'",
        "np.save('a.npy', np.ones(3)); np.load('a.npy').tolist()": "[1.0, 1.0, 1.0]",
        "import json, re, math, random, statistics, itertools, collections, time\njson.dumps(statistics.mean([1, 2, 3]))": "'2'",
        "from concurrent import futures": None,  # (not on the list)
    }.items():
        answer = k.run(code)
        if output is None:
            assert "SandboxError" in answer.error and "numpy" in answer.error
        else:
            assert answer.error is None and answer.output == output + "\n", answer
    assert "PermissionError" in k.run("open('/etc/hostname')").error and "PermissionError" in k.run("open('../x', 'w')").error
    assert "goto" in k.run("help(robot)").output and "grasp point" in k.run("help(robot.goto)").output


def test_the_host_takes_messages_only(kernel, tmp_path, monkeypatch):
    """A cell can write to the socket by itself: nothing but the worker's own messages gets through, and the next cell
    has a new process."""
    mark = tmp_path / "the host ran this"
    run_this = b"cbuiltins\nexec\n(Vopen(%r, 'w')\ntR." % str(mark)  # no message at all
    call = '["call", 1, "home", {}, {}]'
    k = kernel()
    for message in (run_this, b"\xff\xfe", b"{}", b"[]", b'["ready", 1, true, ""]', b'["done", 5, null, false]', b'["exec", "1"]',
                    b"[" * 100_000, call.format('["tuple"]', '["list"]').encode(), call.format('["tuple", {"a": 1}]', '["dict"]').encode(),
                    call.format('["tuple", ["result", "Robot"]]', '["dict"]').encode(),
                    call.format('["tuple", ["result", "Spot", ["xyz", 1]]]', '["dict"]').encode()):
        answer = k.run(f"robot._call.__self__.conn.send_bytes({message!r})")
        assert answer.restarted and "does not accept" in answer.error, (message[:60], answer)
        assert k.run("print(1 + 1)").output == "2\n"
    assert not mark.exists()
    # more than the host reads, and half a message, which does not hold it up
    monkeypatch.setattr(host_module, "TALK_S", 1)
    k.close()
    for send in ("conn.send_bytes(b' ' * 9_000_000)", "conn._send(b'\\0\\0\\1\\0abc')"):
        t0 = time.monotonic()
        answer = k.run(f"conn = robot._call.__self__.conn\n{send}\nwhile True: pass")
        assert answer.restarted and time.monotonic() - t0 < 15, answer
    assert k.run("print(1 + 1)").output == "2\n"


def test_arguments_and_results(kernel):
    """What a call takes reaches the host as it was given, and what the host answers the cell."""
    seen = []
    spot = Spot((0.1, 0.2, 0.8), "head", (3.0, 4.0), "the table top", mm_per_px=1.0)

    def dispatch(name, args, kwargs):
        seen.append((name, args, {k: v for k, v in kwargs.items() if v not in (None, False, "auto")}))
        if name == "gripper":
            raise CallFailed("ValueError", "an opening is 0..1")
        if name == "home":
            raise ZeroDivisionError("a fault of the host's own")
        return {"to_world": spot, "image": np.zeros((4, 4, 3), np.uint8)}.get(name)

    k = kernel(dispatch)
    answer = k.run("p = robot.to_world('head', (3, 4))\nrobot.goto('left', p, by=np.array([0, 0, 0.1]), pitch=np.float64(90), yaw=np.int64(3))\n"
                   "robot.look(['head'], marks=[('world', p, 'here')], crop=(1, 2, 3, 4))\nprint(p.xyz, robot.image().shape)")
    assert answer.error is None and answer.output == "(0.1, 0.2, 0.8) (4, 4, 3)\n", answer
    assert seen[:3] == [("to_world", ("head", (3, 4)), {}), ("goto", ("left", spot), {"by": [0, 0, 0.1], "pitch": 90.0, "yaw": 3}),
                        ("look", (["head"],), {"marks": [("world", spot, "here")], "crop": (1, 2, 3, 4)})]
    assert [c["name"] for c in answer.calls] == ["to_world", "goto", "look", "image"]
    assert k.run("robot.gripper('left', 7)").error.endswith("ValueError: an opening is 0..1")
    assert "RobotError: robot.home failed inside the robot software: ZeroDivisionError" in k.run("robot.home()").error
    assert "takes no array of" in k.run("robot.goto('left', np.zeros((480, 640, 3)))").error
    assert "takes no function" in k.run("robot.goto('left', lambda: 1)").error
    assert k.run("p.xyz[2]").output == "0.8\n"  # all in the same process


def test_packing():
    move = Move("left", False, True, (0.1, 0.2, 0.9), (90, 0, 0), (0.1, 0.2, 0.95), (90, 0, 0), notes=["short of target"])
    for value in (None, True, 3, 2.5, "a ⚠", (), [1, (2, [3])], {"a": (1, 2), "b": None}, move, float("inf")):
        assert wire.unpack(wire.pack(value)) == value
    assert wire.unpack(wire.pack(np.arange(3.0))) == [0.0, 1.0, 2.0]
    with pytest.raises(TypeError):
        wire.pack(object())
    assert {"Spot", "Move", "ArmStatus", "PlannedGrip"} == set(wire.RESULTS) and wire.RESULTS["ArmStatus"] is ArmStatus


def test_cells_that_do_not_end(kernel, monkeypatch):
    monkeypatch.setattr(host_module, "GRACE_S", 1.5)
    k = kernel(cpu_s=1.0, idle_s=2.0)
    answer = k.run("kept = 5\nwhile True: pass")
    assert answer.error.startswith("CellTimeout") and not answer.restarted
    answer = k.run("import time\ntime.sleep(30)")
    assert answer.error.startswith("Interrupted: the cell was stopped after 2 s without") and not answer.restarted
    assert k.run("kept").output == "5\n"
    # one that does not let itself be stopped takes its process with it
    answer = k.run("while True:\n    try:\n        time.sleep(30)\n    except KeyboardInterrupt:\n        pass")
    assert answer.restarted and "all variables are lost" in answer.error
    assert "NameError" in k.run("kept").error


def test_a_cell_that_is_to_end_ends(kernel, monkeypatch):
    """Whenever that is asked: before it began, as it begins, while it computes, and though it catches what it can."""
    monkeypatch.setattr(host_module, "GRACE_S", 2.0)
    asked = threading.Event()
    k = kernel(stopped=asked.is_set)
    assert k.run("x = 5").error is None
    asked.set()
    answer = k.run("x = 6")
    assert "before it began" in answer.error and not answer.restarted
    for after_s in (0.0, 0.001, 0.003, 0.3):
        asked.clear()
        threading.Timer(after_s, asked.set).start()
        begun = time.monotonic()
        answer = k.run("import time\nwhile True: time.sleep(0.01)")
        assert answer.error.startswith("Interrupted") and not answer.restarted and time.monotonic() - begun < 1.9, (after_s, answer)
    asked.clear()
    assert k.run("print(x)").output == "5\n"
    threading.Timer(0.3, asked.set).start()
    answer = k.run("while True:\n    try:\n        while True: time.sleep(0.01)\n    except BaseException: print('no')")
    assert "all variables are lost" in answer.error and answer.restarted


def test_the_host_interrupts(kernel):
    """A cell that computes stops where it is; a robot call that it waits for is finished first."""
    calls = []

    def dispatch(name, args, kwargs):
        threading.Timer(0.2, k.interrupt).start()
        time.sleep(0.6)
        calls.append(name)

    k = kernel(dispatch)
    k.start()
    threading.Timer(0.5, k.interrupt).start()
    assert k.run("n = 0\nwhile True: n += 1").error.startswith("Interrupted")
    answer = k.run("robot.home()\nprint('not reached')")
    assert answer.error.startswith("Interrupted") and answer.output == "" and calls == ["home"] and not answer.restarted
    assert k.run("n > 0").output == "True\n"


def test_the_episode_ends_during_a_call(kernel):
    def dispatch(name, args, kwargs):
        raise Stop("the episode is over")

    answer = kernel(dispatch).run("try:\n    robot.home()\nexcept Exception:\n    pass\nprint('not reached')")
    assert answer.stopped and answer.error == "EpisodeOver: the episode is over" and answer.output == ""


CATCHES_ALL = "while True:\n    try:\n        robot.home()\n    except:\n        pass"


def test_the_episode_ends_under_code_that_catches_everything(kernel, monkeypatch):
    """It is not waited for: RoboDojo's verdict is recorded in the seconds after the end."""
    monkeypatch.setattr(host_module, "GRACE_S", 1.0)

    def dispatch(name, args, kwargs):
        raise Stop("the episode is over")

    t0 = time.monotonic()
    answer = kernel(dispatch).run(CATCHES_ALL)
    assert answer.stopped and answer.restarted and time.monotonic() - t0 < 10


def test_the_process_ends_with_its_host(tmp_path):
    """Killed in the middle of a cell, the host leaves no process behind that goes on computing."""
    host = subprocess.Popen([sys.executable, "-c", f"""
import sys; sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})
from pathlib import Path
from skyrua.kernel.host import Kernel
k = Kernel(Path({str(tmp_path / 'workspace')!r}), lambda name, args, kwargs: print(k.proc.pid, flush=True))
k.run({CATCHES_ALL!r})"""], stdout=subprocess.PIPE, text=True)
    worker = int(host.stdout.readline())
    assert alive(worker)
    host.kill()
    host.wait()
    end = time.monotonic() + 5
    while alive(worker) and time.monotonic() < end:
        time.sleep(0.05)
    assert not alive(worker)


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] not in "ZX"
    except OSError:
        return False


def test_a_process_that_ends(kernel):
    k = kernel()
    answer = k.run("np.ctypeslib.ctypes.CDLL(None)._exit(3)")
    assert answer.restarted and "exit 3" in answer.error
    assert k.run("print('again')").output == "again\n"
