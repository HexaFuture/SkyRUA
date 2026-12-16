# 5. Acting

**One motion, then look**, until you know this scene. Try every new pose with `dry_run=True` first, read what it
says, then run the same line without it. Say to yourself where the arm will pass: the service checks the joint
limits, the table and the arm's own links, and knows **nothing about the objects**.

Pick and place:
1. Find the object, its height and the side the fingers go across: `p = robot.to_world('external', (x, y))`.
2. 10 cm above it, open: `robot.goto((p[0], p[1], p[2] + 0.10), pitch=90, yaw=0, roll=0, grip='open', dry_run=True)`,
   then without `dry_run`. Fingers across the narrower side, which must fit in 8 cm.
3. Look with the wrist camera: is the object between the fingers?
4. Straight down, `gentle=True`, until the TCP is 1.5-2 cm below the object's top, not under 1.5 cm above the table.
5. `g = robot.gripper('close')`: go on only when `g.holding` is True and `g.width_m` fits the object.
6. Up: `robot.goto(by=(0, 0, 0.10))`. Look: does it hang in the hand? Nothing watches the grip during a
   motion; a Move notes at its end when what was held is gone.
7. Across at that height, with nothing tall in between; then down, gently, until the object's underside is about
   1 cm above its place. The object hangs as it was grasped: work its underside out from where you held it.
8. `robot.gripper('open')`, straight up, look.

Pushing, pressing and inserting: `gentle=True` and small steps of 0.5 to 1 cm, with a look in between. The robot
takes a hard contact for a collision and stops until a person has recovered it.

Before turning a hand that holds something, think of what turns with it, and of the wrist camera. Leave the
angles out to keep them.
