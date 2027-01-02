# kart-native：训练用的 C++ 物理引擎

`kart-train` 训练 AI 时，每个模拟进程原本是 `node env-server.mjs`（JS 引擎，直接用 `client/` 的物理源码）。
这个目录是同一套物理的 C++ 实现，编译成一个程序 `kart-native-env`，命令行参数和对训练程序的应答与
JS 版完全相同，只是快。训练面板“新建任务”里的 **物理引擎** 下拉框选 “C++ 原生” 就会用它。

训练和 Unity 客户端（`../kart-client`，含多人竞速赛和道具赛）共用这套 C++ 物理。网页游戏、指法导出和 AI 榜使用 JS 实现。

## 射线物理版本

- 新比赛和训练默认使用第 2 版。轮胎等射线求交的四处点积按国服坐标顺序累加，对应本项目的 x、z、y。仅静态路面的正行列式阈值用双精度。
- `tests/replay-check.mjs` 读取指法顶层的数字 `physicsVersion`。未标记的文件与版本 1 按旧版 x、y、z 顺序计算，其他未知版本会报错。指法格式版本与物理版本相互独立。
- 原生训练服务与 `tools/dump-scene.ts` 在 `noLink` 后接受 `physicsVersion`（训练参数下标 39）。`--replay <scene.kns> <edges.txt> <states.txt> [auto|keys|assist] [1|2]` 默认用旧版。既有按键和每拍时长保持不变。
- `sh build.sh check` 检查 #27 的实测射线及两个方向的阈值。用 `tests/run-parity.py --physics-version 1` 或 `--physics-version 2` 可指定两端的物理版本。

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

这些对比说明的是“跑到过的情况”相同。随机驾驶跑不到所有分支（例如高墙路面 HW，只有 fengshen_R01、fengshen_S03、fengshen_S04 有，由 `tests/tracks` 的 `surfaces` 专门开到），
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
巨人、LTE、抓地赛、夺旗等玩法没有移植；多人赛和道具赛只有 Unity 客户端用（见“多人赛”一节），训练环境不创建。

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
- 机关离车多近才登记、多远才降低更新频率，都看机关的半径。训练环境按三角形算半径；网页按场景里这个机关的包围盒算（上一帧的）。
  客户端的场景文件带 `BNDS` 段，有它就照网页算。

## 活动路面和赛道事件

`movable=true` 的路面不在静态路面里，每拍按场景动画重新摆放，车站在上面会被它带走；事件物体改变车的大小或重力、播放特效。
两者只有客户端的比赛（单人、多人）使用，数据来自场景文件可选的 `TREE` `MOVE` `EVNT` 段；没有这些段的赛道不会多跑任何代码，训练环境也不创建它们。

- 每拍：先用**上一帧画面**的节点矩阵摆好活动路面，再算车；之后更新机关和事件，登记车附近的，提交给下一拍；最后把场景推进到这一拍。
- 射线：活动路面和静态路面一样近时算活动路面，机关必须严格更近才算。盒体查询里活动路面的三角形排在静态的前面。
- 事件碰过一次后要等 3 秒多才会再次生效；刚载入时也要等这么久，网页把这段时间当作“未知的初值”。
- 活动路面的侧推方向（`auxiliaryDirection`）取自文件里的姿势，不跟着转；法线的算法和机关的不同（乘以倒数，不是相除）。照搬，不要统一。

对比：`tests/tracks/run.py`（见下面“赛道的对比”），读文件的部分另有 `tests/roads/`。

## 客户端的比赛：单人和多人

`src/multi.cpp` 里的 `LocalRace` 是玩家自己这一辆车在赛道上的部分，单人和多人共用：每拍的顺序、分段复位、传送门、随机关移动的
水雷和弹簧、变形动画、单圈计时。`MultiplayerRace` 在它上面加多人赛的规则：按服务器给的绝对时间起跑、起步加速窗口、完赛后滑行、
强制结束、和其他车的碰撞、追赶/尾流/充电时间系数、组队气量；`src/item_effects.cpp` 是道具赛里车受到的全部效果。其他玩家的位置预测、
道具规则、网络收发由客户端负责（C 接口在 `../kart-client/native/kart_client.h`）。

`src/solo.cpp` 的 `SoloRace` 是网页的计时赛：7 秒倒计时（车在这段时间里已经按拍计算）、起步加速、复位、完赛。客户端的单人赛用它，
时间由调用者给。训练用的仍是 `src/env.cpp` 的 `KartEnv`，两者互不影响。

多人赛的对比用网页自己的比赛代码（`ActiveRaceCoordinator`、`RemoteFleet`、运动包编解码）在 Node 里跑一整场多车比赛，把交给每辆车物理的东西
记下来，再由 C++ 经 C 接口重放，逐拍比较 373 个量：

```bash
sh tests/multi/build.sh
```

```bash
python3 tests/multi/run.py --client ../kart-train/webclone/KartSim-src/client --profiles <放着 kart-profiles.json、kart-builds.json、kart-remotes.json 的文件夹>
```

