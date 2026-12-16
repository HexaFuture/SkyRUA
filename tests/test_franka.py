"""The FR3 (skyrua/real/franka): its kinematics against Franka's numbers, the planner's paths, the service over real HTTP
with the kinematic simulator, ``robot.*`` on it, and the driver's use of franky (when that is installed; nothing connects
to a robot)."""

from __future__ import annotations

import dataclasses
import http.client
import json
import math
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from skyrua.geometry import angle_between
from skyrua.kernel.host import CallFailed, Stop
from skyrua.real.client import Client, ServiceError
from skyrua.real.franka import driver as franky_driver
from skyrua.real.franka import planner
from skyrua.real.franka import rig as rig_file
from skyrua.real.franka import simulated
from skyrua.real.franka.arm import READY_Q, Fr3, segment_distance
from skyrua.real.franka.cameras import depth_metres
from skyrua.real.franka.driver import (JOINT_SPEED_LIMIT_RAD_S, FrankyDriver, RobotFault, fault_types, grip_command,
                                       joint_waypoint_motion, planned_joint_speed)
from skyrua.real.franka.rig import load_rig, rig_from_dict
from skyrua.real.franka.server import main, serve
from skyrua.real.franka.service import FrankaService
from skyrua.real.franka.simulated import BLOCK_EDGE_M, SimulatedCamera, SimulatedDriver, simulated_rig
from skyrua.real.frames import rotation_rpy, to_rpy
from skyrua.real.host import RealHost
from skyrua.real.kinds import KINDS, refuses_motion, trouble_of
from skyrua.real.proxy import OneArm

ROOT = Path(__file__).resolve().parents[1]
BLOCK = (0.50, -0.14)


# -- kinematics --------------------------------------------------------------------------------------
def test_joint_limits_and_ready_pose_are_frankas():
    arm = Fr3()
    assert np.allclose(arm.low, [-2.9007, -1.8361, -2.9007, -3.0770, -2.8763, 0.4398, -3.0508])
    assert np.allclose(arm.high, [2.9007, 1.8361, 2.9007, -0.1169, 2.8763, 4.6216, 3.0508])
    tcp = arm.tcp(READY_Q)  # the hand's TCP, straight down
    assert np.allclose(tcp[:3, 3], (0.3069, 0.0, 0.4869), atol=5e-4), tcp[:3, 3]
    assert np.allclose(tcp[:3, 2], (0, 0, -1), atol=1e-6)  # approach
    assert np.allclose(np.abs(tcp[:3, 0]), (0, 1, 0), atol=1e-6)  # the line it closes along
    assert arm.problems(READY_Q) == []


def test_the_base_and_the_tool_move_the_tcp():
    shifted = np.eye(4)
    shifted[:3, 3] = (0.1, -0.2, 0.05)
    assert np.allclose(Fr3(shifted).tcp(READY_Q)[:3, 3], (0.4069, -0.2, 0.5369), atol=5e-4)
    assert Fr3(tool_length_m=0.1534).tcp(READY_Q)[2, 3] == pytest.approx(0.4869 - 0.05, abs=5e-4)


@pytest.mark.parametrize("tool, tip, clear_m, refused", [
    (0.195, 0.021, 0.015, True),  # the tips of long fingers would be under the table
    (0.195, 0.021, 0.030, False),
    (0.1034, 0.009, 0.010, True),  # the stock fingers: the capsule's radius still decides
    (0.1034, 0.009, 0.020, False),
])
def test_the_table_is_kept_clear_of_the_finger_tips(tool, tip, clear_m, refused):
    tcp_z = float(Fr3(tool_length_m=tool, tip_past_tcp_m=tip).tcp(READY_Q)[2, 3])
    arm = Fr3(tool_length_m=tool, tip_past_tcp_m=tip, table_z=tcp_z - clear_m)
    assert ("the fingers below the table top" in arm.problems(READY_Q)) is refused


def test_the_jacobian_matches_finite_differences():
    arm, q = Fr3(), np.array([0.3, -0.5, 0.2, -2.0, 0.4, 1.8, 0.6])
    jac, pose = arm.jacobian(q)
    for i in range(7):
        step = np.zeros(7)
        step[i] = 1e-6
        ahead = arm.tcp(q + step)
        assert np.allclose(jac[:3, i], (ahead[:3, 3] - pose[:3, 3]) / 1e-6, atol=1e-4)
        assert np.allclose(jac[3:, i], planner.pose_error(ahead, pose)[3:] / 1e-6, atol=1e-4)


def test_the_distance_of_two_segments():
    a = np.array
    for ends, distance in ((((0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)), 1.0), (((0, 0, 0), (1, 0, 0), (.5, -1, 1), (.5, 1, 1)), 1.0),
                           (((0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0)), 1.0), (((0, 0, 0), (0, 0, 0), (0, 3, 4), (0, 3, 4)), 5.0)):
        assert segment_distance(*(a(end, float) for end in ends)) == pytest.approx(distance)


def test_poses_that_the_arm_can_take_are_found():
    arm, rng, start, tried = Fr3(), np.random.default_rng(3), np.array(READY_Q), 0
    while tried < 25:
        q = rng.uniform(arm.low, arm.high)
        if arm.problems(q):
            continue
        tried += 1
        target, found = arm.tcp(q), planner.solve(arm, arm.tcp(q), start)
        reached = arm.tcp(found.q)
        assert found.reached and arm.within_limits(found.q)
        assert np.linalg.norm(reached[:3, 3] - target[:3, 3]) <= planner.POS_TOL_M
        assert angle_between(reached[:3, :3], target[:3, :3]) <= planner.ROT_TOL_RAD


# -- plans -------------------------------------------------------------------------------------------
def down_at(x, y, z, yaw=0.0):
    pose = np.eye(4)
    pose[:3, :3], pose[:3, 3] = rotation_rpy(to_rpy(90.0, yaw, 0.0)), (x, y, z)
    return pose


