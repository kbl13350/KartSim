# 指法标准（`kart-ai-live-trajectory-v1`）

“指法”是一场计时赛里每个物理帧的按键事件。一帧是 16 ms，或者文件自己写明的 8 ms（见“帧长”）。本仓库里所有读写指法的地方用同一种文件：

| 位置 | 做什么 |
| --- | --- |
| 游戏 AI 榜（`client/src/timeattack/ai-input-file.ts`、`server-go/internal/data/airuns/input.go`） | 上传指法，在游戏里实跑并排名 |
| 训练面板 `kart-train/` | 任务卡“导出指法”、AI 驾驶页面“导出上一场指法”、指法重放、指法转 KSV |

训练面板导出的文件可以直接上传 AI 榜，AI 榜接收的文件训练面板也都能读，不需要转换。

## 一份最小的标准指法

```json
{
  "format": "kart-ai-live-trajectory-v1",
  "physicsVersion": 2,
  "timing": { "tickMs": 16 },
  "conversion": { "sourceConfiguration": {
    "track": "village_R01", "kart": 1587, "region": "国服", "speed": 7,
    "resourceVersion": "p3553", "personalNitro": true, "startSlot": 0 } },
  "race": { "trackId": "village_R01", "kart": { "itemId": 1587 }, "laps": 2 },
  "ticks": [
    { "tick": 0, "timeMs": 0,  "edges": [ { "action": 2, "down": true }, { "action": 5, "down": true }, { "action": 5, "down": false } ] },
    { "tick": 1, "timeMs": 16, "edges": [ { "action": 0, "down": true } ] },
    { "tick": 2, "timeMs": 32, "edges": [] }
  ]
}
```

上面这些字段是**核心**：有它们就是标准指法，重放只读它们。

## 核心字段

| 字段 | 要求 |
| --- | --- |
| `format` | 固定为 `kart-ai-live-trajectory-v1` |
| `physicsVersion` | 顶层数字 `1` 或 `2`。旧文件缺省为 `1`，新比赛写 `2` |
| `timing.tickMs` | `16` 或 `8`：一帧的毫秒数，整份文件只用这一种（见“帧长”） |
| `race.trackId` | 游戏的赛道资源编号，字母、数字、下划线，最多 64 个字符 |
| `race.kart.itemId` | 车型编号，0–65535 |
| `race.laps` | 圈数，1–9 |
| `conversion.sourceConfiguration.track` | 与 `race.trackId` 相同（不区分大小写） |
| `conversion.sourceConfiguration.kart` | 与 `race.kart.itemId` 相同 |
| `conversion.sourceConfiguration.region` | 服务器规则，如 `国服` |
| `conversion.sourceConfiguration.speed` | 速度编号，0–9（标准为 7） |
| `conversion.sourceConfiguration.resourceVersion` | 资源版本，如 `p3553` |
| `conversion.sourceConfiguration.personalNitro` | `true` 个人氮气，`false` 组队氮气 |
| `conversion.sourceConfiguration.startSlot` | 起步位，0–8 |
| `ticks` | 最多 10 分钟：16 ms 帧 1–37,500 帧，8 ms 帧 1–75,000 帧；不能跳帧 |
| `ticks[i].tick` / `ticks[i].timeMs` | 等于 `i` / `i × tickMs` |
| `ticks[i].edges` | 这一帧的按键事件，按下发顺序排列，最多 64 个；没有事件时写空数组 `[]`，不能省略 |
| `edges[].action` | 游戏的驾驶动作编号，见下表 |
| `edges[].down` | 布尔值：`true` 按下，`false` 松开 |

## 按键编号

用的是游戏自己的 `DrivingAction` 编号（`client/src/input/driving-input.ts`），与键位设置无关。

| `action` | 含义 | 默认键 |
| --- | --- | --- |
| 0 | 左转 | ← |
| 1 | 右转 | → |
| 2 | 前进 | ↑ |
| 3 | 刹车 / 后退 | ↓ |
| 4 | 漂移 | Shift |
| 5 | 使用道具 / 氮气 | Ctrl |
| 6 | 切换道具顺序 | Alt |
| 8 | 超越（气量状态） | 空格 |
| 11 | 复位 | R |

## 时间轴

