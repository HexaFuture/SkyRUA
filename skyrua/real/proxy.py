"""The ``robot`` that the cells see on a real robot: the calls of :mod:`skyrua.robot.proxy`, as a service carries them out.

Units: metres, degrees.  Positions are in the service's world frame, z up, and of the arm's TCP: ``robot.task`` says
where the bases and the table top are.  Pixels are (x, y) = (column, row) from the top-left corner.
"""

from __future__ import annotations

from ..robot import proxy


class _Robot:
    __init__ = proxy.Robot.__init__

    def wait(self, n):
        """Hold everything still for n steps (one step = 0.04 s), n <= 200."""
        return self._call("wait", (n,), {})

    def to_world(self, cam, xy, *, z=None, pair=None):
        """The world point seen at pixel ``xy`` of camera ``cam``, in a new picture.

        Default: the surface under the pixel, from the camera's depth; where none was measured the Spot has no point
        (xyz None, a warning).
        z=0.05: where the pixel's ray meets the plane z = 0.05.
        pair=(cam2, (x2, y2)): triangulate with the same point seen in a second camera.
        Returns a Spot (.xyz, .source, .warning).
        """
        return self._call("to_world", (cam, xy), dict(z=z, pair=pair))

    @property
    def task(self):
        """The goal, and the robot: its world frame, table height, bases, gripper openings, cameras, start pose."""
        return self._call("task", (), {})


class TwoArms(_Robot):
    def goto(self, arm, xyz=None, *, by=None, pitch=None, yaw=None, roll=None, hand_by=None, hand_turn=None, grip=None,
             path="auto", dry_run=False, contact=False, gentle=False):
        """Move an arm's TCP (by default the finger tips) to ``xyz`` with the given angles, and hold it there.

        arm: 'left' or 'right'.  xyz: world point; ``by=(dx, dy, dz)`` moves relative to it (or to the current point when
        xyz is None).  pitch/yaw/roll (degrees) left out keep the ones last asked for: pitch 90 points the fingers
        straight down, 0 level; yaw turns them about the vertical (at pitch 90, yaw 0 closes the fingers along world x, yaw
        90 along y; level, yaw -90 points forward (+x), with roll=180, and yaw 0 to the robot's left); roll turns them about
        the pointing direction.
        hand_by=(forward, left, up) in metres and hand_turn=(about forward, about left, about up) in degrees move along and
        about the hand's own axes instead, as last asked: forward is where the fingers point, left lies along the closing
        line, up completes them.  Up is the world's up only for a level hand at roll 0: with roll=180 it points down (and left
        to the right), with the hand straight down it is level.  To lift, use by=(0, 0, dz).  hand_turn turns about the TCP, at
        most 170 degrees; together, the shift is along the axes before the turn.  They go without xyz, by, pitch, yaw and roll.
        grip: an opening ('open', 'close' or 0..1) the gripper starts moving to as the motion starts - let go of a held
        object with gripper() once there.  path: 'auto' (a straight line, else a joint swing that stays within 3 cm of it),
        'line', or 'swing' (any joint swing: see that the way is clear).  dry_run=True only plans: nothing moves, and a pose
        that cannot be reached is reported instead of raised; a plan may end a little off the target (the dry run says how far
        the service lets it), so .ok after the motion decides.  gentle=True: at most 0.05 m/s, for the last centimetres before
        a contact.  contact changes nothing here: no goto feels for one, and the robot's own checks stop an arm that is held up.
        Returns a Move (.ok: within 5 mm and 2 degrees, .at, .angles, .err_mm, .steps).  What cannot be planned raises
        NotExecuted: nothing moves.  A motion that ends on the way ends the cell, and the robot is held until somebody has
        looked and pressed Go on."""
        return self._call("goto", (arm, xyz), dict(by=by, pitch=pitch, yaw=yaw, roll=roll, hand_by=hand_by, hand_turn=hand_turn,
                                                   grip=grip, path=path, dry_run=dry_run, contact=contact, gentle=gentle))

    def gripper(self, arm, opening):
        """Open or close a gripper: 'open', 'close' or 0..1 (1 = fully open).  Returns a Grip (.opening, .width_m, .holding:
        True, False, or None when the fingers did not close).  Closing keeps squeezing until changed."""
        return self._call("gripper", (arm, opening), {})

    def both(self, left=None, right=None, *, together=False):
        """Move both arms at once, in one plan that keeps them clear of each other.

        left, right: a dict of goto's arguments without dry_run, e.g. dict(xyz=(x, y, z), pitch=90), dict(by=(0, 0, 0.1)),
        or dict(grip='close') for its gripper alone; leave one out to move one arm.  together=True: both also end at the
        same moment, the shorter motion slowed - for two hands on one thing.  If either cannot be planned, NotExecuted:
        nothing moves.  Whatever stops one arm stops both.  Returns a Both (.left, .right: a Move or a Grip each, .steps)."""
        return self._call("both", (), dict(left=left, right=right, together=together))

    def home(self, arm="both"):
        """Return an arm, or both, to where it stood when the session began, by a swing of the joints.  It does not lift by itself:
        raise the hand first, by=(0, 0, 0.08).  The gripper stays as it is.  Returns a Homing."""
        return self._call("home", (arm,), {})

    def state(self):
        """Both arms now: TCP, angles, joints (radians), gripper opening and holding, distance from home; the steps used."""
        return self._call("state", (), {})

    def to_pixel(self, xyz, cam="head"):
        """Pixel (x, y) where world point ``xyz`` appears in ``cam``, or None if out of view."""
        return self._call("to_pixel", (xyz, cam), {})

    def image(self, cam="head"):
        """The current RGB picture of a camera as a numpy array (H, W, 3), uint8."""
        return self._call("image", (cam,), {})

    def look(self, cams="head", *, grid=False, marks=None, crop=None, zoom=None, tile=False, note=None):
        """Attach the current picture(s) to this cell's result, so you can see them.

        cams: a camera name or a list ('head', 'left_wrist', 'right_wrist'); 'all' = the three.  grid=True: coordinate grid
        with pixel labels.  marks: points to draw, each (x, y) or (x, y, 'label'), or world points as ('world', (x, y, z),
        'label').  crop=(x0, y0, x1, y1) and zoom (e.g. 3): enlarge a region; labels keep the full picture's pixel
        coordinates.  tile=True: the cameras side by side in one picture."""
        return self._call("look", (cams,), dict(grid=grid, marks=marks, crop=crop, zoom=zoom, tile=tile, note=note))

    def camera(self, cam="head"):
        """Camera model: intrinsic matrix (.k), picture size, pose in the world now."""
        return self._call("camera", (cam,), {})

    def __repr__(self) -> str:
        return "robot: goto, gripper, both, home, wait | to_world, to_pixel | task, state, image, look, camera"


