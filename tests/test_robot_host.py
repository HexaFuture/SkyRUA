"""``robot.*`` on a real robot (skyrua/real): the frames, the cameras and the capsules against closed forms, and the host
against the two-arm stand-in of ``fake_urai.py`` over real HTTP: its motions, its refusals, and who stops it when."""

from __future__ import annotations

import json
import math
import threading
import time

import numpy as np
import pytest

import fake_urai as F
from skyrua.geometry import angle_between, exp_so3, homogeneous, rot_x, rot_y, rot_z
from skyrua.kernel.host import CallFailed, Stop
from skyrua.motion.pose import rotation_of
from skyrua.real.capsules import Capsule, capsule_hit
from skyrua.real.client import Client, NoAnswer, ServiceError
from skyrua.real.frames import from_rpy, hand_axes, hand_move, rotation_rpy, rpy_of, tcp_pose, to_rpy
from skyrua.real.host import STEP_S, RealHost
from skyrua.real.kinds import KINDS
from skyrua.real.observation import Observation
from skyrua.vision.cameras import Camera

TOP = (F.BLOCK_XY[0], F.BLOCK_XY[1], F.TABLE_Z + F.EDGE_M)  # the middle of the block's top


class Cells:
    """A host and its robot, worked as cells do: ``cells.goto(...)``; :meth:`begin` begins the next one."""

    def __init__(self, robot: F.FakeUrai, **kw):
        self.robot, self.events, self.pictures, self.motions = robot, [], [], []
        self.client = Client(robot.serve())
        self.host = RealHost(self.client, KINDS["urai"], "Move the red block to (0.20, -0.02).", log=self.events.append,
                             attach=lambda kind, image, caption, region=None: self.pictures.append((kind, image, caption)),
                             motion=self.motions.append, **kw)
        self.begin()

    def begin(self):
        self.host.halt.clear()
        self.host.begin()
        return self

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.host.dispatch(name, args, kwargs)

    def failed(self, kind: str, name: str, *args, **kwargs) -> str:
        """The text of the ``kind`` of error that a call raises in the cell."""
        with pytest.raises(CallFailed) as caught:
            self.host.dispatch(name, args, kwargs)
        assert caught.value.kind == kind, (caught.value.kind, caught.value.text)
        return caught.value.text

    def stopped(self, name: str, *args, **kwargs) -> str:
        """Why a call ends its cell."""
        with pytest.raises(Stop) as caught:
            self.host.dispatch(name, args, kwargs)
        return str(caught.value)

    def meanwhile(self, name: str, *args, **kwargs):
        """The call in a thread of its own; give() waits for it and returns what it raised or returned."""
        out = []

        def work():
            try:
                out.append(self.host.dispatch(name, args, kwargs))
            except Exception as exc:  # noqa: BLE001 - it is what is looked at
                out.append(exc)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def give(timeout=10.0):
            thread.join(timeout)
            assert out, "the call goes on"
            return out[0]

        return give


@pytest.fixture
def cells():
    return Cells(F.FakeUrai(pace=0.02))


@pytest.fixture
def slow():
    """Its motions take the time that they take."""
    return Cells(F.FakeUrai(pace=1.0))


def until(what, timeout=5.0):
    end = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < end, "it did not come to pass"
        time.sleep(0.005)


def steps_of(plans) -> int:
    return sum(round(p["duration_s"] / STEP_S) for p in plans)


# -- frames ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("yaw, closing", [(0.0, (-1.0, 0.0, 0.0)), (90.0, (0.0, -1.0, 0.0))])
def test_straight_down(yaw, closing):
    """The tool approaches along its +z and closes along its +x."""
    rot = rotation_rpy(to_rpy(90.0, yaw, 0.0))
    assert np.allclose(rot[:, 2], (0.0, 0.0, -1.0), atol=1e-12) and np.allclose(rot[:, 0], closing, atol=1e-12)


def test_angles_there_and_back():
    # about the fixed axes, x first: R = Rz(c) Ry(b) Rx(a)
    assert np.allclose(rotation_rpy([90.0, 0.0, 90.0])[:, 2], (1.0, 0.0, 0.0), atol=1e-12)
    rng = np.random.default_rng(7)
    for a, b, c in rng.uniform((-179, -89, -179), (179, 89, 179), (200, 3)):
        assert np.allclose(rpy_of(rotation_rpy([a, b, c])), (a, b, c), atol=1e-9)
        assert np.allclose(rotation_rpy([a, b, c]), rot_z(math.radians(c)) @ rot_y(math.radians(b)) @ rot_x(math.radians(a)))
    for b in (90.0, -90.0):  # gimbal lock: c is given as 0, the rotation stays the same
        back = rpy_of(rotation_rpy([30.0, b, 20.0]))
        assert back[1] == pytest.approx(b) and back[2] == 0.0
        assert np.allclose(rotation_rpy(back), rotation_rpy([30.0, b, 20.0]), atol=1e-12)
    for angles in ((90.0, 0.0, 0.0), (90.0, 45.0, 0.0), (60.0, -30.0, 10.0), (0.0, 0.0, 30.0), (90.0, -120.0, 0.0)):
        assert np.allclose(from_rpy(to_rpy(*angles)), angles, atol=1e-9), angles
    assert np.allclose(from_rpy(F.DOWN_RPY), (90.0, 0.0, 0.0), atol=1e-12)
    pose = tcp_pose({"xyz": [0.1, 0.2, 0.3], "rpy_deg": [10.0, 20.0, 30.0]})
    assert np.allclose(pose, homogeneous(rotation_rpy([10.0, 20.0, 30.0]), (0.1, 0.2, 0.3)))