- `timeMs` 是倒计时结束（GO）之后的毫秒数。倒计时不占帧，第 0 帧就是 GO。
- 第 `i` 帧的事件在 GO 之后第 `i + 1` 个物理步（每步长 `tickMs`）**之前**按数组顺序下发，然后才推进这一步物理。游戏 AI 榜、训练环境和 AI 驾驶页面都是这个顺序。
- 事件是键盘上的按下和松开，只写变化：一个键按住不放，只在按下那一帧有一个 `down: true`。
- 同一帧可以有同一个键的多个事件，顺序有意义。比如氮气是一次点按：`{5, true}` 紧跟 `{5, false}`；松油再踩是 `{2, false}` 紧跟 `{2, true}`。不能把它们合并成“这一帧结束时按着哪些键”。
- 同一帧里几个键同时变化、又不知道先后时，统一按“前进、刹车、左、右、漂移、氮气、超越”的顺序写。
- 为复现既有成绩，v1 指法训练和回放沿用每次按住漂移键只发一次起漂请求的规则。真人驾驶按国服规则处理，按住漂移键再按方向键也会请求起漂。两种模式都由车辆检查上一漂是否衰减完毕。

## 物理版本

`format` 仍为 `kart-ai-live-trajectory-v1`。顶层 `physicsVersion` 决定如何重算路面和障碍物的射线交点，与帧长、资源版本和按键规则各自独立。

- 老指法没有这个字段，按 `1` 读取。沿用 x、y、z 的点积累加次序，静态路面两侧的平行阈值都用单精度。无需修改已有文件。
- 新比赛和新训练使用 `2`。按国服坐标顺序累加，在 KartSim 坐标中为 x、z、y，每次乘法和加法都单独按单精度舍入。静态路面正侧的平行阈值用双精度比较。
- 重放、精简、补双喷和转 KSV 时保留输入的物理版本。直接改版本号可能改变路线甚至导致无法完赛。其他版本号、字符串和 `null` 均无效。
- AI 榜按物理版本区分相同按键。缺省和显式 `1` 视为同一版本。既有 KSV 录像和幽灵车直接播放位置帧，无需重新计算。

## 帧长

一份指法用 `timing.tickMs` 写明自己的帧长：`16`（每秒 62.5 帧，2026-12-06 之前唯一的规格）或 `8`（每秒 125 帧）。上面那份最小指法改成 8 ms 帧，只是 `"timing": { "tickMs": 8 }`，三帧的 `timeMs` 是 0、8、16。

- **文件按自己的帧长执行。** 游戏 AI 榜、训练面板的检查、精简、补双喷、指法重放、转 KSV 都按文件的 `tickMs` 推进比赛，16 ms 的文件和以前逐帧相同。
- **同样的按键，换一种帧长跑出来不一样。** 车辆物理在两种帧长下都按 2 ms 切片计算，这部分与帧长无关。但游戏有一部分逻辑每帧只做一次：变形状态每帧算一次、下一帧才作用到加速度上，加速器到期、双喷、集气、圈数和终点也按帧判定。帧长变了，这些生效的时刻就跟着变。
- **所以指法不能换算帧长。** 把 16 ms 指法的每个事件原样放到 8 ms 的偶数帧上，文件符合标准，车却会走偏。实测一份 98.288 秒的 16 ms 指法（城镇 高速公路），按键时刻不变、按 8 ms 帧执行：1.28 秒起车速出现差别，6.7 秒偏离超过 1 米，之后撞墙，第 1 圈没有跑完。8 ms 指法要在 8 ms 帧的环境里产生：驾驶、搜索或训练时就按 8 ms 帧模拟。
- 8 ms 帧的按键时刻细一倍，成绩的最小单位也从 16 ms 变成 8 ms。AI 榜成绩是完赛时已执行的帧数 × `tickMs`。训练指法的 `race.raceMs` 若记录的是从第 0 帧起算的末帧时间，则比榜单用时少一帧。核对同一次冲线时应比较已执行帧数。
- 以毫秒计的规则（起步喷火的时间、双喷窗口、加速器时长）在两种帧长下相同。按帧计的上限随帧长换算：最多 10 分钟，每帧最多 64 个事件。
- 标准只有这两种帧长。写别的 `tickMs`（如 4、32）的文件不是标准指法。