道具效果按最新网页客户端（b2e55a8）移植。训练用的网页副本更旧时，带道具的场次改用 `tests/tracks/run.py --modes items`（见下面）。

`kart-remotes.json` 由 `tools/kart-remotes.ts` 生成（每辆车作为对手时的质量和碰撞盒）。`tests/multi/mutants.py` 故意改错引擎的一行，
看上面的对比能不能发现（要先用 `run.py --keep` 留下几场）。`tests/multi/clearance.py` 单独比较复位时躲开障碍的落点：每条赛道的每个检查点，
以及检查点两旁的位置。

`ported-sources.json` 只管训练用到的源文件；`client/src/multiplayer/{local-race-runtime,race-session-update,outgoing-race-motion}.ts`、
`timeattack/{lifecycle,driving-loop,driving-input-bridge,race-reset,automatic-reset}.ts`、`vehicle/warp-next-controller.ts`、`item/hazard-traps.ts`、
`driving/{item-effects,item-mode}.ts`、`world/reset-clearance.ts`、`input/item-input.ts` 改了以后没有自动提醒，要自己重跑这组对比。

## 赛道的对比

`tests/tracks/run.py` 用**最新网页客户端**自己的代码在真实赛道上跑，再由 C++ 重放同一份脚本，逐拍比较每个量的每一位。每条赛道七种：

- `world`：没有车，只有会动的路面、机关、事件和陷阱，一分钟，中间重新开始一次；探测射线和盒子沿路线走，也停在每个会动的三角形和事件上方。
- `road`：没有车，问的是不动的东西：每个静止三角形一条射线，每道路线门正反各穿一次，路线的投影、前瞻和重新归段，每一段的复位位置；另对整条路线和全部静止三角形算一个摘要。
- `solo`：网页的计时赛。车按脚本开，每到一处之前被放到活动路面、事件、传送门、陷阱前面，保证真的碰到；中间重开一次，最后完赛。第二场 `<赛道>.gates` 依次穿过路线的每一道门，所以每一段都开到。
- `surfaces`：计时赛，把车依次放到这条赛道上每一种有名字的路面上（加速、减速、弹跳、吸附、充能、复位、轨道……），各三次：静止、带着速度、侧着滑；再把车开到每一个会动的障碍物跟前、旁边、上面和压板下面；起跑前很久就按住前进键。只有墙面用的名字、整块压在别的路面下的名字单独列出。
- `recorded`：网页播放指法文件的计时赛（`timeattack/ai-race.ts`），对照客户端单人赛真正调用的 C 接口（`kc_reset`、`kc_step_events`、`kc_rescue`、`kc_get_state` 的完赛时间）；一半赛道用速度档 4。
- `player`：玩家自己开的计时赛，对照客户端真正调用的 C 接口（`kc_reset`、`kc_start`、`kc_step`、`kc_rescue`）：起跑前 100 毫秒前后按键、松键、先按漂移再按前进，中间重开一次，最后完赛；画面、仪表和声音用的三个结构（`KcState`、`KcTrackState`、`KcSoundState`）也逐项对照网页自己的取值。
- `multi`：三辆车的多人赛，经 C 接口重放。第二场 `<赛道>.endless` 是速度档 4（无限加速房间）；网页道具赛可选的 267 条赛道另有 `<赛道>.items`，赛道按道具房间的方式载入（`itemGame`）。

`--modes items` 另跑 `tests/multi/run.py` 里所有带道具的场次（效果逐个、随机重叠、组队、起步、复位、被压扁、特殊水泡），不看 `--tracks`。

另外三种也不看 `--tracks`，是单人游戏里带任务的比赛（网页的 `license/`、`story/`、`season/campaign.ts`，`tools/trace-school.ts`）：
`school` 驾照和故事的关卡（计时赛里的道具、检查点、出界判负、提前结束）；`rivals` 故事和挑战赛的对手，跑完整场（`rivals.json`、`campaign.json`）；
`ways` 追击、逃脱和淘汰赛里录像对手在路线上的位置（`ways.json`）。

```bash
sh tests/tracks/build.sh
```

```bash
python3.12 tests/tracks/run.py --web <网页的 client 文件夹> --site <它的网站文件夹> --modules ../kart-train/webclone/KartSim-src/client --karts <放着 kart-profiles.json、kart-builds.json 的文件夹> --remotes <kart-remotes.json> --content <客户端的 Content 文件夹>
```

有 `--content` 时，`surfaces`、`recorded`、`player` 和 `multi` 的车不是固定的五辆，而是轮流用客户端资源包里的全部赛车（2419 辆，两个速度档都跑到），物理数据直接取自资源包。