class OneArm(_Robot):
    """One arm, so no call names it; two cameras, 'external' (fixed) and 'wrist'."""

    def goto(self, xyz=None, *, by=None, pitch=None, yaw=None, roll=None, hand_by=None, hand_turn=None, grip=None, path="auto",
             dry_run=False, contact=False, gentle=False):
        """Move the TCP (the gripping centre between the fingers) to ``xyz`` with the given angles, and hold it there.

        xyz: world point; ``by=(dx, dy, dz)`` moves relative to it (or to the current point when xyz is None).
        pitch/yaw/roll (degrees) left out keep the ones last asked for: pitch 90 points the fingers straight down, 0 level;
        yaw turns them about the vertical (at pitch 90, yaw 0 closes the fingers along world x, yaw 90 along y; level, yaw -90
        points forward (+x) and yaw 0 to the robot's left); roll turns them about the pointing direction.
        hand_by=(forward, left, up) in metres and hand_turn=(about forward, about left, about up) in degrees move along and
        about the hand's own axes instead, as last asked: forward is where the fingers point, left lies along the closing
        line, up completes them.  Up is the world's up only for a level hand at roll 0: it leans forward with a tilted hand and is
        level with the hand straight down.  To lift, use by=(0, 0, dz).  hand_turn turns about the TCP, at most 170 degrees.
        They go without xyz, by, pitch, yaw and roll.
        grip: an opening ('open', 'close' or 0..1) the hand goes to before the arm starts - let go of a held object with
        gripper() once there.  path: 'auto' (a straight line, else a joint swing that stays within 3 cm of it), 'line', or
        'swing' (any joint swing: see that the way is clear).  dry_run=True only plans: nothing moves, and a pose that cannot
        be reached is reported instead of raised.  gentle=True: at most 0.03 m/s, for the last centimetres before a contact.
        contact changes nothing here: no goto feels for one, and the robot's own reflex stops it in a collision.
        Returns a Move (.ok: within 5 mm and 2 degrees, .at, .angles, .err_mm, .steps).  What cannot be planned raises
        NotExecuted: nothing moves.  A motion that ends on the way ends the cell, and the robot is held until somebody has
        looked (after a collision: recovered it) and pressed Go on."""
        return self._call("goto", ("arm", xyz), dict(by=by, pitch=pitch, yaw=yaw, roll=roll, hand_by=hand_by, hand_turn=hand_turn,
                                                     grip=grip, path=path, dry_run=dry_run, contact=contact, gentle=gentle))

    def gripper(self, opening):
        """Open or close the hand: 'open', 'close' or 0..1 (1 = fully open).  Returns a Grip (.opening, .width_m, .holding:
        True, False, or None when the fingers did not close).  Closing stops at what it meets and keeps squeezing it."""
        return self._call("gripper", ("arm", opening), {})

    def home(self):
        """Return to where the arm stood when the session began, by a swing of the joints.  It does not lift by itself: raise the
        hand first, by=(0, 0, 0.10).  The fingers stay as they are.  Returns a Homing."""
        return self._call("home", ("arm",), {})

    def state(self):
        """The arm now: TCP, angles, joints (radians), opening and holding, distance from home."""
        return self._call("state", (), {})["arm"]

    def to_pixel(self, xyz, cam="external"):
        """Pixel (x, y) where world point ``xyz`` appears in ``cam``, or None if out of view."""
        return self._call("to_pixel", (xyz, cam), {})

    def image(self, cam="external"):
        """The current RGB picture of a camera as a numpy array (H, W, 3), uint8."""
        return self._call("image", (cam,), {})

    def look(self, cams="external", *, grid=False, marks=None, crop=None, zoom=None, tile=False, note=None):
        """Attach the current picture(s) to this cell's result, so you can see them.

        cams: 'external', 'wrist', or 'all'.  grid=True: coordinate grid with pixel labels.  marks: points to draw, each (x, y)
        or (x, y, 'label'), or world points as ('world', (x, y, z), 'label').  crop=(x0, y0, x1, y1) and zoom (e.g. 3):
        enlarge a region; labels keep the full picture's pixel coordinates.  tile=True: side by side in one picture."""
        return self._call("look", (cams,), dict(grid=grid, marks=marks, crop=crop, zoom=zoom, tile=tile, note=note))

    def camera(self, cam="external"):
        """Camera model: intrinsic matrix (.k), picture size, pose in the world now."""
        return self._call("camera", (cam,), {})

    def __repr__(self) -> str:
        return "robot: goto, gripper, home, wait | to_world, to_pixel | task, state, image, look, camera"
