On this board you drive the two-arm robot in the RoboDojo simulator by writing Python. The simulation stands still between two runs of code: looking and thinking cost neither time nor steps.
`robot` in the code has 11 calls: goto, gripper, home and wait move; look, to_world, to_pixel, state, image, camera and task see and measure.

## The way through
1. In the lobby choose a task, a seed and a layout on the left (for a task named ..._random, the scene "random"). "The task" on the right is the official description and how it is scored.
2. Press "Start", then "Open" on the card that appears on the right. The simulator takes 1 to 3 minutes; the picture comes by itself.
3. Meanwhile read "The task", then the quick reference under "Prompt": the calls, the coordinates and how to pick and place, on one screen.
4. Press "Write code": look at the picture, write some Python, press "Run", read the output, look again, write the next piece.
5. The episode ends by itself and shows "success" the moment the task is right.

## The page of an episode
- The large buttons at the top, "Write code", "The task", "How to use" and "Prompt", can be pressed at any time; code half written stays.
- The large picture is the live picture of one camera. The head camera never moves; the hand cameras move with the hands. The buttons above it and the small pictures below change the camera.
- With the mouse on the picture, the pixel under it is shown above the picture.
- A click on the picture moves nothing. It types that point into the code, as a line of its own: `p = robot.to_world('head', (320, 240)); print(p)`. After a bracket or a comma it types only `'head', (320, 240)`; with an old pixel selected it takes its place.
- The buttons above the code box type a call, with the part to change selected. They move nothing either. For example: click an object, then press "goto", and the two lines move the hand above that object.
- "Run" or Ctrl+Enter runs the code. Variables and functions stay for the next run. "Stop" or Esc interrupts it.
- While the state is "working" no new code is taken: wait for "ready".
- At the bottom is the output of every run, newest first. After an error the code stays in the box to be put right; "edit again" brings back earlier code.
- Pictures taken with `robot.look(...)` take the place of the live one when the run is done; "Live picture" goes back. A click on an enlarged one gives the pixel of the full picture too.

## When it is done
- If the episode has not ended by itself, something is missing: go through "The task" point by point.
- Most tasks want both hands open and both arms home at the end: `robot.gripper(..., 'open')`, then `robot.home()`.
- Only motions use steps. At the limit the episode ends and is scored as it stands.
- Press "Finish" (twice) only when there is no way forward. An episode without code for {idle} minutes ends.
- Afterwards "Next layout" goes on with the next one.

## Two columns: two episodes at once
- Press "Start two, side by side" in the lobby, or "Two columns" at the top of an episode's page and choose one for the right.
- Each side has its own pictures, code box, output and variables; neither affects the other. While one robot moves, write the code for the other or read its output.
- "Run left" and "Run right" each run their own box; Ctrl+Enter runs the one the cursor is in. Esc stops the column used last (the one with the blue line on top).
- "The task" of a column opens in place of its code box; press it again to go back to the code.
- The pictures are smaller than on the page of one episode: do not measure pixels on the screen. Click, or read the pixel shown above the picture.
- "More output" puts the output in place of the pictures; "Pictures" brings them back.
- "Change" puts another episode there, one that is running or a new one. The one that leaves the column is not closed.

## Without the page: requests (for agents that can send HTTP)
Send the header `X-Board-Key: <key>` with every request. `<run>` is the episode's name, given when it is started.
```
POST /api/start              {"task": "stack_blocks", "seed": 0, "layout": 0}
GET  /api/task?name=stack_blocks     its official description and scoring
GET  /api/prompt             the full prompt for writing code; ?quick=1&lang=en: the quick reference
GET  /s/<run>/api/state      ready when run.phase is "running"; board has the instruction, the steps, the hands
GET  /s/<run>/api/frame/head.jpg     640 x 480; also left_wrist.jpg and right_wrist.jpg
POST /s/<run>/api/code       {"code": "print(robot.to_world('head', (320, 240)))"}
     answered when the code is done: ok, output, error, pictures (addresses), steps, phase
     with "wait": false at once; the result is then in GET /s/<run>/api/cells
POST /s/<run>/api/halt       stop the code and the motion that are running
POST /s/<run>/api/finish     end the episode and have it scored
```
