"""World points from the pictures of a camera that measures depth: a real robot's.

A :class:`DepthView` is one such picture with its camera, its depth and the pixels that show the robot itself;
:func:`to_world` is ``robot.to_world`` on them.  Everything is in the robot's world frame.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..errors import Refused
from ..robot.results import Spot
from .cameras import Camera, pixel_of, triangulate

#: Depth readings (m) outside this range are none.
NEAR, FAR = 0.02, 8.0
#: The depth of a pixel is the median of the readings in this window (pixels) that lie on the pixel's surface: within
#: this (m) of its own.
WINDOW, SAME_SURFACE_M = 5, 0.02
#: Two rays to one point pass closer than this (m); views less than PAIR_MIN_DEG apart leave the distance along them
#: uncertain; a ray this flat (degrees) grazes a plane.
PAIR_GAP_M = 0.005
PAIR_MIN_DEG = 3.0
GRAZING_DEG = 10.0


@dataclass
class DepthView:
    """One camera's picture."""

    image: np.ndarray  # RGB uint8 (H, W, 3)
    depth: np.ndarray  # float32 (H, W): metres along the optical axis
    camera: Camera
    robot: np.ndarray  # bool (H, W): the pixels that show the robot

    def depth_at(self, x: int, y: int) -> float | None:
        """The depth (m) at a pixel, not mixed with that of another surface beside it; None without a reading.  The
        robot's pixels count only when the pixel itself shows the robot."""
        h, w = self.depth.shape
        r = WINDOW // 2
        rows, cols = slice(max(0, y - r), min(h, y + r + 1)), slice(max(0, x - r), min(w, x + r + 1))
        d = self.depth[rows, cols]
        with np.errstate(invalid="ignore"):
            ok = np.isfinite(d) & (d > NEAR) & (d < FAR)
            if not self.robot[y, x]:
                ok &= ~self.robot[rows, cols]
            if ok[y - rows.start, x - cols.start]:
                ok &= np.abs(d - self.depth[y, x]) < SAME_SURFACE_M
        return float(np.median(d[ok])) if ok.any() else None


def to_world(views: dict[str, DepthView], cam: str, xy, *, z=None, pair=None) -> Spot:
    """The world point seen at pixel ``xy`` of ``cam``: from its depth, where the pixel's ray meets the plane at height
    ``z``, or triangulated with the same point in a second camera (``pair``: its name and the pixel there)."""
    view = views[cam]
    xy = pixel_of(xy, view.camera)
    if z is not None:
        return _on_plane(view.camera, xy, z)
    if pair is not None:
        second = views[pair[0]].camera
        return _from_pair(view.camera, xy, second, pixel_of(pair[1], second))
    camera = view.camera
    x, y = min(round(xy[0]), camera.width - 1), min(round(xy[1]), camera.height - 1)
    d = view.depth_at(max(x, 0), max(y, 0))
    if d is None:
        return Spot(None, cam, xy, "the depth picture", warning="no depth was measured there (a shiny, clear or dark surface, an "
                    "edge, or too near): pick beside it, or give z= or pair=")
    origin, direction = camera.ray(xy)
    p = origin + direction * (d / -float(direction @ camera.pose[:3, 2]))  # d is along the optical axis, the camera's -z
    warning = "that pixel shows the robot itself" if view.robot[max(y, 0), max(x, 0)] else None
    return Spot(_rounded(p), cam, xy, "the depth picture", warning=warning,
                mm_per_px=round(1000 * d / min(camera.fx, camera.fy), 1))


def _on_plane(camera: Camera, xy: tuple[float, float], z) -> Spot:
    try:
        z = float(z)
    except (TypeError, ValueError):
        raise Refused("z is a height in metres") from None
    if not math.isfinite(z):
        raise Refused("z is a height in metres")
    origin, d = camera.ray(xy)
    source = f"plane z = {z:.3f}"
    t = (z - origin[2]) / d[2] if abs(d[2]) > 1e-6 else -1.0
    if t <= 0:
        return Spot(None, camera.name, xy, source, warning="the ray does not meet that plane in front of the camera")
    p = origin + t * d
    elev = math.degrees(math.asin(min(1.0, abs(float(d[2])))))
    warning = (f"the ray grazes the plane ({elev:.0f}°): small picking errors move the point a lot"
               if elev < GRAZING_DEG else None)
    per_px = 1000.0 * float(np.linalg.norm(p - origin)) / min(camera.fx, camera.fy) / max(abs(float(d[2])), 1e-3)
    return Spot(_rounded(p), camera.name, xy, source, warning=warning, mm_per_px=round(per_px, 1))


def _from_pair(first: Camera, xy: tuple[float, float], second: Camera, xy2: tuple[float, float]) -> Spot:
    (o1, d1), (o2, d2) = first.ray(xy), second.ray(xy2)
    p, gap, angle = triangulate(o1, d1, o2, d2)
    found = dict(cam=first.name, px=xy, source=f"two views ({first.name} + {second.name})", gap_mm=round(1000 * gap, 1),
                 angle_deg=round(angle, 1))
    if (p - o1) @ d1 <= 0 or (p - o2) @ d2 <= 0:
        return Spot(None, **found, warning="the rays meet behind a camera: the two pixels are not the same point")
    per_px = 1000.0 * max(float(np.linalg.norm(p - o1)) / min(first.fx, first.fy),
                          float(np.linalg.norm(p - o2)) / min(second.fx, second.fy)) \
        / max(math.sin(math.radians(angle)), 1e-3)
    warnings = []
    if gap > PAIR_GAP_M:
        warnings.append(f"the rays pass {1000 * gap:.0f} mm apart: the two pixels probably do not show the same point")
    if angle < PAIR_MIN_DEG:
        warnings.append(f"the views differ by only {angle:.0f}°: the distance along the rays is uncertain")
    return Spot(_rounded(p), **found, warning="; ".join(warnings) or None, mm_per_px=round(per_px, 1))


def _rounded(p: np.ndarray) -> tuple[float, float, float]:
    return tuple(round(float(v), 4) for v in p)
