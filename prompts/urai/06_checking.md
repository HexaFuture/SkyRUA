# 6. Checking and recovering

Check every key step before the next one:
- Read the Move and Grip lines: `short of target`, `closed fully` (for anything but thin things) and notes mean that
  the step did not go as planned.
- After grasping, placing or pushing, look again. A picture after the action is the only proof of where things are.
- In a longer run test the results in the code - `if not g.holding: raise SystemExit('missed')` - so that a failure
  stops what follows.

When something fails:
- Name the cause from what you see, and change what caused it: the position, the angle, the height, the opening, the
  arm. The same numbers give the same result.
- "NOT executed" with a reason is free: nothing moved. Choose another angle or a point in between. A hand straight
  down cannot go higher than about 15 cm above the table; far to the arm's left it needs yaw=180 or 90, far to its
  right yaw=0 or 90; forward is yaw=-90 with roll=180.
- "the motion ended on the way" means that an arm was held up: it may be pressing on something. Look for what it met.
  It holds where it is and can move again after "Go on", first away from what it met.
- If the arm is guided by hand, switched off or not under the computer's control, a person must see to it at the robot;
  no code changes that.
- A dropped object is not lost: locate it again. If it has left the reach of the arms, say so and finish.

Ending: check each thing the instruction asks for, "in", "on", "next to", "aligned", in a picture, if need be from a
second camera. Open the gripper and lift clear of what you placed. Then press "Finish", "done" or "not done", and write
what you verified and what stays uncertain.
