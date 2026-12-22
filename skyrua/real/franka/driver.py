"""The FR3 and its hand through franky: the only module that imports it.

:class:`FrankyDriver` holds the FCI connection for as long as the service runs.  It follows the planner's joint
waypoints with franky's ``JointWaypointMotion``, each waypoint carrying its velocity and its leg's minimum time so
the arm passes through instead of stopping.  It never recovers from a reflex on its own: a fault ends the motion
and stays reported until an operator asks for :meth:`recover`.

The gripper's rules are those of the Franka Hand's ``grasp``: it closes until blocked and reports success only if
the width lies within the epsilons, so a closing command takes any width from the target up to the hand's maximum.
Opening is ``move``.  Waiting for the hand has a deadline: a future that never ends would hold the service.

Stop has a connection to the hand of its own.  On the one that a grasp or a move runs on it has to wait until libfranka lets
go of it for a moment, which can take more than a second.
"""

from __future__ import annotations

import os
import threading
import time

import numpy as np

from .planner import TimedPath

#: One gripper command may take this long (s)
GRIPPER_DEADLINE_S = 10.0
#: What the service accepts for the hand's speed (m/s) and grasping force (N)
GRIPPER_SPEED_LIMIT_M_S = 0.05
GRIPPER_FORCE_LIMIT_N = 40.0
#: How long the fingers may take to stop once the deadline has passed (s)
GRIPPER_STOP_S = 2.0
GRIPPER_NOOP_M = 0.0015
GRIPPER_DUAL_CONN = os.environ.get("FR3_GRIPPER_DUAL_CONN", "0") == "1"
#: The share of franky's joint speed limits that the planner keeps to: franky refuses a faster waypoint when it comes to it
SPEED_SHARE = 0.9
#: franky's joint speed limits for the FR3 (rad/s), at a dynamics factor of 1
JOINT_SPEED_LIMIT_RAD_S = (2.175, 2.175, 2.175, 2.175, 2.61, 2.61, 2.61)
#: After a motion every joint must be this close to its goal (rad)
GOAL_TOLERANCE_RAD = 0.02
#: A motion that franky broke off has arrived all the same when the arm was told to go this close to its goal (rad)
ARRIVED_RAD = 1e-3
POLL_S = 0.01
# Hybrid Cartesian + Joint impedance controller defaults (fruit/tabletop compliant, FR3 torque-safe)
# FR3 joint torque limits are [87, 87, 87, 87, 12, 12, 12] Nm -- wrist gains/clips stay well below 12 Nm!
IMPEDANCE_MODE = os.environ.get("FR3_IMPEDANCE_MODE", "hybrid").strip().lower()
IMP_K_TRANS = float(os.environ.get("FR3_K_TRANS", "350.0"))
IMP_K_ROT = float(os.environ.get("FR3_K_ROT", "22.0"))
IMP_K_TRANS_HOME = float(os.environ.get("FR3_K_TRANS_HOME", "550.0"))
IMP_K_ROT_HOME = float(os.environ.get("FR3_K_ROT_HOME", "30.0"))
IMP_JOINT_STIFF = np.array([28.0, 28.0, 28.0, 28.0, 10.0, 10.0, 8.0], float)
IMP_JOINT_STIFF_HOME = np.array([45.0, 45.0, 45.0, 45.0, 14.0, 14.0, 10.0], float)
# Physical inertia-matched damping: franky's default 2*sqrt(K) gives ~15 Nms/rad on J7 (I7~0.004 kg*m^2),
# exceeding discrete-time stability and causing severe wrist chatter! Scaling wrist damping to ~0.4-1.5 eliminates J7 shake.
IMP_JOINT_DAMP = np.array([8.0, 8.0, 6.0, 6.0, 1.5, 1.2, 0.4], float)
IMP_JOINT_DAMP_HOME = np.array([10.0, 10.0, 8.0, 8.0, 1.8, 1.5, 0.5], float)
IMP_CART_DAMP_ROT = np.array([2.0, 2.0, 0.8], float)
IMP_JOINT_KI = np.array([14.0, 14.0, 12.0, 12.0, 2.5, 2.0, 0.8], float)
IMP_JOINT_TAU_I_MAX = np.array([4.5, 4.5, 4.0, 4.0, 1.2, 1.0, 0.6], float)
IMP_JOINT_LEAD_CLIP = np.array([0.07, 0.07, 0.07, 0.07, 0.12, 0.12, 0.14], float)
IMP_NULL_DAMP = float(os.environ.get("FR3_NULL_DAMP", "1.0"))
IMP_NULL_MAX_TAU = float(os.environ.get("FR3_NULL_MAX_TAU", "2.0"))
IMP_TRANS_CLIP_M = 0.025
IMP_ROT_CLIP_RAD = 0.15
IMP_MAX_DELTA_TAU = float(os.environ.get("FR3_MAX_DELTA_TAU", "0.35"))
IMP_TICK_S = 0.005
IMP_SETTLE_S = 1.0
IMP_SETTLE_RAD = 0.025
IMP_SETTLE_TCP_M = 0.005
IMP_SETTLE_ROT_RAD = 0.035
IMP_GOAL_TOLERANCE_RAD = 1.20
IMP_GOAL_TOLERANCE_TCP_M = 0.15
IMP_GOAL_TOLERANCE_ROT_RAD = 1.20
# Soft compliant tabletop collision thresholds (N / Nm) -- generous headroom above ~14N max push force
COLL_TORQUE_LOW = [30.0, 30.0, 30.0, 30.0, 20.0, 20.0, 15.0]
COLL_TORQUE_HIGH = [55.0, 55.0, 50.0, 50.0, 30.0, 30.0, 25.0]
COLL_FORCE_LOW = [30.0, 30.0, 30.0, 25.0, 25.0, 25.0]
COLL_FORCE_HIGH = [50.0, 50.0, 50.0, 35.0, 35.0, 35.0]


