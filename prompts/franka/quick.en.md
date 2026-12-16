## How it works
Write Python in the code box, press Run or Ctrl+Enter. Variables and
functions stay; robot, np, math are there. print what you want to see.
A REAL ROBOT (red band): goto, gripper, home and wait move it at once.
Time goes on while you think. STOP or Esc stops it where it is.
First:  print(robot.task); print(robot.state())
        robot.look('all', tile=True)
Try every new pose with dry_run=True. One motion, then look.
A click on the picture moves nothing; it types that point into the code:
   p = robot.to_world('external', (412, 244)); print(p)
Nobody judges it: press Finish and say done or not done.

## Moving (1 step = 0.04 s; a run ends after 10 minutes)
One arm, so no call names it.
robot.goto((x, y, z), pitch=90, yaw=0, roll=0, grip='open')
   moves the point BETWEEN the finger pads; the tips reach 1 cm past it
   angles left out stay as last asked
   grip= opens or closes BEFORE it moves  dry_run=True  only checks
   by=(dx, dy, dz)  from where it is      gentle=True   at most 3 cm/s
   path='line'  nothing but a line        path='swing'  a curve will do
   hand_by=(forward, left, up)  hand_turn=(a, b, c)  its own axes,
      whose up is NOT the world's up. To lift: by=(0, 0, dz)
robot.gripper('close')   'open', 'close' or 0..1
robot.home()     where the arm stood when this session began. It does
   NOT lift by itself: raise the hand first, by=(0, 0, 0.10)
robot.wait(25)   hold still for 25 steps, 1 s (200 at most)

## Seeing (moves nothing)
robot.look('external')   the fixed camera; 'wrist' on the hand; 'all'
   grid=True  pixel grid
   crop=(x0, y0, x1, y1), zoom=3  enlarged: pixels are read better there
   marks=[('world', (x, y, z), 'target')]  draws a world point
robot.to_world('external', (x, y))   pixel -> world point, from depth
   none there (shiny, clear, an edge)?  another pixel, z=height, or
   pair=('wrist', (x2, y2))  the same point in the second camera
   a wrist pixel counts only until the hand moves
robot.to_pixel((x, y, z), 'external')   world point -> pixel
robot.state()  hand and gripper       robot.task  the goal and the robot

## What they give back
m = robot.goto(...)      m.ok (within 5 mm, 2 degrees)  m.at  m.err_mm
g = robot.gripper(...)   g.holding (True: got it)  g.width_m  g.opening
p = robot.to_world(...)  p[0], p[1], p[2]  or p.xyz

## Coordinates (its own numbers: under "The robot")
Metres, degrees. x AWAY from the robot, y to its LEFT, z up. Base (0, 0)
Straight down (pitch 90): yaw 0 closes along x, yaw 90 along y.
FORWARD is yaw=-90. yaw=0 with a tilted hand points to the robot's left.
Opens to 8 cm. Straight down it stays 1.5 cm above the table.
Reach: straight down x 0.20-0.80 up to 0.40 over the table; y within 0.7
at x 0.4, 0.5 at x 0.6.  yaw=-90: pitch 45 x 0.35-0.90, 0 x 0.40-0.90

## Pick and place
to_world -> 10 cm above it, open, fingers across the narrow side (first
dry_run=True) -> straight down, gentle, to 1.5-2 cm below its top ->
close -> check g.holding -> up by=(0, 0, 0.10) -> over the place ->
down, gentle -> open -> straight up. Plans know the table and the arm,
NOT the objects: lift before crossing. Look after every step.

## Errors end the run there
NotExecuted  nothing moved; it says why    NotFound  no depth there
Stopped      STOP, or a collision. After a collision it takes nothing
             until a person beside it has recovered it: do not try again
In full: the full version under "Prompt", or help(robot.goto)
