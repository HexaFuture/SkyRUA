"""Host side of the cell sandbox: starts the worker process, runs cells in it, answers its calls.

The worker is a fresh interpreter (``python -I``: no environment variables, no user site) with a minimal environment
that confines itself before it runs any cell; where the locks of :mod:`.sandbox` cannot be put on, no cell runs.
Robot calls arrive as ("call", number, name, args, kwargs) and are answered by ``dispatch``; the episode ending during
a call is answered with "stop", which ends the cell.

Watchdogs, besides the worker's own limit on computing time: a cell that neither calls the robot nor finishes for
``idle_s`` (sleeping, waiting on something) is interrupted, and so is one running longer than ``total_s`` in all, or one
that ``stopped`` wants to end.  A worker that does not come back from that, or that sends something else than its
messages, is ended and replaced; its variables are lost and the result says so.
"""

from __future__ import annotations

import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Callable

from . import wire

ROOT = Path(__file__).resolve().parents[2]
BOOT = "import sys; sys.path.insert(0, sys.argv[3]); from skyrua.kernel.worker import main; main(sys.argv[1:])"
#: Seconds the worker gets to start, to stop after an interrupt, and to get a message through once it has begun.
START_S, GRACE_S, TALK_S = 120.0, 10.0, 30
#: How often it is seen whether the cell is to end, and how often a cell is interrupted until it does (s): the code may
#: catch one interrupt, and one that comes before the code has begun is lost.
LOOK_S, AGAIN_S = 0.2, 1.0


@dataclass
class CellResult:
    output: str
    error: str | None
    stopped: bool = False  # the episode ended during the cell
    restarted: bool = False  # the worker was replaced: the cell's variables are gone
    elapsed: float = 0.0
    calls: list[dict] = field(default_factory=list)


class CallFailed(Exception):
    """Raised by ``dispatch`` for a call the cell should see as an error of the given type."""

    def __init__(self, kind: str, text: str):
        super().__init__(text)
        self.kind = kind
        self.text = text


class Stop(Exception):
    """Raised by ``dispatch`` when the episode is over: the cell is ended."""


class NotConfined(RuntimeError):
    """The worker could not give up its access to this machine."""


Dispatch = Callable[[str, tuple, dict], Any]


