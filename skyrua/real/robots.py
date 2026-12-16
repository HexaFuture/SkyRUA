"""The real robots of this machine: the file that names them, and how each one stands, for the lobby.

``--robots FILE`` is a JSON object, the robots by name::

    {"piper-x": {"kind": "urai", "url": "http://127.0.0.1:7860"},
     "fr3":     {"kind": "franka", "url": "http://192.0.2.7:7861", "token_env": "FR3_TOKEN", "speed_m_s": 0.08}}

``kind`` is one of :data:`.kinds.KINDS` and ``url`` the address of the robot's service.  A token is never in the file:
``token_env`` names the environment variable that has it (by default URAI_TOKEN or FRANKA_TOKEN).  ``speed_m_s`` is how
fast the hands go (0.12 unless told otherwise), ``title`` what the page calls the robot.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from .client import Client, NoAnswer, ServiceError
from .kinds import KINDS, going_on, read_only, simulated, trouble_of

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
SPEED_M_S, SPEED_MAX_M_S = 0.12, 0.5
#: A robot is asked how it stands every ASK_S while somebody has looked at the lobby within the last LOOKED_S; what it said
#: counts for FRESH_S, and whoever looks first waits for it for WAIT_S at most (seconds).
ASK_S, LOOKED_S, FRESH_S, WAIT_S = 3.0, 30.0, 15.0, 1.0


class Robot:
    """One robot, as the manager knows it."""

    def __init__(self, name: str, given: dict[str, Any]):
        about = dict(given)
        kind, url = about.pop("kind", None), about.pop("url", None)
        if not NAME.fullmatch(name):
            raise ValueError(f"the robot's name {name!r}: letters, digits, - and _, 40 at most")
        if kind not in KINDS:
            raise ValueError(f"{name}: kind is {' or '.join(map(repr, KINDS))}, not {kind!r}")
        if not isinstance(url, str):
            raise ValueError(f"{name}: url is the address of the robot's service, http://HOST:PORT")
        self.name, self.kind, self.url = name, KINDS[kind], url.rstrip("/")
        self.title = str(about.pop("title", "") or "")
        self.token_env = str(about.pop("token_env", "") or self.kind.token_env)
        self.speed_m_s = about.pop("speed_m_s", SPEED_M_S)
        if isinstance(self.speed_m_s, bool) or not isinstance(self.speed_m_s, (int, float)) or not 0 < self.speed_m_s <= SPEED_MAX_M_S:
            raise ValueError(f"{name}: speed_m_s is a number above 0 and up to {SPEED_MAX_M_S}")
        if about:
            raise ValueError(f"{name}: unknown {', '.join(about)} (there are kind, url, title, token_env and speed_m_s)")
        self.client = Client(self.url, self.token())  # also: is it an address?
        self.status: dict | None = None
        self.heard = -1e9  # when it last answered, and was last asked about
        self.looked = -1e9
        self.error = ""
        self.asked = threading.Event()  # since somebody began to look: it has been, or was waited for in vain

    def token(self) -> str:
        return os.environ.get(self.token_env, "")

    def watch(self) -> None:
        threading.Thread(target=self._watch, name=f"robot {self.name}", daemon=True).start()

    def _watch(self) -> None:
        while True:
            if time.monotonic() - self.looked < LOOKED_S:
                try:
                    status = self.client.state()
                    simulated(status), going_on(status), trouble_of(status)  # it has what is read from it below
                    self.status, self.heard, self.error = status, time.monotonic(), ""
                except (NoAnswer, ServiceError, LookupError, TypeError, AttributeError, ValueError) as exc:
                    self.error = str(exc) if isinstance(exc, (NoAnswer, ServiceError)) else "the service answers something else"
                self.asked.set()
                time.sleep(ASK_S)
            else:
                time.sleep(0.2)

    def fresh(self) -> dict | None:
        """What it said last, unless that was too long ago."""
        return self.status if time.monotonic() - self.heard < FRESH_S else None

    def look(self) -> None:
        """Somebody wants to know how it stands: it is asked, from now on."""
        if time.monotonic() - self.looked > LOOKED_S:
            self.asked.clear()
        self.looked = time.monotonic()

    def info(self) -> dict:
        """What the lobby shows of it."""
        status = self.fresh()
        out = {"name": self.name, "kind": self.kind.name, "title": self.title,
               "kind_title": dict(zip(("zh", "en"), self.kind.title)),
               # None: it has not answered yet
               "reachable": True if status is not None else False if self.error else None, "error": self.error,
               "speed_m_s": self.speed_m_s}
        if status is not None:
            trouble = trouble_of(status)
            out.update(model=str(status["backend"].get("name", "")), simulated=simulated(status), read_only=read_only(status),
                       moving=going_on(status), trouble=dict(zip(("zh", "en"), trouble)) if trouble else None)
        return out


def infos(robots: list[Robot]) -> list[dict]:
    """What the lobby shows of them.  Those of which nothing fresh is known are asked first, all at once; one that does not
    answer in time holds up this request, and not the next ones."""
    until = time.monotonic() + WAIT_S
    for robot in robots:
        robot.look()
    for robot in robots:
        if robot.fresh() is None and not robot.asked.wait(max(0.0, until - time.monotonic())):
            robot.asked.set()
    return [robot.info() for robot in robots]


def robots_of(path: str) -> dict[str, Robot]:
    """The robots that a file names; ValueError when something is wrong with it."""
    if not path:
        return {}
    try:
        given = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"--robots {path}: {exc.strerror}") from None
    except ValueError as exc:
        raise ValueError(f"--robots {path}: not JSON: {exc}") from None
    if not isinstance(given, dict) or not all(isinstance(v, dict) for v in given.values()):
        raise ValueError(f"--robots {path}: a JSON object, the robots by name (config/robots.example.json)")
    out = {name: Robot(name, about) for name, about in given.items()}
    places: dict[str, str] = {}
    for robot in out.values():
        if robot.url in places:
            raise ValueError(f"--robots {path}: {places[robot.url]} and {robot.name} are the same robot ({robot.url})")
        places[robot.url] = robot.name
    return out