@pytest.mark.parametrize("yaw, closing", [(0.0, (1, 0, 0)), (90.0, (0, 1, 0))])
def test_pitch_and_yaw_on_the_real_kinematics(yaw, closing):
    arm = Fr3()
    pose = arm.tcp(planner.goal_of(arm, down_at(0.45, 0.0, 0.2, yaw), READY_Q))
    assert np.allclose(pose[:3, 2], (0, 0, -1), atol=2e-2) and np.allclose(np.abs(pose[:3, 0]), closing, atol=2e-2)


def test_a_line_is_straight_and_keeps_to_its_speeds():
    arm = Fr3()
    start, target = planner.goal_of(arm, down_at(0.4, -0.15, 0.25), READY_Q), down_at(0.5, 0.15, 0.12)
    path = planner.plan_line(arm, start, target, 0.12)
    assert np.allclose(arm.tcp(path.q[-1])[:3, 3], target[:3, 3], atol=planner.POS_TOL_M)
    points = np.array([arm.tcp(q)[:3, 3] for q in path.q])
    line = points[-1] - points[0]
    off = points - points[0] - np.outer((points - points[0]) @ line / (line @ line), line)
    assert np.linalg.norm(off, axis=1).max() < 2e-3
    legs = np.diff(path.t)
    assert np.all(np.linalg.norm(np.diff(points, axis=0), axis=1) / legs <= 0.12 + 1e-6)
    assert np.all(np.abs(np.diff(path.q, axis=0)) / legs[:, None] <= planner.JOINT_SPEED_RAD_S + 1e-6)
    assert np.all(path.dq[0] == 0) and np.all(path.dq[-1] == 0) and legs[0] > legs[len(legs) // 2]


@pytest.mark.parametrize("factor", [0.05, 0.1, 0.3])
def test_no_joint_is_planned_faster_than_the_robot_takes_it(factor):
    arm, most = Fr3(), planned_joint_speed(factor)
    start = planner.goal_of(arm, down_at(0.4, -0.15, 0.25), READY_Q)
    for path in (planner.plan_line(arm, start, down_at(0.5, 0.15, 0.12, 60.0), 0.25, most),
                 planner.plan_joints(arm, start, READY_Q, 0.25, most)):
        assert np.all(np.abs(np.diff(path.q, axis=0)) / np.diff(path.t)[:, None] <= most + 1e-9)
        assert np.all(np.abs(path.dq) <= most + 1e-9)


def test_plans_keep_away_from_the_joints_stops():
    arm, rng, q = Fr3(), np.random.default_rng(1000), np.array(READY_Q)
    for _ in range(15):
        target = down_at(rng.uniform(0.35, 0.6), rng.uniform(-0.25, 0.25), rng.uniform(0.05, 0.3), rng.uniform(-60, 60))
        try:
            q = planner.plan_line(arm, q, target, 0.12).q
        except planner.Refusal:
            q = planner.plan_joints(arm, q, planner.goal_of(arm, target, q), 0.12).q
        assert np.all(q >= planner.SOFT_LOW - 1e-9) and np.all(q <= planner.SOFT_HIGH + 1e-9)
        q = q[-1]


@pytest.mark.parametrize("joint, angle", [(0, 2.88), (6, 3.0)])  # between the softer limit and the stop
def test_an_arm_that_was_found_near_a_stop_gets_away_and_back(joint, angle):
    arm, found = Fr3(), np.array(READY_Q)
    found[joint] = angle
    up = arm.tcp(found)
    up[2, 3] += 0.05
    line = planner.plan_line(arm, found, up, 0.12)
    assert np.abs(np.diff(line.q, axis=0)).max() < 0.1 and np.all(line.q[:, joint] <= angle + 1e-9)  # no jump, and no further out
    target = down_at(0.45, 0.0, 0.3)
    away = planner.plan_joints(arm, found, planner.goal_of(arm, target, found), 0.12)
    assert np.allclose(arm.tcp(away.q[-1])[:3, 3], target[:3, 3], atol=planner.POS_TOL_M) and away.q[-1][joint] < angle
    assert np.array_equal(planner.plan_joints(arm, away.q[-1], found, 0.12, kind="home").q[-1], found)  # home() leads back there
    beyond = np.array(found)
    beyond[joint] = arm.high[joint] + 0.01
    with pytest.raises(planner.Refusal, match="beyond its limits"):
        planner.plan_joints(arm, found, beyond, 0.12, kind="home")


def test_what_is_refused():
    arm = Fr3()
    for pose, reason in ((down_at(2.0, 0.0, 0.3), "out of reach"), (down_at(0.45, 0.0, 0.005), "fingers below the table"),
                         (down_at(0.45, 0.0, -0.1), "fingers below the table")):  # and the hand too, but the fingers more
        with pytest.raises(planner.Refusal, match=reason):
            planner.goal_of(arm, pose, READY_Q)
    high = Fr3(table_z=0.15)
    with pytest.raises(planner.Refusal, match="table"):  # on the way
        planner.plan_line(high, planner.goal_of(high, down_at(0.45, 0.0, 0.3), READY_Q), down_at(0.45, 0.0, 0.1), 0.1)
    rng = np.random.default_rng(1)
    against = next(q for q in (rng.uniform(arm.low, arm.high) for _ in range(5000))
                   if any(" against " in p for p in arm.problems(q)))
    with pytest.raises(planner.Refusal, match="swing would put"):  # through itself
        planner.plan_joints(arm, READY_Q, against, 0.1)


# -- the service -------------------------------------------------------------------------------------
@contextmanager
def served(*, allow_motion=True, time_scale=0.02, token=None):
    rig = simulated_rig()
    driver = SimulatedDriver(rig.arm(), time_scale=time_scale, block_xy=BLOCK)
    service = FrankaService(rig, driver, {name: SimulatedCamera(mount, driver) for name, mount in rig.cameras.items()},
                            allow_motion=allow_motion)
    server = serve(service, "127.0.0.1", 0, token)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", service, driver
    finally:
        server.shutdown()
        server.server_close()
        service.cancel()
        service.wait_idle()


def goto(z=0.3, motion="swing", speed=0.2):
    return {"primitive": "goto", "xyz": [0.45, 0.0, z], "rpy_deg": to_rpy(90.0, 0.0, 0.0), "motion": motion, "speed_m_s": speed}


def planned(client, spec, stops=0, **kw):
    return client.plan(client.draft(client.observe("external")["id"], {"arm": spec}), stops, **kw)


def refused(status, what, *args, **kw) -> str:
    with pytest.raises(ServiceError) as caught:
        what(*args, **kw)
    assert caught.value.status == status, caught.value
    return str(caught.value)


def until(what, timeout=5.0):
    end = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < end, "it did not come to pass"
        time.sleep(0.005)


def test_the_robot_and_its_pictures():
    with served() as (url, service, driver):
        client = Client(url)
        model, state = client.model(), client.state()
        assert model["arm_names"] == ["arm"] and model["arms"]["arm"]["tcp_offset_mm"] == pytest.approx(103.4)
        assert state["backend"]["mode"] == "sim" and state["arms"]["arm"]["gripper_mm"] == pytest.approx(80.0)
        assert np.allclose(state["arms"]["arm"]["xyz"], (0.3069, 0.0, 0.4869), atol=5e-4)
        packet = client.observe("external")
        before = service.observation_id
        client.observe("wrist")
        assert service.observation_id == before == packet["id"]  # motions are planned against the fixed camera's
        assert {c["name"] for c in packet["capsules"]["arm"]} >= {"forearm", "hand", "fingers"}
        assert client.picture("/api/cameras/wrist/image.jpg")[:2] == b"\xff\xd8"
        assert "no camera 'nope'" in refused(400, client.observe, "nope")
        refused(404, client.picture, "/api/nope")


def test_a_plan_runs_once_and_from_where_it_began():
    with served() as (url, service, driver):
        client = Client(url)
        plan = planned(client, goto())
        assert len(plan["arms"]["arm"]["xyz"]) == planner.SWING_SAMPLES + 1 and plan["duration_s"] > 0
        client.execute(plan["id"], 0)
        service.wait_idle()
        state = client.state()
        assert state["execution"]["state"] == "completed" and state["execution"]["id"] == plan["id"]
        assert np.allclose(state["arms"]["arm"]["xyz"], (0.45, 0.0, 0.3), atol=2e-3)
        assert "not the latest" in refused(409, client.execute, plan["id"], 0)
        plan = planned(client, goto(z=0.25))
        driver.q = driver.q + 0.1  # somebody pushed the arm meanwhile
        assert "has moved" in refused(409, client.execute, plan["id"], 0)
        assert "not the latest" in refused(409, client.execute, planned(client, goto(), planning_only=True)["id"], 0)
        old = client.observe("external")["id"]
        latest = client.observe("external")["id"]
        assert "old picture" in refused(409, client.draft, old, {"arm": goto()})
        assert "latest draft" in refused(409, client.plan, client.draft(latest, {"arm": goto()}) - 1, 0)
        refused(400, client.draft, latest, {"left": goto()})
        for spec in (dict(goto(), xyz=[2.0, 0.0, 0.3]), dict(goto(), xyz=[0.45, 0.0, 0.005]), {"primitive": "gripper", "opening_mm": 200.0}):
            assert refused(409, planned, client, spec)


def test_the_service_plans_no_faster_than_its_driver_moves():
    with served() as (url, service, driver):
        for spec in (goto(), goto(motion="line"), {"primitive": "home", "joints_deg": [40.0, -45, 0, -135, 0, 90, -20], "speed_m_s": 0.2}):
            driver.q = np.array(READY_Q)
            duration = planned(Client(url), spec)["duration_s"]
            path = service.plan.actions[0][1]
            assert np.abs(path.dq).max() > 0.05 and np.all(np.abs(path.dq) <= driver.joint_speed_rad_s + 1e-9)
            assert duration == path.duration_s


def test_stop_counts_whenever_it_comes():
    with served(time_scale=1.0) as (url, service, driver):
        client = Client(url)
        plan = planned(client, goto(speed=0.05))
        client.cancel()  # between the plan and its execution
        assert "Stop was pressed" in refused(409, client.execute, plan["id"], 0)
        assert "Stop was pressed" in refused(409, planned, client, goto(), 0)
        compile_, entered, go = service._compile, threading.Event(), threading.Event()

        def slowly(*args):
            entered.set()
            go.wait(5)
            return compile_(*args)

        service._compile = slowly
        out = []
        thread = threading.Thread(target=lambda: out.append(refused(409, planned, client, goto(), 1)))
        thread.start()
        entered.wait(5)
        begun = time.monotonic()
        client.cancel()  # while it is planned: it does not wait for that
        assert time.monotonic() - begun < 0.5
        go.set()
        thread.join()
        assert "while the motion was being planned" in out[0]
        service._compile = compile_
        plan = planned(client, goto(speed=0.05), 2)
        client.execute(plan["id"], 2)
        time.sleep(0.2)
        assert client.state()["execution"]["state"] == "running"
        assert "a motion is running" in refused(409, planned, client, goto(), 2)
        assert client.cancel()["state"] == "cancelling"
        service.wait_idle(5)
        state = client.state()
        assert state["execution"]["state"] == "cancelled" and state["cancel_epoch"] == 3
        assert np.linalg.norm(np.array(state["arms"]["arm"]["xyz"]) - (0.45, 0.0, 0.3)) > 0.02


def test_a_motion_that_nobody_follows_is_stopped():
    with served(time_scale=1.0) as (url, service, driver):
        client = Client(url)
        plan = planned(client, goto(speed=0.02))
        client._json("POST", "/api/execute", {"preview_id": plan["id"], "cancel_epoch": 0, "watch_s": 0.4})
        for _ in range(8):  # while somebody asks for it, it goes on
            time.sleep(0.1)
            assert client.state(follow=plan["id"])["execution"]["state"] == "running"
        until(lambda: client.state()["execution"]["state"] == "cancelled")  # others who look do not count
        assert client.state()["execution"]["unfollowed_s"] == 0.4  # nobody has pressed Stop
        plan = planned(client, goto(speed=0.02), 1)
        client.execute(plan["id"], 1)
        client.cancel()
        until(lambda: client.state()["execution"]["state"] == "cancelled")
        assert "unfollowed_s" not in client.state()["execution"]


def test_a_motion_that_fails_while_nobody_follows_it_tells_both():
    with served(time_scale=1.0) as (url, service, driver):
        def follow(path, cancel):
            cancel.wait(5)
            raise RobotFault("broken off")

        driver.follow = follow
        client = Client(url)
        plan = planned(client, goto())
        client._json("POST", "/api/execute", {"preview_id": plan["id"], "cancel_epoch": 0, "watch_s": 0.1})
        service.wait_idle(5)
        execution = client.state()["execution"]
        assert execution["state"] == "error" and "broken off" in execution["error"] and execution["unfollowed_s"] == 0.1


def test_the_pictures_show_everything_though_only_a_part_is_drawn(monkeypatch):
    rig = simulated_rig()
    driver = SimulatedDriver(rig.arm(), block_xy=(0.31, 0.01))
    for mount in rig.cameras.values():
        drawn = SimulatedCamera(mount, driver).capture()
        with monkeypatch.context() as all_pixels:
            for name in ("window", "capsule_window"):
                all_pixels.setattr(simulated, name, lambda *args: np.arange(mount.width * mount.height))
            whole = SimulatedCamera(mount, driver).capture()
        assert np.array_equal(drawn.rgb, whole.rgb) and np.array_equal(drawn.depth, whole.depth, equal_nan=True)


def test_a_picture_asked_for_after_a_motion_shows_where_it_ended():
    with served(time_scale=0.1) as (url, service, driver):
        client = Client(url)
        for z in (0.45, 0.25, 0.45, 0.25):
            client.execute(planned(client, goto(z))["id"], 0)
            while client.state()["execution"]["state"] == "running":
                client.picture("/api/live.jpg")  # somebody looks all the time
            shown = client.picture("/api/live.jpg")
            service.cameras["external"].last = None
            assert shown == client.picture("/api/live.jpg")


def test_stop_while_the_fingers_close():
    with served(time_scale=1.0) as (url, service, driver):
        client = Client(url)
        plan = planned(client, {"primitive": "gripper", "opening_mm": 0.0})
        assert plan["duration_s"] == pytest.approx(1.6)  # 80 mm at 50 mm/s
        client.execute(plan["id"], 0)
        time.sleep(0.3)
        client.cancel()
        service.wait_idle(0.5)
        state = client.state()
        assert state["execution"]["state"] == "cancelled" and 40 < state["arms"]["arm"]["gripper_mm"] < 79


@pytest.mark.parametrize("mode, errors, trouble", [
    ("Idle", False, None), ("Move", False, None), ("Guiding", False, "guides the arm by hand"), ("UserStopped", False, "not enabled"),
    ("Other", False, "not enabled"), ("AutomaticErrorRecovery", False, "not enabled"), ("Reflex", True, "has stopped itself")])
def test_the_robots_mode_decides_whether_it_takes_motions(mode, errors, trouble):
    with served() as (url, service, driver):
        client = Client(url)
        plan = planned(client, goto())
        driver.health = lambda: {"robot_mode": mode, "has_errors": errors, "errors": "[]"}
        state = client.state()
        assert state["arms"]["arm"]["mode"] == mode and state["arms"]["arm"]["enabled"] is (trouble is None)
        assert trouble in trouble_of(state)[1] if trouble else trouble_of(state) is None
        if trouble:
            assert ("recover" if errors else f"in its mode {mode}") in refused(409, client.execute, plan["id"], 0)
        else:
            client.execute(plan["id"], 0)


def test_the_arm_counts_as_enabled_while_a_motion_of_ours_runs():
    with served(time_scale=1.0) as (url, service, driver):
        client = Client(url)
        client.execute(planned(client, goto())["id"], 0)
        until(lambda: client.state()["arms"]["arm"]["mode"] == "Move")
        driver.health = lambda: {"robot_mode": "Other", "has_errors": False, "errors": "[]"}
        assert client.state()["arms"]["arm"]["enabled"] is True
        client.cancel()
        service.wait_idle(5)
        assert client.state()["arms"]["arm"]["enabled"] is False


def test_the_end_of_the_service_stops_the_arm():
    with served(time_scale=1.0) as (url, service, driver):
        client = Client(url)
        client.execute(planned(client, goto(speed=0.05))["id"], 0)
        assert service.close(5) and service.execution["state"] == "cancelled"
        assert "moves nothing" in refuses_motion(client.state())  # and nothing begins any more
        refused(409, planned, client, goto(), 1)
    with served(time_scale=1.0) as (url, service, driver):
        obeys = threading.Event()
        driver.follow = lambda path, cancel: obeys.wait(5)
        client = Client(url)
        client.execute(planned(client, goto())["id"], 0)
        assert not service.close(0.1) and service.execution["state"] == "cancelling"  # never called stopped before it is
        obeys.set()


def test_a_signal_stops_the_arm_and_ends_the_program():
    ours = subprocess.Popen([sys.executable, "-m", "skyrua.real.franka.server", "--sim", "--port", "0"], cwd=ROOT,
                            stdout=subprocess.PIPE, text=True)
    try:
        client = Client("http://" + ours.stdout.readline().split(" on ")[1].strip())
        client.execute(planned(client, goto(speed=0.03))["id"], 0)
        begun = time.monotonic()
        ours.send_signal(signal.SIGTERM)
        assert ours.wait(8) == 0 and time.monotonic() - begun < 5
    finally:
        ours.kill()
        ours.wait()


def test_a_fault_stays_until_a_person_clears_it():
    with served() as (url, service, driver):
        client = Client(url)
        plan = planned(client, goto())
        driver.fail_at = 0.5
        client.execute(plan["id"], 0)
        service.wait_idle()
        state = client.state()
        assert state["execution"]["state"] == "error" and "cartesian_reflex" in state["execution"]["error"]
        assert state["arms"]["arm"]["enabled"] is False and state["backend"]["health"]["has_errors"]
        assert "recover" in refused(409, client.execute, planned(client, goto())["id"], 0)
        assert client._json("POST", "/api/recover", {})["recovered"] is True
        state = client.state()
        assert state["arms"]["arm"]["enabled"] and state["cancel_epoch"] == 1  # what was planned before does not go on


def test_read_only_plans_and_never_moves():
    with served(allow_motion=False) as (url, service, driver):
        client, start = Client(url), driver.joints()
        assert planned(client, goto(), planning_only=True)["duration_s"] > 0
        assert "read-only" in refused(409, planned, client, goto())
        refused(403, client.execute, service.plan.id, 0)
        refused(403, client._json, "POST", "/api/recover", {})
        assert np.array_equal(driver.joints(), start)


def test_who_may_ask():
    def get(url, headers):
        link = http.client.HTTPConnection(url.removeprefix("http://"), timeout=10)
        link.request("GET", "/api/state", headers=headers)
        status = link.getresponse().status
        link.close()
        return status

    with served(token="s3cret") as (url, service, driver):
        assert get(url, {}) == get(url, {"Authorization": "Bearer no"}) == 401
        assert Client(url, "s3cret").state()["backend"]["family"] == "franka_fr3"
        for none in (None, ""):
            with pytest.raises(ValueError, match="needs a token"):
                serve(service, "0.0.0.0", 0, none)
    with served(token="") as (url, service, driver):  # an empty variable is no token: as without one
        assert get(url, {}) == 200 and get(url, {"Host": "robot.example", "Authorization": "Bearer "}) == 403
    with served() as (url, service, driver):
        assert get(url, {}) == 200
        assert get(url, {"Host": "robot.example"}) == 403  # a name that was made to lead here
        assert get(url, {"Origin": "http://other.example"}) == 403


def test_a_start_that_cannot_be_says_why(monkeypatch, tmp_path):
    monkeypatch.setenv("FRANKA_TOKEN", "s3cret")
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = str(taken.getsockname()[1])
        for argv, reason in ((["--sim", "--port", port], "in use"), (["--rig", "no such file", "--port", port], "in use"),
                             (["--sim", "--port", "0", "--host", "192.0.2.7"], "192.0.2.7:0: "), (["--sim", "--port", "99999"], "99999: "),
                             (["--sim", "--host", "robot.example"], "robot.example"), (["--rig", "no such file", "--port", "0"], "no such file")):
            with pytest.raises(SystemExit, match=reason) as caught:
                main(argv)
            assert "\n" not in str(caught.value.code)
    (tmp_path / "rig.json").write_text(json.dumps(dict(rig_data(), table_z="0")))
    with pytest.raises(SystemExit, match="rig.json: the rig: table_z must be a number"):
        main(["--rig", str(tmp_path / "rig.json"), "--port", "0"])


def test_the_service_keeps_numpy_from_taking_every_core():
    code = ("import os, sys, types\n"
            "class Asked:\n"
            "    def find_spec(self, name, *_):\n"
            "        if name == 'numpy': print(os.environ.get('OPENBLAS_NUM_THREADS')); sys.exit()\n"
            "sys.meta_path.insert(0, Asked())\n"
            "import skyrua.real.franka.server\n")
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT)}
    assert subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True).stdout == "2\n"


