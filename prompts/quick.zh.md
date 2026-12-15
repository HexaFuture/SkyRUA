## 怎么用
在代码框写 Python，按「运行」或 Ctrl+Enter。变量、函数会保留到下一段；
robot、np、math 已经有了。要看的东西用 print 打出来。
点相机画面不会动机器人，只把那一点填进代码：
   p = robot.to_world('head', (466, 219)); print(p)
任务做对的那一刻这一局自动结束；没结束就说明还差一点。
多数任务最后要松开两只手并 robot.home()。
只有移动消耗步数，看图、换算、思考都不消耗。

## 移动（消耗步数）
robot.goto('left', (x, y, z), pitch=90, yaw=0, grip='open')
   移动夹持点（两指中间）；角度不写就沿用上次的；grip 边走边张合
   by=(dx, dy, dz)  相对现在的位置      dry_run=True  只试算，不动
   contact=True  按、推、插时用         gentle=True   慢一点
   path='line' 必须走直线               path='swing'  允许走弧线
robot.gripper('left', 'close')   'open'、'close' 或 0~1
robot.home()   双臂回初始位；robot.home('left') 只回一只
robot.wait(25)   原地等 25 步（最多 200）

## 看（不消耗步数）
robot.look('head')   看图；'all' 三个相机；grid=True 画像素网格
   crop=(x0, y0, x1, y1), zoom=3  放大一块，读像素更准
   marks=[('world', (x, y, z), '目标')]  把世界坐标画在图上
robot.to_world('head', (x, y))   像素 → 世界坐标
   z=0.80  知道高度时用（物体顶面、碗口、桌面 0.765）
   pair=('left_wrist', (x2, y2))  同一个点在另一个相机里的像素
robot.to_pixel((x, y, z), 'head')   世界坐标 → 像素
robot.state()   手的位置、角度、夹爪、步数      robot.task   任务
robot.image('head')  numpy 图像      robot.camera('head')  相机参数

## 返回值可以在代码里用
m = robot.goto(...)     m.ok  m.at  m.blocked  m.steps
g = robot.gripper(...)  g.holding（True 夹住了）  g.width_m  g.opening
p = robot.to_world(...) p[0], p[1], p[2]  或 p.xyz

## 坐标
单位是米和度。x 向右，y 向前（远离机器人），z 向上；桌面 z = 0.765。
左臂底座 (-0.30, -0.45)，右臂 (0.30, -0.45)，各管各的一侧。
pitch 90 是垂直向下，0 是水平；手往前够时减小 pitch。
垂直向下时，yaw 0 沿 x 合拢，yaw 90 沿 y 合拢；张开最宽 8.9 cm。
能够到多远（z 0.80）：pitch 90 到 y = 0.00，60 到 y = 0.15，
                      45 到 y = 0.20，0 到 y = 0.30。
垂直向下时夹持点最低离支撑面 1.5 cm。

## 抓和放的顺序
to_world 得到位置 → 物体上方 8~10 cm（手指沿窄边，grip='open'）
→ 直线下降到顶面以下 1.5~2 cm → close → 看 g.holding
→ 抬高 8~10 cm → 目的地上方 → 下降到物体底面离支撑面约 1 cm
→ open → 直线抬起 → 最后 home。每一步做完看一眼图。
按按钮：先 close，到按钮上方，再用 contact=True 往下，只压过一点点。

## 出错会抛异常，这一段代码停在那里
NotExecuted  够不到，没有动；消息里有够得到的替代
Blocked      碰到东西停下了       Dropped  手里的东西掉了
更多说明：「提示词」里的完整提示词，或 help(robot.goto)