@pytest.mark.parametrize("angles", [(0.0, 0.0, 0.0), (90.0, 0.0, 0.0), (45.0, 30.0, -20.0), (-30.0, 150.0, 170.0)])
def test_the_hands_axes(angles):
    """forward is where the fingers point, left is the line they close along, up is forward x left; as on RoboDojo."""
    axes, tool = hand_axes(to_rpy(*angles)), rotation_rpy(to_rpy(*angles))
    assert np.allclose(axes, rotation_of(*angles), atol=1e-12)
    assert np.allclose(axes[:, 0], tool[:, 2], atol=1e-12) and np.allclose(axes[:, 1], tool[:, 0], atol=1e-12)
    assert np.allclose(axes[:, 2], np.cross(axes[:, 0], axes[:, 1]), atol=1e-12)


def test_a_move_in_the_hands_axes_is_a_pose_in_them():
    rng = np.random.default_rng(11)
    for _ in range(100):
        xyz, rpy = rng.uniform(-0.5, 0.5, 3), rng.uniform((-180, -90, -180), (180, 90, 180)).tolist()
        shift, turn = rng.uniform(-0.2, 0.2, 3), rng.uniform(-60, 60, 3)
        at, turned = hand_move(xyz, rpy, shift, turn)
        end = homogeneous(hand_axes(rpy), xyz) @ homogeneous(exp_so3(np.radians(turn)), shift)
        assert np.allclose(homogeneous(hand_axes(turned), at), end, atol=1e-9)
    _, rpy = hand_move((0.2, 0.0, 0.2), to_rpy(45.0, 30.0, -20.0), hand_turn=(25.0, 0.0, 0.0))  # about forward: a roll
    assert np.allclose(from_rpy(rpy), (45.0, 30.0, 5.0), atol=0.01)


# -- pictures ----------------------------------------------------------------------------------------
def test_rays_onto_a_capsule():
    """Straight down (direction length 2) onto a capsule along x at z = 0.3: its body, its ends, misses."""
    cap = Capsule(np.array([-0.1, 0.0, 0.3]), np.array([0.1, 0.0, 0.3]), 0.05)
    xs, ys = np.meshgrid(np.linspace(-0.2, 0.2, 40), np.linspace(-0.08, 0.08, 16))
    o = np.stack([xs.ravel(), ys.ravel(), np.ones(xs.size)], axis=1)
    t, normal, hit = capsule_hit(o, np.tile([0.0, 0.0, -2.0], (len(o), 1)), cap)
    end = np.clip(o[:, 0], -0.1, 0.1)  # the nearest point of the segment, seen from above
    reach2 = 0.05 ** 2 - (o[:, 0] - end) ** 2 - o[:, 1] ** 2
    assert np.array_equal(hit, reach2 > 0)
    z = 0.3 + np.sqrt(reach2[hit])
    assert np.allclose(t[hit], (1.0 - z) / 2.0, atol=1e-12) and np.all(np.isinf(t[~hit]))
    assert np.allclose(normal[hit], np.stack([o[hit, 0] - end[hit], o[hit, 1], z - 0.3], axis=1) / 0.05, atol=1e-9)


def test_a_calibrated_camera():
    k = np.array([[420.0, 0.0, 113.2], [0.0, 610.0, 72.7], [0.0, 0.0, 1.0]])
    pose = homogeneous(rot_z(0.16) @ rot_y(-0.56) @ rot_x(0.3), (0.2, -0.1, 0.5))
    camera = Camera.from_cv("head", k, pose, 240, 160)
    local = np.array([[0.0, 0.0, 1.0], [0.05, -0.03, 0.8], [-0.08, 0.04, 1.4]])  # x right, y down, z ahead
    world = local @ pose[:3, :3].T + pose[:3, 3]
    pixels, depths = camera.project(world)
    assert np.allclose(pixels, np.stack([420.0 * local[:, 0] / local[:, 2] + 113.2,
                                         610.0 * local[:, 1] / local[:, 2] + 72.7], axis=1), atol=1e-9)
    assert np.allclose(depths, local[:, 2], atol=1e-12)
    rays = world - pose[:3, 3]
    assert np.allclose(camera.rays(pixels), rays / np.linalg.norm(rays, axis=1, keepdims=True), atol=1e-12)
    info = camera.info()
    assert info.focal_px == 420.0 and info.fy_px == 610.0 and np.array_equal(info.k, k)