# -- robot.* on it ----------------------------------------------------------------------------------
class Cells:
    def __init__(self, url, **kw):
        self.client = Client(url)
        self.host = RealHost(self.client, KINDS["franka"], "Pick up the red block.", **kw)
        self.robot = OneArm(self.host.dispatch)  # as the cells have it
        self.begin()

    def begin(self):
        self.host.halt.clear()
        self.host.begin()
        return self

    def __getattr__(self, name):
        return getattr(self.robot, name)


def test_a_pick_and_place():
    with served() as (url, service, driver):
        robot = Cells(url)
        image = robot.image("external")
        red = (image[..., 0] > 150) & (image[..., 1] < 80)
        rows, cols = np.nonzero(red)
        spot = robot.to_world("external", (float(cols.mean()), float(rows.mean())))
        assert np.allclose(spot.xyz, (*BLOCK, BLOCK_EDGE_M), atol=0.004)
        x, y, top = spot.xyz
        over = robot.goto((x, y, 0.15), pitch=90, yaw=0, roll=0, grip="open")
        assert over.ok and over.err_mm < 2
        assert robot.goto((x, y, 0.02), path="line", gentle=True).ok
        grip = robot.gripper("close")
        assert grip.holding and grip.width_m == pytest.approx(BLOCK_EDGE_M)
        assert robot.goto(by=(0, 0, 0.1), path="line").held_m == pytest.approx(BLOCK_EDGE_M)
        assert not robot.goto((3, 0, 0.3), dry_run=True).reached
        with pytest.raises(CallFailed, match="out of reach"):
            robot.goto((3, 0, 0.3))
        assert robot.goto((0.45, 0.1, 0.1)).ok and robot.gripper("open").holding is False and robot.wait(3).steps >= 3
        assert robot.home().ok and np.allclose(driver.joints(), READY_Q, atol=1e-3)
        assert np.allclose(driver.block[:2], (0.45, 0.1), atol=0.01) and driver.block[2] == pytest.approx(BLOCK_EDGE_M / 2)
        assert "the finger tips 9 mm beyond it" in str(robot.task)
        assert not hasattr(robot.robot, "both") and "both" not in repr(robot.robot)


