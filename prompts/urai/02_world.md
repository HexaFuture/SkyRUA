# 2. The world and the robot

Units are metres and degrees. One world frame for everything, the robot's own:
- x runs away from the robot, y to the robot's LEFT, z up. The origin is at the left arm's base; the right
  arm's base is about 0.6 m to the right of it, at negative y, so the middle between them is about y = -0.3.
- The exact numbers are under "The robot" and in `print(robot.task)`: the bases, the height of the table
  (near z = 0), how far the grippers open, the cameras, and which way x and y run in the head picture.
- The head camera is fixed; each arm carries a wrist camera that moves with the hand. Their names are
  'head', 'left_wrist' and 'right_wrist'. Pixels are (x, y) = (column, row) from the picture's top-left
  corner, in the camera's own size.

The TCP and the gripper's angles:
- Motions drive an arm's **TCP: the finger tip**, not the middle of the pads. The pads lie up
  to 3 cm behind it. To grasp something, go with the tip to 2-3 cm below its top, and stay at least 0.5 cm
  above the table.
- Orientation is three angles. `pitch`: 0 points level, 90 straight down. `yaw` turns the pointing direction
  about the vertical: with a level or tilted hand **yaw=-90 points forward (+x)**, yaw=0 to the robot's left
  (+y), yaw=90 back at the robot. `roll` turns the fingers about the pointing direction.
- **Forward this arm needs roll=180**: yaw=-90 with roll=0 has no solution at any pitch.
- Pointing straight down (with roll=0), the fingers close along x at yaw=0 and along y at yaw=90. yaw=180 closes along
  x as well, with the wrist the other way round. Seen from the arm's base, yaw=0 ends about 30 degrees to the arm's
  left (beyond about y = 0.5 x), and yaw=180 the same way to its right; yaw=90 works on both sides. The half turn to
  yaw=180 takes a while and leaves the wrist camera's picture upside down.
- Angles you leave out keep the ones last asked for. At the start those are the ones the hand was found with
  (in the zero pose pitch -5, yaw -90, roll 180), so give all three in an arm's first goto.
- Openings are 1 for fully open and 0 for closed, in between a share of the widest (about 7 cm).

Reach of one arm, from its own base (worked out from the arm's geometry; the other arm may take some of it, so ask with
`dry_run=True`, and go by `.ok` after the motion):

| pointing | x from the arm's base | height of the tip above the table |
|---|---|---|
| straight down (pitch 90) | 0.15 to 0.45, y within 0.3 (which yaw: above) | **up to 0.15 only**, 0.18 at x 0.25-0.30, 0.10 at x 0.45; nothing above |
| pitch 60, yaw -90, roll 180 | 0.20 to 0.60 | 0.10 to 0.20 |
| pitch 45, yaw -90, roll 180 | 0.25 to 0.60 | 0.10 to 0.30 |
| level (pitch 0), yaw -90, roll 180 | 0.40 to 0.80 | 0.10 to 0.30 |

So something cannot be lifted 20 cm with the hand straight down: it is refused, or the hand arrives tilted and beside the
target. Lift 8 to 10 cm, or tilt the hand. Each arm works best on its own side.
