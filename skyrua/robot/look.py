"""``robot.look``: the current pictures of some cameras, drawn on, as parts of the cell's answer."""

from __future__ import annotations

from typing import Callable

import numpy as np

from ..errors import Refused
from ..vision import overlay
from ..vision.cameras import Camera
from .arguments import point_of
from .results import Picture

#: Takes one picture: its kind, the picture, a line about it, and which part of which camera's picture it shows (so that
#: a click on it finds the camera's pixel; None when it shows several).
Attach = Callable[[str, np.ndarray, str, "dict | None"], None]


def cameras_named(cams, every, check: Callable[[str], str]) -> list[str]:
    """The cameras that ``look(cams)`` asks for, of ``every`` one there is."""
    names = list(every) if cams in ("all", None) else [cams] if isinstance(cams, str) else list(cams)
    if not names:
        raise Refused("look: name at least one camera")
    return [check(c) for c in names]


def look(names: list[str], images: dict[str, np.ndarray], cameras: dict[str, Camera], attach: Attach, *, grid=False, marks=None,
         crop=None, zoom=None, tile=False, note=None) -> Picture:
    """Draw on the pictures (``images``) of the cameras ``names`` and attach them."""
    if crop is not None and len(names) > 1:
        raise Refused("look: crop applies to one camera at a time")
    rendered, notes = [], []
    for cam in names:
        image = images.get(cam)
        if image is None:
            notes.append(f"no {cam} picture")
            continue
        view, more = overlay.render(image, cam=cam, grid=bool(grid), marks=marks, crop=crop, zoom=zoom,
                                    project=lambda p, c=cameras[cam]: c.pixel(point_of(p)))
        rendered.append((cam, view))
        notes += more
    if not rendered:
        raise Refused("look: none of those pictures is available")
    extras = [w for w, on in (("grid", grid), ("marks", marks), ("crop", crop)) if on]
    extra = f" ({', '.join(extras)})" if extras else ""
    what = ", ".join(c for c, _ in rendered) + extra
    end = f" — {note}" if note else ""
    side_by_side = bool(tile) and len(rendered) > 1
    if side_by_side:
        attach("look", overlay.side_by_side([view.image for _, view in rendered]), f"look: {what}{end} (side by side)", None)
    else:
        for cam, view in rendered:
            attach("look", view.image, f"look: {cam}{extra}{end}",
                   {"cam": cam, "x0": view.x0, "y0": view.y0, "zoom": round(view.zoom, 4)})
    return Picture(cams=[c for c, _ in rendered], what=what + (", side by side" if side_by_side else ""), notes=notes)