def test_stop_and_a_collision():
    with served(time_scale=1.0) as (url, service, driver):
        robot = Cells(url)
        out = []
        thread = threading.Thread(target=lambda: out.append(pytest.raises(Stop, robot.goto, (0.5, 0.2, 0.3)).value))
        thread.start()
        until(lambda: service.execution["state"] == "running")
        time.sleep(0.2)
        robot.host.stop()
        thread.join(5)
        assert out and service.execution["state"] == "cancelled"
        driver.time_scale, driver.fail_at = 0.02, 0.5
        with pytest.raises(Stop, match="cartesian_reflex"):
            robot.begin().goto((0.45, 0.1, 0.3))
        assert robot.host.held["by"] == "fault" and "A person must recover it" in robot.host.go_on()[1]
        with pytest.raises(Stop, match="A person must recover it"):
            robot.begin().goto(by=(0, 0, 0.01))
        driver.recover()
        assert robot.host.go_on() is None and robot.begin().goto(by=(0, 0, 0.01)).ok


# -- the rig's file ----------------------------------------------------------------------------------
def rig_data():
    eye = np.eye(4).tolist()
    return {"name": "cell", "robot_ip": "192.0.2.1", "table_z": 0.01, "tool_length_m": 0.1034, "tip_past_tcp_m": 0.009,
            "plan_camera": "external", "t_world_base": eye,
            "cameras": {"external": {"serial": "1", "t_world_camera": eye},
                        "wrist": {"serial": "2", "width": 424, "height": 240, "fps": 15, "t_flange_camera": eye}}}