class RobotFault(RuntimeError):
    """The robot could not finish a command; the message is franky's or says what was found."""


def fault_types(franky) -> tuple[type, ...]:
    """What franky raises: GripperException stands beside franky.Exception, not under it."""
    return franky.Exception, franky.GripperException


def planned_joint_speed(dynamics_factor: float, limit=JOINT_SPEED_LIMIT_RAD_S) -> np.ndarray:
    """How fast the planner may move each joint (rad/s), so that the motion runs as it was planned."""
    return SPEED_SHARE * dynamics_factor * np.asarray(limit, float)


def joint_waypoint_motion(franky, path: TimedPath, *, relative_dynamics: float = 1.0):
    """franky's motion for a planned path (its first waypoint is where the arm already is)."""
    legs_ms = np.diff(path.t) * 1000.0
    waypoints = [franky.JointWaypoint(franky.JointState(q.tolist(), dq.tolist()),
                                      minimum_time=franky.Duration(max(1, int(round(leg)))))
                 for q, dq, leg in zip(path.q[1:], path.dq[1:], legs_ms)]
    return franky.JointWaypointMotion(waypoints,
                                      relative_dynamics_factor=franky.RelativeDynamicsFactor(relative_dynamics))


def grip_command(width_m: float, current_m: float, max_width_m: float, *, speed_m_s: float, force_n: float) -> dict:
    """What the hand does for an opening: ``move`` to open, ``grasp`` (any block up to its maximum) to close."""
    if not 0.0 <= width_m <= max_width_m:
        raise ValueError(f"gripper width {width_m} m is outside 0..{max_width_m}")
    if not 0.0 < speed_m_s <= GRIPPER_SPEED_LIMIT_M_S:
        raise ValueError(f"gripper speed {speed_m_s} m/s is outside (0, {GRIPPER_SPEED_LIMIT_M_S}]")
    if not 0.0 < force_n <= GRIPPER_FORCE_LIMIT_N:
        raise ValueError(f"grasp force {force_n} N is outside (0, {GRIPPER_FORCE_LIMIT_N}]")
    if width_m >= current_m or abs(width_m - max_width_m) <= 1e-6:
        return {"kind": "move", "width": width_m, "speed": speed_m_s}
    return {"kind": "grasp", "width": width_m, "speed": speed_m_s, "force": force_n,
            "epsilon_inner": width_m, "epsilon_outer": max_width_m - width_m}


