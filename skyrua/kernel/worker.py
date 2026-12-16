"""The sandboxed process that runs the cells of Python.

Started by :class:`skyrua.kernel.host.Kernel` with one end of a socket pair.  It confines itself (see :mod:`.sandbox`),
imports its libraries, then serves "exec" requests: each cell runs in one persistent namespace (variables survive
between cells), its output is captured, and every ``robot.*`` call is forwarded to the host and waits for the answer.

Limits: a cell may use ``cpu_s`` seconds of computing time (the time of robot calls does not count); the host also
stops cells that sit idle too long.
"""

from __future__ import annotations

import ast
import inspect
import io
import linecache
import os
import resource
import signal
import sys
import traceback
from multiprocessing.connection import Connection
from pathlib import Path

from .sandbox import cell_builtins, confine, end_with_host

#: The longest output and the longest error text of a cell (characters).
OUTPUT_CAP, ERROR_CAP = 200_000, 20_000
#: The largest file a cell may write, and the address space of the process (numpy arrays included), in bytes.
FILE_CAP, MEMORY_CAP = 256 << 20, 24 << 30


class CellTimeout(BaseException):
    """CPU time of one cell exhausted."""


class EpisodeStopped(BaseException):
    """The host ended the cell (the episode is over)."""


class _Capture(io.TextIOBase):
    def __init__(self):
        self.parts: list[str] = []
        self.size = 0
        self.dropped = 0

    def write(self, s):
        if not isinstance(s, str):
            s = str(s)
        if self.size < OUTPUT_CAP:
            self.parts.append(s[: OUTPUT_CAP - self.size])
            self.dropped += max(0, len(s) - (OUTPUT_CAP - self.size))
        else:
            self.dropped += len(s)
        self.size += len(s)
        return len(s)

    def text(self) -> str:
        out = "".join(self.parts)
        if self.dropped:
            out += f"\n[... {self.dropped} more characters of output dropped]"
        return out


def _help(obj=None):
    if obj is None:
        print("help(obj): signature and description of a function or object, e.g. help(robot.goto)")
        return
    try:
        sig = str(inspect.signature(obj))
    except (TypeError, ValueError):
        sig = None
    if sig is None and not isinstance(obj, type):
        # an object: its public methods, one line each
        print(f"{type(obj).__name__}:")
        for name in dir(type(obj)):
            if name.startswith("_"):
                continue
            member = getattr(type(obj), name)
            doc = (inspect.getdoc(member) or "").split("\n")[0]
            try:
                msig = str(inspect.signature(member)).replace("(self, ", "(").replace("(self)", "()")
            except (TypeError, ValueError):
                msig = ""
            print(f"  .{name}{msig}  {doc}")
        return
    name = getattr(obj, "__name__", type(obj).__name__)
    print(f"{name}{sig or ''}")
    doc = inspect.getdoc(obj)
    if doc:
        print(doc)