def test_a_rig_is_read_from_its_file(tmp_path):
    (tmp_path / "rig.json").write_text(json.dumps(rig_data()))
    rig = load_rig(tmp_path / "rig.json")
    arm = rig.arm()
    assert arm.table_z == 0.01 and rig.cameras["wrist"].width == 424 and rig.dynamics_factor == 0.1
    assert np.allclose(rig.cameras["wrist"].pose(arm, READY_Q), arm.flange(READY_Q))
    assert np.allclose(rig.cameras["external"].pose(arm, READY_Q), np.eye(4))


def wrist(**fields):
    return lambda d: d["cameras"]["wrist"].update(fields)


@pytest.mark.parametrize("change, message", [
    (lambda d: d["cameras"]["wrist"].pop("t_flange_camera"), "camera wrist: give exactly one"),
    (wrist(t_world_camera=np.eye(4).tolist()), "exactly one"), (wrist(t_flange_camera=[[1, 0], [0, 1]]), "4x4"),
    (wrist(t_flange_camera=[[1, 0, 0, 0], [0, 1], [0, 0, 1, 0], [0, 0, 0, 1]]), "t_flange_camera must be a pose"),
    (wrist(t_flange_camera=np.diag([1.0, 1, -1, 1]).tolist()), "rotation"), (wrist(t_flange_camera=np.eye(4).tolist()[::-1]), "last row"),
    (wrist(serial=123), "serial must be text in quotes, not 123"), (wrist(fps=30.5), "fps must be a whole number"),
    (wrist(exposure=5), "camera wrist: exposure is not known"), (lambda d: d.update(cameras=[]), "cameras"),
    (lambda d: d.update(plan_camera="other"), "plan_camera"), (lambda d: d.update(plan_camera="wrist"), "one of the fixed cameras"),
    (lambda d: d.update(t_world_base=[1, 2, 3]), "4x4"), (lambda d: d.pop("table_z"), "table_z is missing"),
    (lambda d: d.pop("tool_length_m"), "tool_length_m is missing"), (lambda d: d.update(table="0"), "table is not known"),
    (lambda d: d.update(table_z=float("nan")), "table_z must be from"), (lambda d: d.update(tool_length_m=103.4), "tool_length_m must be from"),
    (lambda d: d.update(realtime="false"), "realtime must be true or false"), (lambda d: d.update(dynamics_factor=True), "a number, not true"),
    (lambda d: d.update(dynamics_factor=0), "dynamics_factor must be from"), (lambda d: d.update(grasp_force_n=70), "to 40"),
])
def test_a_wrong_rig_says_what_is_wrong(change, message):
    data = rig_data()
    change(data)
    with pytest.raises(ValueError, match=message):
        rig_from_dict(data)


