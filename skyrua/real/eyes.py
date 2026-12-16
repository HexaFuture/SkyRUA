"""The robot's pictures for the page and for the records, taken while somebody looks or when a new one is asked for, one
camera and one request at a time.

They are not the cells' pictures: those are taken with their depth when the code asks for them (and shown here too, being
the newest).  Nothing is asked of a camera that did not answer for a while, and nothing of one whose picture costs the
robot's computer much while the robot moves (:attr:`~.kinds.Kind.slow_pictures`).
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable

import cv2
import numpy as np

from .client import Client, NoAnswer, ServiceError
from .kinds import Kind

#: A camera's picture is wanted for this long after somebody asked for it; a new one is taken every EVERY_S, of a costly
#: camera every SLOW_S; after a failure it is left alone for REST_S; a single new one is tried for TRY_S (seconds).
WANTED_S, EVERY_S, SLOW_S, REST_S, TRY_S = 6.0, 0.4, 2.5, 8.0, 10.0
#: What a service gives as its picture of now was seen by the camera up to this long before (s).
LAG_S = 0.15


class Eyes:
    def __init__(self, client: Client, kind: Kind, moving: Callable[[], bool]):
        self.client, self.kind, self.moving = client, kind, moving
        self.lock = threading.Condition()  # told of every new picture
        self.newest: dict[str, tuple[float, np.ndarray]] = {}  # per camera: the picture, and since when it was being taken
        self.wanted: dict[str, float] = {}  # when it was last asked for
        self.needed: dict[str, tuple[float, float]] = {}  # one taken after this is asked for, and until when
        self.rest: dict[str, float] = {}  # not asked before this
        self.closed = False
        self.threads = [threading.Thread(target=self._take, name="pictures", daemon=True)]
        if kind.stream:
            self.threads.append(threading.Thread(target=self._stream, name="pictures of " + kind.plan_camera, daemon=True))

    def open(self) -> None:
        for thread in self.threads:
            thread.start()

    def close(self) -> None:
        self.closed = True

    def put(self, cam: str, image: np.ndarray, at: float) -> None:
        """A picture that was asked for, or came, at ``at`` (time.monotonic)."""
        with self.lock:
            self.newest[cam] = at, image
            self.lock.notify_all()

    def want(self, cam: str) -> None:
        """Somebody looks at it: new pictures are taken for a while."""
        self.wanted[cam] = time.monotonic()

    def after(self, at: float, cams, for_s: float) -> dict[str, np.ndarray]:
        """The pictures of ``cams`` that were taken after ``at`` (time.monotonic), waited for ``for_s`` seconds at most; a camera that
        has none yet is asked for one, also after that."""
        now = time.monotonic()
        for cam in cams:
            self.needed[cam] = at, now + TRY_S

        def missing() -> list[str]:
            return [cam for cam in cams if self._taken(cam) <= at and time.monotonic() > self.rest.get(cam, 0.0)]

        with self.lock:
            self.lock.wait_for(lambda: self.closed or not missing(), timeout=for_s)
            return {cam: self.newest[cam][1] for cam in cams if self._taken(cam) > at}

    def _taken(self, cam: str) -> float:
        return self.newest[cam][0] if cam in self.newest else -math.inf

    def ages(self) -> dict[str, float]:
        """How old each camera's picture is (seconds)."""
        now = time.monotonic()
        with self.lock:
            return {cam: round(now - at, 1) for cam, (at, _) in self.newest.items()}

    def _looked_at(self, cam: str) -> bool:
        return time.monotonic() - self.wanted.get(cam, -math.inf) < WANTED_S

    def _asked(self, cam: str) -> bool:
        """A single new picture is asked for."""
        at, until = self.needed.get(cam, (-math.inf, 0.0))
        return self._taken(cam) <= at and time.monotonic() < until

    def _due(self, cam: str) -> bool:
        now, slow = time.monotonic(), cam in self.kind.slow_pictures
        if now <= self.rest.get(cam, 0.0) or slow and self.moving():
            return False
        return self._asked(cam) or self._looked_at(cam) and now - self._taken(cam) > (SLOW_S if slow else EVERY_S)

    def _decoded(self, cam: str, data: bytes, at: float) -> None:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise NoAnswer(f"{cam}: not a picture")
        self.put(cam, cv2.cvtColor(image, cv2.COLOR_BGR2RGB), at - LAG_S)

    def _take(self) -> None:
        while not self.closed:
            for cam, path in self.kind.pictures.items():
                if self._due(cam) and not self.closed:
                    at = time.monotonic()
                    try:
                        self._decoded(cam, self.client.picture(path), at)
                    except (NoAnswer, ServiceError, cv2.error):
                        with self.lock:
                            self.rest[cam] = time.monotonic() + REST_S
                            self.lock.notify_all()
            time.sleep(0.05)

    def _stream(self) -> None:
        """The main camera's motion picture, while it is wanted."""
        cam = self.kind.plan_camera
        shown = 0.0
        while not self.closed:
            if self._looked_at(cam) or self._asked(cam):
                try:
                    for data, age_s in self.client.stream(self.kind.stream):
                        now = time.monotonic()
                        if self.closed or not (self._looked_at(cam) or self._asked(cam)):
                            break
                        if now - shown > EVERY_S / 4:
                            shown = now
                            self._decoded(cam, data, now - age_s)
                except (NoAnswer, ServiceError, cv2.error):
                    time.sleep(1.0)
            time.sleep(0.05)
