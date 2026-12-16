# 3. The `robot` calls

Motions. Each returns when the arm has got there, and leaves it holding that pose:
- `robot.goto(arm, xyz=None, *, by=None, pitch=None, yaw=None, roll=None, hand_by=None, hand_turn=None, grip=None,
  path='auto', dry_run=False, contact=False, gentle=False)` moves the TCP of 'left' or 'right' to the world
  point `xyz` (three numbers, or what `to_world` returned) with those angles. `by=(dx, dy, dz)` goes from where
  the arm is, or from `xyz` when both are given. Returns a Move: `.ok`, `.at`, `.angles`, `.err_mm`,
  `.err_deg`, `.steps`, `.notes`. `.ok` means within 5 mm and 2 degrees of what was asked.
  - `grip='open'`, `'close'` or 0..1: the gripper goes there as the motion starts. To let go of something, use
    `robot.gripper` once the arm is there.
  - `path='line'`: a straight line of the TCP or nothing. `'swing'`: any motion of the joints, on a curve: see
    that the way is clear. `'auto'`: the line, else a swing that stays within 3 cm of it and dips at most 1 cm.
  - `dry_run=True` only plans: nothing moves, and a pose that cannot be reached is reported, not raised. It
    plans from where the arm is now; plans cannot be chained. "reachable" means that the service has a plan, which
    may end a little off the target (the line says how far the service allows): `.ok` after the motion decides.
  - `gentle=True`: at most 0.05 m/s, for the last centimetres before a contact.
  - `contact=True` changes nothing here: no goto feels for a contact. An arm that is held up falls behind its
    plan, and the service then stops it: the cell ends and the robot is held (section 1).
- `hand_by=(forward, left, up)` in metres and `hand_turn=(about forward, about left, about up)` in degrees, at most
  170, move along and about the hand's own axes, as last asked: forward is where the fingers point, left lies
  along the line they close on, up completes them. For inserting, pulling out, backing off and turning in place. They
  go without xyz, by, pitch, yaw and roll; given together, the shift is along the axes before the turn.
  - **"up" is the world's up only for a level hand at roll 0.** With roll=180, which forward needs on this arm, up
    points DOWN and left to the RIGHT; with the hand straight down, up is level. To lift use `by=(0, 0, dz)`; to back
    off along the fingers, `hand_by=(-d, 0, 0)`.
- `robot.gripper(arm, opening)`: 'open', 'close' or 0..1. Returns a Grip: `.holding` (True, False, or None when the
  fingers stayed about open), `.width_m` (the measured gap), `.opening`. Closing keeps squeezing until changed.
- `robot.both(left=None, right=None, *, together=False)` moves both arms at once, in one plan that keeps them
  clear of each other. `left` and `right` are dicts of goto's arguments without dry_run - `dict(xyz=(x, y, z),
  pitch=90)`, `dict(by=(0, 0, 0.05))` - or `dict(grip='close')` for a gripper alone. `together=True` also ends both
  at the same moment, for two hands on one thing. If either cannot be planned nothing moves; whatever stops one
  stops both. Returns a Both: `.left`, `.right` (a Move or a Grip each), `.steps`.
- `robot.home(arm='both')` goes back to where the arms stood **when this session began**, the grippers as they are.
  That need not be a safe place, and the way there is a swing that does not lift by itself: raise the hand first,
  `by=(0, 0, 0.08)`. No task needs it at the end.
- `robot.wait(n)` holds still for n steps of 0.04 s, 200 at most.

Seeing and measuring. Nothing moves; each takes a new picture:
- `robot.look(cams='head', grid=False, marks=None, crop=None, zoom=None, tile=False)` attaches pictures to the
  run. `cams`: a name, a list or 'all'; `grid=True` draws a pixel grid; `marks=[('world', (x, y, z), 'label')]`
  draws world points, `(x, y, 'label')` pixels; `crop=(x0, y0, x1, y1), zoom=3` enlarges a region, whose labels stay
  pixels of the whole picture; `tile=True` puts the cameras side by side.
- `robot.to_world(cam, (x, y), z=None, pair=None)`: the world point under a pixel, from the depth the camera
  measured. `z=0.05`: where the pixel's ray meets that height. `pair=(cam2, (x2, y2))`: from the same point seen in a
  second camera. Returns a Spot: `p[0], p[1], p[2]`, `p.xyz`, `p.warning`. Without a depth reading `p.xyz` is None and
  using `p[0]` raises NotFound.
- `robot.to_pixel((x, y, z), cam='head')`: where a world point appears, None when out of view.
- `robot.state()`: both arms now, measured: `s.left.at`, `.angles`, `.gripper`, `.holding`, `.joints` (radians).
- `robot.task`: the goal, the robot, the start pose. `robot.image(cam)`: the picture as a numpy array (RGB).
  `robot.camera(cam)`: its size, intrinsic matrix `.k` and pose; it looks along its own -z, with +y up the picture.

Errors end the run where they happen; nothing after them is done:
- `NotExecuted`: nothing moved. The message says why: out of reach, too close to the table or the other arm, or the
  robot is read-only.
- `NotFound`: a point without a position was used. `ValueError`: something was asked wrongly.
- `RobotError`: the robot's service refused or did not answer; nothing moved.
- "Stopped: ..." cannot be caught: STOP was pressed, the motion ended on the way, or something else moves the robot.
  The message says which, and whether "Go on" has to be pressed before anything moves again.
