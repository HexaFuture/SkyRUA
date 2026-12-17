## 怎么用
在代码框写 Python，按「运行」或 Ctrl+Enter。变量、函数会保留到下一段；
robot、np、math 已经有了。要看的东西用 print 打出来。
灰色横幅是仿真；红色横幅是真实机器人，goto、both、gripper、home、wait 一运行就真的动。
思考的时候时间照走。按「停」或 Esc，手臂停在原处。
先运行：print(robot.task); print(robot.state())
        robot.look('all', tile=True)
每个新位置先用 dry_run=True 试算。动一下，看一眼。
点相机画面不会动机器人，只把那一点填进代码：
   p = robot.to_world('head', (812, 344)); print(p)
没有自动判分：做完点「结束」，说明完成了还是没有完成。

## 移动（0.04 秒算一步，步数没有上限；一段代码最多跑 10 分钟）
robot.goto('left', (x, y, z), pitch=90, yaw=0, roll=0, grip='open')
   移动的是指尖；角度不写就沿用上次的；grip 在开始动的时候张合
   by=(dx, dy, dz)  相对现在的位置      dry_run=True  只试算，不动
   gentle=True  每秒最多 5 厘米
   path='line'  必须走直线              path='swing'  允许走弧线
   hand_by=(前, 左, 上)  hand_turn=(a, b, c)  沿手自己的轴：这里的「上」
      是手的上，不是世界的上。要抬高就用 by=(0, 0, dz)
robot.both(left=dict(xyz=..., pitch=90), right=dict(by=(0, 0, 0.05)))
robot.gripper('left', 'close')   'open'、'close' 或 0~1
robot.home()     回到本次会话开始时的位置。它不会自己抬高：
   先用 by=(0, 0, 0.08) 把手抬起来
robot.wait(25)   原地等 25 步，1 秒（最多 200）

## 看（不会动）
robot.look('head')   还有 'left_wrist'、'right_wrist'、'all'；grid=True
   crop=(x0, y0, x1, y1), zoom=3  放大一块，读像素更准
   marks=[('world', (x, y, z), '目标')]  把世界坐标画在图上
robot.to_world('head', (x, y))   像素 → 世界坐标，用相机测到的深度
   没有深度（反光、透明、边缘）时：换个像素、给 z=高度，或
   pair=('left_wrist', (x2, y2))  同一个点在另一个相机里的像素
   手腕相机的像素，那只手一动就作废
robot.to_pixel((x, y, z), 'head')   世界坐标 → 像素
robot.state()   手的位置、角度、夹爪      robot.task   目标和机器人

## 返回值可以在代码里用
m = robot.goto(...)     m.ok（差 5 毫米、2 度以内）  m.at  m.err_mm
   试算说能到的，实际可能差到 2 厘米：动完以 m.ok 为准
g = robot.gripper(...)  g.holding（True 夹住了）  g.width_m  g.opening
p = robot.to_world(...) p[0], p[1], p[2]  或 p.xyz

## 坐标（这台机器人的具体数字在「机器人」里）
单位是米和度。x 指向机器人前方，y 指向它的左边，z 向上；桌面 z 约为 0。
左臂底座 (0, 0)，右臂底座在右边约 0.6 米（y = -0.6）。
垂直向下（pitch 90，roll 0）：yaw 0 沿 x 合拢，yaw 90 沿 y 合拢。
在手臂左侧、y 超过 x 的一半时，yaw 0 换成 180（合拢方向一样）或 90。
朝前是 yaw=-90, roll=180。手倾斜时 yaw=0 是朝左。
张开最宽 7 厘米。指尖离桌面至少留 0.5 厘米。
从这只手臂自己的底座算：垂直向下时 x 0.15~0.45，y 在 0.3 以内，
离桌面不能高过 0.15。要更高更远，用 yaw=-90, roll=180，并且
   pitch 60：x 0.20~0.60    45：x 0.25~0.60    0：x 0.40~0.80

## 抓和放的顺序
to_world 得到位置 → 上方 8 厘米，张开，手指沿窄边（先 dry_run=True）
→ 直线下降（gentle）到顶面以下 2~3 厘米 → close → 看 g.holding
→ by=(0, 0, 0.08) 抬高 → 目的地上方 → 下降 → open → 直线抬起。
规划只知道桌面和两只手臂，不知道物体：先抬高再横移。
每一步做完看一眼图。

## 出错时这一段代码停在那里
NotExecuted  没有动，消息里有原因      NotFound  那个像素没有深度
Stopped      按了停，或手臂受阻停下：先看画面，再按「继续」
更多说明：「提示词」里的完整提示词，或 help(robot.goto)