class Worker:
    def __init__(self, conn: Connection, workspace: Path, cpu_s: float, robot: str):
        import importlib
        import math

        import numpy as np

        from ..robot.proxy import Blocked, Dropped, NotExecuted, RobotError
        from ..robot.results import NotFound
        from . import wire

        self.conn = conn
        self.wire = wire
        self.cpu_s = cpu_s
        self.cell_index = 0
        self.call_id = 0
        self.calling = False  # between a robot call's request and its answer
        self.held: BaseException | None = None  # what a signal would have raised there: it comes after the answer
        module, _, name = robot.partition(":")
        kinds = (RobotError, NotExecuted, Blocked, Dropped, NotFound)
        self.errors = {kind.__name__: kind for kind in (*kinds, ValueError, TypeError)}
        self.ns = {"__name__": "__cell__", "__builtins__": {**cell_builtins(workspace), "help": _help},
                   "robot": getattr(importlib.import_module(module), name)(self._rpc), "np": np, "math": math,
                   **{kind.__name__: kind for kind in kinds}}

    # -- robot calls -----------------------------------------------------------------------------
    def _rpc(self, name, args, kwargs):
        try:
            packed = self.wire.pack(tuple(args)), self.wire.pack(dict(kwargs))
        except TypeError as exc:
            raise TypeError(f"robot.{name}: {exc}") from None
        self.calling = True
        remaining, _ = signal.setitimer(signal.ITIMER_PROF, 0)  # robot calls do not count as computing time
        self.call_id += 1
        try:
            self.wire.tell(self.conn, "call", self.call_id, name, *packed)
            kind, *said = self.wire.receive(self.conn)
            while kind != "stop" and said[0] != self.call_id:
                kind, *said = self.wire.receive(self.conn)
        finally:
            if remaining > 0:
                signal.setitimer(signal.ITIMER_PROF, remaining)
            self.calling = False
        if kind == "stop":
            raise EpisodeStopped(said[0])
        if self.held is not None:
            held, self.held = self.held, None
            raise held
        if kind == "error":
            raise self.errors.get(said[1], self.errors["RobotError"])(said[2])
        return said[1]

    def _signalled(self, signum, frame) -> None:
        """The host's interrupt, or the end of the cell's computing time.  (Blocking the signals would not do: they may
        reach any thread of the process, and this is called in the main one all the same.)"""
        exc = KeyboardInterrupt() if signum == signal.SIGINT else CellTimeout()
        if not self.calling:
            raise exc
        self.held = exc

    # -- cells -----------------------------------------------------------------------------------
    def run_cell(self, code: str) -> tuple[str, str | None, bool]:
        """(output, error text or None, stopped)"""
        self.cell_index += 1
        filename = f"<cell {self.cell_index}>"
        linecache.cache[filename] = (len(code), None, code.splitlines(True), filename)
        capture = _Capture()
        old_out, old_err = sys.stdout, sys.stderr
        error = None
        stopped = False
        try:
            try:
                self.held = None
                signal.signal(signal.SIGPROF, self._signalled)
                signal.signal(signal.SIGINT, self._signalled)
                signal.setitimer(signal.ITIMER_PROF, self.cpu_s)
                sys.stdout = sys.stderr = capture
                self._execute(code, filename)
            finally:  # (one that comes in here is caught below, where none can come any more)
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                signal.setitimer(signal.ITIMER_PROF, 0)
        except CellTimeout:
            error = (f"CellTimeout: the cell used more than {self.cpu_s:.0f} s of computing time and was "
                     "stopped (robot calls do not count). Variables defined so far are kept.")
        except EpisodeStopped as exc:
            error = f"EpisodeOver: {exc}"
            stopped = True
        except KeyboardInterrupt:
            error = "Interrupted: the cell was idle too long (sleeping or waiting) and was stopped."
        except SyntaxError as exc:
            error = "".join(traceback.format_exception_only(type(exc), exc)).rstrip()
        except BaseException as exc:  # noqa: BLE001 - everything the cell raises is reported
            error = _cell_traceback(exc)
        finally:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            signal.setitimer(signal.ITIMER_PROF, 0)
            sys.stdout, sys.stderr = old_out, old_err
        if error is not None and len(error) > ERROR_CAP:
            error = f"{error[:ERROR_CAP * 3 // 4]}\n[... cut ...]\n{error[-ERROR_CAP // 4:]}"
        return capture.text(), error, stopped

    def _execute(self, code: str, filename: str) -> None:
        tree = ast.parse(code, filename, "exec")
        tail = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            tail = ast.Expression(tree.body.pop().value)
        exec(compile(tree, filename, "exec"), self.ns)
        if tail is not None:
            value = eval(compile(tail, filename, "eval"), self.ns)
            if value is not None:
                print(repr(value))

    def serve(self) -> None:
        while True:
            try:
                kind, *said = self.wire.receive(self.conn)
            except (EOFError, OSError):
                return
            if kind == "exec":
                self.wire.tell(self.conn, "done", *self.run_cell(said[0]))
            elif kind == "quit":
                return


def _cell_traceback(exc: BaseException) -> str:
    """The exception with only the cell's own frames (the worker's internals are noise)."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename.startswith("<cell")]
    lines = []
    if frames:
        lines.append("Traceback (cell lines):")
        for f in frames[-6:]:
            src = f"  {f.line.strip()}" if f.line else ""
            lines.append(f"  line {f.lineno}:{src}")
    try:
        text = str(exc)
    except Exception:  # noqa: BLE001 - an exception class of the cell's own
        text = ""
    lines.append(f"{type(exc).__name__}: {text}" if text else type(exc).__name__)
    return "\n".join(lines)


def main(argv: list[str]) -> None:
    """argv: the socket's number, the workspace, the folder this package is in, the computing time of a cell (s), the
    class of ``robot`` (module:name)."""
    conn, workspace, root, cpu_s = Connection(int(argv[0])), Path(argv[1]), Path(argv[2]), float(argv[3])
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the host interrupts cells, never the loop
    end_with_host()
    workspace.mkdir(parents=True, exist_ok=True)
    os.chdir(workspace)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_CAP, FILE_CAP))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_CAP, MEMORY_CAP))
    # before numpy and OpenCV are loaded: they start threads of their own, which get the locks this way
    locked, note = confine(sorted({sys.prefix, sys.base_prefix, sys.exec_prefix, str(root / "skyrua"),
                                   "/usr/lib", "/usr/lib64", "/lib", "/lib64", "/usr/share/zoneinfo",
                                   "/etc/ld.so.cache", "/etc/localtime", "/dev/null", "/dev/urandom"}), [str(workspace)])
    # what cells may import is loaded here; OpenCV is not in every installation
    import json  # noqa: F401
    import random  # noqa: F401
    import statistics  # noqa: F401

    try:
        import cv2
        cv2.setNumThreads(2)
    except Exception:  # noqa: BLE001
        pass
    worker = Worker(conn, workspace, cpu_s, argv[4])
    worker.wire.tell(conn, "ready", os.getpid(), locked, note)
    worker.serve()
