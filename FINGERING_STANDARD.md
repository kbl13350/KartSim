# 指法标准（`kart-ai-live-trajectory-v1`）

“指法”是一场计时赛里每个 16 ms 物理帧的按键事件。本仓库里读写指法的地方用同一种文件：

| 位置 | 做什么 |
| --- | --- |
| 游戏 AI 榜（`client/src/timeattack/ai-input-file.ts`、`server-go/internal/data/airuns/input.go`） | 上传指法，在游戏里实跑并排名 |
| `kart-ai-lab/` | 结果页“导出指法 JSON”，`GET /api/tasks/<id>/actions?format=fingering` |

别的训练工具按本文写出的文件，同样可以直接上传 AI 榜。

## 一份最小的标准指法

```json
{
  "format": "kart-ai-live-trajectory-v1",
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
| `timing.tickMs` | 固定为 `16` |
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
| `ticks` | 1–37,500 帧（最多 10 分钟），不能跳帧 |
| `ticks[i].tick` / `ticks[i].timeMs` | 等于 `i` / `i × 16` |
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
- 第 `i` 帧的事件在 GO 之后第 `i + 1` 个 16 ms 物理步**之前**按数组顺序下发，然后才推进这一步物理。
- 事件是键盘上的按下和松开，只写变化：一个键按住不放，只在按下那一帧有一个 `down: true`。
- 同一帧可以有同一个键的多个事件，顺序有意义。比如氮气是一次点按：`{5, true}` 紧跟 `{5, false}`；松油再踩是 `{2, false}` 紧跟 `{2, true}`。不能把它们合并成“这一帧结束时按着哪些键”。
- 同一帧里几个键同时变化、又不知道先后时，统一按“前进、刹车、左、右、漂移、氮气、超越”的顺序写。

## 双喷要按出来

指法一律按**关闭“自动双喷”**（设置里的自动双重加速）来执行。游戏的 AI 榜对每一场都强制关闭它，与玩家自己的设置无关（`client/src/app/race-configuration.ts`）。

- 关闭自动双喷时，加速器点着后要在窗口内再点一次氮气键，双喷才会在窗口结束时触发。窗口是加速器时长的 20%–30%（时长 3112 ms 的加速器约为点着后 0.62–0.93 秒），车速要在 100 km/h 以上。这一下点按除了预约双喷没有别的作用：烧着的加速器不会被再点一次。
- 玩家默认开着自动双喷，车会自己预约双喷。在这种设置下记录或训练出的按键里没有这一下，原样拿到 AI 榜会少掉没有恰好按到的双喷：车从那里开始变慢，后面的按键都是按更快的车定时的，于是走偏、撞墙。
- 写指法的工具有两种做法：在关闭自动双喷的规则下跑；或者开着跑，但在能预约双喷的那一帧把这一下氮气键点按写进 `edges`。后一种做法下，车的走法与开着自动双喷时相同。
- 文件可以用扩展字段 `race.dualBoostAuto` 说明自己属于哪一种：`false` 是按本节规则跑出的；`true` 是开着自动双喷跑出、还没有补上按键的，上 AI 榜前要先补。AI 榜不读这个字段，一律按关闭执行。

## 扩展字段

核心之外可以带诊断信息。它们可有可无，AI 榜不读它们，写错也不影响指法本身。常见的有：

| 字段 | 内容 |
| --- | --- |
| `source`、`exportedAt` | 来源（例如 `kart-ai-lab`）和导出时间 |
| `model` | 来源训练任务、模型文件摘要、训练成绩 |
| `race.trackName`、`race.kart.name`、`race.raceMs`、`race.ticks`、`race.state`、`race.notes` | 名称、这一场的用时与结果、说明 |
| `race.trainingMap` | 在加了空气墙的训练图上跑出时，训练图的编号（`race.trackId` 仍是它所基于的真实赛道） |
| `race.build` | 用改装后的车辆跑出时的改装码；原厂车不写 |
| `race.dualBoostAuto` | `false`：按“双喷要按出来”的规则跑出；`true`：开着自动双喷跑出，上 AI 榜前要先补上双喷按键 |
| `race.dualBoostTaps` | 导出或转换时替驾驶者补上的氮气键点按次数 |
| `race.flyingPet` | 飞宠配置 |
| `timing.repeat`、`timing.decisionMs`、`timing.decisionHz`、`timing.actionGranularity` | 模型每几帧决策一次 |
| `start`、`ticks[i].state` | 车辆状态（位置、速度、气量等），用于重放时逐帧核对 |
| `ticks[i].keys` | 这一帧事件下发之后各个键的按住状态 |
| `ticks[i].action` | 训练端自己的动作编号 |
| `environment` | 车辆参数与碰撞盒 |
| `conversion` 里的其他字段 | 换算来源的说明 |

读取规则：

- 游戏 AI 榜完全不读扩展字段。文件里的轨迹、调校和声明的成绩都不参与计算。
- 读扩展字段的工具，遇到不完整或写错的扩展字段应当把它当作没有，而不是拒绝文件：AI 榜接收的文件，别的工具也应当能读。
- `ticks[i].keys` 与 `edges` 不一致时以 `edges` 为准。

## AI 榜的接收范围

标准指法不一定都能上榜。AI 榜目前另外要求：

- `region` 为 `国服`，`resourceVersion` 为 `p3553`；
- 文件不超过 8 MiB。

每帧带车辆状态的文件，一场 100 秒的比赛约 2 MB；只保留核心字段时同一场约 0.4 MB。国服复古、韩服复古等规则的指法是标准指法，AI 榜暂不接收。

## 格式统一不等于成绩相同

指法只规定按键，不规定模拟。同一份指法换一处重放，走线和成绩可能不同，**AI 榜成绩以游戏实跑为准**。写指法的工具要按 AI 榜的规则来跑，才能在榜上跑出同样的结果：

- **AI 榜的规则**：原厂车，不带车库改装和飞宠加成；关闭自动前进、无缝氮气和自动双喷（见 [`server-go/AI_RUNS.md`](server-go/AI_RUNS.md)）。地图、车型、圈数、速度和个人 / 组队模式以上传时在界面上的选择为准。
- **手动复位**：含复位键（`action` 11）的指法按游戏自己的复位规则执行。
- **`kart-ai-lab`**：使用简化规则（统一碰撞尺寸、没有起步倒计时、起点可横向偏移），每 4 帧决策一次，并且开着自动双喷。导出的指法是把逻辑键位换算成按键事件，其中没有双喷的那一下点按，供在游戏里实跑，成绩以实跑为准。

## 实现与测试

| 语言 | 文件 | 内容 |
| --- | --- | --- |
| TypeScript | `client/src/timeattack/ai-input-file.ts` | 游戏的解析（`parseAIInput`） |
| Go | `server-go/internal/data/airuns/input.go` | 服务端的校验（`airuns.Parse`） |
| JavaScript | `kart-ai-lab/public/controls.js` | `fingeringDocument`：操作记录换算成指法 |

游戏测试用的 `testdata/ai-runs/input.json` 是一份标准指法。

```bash
# kart-ai-lab（在 kart-ai-lab/ 里）
node --test tests/fingering.test.mjs
# 游戏与服务端
cd client && node --import ./src/physics/node-raw-test-hook.mjs --import tsx --test src/timeattack/ai-race.test.ts
cd server-go && go test ./internal/data/airuns
```

修改标准时，上表三处要一起改。