def test_the_robots_own_pixels():
    """A ball-shaped capsule under a camera: its pixels are the robot's, except where something stands in front of it or
    nothing was measured."""
    fx, fy, cx, cy, width, height = 150.0, 140.0, 63.5, 47.5, 128, 96
    pose = F.looking_down((0.0, 0.0, 1.0))
    us, vs = np.meshgrid(np.arange(width, dtype=float), np.arange(height, dtype=float))
    d = np.stack([(us - cx) / fx, -(vs - cy) / fy, -np.ones_like(us)], -1)  # world rays with unit depth
    n2 = (d ** 2).sum(-1)
    disc = 0.25 - n2 * (0.25 - 0.1 ** 2)  # from (0, 0, 1) against the ball of radius 0.1 at (0, 0, 0.5)
    on = disc > 1e-6
    depth = np.ones((height, width), np.float32)  # the table at z = 0
    depth[on] = ((0.5 - np.sqrt(disc[on])) / n2[on]).astype(np.float32)
    in_front = np.zeros_like(on)
    in_front[44:52, 60:68] = True
    depth[in_front] = 0.3
    depth[47, 50] = np.nan
    rgb = np.random.default_rng(1).integers(0, 255, (height, width, 3), dtype=np.uint8)
    packet = {"id": "frame-7", "timestamp": 3.5, "camera": "hand_left", "rgb": F.encode(rgb), "depth": F.encode(depth),
              "k": [[fx, 0.0, cx], [0.0, fy, cy], [0.0, 0.0, 1.0]], "t_world_camera": pose.tolist(), "arms": {},
              "capsules": {"left": [{"name": "wrist", "a": [0.0, 0.0, 0.5], "b": [0.0, 0.0, 0.5], "radius_m": 0.1}],
                           "right": []}}
    view = Observation.from_packet(packet, "left_wrist").view
    assert np.array_equal(view.image, rgb) and np.array_equal(view.depth, depth, equal_nan=True)
    assert view.camera.name == "left_wrist" and (view.camera.fx, view.camera.fy) == (fx, fy)
    expected = on & ~in_front
    expected[47, 50] = False
    assert expected.sum() > 300 and np.array_equal(view.robot, expected)


def test_seeing(cells):
    assert cells.host.sizes == {cam: (F.WIDTH, F.HEIGHT) for cam in ("head", "left_wrist", "right_wrist")}
    assert cells.host.axes()["x"] == "right" and cells.host.axes()["y"] == "up"
    xy = cells.to_pixel(TOP, "head")
    assert np.allclose(cells.to_world("head", xy, z=TOP[2]).xyz, TOP, atol=1e-3)
    assert np.allclose(cells.to_world("head", xy).xyz, TOP, atol=0.003)  # from the measured depth
    cells.robot.move("left", (0.36, -0.05, 0.25))  # its camera sees the block now
    other = cells.to_pixel(TOP, "left_wrist")
    assert np.allclose(cells.to_world("head", xy, pair=("left_wrist", other)).xyz, TOP, atol=0.003)
    assert cells.camera("head").k == F.HEAD_K and cells.image("left_wrist").shape == (F.HEIGHT, F.WIDTH, 3)
    cells.look("all", tile=True, note="everything")
    cells.look("head", grid=True, crop=(100, 50, 200, 120), zoom=3)
    assert len(cells.pictures) == 2 and "everything" in cells.pictures[0][2]
    assert "camera must be one of head, left_wrist, right_wrist" in cells.failed("ValueError", "look", "top")
    assert "not both" in cells.failed("ValueError", "to_world", "head", xy, z=0.0, pair=("left_wrist", other))
    assert not cells.robot.executed and cells.host.steps == 0


def test_reading(cells):
    status = cells.state()
    left = status["left"]
    assert np.allclose(left.at, F.START_XYZ["left"]) and np.allclose(left.angles, (90.0, 0.0, 0.0))
    assert left.gripper == 1.0 and left.holding is False and left.home_dist_m == 0.0
    task = cells.task()
    assert task.instruction.startswith("Move the red block") and "base at (0.000, -0.600, 0.000)" in str(task)
    facts = cells.host.facts()
    assert len(facts["zh"]) == len(facts["en"]) and any("x points away from the robot" in line for line in facts["en"])
    cameras = [next(line for line in facts[lang] if word in line) for lang, word in (("en", "Cameras"), ("zh", "相机"))]
    for line in cameras:
        assert f"head {F.WIDTH}x{F.HEIGHT}" in line and "(0.25, -0.12, 0.80)" in line and f"right_wrist {F.WIDTH}x{F.HEIGHT}" in line


# -- moving ------------------------------------------------------------------------------------------
def test_goto(cells):
    robot = cells.robot
    move = cells.goto("left", (0.27, -0.12, 0.12), pitch=90, yaw=0, roll=0, grip="open", path="line")
    assert move.ok and move.moved and move.path == "line" and move.err_mm < 1e-6
    assert move.steps == cells.host.steps == steps_of(robot.executed) > 0
    draft = robot.drafts[-1]
    assert draft["completion"] == "hold" and draft["observation_id"] == robot.head_id
    assert draft["arms"] == {"left": {"primitive": "goto", "xyz": [0.27, -0.12, 0.12], "rpy_deg": to_rpy(90.0, 0.0, 0.0),
                                      "motion": "line", "speed_m_s": 0.12, "opening_mm": F.MAX_OPENING_MM}}
    assert cells.motions == [robot.executed[0]["id"], None]  # the plan that runs, and that it has ended
    # angles left out keep the last ones asked for
    second = cells.goto("left", by=(0.0, 0.0, -0.05), yaw=30)
    assert second.ok and second.target_angles == (90.0, 30.0, 0.0)
    third = cells.goto("left", by=(0.01, 0.0, 0.0))
    assert third.ok and third.target_angles == second.target_angles
    assert np.allclose(third.target, np.add(second.target, (0.01, 0.0, 0.0)))
    assert "speed_m_s': 0.05" in str((cells.goto("left", by=(0.0, 0.0, 0.01), gentle=True), robot.drafts[-1])[1])
    # one that ends off its goal has not reached it
    robot.miss = (0.0, 0.0, 0.008)
    missed = cells.goto("left", by=(0.0, 0.0, 0.01))
    assert missed.moved and not missed.ok and missed.err_mm == pytest.approx(8.0)
    assert cells.host.steps == steps_of(robot.executed)