训练面板目前训练模型和导出指法仍然用 16 ms 帧。8 ms 的指法文件它能检查、精简、补双喷、重放和转 KSV；`kart-train/webclone/live/convert_keys.py` 能把 8 ms 的按键记录转成 8 ms 指法。

## 双喷要按出来

指法一律按**关闭“自动双喷”**（设置里的自动双重加速）来执行。游戏的 AI 榜对每一场都强制关闭它，与玩家自己的设置无关（`client/src/app/race-configuration.ts`）。

- 关闭自动双喷时，加速器点着后要在窗口内再点一次氮气键，双喷才会在窗口结束时触发。窗口是加速器时长的 20%–30%（时长 3112 ms 的加速器约为点着后 0.62–0.93 秒），车速要在 100 km/h 以上。这一下点按除了预约双喷没有别的作用：烧着的加速器不会被再点一次。
- 玩家默认开着自动双喷，训练环境和 AI 驾驶页面也是，车会自己预约双喷，按键里没有这一下。这样跑出的按键原样拿到 AI 榜，会少掉没有恰好按到的双喷，车从那里开始变慢，后面的按键都是按更快的车定时的，于是走偏、撞墙。
- 所以训练面板导出指法时按 AI 榜的规则跑：关闭自动双喷，由环境在能预约的第一帧替模型点一下氮气键，这一下作为普通按键事件写进 `edges`（同一帧里排在模型自己的按键之前）。车的走法与开着自动双喷时逐帧相同，文件拿到 AI 榜也逐帧相同。
- 文件用 `race.dualBoostAuto` 说明自己属于哪一种：`false` 是按本节规则跑出的；`true` 是开着自动双喷跑出、还没有补上按键的。没有这个字段时，训练面板早先的导出（`source` 为 `training-model`、`web-live`、`converted-key-edges`）按 `true` 处理，其他文件按 `false` 处理。

## 扩展字段

核心之外可以带诊断信息。它们可有可无，重放不读它们，写错也不影响指法本身。

| 字段 | 内容 |
| --- | --- |
| `source`、`exportedAt` | 来源（`training-model`、`web-live`、`converted-key-edges`）和导出时间 |
| `model` | 来源训练任务、模型文件摘要、训练成绩 |
| `race.trackName`、`race.kart.name`、`race.raceMs`、`race.ticks`、`race.state`、`race.notes` | 名称、这一场的用时与结果、说明 |
| `race.mode`、`race.speedVersion`、`race.speedTier`、`race.speed`、`race.booster` | 训练面板的模式与速度写法 |
| `race.trainingMap` | 在带空气墙的训练图上跑出时，训练图的编号（`race.trackId` 仍是它所基于的真实赛道） |
| `race.build` | 用改装后的车辆跑出时的改装码（`kart-train/webclone/rl/kart_build.py`）；原厂车不写 |
| `race.dualBoostAuto` | `false`：按“双喷要按出来”的规则跑出；`true`：开着自动双喷跑出，上 AI 榜前要先补上双喷按键 |
| `race.dualBoostTaps` | 导出或转换时替驾驶者补上的氮气键点按次数 |
| `race.noLink` | `true`：由“禁止 Link 漂移”练出的模型跑出，按键里没有 Link 起漂（前一次漂移的小喷还没出、前进键一直按着没松就开始的下一次漂移）；别的文件不写 |
| `race.drivenBy` | `"player"`：这一场是玩家自己开的（离线驾驶页的“录制示范”逐帧记下的按键）；AI 或指法重放跑出的不写。训练面板的“玩家示范”库只收带这个标记并且跑到终点的文件 |
| `race.flyingPet` | 飞宠配置 |
| `timing.repeat`、`timing.decisionMs`、`timing.decisionHz`、`timing.actionGranularity` | 模型每几帧决策一次 |
| `start`、`ticks[i].state` | 车辆状态（位置、速度、气量等 11 个数），用于重放时逐帧核对 |
| `ticks[i].keys` | 这一帧事件下发之后七个键的按住状态 |
| `ticks[i].action` | 训练端的动作编号（0–95） |
| `environment` | 车辆参数与碰撞盒 |
| `conversion` 里的其他字段 | 换算来源的说明 |

读取规则：

