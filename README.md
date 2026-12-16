<h1 align="center">SkyRUA</h1>

<p align="center"><strong>Turn a computer-use agent into a robot-use agent</strong></p>

<p align="center">English · <a href="README_zh.md">简体中文</a></p>

<p align="center"><a href="docs/skyrua_demo1.mp4"><img src="docs/skyrua_demo1.webp" alt="Skydive works two episodes side by side: it types Python into the code boxes, and the robot's arms move" width="960"></a></p>

<p align="center">Skydive writes the code for two tasks at once. Shown at 20 times the speed; the <a href="docs/skyrua_demo1.mp4">full video</a> takes five and a half minutes.</p>

SkyRUA puts the robot benchmark [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) on a web page. Whoever can
use a browser can work the robot there: a computer-use agent that sees the screen, clicks and types, or a person. The
page shows the task and what the robot's cameras see, and the robot's two arms are moved by Python typed into a code box.
RoboDojo simulates the scene and judges the result.

[Skydive](https://openai.com/index/meet-skydive/) is a fast computer-use agent that OpenAI released recently. We use Skydive
to control the robot by writing code. In the video it gets a single instruction, "write code to operate the robot and
complete both tasks at the same time", and works two episodes side by side on one page. In one it covers three blocks with
cups and uncovers them in the order red, green, blue (388 steps); in the other it lays digits out as the largest possible
number (506 steps). RoboDojo judges both a success, with a score of 100.

<p align="center"><a href="docs/skyrua_demo2.mp4"><img src="docs/skyrua_demo2.jpg" alt="A frame of the second video: the code for the strikes at the top left, and the robot's left hand striking the first key of a xylophone with a mallet" width="960"></a></p>

<p align="center">In a second video a different agent stacks three bowls, plays tic-tac-toe against a second arm and
strikes the eight keys of a xylophone in order; RoboDojo judges all three a success. The
<a href="docs/skyrua_demo2.mp4">video</a> is edited, takes a minute and a half and shows the speed of every shot; its sound
is synthesized. The takes were picked from several attempts, and the xylophone strikes were worked out beforehand in
rehearsals that also used a contact log the page does not show.</p>

- **A browser is enough.** The task, a manual, a quick reference and a full prompt are on the page. The agent needs no
  tool for robots and no action format of its own.
- **Python moves the robot.** Eleven calls move the arms and measure in the camera pictures. Variables and functions stay
  from one piece of code to the next.
- **The simulation waits.** It stands still while no code runs, so looking and thinking cost neither time nor steps.
- **Many episodes.** Two can be worked side by side on one page, and the lobby shows all of them, on one machine or on
  several.
- **Requests work too.** Everything that the page does can be done over HTTP.
- **Real robots as well.** The same calls drive two AgileX PiPER-X arms or a Franka Research 3: see
  [Real robots](#real-robots).

## An episode

<p align="center"><img src="docs/board.en.jpg" alt="An episode on the board: the head camera's picture on the left, the code box and the output of the code on the right" width="960"></p>

1. In the lobby, choose a task, a seed and a layout, read the task on the right and press **Start**. The simulator takes
   1 to 3 minutes to come up. Then press **Open**.
2. The large picture is the live picture of one camera. A click on it moves nothing: it types that point into the code,
   as `p = robot.to_world('head', (320, 240)); print(p)`.
3. Write Python in the code box (the buttons above it type the calls) and press **Run** or Ctrl+Enter. What the code
   prints appears below the box; pictures taken with `robot.look(...)` take the place of the live one.
4. The episode ends by itself the moment the task is done. **Finish** ends it earlier, and RoboDojo judges the scene as it
   is. An episode in which no code runs for 60 minutes ends as well.

**The task**, **How to use** and **Prompt** at the top of the page hold the official description of the task and how it
is scored, the manual, and the two versions of the prompt. The button in the top right corner switches between English and
Chinese (the full prompt is in English). A session on a real robot runs a little differently: see [Real robots](#real-robots).

## The robot's calls

`robot`, `np` (numpy) and `math` are there from the start. Positions are in metres in one world frame, angles in degrees.

| Call | What it does |
|---|---|
| `robot.goto(arm, (x, y, z), pitch=, yaw=, roll=, grip=)` | moves a hand to a point. `by=(dx, dy, dz)`: from where it is; `dry_run=True`: only checks whether it can; `contact=True`: to press, push or insert |
| `robot.gripper(arm, 'close')` | `'open'`, `'close'` or 0 to 1. Its result says whether the hand holds something, and how wide that is |
| `robot.home()` | both arms back to the start pose; `robot.home('left')`: one |
| `robot.wait(n)` | holds still for n steps |
| `robot.to_world(camera, (x, y))` | the point of the world at a pixel. `z=`: at a known height; `pair=`: from the same point in a second camera |
| `robot.to_pixel((x, y, z), camera)` | the pixel at which a camera sees a point of the world |
| `robot.look(camera)` | shows the current picture, with a pixel grid, marks or a region enlarged when asked |
| `robot.image(camera)` | the current picture as a numpy array |
| `robot.camera(camera)` | the camera's focal length, centre and pose |
| `robot.state()` | where both hands are, their angles and grippers, and the steps used |
| `robot.task` | the instruction and the start poses |

```python
p = robot.to_world('head', (236, 250)); print(p)                      # a pixel on a block: where is it?
robot.goto('left', (p[0], p[1], 0.88), pitch=90, yaw=0, grip='open')  # above it, pointing down, the gripper open
robot.look('left_wrist')                                              # a closer look before going down
```

Only motions use up the steps that RoboDojo allows a task. A motion that cannot be done is an error that says what can be
reached instead, and nothing moves. The quick reference has all of this on one screen
([prompts/quick.en.md](prompts/quick.en.md)); the full prompt is prompts/01_rules.md to 06_checking.md.

## Requirements

- Linux on x86_64 with kernel 5.13 or later and Landlock switched on (`landlock` is listed in
  `/sys/kernel/security/lsm`): the sandbox for the code needs it. Checked on kernels 5.15 and 6.8.
- An NVIDIA RTX GPU for RoboDojo's simulator (Isaac Sim 5.1). An episode takes about 8.5 GB of GPU memory and 10 GB of
  RAM. A board that only has real robots needs neither a GPU nor RoboDojo.
- [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) with its assets and XPolicyLab, and conda. We run commit
  `87c8315` with XPolicyLab `30b2d4a`. The official descriptions of the tasks need RoboDojo `fbfbbcb` or later.

## Setup

1. Install RoboDojo and download its assets as
   [its documentation](https://robodojo-benchmark.com/doc/usage/install-and-download/) describes. This makes the conda
   environment `RoboDojo`, in which the simulator runs.

2. Get SkyRUA, with an environment of its own:

   ```bash
   git clone https://github.com/HexaFuture/SkyRUA.git && cd SkyRUA
   conda create -n skyrua python=3.11 -y && conda activate skyrua
   pip install -r requirements.txt
   python -m pytest -q tests          # about ten minutes, without simulator, GPU and robot
   ```

3. Copy the settings and put the path of the RoboDojo checkout into them (`ROBODOJO_ROOT`):

   ```bash
   cp config/env.example.sh config/env.sh
   ```

4. Teach RoboDojo to run one chosen layout. The patch adds an environment variable, `ROBODOJO_LAYOUT_IDS`, to its seed
   manager; without the variable RoboDojo works as before.

   ```bash
   git -C /path/to/RoboDojo apply "$PWD/scripts/robodojo-layout-ids.patch"
   ```

5. Start the board and open http://127.0.0.1:28960/:

   ```bash
   bash scripts/board.sh --gpus 0
   ```

The first start links `xpolicylab/SkyRUA` into RoboDojo's `XPolicyLab/policy/`. Ctrl+C ends the web server only: running
episodes go on, and the next start finds them again (a session on a [real robot](#real-robots) ends with the board). To end
an episode, press **Close** on its card in the lobby.

| Option of `scripts/board.sh` | Default | |
|---|---|---|
| `--port` | 28960 | |
| `--host` | 127.0.0.1 | the addresses to listen on, with commas between them |
| `--key-file` | | the file with the key that visitors need; made when it is not there. Required for any address that others can reach |
| `--gpus` | any with room | the GPUs that a simulator may use, e.g. `0,1` |
| `--per-gpu` | 1 | episodes on one GPU at most |
| `--max-runs` | 8 | episodes on this machine at most |
| `--spare-ram` | 8 | GB of RAM that stay free beside the episodes |
| `--idle-minutes` | 60 | an episode in which no code runs for this long ends |
| `--results` | `results/` | where the episodes leave their records |
| `--robots` | `config/robots.json`, if it is there | the file that names the [real robots](#real-robots) |
| `--name`, `--peers`, `--order` | | see [Several machines](#several-machines) |

Before each episode the board looks at what runs on the GPUs. Other people's RoboDojo evaluations count towards
`--per-gpu`, and an episode starts only where 10 GB of GPU memory are free beside what other programs took in the last ten
minutes. While there is no room, **Start** is refused; after an episode its GPU is free again within about a minute. An
episode that has been started but finds its room taken waits up to 15 minutes for it.

## With an agent

Give it the address and the task, for example:

> Open http://127.0.0.1:28960/. Start the task stack_blocks with seed 0 and layout 0 and open the episode. Read "The task"
> and "Prompt" first. Then do the task by writing Python in the code box. Look at the picture after every step before you
> write the next one. You are done when the page says "success".

In a window 1280 to 1600 pixels wide the large picture is drawn at its own size, 640 x 480, so that distances on the
screen are pixels of the camera. **Two columns** puts two episodes on one page: while the code of one runs, the agent can
write the code for the other.

If the agent's browser is on another computer, forward the port to it (`ssh -L 28960:127.0.0.1:28960 <machine>`), or let
the board listen on another address with a key: `--host 127.0.0.1,192.0.2.5 --key-file ~/.config/skyrua/key`. Then open
`http://192.0.2.5:28960/?key=<the key>` once; a cookie keeps it.

## Without the page

An agent that can send requests needs no browser. Where the board has a key, every request carries it in the header
`X-Board-Key`.

| Request | |
|---|---|
| `GET /api/tasks`, `GET /api/task?name=stack_blocks` | the tasks with their layouts and step limits; one of them with its official description |
| `POST /api/start` `{"task": "stack_blocks", "seed": 0, "layout": 0}` | starts an episode and names its address, `/s/<run>/` |
| `GET /api/prompt`, `GET /api/prompt?quick=1&lang=en` | the full prompt; the quick reference |
| `GET /s/<run>/api/state` | the phase, the instruction, the steps and the hands; after the end, the verdict |
| `GET /s/<run>/api/frame/head.jpg` | the latest picture, 640 x 480; also `left_wrist.jpg` and `right_wrist.jpg` |
| `POST /s/<run>/api/code` `{"code": "..."}` | runs the code and answers when it is done, with `output`, `error`, `pictures`, `steps` and `phase`. `"wait": false` answers at once |
| `GET /s/<run>/api/cells` | the code so far and its output |
| `POST /s/<run>/api/halt` | stops the code and the motion that are running |
| `POST /s/<run>/api/finish` | ends the episode; RoboDojo judges it |
| `POST /s/<run>/api/stop` | closes the episode without a verdict |

```python
import json, time, urllib.request

def ask(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request("http://127.0.0.1:28960" + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=1900) as answer:
        return json.load(answer)

run = ask("/api/start", {"task": "stack_blocks", "seed": 0, "layout": 0})["url"]
while ask(run + "api/state")["run"]["phase"] in ("queued", "starting"):  # 1 to 3 minutes
    time.sleep(5)
answer = ask(run + "api/code", {"code": "print(robot.task)\nprint(robot.to_world('head', (236, 250)))"})
print(answer["output"] or answer["error"])
ask(run + "api/finish", {})
```

## Real robots

Two kinds of robot can stand beside RoboDojo in the lobby, or take its place: **two AgileX PiPER-X arms** with a head camera
and two wrist cameras, and a single **Franka Research 3** with its hand, a fixed camera and one at the wrist. They are driven
with the calls above, from the same page, by an agent or a person. With one arm the calls leave out its name
(`robot.goto((0.45, 0.10, 0.12), pitch=90, yaw=0)`), and for two arms there is `robot.both(left=..., right=...)`.

<p align="center"><img src="docs/robots.en.jpg" alt="A session with the simulator of the two PiPER-X arms: the left one has lifted the red block" width="960"></p>

**These are real arms: they move as soon as code runs. Somebody has to stand at the emergency stop for as long as a session
is open.** The red STOP on the page, or Esc, stops this robot, whoever started the motion, and answers whether the arms stand
still. It goes over the network and is no emergency stop. With a robot in each of two columns it stops both; **Stop left** and
**Stop right** stop one.

What differs from an episode of RoboDojo:

- Time does not stand still between two pieces of code, and nothing can be reset.
- The cameras measure depth, so `robot.to_world` reads the point off the depth picture. The pictures have the camera's own
  size (1280 x 720, for example): take pixels from a click or from the reading above the picture, not from the screen.
- Nobody judges the result. **Finish** asks whether the goal was reached, and writes down the answer.
- After STOP, after a motion that did not come to its end, and when something else moved the robot, the robot is *held*. Code
  can look and plan, but moves nothing until somebody has looked and pressed **Go on**.
- The axes and angles are the robot's own: x points away from it, y to its left. `home()` does not lift the hand first, and
  `contact=True` changes nothing. The prompt of each robot says what holds for it.
- One piece of code runs for 10 minutes at most.

### Try it without a robot

The Franka's service has a kinematic simulator with a red block on the table:

```bash
echo '{"fr3": {"kind": "franka", "url": "http://127.0.0.1:7861"}}' > config/robots.json
python -m skyrua.real.franka.server --sim        # serves on 127.0.0.1:7861: leave it running
bash scripts/board.sh                            # in a second terminal; without RoboDojo, leave ROBODOJO_ROOT out of config/env.sh
```

The lobby now has a group **Real robots**. Choose `fr3`, write what it is to do and start. A grey band across the page says
that this is a simulator; with a real robot the band is red.

### Franka Research 3

The computer that is wired to the robot runs the service. It holds the connection to the arm (franky, on libfranka) and to
two RealSense cameras, plans every motion and checks it against the table and the arm itself.

```bash
pip install -r requirements.txt -r requirements-franka.txt      # franky has to match the robot's firmware
python -m skyrua.real.franka.server --rig config/rig.json                  # looks and plans, moves nothing
python -m skyrua.real.franka.server --rig config/rig.json --allow-motion   # moves
```

`config/rig.json` describes the robot: its address, the measured height of the table, the length of the fingers, and the two
cameras, `external` and `wrist`, with their serial numbers and calibrated poses.
[skyrua/real/franka/rig.py](skyrua/real/franka/rig.py) explains every field. Nothing of it can be guessed: with a wrong
height or a wrong pose the hand hits the table. Begin without `--allow-motion` and compare a few points that
`robot.to_world` gives with a ruler.

The service listens on 127.0.0.1. When the board runs on another computer, start it with `--host <its address>` and with a
token in its environment variable `FRANKA_TOKEN`. When the service is ended (Ctrl+C, SIGTERM, or its terminal closes) it stops
the arm first. It opens a second connection to the hand, so that a stop reaches closing fingers at once. If the hand does not
take one, the start can last a minute longer, and the service then says that the fingers stop later.

After a collision the robot's own reflex stops the arm, and the service takes no motion until somebody at the robot has seen
to it and recovers it there (with the address given to `--host`, if it listens on another one):

```bash
curl -X POST -H "Authorization: Bearer $FRANKA_TOKEN" http://127.0.0.1:7861/api/recover
```

### Two PiPER-X arms

They are driven through [URAI](https://github.com/HexaFuture/URAI), a service of its own that plans and executes the motions.
It is not part of this repository, and its public release is not enough yet. The service must also

- answer `GET /api/harness/model` and `POST /api/harness/observe`,
- plan the primitives `goto`, `home`, `gripper` and `wait`, and honour `planning_only`, and
- hold the pose after a motion (`completion: "hold"`).

HexaShell's guide
[describes these requests](https://github.com/HexaFuture/HexaShell/blob/main/docs/adding_benchmarks_and_robots.md#113-a-new-robot-a-service-that-speaks-urais-interface).
SkyRUA also needs `POST /api/cancel` and the counter `cancel_epoch` in `GET /api/state`, with which URAI makes sure that no
motion starts after a stop.

### Tell the board

`config/robots.json` (there is an example, `config/robots.example.json`) names the robots that this computer reaches:

```json
{
  "piper-x": {"kind": "urai", "url": "http://192.0.2.10:7860", "title": "bench 1"},
  "fr3": {"kind": "franka", "url": "http://127.0.0.1:7861", "speed_m_s": 0.12}
}
```

`speed_m_s` is how fast the hands go: 0.12 m/s unless told otherwise, 0.5 at most. A service that listens beyond its own
computer asks for a token. The board takes it from the environment variable `URAI_TOKEN` or `FRANKA_TOKEN`, or from the one
that `token_env` names; it never goes into this file.

One robot has one session at a time. The session ends with the board, and by itself after `--idle-minutes` without code; the
arms stay where they are.

If the session's process or the board's manager dies while the arms move, the motion is cancelled. If both go at once, or the
board's computer or the network goes, it depends on the robot's service: the Franka's stops a motion that nobody has
followed for 3 s. **URAI has no such watch: a motion that has begun runs to its end**, unless somebody stops it at the robot,
on URAI's own console or with the emergency stop.

### Requests

They are those of an episode, with these differences:

| Request | |
|---|---|
| `GET /api/runs` | `robots`: each with its kind, its machine, whether it can be reached and moved, and the session that has it |
| `POST /api/start` `{"robot": "fr3", "instruction": "Put the red block on the blue one."}` | begins a session. When the robot is in use, `ok` is false and `url` leads to the session that has it. `"machine"` says which robot is meant when two machines have one of that name |
| `GET /s/<run>/api/prompt`, `?quick=1&lang=en` | the prompt for this kind of robot; its quick reference |
| `GET /s/<run>/api/frame/external.jpg` | a new picture, or 503 and the reason why there is none. `?any=1`: the last one, however old (`board.ages` in `api/state`) |
| `POST /s/<run>/api/code` | its answer also has `held`: whether **Go on** is needed before anything moves again |
| `POST /s/<run>/api/halt` `{"hold": true}` | stops; `ok` and `moving` say whether the arms stand still, `held` whether **Go on** is needed before the next code moves them. When the session does not answer, the board tells the robot to stop itself; `moving` and `held` are then null |
| `POST /s/<run>/api/go_on` | after a stop, once somebody has looked |
| `POST /s/<run>/api/finish` `{"done": true, "note": "..."}` | ends the session with a report |

Closing the connection does not stop the robot; `halt` does.

## How it works

```
browser or agent ── HTTP ──> manager                      the lobby, the pages, the key, the other machines
                               │  starts, follows and ends
                               v
                             RoboDojo evaluation          one for every episode: one task, one layout
                               ├─ simulator client        RoboDojo's environment, on the GPU
                               └─ policy server           SkyRUA's environment: the episode, the robot's calls
                                    └─ Python session     a sandboxed process that runs the code from the page
```

Every episode is an evaluation by RoboDojo's own `scripts/robodojo.sh eval` with SkyRUA as the policy. The policy takes
its actions from the code on the page; as long as none runs, the simulation is not stepped. The code gets what a policy
gets: the pictures of the three cameras, the robot's own state and the text of the task. It gets no poses of objects and
no depth pictures, and the score comes only after the end. Where a point lies in the world is worked out from the pictures.

A real robot has no evaluation. The manager starts one process for each session, which holds the same sandboxed Python
session and talks to the robot's service over HTTP:

```
manager ──> session of one robot ── HTTP ──> the robot's service      plans, checks and executes every motion
              └─ Python session
```

## Several machines

Each machine runs a board of its own, under a name of its own and with the same key. One of them is told about the others;
its lobby shows the episodes of all and starts new ones where there is room. Their real robots are there as well; a machine
whose board has only robots takes no episodes. The robots of a machine that does not answer stay in the list, as not reached.

```bash
bash scripts/board.sh --name sim-2 --host 192.0.2.2 --key-file ~/.config/skyrua/key             # on the second machine
bash scripts/board.sh --name sim-1 --peers sim-2=http://192.0.2.2:28960 --key-file ~/.config/skyrua/key   # on the first
```

`--order sim-2,sim-1` fills the second one first.

## What an episode leaves

```
results/<machine>_<time>_<task>_s<seed>_l<layout>/
  run.json, gpu_check.json, robodojo.log       what was started, what ran on the GPUs, RoboDojo's output
  <task>_s<seed>_l<layout>-<time>/
    result.json                                success, score (0 to 100), steps, time
    task.md                                    the instruction and the official description
    cells.jsonl, cells/                        the code, with its output, errors and robot calls
    states.jsonl, events.jsonl                 the arms after every action; motions and errors
    frames/, pictures/                         the cameras at the start, before every piece of code and at the end;
                                               what robot.look showed
    workspace/                                 the folder in which the code may write files
```

RoboDojo also leaves its own result and a video of each camera in its checkout, under
`eval_result/RoboDojo/<task>/SkyRUA/`.

A session on a real robot leaves `results/<machine>_<time>_<robot>/`, with the code, its output and the pictures kept in the
same way. `result.json` holds what was reported at **Finish**, and `final_state.json` how the robot stood at the end. A
picture is kept only if it was taken after the last motion, so one may be missing when the next code followed at once.

## Security

Whoever can open the page can run code in its sandbox and start simulators. **With a real robot they can move it.**

- The board listens on 127.0.0.1 only, unless it is told otherwise. Other addresses need a key. On a machine that others
  log in to as well, use `--key-file` in any case: they can reach 127.0.0.1 too. The connection is plain HTTP: where
  others can listen in, put a VPN, an SSH tunnel or an HTTPS proxy in front of it.
- Give a board with real robots a key in any case, and the robots' services a token as soon as they listen beyond their own
  computer. Whoever reaches a service directly needs no board to move the arms. The code in the sandbox reaches neither the
  service nor its token.
- The code runs in a process of its own, locked in by Landlock and seccomp before it starts. It can read the Python
  installation, the packages and the system's libraries, and write into its own workspace only. It has no sockets, starts no
  programs or processes, and sends no signals to others. Without these locks no code runs.
- Limits: 120 s of computing time and 30 minutes in all (10 on a real robot) for one piece of code, 256 MB for one file,
  24 GB of address space.
- Not prevented: the code can find out whether a path exists and how large a file is, and it can fill the disk through its
  workspace.

## In this repository

| | |
|---|---|
| `skyrua/board/` | the manager with its pages, the episodes on this machine, the look at the GPUs, the episode inside the policy server |
| `skyrua/kernel/` | the sandboxed Python session |
| `skyrua/robot/`, `skyrua/motion/`, `skyrua/vision/` | the robot's calls and their results, the motions, the cameras and measuring |
| `skyrua/real/` | the real robots: the session, its calls and cameras; `franka/`: the Franka's service with its simulator |
| `skyrua/xpl/`, `xpolicylab/SkyRUA/` | the policy for RoboDojo |
| `prompts/` | the prompt, the quick reference and the manual; `urai/` and `franka/`: those of the real robots |
| `tests/` | the tests, on a drawn table instead of the simulator and on stand-ins for the robots; those of the sandbox need Landlock |

## Licence

[Apache License 2.0](LICENSE). [NOTICE](NOTICE) says what comes from
[HexaShell](https://github.com/HexaFuture/HexaShell), [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo),
[XPolicyLab](https://github.com/XPolicyLab/XPolicyLab), [URAI](https://github.com/HexaFuture/URAI) and Franka's
[franka_description](https://github.com/frankarobotics/franka_description). RoboDojo and URAI are projects of their own and
not part of this repository.