`tests/tracks/tracks.json` 是最后才能开的 168 条赛道；加 `--list <客户端导出时的 list.json>` 就跑客户端提供的全部赛道（928 条，含选图界面收起来的第二名字）。
`kart-client/tests/pack_scenes.py work/tracks` 再核对资源包里的赛道物理就是比较过的那一份。网页那一边的脚本和数值留在 `work/tracks/web`，只改 C++ 时不会重跑网页，几分钟就完；第一次全部跑要几个小时。
结束时写出每条赛道的哪些地方真的有车到过（`work/tracks/coverage.txt`），没到过的会换车再试三轮。
`tests/tracks/mutants.py work/tracks` 故意改错活动路面、事件、传送门、陷阱、路线、复位和计时赛各一行，看这组对比能不能发现。
`tests/tracks/lines.py work/tracks` 用计数的编译重放同一批脚本，列出引擎里从来没有跑到过的代码行：那些行只靠照抄源码保证。

## JS 物理改了以后

C++ 是照着 JS 手工移植的，`client/src/driving/` 等源码一改，两边就可能不一样。为了不练出和游戏不一样的结果：

- `ported-sources.json` 记着移植时每个 JS 源文件的指纹（66 个文件，清单在 `tools/stamp-sources.py`）。
- 每次训练前 `kart-train` 会核对；有文件变了就改用 JS 引擎，日志和面板的下拉框提示里会写出是哪个文件。
- 只有客户端比赛才用到的源文件（多人赛、单人赛流程、活动路面、事件、传送、陷阱）另记在 `ported-races.json`，对照的是最新的网页客户端，改了不影响训练：
  `python3 tools/stamp-sources.py <网页的 client 文件夹> --races --check` 列出变过的；移植并且 `tests/multi/run.py`、`tests/tracks/run.py` 都一致以后，去掉 `--check` 重新登记。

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
| `src/motion.cpp` `src/motion.h` | 一场比赛里赛道上会动的东西：活动路面、机关、事件，按网页每一帧的调用顺序（只有客户端的比赛用） | `vehicle/normal-race-coordinator` `world/render-lifecycle` |
| `src/moving.cpp` `src/moving.h` | 活动路面：三角形跟着节点走、路面速度、射线查询 | `world/moving-track-surface` |
| `src/events.cpp` `src/events.h` | 赛道事件：改变车的大小和重力、触发特效 | `world/event-queue` `vehicle/moving-track-event` `event-geometry` `event-collision-latch` `track-event-owner` |
| `src/item_effects.cpp` `src/item_effects.h` | 道具赛里车受到的效果、道具槽、道具加速 | `driving/item-effects` `driving/item-mode` |
| `src/multi.cpp` `src/multi.h` | 自己这一辆车（`LocalRace`）和它在多人赛里的规则：起跑、复位、完赛、车与车碰撞 | `multiplayer/local-race-runtime` `race-session-update` `outgoing-race-motion` `world/reset-clearance` 等 |
| `src/solo.cpp` `src/solo.h` | 网页的计时赛：倒计时、按键、复位、完赛 | `timeattack/lifecycle` `driving-loop` `driving-input-bridge` `race-reset` `automatic-reset` `start-grid` |
| `src/warp.cpp` `src/warp.h` | 传送门：闪烁、专用镜头、落点、黑边 | `vehicle/warp-next-controller` |
| `src/traps.cpp` `src/traps.h` | 赛道自带的水雷和弹簧 | `item/hazard-traps` `item/item-hazards` |
| `src/env.cpp` | 起跑、练习起点、救援、按键分发、完赛 | `bench/kartenv.ts` `input/driving-input.ts` |
| `src/rl.cpp` | 观测、奖励、重置、驾驶体检 | `bench/kartrl.ts` 等 |
| `src/server.cpp` | 命令行、KRL1 协议、测速、跟踪输出、指法回放 | `bench/env-server.ts` |
| `src/scene.cpp` | 读场景文件 | `tools/dump-scene.ts` 写 |
| `tools/dump-scene.ts` | 用 JS 引擎的加载代码写场景文件 | |
| `tools/trace-js.ts` | JS 引擎逐拍输出，供对比 | |
| `tools/trace-obstacles.ts` | JS 引擎只让机关动起来（不放车）逐拍输出，供长时间对比 | |
| `tools/kart-remotes.ts` | 每辆车作为对手时的质量和碰撞盒，供 `dump-scene.ts` 写进场景文件的 `MULT` 段 | |
| `tools/trace-multi.ts` | 用网页的比赛代码跑一场多车比赛，供对比 | |
| `tools/trace-clearance.ts` | 复位落点的 JS 一侧，供 `tests/multi/clearance.py` | |
| `tools/kart-mult.ts` | 不经过赛道，直接算出每辆车的 `MULT` 段，供 `kart-client/tools/add_multiplayer.py` 补进已导出的车辆包 | |
| `tools/trace-track.ts` `trace-world.ts` `trace-solo.ts` `track-plan.ts` `web-race.ts` `head-env.ts` | 赛道对比的网页那一边：跑什么、车放在哪里、记下哪些量 | |
| `tests/` | 数学对比、逐拍对比、指法回放对比、覆盖情况统计；`tests/multi/` 多人赛对比；`tests/tracks/` 赛道对比；`tests/traps/` 随机轨迹对比赛道陷阱的触发 | |

没有用 Rust：这台机器只有 C++ 编译器，而且两种语言在这里得到的结果和速度不会有差别。