- 游戏 AI 榜完全不读扩展字段。文件里的轨迹、调校和声明的成绩都不参与计算。
- 训练面板的工具在扩展字段存在时会用它们做核对（比如重放时逐帧比较车辆状态）。扩展字段不完整或写错时，工具把它当作没有，并提示哪一项被忽略，不会拒绝文件。所以 AI 榜接收的文件，训练面板一定也能读。
- `ticks[i].keys` 与 `edges` 不一致时以 `edges` 为准。
- 训练面板重放和转 KSV 时看 `race.dualBoostAuto`：`false` 按关闭自动双喷模拟，`true` 按开着模拟，都与文件跑出时一致。AI 榜不读这个字段，一律关闭。

## AI 榜的接收范围

标准指法不一定都能上榜。AI 榜目前另外要求：

- `region` 为 `国服`，`resourceVersion` 为 `p3553`；
- 文件不超过 8 MiB。

16 ms 和 8 ms 两种帧长的指法 AI 榜都接收，排在同一张榜上，各按自己的帧长执行。

AI 榜每张图只有一种比赛：**标准速度、个人赛、赛道自带的圈数**。这三项在界面上不能选择，也不看文件里写的是什么；地图和原厂车辆在上传前选。为别的速度、组队模式或别的圈数写的指法，上传后也按这一种比赛执行，走线和成绩会不同。训练面板默认的“个人 · 国服 · 标准”和赛道自带圈数正好是这一种。

AI 榜不接收相同的指法：`edges` 的时间轴完全一样、比赛（赛道、车辆、圈数、速度、模式、起跑槽位）也一样的文件，只要榜上已有一条未取消的记录，不论是谁上传的，再传就会被拒绝。扩展字段、文件名和排版不参与比较，精简版和完整版是同一份指法。帧长或物理版本不同的两份文件是两份指法，即使每帧的事件相同。同一个模型导出两次得到的是同一份指法，不需要也不能再传一次。细节见 [AI 榜说明](server-go/AI_RUNS.md)。

训练面板导出的完整文件每帧带车辆状态，一场 100 秒的比赛约 2 MB；需要小文件时用“精简版”，只保留核心字段（同一场约 0.4 MB）。8 ms 的文件帧数是两倍，大小也大约是两倍。精简版里没有 `race.dualBoostAuto`，所以开着自动双喷跑出的指法要先补上双喷按键才能做精简版。国服复古、韩服复古等规则的指法是标准指法，可以在训练面板里重放和转 KSV，AI 榜暂不接收。

## 旧指法怎么办

标准之前导出的指法每帧只有按住状态 `keys`，没有 `edges`，也没有 `conversion.sourceConfiguration`。训练面板仍然能重放和转 KSV，AI 榜不接收。升级方法：

- 训练面板：“KSV 录像 → 指法”，选择文件后点“下载标准指法”；“下载精简版”只保留核心字段。
- 命令行（在 `kart-train/` 里）：

  ```bash
  python webclone/rl/fingering.py check 指法.json      # 是不是标准指法，AI 榜收不收
  python webclone/rl/fingering.py upgrade 旧指法.json  # 写出 旧指法-标准.json
  python webclone/rl/fingering.py core 指法.json       # 写出 指法-精简.json
  ```

升级时按键事件由相邻两帧按住状态的差得出，比赛配置取文件里已有的模式与速度（没有则按国服、标准速度、个人、0 号起步位）。带空气墙的训练图改写成它所基于的真实赛道。原文件不会被改动。

### 开着自动双喷导出的指法

2026-12-04 之前从训练面板任务卡导出的指法，以及 AI 驾驶页面“导出上一场指法”的文件，是开着自动双喷跑出的（见“双喷要按出来”）。它们符合格式，AI 榜会收，但跑出来会走偏。补上双喷按键的方法：

- 训练面板：“KSV 录像 → 指法”，选择文件后点“下载标准指法”或“下载精简版”，面板先补上按键再给文件，并说明补了几次。
- 命令行（在 `kart-train/` 里）：

  ```bash
  python webclone/rl/fingering.py taps 指法.json     # 写出 指法-AI榜.json
  ```

- 或者在任务卡上重新“导出指法”：现在导出的文件本身就按 AI 榜的规则跑。

转换时把文件在训练环境里重放两遍，一遍开着自动双喷，一遍关闭并由环境补按键，两遍每一帧的车辆状态完全相同才写出文件。个别双喷是车速刚过 100 km/h 的那一帧自动触发的，按键只能晚一帧，这种文件会被拒绝并说明是哪一帧，需要从任务卡重新导出。

