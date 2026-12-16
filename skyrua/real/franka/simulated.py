"""A kinematic FR3 with the driver's and the cameras' interfaces, for tests and rehearsals without the robot, as
URAI has for its arms.  It answers with the real kinematics, and arm and fingers take the time that the real ones take with
the rig's defaults; it has no dynamics, and nothing but the table and one block in the scene.  Fingers that close round the
block hold it, and it falls onto the table when they open.

``--sim`` marks the service's backend mode "sim", so that nothing takes it for a real robot."""

from __future__ import annotations

import threading
import time

import numpy as np

from ..capsules import Capsule, capsule_hit, capsule_window, pixel_rays, window
from .arm import HAND_OPENING_M, READY_Q, TIP_PAST_TCP_M, TOOL_LENGTH_M, Fr3
from .cameras import Camera, Picture
from .driver import RobotFault, planned_joint_speed
from .planner import TimedPath
from .rig import CameraMount, Rig

BLOCK_EDGE_M = 0.04
#: The block is held when the TCP is this close to its centre as the fingers close
GRASP_REACH_M = 0.02
#: The fingers move in steps of this (s)
GRIP_STEP_S = 0.02
TABLE_RGB, BLOCK_RGB, ARM_RGB = (150, 140, 125), (200, 30, 30), (235, 235, 235)


def simulated_rig() -> Rig:
    overhead = np.eye(4)
    overhead[:3, :3] = [[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]]
    overhead[:3, 3] = (0.45, 0.0, 1.1)
    wrist = np.eye(4)
    wrist[:3, 3] = (0.05, 0.0, 0.03)
    return Rig(name="Simulated Franka FR3", robot_ip="", table_z=0.0, tool_length_m=TOOL_LENGTH_M,
               tip_past_tcp_m=TIP_PAST_TCP_M, plan_camera="external", cameras={
        "external": CameraMount("external", "sim-external", t_world_camera=overhead),
        "wrist": CameraMount("wrist", "sim-wrist", t_flange_camera=wrist)})


class SimulatedDriver:
    def __init__(self, arm: Fr3, *, block_xy=(0.50, -0.14), time_scale: float = 1.0):
        self.name = "Simulated Franka FR3"
        self.mode = "sim"
        self.arm = arm
        self.q = np.array(READY_Q, float)
        self.joint_speed_rad_s = planned_joint_speed(Rig.dynamics_factor)
        self.gripper_speed_m_s = Rig.gripper_speed_m_s
        self.max_width_m = HAND_OPENING_M
        self.width_m = HAND_OPENING_M
        self.time_scale = float(time_scale)
        self.block = np.array([block_xy[0], block_xy[1], arm.table_z + BLOCK_EDGE_M / 2])
        self.held_offset: np.ndarray | None = None
        self.moving = False
        self.fault: str | None = None
        #: the next path ends in a reflex this far through it (for the tests of the fault path)
        self.fail_at: float | None = None
        self.lock = threading.Lock()

    def joints(self) -> np.ndarray:
        with self.lock:
            return self.q.copy()

    def gripper_width_m(self) -> float:
        return self.width_m

    def health(self) -> dict:
        mode = "Reflex" if self.fault else "Move" if self.moving else "Idle"
        return {"robot_mode": mode, "has_errors": self.fault is not None,
                "errors": self.fault or "", "control_command_success_rate": 1.0}

    def _set(self, q: np.ndarray) -> None:
        with self.lock:
            self.q = q
            if self.held_offset is not None:
                self.block = self.arm.tcp(q)[:3, 3] + self.held_offset

    def follow(self, path: TimedPath, cancel: threading.Event) -> None:
        if self.fault:
            raise RobotFault(self.fault)
        began = time.monotonic()
        self.moving = True
        try:
            for i in range(1, len(path.q)):
                # by the clock: what the computing takes, with a picture being drawn beside it, does not slow the arm
                if cancel.wait(max(0.0, began + (path.t[i] - path.t[0]) * self.time_scale - time.monotonic())):
                    return
                if self.fail_at is not None and path.t[i] >= self.fail_at * path.duration_s:
                    self.fault, self.fail_at = "cartesian_reflex", None
                    raise RobotFault(self.fault)
                self._set(path.q[i].copy())
        finally:
            self.moving = False

    def grip(self, width_m: float, cancel: threading.Event) -> None:
        tcp = self.arm.tcp(self.q)
        meets = self.held_offset is None and width_m < BLOCK_EDGE_M < self.width_m \
            and np.linalg.norm(tcp[:3, 3] - self.block) < GRASP_REACH_M
        if self.held_offset is not None and width_m > BLOCK_EDGE_M:
            self.held_offset = None
            self.block = self.block.copy()
            self.block[2] = self.arm.table_z + BLOCK_EDGE_M / 2
        goal = BLOCK_EDGE_M if meets or self.held_offset is not None else width_m
        step = self.gripper_speed_m_s * GRIP_STEP_S
        while self.width_m != goal:
            if cancel.wait(GRIP_STEP_S * self.time_scale):
                return
            self.width_m = float(np.clip(goal, self.width_m - step, self.width_m + step))
        if meets:
            self.held_offset = self.block - tcp[:3, 3]

    def recover(self) -> bool:
        self.fault = None
        return True


