# 6. Checking and recovering

Check every key step before the next one:
- Read the Move and Grip lines: `short of target`, `closed fully` (for anything but thin things) and notes mean that
  the step did not go as planned.
- After grasping, placing or pushing, look again. A picture after the action is the only proof of where things are.
- In a longer run test the results in the code - `if not g.holding: raise SystemExit('missed')` - so that a failure
  stops what follows.

When something fails:
- Name the cause from what you see, and change what caused it: the position, the angle, the height, the
  opening. The same numbers give the same result.
- "NOT executed" with a reason is free: nothing moved. Choose another angle or a point in between. Forward is
  yaw=-90.
- After a collision the robot has stopped itself and takes no motion until a person has recovered it at the robot. Do not
  try again: say what happened. When it has been recovered and "Go on" pressed, first move away from what it met.
- A dropped object is not lost: locate it again. If it has left the reach of the arm, say so and finish.

Ending: check each thing the instruction asks for, "in", "on", "next to", "aligned", in a picture, if need be from a
second camera. Open the gripper and lift clear of what you placed. Then press "Finish", "done" or "not done", and write
what you verified and what stays uncertain.