def test_moves_along_the_hands_axes(cells):
    robot = cells.robot
    first = cells.goto("left", (0.27, -0.12, 0.12), pitch=45, yaw=30, roll=-20)
    asked = robot.drafts[-1]["arms"]["left"]["rpy_deg"]
    robot.arms["left"]["rpy_deg"] = to_rpy(46.0, 31.0, -20.0)  # the hand a degree off what was asked
    move = cells.goto("left", hand_by=(0.03, -0.01, 0.02))
    spec, axes = robot.drafts[-1]["arms"]["left"], rotation_of(45.0, 30.0, -20.0)
    assert move.ok and np.allclose(spec["xyz"], np.add(first.at, axes @ (0.03, -0.01, 0.02)), atol=1e-12)
    assert spec["rpy_deg"] == asked and move.target_angles == (45.0, 30.0, -20.0)
    turn = (10.0, -30.0, 40.0)
    turned = cells.goto("left", hand_turn=turn)
    spec = robot.drafts[-1]["arms"]["left"]
    assert turned.ok and np.allclose(spec["xyz"], move.at, atol=1e-12)
    assert np.allclose(hand_axes(spec["rpy_deg"]), axes @ exp_so3(np.radians(turn)), atol=1e-12)
    assert cells.goto("left", by=(0.0, 0.0, 0.01)).target_angles == turned.target_angles  # what follows keeps it
    assert robot.drafts[-1]["arms"]["left"]["rpy_deg"] == spec["rpy_deg"]
    cells.goto("left", hand_turn=tuple(-v for v in turn))
    assert math.degrees(angle_between(hand_axes(robot.drafts[-1]["arms"]["left"]["rpy_deg"]), axes)) < 1e-9


def test_what_goto_does_not_take(cells):
    for wrong, words in [
            (dict(hand_by=(0.01, 0, 0), by=(0, 0, 0.01)), "without xyz, by, pitch, yaw or roll"),
            (dict(hand_by=(0.01, 0.0)), "(forward, left, up) in metres"),
            (dict(hand_turn=(100.0, 100.0, 100.0)), "173.2 degrees"),
            (dict(xyz=(0.2, 0.0)), "three"), (dict(xyz=(0.2, math.nan, 0.1)), "three"),
            (dict(by=(0, 0, 0.01), path="zigzag"), "'auto', 'line' or 'swing'"),
            (dict(by=(0, 0, 0.01), grip="half"), "open"), (dict(by=(0, 0, 0.01), pitch="down"), "pitch"),
            (dict(by=(0, 0, 0.01), dry_run=1), "True or False")]:
        text = cells.failed("ValueError", "goto", "left", **wrong)
        assert words in text, (wrong, text)
    assert "'left' or 'right'" in cells.failed("ValueError", "goto", "middle", (0.2, 0.0, 0.2))
    assert "speed" in cells.failed("TypeError", "goto", "left", (0.2, 0.0, 0.2), speed=3)
    assert cells.failed("RobotError", "drive") == "robot has no 'drive'"
    assert cells.failed("RobotError", "_goto") == "robot has no '_goto'"
    assert not cells.robot.drafts and cells.host.steps == 0


def test_dry_runs_and_refusals_move_nothing(cells):
    robot, before = cells.robot, json.dumps(cells.robot.arms)
    dry = cells.goto("left", by=(0.01, 0.0, 0.0), grip="open", path="line", dry_run=True)
    assert dry.reached and not dry.moved and dry.dry_run and dry.steps == steps_of([robot.preview]) > 0
    assert "up to 20 mm / 15° off" in dry.notes[-1]  # the service's plans may end so far off
    far = cells.goto("left", (9.0, 9.0, 9.0), dry_run=True)
    assert not far.reached and far.steps == 0 and "目标超出工作空间" in far.notes[0]
    assert all(r["body"]["planning_only"] for r in robot.requests if r["path"] == "/api/preview")
    text = cells.failed("NotExecuted", "goto", "left", (9.0, 9.0, 9.0), path="line")
    assert "NOT executed" in text and "目标超出工作空间" in text
    # what the cell asked for in vain is not taken for where the hand is
    assert cells.goto("left", hand_by=(0.0, 0.0, 0.01), dry_run=True).target_angles == (90.0, 0.0, 0.0)
    assert not robot.executed and cells.host.steps == 0 and json.dumps(robot.arms) == before
    hint = cells.goto("left", (0.3, 0.1, 9.0), pitch=90, yaw=0, roll=0, dry_run=True).notes[-1]
    assert "tilt the hand" in hint
    for arm, y, yaw, other in (("left", 9.0, 0, "left"), ("left", -9.0, 180, "right"), ("right", 9.0, 10, "left")):
        hint = cells.goto(arm, (0.3, y, 0.05), pitch=90, yaw=yaw, roll=0, dry_run=True).notes[-1]
        assert f"to the arm's {other}" in hint and f"try yaw={180 if other == 'left' else 0}," in hint, (arm, y, yaw, hint)
    for y, yaw in ((-9.0, 0), (9.0, 180), (9.0, 90)):
        assert "wrist" not in cells.goto("left", (0.3, y, 0.05), pitch=90, yaw=yaw, roll=0, dry_run=True).notes[-1]