def test_a_rig_that_cannot_be_read_names_its_file(tmp_path):
    (tmp_path / "rig.json").write_text('{"name": ')
    with pytest.raises(ValueError, match="rig.json: "):
        load_rig(tmp_path / "rig.json")


def test_every_field_of_the_rig_is_explained():
    for cls in (rig_file.Rig, rig_file.CameraMount):
        assert all(f"``{f.name}``" in rig_file.__doc__ for f in dataclasses.fields(cls))


# -- what the hardware needs, without hardware -------------------------------------------------------
def test_depth_and_the_hand():
    depth = depth_metres(np.array([[0, 1000], [2500, 65535]], np.uint16), 0.001)
    assert math.isnan(depth[0, 0]) and depth[0, 1] == pytest.approx(1.0) and depth[1, 0] == pytest.approx(2.5)
    assert grip_command(0.08, 0.02, 0.08, speed_m_s=0.05, force_n=20.0) == {"kind": "move", "width": 0.08, "speed": 0.05}
    closing = grip_command(0.0, 0.08, 0.08, speed_m_s=0.05, force_n=20.0)
    assert closing["kind"] == "grasp" and closing["width"] - closing["epsilon_inner"] <= 0.0
    assert closing["width"] + closing["epsilon_outer"] >= 0.08  # stopped by a block of any width
    for wrong in (dict(width_m=0.09), dict(speed_m_s=0.5), dict(force_n=90.0), dict(force_n=0.0)):
        given = dict(width_m=0.03, speed_m_s=0.05, force_n=20.0) | wrong
        with pytest.raises(ValueError):
            grip_command(given.pop("width_m"), 0.08, 0.08, **given)