class Kernel:
    def __init__(self, workspace: Path, dispatch: Dispatch, *, robot: str = "skyrua.robot.proxy:Robot",
                 cpu_s: float = 120.0, idle_s: float = 150.0, total_s: float = 1800.0,
                 log: Callable[[dict], None] | None = None, stopped: Callable[[], bool] = lambda: False):
        self.workspace = Path(workspace).resolve()
        self.dispatch = dispatch
        self.robot = robot  # the class of the cells' ``robot``, as module:name
        self.cpu_s = cpu_s
        self.idle_s = idle_s
        self.total_s = total_s
        self.log = log or (lambda event: None)
        self.stopped = stopped  # the cell that runs, or is about to, is to end where it is
        self.proc: subprocess.Popen | None = None
        self.conn: Connection | None = None
        self.sandbox_note = ""
        self.starts = 0

    # -- process -----------------------------------------------------------------------------------
    def start(self) -> None:
        self.close()
        self.workspace.mkdir(parents=True, exist_ok=True)
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        for limit in (socket.SO_RCVTIMEO, socket.SO_SNDTIMEO):  # half a message does not hold the host up
            ours.setsockopt(socket.SOL_SOCKET, limit, struct.pack("ll", TALK_S, 0))
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.workspace),
            "LANG": "C.UTF-8",
            "OMP_NUM_THREADS": "2",
            "OPENBLAS_NUM_THREADS": "2",
            "MKL_NUM_THREADS": "2",
            "NUMPY_MADVISE_HUGEPAGE": "0",  # asking for huge pages can take seconds on a machine whose memory is in small pieces
            "TMPDIR": str(self.workspace),
        }
        errors = self.workspace.parent / "worker.err"
        with open(errors, "ab") as err:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", BOOT, str(theirs.fileno()), str(self.workspace), str(ROOT),
                 str(self.cpu_s), self.robot],
                pass_fds=(theirs.fileno(),), env=env, cwd=str(self.workspace), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=err, start_new_session=True)
        theirs.close()
        self.conn = Connection(ours.detach())
        self.starts += 1
        deadline = time.monotonic() + START_S
        while not self.conn.poll(1.0):
            if self.proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"the cell worker did not start (exit {self.proc.poll()}); see {errors}")
        try:
            kind, pid, locked, note = wire.hear(self.conn)
        except Exception as exc:  # noqa: BLE001 - it ended, or sent something else
            raise RuntimeError(f"the cell worker did not start ({type(exc).__name__}); see {errors}") from None
        self.sandbox_note = note
        self.log({"kind": "worker_start", "pid": pid, "start": self.starts, "sandbox": note})
        if not locked:
            self.close()
            raise NotConfined(f"the sandbox for the code cannot be put up on this machine: {note}")

    def close(self) -> None:
        if self.conn is not None:
            try:
                wire.send(self.conn, "quit")
            except OSError:
                pass
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.wait(2.0)
            except subprocess.TimeoutExpired:
                self._kill()
        if self.conn is not None:
            self.conn.close()
        self.proc = None
        self.conn = None

    def _kill(self) -> None:
        if self.proc is None:
            return
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.proc.wait(5.0)
        except subprocess.TimeoutExpired:
            pass

    def interrupt(self) -> None:
        """Stop the cell where it computes; a robot call that it waits for is finished first."""
        proc = self.proc
        if proc is not None:
            try:
                os.kill(proc.pid, signal.SIGINT)
            except ProcessLookupError:
                pass

    def end_now(self) -> None:
        """End the worker where it is, from any thread: the cell that runs is told as one whose process has gone."""
        self._kill()

    # -- cells -------------------------------------------------------------------------------------
    def run(self, code: str) -> CellResult:
        restarted = False
        if self.proc is None or self.proc.poll() is not None:
            restarted = self.starts > 0
            self.start()
        t0 = time.monotonic()
        calls: list[dict] = []
        last = t0
        interrupted_at = told_at = None
        why = ""
        stop_reason = None
        if self.stopped():
            return CellResult("", "Interrupted: the cell was stopped before it began", restarted=restarted)
        try:
            wire.send(self.conn, "exec", code)
        except OSError:
            return self._died(t0, calls, stop_reason)
        while True:
            now = time.monotonic()
            if interrupted_at is None:
                if self.stopped():
                    why = "the cell was stopped. Variables defined so far are kept."
                elif now - last > self.idle_s:
                    why = (f"the cell was stopped after {self.idle_s:.0f} s without finishing or calling the "
                           "robot (sleeping or waiting?). Variables defined so far are kept.")
                elif now - t0 > self.total_s:
                    why = (f"the cell was stopped after running {self.total_s / 60:.0f} minutes in all. "
                           "Variables defined so far are kept.")
                if why:
                    self.log({"kind": "cell_interrupt", "why": why})
                    self.interrupt()
                    interrupted_at = told_at = now
            elif now - interrupted_at > GRACE_S:
                self._kill()
                self.close()
                self.log({"kind": "worker_killed", "why": why})
                return CellResult("", f"Interrupted: {why.split('. ')[0]}; the Python process did not stop "
                                  "and was restarted: all variables are lost.", stopped=stop_reason is not None,
                                  restarted=True, elapsed=now - t0, calls=calls)
            elif now - told_at > AGAIN_S:
                self.interrupt()
                told_at = now
            if not self.conn.poll(LOOK_S):
                if self.proc.poll() is not None:
                    return self._died(t0, calls, stop_reason)
                continue
            try:
                kind, *said = wire.hear(self.conn)
                if kind == "ready":
                    raise wire.BadMessage("ready once more")
            except (EOFError, OSError):
                return self._died(t0, calls, stop_reason)
            except Exception as exc:  # noqa: BLE001 - not a message of the worker's
                self._kill()
                self.close()
                self.log({"kind": "worker_killed", "why": f"{type(exc).__name__}: {exc}"[:300]})
                return CellResult("", "SandboxError: the cell sent something the host does not accept "
                                  f"({type(exc).__name__}); the Python process was restarted: all variables are lost.",
                                  stopped=stop_reason is not None, restarted=True, elapsed=time.monotonic() - t0,
                                  calls=calls)
            if kind == "done":
                out, err, stopped = said
                if why and err and err.startswith("Interrupted"):
                    err = f"Interrupted: {why}"
                return CellResult(out, err, stopped=stopped or stop_reason is not None, restarted=restarted,
                                  elapsed=time.monotonic() - t0, calls=calls)
            number, name, args, kwargs = said
            if stop_reason is None:
                t_call = time.monotonic()
                record = {"name": name, "t": round(t_call - t0, 3), "args": brief(args, kwargs)}
                try:
                    answer = ("result", number, self.dispatch(name, args, kwargs))
                except Stop as exc:
                    stop_reason = record["stop"] = str(exc) or "the episode is over"
                except CallFailed as exc:
                    record["error"] = f"{exc.kind}: {exc.text}"[:300]
                    answer = ("error", number, exc.kind, exc.text)
                except Exception as exc:  # noqa: BLE001 - a bug on our side must not end the episode
                    text = f"robot.{name[:40]} failed inside the robot software: {type(exc).__name__}: {exc}"
                    record["error"] = text[:300]
                    record["traceback"] = traceback.format_exc()[-4000:]
                    answer = ("error", number, "RobotError", text)
                record["s"] = round(time.monotonic() - t_call, 3)
                calls.append(record)
                last = time.monotonic()
            if stop_reason is not None:
                answer = ("stop", stop_reason)
                if interrupted_at is None:  # code that catches this too is not waited for
                    why, interrupted_at = stop_reason, time.monotonic()
                    told_at = interrupted_at
            try:
                wire.send(self.conn, *answer)
            except OSError:
                return self._died(t0, calls, stop_reason)

    def _died(self, t0, calls, stop_reason) -> CellResult:
        try:  # its end of the socket closes a moment before it has ended
            code = self.proc.wait(2.0)
        except subprocess.TimeoutExpired:
            code = None
        self.close()
        self.log({"kind": "worker_died", "exit": code})
        hint = " (out of memory?)" if code in (-9, 137) else ""
        return CellResult("", f"the Python process running the cells stopped unexpectedly (exit {code}){hint}; "
                          "it will be restarted for the next cell: all variables are lost.",
                          stopped=stop_reason is not None, restarted=True, elapsed=time.monotonic() - t0,
                          calls=calls)


