"""The surface under a pixel (``robot.to_world`` without ``z=`` or ``pair=``).

Where the surface has texture, the cameras' pictures show the same patch of it, which fixes its
height (:func:`.depth.level_depth`).  Elsewhere the pixel is taken to show the table top, and the
spot says so.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np

from ..errors import Refused
from ..robot.results import Spot
from ..state import ArmReading, Snapshot
from ..world import ARMS, GRIPPER_EPS, TABLE_Z
from .cameras import Camera, cameras_for
from .depth import level_depth
from .robotmask import robot_mask
from .spots import on_plane, pixel_of


@dataclass
class View:
    """One camera's picture, and which of its pixels show the robot itself."""

    camera: Camera
    image: np.ndarray
    arms: dict[str, ArmReading]
    openings: dict[str, float] | None = None

    @cached_property
    def robot(self) -> np.ndarray:
        return robot_mask(self.camera, self.arms, self.openings)


class Surfaces:
    def __init__(self, host):
        self.host = host
        self._views: tuple[int, dict[str, View]] | None = None

    def views(self) -> dict[str, View]:
        """The current pictures (kept per observation, so that the robot is drawn once)."""
        snap = self.host.snap
        if self._views is None or self._views[0] != snap.seq:
            openings = self._openings(snap)
            cams = cameras_for(snap)
            self._views = (snap.seq, {name: View(cams[name], snap.images[name], snap.arms, openings)
                                      for name in cams if snap.images.get(name) is not None})
        return self._views[1]

    def _openings(self, snap: Snapshot) -> dict[str, float] | None:
        """Finger openings for squeezing grippers (their readings lag the fingers)."""
        driver = self.host.driver
        return {arm: min(1.0, float(snap.arms[arm].gripper) + GRIPPER_EPS) for arm in ARMS
                if driver.squeezing(arm)} or None

    def spot(self, cam: str, xy) -> Spot:
        views = self.views()
        if cam not in views:
            raise Refused(f"no {cam} picture in the latest observation")
        camera = views[cam].camera
        xy = pixel_of(xy, camera)
        match = level_depth(views, cam, xy, floor=TABLE_Z)
        if match.point is None:
            spot = on_plane(camera, xy, TABLE_Z, "the table top")
            note = ("no match between the cameras' pictures there: assumed the table top; for a point on an object "
                    "give z= or pair=")
            spot.warning = note if spot.warning is None else f"{note}; {spot.warning}"
            return spot
        dist = float(np.linalg.norm(match.point - camera.position))
        return Spot(tuple(round(float(v), 4) for v in match.point), cam, xy,
                    f"the same surface in {' and '.join(match.cams)}",
                    mm_per_px=round(1000.0 * dist / camera.focal, 1))