class FrankyError(Exception):
    pass


class FakeRobot:
    """franky's Robot where the driver leans on it: ``poll_motion`` is True once the motion is over, ``join_motion`` raises what
    ended it, and a motion whose end nobody has collected breaks the next one."""

    def __init__(self, ip="", **kw):
        self.joint_velocity_limit = SimpleNamespace(get=lambda: np.array(JOINT_SPEED_LIMIT_RAD_S))
        self.q, self.goal, self.over, self.error = np.array(READY_Q), None, True, None
        self.stops, self.has_errors, self.lag_rad = 0, False, 0.0
        self.begins_after_s, self.rejects, self.breaks_at, self.deaf_for = 0.0, False, None, 0

    current_joint_state = property(lambda self: SimpleNamespace(position=self.q + self.lag_rad))
    state = property(lambda self: SimpleNamespace(q_d=self.q, robot_mode=SimpleNamespace(name="Idle"), current_errors=[],
                                                  control_command_success_rate=1.0))

    def _collect(self):
        if self.error is not None:
            error, self.error = self.error, None
            raise error

    def move(self, motion, asynchronous):
        assert asynchronous and self.over
        self._collect()
        self.start, self.goal, self.takes_s = self.q, np.array(motion[-1][0]), sum(leg for _, leg in motion) / 1000
        self.begins, self.over = time.monotonic() + self.begins_after_s, False

    def _go(self):
        if self.over:
            return
        share = (time.monotonic() - self.begins) / self.takes_s
        self.q = self.start + (self.goal - self.start) * min(max(share, 0.0), 1.0)
        if share >= (1.0 if self.breaks_at is None else self.breaks_at):
            self.over = True
            self.error = None if self.breaks_at is None else RuntimeError("Motion planner failed with error code -111")

    def join_motion(self, timeout=None):
        end = math.inf if timeout is None else time.monotonic() + timeout
        self._go()
        while not self.over:
            if time.monotonic() >= end:
                return False
            time.sleep(0.001)
            self._go()
        self._collect()
        return True

    def poll_motion(self):
        self._go()
        if self.over:
            self._collect()
        return self.over

    def stop(self):
        self._go()
        self.stops += 1
        if self.over or time.monotonic() < self.begins:
            if self.rejects:
                raise FrankyError('Stop Move command rejected: command not possible in the current mode ("Idle")!')
        elif self.stops > self.deaf_for:
            self.over, self.error = True, FrankyError("Move command preempted!")


class FakeHand:
    """The hand, 80 mm open, and franky's connections to it: it ``serves`` "all", the "newest" or only the "first"."""

    def __init__(self, serves="all", mute=False):
        self.serves, self.mute, self.width, self.newest, self.ends, self.aborted = serves, mute, 0.08, None, None, False

    def connect(self, ip):
        if self.serves == "first" and self.newest is not None:
            raise FrankyError("the connection was closed")
        return FakeGripper(self)


class FakeGripper:
    max_width = 0.08

    def __init__(self, hand):
        self.hand, self.busy = hand, False
        hand.newest = id(self)

    def __del__(self):
        if self.hand.newest == id(self):
            self.hand.newest = None

    @property
    def width(self):
        if self.hand.serves == "newest" and self.hand.newest != id(self):
            raise FrankyError("UDP receive: Timeout")
        return self.hand.width

    def grasp_async(self, width, speed, force, epsilon_inner, epsilon_outer):
        hand, self.busy = self.hand, True
        begun, hand.aborted = time.monotonic(), False
        until_shut = (hand.width - width) / speed

        def wait(timeout):
            end = time.monotonic() + timeout
            while True:
                closed = time.monotonic() - begun
                if not hand.mute and not hand.aborted:
                    hand.width = 0.08 - speed * min(closed, until_shut)
                if not hand.mute and (hand.aborted or closed >= until_shut):
                    self.busy = False
                    return True
                if time.monotonic() >= end:
                    return False
                time.sleep(0.001)

        def get():
            if hand.aborted:
                raise FrankyError("Command aborted!")
            return True

        return SimpleNamespace(wait=wait, get=get)

    def stop(self):
        end = time.monotonic() + 3.0
        while (self.hand.mute or self.busy) and time.monotonic() < end:  # it has to wait for a grasp on the same connection
            time.sleep(0.001)
        self.hand.aborted = not self.hand.mute


def franky_with(monkeypatch, hand=None) -> FrankyDriver:
    franky = SimpleNamespace(
        Exception=FrankyError, GripperException=FrankyError, Robot=FakeRobot, Gripper=(hand or FakeHand()).connect,
        RelativeDynamicsFactor=float, RealtimeConfig=SimpleNamespace(Enforce=1, Ignore=0), Duration=int,
        JointState=lambda q, dq: q, JointWaypoint=lambda q, minimum_time: (q, minimum_time),
        JointWaypointMotion=lambda waypoints, relative_dynamics_factor: waypoints)
    monkeypatch.setitem(sys.modules, "franky", franky)
    return FrankyDriver("192.0.2.1")


def a_path(driver, seconds=0.3):
    start = driver.joints()
    q = np.linspace(start, start + 0.2, 4)
    return planner.TimedPath(q, np.linspace(0.0, seconds, 4), np.zeros_like(q), "swing")