def test_a_swing_only_near_the_line(cells):
    robot = cells.robot
    robot.no_line, robot.bend = True, 0.02
    move = cells.goto("left", by=(0.05, 0.0, 0.0))
    assert move.ok and move.path == "swing" and "20 mm off the straight line" in move.notes[1]
    assert [d["arms"]["left"]["motion"] for d in robot.drafts] == ["line", "swing"]
    robot.bend = 0.05  # too far from the line
    assert "leaves it by 50 mm" in cells.failed("NotExecuted", "goto", "left", by=(0.05, 0.0, 0.0))
    robot.bend = -0.015  # under its lower end
    assert "dips 15 mm" in cells.failed("NotExecuted", "goto", "left", by=(0.05, 0.0, 0.0))
    ran = len(robot.executed)
    assert cells.goto("left", by=(0.05, 0.0, 0.0), path="swing").ok and len(robot.executed) == ran + 1  # it was asked for
    cells.failed("NotExecuted", "goto", "left", by=(0.05, 0.0, 0.0), path="line")


def test_the_gripper_and_what_it_holds(cells):
    robot = cells.robot
    assert cells.goto("left", (0.27, -0.12, 0.08), pitch=90, yaw=0, roll=0, grip="open").ok
    assert cells.goto("left", (0.27, -0.12, 0.02), path="line").ok
    grip = cells.gripper("left", "close")
    assert grip.holding is True and grip.width_m == pytest.approx(0.04) and "closed on something" in str(grip)
    assert cells.state()["left"].holding is True
    lifted = cells.goto("left", by=(0.0, 0.0, 0.1))
    assert lifted.ok and lifted.held_m == pytest.approx(0.04) and robot.block[2] == pytest.approx(0.12)
    opened = cells.gripper("left", "open")
    assert opened.holding is False and robot.held_by is None and robot.block[2] == pytest.approx(F.EDGE_M / 2)
    assert cells.gripper("left", 0.3).opening == pytest.approx(0.3)  # nothing is there up here
    home = cells.home("left")
    assert home.ok and np.allclose(robot.arms["left"]["xyz"], F.START_XYZ["left"])
    waited = cells.wait(5)
    assert waited.steps == 5 and set(robot.drafts[-1]["arms"]) == {"left", "right"}
    for n in (0, 201, "long"):
        cells.failed("ValueError", "wait", n)
    assert cells.host.steps == steps_of(robot.executed)


def test_what_was_held_is_gone(cells):
    robot = cells.robot
    cells.goto("left", (0.27, -0.12, 0.02), pitch=90, yaw=0, roll=0, grip="open")
    assert cells.gripper("left", "close").holding

    def slips(method, path):
        if path == "/api/execute":
            robot.held_by, robot.arms["left"]["gripper_mm"] = None, 0.0

    robot.before = slips
    move = cells.goto("left", by=(0.0, 0.0, 0.1))
    assert move.held_m is None and "what they held is gone" in str(move)


def test_both_arms_at_once(cells):
    robot = cells.robot
    both = cells.both(left=dict(by=(0.0, 0.0, 0.05)), right=dict(xyz=(0.25, -0.3, 0.15), pitch=90, yaw=30, roll=0, path="line"))
    # each arm planned alone first, as goto's dry run; then the pair: one plan, one execution
    assert [sorted(d["arms"]) for d in robot.drafts] == [["left"], ["right"], ["left", "right"]]
    assert len(robot.executed) == 1 and both.steps == cells.host.steps == steps_of(robot.executed)
    assert both.left.ok and np.allclose(both.left.at, np.add(F.START_XYZ["left"], (0.0, 0.0, 0.05)))
    assert both.right.ok and np.allclose(both.right.at, (0.25, -0.3, 0.15))
    assert both.left.steps < both.right.steps == both.steps  # the shorter one ends first and holds
    grips = cells.both(left=dict(grip="close"), right=dict(hand_by=(0.02, 0.0, 0.0), grip=0.5))
    assert grips.left.goal == 0.0 and grips.left.holding is False and grips.right.ok
    one = cells.both(right=dict(by=(0.0, 0.0, 0.01)))
    assert one.left is None and one.right.ok