def check() -> str:
    """Start a worker and end it again: the line on its locks; an error where no cell could run."""
    with tempfile.TemporaryDirectory(prefix="skyrua-") as folder:
        kernel = Kernel(Path(folder) / "workspace", lambda name, args, kwargs: None)
        try:
            kernel.start()
            return kernel.sandbox_note
        finally:
            kernel.close()


def brief(args, kwargs, limit: int = 300) -> str:
    """A short, readable account of a call's arguments for the record."""

    def one(v, depth=0):
        if isinstance(v, float):
            return f"{v:.4g}"
        if isinstance(v, (list, tuple)) and depth < 2:
            inner = ", ".join(one(x, depth + 1) for x in v[:8]) + (", ..." if len(v) > 8 else "")
            return f"[{inner}]" if isinstance(v, list) else f"({inner})"
        if isinstance(v, dict) and depth < 2:
            return "{" + ", ".join(f"{k}: {one(x, depth + 1)}" for k, x in list(v.items())[:8]) + "}"
        text = repr(v)
        return text if len(text) <= 80 else text[:77] + "..."

    try:
        text = ", ".join([one(a) for a in args] + [f"{k}={one(v)}" for k, v in kwargs.items() if v is not None])
    except Exception:  # noqa: BLE001 - only for the record
        text = "?"
    return text if len(text) <= limit else text[: limit - 3] + "..."
