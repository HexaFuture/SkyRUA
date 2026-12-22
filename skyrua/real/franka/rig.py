"""What one FR3 cell is: read from a JSON file, nothing about a real cell is built in.

    {"name": "Franka FR3", "robot_ip": "<the robot's FCI address>", "table_z": 0.0,
     "t_world_base": [[...4x4...]], "tool_length_m": 0.1034, "tip_past_tcp_m": 0.009, "realtime": true, "dynamics_factor": 0.1,
     "gripper_speed_m_s": 0.05, "grasp_force_n": 20.0, "max_speed_m_s": 0.25, "plan_camera": "external",
     "cameras": {"external": {"serial": "<RealSense serial>", "width": 640, "height": 480, "fps": 30,
                              "t_world_camera": [[...4x4...]]},
                 "wrist": {"serial": "<RealSense serial>", "t_flange_camera": [[...4x4...]]}}}

Lengths are in metres, and poses are 4x4 matrices, row by row.  These have to be given:

* ``name``: what the board calls the robot.
* ``robot_ip``: the address at which the robot's control answers (its FCI).
* ``table_z``: the height of the table's top in the world frame, measured.  No part of the arm is planned below it.
* ``tool_length_m``: from the flange (fr3_link8) to the point between the finger pads, the TCP, which the motions drive; 0.1034
  for the Franka Hand with its own fingers.
* ``tip_past_tcp_m``: from there to the finger tips; 0.009 for its own fingers.  Both lengths depend on the fingers fitted, and
  with wrong ones the table check passes a finger that hits the table.
* ``plan_camera``: the camera whose pictures the motions are planned against, a fixed one.  The board wants ``external``.
* ``cameras``: the board wants two, ``external``, which is fixed, and ``wrist``, on the hand.  Each has its ``serial``, as text,
  and exactly one pose: ``t_world_camera`` for a fixed camera, ``t_flange_camera`` (from fr3_link8) for one on the hand; both are
  those of the colour picture, in OpenCV's axes (x right, y down, z into the picture).  It may have ``width``, ``height`` and
  ``fps`` (640, 480 and 30), which the camera must offer for colour and depth, and ``temporal_filter_alpha``, RealSense's
  smoothing of the depth over time, above 0 to 1: the smaller, the smoother and the slower to follow.  Without it there is none.

These have defaults:

* ``t_world_base``: where the robot's base stands in the world frame; the identity.
* ``realtime``: true; the robot is then driven from a real-time kernel only.  With false it is tried without one, and may stop
  on its way for commands that come late.
* ``dynamics_factor``: 0.1; the share of the FR3's limits for joint speed, acceleration and jerk that a motion may use, up to 1.
  The plans keep to it: with a small one the joints' speed, and not the hand's, often sets the pace.
* ``gripper_speed_m_s``: 0.05, which is also the most; how fast the fingers close and open.
* ``grasp_force_n``: 20; how hard they close, 40 at most.
* ``gripper_max_width_m``: optional soft cap on gripper opening in metres (e.g. 0.078 to stay clear of the 80 mm stop).
* ``max_speed_m_s``: 0.25; no motion takes the TCP faster, whatever is asked for: a higher ``speed_m_s`` in the board's
  config/robots.json is cut to this.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .arm import Fr3
from .driver import GRIPPER_FORCE_LIMIT_N, GRIPPER_SPEED_LIMIT_M_S

#: What a number in the file may be, from and to: a length in millimetres, for one, is none of these
RANGES = {"table_z": (-2.0, 2.0), "tool_length_m": (0.06, 0.5), "tip_past_tcp_m": (0.0, 0.2), "dynamics_factor": (0.01, 1.0),
          "gripper_speed_m_s": (0.01, GRIPPER_SPEED_LIMIT_M_S), "grasp_force_n": (1.0, GRIPPER_FORCE_LIMIT_N),
          "gripper_max_width_m": (0.01, 0.08),
          "max_speed_m_s": (0.01, 1.0), "width": (1, 4096), "height": (1, 4096), "fps": (1, 300),
          "temporal_filter_alpha": (0.01, 1.0)}
POSES = ("t_world_base", "t_world_camera", "t_flange_camera")


@dataclass(frozen=True)
class CameraMount:
    name: str
    serial: str
    width: int = 640
    height: int = 480
    fps: int = 30
    t_world_camera: np.ndarray | None = None
    t_flange_camera: np.ndarray | None = None
    temporal_filter_alpha: float | None = None

    def pose(self, arm: Fr3, q) -> np.ndarray:
        """The camera's world pose with the joints at ``q``."""
        if self.t_world_camera is not None:
            return self.t_world_camera
        return arm.flange(q) @ self.t_flange_camera


