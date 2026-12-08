# kart-native：训练用的 C++ 物理引擎

`kart-train` 训练 AI 时，每个模拟进程原本是 `node env-server.mjs`（JS 引擎，直接用 `client/` 的物理源码）。
这个目录是同一套物理的 C++ 实现，编译成一个程序 `kart-native-env`，命令行参数和对训练程序的应答与
JS 版完全相同，只是快。训练面板“新建任务”里的 **物理引擎** 下拉框选 “C++ 原生” 就会用它。

它只用于训练。网页游戏（`client/` 的 JS/WASM、Docker 部署、`server-go`）一个文件都没有动，照旧构建和部署；
导出指法、回放、AI 榜仍然走 JS。

## 结果和 JS 一样吗

设计目标是**逐位相同**：同样的按键，每一拍的位置、速度、气量、圈数、观测值、奖励都和 JS 引擎是同一个二进制数。
做法：

- 每个 JS 数字在 C++ 里都是 `double`，`Math.fround` 写成一次 `float` 往返，位置和 TypeScript 源码一一对应；
  运算顺序照抄，编译时禁止乘加合并（`-ffp-contract=off`）和 fast-math。
- `Math.sin/cos/atan2/exp/hypot/round/max/min` 按 V8 的算法重写（`src/jsmath.h`）。V8 在 Apple 芯片上编译时会把
  `a*b+c` 合并成一条 FMA 指令，在 x86-64 上不会，两者最后一位偶尔不同；本引擎在 arm64 上按前者、其它平台按后者。
- 赛道、车辆参数、速度档、改装这些“加载”逻辑没有重写：`tools/dump-scene.ts` 直接运行 JS 引擎自己的加载代码，
  把结果写成场景文件（`.kns`），C++ 只读这个文件。

实测（2026-12-07，这台 Apple 芯片 Mac，Node 26）：

| 检查 | 结果 |
|---|---|
| 数学函数对比 Node（13 个函数各 150 万组输入） | 0 处不同 |
| 同一串动作在 JS 和 C++ 里各跑一遍，逐拍比较约 190 个量（`tests/run-parity.py`） | 40 张地图、约 600 万拍，0 处不同 |
| 其中的配置 | 个人/组队、标准/无限/真无限/S3/韩服复古 Pro、17 辆车（含摩托车、练习车）、操作频率 62.5/31.25/15.6 Hz、带速起步、倒车起步、KSV 参考奖励与走线起步、弱点路段多练、评测模式 |
| 跑到过的路面和状态 | 滑轨（10 张滑轨图全部）、跳台、加速带、减速路面、冰面、磁力路面、黑洞路面、充能路面、复位面；起步加速、小喷、氮气、双喷、充电系统、三段加速、撞墙、掉落救援、完赛 |
| 回放一份 JS 导出的 98.288 秒指法（`tests/replay-check.mjs`） | 6144 拍的车辆状态全部相同，完赛时间同为 98288 ms |
| **有动态机关的 100 张图**，同样的逐拍对比，另外每拍比较全部机关三角形的校验值 | 三轮共约 900 万拍，0 处不同（汽车 1587 与摩托车 146、个人/组队、训练/评测模式） |
| 其中真的碰到机关的拍数 | 车附近有机关碰撞面 125 万拍，车轮压在机关上 3.3 万拍，车身碰到机关 6500 拍，被机关压住 1362 拍 |
| 100 张图各自只让机关动 8 分钟（不放车，探测点沿赛道走，`tools/trace-obstacles.ts`） | 300 万拍，机关三角形、射线和盒体查询的结果全部相同 |
| 在 8 张机关图上由 JS 引擎跑出指法，再由 C++ 回放 | 79399 拍状态全部相同；其中 4 场完赛，时间相同（如 gold_I04 109.936 秒，途中被机关压到 32 拍；camelot_I01 途中救援 51 次） |

这些对比说明的是“跑到过的情况”相同。随机驾驶跑不到所有分支（例如高墙路面 HW，没有一张可训练地图用到它），
没跑到的部分靠的是逐行照抄源码。x86-64 和 Windows 上**没有运行过**（只确认了 x86-64 能编译）。

## 速度

同一台机器，车 1587。没有机关的图（village_R01）：

| | JS | C++ | |
|---|---|---|---|
| 单核、8 辆车、每秒决策数（两种引擎自带的 8 秒测速） | 约 2.0 万 | 约 7.7 万 | 3.8 倍 |
| 实际训练（16 进程 × 12 辆车，Apple GPU 更新网络），每秒决策数 | 约 6.4 万 | 约 9.9 万 | 快 54% |

