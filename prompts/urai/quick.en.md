## How it works
Write Python in the code box, press Run or Ctrl+Enter. Variables and
functions stay; robot, np, math are there. print what you want to see.
A REAL ROBOT (red band): goto, both, gripper, home and wait move it at
once. Time goes on while you think. STOP or Esc stops it where it is.
First:  print(robot.task); print(robot.state())
        robot.look('all', tile=True)
Try every new pose with dry_run=True. One motion, then look.
A click on the picture moves nothing; it types that point into the code:
   p = robot.to_world('head', (812, 344)); print(p)
Nobody judges it: press Finish and say done or not done.

## Moving (1 step = 0.04 s; a run ends after 10 minutes)
robot.goto('left', (x, y, z), pitch=90, yaw=0, roll=0, grip='open')
   moves the FINGER TIP; angles left out stay as last asked
   grip= opens or closes as it starts     dry_run=True  only plans
   by=(dx, dy, dz)  from where it is      gentle=True   at most 5 cm/s
   path='line'  nothing but a line        path='swing'  a curve will do
   hand_by=(forward, left, up)  hand_turn=(a, b, c)  its own axes,
      whose up is NOT the world's up. To lift: by=(0, 0, dz)
robot.both(left=dict(xyz=..., pitch=90), right=dict(by=(0, 0, 0.05)))
robot.gripper('left', 'close')   'open', 'close' or 0..1
robot.home()     where the arms stood when this session began. It does
   NOT lift by itself: raise the hand first, by=(0, 0, 0.08)
robot.wait(25)   hold still for 25 steps, 1 s (200 at most)

## Seeing (moves nothing)
robot.look('head')   'left_wrist', 'right_wrist', 'all'; grid=True
   crop=(x0, y0, x1, y1), zoom=3  enlarged: pixels are read better there
   marks=[('world', (x, y, z), 'target')]  draws a world point
robot.to_world('head', (x, y))   pixel -> world point, from the depth
   none there (shiny, clear, an edge)?  another pixel, z=height, or
   pair=('left_wrist', (x2, y2))  the same point in a second camera
   a wrist camera's pixel counts only until that hand moves
robot.to_pixel((x, y, z), 'head')   world point -> pixel
robot.state()  hands, grippers       robot.task  the goal and the robot

## What they give back
m = robot.goto(...)      m.ok (within 5 mm, 2 degrees)  m.at  m.err_mm
   a dry run may accept what it then misses by 2 cm: m.ok decides
g = robot.gripper(...)   g.holding (True: got it)  g.width_m  g.opening
p = robot.to_world(...)  p[0], p[1], p[2]  or p.xyz

## Coordinates (its own numbers: under "The robot")
Metres, degrees. x AWAY from the robot, y to its LEFT, z up; table z ~0.
Left base at (0, 0), right base about 0.6 to the right (y = -0.6).
Straight down (pitch 90, roll 0): yaw 0 closes along x, yaw 90 along y.
At the arm's LEFT (y beyond x/2): yaw 180 for yaw 0 (same line), or 90.
FORWARD is yaw=-90, roll=180. yaw=0 with a tilted hand points left.
Opens to 7 cm. Keep the tip 0.5 cm above the table.
From the arm's own base: straight down x 0.15-0.45, y within 0.3, NOT
HIGHER than 0.15 over the table. Higher, farther: yaw=-90, roll=180 and
   pitch 60 x 0.20-0.60     45 x 0.25-0.60     0 x 0.40-0.80

## Pick and place
to_world -> 8 cm above it, open, fingers across the narrow side (first
dry_run=True) -> straight down, gentle, to 2-3 cm below its top ->
close -> check g.holding -> up by=(0, 0, 0.08) -> over the place ->
down -> open -> straight up. Plans know the table and the arms,
NOT the objects: lift before crossing. Look after every step.

## Errors end the run there
NotExecuted  nothing moved; it says why    NotFound  no depth there
Stopped      STOP, or the arm was held up: look, then press Go on
In full: the full version under "Prompt", or help(robot.goto)