class FrankyDriver:
    def __init__(self, robot_ip: str, *, realtime: bool = True, dynamics_factor: float = 0.1,
                 gripper_speed_m_s: float = 0.05, grasp_force_n: float = 20.0,
                 gripper_max_width_m: float | None = None, arm=None,
                 impedance_mode: str = IMPEDANCE_MODE):
        import franky

        self.franky = franky
        self.robot_ip = robot_ip
        self.faults = fault_types(franky)
        self.name = "Franka FR3"
        self.mode = "real"
        try:
            self.robot = franky.Robot(
                robot_ip, relative_dynamics_factor=franky.RelativeDynamicsFactor(dynamics_factor),
                realtime_config=franky.RealtimeConfig.Enforce if realtime else franky.RealtimeConfig.Ignore)
            self.gripper, self.stopper = self._hand(robot_ip)
        except self.faults as exc:
            raise RobotFault(f"no connection to the robot at {robot_ip}: {exc}") from exc
        self.joint_speed_rad_s = planned_joint_speed(dynamics_factor, self.robot.joint_velocity_limit.get())
        mw = float(self.gripper.max_width)
        if mw < 0.04:
            print(f"[franka] gripper max_width={mw:.6f}m (<0.04m); attempting stop + homing...", flush=True)
            try:
                self.gripper.stop()
            except Exception:
                pass
            try:
                if self.gripper.homing():
                    mw = float(self.gripper.max_width)
            except Exception as exc:
                print(f"[franka] startup gripper homing failed: {exc}", flush=True)
        self.max_width_cap_m = None if gripper_max_width_m is None else float(gripper_max_width_m)
        raw_max = mw if mw >= 0.04 else 0.08
        self.max_width_m = min(raw_max, self.max_width_cap_m) if self.max_width_cap_m is not None else raw_max
        if (self.max_width_cap_m is not None and mw >= 0.04
                and float(self.gripper.width or 0) > self.max_width_m + 0.0005
                and hasattr(self.gripper, "move")):
            try:
                self.gripper.move(self.max_width_m, float(gripper_speed_m_s))
            except Exception as exc:
                print(f"[franka] startup backoff to {self.max_width_m*1000:.1f}mm skipped: {exc}", flush=True)
        gst = getattr(self.gripper, "state", None)
        print(f"[franka] gripper ready: width={float(self.gripper.width or 0)*1000:.1f}mm max_width={self.max_width_m*1000:.1f}mm (hw={raw_max*1000:.1f}mm) temp={getattr(gst, 'temperature', None)}C", flush=True)
        self.gripper_speed_m_s, self.grasp_force_n = float(gripper_speed_m_s), float(grasp_force_n)
        self.arm = arm
        self.impedance_mode = impedance_mode if (impedance_mode in ("hybrid", "cartesian") and arm is not None) else "position"
        self.k_trans, self.k_rot = IMP_K_TRANS, IMP_K_ROT
        try:
            self.robot.set_collision_behavior(
                COLL_TORQUE_LOW, COLL_TORQUE_HIGH,
                COLL_TORQUE_LOW, COLL_TORQUE_HIGH,
                COLL_FORCE_LOW, COLL_FORCE_HIGH,
                COLL_FORCE_LOW, COLL_FORCE_HIGH,
            )
        except Exception as exc:  # noqa: BLE001 - report and continue
            print(f"[franka] set_collision_behavior skipped: {exc}", flush=True)
        try:
            self.robot.set_cartesian_impedance([self.k_trans, self.k_trans, self.k_trans, self.k_rot, self.k_rot, self.k_rot])
        except Exception as exc:  # noqa: BLE001
            print(f"[franka] set_cartesian_impedance skipped: {exc}", flush=True)
        print(f"[franka] control_mode={self.impedance_mode} K_trans={self.k_trans} K_rot={self.k_rot}", flush=True)

    def _hand(self, robot_ip: str) -> tuple:
        """Connect to the Franka Hand cleanly (single connection on FR3 server_version=3 to avoid kicking)."""
        gripper = self.franky.Gripper(robot_ip)
        if not GRIPPER_DUAL_CONN and getattr(gripper, "server_version", None) == 3:
            print("the hand serves one connection only (FR3 server_version=3): using single connection", flush=True)
            return gripper, gripper
        try:
            stopper = self.franky.Gripper(robot_ip)
        except Exception:  # noqa: BLE001
            stopper = None
        if stopper is not None and _tells_its_width(gripper):
            return gripper, stopper
        stopper = None
        if not _tells_its_width(gripper):
            gripper = None
            gripper = self.franky.Gripper(robot_ip)
        print("the hand serves one connection only: Stop can reach closing fingers more than a second late", flush=True)
        return gripper, gripper

    def _reconnect_hand(self) -> None:
        try:
            self.gripper.stop()
        except Exception:
            pass
        self.gripper = None
        self.stopper = None
        time.sleep(0.25)
        self.gripper, self.stopper = self._hand(self.robot_ip)
        mw = float(self.gripper.max_width)
        if mw >= 0.04:
            self.max_width_m = min(mw, self.max_width_cap_m) if self.max_width_cap_m is not None else mw

    # -- reading ---------------------------------------------------------------------------------
    def joints(self) -> np.ndarray:
        return np.asarray(self.robot.current_joint_state.position, float)

    def gripper_width_m(self) -> float:
        return float(self.gripper.width)

    def health(self) -> dict:
        state = self.robot.state
        mode = getattr(state.robot_mode, "name", str(state.robot_mode).split(".")[-1])
        g_max_mm, g_temp = None, None
        try:
            gst = self.gripper.state
            g_max_mm = round(float(gst.max_width) * 1000.0, 2)
            g_temp = int(gst.temperature)
        except Exception:
            pass
        return {"robot_mode": mode, "has_errors": bool(self.robot.has_errors), "errors": str(state.current_errors),
                "control_command_success_rate": float(state.control_command_success_rate),
                "control_mode": self.impedance_mode, "k_trans": self.k_trans, "k_rot": self.k_rot,
                "gripper_max_width_mm": round(self.max_width_m * 1000.0, 2),
                "gripper_hw_max_width_mm": g_max_mm, "gripper_temp_c": g_temp}

    # -- acting ----------------------------------------------------------------------------------
    def _check_impedance_result(self, q_goal: np.ndarray) -> None:
        assert self.arm is not None
        q_now = self.joints()
        error = np.abs(q_now - q_goal)
        max_err = float(error.max())
        tcp_now = self.arm.tcp(q_now)
        tcp_goal = self.arm.tcp(q_goal)
        tcp_err_m = float(np.linalg.norm(tcp_now[:3, 3] - tcp_goal[:3, 3]))
        r_diff = tcp_now[:3, :3].T @ tcp_goal[:3, :3]
        rot_err_rad = float(np.arccos(np.clip((np.trace(r_diff) - 1.0) * 0.5, -1.0, 1.0)))
        if self.robot.has_errors:
            raise RobotFault(f"robot reported errors after impedance motion: {self.robot.state.current_errors}")
        if tcp_err_m > IMP_GOAL_TOLERANCE_TCP_M or rot_err_rad > IMP_GOAL_TOLERANCE_ROT_RAD or max_err > IMP_GOAL_TOLERANCE_RAD:
            raise RobotFault(
                f"impedance motion blocked {tcp_err_m*1000:.0f} mm / {np.degrees(rot_err_rad):.1f} deg / "
                f"{max_err:.3f} rad from goal (joint {int(error.argmax()) + 1})"
            )
        if max_err > GOAL_TOLERANCE_RAD or tcp_err_m > IMP_SETTLE_TCP_M:
            print(
                f"[franka] compliant residual tcp={tcp_err_m*1000:.1f}mm rot={np.degrees(rot_err_rad):.1f}deg "
                f"j{int(error.argmax()) + 1}={max_err:.3f}rad",
                flush=True,
            )

    def _settled(self, q_cur: np.ndarray, q_goal: np.ndarray) -> bool:
        assert self.arm is not None
        if float(np.max(np.abs(q_cur - q_goal))) <= IMP_SETTLE_RAD:
            return True
        tcp_cur = self.arm.tcp(q_cur)
        tcp_end = self.arm.tcp(q_goal)
        if float(np.linalg.norm(tcp_cur[:3, 3] - tcp_end[:3, 3])) <= IMP_SETTLE_TCP_M:
            r_rel = tcp_cur[:3, :3].T @ tcp_end[:3, :3]
            rot_cur = float(np.arccos(np.clip((np.trace(r_rel) - 1.0) * 0.5, -1.0, 1.0)))
            if rot_cur <= IMP_SETTLE_ROT_RAD:
                return True
        return False

    def _follow_hybrid_impedance(self, path: TimedPath, cancel: threading.Event) -> None:
        """Track a planned TimedPath with franky's 1 kHz torque-mode hybrid Cartesian+Joint impedance.

        Uses J^T diag(K_cart) J Cartesian compliance + soft wrist-safe per-joint stiffness + velocity feedforward
        + per-joint error lead clamp so large 180-deg rotations never whip the nullspace and wrist torques stay
        strictly below FR3's 12 Nm limit while remaining gentle on fruit/tabletop contact.
        """
        assert self.arm is not None
        is_home = getattr(path, "kind", "") == "home"
        k_trans = IMP_K_TRANS_HOME if is_home else self.k_trans
        k_rot = IMP_K_ROT_HOME if is_home else self.k_rot
        k_joint = IMP_JOINT_STIFF_HOME if is_home else IMP_JOINT_STIFF
        d_joint = IMP_JOINT_DAMP_HOME if is_home else IMP_JOINT_DAMP
        k_cart = np.array([k_trans, k_trans, k_trans, k_rot, k_rot, k_rot], float)
        d_trans = float(2.0 * np.sqrt(k_trans))
        d_cart = np.array([d_trans, d_trans, d_trans, *IMP_CART_DAMP_ROT], float)
        low_lim = np.asarray(self.arm.low, float) + 0.02
        high_lim = np.asarray(self.arm.high, float) - 0.02

        t_arr = np.asarray(path.t, float)
        q_arr = np.asarray(path.q, float)
        dq_arr = np.asarray(path.dq, float) if getattr(path, "dq", None) is not None else np.zeros_like(q_arr)
        t_end = float(t_arr[-1])
        t_start = time.monotonic()

        try:
            with self.franky.JointImpedanceTracker(
                self.robot,
                stiffness=k_joint,
                damping=d_joint,
                cartesian_stiffness=k_cart,
                cartesian_damping=d_cart,
                compensate_coriolis=True,
                max_delta_tau=IMP_MAX_DELTA_TAU,
                lower_joint_limits=low_lim,
                upper_joint_limits=high_lim,
                joint_limit_activation_distance=0.08,
                joint_limit_stiffness=3.0,
                joint_limit_damping=1.0,
                joint_limit_max_torque=3.0,
                period=IMP_TICK_S,
            ) as tracker:
                settle_start: float | None = None
                tau_i = np.zeros(7, float)
                while (dt := tracker.tick()) is not None:
                    if cancel.is_set():
                        break
                    dt_eff = min(float(dt), 0.05)
                    q_cur = self.joints()
                    elapsed = time.monotonic() - t_start
                    if elapsed <= t_end:
                        q_ref = np.array([np.interp(elapsed, t_arr, q_arr[:, j]) for j in range(7)], float)
                        dq_ref = np.array([np.interp(elapsed, t_arr, dq_arr[:, j]) for j in range(7)], float)
                    else:
                        q_ref = q_arr[-1]
                        dq_ref = np.zeros(7, float)
                    err = q_ref - q_cur
                    err_clamped = np.clip(err, -IMP_JOINT_LEAD_CLIP, IMP_JOINT_LEAD_CLIP)
                    q_cmd = q_cur + err_clamped
                    # Cap Cartesian lead to IMP_TRANS_CLIP_M so contact force stays <= K_trans * 0.03 (~25 N)
                    tcp_lead = float(np.linalg.norm(self.arm.tcp(q_cmd)[:3, 3] - self.arm.tcp(q_cur)[:3, 3]))
                    if tcp_lead > IMP_TRANS_CLIP_M:
                        err_clamped = err_clamped * (IMP_TRANS_CLIP_M / tcp_lead)
                        q_cmd = q_cur + err_clamped
                    ratio = float(np.max(np.abs(err) / IMP_JOINT_LEAD_CLIP))
                    # Anti-windup bounded integral cancels J2/J4 static friction & wrist camera sag (<2mm in air)
                    # while freezing on contact (ratio > 0.6 or tcp_lead > 20mm) so fingers stay gentle on fruit/table.
                    if ratio < 0.45 and tcp_lead < 0.012:
                        tau_i = np.clip(tau_i + IMP_JOINT_KI * err_clamped * dt_eff, -IMP_JOINT_TAU_I_MAX, IMP_JOINT_TAU_I_MAX)
                    else:
                        tau_i *= 0.90
                    ff_scale = float(np.clip(1.0 - max(0.0, ratio - 0.5) * 2.0, 0.0, 1.0))
                    tracker.set_target(q_cmd, dq_ref * ff_scale, tau_i)
                    if elapsed > t_end:
                        if settle_start is None:
                            settle_start = time.monotonic()
                        if self._settled(q_cur, q_arr[-1]) or (time.monotonic() - settle_start >= IMP_SETTLE_S):
                            break
        except Exception as exc:  # noqa: BLE001
            if cancel.is_set():
                return
            raise RobotFault(str(exc)) from exc
        if cancel.is_set():
            return
        self._check_impedance_result(q_arr[-1])

    def _follow_cartesian_impedance(self, path: TimedPath, cancel: threading.Event) -> None:
        """Track a planned TimedPath using pure CartesianImpedanceTracker (damping-only nullspace, wrist-safe)."""
        assert self.arm is not None
        q0 = self.joints()
        ee0 = np.asarray(self.robot.current_pose.end_effector_pose.matrix, float)
        tcp0 = self.arm.tcp(q0)
        t_tcp_ee = np.linalg.inv(tcp0) @ ee0

        is_home = getattr(path, "kind", "") == "home"
        k_trans = IMP_K_TRANS_HOME if is_home else self.k_trans
        k_rot = IMP_K_ROT_HOME if is_home else self.k_rot
        # Damping-only nullspace anchored at q0 (NEVER static path.q[-1], which whips on large rotations!)
        posture = self.franky.PostureTask(
            q0,
            stiffness=0.0,
            damping=IMP_NULL_DAMP,
            max_torque=IMP_NULL_MAX_TAU,
        )
        low_lim = np.asarray(self.arm.low, float) + 0.02
        high_lim = np.asarray(self.arm.high, float) - 0.02
        t_arr = np.asarray(path.t, float)
        q_arr = np.asarray(path.q, float)
        t_end = float(t_arr[-1])
        t_start = time.monotonic()

        try:
            d_trans_c = float(2.0 * np.sqrt(k_trans))
            with self.franky.CartesianImpedanceTracker(
                self.robot,
                translational_stiffness=k_trans,
                rotational_stiffness=k_rot,
                damping=np.array([d_trans_c, d_trans_c, d_trans_c, *IMP_CART_DAMP_ROT], float),
                translational_error_clip=np.array([IMP_TRANS_CLIP_M] * 3, float),
                rotational_error_clip=np.array([IMP_ROT_CLIP_RAD] * 3, float),
                posture_task=posture,
                lower_joint_limits=low_lim,
                upper_joint_limits=high_lim,
                joint_limit_activation_distance=0.08,
                joint_limit_stiffness=3.0,
                joint_limit_damping=1.0,
                joint_limit_max_torque=3.0,
                max_delta_tau=IMP_MAX_DELTA_TAU,
                period=IMP_TICK_S,
            ) as tracker:
                settle_start: float | None = None
                while tracker.tick() is not None:
                    if cancel.is_set():
                        break
                    elapsed = time.monotonic() - t_start
                    if elapsed <= t_end:
                        q_ref = np.array([np.interp(elapsed, t_arr, q_arr[:, j]) for j in range(7)], float)
                        t_ee_ref = self.arm.tcp(q_ref) @ t_tcp_ee
                        tracker.set_target(self.franky.Affine(t_ee_ref))
                    else:
                        t_ee_end = self.arm.tcp(q_arr[-1]) @ t_tcp_ee
                        tracker.set_target(self.franky.Affine(t_ee_end))
                        if settle_start is None:
                            settle_start = time.monotonic()
                        if self._settled(self.joints(), q_arr[-1]) or (time.monotonic() - settle_start >= IMP_SETTLE_S):
                            break
        except Exception as exc:  # noqa: BLE001
            if cancel.is_set():
                return
            raise RobotFault(str(exc)) from exc
        if cancel.is_set():
            return
        self._check_impedance_result(q_arr[-1])

    def follow(self, path: TimedPath, cancel: threading.Event) -> None:
        if self.impedance_mode == "hybrid" and self.arm is not None:
            return self._follow_hybrid_impedance(path, cancel)
        if self.impedance_mode == "cartesian" and self.arm is not None:
            return self._follow_cartesian_impedance(path, cancel)
        """Run a path; returns when the arm has stopped, at its goal unless cancelled.

        Only ``join_motion`` says that a motion is over, or raises what ended it (``poll_motion`` returns the opposite of what its
        docstring says).  Until then a Stop is repeated: one that comes before the motion has begun is lost.  While the robot
        does not obey it, this does not return, so that nobody takes the arm for standing still."""
        try:
            self.robot.move(joint_waypoint_motion(self.franky, path), asynchronous=True)
            while not self.robot.join_motion(POLL_S):
                if cancel.is_set():
                    try:
                        self.robot.stop()
                    except Exception:  # noqa: BLE001 - not begun yet, or over already: join_motion tells
                        pass
        except Exception as exc:  # noqa: BLE001 - franky's planner raises a plain RuntimeError
            if cancel.is_set():
                return
            if not self._arrived(path):
                raise RobotFault(str(exc)) from exc
        if cancel.is_set():
            return
        error = np.abs(self.joints() - path.q[-1])
        if float(error.max()) > GOAL_TOLERANCE_RAD:
            raise RobotFault(f"joint {int(error.argmax()) + 1} ended {float(error.max()):.3f} rad from its goal")

    def _arrived(self, path: TimedPath) -> bool:
        """Has the robot, without an error, been told to go all the way?  franky holds the last waypoint for a moment, and its
        planner can fail while it does.  The joints as they were told: the measured ones may lag a little on an arm at rest."""
        told = np.asarray(self.robot.state.q_d, float)
        return not self.robot.has_errors and float(np.max(np.abs(told - path.q[-1]))) <= ARRIVED_RAD

    def grip(self, width_m: float, cancel: threading.Event) -> None:
        """Change the opening with no-op skip and single reconnect retry on transient hand faults."""
        cur_w = self.gripper_width_m()
        # Skip redundant no-op open/close within 1.5 mm (prevents libfranka Command failed on already-open hand)
        if width_m > 0.005 and abs(width_m - cur_w) <= GRIPPER_NOOP_M:
            return
        last_exc: Exception | None = None
        for attempt in range(2):
            cur_w = self.gripper_width_m()
            command = grip_command(width_m, cur_w, self.max_width_m, speed_m_s=self.gripper_speed_m_s,
                                   force_n=self.grasp_force_n)
            kind = command.pop("kind")
            late = f"the hand did not finish its {kind} in {GRIPPER_DEADLINE_S:.0f} s"
            stopping: threading.Thread | None = None
            try:
                future = getattr(self.gripper, f"{kind}_async")(**command)
                deadline = time.monotonic() + GRIPPER_DEADLINE_S
                while not future.wait(POLL_S):
                    over = time.monotonic() - deadline
                    if (cancel.is_set() or over > 0.0) and (stopping is None or not stopping.is_alive()):
                        stopping = threading.Thread(target=self._stop_hand, daemon=True)
                        stopping.start()
                    if over > GRIPPER_STOP_S:
                        raise RobotFault(f"{late}, nor did it stop")
                if cancel.is_set():
                    return
                finished = bool(future.get())
                if kind == "move" and not finished:
                    raise RobotFault(f"the hand did not reach {width_m * 1000:.1f} mm")
                return
            except (*self.faults, RobotFault) as exc:
                last_exc = exc
                if cancel.is_set() or stopping is not None or attempt >= 1:
                    raise RobotFault(late if stopping is not None else str(exc)) from exc
                print(f"[franka] gripper {kind} failed ({exc}); reconnecting hand & retrying once...", flush=True)
                try:
                    self._reconnect_hand()
                except Exception as rec_exc:
                    raise RobotFault(f"{exc} (reconnect failed: {rec_exc})") from exc
        if last_exc is not None:
            raise RobotFault(str(last_exc))

    def _stop_hand(self) -> None:
        """Returns when the hand has answered, which it may never do."""
        for connection in (self.stopper, self.gripper):
            try:
                connection.stop()
                return
            except Exception:  # noqa: BLE001 - it is broken: the other one is tried
                pass

    def recover(self) -> bool:
        self.robot.recover_from_errors()  # what it returns goes by a state that can be from just before
        return not self.robot.has_errors


def _tells_its_width(gripper) -> bool:
    """Does the hand still send its state to this connection?  Asked three times, as something may still be on its way."""
    try:
        return all(gripper.width is not None for _ in range(3))
    except Exception:  # noqa: BLE001 - whatever it is, this connection is of no use
        return False