实际训练里模拟占的时间从 15% 降到 3%，剩下的时间是神经网络的推理和更新，引擎再快也省不出来。

有机关的图上 JS 本身慢得多（每条射线、每次车身碰撞都要把附近机关的三角形挨个算一遍），C++ 的优势更大：

| 单核、8 辆车、每秒决策数 | JS | C++ | |
|---|---|---|---|
| world_R06（1 个机关） | 约 7300 | 约 3.7 万 | 5.1 倍 |
| gold_I04（12 个机关） | 约 6300 | 约 3.5 万 | 5.6 倍 |
| brodi_R02（21 个机关） | 约 6500 | 约 3.8 万 | 5.9 倍 |
| forest_R06（22 个机关） | 约 2700 | 约 1.4 万 | 5.4 倍 |
| factory_I07（21 个机关） | 约 2300 | 约 1.6 万 | 6.9 倍 |

world_R06 的实际训练（16 进程 × 12 辆车）：JS 约 2.6 万决策/秒（模拟占 57%），C++ 约 6.3 万（模拟占 15%），快约 2.5 倍。

## 哪些情况仍然用 JS

选了 C++ 以后，遇到下面的情况训练会自动改用 JS 引擎，并在训练日志里写一行原因，结果不受影响：

- 计时赛里保存幽灵录像（`KART_KSV`）的那个评测进程。
- 8 ms 一拍的比赛（训练一直是 16 ms 一拍，这只是场景导出时的一道保护）。
- **JS 物理源码改过，而 C++ 还没跟着改**（见“JS 物理改了以后”一节）。
- 这台电脑没有编译好的程序，也没有 C++ 编译器。

299 张可训练地图现在都能用 C++ 引擎，包括 100 张有动态机关（移动障碍）的图（2026-12-07 移植，见下一节）。
道具赛、巨人、LTE、抓地赛这些训练环境本来就不创建的玩法没有移植。

## 动态机关

转动的齿轮、来回移动的锤子、会压扁车的机关，在 JS 里由 `resources/track-prs-animation.ts`（关键帧动画）、
`resources/moving-obstacle.ts`（每拍把机关的三角形变换到当前位置并算出移动速度）、`world/obstacle-surface.ts`
（射线和车身盒子的碰撞查询）和 `bench/obstacle-scene.ts`（每场比赛一份机关状态）完成，C++ 在 `src/obstacles.cpp` 里逐行照做：

- 哪些物体算机关、哪些三角形参与碰撞，仍由 JS 引擎自己的 `admitMovingObstacle()` 判定；`tools/dump-scene.ts` 把结果连同
  节点树和动画关键帧写进场景文件（`OBST` 段），C++ 不解析赛道文件。
- 每拍的顺序和网页一致：车先用上一拍提交的机关碰撞面算物理，机关再更新，然后登记车附近的机关（最多 8 个），提交为下一拍的碰撞面。
- 远处的机关每 1/3 秒才更新一次、救援后机关动画重新对齐，这些细节也照搬。
- 同一个进程里的多辆车共用一条赛道。JS 里“当前碰撞面”挂在赛道对象上，是最后跑过一拍的那辆车留下的，下一辆车在起点落地时会读到它；
  C++ 保留了这个行为（`Scene::obstacleSurface`）。
- 车身盒子和三角形的相交判断是 13 条互不依赖的分离轴取“或”，C++ 把最便宜的 3 条提到前面先算，结果不变，机关图上快了两到三成。

## JS 物理改了以后

C++ 是照着 JS 手工移植的，`client/src/driving/` 等源码一改，两边就可能不一样。为了不练出和游戏不一样的结果：

- `ported-sources.json` 记着移植时每个 JS 源文件的指纹（64 个文件，清单在 `tools/stamp-sources.py`）。
- 每次训练前 `kart-train` 会核对；有文件变了就改用 JS 引擎，日志和面板的下拉框提示里会写出是哪个文件。

把改动移植过来的步骤：

```bash
sh build.sh
```

```bash
python3 tests/run-parity.py --client ../kart-train/webclone/KartSim-src/client --maps village_R01,china_I08,desert_I11,world_R06 --decisions 6000 --races 8 --flying --style forward --obstacle-ticks 20000
```

```bash
python3 tools/stamp-sources.py ../kart-train/webclone/KartSim-src/client
```

