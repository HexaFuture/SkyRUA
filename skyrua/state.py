"""One observation from RoboDojo, parsed into what the robot's calls use."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .geometry import pose_from_xyzwxyz
from .world import ARMS

#: RoboDojo camera keys -> the names used here.
CAMERA_KEYS = {"cam_head": "head", "cam_left_wrist": "left_wrist", "cam_right_wrist": "right_wrist"}
CAMERAS = tuple(CAMERA_KEYS.values())


@dataclass
class ArmReading:
    joints: np.ndarray  # 6 joint angles (rad)
    flange: np.ndarray  # 4x4 world pose of link6 (RoboDojo's <arm>_ee_pose)
    gripper: float  # reported gripper value (0 closed .. 1 open): the command RoboDojo applied


@dataclass
class Snapshot:
    """The robot and its cameras at one observation."""

    seq: int
    arms: dict[str, ArmReading]
    images: dict[str, np.ndarray]  # camera name -> RGB uint8 (H, W, 3)
    instruction: str
    #: RoboDojo's official task text (Description + public Scoring), obs["extra_info"]["detailed_instruction"];
    #: None from a RoboDojo that does not supply it
    detailed_instruction: str | None = None
    #: the actions sent so far in this episode (one simulator step each)
    step: int | None = None


def parse_obs(obs: dict[str, Any], seq: int, step: int | None = None) -> Snapshot:
    state = obs["state"]
    arms = {}
    for arm in ARMS:
        joints = np.asarray(state[f"{arm}_arm_joint_state"], float).reshape(-1)[:6]
        flange = pose_from_xyzwxyz(state[f"{arm}_ee_pose"])
        g = float(np.asarray(state[f"{arm}_ee_joint_state"], float).reshape(-1)[0])
        arms[arm] = ArmReading(joints=joints, flange=flange, gripper=g)
    images = {name: np.ascontiguousarray(np.asarray(obs["vision"][key]["color"])[:, :, :3]).astype(np.uint8, copy=False)
              for key, name in CAMERA_KEYS.items()}
    instruction = obs.get("instruction") or ""
    if isinstance(instruction, (list, tuple)):
        instruction = instruction[0] if instruction else ""
    detailed = (obs.get("extra_info") or {}).get("detailed_instruction")
    return Snapshot(
        seq=seq,
        arms=arms,
        images=images,
        instruction=str(instruction),
        detailed_instruction=str(detailed) if isinstance(detailed, str) and detailed.strip() else None,
        step=step,
    )