class SimulatedCamera(Camera):
    """Pictures ray-cast from the table, the block and the arm's capsules."""

    FOCAL = 460.0

    def __init__(self, mount: CameraMount, driver: SimulatedDriver):
        super().__init__()
        self.mount, self.driver = mount, driver

    def _take(self) -> Picture:
        width, height = self.mount.width, self.mount.height
        k = np.array([[self.FOCAL, 0.0, (width - 1) / 2], [0.0, self.FOCAL * 1.01, (height - 1) / 2], [0.0, 0.0, 1.0]])
        q = self.driver.joints()
        arm = self.driver.arm
        pose = self.mount.pose(arm, q)
        rays = pixel_rays(k, width, height) @ pose[:3, :3].T
        origin = pose[:3, 3]
        depth = np.full(rays.shape[0], np.inf)
        rgb = np.zeros((rays.shape[0], 3), np.uint8)
        with np.errstate(divide="ignore", invalid="ignore"):
            to_table = (arm.table_z - origin[2]) / rays[:, 2]
        hit = np.isfinite(to_table) & (to_table > 0.0)
        depth[hit], rgb[hit] = to_table[hit], TABLE_RGB
        to_camera = np.linalg.inv(pose)
        self._box(origin, rays, depth, rgb, k, to_camera)
        for capsule in arm.capsules(q):
            cap = Capsule(capsule.a, capsule.b, capsule.radius_m)
            pixels = capsule_window(cap, k, to_camera, width, height)  # no others can show it
            if pixels is None:
                continue
            distance, _, _ = capsule_hit(np.broadcast_to(origin, (len(pixels), 3)), rays[pixels], cap)
            nearer = distance < depth[pixels]
            depth[pixels[nearer]], rgb[pixels[nearer]] = distance[nearer], ARM_RGB
        depth[~np.isfinite(depth)] = np.nan
        return Picture(rgb.reshape(height, width, 3), depth.reshape(height, width).astype(np.float32), k, time.time())

    def _box(self, origin, rays, depth, rgb, k, to_camera) -> None:
        half = BLOCK_EDGE_M / 2
        low, high = self.driver.block - half, self.driver.block + half
        corners = np.array([[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])])
        pixels = window(corners, k, to_camera, self.mount.width, self.mount.height)
        if pixels is None:
            return
        with np.errstate(divide="ignore", invalid="ignore"):
            near = (low - origin) / rays[pixels]
            far = (high - origin) / rays[pixels]
        enter = np.nanmax(np.minimum(near, far), axis=1)
        leave = np.nanmin(np.maximum(near, far), axis=1)
        hit = (enter <= leave) & (enter > 0.0) & (enter < depth[pixels])
        depth[pixels[hit]], rgb[pixels[hit]] = enter[hit], BLOCK_RGB


__all__ = ["SimulatedCamera", "SimulatedDriver", "simulated_rig", "BLOCK_EDGE_M"]