def test_both_arms_end_together(cells):
    robot = cells.robot
    together = cells.both(left=dict(by=(0.0, 0.0, -0.05)), right=dict(by=(0.0, 0.0, -0.1)), together=True)
    ends = [robot.executed[-1]["arms"][arm]["time_s"][-1] for arm in ("left", "right")]
    assert abs(ends[0] - ends[1]) <= STEP_S and together.left.ok and together.right.ok and len(robot.executed) == 1
    assert robot.drafts[-1]["arms"]["left"]["speed_m_s"] < 0.12 == robot.drafts[-1]["arms"]["right"]["speed_m_s"]
    text = cells.failed("NotExecuted", "both", left=dict(hand_turn=(0.0, 0.0, 30.0)), right=dict(by=(0.0, 0.0, 0.1)), together=True)
    assert "cannot be slowed" in text and len(robot.executed) == 1


def test_both_refused_moves_neither(cells):
    for wrong, words in [(dict(left=(0.2, 0.0, 0.2)), "is a dict of goto's arguments"),
                         (dict(left=dict(by=(0.0, 0.0, 0.01), dry_run=True)), "has no ['dry_run']"), (dict(), "at least one arm")]:
        assert words in cells.failed("ValueError", "both", **wrong)
    text = cells.failed("NotExecuted", "both", left=dict(by=(0.0, 0.0, 0.01)), right=dict(xyz=(9.0, 9.0, 9.0)))
    assert "目标超出工作空间" in text and text.endswith("nothing moved")
    text = cells.failed("NotExecuted", "both", left=dict(xyz=(0.25, -0.1, 0.25)), right=dict(xyz=(0.25, -0.15, 0.25)))
    assert "left would hit the right arm" in text
    assert not cells.robot.executed and cells.host.steps == 0


# -- stopping ----------------------------------------------------------------------------------------
def test_stop_in_a_motion(slow):
    give = slow.meanwhile("goto", "left", (0.45, 0.1, 0.1))
    until(lambda: slow.robot.execution["state"] == "running" and slow.robot.arms["left"]["xyz"][0] > 0.27)
    slow.host.stop()
    assert isinstance(give(), Stop)
    assert slow.robot.execution["state"] == "cancelled" and slow.host.running is None and slow.motions[-1] is None
    at = slow.robot.arms["left"]["xyz"]
    assert 0.27 < at[0] < 0.44
    assert "Stop" in slow.stopped("state")  # the cell is over, whatever it tries
    slow.begin()
    move = slow.goto("left", by=(0.0, 0.0, 0.01))  # from where it stands, as after any motion
    assert move.ok and np.allclose(move.target, np.add(at, (0.0, 0.0, 0.01)))
    assert slow.host.held is None


def test_stop_while_a_motion_is_planned(slow):
    slow.robot.plan_s = 5.0
    give = slow.meanwhile("goto", "left", by=(0.0, 0.0, 0.05))
    until(lambda: slow.robot.execution["state"] == "planning")
    begun = time.monotonic()
    slow.host.stop()
    assert isinstance(give(), Stop) and time.monotonic() - begun < 1.0
    assert not slow.robot.executed


@pytest.mark.parametrize("path, ran", [("/api/harness/observe", 0), ("/api/draft", 0), ("/api/preview", 0), ("/api/execute", 0)])
def test_stop_just_before_a_request_arrives(slow, path, ran):
    """Wherever Stop falls between the look at the robot and the start of the motion, nothing begins to move."""
    def stop(method, at):
        if at == path and method != "GET":
            slow.robot.before = lambda method, at: None
            slow.host.halt.set()
            slow.client.cancel()
            slow.host.told = True

    slow.robot.before = stop
    assert "Stop was pressed" in slow.stopped("goto", "left", by=(0.0, 0.0, 0.1))
    assert len(slow.robot.executed) == ran and np.allclose(slow.robot.arms["left"]["xyz"], F.START_XYZ["left"])
    assert slow.begin().goto("left", by=(0.0, 0.0, 0.01)).ok


def test_stop_pressed_at_the_robot(slow):
    give = slow.meanwhile("goto", "left", (0.45, 0.1, 0.1))
    until(lambda: slow.robot.execution["state"] == "running")
    slow.robot.cancel()  # not by us
    assert "at the robot itself" in str(give())
    assert slow.host.held["by"] == "stop" and slow.host.held["zh"]
    slow.begin()
    assert "press Go on" in slow.stopped("goto", "left", by=(0.0, 0.0, 0.01))
    slow.begin()
    assert slow.goto("left", by=(0.0, 0.0, 0.01), dry_run=True).reached and slow.state()["left"].arm == "left"
    assert slow.host.go_on() is None
    assert slow.begin().goto("left", by=(0.0, 0.0, 0.01)).ok


def test_stop_at_the_robot_between_two_cells(cells):
    cells.goto("left", by=(0.0, 0.0, 0.01))
    cells.robot.cancel()
    cells.begin()
    assert "Stop was pressed at the robot" in cells.stopped("goto", "left", by=(0.0, 0.0, 0.01))
    assert len(cells.robot.executed) == 1


def test_hold_and_go_on(cells):
    cells.host.hold("stop", "停", "Stop was pressed.")
    assert "Until then" in cells.stopped("gripper", "left", "close")
    assert "Until then" in cells.begin().stopped("both", left=dict(by=(0, 0, 0.01)))
    assert cells.begin().to_world("head", (100, 100)).xyz is not None and not cells.robot.executed
    assert cells.host.go_on() is None and cells.begin().gripper("left", "close").opening == 0.0


