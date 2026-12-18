<h1 align="center">SkyRUA</h1>

<p align="center"><strong>让 computer-use agent 变成 robot-use agent</strong></p>

<p align="center"><a href="README.md">English</a> · 简体中文</p>

https://github.com/user-attachments/assets/b4a48215-c991-4cb9-b420-9b7270d6eba9

<p align="center">一个 agent 在网页上完成三个任务：叠好三只碗，和另一只机械臂下完井字棋，按顺序敲响木琴的八个键，RoboDojo 判定三局都成功。视频经过剪辑，长 1 分半，带中文字幕，每个镜头都标了速度，声音是合成的；<a href="docs/skyrua_demo2.mp4">英文字幕版</a>的视频文件在仓库里。视频里的几局是从多次尝试中挑出来的；木琴的敲法是事先彩排调好的，彩排时还用了网页上没有的接触记录。这里的 agent 不是 Skydive，Skydive 的视频在下面。</p>

SkyRUA 把机器人操作基准 [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) 放到一个网页上。会用浏览器就能操控机器人：可以是看屏幕、点鼠标、敲键盘的 computer-use agent，也可以是人。页面上有任务说明和机器人相机的画面，在代码框里写 Python 就能控制两只手臂。仿真和判分都由 RoboDojo 完成。

