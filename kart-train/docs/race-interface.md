# 比赛状态接口与复用入口

模拟端、文件服务和观战页通过 `kart-race` v1 交换比赛数据。原版物理、神经网络推理及资源加载都不属于协议模块；状态列及校验集中在 `webclone/race/race-format.mjs`，生产者、HTTP 服务及浏览器共用它。修改列的顺序或含义必须升级版本并提供兼容转换，不能悄悄修改 v1。

## 启动与模型名单

在仓库根目录运行；`--client` 指向已有的固定版本游戏安装。一个模型控制八车的旧入口继续可用：

```powershell
python webclone/bench/race_probe.py --client D:/proj/kart-share/webclone/KartSim-src/client --driver D:/proj/kart-share/webclone/live/drivers/village_R01.json --out webclone/local/race-probe/village_R01-v1.json
python -B webclone/race-viewer/serve.py --resource-root D:/proj/kart-share --replay webclone/local/race-probe/village_R01-v1.json
```

分别设置每个位置的模型和名字时，复制 `webclone/race/lineup.example.json`，修改八个 `participants` 的 `driver`、`name`、`id`，然后运行：

```powershell
python webclone/bench/race_probe.py --client D:/proj/kart-share/webclone/KartSim-src/client --lineup 路径/lineup.json --out webclone/local/race-probe/comparison.json
python -B webclone/race-viewer/serve.py --resource-root D:/proj/kart-share --replay webclone/local/race-probe/comparison.json
```

`driver` 相对名单文件所在目录解析，也可以是绝对路径。示例八个位置默认仍使用同一个现成模型，方便直接试跑；替换后四个文件即可比较新旧策略。`id` 必须唯一，`name` 为显示名字。每个选手分别实例化 Policy/Driver/Observer，模型路径、SHA-256 和训练任务来源写进赛果。模型必须兼容同一赛道、圈数、车型、16 ms 物理步长及 82 维观察；每个模型各自的资源规则和车辆参数都会检查。当前共享模拟仍固定八人和同车型。

新生成的比赛默认开启尾流及原版落后减阻/转向补偿。加 `--no-catchup` 关闭落后补偿，复现此前基线；`--no-slipstream` 单独关闭尾流，两者独立。落后补偿直接调用上游 `computeCatchupScales()`，不训练模型。充能加速器时长补偿保持关闭。

## v1 数据约定

顶层字段：

- `format: "kart-race"`、`version: 1`。
- `metadata.track`：`id`、显示用 `name`、资源 `asset`。普通图是 `track_/{id}/track.1s`，反向图是 `track_/{去掉 _rvs 的 id}/track_rvs.1s`。
- `metadata.laps`、`tickMs`、`ticks`：圈数、每物理 tick 的毫秒数、整场终止 tick；`presentationOffsetMs` 为原版动画时钟起点。
- `metadata.kart`：车型 `id`、显示用 `name`、声音参数 `chargeBoostBySpeed`。v1 每场使用同一车型。
- `metadata.audio.collisionEvents: true`：可选能力标记，表示完整记录独立碰撞声音事件；即使某场没有碰撞，也不回退到视觉状态触发声音。旧文件没有此标记时继续兼容状态列方式。
- `metadata.rules`：碰撞开关和尾流开关、蓄力/冷却毫秒数，可附加当前仿真使用的规则信息。`catchup: true` 表示原版落后减阻/转向补偿；旧文件未提供时视为关闭。`chargerCatchup: false` 表示未启用充能加速器时长补偿。
- `participants`：按起跑位排列的 `{slot, id, name, model?}`；`slot` 从 0 连续编号，定义每帧 `cars` 的排列，不能依据实时名次重排。协议及观战支持 1–8 人，当前生产者固定八人。
- `state.columns`：完整的 48 个有序状态列名称，权威定义在 `race-format.mjs::COLUMNS`；消费者使用 `S.kmh`、`S.draftBurst` 等命名索引。
- `frames`：`{tick, cars}` 数组。`cars[slot]` 是该车 48 个有限数值。tick 严格递增，从 0 覆盖到整场 `ticks`，允许采样间隔变化；最后一个奇数 tick 不会被当成完整的 32 ms 间隔。
- `frames[].catchup`：可选、按 slot 排列的 `{gap, drag, steering}` 数组，记录该物理步实际采用的领先距离差（米）、阻力系数和转向约束系数。不会更改原有 48 列；不做插值。tick 0 尚未推进，均为中性；完赛/重置当步清为中性。缺失时不凭画面重算。
- `standings`：最终结果，按名次排列，包含 `rank`、`slot`、`outcome` 和 `raceMs`。`finished` 才有完赛毫秒数，`fell`、`stuck`、`timeout` 为 `null`。
- `events`：支持 `{type: "slipstream-burst", slot, timeMs}`，以及 `{type: "collision", kind: "wall" | "kart", slot, timeMs, strength}`。碰撞强度必须为正有限数；墙体取原生 `consumeCollisionAudioStrength()`，车车碰撞取原生碰撞求解器的响应强度，每个 16 ms 物理步独立记录，避免 32 ms 视觉采样丢失瞬时强度。新增事件字段不改变原有 48 列含义；播放新事件需使用更新后的消费者。
- `provenance`、`statistics`：可选诊断信息，例如上游版本/哈希、碰撞计数、推理耗时及轨迹诊断。画面不依赖这些字段。

位置和车体基向量使用当前游戏 Web 世界坐标；速度 `kmh` 使用 km/h，`vx/vy/vz` 使用 m/s，规则、事件和完赛时间使用毫秒。比赛物理起跑 tick 为 0；网页的起跑前倒计时属于播放行为，不改变记录。

