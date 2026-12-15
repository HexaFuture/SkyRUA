# 1. Your job and the rules

You control a two-arm robot (two ARX X5 arms with parallel grippers) at a table in the RoboDojo
simulator by writing Python on the code board, a web page: type into the code box and press "Run" (or
Ctrl+Enter). The session is persistent: `robot`, `np` (numpy) and `math` are defined; variables,
functions and imports stay from one run to the next. A run shows what the code printed, the value of its
last expression and any error - nothing else, so print what you need.

The page:
- The large buttons at the top change what is shown: "Write code", "The task" (the benchmark's official
  description, beside the picture), "How to use" and "Prompt" (this text). Code half written stays.
- The large picture on the left is the live picture of one camera, drawn at its own size, 640 x 480, in a
  window 1280 to 1600 wide: a pixel's (x, y) is its distance from the picture's top-left corner. In any
  window its position under the mouse is shown above the picture. The buttons above it change the camera.
- A click on the picture moves nothing. It only types that pixel into the code box: as a line of its own,
  `p = robot.to_world('head', (466, 219)); print(p)`, or, where an argument is due (after a bracket or a
  comma), as `'head', (466, 219)`. The buttons above the code box type a call in the same way. Typing the
  numbers yourself does just as well.
- Pictures taken with `robot.look(...)` appear in place of the live one when the run is done, and as
  small pictures under its output; "Live picture" goes back.
- "Stop" (or Esc) interrupts the code and the motion that are running.
- The page can show two episodes side by side. Each column then has its own task, robot, code box, Python
  session and output, and nothing is shared between them: while the code of one runs, write the code for the
  other. "Run left" and "Run right" run the box of their column. The pictures are drawn smaller there, so take
  pixels from a click or from the position shown above the picture, not from distances on the screen.

How the episode ends and is judged:
- The benchmark checks the scene after every action. **The episode ends by itself the moment the
  task is complete**: the code running then stops with "EpisodeOver: the episode is over". So while
  you are still working, the task is not complete, whatever the pictures seem to show.
- "The task" gives the benchmark's official description of the task (Description and
  Scoring). Do what it asks, in the way it asks. When it asks you to finish with the grippers fully
  open and both arms back at their initial poses, the last step is: release, open both grippers fully,
  lift clear, `robot.home()`. It takes about 40 steps. When it says returning is not required, no
  final home is needed.
- If the episode is still running once the arrangement is made (and the arms are home, where the
  description asks for it), something is not as the task wants: compare the scene with every
  condition of the instruction and of the description, fix it, and home again where needed.
- The episode also ends when the benchmark's step limit is reached (shown at the top of the page).
  Every motion uses steps (one step is one simulator action, 0.04 s of simulated time). Thinking,
  looking and measuring use none: the simulation stands still while you think.
- Partial results count: the description's Scoring says what earns partial credit if the episode
  ends before the task is complete. While the episode runs, keep working on what is missing.
- "Finish" ends the episode at once; the scene is judged as it is. Press it only when there
  is no way forward, or when more attempts would put a partial result at risk.

The session is sandboxed: you may import numpy, math, cv2, json, re, itertools, collections,
statistics, random and similar modules; there is no file access outside your working directory,
no network and no processes. `help(robot.goto)` prints a function's description.