## 格式统一不等于成绩相同

同一份指法在三处的读法完全一样，但三处的模拟不完全一样。指法搬到另一处重放，走线和成绩可能不同，**AI 榜成绩以游戏实跑为准**。已知的差别：

- **帧长**：指法只在自己的帧长下成立（见“帧长”）。三处都按文件的 `tickMs` 执行，这一项本身不造成差别；差别出在把按键搬到另一种帧长的时候。
- **训练面板的补丁**：`kart-train` 在同仓库 `client/` 的构建副本上打了几处改动（`kart-train/webclone/upstream/*.patch`），正式游戏没有这些改动。会影响跑图结果的主要是动态机关在起步时的相位（`start-obstacle-phase.patch`）：带动态机关的图上，训练环境里机关的位置与正式游戏差一个固定相位。岔路以最短的一条为主路线（`kartsim-b506105.patch`）只影响训练端的进度计算；其余是性能优化和界面修正，按原来的浮点运算顺序写，不改变物理结果。
- **起步喷火**：游戏的判定窗口比训练环境多一帧。恰好落在那一帧上第一次踩油门时，只有游戏给喷火。
- **自动双喷**：AI 榜强制关闭，训练时开着。训练面板导出时已把它换成按键（见“双喷要按出来”），新导出的指法不受影响；早先的导出要先补上按键。训练出的模型是在开着自动双喷的环境里学的，导出时补的按键让结果相同，极少数车速刚过线就触发双喷的情况除外，那时导出的一场会与训练时的成绩略有不同，文件以导出的这一场为准。
- **自动复位**：训练环境在掉落或卡住时自己把车放回路上，并重新按下按住的键；游戏有自己的复位规则。途中发生过自动复位的指法会在 `race.notes` 里注明。
- **手动复位**：训练环境没有手动复位。含复位键（`action` 11）按下的指法只能在游戏里跑，训练面板的转 KSV 会明确拒绝。
- **空气墙**：训练图上的空气墙游戏里没有。蹭到过空气墙的一场，搬到游戏里走线不同。
- **车辆改装**：训练面板可以按车库改装后的参数训练，指法里记为 `race.build`。AI 榜只用原厂车，不读这个字段，改装车的指法上榜后走线和成绩会不同。训练面板自己重放和转 KSV 时按文件里的改装模拟。

## 实现与测试

| 语言 | 文件 | 内容 |
| --- | --- | --- |
| TypeScript | `client/src/timeattack/ai-input-file.ts` | 游戏的解析（`parseAIInput`） |
| Go | `server-go/internal/data/airuns/input.go` | 服务端的校验（`airuns.Parse`） |
| TypeScript | `kart-train/webclone/live/live-trajectory.ts` | 训练面板的解析、标准检查、升级、精简、按事件驱动模拟 |
| Python | `kart-train/webclone/rl/fingering.py` | 面板与命令行的标准检查、升级、精简 |
| TypeScript、Python | `kart-train/webclone/bench/fingering-dual-boost.ts`、`kart-train/webclone/rl/fingering_sim.py` | 给开着自动双喷跑出的指法补上双喷按键（两遍重放逐帧核对） |
| TypeScript | `kart-train/webclone/bench/kartenv.ts`（`dualBoost`） | 训练环境的三种双喷规则：自动、只认按键（AI 榜）、AI 榜规则加环境代按 |

`kart-train/webclone/live/fingering-cases.json` 是共用的用例：每个用例标明是否符合标准、AI 榜是否接收、能否升级、按键是否依赖自动双喷。训练面板的 TypeScript 和 Python 实现都跑这一份；在本仓库里，TypeScript 测试还会把每个用例交给游戏的 `parseAIInput`，结论必须一致。游戏测试用的 `testdata/ai-runs/input.json` 也在训练面板的测试里。

```bash
# 训练面板（在 kart-train/ 里）；bench 里的 test-dual-boost.cjs 在真实赛道和车辆上核对双喷规则
python webclone/run_tests.py --only live,rl,bench
# 游戏与服务端
cd client && node --import ./src/physics/node-raw-test-hook.mjs --import tsx --test src/timeattack/ai-race.test.ts
cd server-go && go test ./internal/data/airuns
```

修改标准时，上表各处和共用用例要一起改。
