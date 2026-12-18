"""The HTTP requests that both kinds of service answer.

A motion is a draft, then a preview (the plan, checked), then the execution of that plan, whose end ``/api/state``
tells.  What only reads is asked again when the connection breaks, though not when the answer takes too long; a motion
is never sent twice.

The service counts every Stop, whoever pressed it, in ``cancel_epoch``.  A plan and its execution carry the count they
were asked under: the service refuses them after a Stop, however late they arrive.
"""

from __future__ import annotations

import http.client
import json
from typing import Iterator
from urllib.parse import urlparse

#: How long an answer may take (seconds): the state and a Stop, other reading and the start of a motion, a picture with
#: its depth, a plan.
QUICK_S, READ_S, OBSERVE_S, PLAN_S = 2.5, 10.0, 30.0, 180.0
#: A motion that nobody has followed for this long is stopped by the service (the FR3's; URAI knows no such thing).
WATCH_S = 3.0
#: The largest JPEG that is read (bytes).
PICTURE_MAX = 16 << 20


class ServiceError(Exception):
    """The service refuses, with an HTTP status: 409 when it cannot be done now or as asked."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


class NoAnswer(ConnectionError):
    """The service cannot be reached, or broke off; ``late``: nothing came in the time there was."""

    def __init__(self, text: str, late: bool = False):
        super().__init__(text)
        self.late = late


class Client:
    def __init__(self, url: str, token: str = ""):
        where = urlparse(url)
        if where.scheme not in ("http", "https") or not where.hostname:
            raise ValueError(f"{url!r} is not the address of a service (http://HOST:PORT)")
        self.link = http.client.HTTPSConnection if where.scheme == "https" else http.client.HTTPConnection
        self.host, self.port, self.base = where.hostname, where.port, where.path.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def _ask(self, method: str, path: str, body: dict | None, timeout: float) -> bytes:
        link = self.link(self.host, self.port, timeout=timeout)
        try:
            data = None if body is None else json.dumps(body).encode()
            headers = self.headers if data is None else {**self.headers, "Content-Type": "application/json"}
            link.request(method, self.base + path, body=data, headers=headers)
            answer = link.getresponse()
            data = answer.read()
        except (OSError, http.client.HTTPException) as exc:
            raise NoAnswer(f"the robot's service does not answer ({type(exc).__name__}: {exc})", isinstance(exc, TimeoutError)) from None
        finally:
            link.close()
        if answer.status != 200:
            try:
                detail = json.loads(data)["detail"]
            except (ValueError, KeyError, TypeError):
                detail = data[:200].decode("utf-8", "replace")
            raise ServiceError(answer.status, detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False))
        return data

    def _json(self, method: str, path: str, body: dict | None = None, timeout: float = READ_S, again: bool = True) -> dict:
        try:
            return json.loads(self._ask(method, path, body, timeout))
        except NoAnswer as exc:
            if exc.late or not again:
                raise
        return json.loads(self._ask(method, path, body, timeout))

    # -- reading ---------------------------------------------------------------------------------------
    def model(self) -> dict:
        """The robot: its name, arms (bases, openings), table height and cameras."""
        return self._json("GET", "/api/harness/model")

    def state(self, follow: str = "") -> dict:
        """How the robot stands; ``follow`` is the execution that is waited for (asked once: the next look comes soon)."""
        return self._json("GET", "/api/state" + (f"?follow={follow}" if follow else ""), timeout=QUICK_S, again=not follow)

    def observe(self, camera: str) -> dict:
        """One camera's RGB-D picture (npy, base64), its intrinsics and pose, the arms and their capsules."""
        return self._json("POST", "/api/harness/observe", {"camera": camera}, OBSERVE_S)

    def picture(self, path: str) -> bytes:
        """A JPEG, as the robot's page shows it: it may be asked for at any time, also while the robot moves."""
        return self._ask("GET", path, None, READ_S)

    def stream(self, path: str) -> Iterator[tuple[bytes, float]]:
        """The JPEGs of a motion picture (multipart/x-mixed-replace), as they come, and how old each is (s): a service may send its
        last one again while its camera gives none.  NoAnswer when it breaks off."""
        link = self.link(self.host, self.port, timeout=READ_S)
        try:
            link.request("GET", self.base + path, headers=self.headers)
            answer = link.getresponse()
            if answer.status != 200:
                raise ServiceError(answer.status, f"no pictures at {path}")
            while True:
                size, age_s, line = None, 0.0, b""
                while size is None or line.strip():  # the part's headers, to the empty line after them
                    line = answer.readline(1000)
                    if not line:
                        raise NoAnswer("the pictures have ended")
                    name, _, value = line.partition(b":")
                    if name.strip().lower() == b"content-length":
                        size = int(value)
                    elif name.strip().lower() == b"x-age-ms":
                        age_s = float(value) / 1000.0
                if not 0 < size <= PICTURE_MAX:
                    raise NoAnswer(f"a picture of {size} bytes")
                yield answer.read(size), age_s
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise exc if isinstance(exc, NoAnswer) else NoAnswer(f"the pictures broke off ({type(exc).__name__}: {exc})") from None
        finally:
            link.close()

    # -- moving ----------------------------------------------------------------------------------------
    def draft(self, observation_id: str, arms: dict) -> int:
        """What each arm is to do, seen in the picture ``observation_id``; the draft's number."""
        return self._json("PUT", "/api/draft", {"observation_id": observation_id, "completion": "hold", "arms": arms})["revision"]

    def plan(self, draft: int, stops: int, planning_only: bool = False) -> dict:
        """The plan of a draft, checked; refused when Stop was pressed more than ``stops`` times."""
        return self._json("POST", "/api/preview?trajectory=full",
                          {"expected_revision": draft, "expected_cancel_epoch": stops, "planning_only": planning_only},
                          PLAN_S, again=False)

    def discard_preview(self, plan_id: str) -> None:
        """Discard only the stationary preview we just made, even when URAI refreshed its observation."""
        if self.state().get("preview_id") != plan_id:
            raise ServiceError(409, "The preview changed during takeover.")
        self._json("DELETE", "/api/draft", again=False)

    def execute(self, plan_id: str, stops: int) -> dict:
        """Start a plan; the execution, which goes on.  After NoAnswer it may or may not have begun, or begin yet."""
        return self._json("POST", "/api/execute", {"preview_id": plan_id, "cancel_epoch": stops, "watch_s": WATCH_S},
                          again=False)

    def cancel(self) -> dict:
        """Stop what is being planned or runs; a plan that was made before this is not carried out any more."""
        return self._json("POST", "/api/cancel", {}, QUICK_S)
