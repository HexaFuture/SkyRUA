## How it works
Write Python in the code box, press Run or Ctrl+Enter. Variables and
functions stay; robot, np and math are there. print what you want to see.
A click on the picture moves nothing; it types that point into the code:
   p = robot.to_world('head', (466, 219)); print(p)
The episode ends by itself the moment the task is done; if it goes on,
something is missing. Most tasks end with both hands open and robot.home().
Only motions use steps: looking, converting and thinking are free.

## Moving (uses steps)
robot.goto('left', (x, y, z), pitch=90, yaw=0, grip='open')
   moves the grasp point (between the fingers); angles left out stay as
   last asked; grip= opens or closes on the way
   by=(dx, dy, dz)  from where it is      dry_run=True  only checks
   contact=True  press, push, insert      gentle=True   slower
   path='line'   nothing but a line       path='swing'  a curve will do
robot.gripper('left', 'close')   'open', 'close' or 0..1
robot.home()     both arms to the start pose; robot.home('left') one
robot.wait(25)   hold still for 25 steps (200 at most)

## Seeing (no steps)
robot.look('head')   a picture; 'all' three cameras; grid=True pixel grid
   crop=(x0, y0, x1, y1), zoom=3  enlarged: pixels are read better there
   marks=[('world', (x, y, z), 'target')]  draws a world point
robot.to_world('head', (x, y))   pixel -> world point
   z=0.80  when you know the height (a top, a rim, the table 0.765)
   pair=('left_wrist', (x2, y2))  the same point in a second camera
robot.to_pixel((x, y, z), 'head')   world point -> pixel
robot.state()  hands, grippers, steps      robot.task  the task
robot.image('head')  numpy picture         robot.camera('head')  camera

## What they give back
m = robot.goto(...)      m.ok  m.at  m.blocked  m.steps
g = robot.gripper(...)   g.holding (True: got it)  g.width_m  g.opening
p = robot.to_world(...)  p[0], p[1], p[2]  or p.xyz

## Coordinates
Metres and degrees. x right, y away from the robot, z up; table z = 0.765.
Left arm base (-0.30, -0.45), right (0.30, -0.45): each on its own side.
pitch 90 is straight down, 0 level; less pitch reaches farther.
Straight down, yaw 0 closes along x, yaw 90 along y; opens to 8.9 cm.
How far it reaches (z 0.80): pitch 90 to y = 0.00, 60 to y = 0.15,
                             45 to y = 0.20, 0 to y = 0.30.
Straight down the grasp point stays 1.5 cm above what is under it.

## Pick and place
to_world for the spot -> 8-10 cm above it (fingers across the narrow
side, grip='open') -> straight down to 1.5-2 cm below its top -> close
-> check g.holding -> up 8-10 cm -> over the place -> down until its
bottom is 1 cm above the support -> open -> straight up -> home at the
end. Look at a picture after every step.
A button: close, go above it, then down with contact=True, just past it.

## Errors are exceptions: the code stops there
NotExecuted  out of reach, nothing moved; it names what can be reached
Blocked      met something and stopped      Dropped  lost what it held
In full: the full version under "Prompt", or help(robot.goto)
