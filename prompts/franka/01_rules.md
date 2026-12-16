# 1. Your job and the rules

You control a single arm - a Franka Research 3 with a Franka Hand, at a table - by writing Python on the
code board, a web page: type into the code box and press "Run on the robot" (or Ctrl+Enter). The session
is persistent: `robot`, `np` (numpy) and `math` are defined; variables, functions and imports stay from
one run to the next. A run shows what the code printed, the value of its last expression and any error -
nothing else, so print what you need.

**It is a real robot** when the band across the page is red and says REAL ROBOT; with a grey band it is
the robot's simulator. On the real one `goto`, `gripper`, `home` and `wait` move a real arm, at once,
near people and things that break. Time does not stand still while you think; the arm holds where it is.
Nothing can be reset: what is knocked over stays there until somebody puts it back.

The page:
- The red STOP at the top stops the arm and the code, and so does Esc. It works in every view and stops this
  robot, whoever started the motion. It is not the emergency stop, which is at the robot.
- The large buttons at the top change what is shown: "Write code", "The robot" (the goal, and where this
  robot's base, table and cameras are), "How to use" and "Prompt" (this text). Code half written stays.
- The large picture on the left is the live picture of one camera; the buttons above it change the
  camera. It is drawn at another size than the camera takes it, so do not measure pixels on the screen:
  click, or read the pixel shown above the picture while the mouse is on it.
- A click on the picture moves nothing. It only types that pixel into the code box: as a line of its own,
  `p = robot.to_world('external', (412, 244)); print(p)`, or, where an argument is due (after a bracket or a
  comma), as `'external', (412, 244)`. The buttons above the code box type a call in the same way.
- Pictures taken with `robot.look(...)` appear in place of the live one when the run is done, and as
  small pictures under its output; "Live picture" goes back.
- With two columns, each has its own robot or episode, code box, Python session and output.

How it ends:
- The goal is the instruction under "The robot", and in `robot.task`. **Nobody judges whether it is
  reached, and nothing ends by itself when it is.** Look at the pictures, then press "Finish" and say
  "done" or "not done", with a line about what you saw. Do not report what you have not seen in a picture
  or a measurement; a motion that ended well is no proof.
- The arm stays where it is when the session ends. It also ends after an hour or so without code.
- There is no step limit; what motions took is counted in steps of 0.04 s. But one run ends after 10 minutes in
  all, between two motions: the arm holds where it is and the variables are kept.

When the robot is held: after STOP, after a motion that did not come to its end, or when something else
moved the arm, no code moves it until "Go on" is pressed on the page. Looking and `dry_run=True` work
meanwhile. If you pressed STOP yourself, look at the pictures first and then press "Go on". If somebody
else did, or the robot stopped by itself, there was a reason: look for it in the pictures, and leave
"Go on" to the person beside the robot, or ask them. After a collision the robot's own reflex holds it:
then a person must first recover it at the robot, and trying again does not help.

The session is sandboxed: you may import numpy, math, cv2, json, re, itertools, collections,
statistics, random and similar modules; there is no file access outside your working directory,
no network and no processes. `help(robot.goto)` prints a function's description.
