# LESSONS_LEARNED

每次动手前读一遍，做完补上新踩的坑。

## 2026-12-18 更新到 GitHub main + 去防御

- **线上的 `~/work/SkyRUA` 是"热"的，不能在里面改**。看板每次请求都从磁盘现读 `static/*.html|js`，真机会话是新起的 Python 进程，从这棵树 import。在活树里 rebase、解冲突或改代码，页面和下一个真机会话会马上用上半成品。做法：活树只做 `git commit` 这类不改文件内容的操作，改动放到 `git worktree add ~/work/SkyRUA.wt <分支>` 里做、测，部署时才把活树切到最终提交，然后立刻 `systemctl --user restart skyrua-board`。
- **foldrobot 直连 GitHub 会报 HTTP/2 stream 错误**。用 `git -c http.version=HTTP/1.1 fetch origin main` 能一次成功。不要 push：仓库是 HexaFuture 的。
- **本机没有配 git 身份**。提交时用 `git -c user.name=... -c user.email=...`，不要改全局配置。
- **和 main 冲突的都是措辞**：main（9001bff）把页面和提示词里的"真机"统一成"真实机器人 / 仿真"，本地改成了"硬件"。冲突块取 main；接管相关的代码和文案不在冲突块里，是自动合进来的。合完要 grep 一下旧词（真机、硬件），README_zh 里描述界面文字的句子要跟着页面改。
- **基线测试有 3 个原有失败，跟改动无关**：`test_franka::...Guiding...`，以及 `test_manager` 里两个用例（`test_why_a_machine_is_full` 要求 2 个空位，即 20 GB 可用内存）。比较测试结果时要按失败用例的名字集合比，不能只比数量。`test_robot_sessions::test_a_robot_beside_robodojo` 也会开一局仿真，测试里显卡是假的 24 GB，但 `ram_free_gb()` 读的是本机真实内存：每局要 `NEEDS_RAM_GB=10`，测试的 spare_ram 是 0，foldrobot 可用内存在 10 GB 上下波动（别的会话也在跑 pytest），低于 10 GB 就开不了局，未改动的代码单独跑同样失败，也算环境性的。全量 pytest 大约 8 分钟，两套不要同时跑。
- **去防御的边界**：只删内部数据上的兜底，以及不可能发生的分支，例如 `/proc` 下必然存在的文件、用 `os.replace` 整体写出的 JSON、同一解释器里必然有的 cv2、RoboDojo 观测里固定有的字段。下面这些不动：URAI 和 peer 的应答、HTTP 请求体、沙箱里用户代码传进来的参数、停止链路（cancel 的重试、`_see_to_motion`、watch 看门狗）、进程竞态（`/proc/<pid>` 消失、killpg 时 ProcessLookupError）。
- **`/tmp/pytest-of-robot/` 是 robot 用户下所有会话共用的**（URAI 的 uraixhexashell1.5、handover-stage 也在跑 pytest）。清理时我按修改时间删了 `pytest-*`，结果把别的会话正在跑的测试目录（pytest-8、pytest-10）也删了。以后自己的 pytest 一律加 `--basetemp=<自己的目录>`，收尾只删那个目录；共用临时目录不要按时间批量删。
