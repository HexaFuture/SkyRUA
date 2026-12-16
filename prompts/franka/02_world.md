# 2. The world and the robot

Units are metres and degrees. One world frame for everything, that of the robot's rig:
- x usually runs away from the robot, y to the robot's LEFT, z up, with the origin at the arm's base.
- The exact numbers are under "The robot" and in `print(robot.task)`: the base, the height of the table, how far the
  gripper opens, the cameras, and which way x and y run in the external camera's picture.
- The camera 'external' is fixed and may look from any side: go by the printed directions. The camera 'wrist' moves with
  the hand. Pixels are (x, y) = (column, row) from the picture's top-left corner, in the camera's own size.

The TCP and the hand's angles:
- Motions drive the **TCP: the point between the finger pads**. The finger tips reach about 1 cm beyond it, so pointing
  straight down the TCP cannot go lower than about 1.5 cm above the table. To grasp something, go with it to 1.5-2 cm
  below the object's top, as far as that limit lets you.
- Orientation is three angles. `pitch`: 0 points level, 90 straight down. `yaw` turns the pointing direction about the
  vertical: with a level or tilted hand **yaw=-90 points forward (+x)**, yaw=0 to the robot's left (+y), yaw=90 back at
  the robot. `roll` turns the fingers about the pointing direction.
- Pointing straight down, the fingers close along x at yaw=0 and along y at yaw=90.
- Angles you leave out keep the ones last asked for. At the start those are the ones the hand was found with (in the
  ready pose pitch 90, yaw 90, roll 0), so give all three in the first goto.
- Openings are 1 for fully open and 0 for closed, in between a share of the widest (8 cm).

Reach, from the base, over a table at the base's height (worked out from the arm's geometry; `dry_run=True` says it for
certain):

| pointing | the TCP reaches |
|---|---|
| straight down (pitch 90) | x 0.20 to 0.80 up to 0.40 above the table (0.75 there); y within 0.7 at x 0.4, within 0.5 at x 0.6 |
| pitch 45, yaw -90 | x 0.35 to 0.90 |
| level (pitch 0), yaw -90 | x 0.40 to 0.90, 0.10 above the table and higher |

The arm has seven joints; the service takes the elbow nearest to where it is now, so the elbow can swing on the way.