第二步全部 `IDENTICAL` 之后再执行第三步（`world_R06` 有机关，`--obstacle-ticks` 会另外只让机关动起来对比）。对比用的是构建副本里的
JS 源码，而指纹核对的是 `kart-train/webclone/bench/` 里的那一份：改了 bench 里的文件要先让构建副本同步（开始一次训练，或在
`webclone/rl` 里执行 `train.prepare('world_R06')`）再对比。

注意：对比通过不等于改动一定被跑到了。2026-12-07 的三处改动里，漂移起手的乘法顺序和撞墙转向冲量的上限在上面这组对比里新旧程序都通过；
起步加速窗口的按键时间（`kartenv.ts` 的 `commandTime()`，只影响“按键触发双喷”的指法回放）也一样，是专门造了一份在第 6 拍松开前进键的
指法才看到旧程序在第 6 拍出错、新程序 900 拍相同。所以改了哪一行就要对着源码把那一行移植过来，并想办法让那一行真的被跑到。

## 编译

需要 C++17 编译器。Mac 装了 Xcode 命令行工具就有 `clang++`。

```bash
sh build.sh
```

`sh build.sh check` 还会编译并运行数学函数对比。Windows 用 `build.bat`（依次找 `clang++`、`g++`、`cl`），**没有在 Windows 上试过**。
选了 C++ 引擎而程序还没编译时，训练程序会自己调用这个脚本。

## 怎么用

- **面板**：新建任务 → “简单”或“进阶” → 物理引擎 → C++ 原生（更快）。选择保存在本机
  （`kart-train/webclone/local/engine.json`），之后派出的每个训练都带上 `--engine native`。
- **命令行**：`train.py ... --engine native`，或环境变量 `KART_ENGINE=native`。
- 训练日志第一行的 `engine=native` 表示真的用上了；`engine=js` 加一行 `WARNING` 是改用了 JS。

## 目录

| 文件 | 内容 | 对应的 JS |
|---|---|---|
| `src/jsmath.h` | JS 数字和 `Math.*` 的语义 | V8 |
| `src/vehicle.h` | 车辆的数据和各函数声明 | `driving/initial-state.ts` 等 |
| `src/driving_core.cpp` | 帧、2 ms 子步、悬挂、驱动力、阻力、积分 | `frame-update` `frame-pipeline` `surface-forces` `continuous-motion` `drift-gauge` … |
| `src/driving_tires.cpp` | 转向与轮胎、路面指令、朝向积分 | `steering-tires` `road-consumers` `orientation-*` |
| `src/driving_contact.cpp` | 车轮探测、特殊路面、盒体相交、撞墙响应、自动复位 | `wheel-probe` `special-road` `collision-geometry` `track-collision` … |
| `src/driving_state.cpp` | 气量、氮气、双喷、组队气量、指令、复位、滑轨 | `collision-gauges` `booster-state` `team-gauge` `vehicle-commands` `rail-*` … |
| `src/world.cpp` `src/track.h` | 射线/盒体查询、过门、路线进度 | `world/static-track-surface` `collision-routing` `route` `gates` `route-state` |
| `src/obstacles.cpp` `src/obstacles.h` | 动态机关：关键帧动画、三角形快照、机关碰撞面、每拍的更新/登记/提交 | `resources/track-prs-animation` `resources/moving-obstacle` `world/obstacle-surface` `world/obstacle-lifecycle` `bench/obstacle-scene.ts` |
| `src/env.cpp` | 起跑、练习起点、救援、按键分发、完赛 | `bench/kartenv.ts` `input/driving-input.ts` |
| `src/rl.cpp` | 观测、奖励、重置、驾驶体检 | `bench/kartrl.ts` 等 |
| `src/server.cpp` | 命令行、KRL1 协议、测速、跟踪输出、指法回放 | `bench/env-server.ts` |
| `src/scene.cpp` | 读场景文件 | `tools/dump-scene.ts` 写 |
| `tools/dump-scene.ts` | 用 JS 引擎的加载代码写场景文件 | |
| `tools/trace-js.ts` | JS 引擎逐拍输出，供对比 | |
| `tools/trace-obstacles.ts` | JS 引擎只让机关动起来（不放车）逐拍输出，供长时间对比 | |
| `tests/` | 数学对比、逐拍对比、指法回放对比、覆盖情况统计 | |

没有用 Rust：这台机器只有 C++ 编译器，而且两种语言在这里得到的结果和速度不会有差别。