def test_a_stop_that_comes_while_somebody_goes_on(cells):
    """Go on asks the robot first, and a Stop in that time is not taken back with the one before it."""
    cells.host.hold("stop", "停", "Stop was pressed.")

    def before(method, path):
        cells.robot.before = lambda method, path: None
        cells.host.hold("stop", "又停", "Stop was pressed again.")

    cells.robot.before = before
    assert cells.host.go_on() == ("又停", "Stop was pressed again.")
    assert "pressed again" in cells.begin().stopped("home")
    assert cells.host.go_on() is None and cells.host.go_on() is None and cells.begin().home()


@pytest.mark.parametrize("told", [True, False])
def test_something_else_moves_the_arm(cells, told):
    cells.goto("left", by=(0.0, 0.0, 0.01))
    cells.robot.move("right", (0.3, -0.3, 0.2))
    if told:  # within a cell, or between two
        assert "moved the right arm" in cells.stopped("goto", "left", by=(0.0, 0.0, 0.01))
    cells.begin()
    assert cells.host.held["by"] == "stop" and "Something else has moved the right arm" in cells.host.held["en"]
    assert "press Go on" in cells.stopped("goto", "left", by=(0.0, 0.0, 0.01))
    cells.host.go_on()
    assert cells.begin().goto("right", by=(0.0, 0.0, 0.01)).ok
    assert np.allclose(cells.robot.arms["right"]["xyz"], (0.3, -0.3, 0.21))


def test_another_program_works_with_it(slow):
    slow.robot.execution = {"state": "running", "id": "theirs", "progress": 0.1}
    assert "another program" in slow.stopped("goto", "left", by=(0.0, 0.0, 0.01))
    assert not slow.robot.executed and slow.robot.cancel_epoch == 0  # it is not ours to stop


def test_a_motion_whose_place_another_has_taken(slow):
    give = slow.meanwhile("goto", "left", (0.35, 0.1, 0.2))
    until(lambda: slow.robot.execution["state"] == "running")
    with slow.robot.lock:
        slow.robot.stopped.set()
    until(lambda: slow.robot.execution["state"] != "running")
    slow.robot.execution = {"state": "completed", "id": "theirs", "execution_time_s": 1.0}
    out = give()
    if slow.host.held:  # unless our own end was seen before it
        assert "lost the motion" in str(out) or "at the robot itself" in str(out)
    assert isinstance(out, Stop)


def test_a_motion_that_fails(cells):
    cells.robot.fail_at = 0.5
    why = cells.stopped("goto", "left", by=(0.1, 0.0, 0.0))
    assert "关节 3 跟踪误差超限" in why and cells.host.held["by"] == "fault"
    assert "press Go on" in cells.begin().stopped("home")
    assert cells.host.go_on() is None
    here = cells.robot.arms["left"]["xyz"]
    move = cells.begin().goto("left", by=(0.0, 0.0, 0.01))  # on from where it stopped, not from where it was to go
    assert move.ok and np.allclose(move.target, np.add(here, (0.0, 0.0, 0.01)))


def test_no_motion_goes_on_unattended(slow):
    """Whatever goes wrong here while it is followed, it is stopped."""
    give = slow.meanwhile("goto", "left", (0.45, 0.1, 0.1))
    until(lambda: slow.robot.execution["state"] == "running")

    def changed():
        raise RuntimeError("a mistake of ours")

    slow.host.changed = changed
    assert isinstance(give(), RuntimeError)
    assert slow.robot.execution["state"] == "cancelled" and slow.host.running is None and slow.motions[-1] is None


def test_a_motion_that_the_service_stopped_by_itself(slow):
    """Not somebody's Stop: the service did not hear us any more."""
    slow.robot.ending = {"unfollowed_s": 3.0}
    give = slow.meanwhile("goto", "left", (0.45, 0.1, 0.1))
    until(lambda: slow.robot.execution["state"] == "running")
    slow.robot.stopped.set()
    assert "lost for more than 3 s" in str(give()) and slow.host.held["by"] == "fault"
    assert "3 秒" in slow.host.held["zh"] and "press Go on" in slow.host.held["en"]


@pytest.mark.parametrize("blocked", ["read_only", "disabled", "simulated", "restore_off", "busy"])
def test_urai_takeover_requires_available_robot(cells, blocked):
    robot = cells.robot
    robot.arms["right"]["ctrl_mode"] = "TEACHING_MODE(0x2)"
    if blocked != "simulated":
        robot.name = "AgileX PiPER-X dual arm"
    robot.motion_allowed = blocked != "read_only"
    robot.arms["left"]["enabled"] = blocked != "disabled"
    if blocked == "busy":
        robot.execution["state"] = "running"
    status = robot.status
    robot.status = lambda body=None: {**status(), "auto_prepare": {"restore_can": blocked != "restore_off"}}
    assert cells.host.go_on(takeover=True)
    assert not robot.drafts and not robot.executed


def test_stop_during_urai_takeover(cells):
    robot = cells.robot
    robot.arms["left"]["ctrl_mode"] = "TEACHING_MODE(0x2)"
    robot.name = "AgileX PiPER-X dual arm"
    status = robot.status
    robot.status = lambda body=None: {**status(), "auto_prepare": {"restore_can": True}}
    robot.plan_s = 2
    out = []
    thread = threading.Thread(target=lambda: out.append(cells.host.go_on(takeover=True)))
    thread.start()
    until(lambda: robot.execution["state"] == "planning")
    cells.host.stop()
    thread.join(4)
    assert out[0] and cells.host.held and robot.cancel_epoch and not robot.executed


