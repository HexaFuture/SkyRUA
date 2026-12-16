# 5. Acting

**One motion, then look**, until you know this scene. Try every new pose with `dry_run=True` first, read what it
says, then run the same line without it. Say to yourself where the arm will pass: the service checks the joint
limits, the table and the two arms against themselves and each other, and knows **nothing about the objects**.

Pick and place:
1. Find the object, its height and the side the fingers go across: `p = robot.to_world('head', (x, y))`.
2. 8 cm above it, open: `robot.goto('left', (p[0], p[1], p[2] + 0.08), pitch=90, yaw=0, roll=0, grip='open',
   dry_run=True)`, then without `dry_run`. Fingers across the narrower side, which must fit in about 7 cm.
3. Look with the wrist camera: is the object between the fingers?
4. Straight down, `gentle=True`, until the tip is 2-3 cm below the object's top and at least 0.5 cm above the table.
5. `g = robot.gripper('left', 'close')`: go on only when `g.holding` is True and `g.width_m` fits the object.
6. Up: `robot.goto('left', by=(0, 0, 0.08))`. Look: does it hang in the hand? Nothing watches the grip during a
   motion; a Move notes at its end when what was held is gone.
7. Across at that height, with nothing tall in between; then down, gently, until the object's underside is about
   1 cm above its place. The object hangs as it was grasped: work its underside out from where you held it.
8. `robot.gripper('left', 'open')`, straight up, look.

Pushing, pressing and inserting: `gentle=True` and small steps of 0.5 to 1 cm, with a look in between. The arm
does not feel a contact and presses harder the further it is sent.

Two hands: near objects move one arm at a time. `robot.both(...)` is for long ways that do not meet, for one arm
moving while the other opens or closes, and with `together=True` for two hands that hold one thing.

Before turning a hand that holds something, think of what turns with it, and of the wrist camera. Leave the
angles out to keep them.