@dataclass(frozen=True)
class Rig:
    name: str
    robot_ip: str
    table_z: float
    tool_length_m: float
    tip_past_tcp_m: float
    plan_camera: str
    cameras: dict = field(default_factory=dict)
    t_world_base: np.ndarray = field(default_factory=lambda: np.eye(4))
    realtime: bool = True
    dynamics_factor: float = 0.1
    gripper_speed_m_s: float = 0.05
    grasp_force_n: float = 20.0
    gripper_max_width_m: float | None = None
    max_speed_m_s: float = 0.25

    def arm(self) -> Fr3:
        return Fr3(self.t_world_base, table_z=self.table_z, tool_length_m=self.tool_length_m,
                   tip_past_tcp_m=self.tip_past_tcp_m)


def _pose(value, what: str) -> np.ndarray:
    try:
        pose = np.asarray(value, float)
    except (TypeError, ValueError):
        pose = np.empty(0)
    turn = pose[:3, :3] if pose.shape == (4, 4) else np.zeros((3, 3))
    if not (np.allclose(turn @ turn.T, np.eye(3), atol=0.01) and np.linalg.det(turn) > 0 and np.all(np.abs(pose[:3, 3]) < 10.0)
            and np.allclose(pose[3], (0, 0, 0, 1))):
        raise ValueError(f"{what} must be a pose: a 4x4 matrix of a rotation and a place in metres, with the last row 0, 0, 0, 1")
    return pose


def _read(cls, data, what: str, **given):
    """``cls`` with the fields ``given`` and those of a JSON object; ValueError says which field is missing, unknown or wrong."""
    if not isinstance(data, dict):
        raise ValueError(f"{what} must be an object, {{...}}")
    fields = {f.name: f for f in dataclasses.fields(cls) if f.name not in given}
    wrong = [f"{name} is missing" for name, f in fields.items()
             if name not in data and f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING]
    wrong += [f"{name} is not known" for name in data if name not in fields]
    if wrong:
        raise ValueError(f"{what}: {', '.join(wrong)}")
    for name, value in data.items():
        if name in POSES:
            given[name] = _pose(value, f"{what}: {name}")
            continue
        wanted = fields[name].type.removesuffix(" | None")
        if type(value).__name__ not in {"float": ("float", "int")}.get(wanted, (wanted,)):
            word = {"str": "text in quotes", "bool": "true or false", "int": "a whole number", "float": "a number"}[wanted]
            raise ValueError(f"{what}: {name} must be {word}, not {json.dumps(value)}")
        low, high = RANGES.get(name, (None, None))
        if low is not None and not low <= value <= high:
            raise ValueError(f"{what}: {name} must be from {low} to {high}, not {value}")
        given[name] = value
    return cls(**given)


def _mount(name: str, data) -> CameraMount:
    mount = _read(CameraMount, data, f"camera {name}", name=name)
    if (mount.t_world_camera is None) == (mount.t_flange_camera is None):
        raise ValueError(f"camera {name}: give exactly one of t_world_camera and t_flange_camera")
    return mount


def rig_from_dict(data: dict) -> Rig:
    cameras = data.get("cameras") if isinstance(data, dict) else None
    if not isinstance(cameras, dict):
        raise ValueError('the rig must be an object, {...}, with its "cameras", an object too')
    cameras = {name: _mount(name, item) for name, item in cameras.items()}
    rig = _read(Rig, {key: value for key, value in data.items() if key != "cameras"}, "the rig", cameras=cameras)
    fixed = sorted(name for name, mount in cameras.items() if mount.t_world_camera is not None)
    if rig.plan_camera not in fixed:
        raise ValueError(f"the rig: plan_camera must be one of the fixed cameras {fixed}, not {rig.plan_camera!r}")
    return rig


def load_rig(path: str | Path) -> Rig:
    """The rig in a JSON file; OSError when it cannot be read, ValueError when it is not right, each naming the file."""
    try:
        return rig_from_dict(json.loads(Path(path).read_text()))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