@pytest.mark.parametrize("rejects", [False, True])
@pytest.mark.parametrize("after_s, begins_after_s", [(0.1, 0.0), (0.0, 0.1), (0.05, 0.1)])  # on the way; before it has begun
def test_stop_stops_franky(monkeypatch, after_s, begins_after_s, rejects):
    driver = franky_with(monkeypatch)
    driver.robot.begins_after_s, driver.robot.rejects = begins_after_s, rejects
    path, cancel = a_path(driver), threading.Event()
    threading.Timer(after_s, cancel.set).start()
    driver.follow(path, cancel)  # no fault
    assert driver.robot.over and driver.robot.stops and np.abs(driver.joints() - path.q[-1]).min() > 0.05
    driver.robot.begins_after_s = 0.0
    following = a_path(driver)
    driver.follow(following, threading.Event())  # nothing of it is left for the next motion
    assert np.allclose(driver.joints(), following.q[-1])


def test_a_stop_is_repeated_until_the_arm_obeys(monkeypatch):
    driver = franky_with(monkeypatch)
    driver.robot.deaf_for = 5
    path, cancel = a_path(driver), threading.Event()
    cancel.set()
    driver.follow(path, cancel)
    assert driver.robot.stops == 6 and driver.robot.over and np.abs(driver.joints() - path.q[-1]).min() > 0.05


def test_what_counts_as_arrived(monkeypatch):
    driver = franky_with(monkeypatch)
    driver.robot.lag_rad = 0.003  # the measured joints of a real arm
    path = a_path(driver, 0.05)
    path.q[0] = driver.robot.q
    driver.follow(path, threading.Event())
    driver.robot.breaks_at = 1.0  # franky's planner fails at the goal
    driver.follow(a_path(driver, 0.05), threading.Event())
    for breaks_at, has_errors in ((1.0, True), (0.9, False)):
        driver.robot.breaks_at, driver.robot.has_errors = breaks_at, has_errors
        with pytest.raises(RobotFault, match="-111"):
            driver.follow(a_path(driver, 0.05), threading.Event())
    driver.robot.breaks_at, driver.robot.lag_rad = None, 0.0
    path = a_path(driver, 0.05)
    driver.robot.lag_rad = 0.05  # it was pushed away from where it was told to be
    with pytest.raises(RobotFault, match="from its goal"):
        driver.follow(path, threading.Event())


def test_recovered_is_what_the_robot_says_afterwards(monkeypatch):
    driver = franky_with(monkeypatch)
    for still in (False, True):
        driver.robot.recover_from_errors = lambda: still  # franky's answer is that of a moment before
        driver.robot.has_errors = still
        assert driver.recover() is not still


@pytest.mark.parametrize("serves, two", [("all", True), ("newest", False), ("first", False)])
def test_stop_reaches_the_closing_fingers(monkeypatch, capsys, serves, two):
    hand = FakeHand(serves)
    driver = franky_with(monkeypatch, hand)
    assert driver.gripper_width_m() == 0.08 and (driver.stopper is not driver.gripper) is two
    assert ("one connection only" in capsys.readouterr().out) is not two
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    begun = time.monotonic()
    driver.grip(0.0, cancel)
    if two:  # with one connection the stop waits until the grasp lets go of it: here, at its end
        assert time.monotonic() - begun < 0.6 and driver.gripper_width_m() > 0.05


@pytest.mark.parametrize("serves", ["all", "first"])
def test_a_hand_that_never_answers_holds_nothing_up(monkeypatch, serves):
    driver = franky_with(monkeypatch, FakeHand(serves, mute=True))
    monkeypatch.setattr(franky_driver, "GRIPPER_DEADLINE_S", 0.1)
    monkeypatch.setattr(franky_driver, "GRIPPER_STOP_S", 0.1)
    begun = time.monotonic()
    with pytest.raises(RobotFault, match="did not finish its grasp"):
        driver.grip(0.0, threading.Event())
    assert time.monotonic() - begun < 1.0


def test_the_board_needs_neither_franky_nor_realsense():
    code = ("import sys, skyrua.real.session, skyrua.real.franka.server, skyrua.board.manager\n"
            "assert 'franky' not in sys.modules and 'pyrealsense2' not in sys.modules\n")
    subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT)


def test_franky_takes_what_the_driver_gives_it():
    franky = pytest.importorskip("franky")
    arm = Fr3()
    path = planner.plan_line(arm, planner.goal_of(arm, down_at(0.4, 0.0, 0.25), READY_Q), down_at(0.5, 0.05, 0.15), 0.1)
    assert isinstance(joint_waypoint_motion(franky, path), franky.JointWaypointMotion)
    for what, names in ((franky.Robot, "current_joint_state state has_errors move join_motion stop recover_from_errors joint_velocity_limit"),
                        (franky.Gripper, "max_width width move_async grasp_async stop"), (franky.BoolFuture, "wait get"),
                        (franky.RobotState, "robot_mode current_errors control_command_success_rate q_d")):
        assert all(hasattr(what, name) for name in names.split()), what
    for name in ("ControlException", "CommandException", "NetworkException", "RealtimeException", "GripperException"):
        assert issubclass(getattr(franky, name), fault_types(franky)), name
    assert {"Enforce", "Ignore"} <= set(franky.RealtimeConfig.__members__)
    assert {"Idle", "Move", "Guiding"} <= set(franky.RobotMode.__members__)
    assert all(word in franky.Robot.__init__.__doc__ for word in ("relative_dynamics_factor", "realtime_config"))
    assert all(word in franky.Gripper.grasp_async.__doc__ for word in ("width", "speed", "force", "epsilon_inner", "epsilon_outer"))
    assert issubclass(RobotFault, RuntimeError)
