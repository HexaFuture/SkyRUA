"""Messages between the host and the sandboxed worker, over a Unix socket pair.

The host sends pickled objects.  The worker sends JSON, checked as it is read: plain values, and the few result types
that a call takes back.
"""

from __future__ import annotations

import dataclasses
import json
import pickle
from multiprocessing.connection import Connection
from typing import Any

import numpy as np

from ..robot.results import ArmStatus, Move, PlannedGrip, Spot

#: The results that a call takes as an argument: points (goto, to_pixel, look) and dry runs to go on from.
RESULTS = {cls.__name__: cls for cls in (Spot, ArmStatus, Move, PlannedGrip)}
#: The longest message that the host reads (bytes), and the most numbers that a call takes in one array.
LONGEST, ARRAY_MAX = 8 << 20, 10_000


class BadMessage(Exception):
    """What came from the worker is not one of its messages."""


# -- host to worker ----------------------------------------------------------------------------------
def send(conn: Connection, *message: Any) -> None:
    conn.send_bytes(pickle.dumps(message, protocol=pickle.HIGHEST_PROTOCOL))


def receive(conn: Connection) -> tuple:
    return pickle.loads(conn.recv_bytes())


# -- worker to host ----------------------------------------------------------------------------------
def tell(conn: Connection, *message: Any) -> None:
    data = json.dumps(message).encode()
    if len(data) > LONGEST:
        raise TypeError("too much in one call")
    conn.send_bytes(data)


def hear(conn: Connection) -> tuple:
    """The worker's next message: ("ready", pid, locked, note), ("call", number, name, args, kwargs) or
    ("done", output, error or None, stopped)."""
    message = json.loads(conn.recv_bytes(LONGEST))
    kinds = [type(v) for v in message] if isinstance(message, list) else []
    if kinds == [str, int, bool, str] and message[0] == "ready":
        return tuple(message)
    if kinds == [str, int, str, list, list] and message[0] == "call":
        args, kwargs = unpack(message[3]), unpack(message[4])
        if isinstance(args, tuple) and isinstance(kwargs, dict):
            return (*message[:3], args, kwargs)
    if kinds in ([str, str, str, bool], [str, str, type(None), bool]) and message[0] == "done":
        return tuple(message)
    raise BadMessage("no message of the worker's")


def pack(value: Any) -> Any:
    """A call's argument as JSON holds it: what is more than a word or a number becomes a list that begins with its
    kind.  TypeError for what no call takes."""
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, np.ndarray):
        if value.size > ARRAY_MAX:
            raise TypeError(f"a robot call takes no array of {value.size} numbers")
        return pack(value.tolist())
    if isinstance(value, tuple):
        return ["tuple", *map(pack, value)]
    if isinstance(value, (list, set, frozenset, range)):
        return ["list", *map(pack, value)]
    if isinstance(value, dict):
        return ["dict", *([str(k), pack(v)] for k, v in value.items())]
    kind = type(value).__name__
    if RESULTS.get(kind) is type(value):
        return ["result", kind, *([f.name, pack(getattr(value, f.name))] for f in dataclasses.fields(value))]
    raise TypeError(f"a robot call takes no {kind}")


def unpack(value: Any) -> Any:
    """What :func:`pack` made, again; BadMessage (or another error) for anything else."""
    if not isinstance(value, list):
        if isinstance(value, dict):
            raise BadMessage("a bare JSON object")
        return value
    kind, *rest = value or [None]
    if kind == "tuple":
        return tuple(unpack(v) for v in rest)
    if kind == "list":
        return [unpack(v) for v in rest]
    if kind == "dict":
        return {str(k): unpack(v) for k, v in rest}
    if kind == "result" and rest and isinstance(rest[0], str) and rest[0] in RESULTS:
        cls, fields = RESULTS[rest[0]], {str(k): unpack(v) for k, v in rest[1:]}
        if fields.keys() == {f.name for f in dataclasses.fields(cls)}:
            return cls(**fields)
    raise BadMessage(f"a value of no known kind ({str(kind)[:40]!r})")
