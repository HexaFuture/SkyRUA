## 怎么用
在代码框写 Python，按「运行」或 Ctrl+Enter。变量、函数会保留到下一段；
robot、np、math 已经有了。要看的东西用 print 打出来。
灰色横幅是仿真；红色横幅是真实机器人，goto、gripper、home、wait 一运行就真的动。
思考的时候时间照走。按「停」或 Esc，手臂停在原处。
先运行：print(robot.task); print(robot.state())
        robot.look('all', tile=True)
每个新位置先用 dry_run=True 试算。动一下，看一眼。
点相机画面不会动机器人，只把那一点填进代码：
   p = robot.to_world('external', (412, 244)); print(p)
没有自动判分：做完点「结束」，说明完成了还是没有完成。

## 移动（0.04 秒算一步，步数没有上限；一段代码最多跑 10 分钟）
只有一只手臂，调用里不写名字。
robot.goto((x, y, z), pitch=90, yaw=0, roll=0, grip='open')
   移动的是两片指垫中间的点，指尖还要再往前 1 厘米
   角度不写就沿用上次的；grip 先张合，然后手臂才动
   by=(dx, dy, dz)  相对现在的位置      dry_run=True  只试算，不动
   gentle=True  每秒最多 3 厘米
   path='line'  必须走直线              path='swing'  允许走弧线
   hand_by=(前, 左, 上)  hand_turn=(a, b, c)  沿手自己的轴：这里的「上」
      是手的上，不是世界的上。要抬高就用 by=(0, 0, dz)
robot.gripper('close')   'open'、'close' 或 0~1
robot.home()     回到本次会话开始时的位置。它不会自己抬高：
   先用 by=(0, 0, 0.10) 把手抬起来
robot.wait(25)   原地等 25 步，1 秒（最多 200）

## 看（不会动）
robot.look('external')   固定相机；'wrist' 在手上；'all' 两个都看
   grid=True 画像素网格；crop=(x0, y0, x1, y1), zoom=3  放大一块
   marks=[('world', (x, y, z), '目标')]  把世界坐标画在图上
robot.to_world('external', (x, y))   像素 → 世界坐标，用测到的深度
   没有深度（反光、透明、边缘）时：换个像素、给 z=高度，或
   pair=('wrist', (x2, y2))  同一个点在手腕相机里的像素
   手腕相机的像素，手一动就作废
robot.to_pixel((x, y, z), 'external')   世界坐标 → 像素
robot.state()   手的位置、角度、夹爪      robot.task   目标和机器人

## 返回值可以在代码里用
m = robot.goto(...)     m.ok（差 5 毫米、2 度以内）  m.at  m.err_mm
g = robot.gripper(...)  g.holding（True 夹住了）  g.width_m  g.opening
p = robot.to_world(...) p[0], p[1], p[2]  或 p.xyz

## 坐标（这台机器人的具体数字在「机器人」里）
单位是米和度。x 指向机器人前方，y 指向它的左边，z 向上；底座在 (0, 0)。
垂直向下（pitch 90）：yaw 0 沿 x 合拢，yaw 90 沿 y 合拢。
朝前是 yaw=-90。手倾斜时 yaw=0 是朝左。
张开最宽 8 厘米。垂直向下时最低离桌面 1.5 厘米。
能够到：垂直向下 x 0.20~0.80，离桌面 0.40 以内；x 0.4 处 y 在 0.7 以内，
x 0.6 处在 0.5 以内。yaw=-90 时 pitch 45：x 0.35~0.90，0：x 0.40~0.90

## 抓和放的顺序
to_world 得到位置 → 上方 10 厘米，张开，手指沿窄边（先 dry_run=True）
→ 直线下降（gentle）到顶面以下 1.5~2 厘米 → close → 看 g.holding
→ by=(0, 0, 0.10) 抬高 → 目的地上方 → 下降（gentle）→ open
→ 直线抬起。规划只知道桌面和手臂，不知道物体：先抬高再横移。
每一步做完看一眼图。

## 出错时这一段代码停在那里
NotExecuted  没有动，消息里有原因      NotFound  那个像素没有深度
Stopped      按了停，或者发生了碰撞。碰撞之后要由现场的人先恢复，
             机器人才能再动，重试没有用
更多说明：「提示词」里的完整提示词，或 help(robot.goto)
