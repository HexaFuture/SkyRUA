"""One episode of RoboDojo driven by code from the board's page, inside the RoboDojo policy server.

The policy server's episode thread (:mod:`skyrua.xpl.adapter`) runs the cells (:mod:`.episode`); what they call as
``robot`` is :class:`skyrua.robot.proxy.Robot`.  The simulation stands still in between.

What is told is RoboDojo's task text, the pictures and the robot's own state, and the verdict only when the episode is
over.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..motion.driver import display_angles
from ..records import Records, label_of
from ..robot.host import RobotHost
from ..state import parse_obs
from ..world import ARMS
from . import score_of
from .episode import Episode, Halted, clip

__all__ = ["BoardEpisode", "BoardHost", "clip"]


class BoardHost(RobotHost):
    """A RobotHost whose motions can be stopped between two simulator steps."""

    def __init__(self, *args, **kwargs):
        self.halt = threading.Event()
        self.changed = lambda: None
        super().__init__(*args, **kwargs)

    def act(self, action: dict):
        if self.halt.is_set():
            self.halt.clear()
            raise Halted()
        snap = super().act(action)
        self.changed()
        return snap


def _setting(cfg: dict, name: str, default):
    raw = os.environ.get(f"SKYRUA_{name.upper()}")
    value = raw if raw not in (None, "") else cfg.get(name)
    return default if value is None else type(default)(value)


class BoardEpisode(Episode):
    ending = {"zh": "等 RoboDojo 判分", "en": "waiting for RoboDojo's verdict"}
    finished = ("按了「结束并判分」", "'Finish' was pressed")
    host: BoardHost | None

    def __init__(self, bridge, info: dict[str, Any], cfg: dict[str, Any], result_dir: Path):
        self.bridge = bridge
        self.info = dict(info)
        self.step_limit = _setting(cfg, "step_limit", 0) or None
        self.verdict: dict | None = None
        super().__init__(Records(Path(result_dir), label_of(info)), idle_limit_s=_setting(cfg, "idle_limit_s", 3600.0),
                         port=_setting(cfg, "board_port", 0))

    def _open(self) -> None:
        seq, obs = self.bridge.latest()
        if obs is None:
            raise RuntimeError("no observation to start from")
        first = parse_obs(obs, seq, step=0)
        self._log_state(seq, obs, None)
        self.host = BoardHost(self.bridge, first, log=self.rec.event, attach=self._attach, on_step=self._log_state)
        self.host.changed = self.touch
        self.instruction = first.instruction
        self.description = first.detailed_instruction or ""

    def _info(self) -> dict:
        return self.info

    def _over(self) -> bool:
        return self.bridge.over

    def _steps(self) -> int:
        return self.bridge.actions_out

    def _images(self) -> dict[str, np.ndarray]:
        return self.host.snap.images

    def _cell_seen(self) -> None:
        self.host.cell_seen()

    def _conclude(self) -> dict:
        verdict = self.bridge.verdict
        if verdict is None and not self.bridge.over:
            self.bridge.finish()
            verdict = self.bridge.wait_verdict(90.0)
        self.verdict = verdict or self.bridge.verdict or {}
        return {"task": self.info.get("task_name"), "seed": self.info.get("eval_seed"), "layout": self.info.get("layout"),
                "success": bool(self.verdict.get("success")), "score": score_of(self.verdict),
                "steps": self.bridge.actions_out, "verdict": self.verdict}

    def _log_state(self, seq: int, obs: dict[str, Any], action: dict | None) -> None:
        record = {"seq": seq, "step": self.bridge.actions_out}
        for key, value in (obs.get("state") or {}).items():
            if key.endswith(("_arm_joint_state", "_ee_pose", "_ee_joint_state")):
                record[key] = [round(float(v), 5) for v in np.asarray(value, float).reshape(-1)]
        if action is not None:
            record["action"] = {k: [round(float(v), 5) for v in vals] for k, vals in action.items()}
        self.rec.state(record)

    # -- what the page shows ---------------------------------------------------------------------------
    def _task_json(self) -> dict:
        return {"task": {"name": self.info.get("task_name"), "seed": self.info.get("eval_seed"), "layout": self.info.get("layout"),
                         "instruction": self.instruction, "description": self.description}, "step_limit": self.step_limit}

    def _robot_json(self) -> dict:
        return {"seq": self.host.snap.seq, "arms": {arm: self._arm_json(arm) for arm in ARMS}}

    def _brief(self) -> dict:
        return {"seq": self.host.snap.seq if self.host is not None else None}

    def _told(self) -> dict:
        v = self.verdict or {}
        return {"verdict": {"success": bool(v.get("success")), "score": score_of(v)}}

    def _arm_json(self, arm: str) -> dict:
        driver, reading = self.host.driver, float(self.host.snap.arms[arm].gripper)
        pose = driver.grasp_pose(arm)
        dist, turn = driver.home_offset(arm)
        holding = driver.holding(arm) is True
        return {"at": [round(float(v), 3) for v in pose[:3, 3]], "angles": [round(float(v)) for v in display_angles(pose[:3, :3])],
                "gripper": round(reading, 2), "holding": holding, "closed": driver.squeezing(arm),
                "width_cm": round(100 * driver.rig.gripper.gap(reading, True), 1) if holding else None,
                "home": dist < 0.01 and turn < 3.0}
