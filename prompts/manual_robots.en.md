# Real robots

A real robot of this board is driven by writing Python, with the same calls as the simulated one: a two-arm PiPER-X, or a single Franka arm. A red band across the page says REAL ROBOT; a grey one, that it is a robot's simulator.
Time does not stand still between two runs, nothing can be reset, and nobody judges the result.

## Before you start
- On a real robot somebody stands at its emergency stop the whole time. The red STOP of the page is not one: it stops this robot, whoever started the motion, but only as long as the network carries it.
- Nobody reaches into the arms' space, least of all while a session is open: arms that stand still can move at the next run, and another program may move them too.
- Closing the page or losing the connection does not stop the robot: the code that is running goes on. Press STOP first.

## The way through
1. In the lobby choose the robot, write the goal and press start. That moves nothing. One robot has one session at a time; a second visitor can open the running one.
2. Read "The robot": the goal, where the bases, the table and the cameras are, and which way x and y run in the picture. Then the quick reference under "Prompt": the calls, the coordinates and how far the arms reach, in short.
3. Press "Write code". Run `print(robot.state()); robot.look('all', tile=True)` first.
4. Try each motion with `dry_run=True`, then run it, then look at the new picture before the next one.
5. When the goal is reached, or cannot be, press "Finish" and say "done" or "not done", with a line about what you saw. The arms stay where they are.

## The page of a robot
- STOP, at the top, always works, and so does Esc. The page then says whether the arm stands still. If it says that STOP did not get through, use the emergency stop. With two columns both stop every robot of the page; "Stop left" and "Stop right" stop one.
- After STOP, after a motion that did not come to its end, or when something else moved the arm, the robot is held: code can look and plan, but not move it. The orange band says why. Look at the pictures, and press "Go on" only when nobody is near the arms.
- After a collision the Franka arm takes no motion before a person has recovered it at the robot; "Go on" works after that.
- The large picture is one camera, live; the buttons above it change the camera. While the arms move, a wrist camera's picture may stand still. If a picture says how old it is, do not aim with it.
- Pixels are the camera's own. Click on the picture, which only types the point into the code, or read the pixel shown above it; do not measure on the screen.
- A run that computes or moves for 10 minutes in all is ended. A session without code for {idle} minutes ends by itself; "Close", on the robot's card in the lobby, ends it at once, without a report.

## Without the page: requests (for agents that can send HTTP)
Send the header `X-Board-Key: <key>` with every request. `<run>` is the session's name, given when it is started.
```
GET  /api/runs               "robots": each one's name, kind, "simulated", "read_only", and the session that has it
POST /api/start              {"robot": "piper-x", "instruction": "Put the red block into the bowl."}
     in use: "ok": false, with the address of the running session in "url"; "machine": which one, if two machines have that robot
GET  /s/<run>/api/prompt     the full prompt for this robot; ?quick=1&lang=en: the quick reference
GET  /s/<run>/api/state      ready when run.phase is "running"; board has "facts", "robot", "arms", "moving", "held"
GET  /s/<run>/api/frame/<camera>.jpg     the cameras' names are in run.cams
     a new picture, or 503 and why there is none; ?any=1: the last one, however old (board.ages)
POST /s/<run>/api/code       {"code": "print(robot.state())"}
     answered when the code is done: ok, output, error, pictures (addresses), phase, and held: go_on is needed first
     with "wait": false at once; the result is then in GET /s/<run>/api/cells
     an answer that does not come, or a connection you close, does not stop the robot: send halt
POST /s/<run>/api/halt       {"hold": true}   stop; "ok" and "moving" say whether the arms stand still
     without "hold" the next code can move the robot again; "moving": null means that the board does not know: look
POST /s/<run>/api/go_on      after a stop, once the pictures have been looked at and nobody is near the arms
POST /s/<run>/api/finish     {"done": true, "note": "what you saw"}   or "done": false
```
