"""What the cells give to a call, checked and turned into numbers."""

from __future__ import annotations

import math

import numpy as np

from ..errors import Refused
from . import results as R


def point_of(value) -> np.ndarray:
    """A world point from a tuple, an array, a Spot or an arm's status (where the arm is)."""
    if isinstance(value, R.Spot):
        if value.xyz is None:
            raise R.NotFound(f"the Spot has no world point: {value.warning}")
        value = value.xyz
    elif isinstance(value, R.ArmStatus):
        value = value.at
    return three_numbers(value, "a world point is three numbers (x, y, z) in metres")


def three_numbers(value, refusal: str) -> np.ndarray:
    try:
        p = np.asarray(value, float).reshape(-1)
    except (TypeError, ValueError):
        raise Refused(refusal) from None
    if p.size != 3 or not np.all(np.isfinite(p)):
        raise Refused(refusal)
    return p


def degrees_of(v, name: str) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Refused(f"{name} is a number of degrees") from None
    if not math.isfinite(f):
        raise Refused(f"{name} is a number of degrees")
    return f


def opening_of(opening) -> float:
    """A gripper's opening, 0 (closed) to 1 (open)."""
    if isinstance(opening, str):
        word = opening.strip().lower()
        if word in ("open", "opened"):
            return 1.0
        if word in ("close", "closed", "shut"):
            return 0.0
        raise Refused(f"gripper opening must be 0..1, 'open' or 'close', not {opening!r}")
    try:
        value = float(opening)
    except (TypeError, ValueError):
        raise Refused(f"gripper opening must be 0..1, 'open' or 'close', not {opening!r}") from None
    if not 0.0 <= value <= 1.0:
        raise Refused(f"gripper opening must be between 0 (closed) and 1 (open), not {value}")
    return value