def test_an_arm_that_is_not_ready(cells):
    cells.robot.arms["left"]["ctrl_mode"] = "TEACHING"
    assert "by hand" in cells.stopped("goto", "right", by=(0.0, 0.0, 0.01))
    trouble = cells.host.go_on()
    assert trouble and "TEACHING" in trouble[1] and cells.host.held["by"] == "fault"
    cells.robot.arms["left"].update(ctrl_mode="CAN_CTRL(0x1)", enabled=False)
    assert "(not enabled)" in cells.host.go_on()[1]
    cells.robot.arms["left"]["mode"] = "UserStopped"
    assert all("UserStopped" in text for text in cells.host.go_on())
    cells.robot.arms["left"]["enabled"] = True
    assert cells.host.go_on() is None and cells.begin().goto("right", by=(0.0, 0.0, 0.01)).ok


# -- the connection ----------------------------------------------------------------------------------
def breaks(robot, path, error, times=1):
    """The connection breaks at the next requests for ``path``."""
    left = [times]

    def before(method, at):
        if at == path and method != "GET" and left[0] > 0:
            left[0] -= 1
            raise error

    robot.before = before


@pytest.mark.parametrize("error, begun", [(F.Broken(), 0), (F.BrokenAfter(), 1)])
def test_the_start_of_a_motion_gets_no_answer(slow, error, begun):
    """It may have begun or not: it is stopped, never sent a second time, and somebody looks before the next."""
    breaks(slow.robot, "/api/execute", error)
    assert "the connection to the robot broke" in slow.stopped("goto", "left", (0.45, 0.1, 0.1))
    assert len(slow.robot.executed) == begun and slow.robot.execution["state"] != "running"
    assert slow.robot.arms["left"]["xyz"][0] < 0.3 and slow.host.running is None
    sent = [r for r in slow.robot.requests if r["path"] == "/api/execute"]
    assert len(sent) == 1
    assert slow.host.held["by"] == "fault" and "press Go on" in slow.begin().stopped("home")
    assert slow.host.go_on() is None and slow.begin().goto("left", by=(0.0, 0.0, 0.01)).ok


def test_a_plan_gets_no_answer(cells):
    breaks(cells.robot, "/api/preview", F.Broken())
    text = cells.failed("RobotError", "goto", "left", by=(0.0, 0.0, 0.01))
    assert "does not answer" in text and text.endswith("nothing moved") and not cells.robot.executed
    assert cells.goto("left", by=(0.0, 0.0, 0.01)).ok


def test_the_link_is_gone_during_a_motion(slow):
    """The motion is followed until the service can be heard again: no cell goes on without knowing."""
    give = slow.meanwhile("goto", "left", (0.30, 0.1, 0.25))
    until(lambda: slow.robot.execution["state"] == "running")
    gone = [True]

    def before(method, path):
        if gone[0]:
            raise F.Broken()

    slow.robot.before = before
    until(lambda: slow.host.lost)
    until(lambda: slow.robot.execution["state"] == "completed")
    with pytest.raises(AssertionError, match="the call goes on"):
        give(0.5)
    slow.host.stop()  # it does not get through either
    assert slow.host.lost and slow.host.running
    gone[0] = False
    move = give()
    assert move.ok and not slow.host.lost and slow.host.running is None  # it had come to its end long before
    slow.stopped("state")


def test_reading_is_asked_again(cells):
    dropped = []

    def before(method, path):
        if path == "/api/harness/observe" and not dropped:
            dropped.append(path)
            raise F.Broken()

    cells.robot.before = before
    assert cells.image("head").shape == (F.HEIGHT, F.WIDTH, 3) and dropped


def test_what_takes_too_long_is_not_asked_again(cells, monkeypatch):
    """Whoever pressed Stop hears soon that the robot does not answer."""
    monkeypatch.setattr("skyrua.real.client.QUICK_S", 0.2)
    asked = []

    def before(method, path):
        asked.append(path)
        time.sleep(0.6)

    cells.robot.before = before
    with pytest.raises(NoAnswer) as caught:
        cells.client.state()
    assert caught.value.late and asked == ["/api/state"]


def test_a_service_that_only_reads(cells):
    cells.robot.motion_allowed = False
    cells.begin()
    assert "read and plan only" in cells.failed("NotExecuted", "goto", "left", by=(0.0, 0.0, 0.01))
    assert cells.goto("left", by=(0.0, 0.0, 0.01), dry_run=True).reached and not cells.robot.executed


def test_the_token():
    robot = F.FakeUrai(token="s3cret")
    url = robot.serve()
    with pytest.raises(ServiceError) as refused:
        Client(url).state()
    assert refused.value.status == 401
    assert Client(url, "s3cret").state()["backend"]["name"] == robot.name
    with pytest.raises(NoAnswer):
        Client("http://127.0.0.1:9").state()
    for wrong in ("127.0.0.1:7860", "ftp://robot", "http://"):
        with pytest.raises(ValueError, match="not the address"):
            Client(wrong)