48 列保持原生表现所需状态：位置、朝向、速度、路程/圈数、车轮压缩、转向、漂移/加速、视觉缩放、落地/碰撞序号和强度，以及尾流蓄力/爆发/冷却。落地、碰撞和效果状态不能做线性插值。位置、朝向和规定的连续状态才插值；其余取当前帧原值。可在 Node 里导入 `readRace` 检查数据；损坏文件、未知版本、错误选手数量、非有限值及乱序时间会被拒绝。

KSV 合成回放没有逐帧转向输入，`steering` 列保存按航向变化推算的归一化转向量（-1..1），不是原生物理车轮角；观战页会结合速度把它换算成原版车轮表现角，避免把 ±1 直接当作约 172° 的车轮转角。

观战页的“隐藏机制”层直接消费现有 48 列，不改变比赛文件格式，也不要求重新合成旧 KSV。HUD 显示当前速度、纵向加速度、侧滑角、归一化转向、漂移/可小喷/小喷中/氮气/可双喷/双喷中/超越/尾流蓄力/尾流爆发/后追/撞墙状态；底部机制轨把这些状态成对拆成“机会/准备窗口”和“实际激活窗口”，以及起步喷、可小喷、小喷开始、可双喷、双喷、超越、尾流蓄力和尾流爆发事件刻线，点击机制轨可跳转。`M` 切换显示。机制层独立以 30 Hz 刷新，并把刚触发的事件保留约 2.2 秒，避免 4× 回放时短事件一闪而过；面板尺寸固定，长状态和标签不会把布局撑变形。

数值来源用 `实 / 算 / 估` 标注：`实` 是录像直接记录，`算` 是由录像状态精确推算，`估` 是录像没有记录、只能按规则推断。小喷有两个不同窗口：`可小喷`机会窗由每段漂移结束后的 0.5 秒 `driftLifecycleB50` 规则估算，触发瞬间即结束；`小喷中`是录像中的 `boosterState == 2` 激活窗，游戏内松开前进键会取消，因此两者不能合并。原生录像的 `dualMode == 1` 可精确标记`可双喷`准备窗；KSV 状态位没有该字段，不能从旧 KSV 反推，页面不会伪造。尾流则直接区分录像记录的`尾流蓄力`和`尾流爆发`。氮气库存、超越槽和起跑前输入未写入 v1，因此目前只显示实际激活态，不显示不可验证的机会窗。

## 观战与数据源边界

`webclone/race-viewer/replay-source.mjs::ReplaySource` 负责文件读取、校验、按 tick 查找帧、插值和完赛查询；渲染器消费以下接口：

```js
source.race                 // 已校验的比赛信息、选手、事件、结果
source.durationSeconds      // 播放范围
source.sample(seconds)      // 按 slot 排列的车辆状态；夹在记录起止时间内
source.sample(seconds, target) // 可选复用二维数组，减少持续观战的内存分配；默认仍返回独立快照
source.finished(slot, seconds)
source.catchupAt(slot, seconds) // 该时刻实际补偿快照；旧文件返回 undefined
source.collisionsBetween(slot, afterSeconds, throughSeconds) // (after, through]；旧文件返回 undefined
```

HTTP 服务在启动时加载并校验一场比赛，`GET /api/race` 提供统一数据，支持 gzip/HEAD；`/api/replay` 是同一数据的旧路由别名。启动后替换磁盘文件不会自动换局，需要重新启动并指定 `--replay`。

网页从 metadata 加载赛道、车型、圈数和规则，从 participants 显示排名/头顶名字，不再把城镇高速公路、两圈和 AI 1–8 写死在渲染器中。原版模型/动作/特效、镜头、全屏及仅收听当前单车的音效继续复用。现有 48 列旧实验回放由协议模块一次性转换，原始文件不修改；更早缺字段的回放需重新生成。

碰撞声音按相邻播放时间查询当前观看车辆的独立事件，可跨过视觉帧，取同一渲染间隔内最强碰撞调用原生 `playCollision`，保留其强度音量曲线和超过 2000 ms 的冷却。切换观看对象、拖动进度、暂停会清理声音及事件游标，不补播旧撞击。旧文件中的已丢失强度无法恢复，需要重新生成比赛；兼容读取不会凭空补强度。音效诊断 `collisions` 统计实际创建的声音源，不包括冷却拒绝的尝试。

未来接实时比赛时，可继续发送相同的 metadata、participants 和 `{tick,cars}` 快照，新增有界缓冲、时钟和断线处理的数据源，并改造播放范围/生命周期。**本次仍是完整比赛文件回放，没有实现 WebSocket、在线房间或多人训练。** 跨地图入口已参数化，但特殊路段、不同车型支持和模型能力仍需逐项实测。

## 验证

```powershell
node webclone/race/test-race-format.mjs
node webclone/race-viewer/test-race-audio.mjs D:/proj/kart-share/webclone/KartSim-src/client
python webclone/run_tests.py --only race-viewer
```

协议回归覆盖不同地图/车型/圈数/人数的元数据、名字、两模型名单绑定、错误版本/状态拒绝、非等距采样和奇数末帧、离散效果不插值、完赛查询、旧轨迹值不变；HTTP 测试覆盖统一校验、旧文件兼容、gzip、HEAD 和旧路由。完整原生城镇高速公路比赛对照已验证：3475 帧 × 8 车 × 48 字段、8 人赛果、618 次接触响应和 49 次尾流事件与重构前完全一致。

碰撞声音回归另外覆盖奇数物理步事件穿过视觉采样和跳帧、其他车辆事件过滤、原版撞击样本与强度音量、实际声音源启动、冷却及切换时停止旧撞击；完整比赛重生成时继续核对全部物理状态与赛果不变。