[Skydive](https://openai.com/index/meet-skydive/) 是 OpenAI 最近推出的一个快速的 computer-use agent，我们使用 Skydive 写代码控制机器人。下面的视频里只给了它一句话「写代码操作机器人同时完成两个任务」，它在一个页面上并排操控两局：一局用杯子依次盖住三个积木，再按红、绿、蓝的顺序揭开（388 步）；另一局把数字摆成最大的数（506 步）。RoboDojo 判定两局都成功，各得 100 分。

<p align="center"><a href="docs/skyrua_demo1.mp4"><img src="docs/skyrua_demo1.webp" alt="Skydive 并排操控两局：在代码框里写 Python，机器人的手臂随之运动" width="960"></a></p>

<p align="center">Skydive 写代码同时完成两个任务。这里是 20 倍速，<a href="docs/skyrua_demo1.mp4">完整视频</a>长 5 分半。</p>

- **只要一个浏览器**：任务说明、使用方法、速查和完整提示词都在页面上，agent 不需要机器人专用的工具，也不需要专门的动作格式。
- **用 Python 控制**：11 个调用负责移动手臂和在画面里测量，变量和函数保留到下一段代码。
- **仿真会等**：没有代码在运行时仿真是停住的，看图和思考都不花时间，也不花步数。
- **同时多局**：一个页面可以左右并排操控两局，首页列出所有对局，可以分布在一台或多台机器上。
- **也能直接发请求**：页面能做的事，都可以用 HTTP 请求完成。
- **也能控制实体机器人**：同一套调用可以控制双臂 AgileX PiPER-X 和单臂 Franka Research 3，见[实体机器人](#实体机器人)。

## 一局怎么进行

<p align="center"><img src="docs/board.zh.jpg" alt="执行看板上的一局：左边是头部相机的画面，右边是代码框和输出" width="960"></p>

1. 在首页选任务、种子和布局，读右边的「任务说明」，点「开始」。仿真要 1 到 3 分钟启动，然后点「进入」。
2. 大图是某个相机的实时画面。点一下画面不会动机器人，只把那一点填进代码：`p = robot.to_world('head', (320, 240)); print(p)`。
3. 在代码框里写 Python（上面一排按钮可以填入各个调用的写法），点「运行」或按 Ctrl+Enter。输出显示在代码框下面，`robot.look(...)` 拍的图显示在大图的位置。
4. 任务做对的那一刻，这一局自动结束。点「结束并判分」可以提前结束，RoboDojo 按当时的场面判分。60 分钟没有运行代码，也会自动结束。

页面顶部的「任务说明」「怎么用」「提示词」分别是官方的任务描述和计分方法、使用说明、两种长度的提示词。右上角的按钮切换中英文（完整提示词只有英文）。实体机器人上的会话有几处不同，见[实体机器人](#实体机器人)。

## 机器人的调用

代码里直接可用的有 `robot`、`np`（numpy）和 `math`。位置用米，在同一个世界坐标系里；角度用度。

| 调用 | 作用 |
|---|---|
| `robot.goto(arm, (x, y, z), pitch=, yaw=, roll=, grip=)` | 把一只手移到某一点。`by=(dx, dy, dz)`：相对当前位置；`dry_run=True`：只检查能不能到；`contact=True`：用于按压、推、插 |
| `robot.gripper(arm, 'close')` | `'open'`、`'close'` 或 0 到 1。返回值会说明有没有夹住东西、夹住的有多宽 |
| `robot.home()` | 两只手臂回到起始姿态；`robot.home('left')` 只回一只 |
| `robot.wait(n)` | 保持不动 n 步 |
| `robot.to_world(camera, (x, y))` | 画面上一个像素对应的世界坐标。`z=`：已知高度时用；`pair=`：在第二个相机里指出同一点 |
| `robot.to_pixel((x, y, z), camera)` | 世界坐标在某个相机画面里的像素位置 |
| `robot.look(camera)` | 显示当前画面，可以加像素网格、标记，或放大一块区域 |
| `robot.image(camera)` | 当前画面，numpy 数组 |
| `robot.camera(camera)` | 相机的焦距、中心和位姿 |
| `robot.state()` | 两只手的位置、角度、夹爪状态和已用步数 |
| `robot.task` | 任务指令和起始姿态 |

```python
p = robot.to_world('head', (236, 250)); print(p)                      # 画面上积木的一个像素：它在哪里？
robot.goto('left', (p[0], p[1], 0.88), pitch=90, yaw=0, grip='open')  # 移到它上方，手朝下，夹爪张开
robot.look('left_wrist')                                              # 下去之前再看近一点
```

只有动作会消耗 RoboDojo 给每个任务规定的步数。做不到的动作会报错，说明改成什么就能到，机器人不动。速查把这些内容放在一屏里（[prompts/quick.zh.md](prompts/quick.zh.md)），完整提示词是 prompts/01_rules.md 到 06_checking.md。

## 环境要求

- Linux x86_64，内核 5.13 或更新，并且启用了 Landlock（`/sys/kernel/security/lsm` 里有 `landlock`），代码沙箱要用它。在 5.15 和 6.8 内核上验证过。
- RoboDojo 的仿真器（Isaac Sim 5.1）需要 NVIDIA RTX 显卡。一局大约占 8.5 GB 显存和 10 GB 内存。只接实体机器人的看板不需要显卡，也不需要 RoboDojo。
- 装好资产和 XPolicyLab 的 [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo)，以及 conda。我们用的是提交 `87c8315` 和 XPolicyLab `30b2d4a`。官方任务描述需要 RoboDojo `fbfbbcb` 或更新的版本。

## 安装

1. 按 [RoboDojo 的文档](https://robodojo-benchmark.com/doc/usage/install-and-download/)安装 RoboDojo 并下载资产。这一步会建好 conda 环境 `RoboDojo`，仿真在里面运行。

2. 获取 SkyRUA，给它单独建一个环境：

   ```bash
   git clone https://github.com/HexaFuture/SkyRUA.git && cd SkyRUA
   conda create -n skyrua python=3.11 -y && conda activate skyrua
   pip install -r requirements.txt
   python -m pytest -q tests          # 大约十分钟，不需要仿真器、显卡和机器人
   ```

3. 复制一份配置，把 RoboDojo 的路径填进去（`ROBODOJO_ROOT`）：

   ```bash
   cp config/env.example.sh config/env.sh
   ```

4. 让 RoboDojo 能只跑选定的布局。这个补丁给它的 seed manager 加了一个环境变量 `ROBODOJO_LAYOUT_IDS`，不设这个变量时，RoboDojo 和原来一样。

   ```bash
   git -C /path/to/RoboDojo apply "$PWD/scripts/robodojo-layout-ids.patch"
   ```

5. 启动看板，打开 http://127.0.0.1:28960/ ：

   ```bash
   bash scripts/board.sh --gpus 0
   ```

第一次启动时会把 `xpolicylab/SkyRUA` 链接到 RoboDojo 的 `XPolicyLab/policy/` 下。Ctrl+C 只关掉网页服务：正在进行的对局继续运行，下次启动会重新接上（[实体机器人](#实体机器人)的会话会随看板一起结束）。要关掉一局，在首页它的卡片上点「关闭」。

| `scripts/board.sh` 的选项 | 默认值 | |
|---|---|---|
| `--port` | 28960 | |
| `--host` | 127.0.0.1 | 监听的地址，多个用逗号隔开 |
| `--key-file` | | 存放访问口令的文件，不存在时自动生成。监听别人能访问的地址时必须给 |
| `--gpus` | 有空位的都用 | 仿真可以用的显卡，例如 `0,1` |
| `--per-gpu` | 1 | 一张显卡上最多几局 |
| `--max-runs` | 8 | 这台机器上最多几局 |
| `--spare-ram` | 8 | 除对局之外留出的内存（GB） |
| `--idle-minutes` | 60 | 这么久没有运行代码的对局自动结束 |
| `--results` | `results/` | 对局记录的存放位置 |
| `--robots` | `config/robots.json`（有这个文件时） | 登记[实体机器人](#实体机器人)的文件 |
| `--name`、`--peers`、`--order` | | 见[多台机器](#多台机器) |

每开一局之前，看板会先检查显卡上在跑什么。别人的 RoboDojo 评测也计入 `--per-gpu`；留出其他程序最近十分钟的最高占用之后，还有 10 GB 显存空闲才会开。没有空位时点「开始」会被拒绝；一局结束后，它占的显卡大约一分钟内空出来。已经开始、但空位又被占走的对局最多排队 15 分钟。

## 给 agent 用

把地址和任务告诉它，例如：

> 打开 http://127.0.0.1:28960/ ，开一局 stack_blocks，种子 0，布局 0，然后进入这一局。先读「任务说明」和「提示词」，再在代码框里写 Python 完成任务。每做一步都看一下画面，再写下一步。页面显示「成功」就完成了。

窗口宽度在 1280 到 1600 像素之间时，大图按原尺寸 640 x 480 显示，屏幕上的距离就是相机画面的像素。「左右双栏」把两局放在一个页面里，一边的代码在运行时，agent 可以写另一边的代码。

agent 的浏览器在另一台电脑上时，可以转发端口（`ssh -L 28960:127.0.0.1:28960 <机器>`），或者让看板带口令监听别的地址：`--host 127.0.0.1,192.0.2.5 --key-file ~/.config/skyrua/key`。之后打开一次 `http://192.0.2.5:28960/?key=<口令>`，口令会存进 cookie。

## 不用页面

能发请求的 agent 不需要浏览器。看板设了口令时，每个请求都要带请求头 `X-Board-Key`。

| 请求 | |
|---|---|
| `GET /api/tasks`、`GET /api/task?name=stack_blocks` | 全部任务，以及它们的布局数和步数上限；某个任务的官方描述 |
| `POST /api/start` `{"task": "stack_blocks", "seed": 0, "layout": 0}` | 开一局，返回它的地址 `/s/<run>/` |
| `GET /api/prompt`、`GET /api/prompt?quick=1&lang=zh` | 完整提示词；速查 |
| `GET /s/<run>/api/state` | 阶段、指令、步数和两只手的状态；结束后有判分 |
| `GET /s/<run>/api/frame/head.jpg` | 最新画面，640 x 480；还有 `left_wrist.jpg` 和 `right_wrist.jpg` |
| `POST /s/<run>/api/code` `{"code": "..."}` | 运行代码，跑完返回 `output`、`error`、`pictures`、`steps`、`phase`；加上 `"wait": false` 马上返回 |
| `GET /s/<run>/api/cells` | 跑过的代码和输出 |
| `POST /s/<run>/api/halt` | 停下正在运行的代码和动作 |
| `POST /s/<run>/api/finish` | 结束这一局，由 RoboDojo 判分 |
| `POST /s/<run>/api/stop` | 直接关闭，不判分 |

```python
import json, time, urllib.request

def ask(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request("http://127.0.0.1:28960" + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=1900) as answer:
        return json.load(answer)

run = ask("/api/start", {"task": "stack_blocks", "seed": 0, "layout": 0})["url"]
while ask(run + "api/state")["run"]["phase"] in ("queued", "starting"):  # 1 到 3 分钟
    time.sleep(5)
answer = ask(run + "api/code", {"code": "print(robot.task)\nprint(robot.to_world('head', (236, 250)))"})
print(answer["output"] or answer["error"])
ask(run + "api/finish", {})
```

## 实体机器人

首页上除了 RoboDojo，还可以有两种真实的机器人，也可以只有它们：**双臂 AgileX PiPER-X**，带一个头部相机和两个腕部相机；**单臂 Franka Research 3**，带 Franka 夹爪、一个固定相机和一个腕部相机。页面和调用都和上面一样，agent 和人都能操控。单臂的调用不写手臂名（`robot.goto((0.45, 0.10, 0.12), pitch=90, yaw=0)`），双臂另有 `robot.both(left=..., right=...)`，让两只手臂同时动。

<p align="center"><img src="docs/robots.zh.jpg" alt="双臂 PiPER-X 仿真的一次会话：左臂夹起了红色方块" width="960"></p>

**这是真的手臂，代码一运行它就会动。会话开着的时候，急停旁边必须一直有人。** 页面上的红色「停」（或 Esc）会停下这台机器人，不管动作是谁发出的，并回答手臂是否已经停住。它要经过网络，不是急停。双栏里各有一台机器人时，它会把两台都停下；「停左边」「停右边」只停一台。

和 RoboDojo 的一局有这些不同：

- 两段代码之间时间照常流逝，场面也不能重置。
- 相机能测深度，`robot.to_world` 直接从深度图读出那一点的位置。画面是相机的原始尺寸（例如 1280 x 720），像素要靠点击得到，或者看画面上方的读数，不要在屏幕上量。
- 没有人判分。点「结束」时会问目标有没有达到，并把回答记下来。
- 按过「停」、动作没有做完、或者有别的东西动了机器人之后，机器人会被*锁住*。这时代码可以看、可以规划，但不能让它动，要有人看过现场、按了「继续」才行。
- 坐标轴和角度按机器人自己的来：x 指向它的前方，y 指向它的左边。`home()` 不会先抬高手，`contact=True` 不起作用。每种机器人的提示词里写明了它自己的规则。
- 一段代码最多跑 10 分钟。

### 没有机器人也能先试

Franka 的服务自带一个运动学仿真，桌上有一个红色方块：

```bash
echo '{"fr3": {"kind": "franka", "url": "http://127.0.0.1:7861"}}' > config/robots.json
python -m skyrua.real.franka.server --sim        # 监听 127.0.0.1:7861，让它一直开着
bash scripts/board.sh                            # 在另一个终端里运行；没有 RoboDojo 时，从 config/env.sh 里去掉 ROBODOJO_ROOT
```

首页会多出一组（连着的是仿真时叫「仿真」，有真实机器人时叫「机器人」）。选 `fr3`，写下要它做什么，然后开始。页面上的灰色横条表示这是仿真；连接实体机器人时会显示红色「真实机器人」横条。

### Franka Research 3

服务运行在和机器人直接相连的电脑上。它保持和手臂的连接（franky，基于 libfranka）以及两个 RealSense 相机的连接，规划每个动作，并检查会不会碰到桌子和手臂自己。

```bash
pip install -r requirements.txt -r requirements-franka.txt      # franky 的版本要和机器人固件匹配
python -m skyrua.real.franka.server --rig config/rig.json                  # 只看和规划，不会动
python -m skyrua.real.franka.server --rig config/rig.json --allow-motion   # 可以动
```

`config/rig.json` 描述这台机器人：它的地址、量出来的桌面高度、手指长度，以及 `external`、`wrist` 两个相机的序列号和标定位姿。每一项的含义见 [skyrua/real/franka/rig.py](skyrua/real/franka/rig.py)。这些数都不能猜：高度或位姿错了，手就会撞到桌子。先不加 `--allow-motion`，用 `robot.to_world` 测几个点，和尺子量的比一比。

服务默认只监听 127.0.0.1。看板在另一台电脑上时，启动服务要加上 `--host <它的地址>`，并在环境变量 `FRANKA_TOKEN` 里设好令牌。结束服务（Ctrl+C、SIGTERM 或关掉它的终端）时，它会先让手臂停下。服务会和夹爪多建一个连接，这样手指正在合拢时也能立刻停住；夹爪如果不接受第二个连接，启动可能要多等一分钟，服务会提示手指会停得晚一些。

发生碰撞时，机器人自身的保护会让手臂停下，之后服务不再接受动作，直到有人在机器人旁边检查过并恢复它（服务监听的是别的地址时，换成 `--host` 给的那个）：

```bash
curl -X POST -H "Authorization: Bearer $FRANKA_TOKEN" http://127.0.0.1:7861/api/recover
```

### 双臂 PiPER-X

双臂通过 [URAI](https://github.com/HexaFuture/URAI) 控制，它是一个独立的服务，负责规划和执行动作。URAI 不包含在这个仓库里，它目前的公开版本也还不够用，服务还必须：

- 支持 `GET /api/harness/model` 和 `POST /api/harness/observe`；
- 能规划 `goto`、`home`、`gripper`、`wait` 这几种动作，并支持 `planning_only`；
- 动作结束后保持姿态（`completion: "hold"`）。

这些请求的格式见 [HexaShell 的指南](https://github.com/HexaFuture/HexaShell/blob/main/docs/adding_benchmarks_and_robots_zh.md)第 11.3 节。SkyRUA 还要用到 `POST /api/cancel` 和 `GET /api/state` 里的计数 `cancel_epoch`，URAI 靠它保证按停之后不会再有动作开始。

### 告诉看板

`config/robots.json` 登记这台电脑能连到的机器人（示例见 `config/robots.example.json`）：

```json
{
  "piper-x": {"kind": "urai", "url": "http://192.0.2.10:7860", "title": "bench 1"},
  "fr3": {"kind": "franka", "url": "http://127.0.0.1:7861", "speed_m_s": 0.12}
}
```

`speed_m_s` 是手移动的速度，默认 0.12 m/s，最大 0.5。服务如果要让别的电脑访问，就必须设令牌。看板从环境变量 `URAI_TOKEN` 或 `FRANKA_TOKEN` 读取令牌，也可以用 `token_env` 指定别的变量名；令牌不写进这个文件。

一台机器人同一时间只有一个会话。看板停止时会话随之结束，超过 `--idle-minutes` 没有运行代码也会自动结束，手臂停在原处。

手臂运动时，如果会话进程或看板的管理进程意外退出，动作会被取消。如果两个同时没了，或者看板所在的电脑、网络断了，就要看机器人的服务：Franka 的服务发现一个动作 3 秒没有人跟踪，就会把它停下；**URAI 没有这样的监视，已经开始的动作会一直做完**，除非有人在机器人那边停下它：用 URAI 自己的控制台，或者按急停。

### 请求

和普通对局相同，区别如下：

| 请求 | |
|---|---|
| `GET /api/runs` | `robots`：每台机器人的种类、在哪台机器上、能不能连上、能不能动，以及正在使用它的会话 |
| `POST /api/start` `{"robot": "fr3", "instruction": "把红色方块放到蓝色方块上。"}` | 开始一个会话。机器人正在被使用时 `ok` 为 false，`url` 指向正在使用它的会话。两台机器上有同名的机器人时，用 `"machine"` 说明是哪一台 |
| `GET /s/<run>/api/prompt`、`?quick=1&lang=zh` | 这种机器人的提示词；它的速查 |
| `GET /s/<run>/api/frame/external.jpg` | 一张新画面；拿不到时返回 503 和原因。`?any=1`：最后一张，不管多旧（时间见 `api/state` 的 `board.ages`） |
| `POST /s/<run>/api/code` | 回答里多一项 `held`：是不是要先按「继续」，机器人才能再动 |
| `POST /s/<run>/api/halt` `{"hold": true}` | 停下；`ok` 和 `moving` 说明手臂是否已经停住，`held` 说明是不是要先按「继续」，代码才能再让它动。会话没有应答时，看板会自己让机器人停下，这时 `moving` 和 `held` 是 null |
| `POST /s/<run>/api/go_on` | 按停之后，有人看过现场再继续 |
| `POST /s/<run>/api/finish` `{"done": true, "note": "..."}` | 结束会话并附上报告 |

断开连接不会让机器人停下，要停就发 `halt`。

## 工作方式

```
浏览器或 agent ── HTTP ──> 管理进程                  首页、对局页面、口令、其他机器
                             │  启动、跟踪、结束
                             v
                           RoboDojo 评测             每局一个：一个任务，一个布局
                             ├─ 仿真客户端           用 RoboDojo 的环境，占显卡
                             └─ 策略服务端           用 SkyRUA 的环境：这一局的状态、机器人的调用
                                  └─ Python 会话     在沙箱里运行页面上写的代码
```

每一局都是用 RoboDojo 自己的 `scripts/robodojo.sh eval` 跑的一次评测，策略是 SkyRUA。策略的动作来自页面上的代码，没有代码运行时仿真就不往前走。代码能拿到的和普通策略一样：三个相机的画面、机器人自身的状态和任务的文字说明。它拿不到物体的位姿和深度图，得分要到结束之后才有。某一点在世界里的位置要从画面里算出来。

实体机器人没有评测。管理进程为每个会话启动一个进程，里面是同样的沙箱 Python 会话，它通过 HTTP 和机器人的服务通信：

```
管理进程 ──> 一台机器人的会话 ── HTTP ──> 机器人的服务      规划、检查并执行每个动作
               └─ Python 会话
```

## 多台机器

每台机器各跑一个看板，名字各不相同，口令相同。在其中一台上写明其他几台，它的首页就显示全部对局，并在有空位的机器上开新的。各台机器的实体机器人也会显示在这里；只接了实体机器人的机器不开对局。某台机器没有应答时，它的机器人仍然列着，标为连不上。

```bash
bash scripts/board.sh --name sim-2 --host 192.0.2.2 --key-file ~/.config/skyrua/key             # 第二台
bash scripts/board.sh --name sim-1 --peers sim-2=http://192.0.2.2:28960 --key-file ~/.config/skyrua/key   # 第一台
```

加上 `--order sim-2,sim-1` 会先用第二台。

## 一局留下的记录

```
results/<机器>_<时间>_<任务>_s<种子>_l<布局>/
  run.json, gpu_check.json, robodojo.log       启动参数、开局前显卡上的情况、RoboDojo 的输出
  <任务>_s<种子>_l<布局>-<时间>/
    result.json                                是否成功、得分（0 到 100）、步数、用时
    task.md                                    指令和官方描述
    cells.jsonl, cells/                        每段代码和它的输出、报错、机器人调用
    states.jsonl, events.jsonl                 每个动作之后手臂的状态；动作和错误的记录
    frames/, pictures/                         开始时、每段代码之前和结束时的相机画面；robot.look 拍的图
    workspace/                                 代码可以写文件的目录
```

RoboDojo 自己的结果和每个相机的录像在它的仓库里：`eval_result/RoboDojo/<任务>/SkyRUA/`。

实体机器人会话的记录在 `results/<机器>_<时间>_<机器人>/`，代码、输出和画面的存放方式相同。其中 `result.json` 是点「结束」时的报告，`final_state.json` 是结束时机器人的状态。画面只保存最后一个动作之后拍到的，所以紧接着运行下一段代码时，可能会缺一张。

## 安全

能打开页面的人就能在沙箱里运行代码，也能启动仿真。**如果连接了实体机器人，他们也能驱动机械臂。**

- 默认只监听 127.0.0.1，监听别的地址必须设口令。如果别人也能登录这台机器，请始终加上 `--key-file`：他们同样能访问 127.0.0.1。连接是普通 HTTP，网络上可能有人窃听时，请在前面加 VPN、SSH 隧道或 HTTPS 代理。
- 接了实体机器人的看板一律要设口令；机器人的服务只要允许别的电脑访问，就必须设令牌。能直接连到服务的人，不经过看板也能让手臂动。沙箱里的代码连不到服务，也拿不到令牌。
- 代码在单独的进程里运行，运行之前先用 Landlock 和 seccomp 锁住。它能读 Python 的安装目录、软件包和系统库，只能写自己的工作目录；不能使用任何 socket，不能启动程序或进程，不能给别的进程发信号。锁不上时，代码一律不运行。
- 一段代码的上限：计算时间 120 秒，总时长 30 分钟（实体机器人 10 分钟），单个文件 256 MB，地址空间 24 GB。
- 没有限制的：代码可以知道某个路径是否存在、文件有多大，也可以往工作目录里写文件直到磁盘写满。

## 仓库内容

| | |
|---|---|
| `skyrua/board/` | 管理进程和页面、这台机器上的对局、显卡检查、策略服务端里的一局 |
| `skyrua/kernel/` | 沙箱里的 Python 会话 |
| `skyrua/robot/`、`skyrua/motion/`、`skyrua/vision/` | 机器人的调用和返回值、动作、相机和测量 |
| `skyrua/real/` | 实体机器人：会话、调用和相机；`franka/` 是 Franka 的服务和它的仿真 |
| `skyrua/xpl/`、`xpolicylab/SkyRUA/` | RoboDojo 的策略接口 |
| `prompts/` | 提示词、速查和使用说明；`urai/` 和 `franka/` 是实体机器人的 |
| `tests/` | 测试，用画出来的桌面代替仿真器，用替身代替机器人；沙箱的测试需要 Landlock |

## 许可证

[Apache License 2.0](LICENSE)。[NOTICE](NOTICE) 说明了哪些内容来自 [HexaShell](https://github.com/HexaFuture/HexaShell)、[RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo)、[XPolicyLab](https://github.com/XPolicyLab/XPolicyLab)、[URAI](https://github.com/HexaFuture/URAI) 和 Franka 的 [franka_description](https://github.com/frankarobotics/franka_description)。RoboDojo 和 URAI 是独立的项目，不包含在这个仓库里。
