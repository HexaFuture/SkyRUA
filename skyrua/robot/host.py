"""The host side of ``robot.*``: owns the motion driver and the cameras.

``dispatch`` is what the kernel calls for every robot call a cell makes.  Arguments come from the
sandbox: they are checked here, and errors the player should see come back as
:class:`~skyrua.kernel.host.CallFailed`.  When the episode ends during a call, the call answers
:class:`~skyrua.kernel.host.Stop` and so does every later one.
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np

from ..errors import Refused
from ..kernel.host import CallFailed, Stop
from ..motion.chain import slide
from ..motion.driver import Driver, EpisodeOver, MotionError, display_angles
from ..state import CAMERAS, Snapshot, parse_obs
from ..vision import overlay
from ..vision.cameras import cameras_for, check_cam
from ..vision.spots import to_world
from ..vision.surfaces import Surfaces
from ..world import ARMS, SECONDS_PER_ACTION
from ..xpl.bridge import Bridge
from . import results as R

#: The calls a cell may make.
CALLS = frozenset({"goto", "gripper", "home", "wait", "to_world", "to_pixel", "task", "state", "image", "look",
                   "camera"})


def describe_verdict(verdict: dict | None) -> str:
    if (verdict or {}).get("abandoned"):
        return "the evaluation stopped this episode"
    return "the episode is over"


class RobotHost:
    def __init__(self, bridge: Bridge, first: Snapshot, *, log: Callable[[dict], None] | None = None,
                 attach: Callable[[str, np.ndarray, str], None] | None = None,
                 on_step: Callable[[int, dict, dict], None] | None = None):
        self.bridge = bridge
        self.snap = first
        #: per camera, the snapshot of the latest picture the player has seen (the start pictures, then those
        #: robot.look attached to earlier cells): to_world checks picked pixels against it
        self.shown: dict[str, Snapshot] = dict.fromkeys(first.images, first)
        self.looked: dict[str, Snapshot] = {}
        self.log = log or (lambda event: None)
        self.attach = attach or (lambda kind, image, caption: None)
        self.on_step = on_step or (lambda seq, obs, action: None)
        self.driver = Driver(self, first, log=self.log)
        self.surfaces = Surfaces(self)
        self.verdict: dict | None = None

    def over(self) -> bool:
        """Whether the episode has ended."""
        return self.verdict is not None or self.bridge.over

    def over_reason(self) -> str:
        if self.verdict is None:
            self.verdict = self.bridge.verdict or {}
        return describe_verdict(self.verdict)

    # -- the driver's link to the simulator ------------------------------------------------------
    def act(self, action: dict) -> Snapshot:
        seq, obs = self.bridge.act(action)
        self.snap = parse_obs(obs, seq, step=self.bridge.actions_out)
        self.on_step(seq, obs, action)
        return self.snap

    # -- dispatch ----------------------------------------------------------------------------------
    def dispatch(self, name: str, args: tuple, kwargs: dict) -> Any:
        if self.over():
            raise Stop(self.over_reason())
        if name not in CALLS:
            raise CallFailed("RobotError", f"robot has no '{name}'")
        start_step = self.snap.step
        try:
            return getattr(self, "_" + name)(*args, **kwargs)
        except EpisodeOver as exc:
            # name the call it ended in
            self.verdict = exc.verdict or {}
            end = self.bridge.actions_out
            into = end - (start_step or 0)
            self.log({"kind": "verdict", "during": name, "step": end, "into": into})
            raise Stop(f"{self.over_reason()} (during robot.{name}(), {into} steps into it)") from None
        except R.NotFound as exc:
            raise CallFailed("NotFound", str(exc)) from None
        except (MotionError, Refused) as exc:
            raise CallFailed("ValueError", str(exc)) from None
        except TypeError as exc:
            if "argument" in str(exc):
                raise CallFailed("TypeError", f"robot.{name}: {exc}") from None
            raise

    # -- motion ------------------------------------------------------------------------------------
    def _goto(self, arm, xyz=None, *, by=None, pitch=None, yaw=None, roll=None, grip=None, path="auto",
              dry_run=False, contact=False, gentle=False):
        spec = dict(xyz=None if xyz is None else point_of(xyz), by=by, pitch=_num(pitch, "pitch"),
                    yaw=_num(yaw, "yaw"), roll=_num(roll, "roll"), grip=grip, path=path, contact=bool(contact),
                    gentle=bool(gentle))
        if dry_run:  # True, or an earlier dry run to go on from (Driver.chain_goto)
            return self.driver.chain_goto(arm, _after(dry_run), **spec)
        move = self.driver.goto(arm, **spec)
        if not move.moved:
            # refused: the cell stops here (unless it catches NotExecuted), so that its next motions
            # do not run from the wrong place
            raise CallFailed("NotExecuted", str(move))
        if self.driver.carrying(arm):
            move.held_m = self._width_held(arm)
        # the same when the move ran but something stopped it, or what it held slipped out
        if move.halt == "Dropped":
            rest = ("the rest of the motion and the cell were skipped - look where it went" if move.skipped else
                    "the rest of the cell was skipped so you can look")
            raise CallFailed("Dropped", f"{move}\n{rest}")
        if move.halt == "Blocked":
            raise CallFailed("Blocked", f"{move}\nthe move ran; the rest of the cell was skipped so you can look")
        return move

    def _width_held(self, arm: str) -> float:
        """The gap between the pads of a hand that holds something (m)."""
        return round(self.driver.rig.gripper.gap(float(self.snap.arms[arm].gripper), True), 4)

    def _gripper(self, arm, opening, dry_run=False):
        if dry_run:
            return self.driver.chain_gripper(arm, opening, _after(dry_run))
        grip = self.driver.gripper(arm, opening)
        # an open that left the fingers on what they held (the lift that follows would take it along), or a
        # close on the open fingertips' rest
        if grip.halt == "Blocked":
            raise CallFailed("Blocked", f"{grip}\nthe rest of the cell was skipped so you can look")
        return grip

    def _home(self, arm="both"):
        return self.driver.home(arm)

    def _wait(self, n):
        try:
            n = int(n)
        except (TypeError, ValueError, OverflowError):
            raise Refused("wait(n): n is a whole number of steps, 1..200") from None
        return R.Waited(steps=self.driver.wait(n), step_s=SECONDS_PER_ACTION, steps_used=self.snap.step)

    # -- geometry ----------------------------------------------------------------------------------
    def _to_world(self, cam, xy, *, z=None, pair=None):
        return to_world(self, cam, xy, z=z, pair=pair)

    def _to_pixel(self, xyz, cam="head"):
        px = cameras_for(self.snap)[check_cam(cam)].pixel(point_of(xyz))
        return None if px is None else (round(px[0], 1), round(px[1], 1))

    # -- reading ---------------------------------------------------------------------------------
    def _task(self):
        start = {}
        for arm in ARMS:
            pose = self.driver.start_pose[arm]
            start[arm] = (tuple(round(float(v), 3) for v in pose[:3, 3]), display_angles(pose[:3, :3]))
        return R.TaskInfo(instruction=self.snap.instruction, step=self.snap.step, start=start)

    def _state(self):
        arms = {}
        for arm in ARMS:
            reading = self.snap.arms[arm]
            pose = slide(reading.flange, self.driver.rig.grasp_reach)
            dist, turn = self.driver.home_offset(arm)
            holding = self.driver.holding(arm)
            arms[arm] = R.ArmStatus(arm=arm, at=tuple(round(float(v), 4) for v in pose[:3, 3]),
                                    angles=display_angles(pose[:3, :3]), gripper=round(float(reading.gripper), 3),
                                    goal=float(self.driver.grip_goal[arm]), holding=holding,
                                    joints=tuple(round(float(v), 4) for v in reading.joints),
                                    home_dist_m=dist, home_turn_deg=turn,
                                    width_m=self._width_held(arm) if holding is True else None)
        return R.Status(step=self.snap.step, arms=arms)

    def _image(self, cam="head"):
        cam = check_cam(cam)
        image = self.snap.images.get(cam)
        if image is None:
            raise Refused(f"no {cam} picture in the latest observation")
        return image.copy()

    def _camera(self, cam="head"):
        return cameras_for(self.snap)[check_cam(cam)].info()

    def _look(self, cams="head", *, grid=False, marks=None, crop=None, zoom=None, tile=False, note=None):
        names = list(CAMERAS) if cams in ("all", None) else [cams] if isinstance(cams, str) else list(cams)
        names = [check_cam(c) for c in names]
        if not names:
            raise Refused("look: name at least one camera")
        if crop is not None and len(names) > 1:
            raise Refused("look: crop applies to one camera at a time")
        models = cameras_for(self.snap)
        rendered, notes = [], []
        for cam in names:
            image = self.snap.images.get(cam)
            if image is None:
                notes.append(f"no {cam} picture")
                continue
            img, more = overlay.render(image, cam=cam, grid=bool(grid), marks=marks, crop=crop, zoom=zoom,
                                       project=lambda p, c=models[cam]: c.pixel(point_of(p)))
            rendered.append((cam, img))
            notes += more
        if not rendered:
            raise Refused("look: none of those pictures is available")
        self.looked.update(dict.fromkeys((c for c, _ in rendered), self.snap))
        extras = [w for w, on in (("grid", grid), ("marks", marks), ("crop", crop)) if on]
        extra = f" ({', '.join(extras)})" if extras else ""
        what = ", ".join(c for c, _ in rendered) + extra
        end = f" — {note}" if note else ""
        side_by_side = bool(tile) and len(rendered) > 1
        if side_by_side:
            self.attach("look", overlay.side_by_side([im for _, im in rendered]), f"look: {what}{end} (side by side)")
        else:
            for cam, img in rendered:
                self.attach("look", img, f"look: {cam}{extra}{end}")
        return R.Picture(cams=[c for c, _ in rendered], what=what + (", side by side" if side_by_side else ""),
                         notes=notes)

    def cell_seen(self) -> None:
        """The results of a cell, with the pictures robot.look took in it, have reached the player."""
        self.shown.update(self.looked)
        self.looked = {}
        self.driver.new_cell()


def _after(dry_run) -> int | None:
    """goto's or gripper's dry_run: None (True: from where the robot is) or the id of the earlier
    dry run to go on from (a Move of goto(..., dry_run=...) or a PlannedGrip of gripper(..., dry_run=...))."""
    if isinstance(dry_run, (bool, int, float, np.bool_, np.number)):
        return None
    if isinstance(dry_run, (R.Move, R.PlannedGrip)):
        if not dry_run.dry_run:
            raise Refused("dry_run takes True or the result of an earlier dry run; this Move ran")
        if not dry_run.reached:
            raise Refused("that dry run was NOT reachable: there is nothing to go on from - change it first")
        if dry_run.chain is None:
            raise Refused("that dry run cannot be gone on from: make it again")
        return int(dry_run.chain)
    raise Refused("dry_run takes True or the result of an earlier dry run (a Move of goto(..., dry_run=...) or a "
                  "Grip of gripper(..., dry_run=...))")


def point_of(value) -> np.ndarray:
    """A world point from a tuple, an array, a Spot or an arm's status (its grasp point)."""
    if isinstance(value, R.Spot):
        if value.xyz is None:
            raise R.NotFound(f"the Spot has no world point: {value.warning}")
        value = value.xyz
    elif isinstance(value, R.ArmStatus):
        value = value.at
    try:
        p = np.asarray(value, float).reshape(-1)
    except (TypeError, ValueError):
        raise Refused("a world point is three numbers (x, y, z) in metres") from None
    if p.size != 3 or not np.all(np.isfinite(p)):
        raise Refused("a world point is three numbers (x, y, z) in metres")
    return p


def _num(v, name: str):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Refused(f"{name} is a number of degrees") from None
    if not math.isfinite(f):
        raise Refused(f"{name} is a number of degrees")
    return f
