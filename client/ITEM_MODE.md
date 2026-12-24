# 道具赛（道具个人赛 / 道具组队赛）设计规格

本文是实现道具赛的约定。原版客户端可执行文件加壳，道具逻辑无法逐分支还原；下面的规则按“原版数据优先，其次是发行版逆向笔记，再其次是公认的跑跑卡丁车规则”还原。每条规则标注来源：**[数据]** 原版资源文件，**[发行版]** KartSim v39.11 还原代码，**[还原]** 本项目在没有数据时做的决定（数值可调，集中在常量里）。

调研原文（含行号）见会话草稿；关键来源：
- 道具定义：`recovered/data-full/item.rho/<folder>/item.bml.xml`（运行时路径 `item/<folder>/item.bml`）
- 道具概率：`item.rho/slot/itemProb_indi@zz.bml.xml`（个人）、`itemProb_team2@cn.bml.xml`（组队）
- 道具说明：`DataPack1/etc_/itemDescList.xml`（`<name>` / `<name>_desc`）
- 频道：`DataPack4/zeta_/cn/content/channel.xml:72-73`，限制 `itemGameRestrictionItemCount.xml`，`config.xml`
- 道具槽 HUD：`item.rho/slot/slot_template.bml`、`slot_frameResource.bml`、`item<idx>.png`
- 赛道：`track_common.rho/track@zz.bml`（`gameType="item"`、`isOnlyItemTrack`）、`randomTrack@cn.bml`（item 随机组）、`trackLocale@cn.bml`（`blocked`、`choosable`、`customItemCube`）

---

## 1. 模式身份

- 频道：新增原版频道 `itemIndiCombine`（individual，速度 7，gameType 2）和 `itemTeamCombine`（team，速度 7，gameType 4）。**[数据]** `channel.xml:72-73`。
- 玩法：新增 gameplay `"item"`。道具房间 = `gameplay:"item"` + 道具频道；道具频道只允许 `item`，`item` 只允许道具频道；需要资源版本 p3553（与其他特殊玩法一致）。
- 原版 gameType：`item` + `itemIndiCombine` → 2，`item` + `itemTeamCombine` → 4（生成代码 `SX`）。`vI(2|4)` 返回冻结的 `{modeId, kind:"item", team: modeId===4}`。
- 显示名：道具个人赛 / 组队道具赛（baseStringBag `itemIndiCombine` / `itemTeamCombine`、赛道卡 `modeKey` 用 `ItemIndi` / `ItemTeam`）。房间标题后缀“个人道具赛”/“组队道具赛”。
- 大厅：“道具赛”标签开放，两个分类“个人道具赛”“组队道具赛”（原版主菜单 `아이템카테고리` 的 `cn_아개_통합_0` / `cn_아팀_통합_0`），列表请求 `list-gameplay {gameplay:"item"}`，客户端按 individual/team 过滤。
- 奖励：频道名以 `Combine` 结尾，经验 ×1.1 规则不变 **[数据]** `rpBonus='1.1'`。
- 组队道具赛没有组队集气（不发 `team-charge`，HUD 不显示集气条）**[数据]** `stage_itemTeamGame` 不引用 `stage/speedTeamGame`。
- 竞速 N2O 计量条在道具赛隐藏，漂移不再产生加速器 **[还原]**（原版道具赛加速器只来自道具箱）。

## 2. 赛道

- 道具房间只能选 `gameType="item"` 的赛道（含 5 条 `isOnlyItemTrack`），且 `track.1s` 里有道具箱；去掉 `trackLocale@cn` 里 `blocked="true"` 或 `choosable="false"` 的赛道。竞速房间仍排除 `isOnlyItemTrack`。
- 选图窗口在道具房间默认只勾“道具”；随机组用 item 的 hot1–hot5、全部、新图、反向。随机码沿用现有编号（3–7 hot、0 全部、8 新图、30 反向），由房间玩法决定从 item 还是 speed 组抽。服务器从导出的 item 赛道池抽取。
- 道具房间默认赛道：item hot1 组第一条有道具箱的赛道（导出时确定，写进服务器数据）。
- 载图：道具赛的赛道对象准入与 speed-individual 相同，额外准入：`ToItemCube`、`ToMovableObject type=itemCube`（移动道具箱）、`onlyItemGame="true"` 对象、预置的 `banana` / `mine` / `mineHidden` / `waterMine`（`ltejump` 仍按原样忽略）。**不能**直接把 `"item"` 传给现有准入账本（会把路面标签、障碍等全挡掉）。

## 3. 道具箱

- 位置：`ToItemCube` 的 transform position（客户端 z 向上坐标，转换 `(x, z, -y)` 同 LTE 金币）；移动道具箱跟随其嵌套节点的世界矩阵。`instanceOrdinal` 在每个 `track*.1s` 内唯一且连续，作为道具箱 ID。
- 模型：`item/itemCube/<主题>/zz/itemCube.1s`（`cn/` 优先）。主题：`trackLocale@cn` 的 `customItemCube` → 赛道 ID 前缀主题。吃到特效 `item/itemCube/fired01.1s`（贴图在 `item/common/`，需作为额外贴图源），音效 `sound_/fx/item/itemCube/eaten.ogg`。**[数据]**
- 拾取：本机车与道具箱中心三维距离 ≤ `Stay.size`（2.0）。**[发行版]** GoLucci 规则。
- 每位车手各自一份：别人吃掉不影响你看到的箱子 **[还原]**（发行版逆向：赛道物件只与本机车配对）。吃到后隐藏 `Eaten.life`（2000 ms）再出现。
- 吃到即向服务器发 `cube`；服务器决定给什么、是否给（满槽、刷箱都照样碎箱但不给道具）。
- 刷箱检查：同一车手 10 秒内再次吃同一个箱子（中间没吃别的箱子）不给道具，提示原版 `multiplay_itemCubeAbusing`“无法获取更多道具。|请移动至下个道具箱。”（背景 `stage_/common/itemCubeAbusingMsgBg.png`）。**[数据]** 文案与开关 `config.xml:586-605`；10 秒 **[还原]**。

## 4. 道具分配（服务器）

- 名次：服务器按运动帧里的**当前**路线距离排序（已完赛者按完赛顺序排在最前）。现在只记最远距离，需要同时记当前距离。
- 名次组 **[还原]**：第 1 名 → top；其余按 `p=(rank-2)/(N-1)`（N=参赛人数），`p<1/3` high、`p<2/3` mid、否则 low。只有 1 人时按 top。
- 抽取：按名次组权重从表里抽（个人 `itemProb_indi@zz`，组队 `itemProb_team2@cn`）。**[数据]** 权重见附录 A。
- 限制 **[数据]** `itemGameRestrictionItemCount.xml`：`slotLock`、`angel`、`thunderbolt` 每位车手每局最多获得 2 次，达到后从表里剔除重抽；`booster` 在 `disableItemList` 中，解释为“不受限制” **[还原]**。
- 道具槽：容量 2，或该车 `ItemSlotCapacity=3` 时 3（客户端在 `cube` 请求里报容量，服务器夹到 2..3，第一次报告后本局固定）。新道具放进第一个空槽；满槽不给。
- 服务器保存每位车手的道具槽，是道具使用的权威。

## 5. 协议

沿用 giant-state 的模式：一个请求类型 `item`，一个服务器事件类型 `item`，用 `action` 区分。每位车手的 `sequence` 严格 +1；被拒绝的道具请求**不**让比赛失败（客户端用回包里的 `slots` 纠正本地道具槽）。

客户端 → 服务器（都带 `roomId`、`raceId`、`sequence`）：

| action | 字段 | 服务器处理 | 回包（只给发送者） | 广播（其他人） |
|---|---|---|---|---|
| `cube` | `cubeId`(1..4096)、`capacity`(2/3，服务器按车定槽数，只用于核对) | 刷箱检查、满槽检查、按名次抽取 | `{action:"grant", cubeId, itemId:int\|null, reason?:"full"\|"abusing", slots}` | 无（扫描期间给扫描方发 `scan`） |
| `use` | `itemId`、可选 `targetId`（瞄准类）、可选 `point:{x,y,z}`（投掷/放置点，客户端坐标）、可选 `axis`（雷阵横轴） | 校验 slot0==itemId、未被锁（天使除外）；按附录 B 决定 `targets`；分配 `useId`；`startAt`=服务器当前毫秒；对追踪类按名次距离差算 `etaMs` | `{action:"used", …, slots}` | `{action:"used", playerId, useId, itemId, targets, startAt, etaMs, point?, objects?}` |
| `place` | `useId`、`point`、可选 `axis`（路障横轴） | 路障（被锁定的第 1 名客户端计算落点）、定时水炸弹（使用者计算爆点）；只接受该 useId 规定的上报者 | 同广播 | `{action:"placed", useId, itemId, playerId, point, objects?}` |
| `hit` | `useId`（预置赛道危险物为 0）、`itemId`、`result:"hit"\|"blocked"`、可选 `by:"shield"\|"angel"\|"escape"\|"kart"\|"pet"\|"eat"`（只配 blocked）、可选 `variant`（只配 hit，附录 C.7）、可选 `shot`、可选 `hazardId` | 受害者自报；校验 useId 存活（60 秒内）、该受害者未报过、受害者是目标或区域/放置类；香蕉被首次命中即移除 | 同广播 | `{action:"hit", playerId:受害者, useId, itemId, userId, result, by?, removed?}` |
| `swap` | — | 持有道具换位卡（扣 1 张）或换位卡使用券、槽 0 与槽 1 都有道具时交换（附录 C.6） | `{action:"slots", slots, changers}` | 无 |
| `change` | — | 持有道具变更卡（扣 1 张）或变更卡使用券，且槽 0 的道具是新获得后还没变更过：按当前名次组从变更表随机重抽槽 0（附录 C.6） | `{action:"slots", slots, changers}` | 无 |

服务器另发（无请求）：`{action:"scan", playerId:被扫描者, slots, until}` 发给扫描方队伍（扫描生效 8 秒内，对手道具槽每次变化都发）。

快照：`race.item = {"ruleset":"web-item-v1","table":"indi"|"team"}` 追加在现有字段之后；道具房间的身份比较（频道、玩法、item）和其他特殊模式一样冻结。

错误码：`ITEM_UNAVAILABLE`（非道具赛）、`ITEM_NOT_HELD`、`ITEM_LOCKED`、`INVALID_SEQUENCE`、`INVALID_USE`、`INVALID_TARGET`。

时间：`startAt` 是服务器时钟毫秒，客户端用比赛开始时同样的时钟映射换成本地时间。所有道具时间线从 `startAt` 起算，各客户端一致。

## 6. 道具行为（附录 B 是完整表）

通用：
- 时长取各道具 `item.bml` 第一组（base 0）状态的 `life`。
- **普通护盾**每次使用提供 2000 ms 内的一次防御，可挡水炸弹、闪电及带普通防御状态的道具。连续开盾各自计时，优先扣除最早到期的一层。护盾存在时免受警灯碰撞影响，并保留次数。飞碟、大魔王、乌云、道具锁等例外见下表。
- **天使**在使用 500 ms 后保护全队 4000 ms，不挡大魔王类、乌云类、道具锁和飞碟。被道具锁锁住时仍可使用天使。
- **组队判定**沿用 `avoidItemTeamKill` 和 `bonusStageProperty@cn.xml`。普通导弹、水苍蝇、飞碟、大魔王、闪电和乌云仅作用于对手。磁铁也能锁队友。水炸弹、定时炸弹、定时水炸弹苍蝇的爆炸会波及使用者和队友。地面路障和地雷按实际接触判定。
- 受害者自己判定是否命中（发行版：赛道物件只与本机车配对；物理不是锁步）。
- **水泡**按各道具 `Affect.life` 计时。允许挣脱时，每次按左或右缩短 120 ms **[还原]**。普通水弹手动最短 1000 ms，普通水苍蝇最短 500 ms。毒性水苍蝇与监狱水弹不能靠方向键挣脱。自动快速逃脱与脱出加速独立判定，见 C.2、C.5。带 `EscapeAffect` 的道具按该状态的时长提供脱出保护。
- 被困、被导弹炸飞、被路障或闪电挡停时不能使用道具；打转、反向、减速、乌云时可以。**[还原]**
- 正在被困或带蓝盾时免疫新的命中。

### 道具赛核对依据

- 国服客户端里的 `item.xml`、`itemDescList.xml`、道具槽表和车身参数决定效果、时长和装备特性。基础行为参考[国服道具指南](https://popkart.tiancity.com/homepage/v2/guide/prop.html)，组队与变体规则另对照[端游道具机制整理](https://www.namu.moe/w/크레이지레이싱%20카트라이더/아이템?from=카트라이더/아이템)。不同地区数值有出入时优先采用国服数据。
- [水弹使用记录](https://news.17173.com/z/popkart/content/2006-05-07/1147005606.shtml?_platform=PC)说明水弹按固定距离落到赛道中心。国服 `village_C108` 投掷区两端的 x 约为 590 和 572，靶子 x 约为 370。取中点距靶子约 211 作为多人赛射程 **[还原]**。无有效路线时沿水平车头方向投出相同距离。滚动水球单独按 `Use.life` 和速度估算。
- 路障间隔 10、地雷间隔 5、水雷间隔 6 为布局估算值，集中在 `server-go/internal/game/itemmode/obstacles.go`。碰撞只检查道具生效期间的行驶轨迹。复位、瞬移或长暂停后只检查当前位置。

## 7. 客户端结构

新目录 `client/src/item/`：

| 模块 | 内容 | 负责 |
|---|---|---|
| `item-catalog.ts` | idx↔名称↔文件夹/变体、`item.bml` 解析（全部状态属性）、模型路径（`item/<folder>/<m>.1s`，回退 `item/common/<m>.1s`）、音效路径（`.ogg`/`.flac`，缺失时按附录 B 回退）、图标路径（`item/slot/item<idx>.png`、`item_s<idx>.png`、`item/itemStateNotice/item<idx>.png`）、中文名与说明（`etc_/itemDescList.xml`）、行为常量（附录 B） | W |
| `item-cubes.ts` | 道具箱来源（从载入的 `track*.1s`）、模型选择、类别 2 碰撞对象、每人状态机（stay→eaten→stay）、吃到回调 | W |
| `item-hazards.ts` | 预置香蕉/地雷/隐形地雷/水雷的来源与接触检测（进入半径触发，同一物件对同一车 3 秒冷却） | W |
| `driving/item-effects.ts` 等 | 物理侧：道具槽（容量取 `itemSlotCapacity`，任意 idx）、道具加速器、道具起步加速、关闭漂移产生加速器、受害效果（打转、困住、炸飞、反向、减速、缩小、挡停、磁铁牵引）、重置/冲线时清除、被困时暂停自动复位 | D |
| HUD | 道具槽（任意 idx 图标，2/3 槽，原版几何）、准星、被瞄准警告、乌云遮挡、道具锁、倒计时、提示与记录（2D 画布）、刷箱提示、道具说明卡；道具赛隐藏 N2O 与集气 | H |
| `item-race-controller.ts` | 本机道具状态机：与服务器同步道具槽、按键（Ctrl 按下/松开瞄准、Alt 换位）、瞄准锁定、请求串行发送、处理事件、按 `startAt` 安排受害效果、护盾/天使/EMP 判定、把状态喂给 HUD 与表现层 | 第二波 |
| `item-race-presenter.ts` | 投射物、放置物、车身特效（水泡、飞碟、护盾、天使、恶魔、星星、闪电）、音效；远端车同样显示 | 第二波 |

接口约定（第一波各模块的导出，名称可以按代码风格调整，但能力要齐全，并在报告里写清楚实际 API）：

```ts
// W: src/item/item-catalog.ts
export interface ItemState { name: string; lifeMs: number; size?: number; item?: string; firing?: string;
  fired?: string; itemFx?: string; firingFx?: string; firedFx?: string; auxFx?: string[] }
export interface ItemDefinition { idx: number; name: string; folder: string; base: number;
  title: string; description: string; states: ReadonlyMap<string, ItemState> }
export interface ItemCatalog {
  get(idx: number): ItemDefinition | undefined;
  byName(name: string): ItemDefinition | undefined;
  modelCandidates(def: ItemDefinition, stem: string): string[];   // 规范路径，按优先级
  soundCandidates(def: ItemDefinition, stem: string): string[];
  slotIcon(idx: number): string; smallIcon(idx: number): string; noticeIcon(idx: number): string;
}
export function loadItemCatalog(library): Promise<ItemCatalog>;

// W: src/item/item-cubes.ts（加载赛道时生成，挂在 map 结果上，类似 lteCoins）
export interface ItemCubeField {
  readonly object: Object3D;                 // 加到赛道 group
  readonly count: number;
  attach(coordinator, kartPosition: () => Vec3, canCollect: () => boolean,
    onPickup: (cubeId: number) => void): void;   // 类别 2 对象，queueKartPairObject
  update(nowMs: number): void;
  dispose(): void;
}
// W: src/item/item-hazards.ts
export interface ItemHazardField { attach(coordinator, kartPosition, canTrigger,
  onTrigger: (hazard: { id: number; itemIdx: number; kind: string; position: Vec3 }) => void): void;
  update(nowMs: number): void; dispose(): void }

// D: AL（physics）在 drivingMode.kind==="item" 时
physics.itemMode: boolean;
physics.setItemSlots(slots: readonly number[]): void;   // -1 为空，容量 = tuning.itemSlotCapacity
physics.itemSlotCapacity: number;
physics.startItemBooster(): boolean;                    // itemBoosterTime
physics.itemEffects: {
  apply(kind: "spin"|"trap"|"launch"|"reverse"|"slow"|"shrink"|"barrier"|"pull",
    durationMs: number, options?: object): void;
  escapePress(): void;                                   // 被困时左右键
  readonly active: ReadonlySet<string>; readonly immune: boolean; readonly canUseItem: boolean;
  clear(): void;
};
// 输入：道具赛里 Ctrl 的按下与松开、Alt、Z 交给道具控制器，不再走 startNormalBooster/reorderSpeedSlots

// H: 道具 HUD 的输入
interface ItemHudState { slots: number[]; capacity: 2|3; reorderProgress?: number;
  lock?: { remainingMs: number }; timeBomb?: { remainingMs: number };
  slotChanger: number|"infinite"; itemChanger: number|"infinite";
  aim?: { phase: "aiming"|"inrange"|"ontarget"; x: number; y: number };   // 1600×900 舞台坐标
  warning?: "rocket"|"waterfly"; cloud?: { opacity: number }; abuseUntil?: number;
  notices: Array<{ kind: "bad"|"good"; itemIdx: number; text: string; at: number }>;
  log: Array<{ attacker: string; victim: string; itemIdx: number; failed: boolean;
    team?: "solo"|"red"|"blue"; at: number }>;
  infoCard?: { itemIdx: number } }
```

## 8. 结果与成就

- 个人道具赛：与竞速相同，按完赛时间排名，第一名冲线后 10 秒结束。
- 组队道具赛：**最先冲线者的队伍获胜**，不计积分 **[还原]**（公认规则；原版观战道具结果行没有 TP 列 `item_line_template@zz`）。快照仍给 `teamScores`（为兼容校验），但 `winningTeam` = 第一名的队伍；结算界面道具组队不显示 TP 列和 TP 板。
- 成就：数据服务把道具赛归为 gameType 2（个人）/ 4（组队），`raceGameTypes` 让 0 包含 2、4，6 = {2,4}；激活原版 30 条道具赛成就（682–705、718–723）。

## 9. 分阶段

1. **第一波（并行）**：S 服务器（游戏节点+数据服务+导出工具）；L 模式身份与大厅/房间/选图/结算；W 道具数据、道具箱、赛道危险物、载图准入；D 物理与输入；H HUD。
2. **第二波**：道具控制器、表现层、联机收发、比赛装配接线；端到端可玩。
3. **第三波**：见附录 C。

---

## 附录 A：概率表（权重，top/high/mid/low）

个人 `itemProb_indi@zz`：banana(8) 25/0/0/0 · cloud2(114) 20/0/0/0 · shield(10) 40/25/0/0 · emp(12) 15/0/0/0 · devil(2) 0/2/2/2 · guideRocket(33) 0/0/5/3 · ufo(3) 0/0/5/6 · barricade(113) 0/0/5/5 · rocket(7) 0/23/20/0 · waterBomb(9) 0/20/11/0 · waterFly(4) 0/25/10/0 · thunderbolt(111) 0/0/3/1 · booster(6) 0/0/24/51 · magnet(5) 0/5/15/32

组队 `itemProb_team2@cn`：banana 25/2/0/0 · cloud2 20/0/0/0 · shield 35/20/0/0 · emp 10/0/5/0 · devil 0/2/2/2 · guideRocket 0/0/3/4 · ufo 0/0/4/5 · barricade 0/0/5/5 · randomRocket(127) 0/15/5/0 · rocket 0/10/10/0 · waterBomb 0/15/10/0 · waterFly 0/25/15/0 · thunderbolt 0/0/3/1 · booster 0/0/20/60 · magnet 0/5/8/20 · scanning(109) 10/1/0/0 · slotLock(110) 0/1/2/2 · angel(11) 0/1/3/1 · timeBomb(13) 0/3/5/0

导出工具从原版文件读取，不手抄。

## 附录 B：道具行为

时间线都从 `startAt` 起算；“目标”由服务器在 `use` 时决定；`eta` = 夹在 [300, Use.life] 的 名次距离差 / 速度（导弹类 100 m/s，水苍蝇 60 m/s）**[还原]**。飞碟不按距离飞行：它的 Use（1500）就是挂在目标身上的 fired00 从身后上方降到头顶的过程（终点正好是 fired01 的悬停高度 4.42，`affecting.ogg` 长 1501 ms），所以固定 +1500 生效。**[数据]**

| idx | 道具 | 用法 | 目标 | 时间线 | 受害效果 | 护盾 | 天使 |
|---|---|---|---|---|---|---|---|
| 6 | booster 加速器 | 立即 | 自己 | — | 自己：道具加速 `itemBoosterTime`（3000） | — | — |
| 8 | banana 香蕉皮 | 丢在身后（`point`=车后 4 m） | 放置物 | +500 出现，存在 30000，半径 2.0 | 打转 2000（`당함`、`trapped` 音） | 挡 | 挡 |
| 9 | waterBomb 水炸弹 | 沿赛道中心线向前约 211 个单位 **[还原]** | 区域（含自己和队友） | +1000 爆开，半径 10，持续 1000 | 进入后困住 2000 + 蓝盾 2000 | 挡 | 挡 |
| 4 | waterFly 水苍蝇 | 立即 | 前一名对手 | +eta(≤2000) | 困住 1000 + 蓝盾 2000 | 挡 | 挡 |
| 7 | rocket 导弹 | 按住瞄准、松开发射 | 锁定对手（无锁定=哑弹） | +eta(≤1500) | 炸飞 1500（`미사일폭발`） | 挡 | 挡 |
| 33 | guideRocket 追踪导弹 | 立即 | 全场第一名且为对手 | +eta(≤1500) | 同导弹 | 挡 | 挡 |
| 127 | randomRocket 随机导弹 | 立即 | 随机一名领先的对手 | +eta(≤1500) | 同导弹 | 挡 | 挡 |
| 5 | magnet 磁铁 | 按住瞄准，松开使用 | 前方车手（含队友） | 立即牵引 3000，允许同时使用加速器 | 自己被拉向目标，未锁定时无牵引 | — | — |
| 10 | shield 护盾 | 立即 | 自己 | 持续 2000 | 每层挡一次，见上文 | — | — |
| 11 | angel 天使 | 立即 | 全队（含自己） | +500 生效，持续 4000 | 不挡大魔王类、乌云类、飞碟及道具锁 | — | — |
| 2 | devil 大魔王 | 立即 | 所有对手 | +500 预警 1000，之后反向 3000 | 左右键颠倒 | 不挡 | 不挡 |
| 3 | ufo 飞碟 | 立即 | 全场第一名且为对手 | +1500（Use：fired00 降到目标头顶，`affecting` 同时响），减速 3000（fired01 悬停，`normalAffecting` **[还原]**），之后 PostAffect 500 飞走（fired02） | 驱动力×0.4、阻力×2 | 不挡 | 不挡；只有电磁波能解除（tip.xml:28、bonusStageProperty@tw:53），解除时只播电磁波自己的 fired01（飞碟被炸飞），不再播普通飞走；头饰按概率缩短为 1500 |
| 12 | emp 电磁波 | 立即 | 本队（含自己） | +500（Use）时生效 | 只解除**正处于飞碟减速中**的本队车手的飞碟效果（在他们车上播 `fired01`、Affect 1500）；没人中飞碟就没有任何效果，道具照样用掉 | — | — |
| 111 | thunderbolt 闪电 | 立即 | 所有领先的对手 | +500 预警 1000，再经过 600 落雷 | 原地定住 1500，保持车身尺寸 | 挡 | 挡 |
| 113 | barricade 路障 | 立即 | 全场第一名的路线（含自己或队友） | +1000 在领先者当前路线前方 70 处放置左、中、右三块，升起 266，存在 5000，单块半径 4.3 | 任一车手撞上后挡停 500，仅撞到的一块碎裂 | 挡 | 挡 |
| 114 | cloud2 乌云 | 立即 | 穿过云墙的对手 | 在使用者所在处立起（Use 666，`무지개구름_1`），站 Set 10000（`무지개구름_2`，宽约 60 m、高约 22 m，朝使用者车头方向横在路上），Remove 666 消失 | 穿过云墙时屏幕遮挡（`cloud2Effect.bml`，遮挡窗口 1500：原版 3000 ms 的遮挡动画淡入、停留、淡出 **[还原]**） | 不挡 | 不挡 |
| 109 | scanning 透视镜 | 立即 | 本队 | +500（Use）起 8000，fired01 显示在全队车上 | 本队看到对手道具槽 | — | — |
| 110 | slotLock 道具锁 | 立即 | 所有对手 | +2000 锁 3000 | 不能用道具（天使除外） | 不挡 | 不挡 |
| 13 | timeBomb 定时水炸弹 | 立即（挂在自己车上） | 区域 | +3000 在使用者当前位置爆开，半径 15，持续 1000 | 困住 2000 + 蓝盾 2000（含自己和队友） | 挡 | 挡 |

赛道预置：banana 打转 2000；mine / mineHidden 炸飞 1500（`size` 3.0 时用其值）；waterMine 接触半径 2（Set `size`）困住 2000（Explode `size` 10 是爆炸半径，ice_I10 有几颗水雷和道具箱、香蕉排在一起，按 10 m 触发会离很远就被困）。

缺失音效回退：waterFly 的 `trapped` → `waterBomb/trapped.ogg`；barricade 的 `shield` → `shield/shield.ogg`。大魔王类不回退：它们只有一条长 `affecting`（大魔王 6306 ms ≈ Preaffect + Affect + Escape）覆盖全程。

## 附录 C：第三阶段（车辆、宠物、配件特性；特殊道具；换位/变更卡；赛中金币；结算称号）

调研原文：会话草稿 `phase3-out/research-6.md`（特性）、`research-13.md`（按车辆的道具表与特殊道具）、`research-5.md`（换位/变更卡、称号与遗漏）；整理过的数据：`phase3/slot/merged_rowkey.json`、`special-item-registry.json`、`kartparams.json`。导出工具必须从原版文件重新生成这些数据，不能抄草稿。

### C.1 原则
- 克制类道具只有对方真的处于对应状态时才起作用，否则什么都不发生（道具照样消耗）。目前就是电磁波（只解除正在生效的飞碟）。保护类道具（护盾、天使、黄金盾牌、保护盾）是事先开启的保护，不属于这一类。
- 装备特性按冻结的参赛装备算：卡丁车 `itemIds["3"]`、角色 `"1"`、宠物 `"21"`、护目镜 `"8"`、气球 `"9"`、头饰 `"11"`、飞行宠物 `"52"`。服务器从 `race.roster` 冻结装备取；客户端从房间快照 `race.roster[i].equipment.itemIds` 取（不要用匿名/竞赛房间改写过的展示外观）。
- 属性值格式 `"p"` 或 `"p道具赛,p对AI"`：道具赛只用第一个数，`-1` 当 0（EC:101-106）。有效值 = 基础 `etc_/itemTable.kml` 叠加 `@cn`（按 tag+id 覆盖）。
- 概率判定必须客户端与服务器一致，用确定性掷骰：`roll(kind) = fnv1a32(\`${raceId}|${useId}|${hazardId}|${victimId}|${kind}\`) % 100`，`roll < p` 即成功（useId/hazardId 没有时写 0）。TS 与 Go 各实现一份并用同一组向量测试。

### C.2 装备特性（受害者客户端判定，服务器按冻结装备校验 `by`/`variant`）
判定顺序：暂停/复位 → 逃脱蓝盾 → 装备完全防御（下表“挡”）→ 护盾道具 → 天使 → 部分减免（气球、头饰、奇奇）→ 命中。

| 属性（持有者） | 作用道具 | 结果 | `by` / `variant` |
|---|---|---|---|
| `rocket`（车、宠物） | 普通导弹 7、五发导弹 15、可乐导弹 30。黄金导弹 32/102/107/126 只检验赛车防御 | p% 挡（SpecialShield） | `by:"kart"`/`"pet"` |
| `waterfly`（车、宠物） | waterFly 4 及水苍蝇类 118/119/120 | p% 挡 | 同上 |
| `waterBomb`（宠物） | 水炸弹类：9、13、19、20、21、22、27、28、29、34、35、44、47 | p% 挡 | `by:"pet"` |
| `onlyWaterBomb`（车） | 只有 waterBomb 9 | p% 挡 | `by:"kart"` |
| `waterflyToWaterBomb` / `allflyToAllBomb`（车） | 水苍蝇类按水炸弹算，走 `onlyWaterBomb` 的掷骰 | — | `by:"kart"` |
| `devil`（车、宠物） | devil 2、drrMine 23、newDevil 38 | p% 挡，播 `대마왕_방어효과` | `by:"kart"`/`"pet"` |
| `snowBomb`（宠物） | snowBomb 34、timeSnowBomb 35 | p% 挡 | `by:"pet"` |
| `banana`（车）、`iceBanana`（车，仅 `ice_` 赛道 100%） | 香蕉 8、巨型香蕉 85（含赛道预置） | p% 吃掉：自己不受影响，香蕉被消耗，播 `바나나먹기` | `by:"eat"` |
| `mine`（+`mineWithEggMine`/`mineWithKindOfEgg` 扩到蛋蛋弹类 45/82/83）（车） | 地雷类 17/45/82/83/129/130（含赛道预置） | p% 不受影响；车有 `eatMine` 时地雷被吃掉移除 | `by:"kart"` 或 `"eat"` |
| `waterMine`（车） | 水雷 37 | p% 挡 | `by:"kart"` |
| `siren`（车） | 警灯 24 的撞开 | 100% 免疫 | `by:"kart"` |
| `waterAngel`（车） | 水苍蝇 4、水弹 9/19/20/22、水雷 37 | p% 自动快速逃脱，困住 500 ms | 命中照报，`variant:"quick"` |
| 气球 `prob`（`"9"`） | 导弹 7、五发导弹 15、追踪导弹 33、随机导弹 127、可乐导弹 30（**黄金导弹类 32/102/107/126 不行**） | p% 气球爆掉，导弹改为 `AffectSmall`（1000 ms 小幅炸飞），并得 10 金币 | `variant:"balloon"` |
| 头饰 `probability`（`"11"`） | ufo 3 | p% 改为 `HeadBandAffect`：减速 1500 ms（不再有 PostAffect） | `variant:"headband"` |
| 角色 `lucciUfo` | ufo 3 | p% 改为 `BonusAffect`：减速照常，得 10 金币 | `variant:"bonus"` |
| 角色 `lucciMine` + 车 `eatMine` | 吃掉地雷 | `EatBonus`：得 10 金币 | `by:"eat"`, `variant:"bonus"` |
| 护目镜 `trans` / `cloudTime`，车 `trans` | 乌云类 114/115/1 | 遮挡不透明度 ×(1−trans)，时长 ×cloudTime；不是防御，不上报 | — |
| 车 `useTwoRocket` / `useTwoGoldRocket` | 发射 rocket / goldRocket 类 | 一次发两枚，打同一目标，第二枚晚 200 ms，各自判定 | `used.count:2`，命中带 `shot:0|1` |
| 车 `lucciItemCube` | 吃道具箱 | 服务器 p% 加 10 金币 | — |
| 飞行宠物 `tuneGroupId=204` | 道具加速器 | `itemBoosterTime` +250 | — |

### C.3 按车辆的道具表（服务器）
- 表 = 基础文件叠加 `@cn` 行（`transformByKart` 按 (kartId, srcIdx, gitType)、`fired2Gain` 按 (kartId, firedItemIdx)、`firing2Gain` 按 (kartId, firingItemIdx, gameType)、`animalBooster` 按 kartId 覆盖；概率 0/-1 表示取消）。`gitType` 缺省或 `no_flag` 生效，`bossOnly` 忽略；`firing2Gain` 带 `gameType` 的行忽略。
- 吃道具箱得到道具时依次：限制（`itemGameRestrictionItemCount`，只对抽箱）→ `transform@zz`（赛道 `level` 0/1 时定时水炸弹→水炸弹；反向赛道且 level 0/2/3/4 时大魔王→R博士 23）→ `transformByKart`（p% 替换）→ `animalBooster`（得到加速器且该车有行时按 prob%，缺省 100，变成特殊加速器 31，图标 `item/slot/animal<iconId>.png`）。
- 使用道具（`use` 成功、槽 0 取出后）：`firing2Gain` 按实际使用的道具掷骰，得到的道具放进第一个空槽。
- 确认命中（受害者报 `result:"hit"`）后：`fired2Gain` 按受害者的车掷骰，得到的道具放进受害者第一个空槽，并以 `{action:"slots", slots, changers}` 推给受害者。
- 得到的道具不再经过变换表；满槽就丢弃。
- 迅引擎道具车（46 辆，导出表：引擎 12、道具车参数、`defaultExceedType` 对应的 `chargerSystemboosterUseCount=0`）：开赛时从 `itemProb_indi@zz` 的 14 种道具里等概率抽一个放进槽 0，再过 `transformByKart`；客户端在槽上播 `item/slot/12thEngineEffect_Big.bml`（`차져슬롯이펙트_big.1s`）。服务器在开赛快照之后第一次 `slots` 推送时给出（新增事件动作见 C.7）。

### C.4 特殊道具（变换、获得表带出的 49 种）
登记：idx、名称、`item.rho` 文件夹与变体 base 按 `special-item-registry.json`（导出时从原版重新核对）。客户端目录、服务器规则、表现层都按 base 取状态时长（不再固定 base 0）。行为（时长都取该 base 的 `life`）：

| 族 | 道具（idx） | 用法 / 目标 | 效果 | 护盾 | 天使 |
|---|---|---|---|---|---|
| 五发导弹 | 15 | 每次按住瞄准，松开发射一枚 | 每次消耗一发，剩余次数跟随槽位换位，最后一发用完才移出 | 挡 | 挡 |
| 导弹换皮 | 32、102、107、126、30 | 同导弹（瞄准） | 炸飞 | 挡 | 挡 |
| 致盲减速导弹 | 99 老虎、136 黑豹、131 特快、108 恐龙爪 | 同导弹 | 减速（飞碟系数）+ 该道具的屏幕遮挡，`Affect.life` | 挡 | 挡 |
| 舞狮导弹 | 134 | 同导弹，受害者**没有**来袭警告 | 打转 + 遮挡 2000 | 挡 | 挡 |
| 电磁导弹 / 像素导弹 | 104、117 | 同导弹 | 目标被定住 `AffectMain` 2000；**命中目标后** +500 在目标处展开半径 15 的磁场 1000，范围内其他对手减速 `AffectSub` 3000；目标挡住了就没有磁场（服务器拒绝磁场受害者的上报） | 挡 | 挡 |
| 水炸弹变体 | 34（困 3000）、20（2500）、47（2000）、27/44（2000 后道具锁 `PostAffect` 5000） | 同水炸弹（投掷） | 按各变体困住，毒性弹无蓝盾 | 挡 | 挡 |
| 定时水炸弹变体 | 21（2500）、35（3000）、28（2000 + 锁 5000） | 同定时水炸弹 | 同上（含自己与队友） | 挡 | 挡 |
| 水苍蝇变体 | 118（困 1500）、119（困 1000 + 锁 2000） | 同水苍蝇 | 119 的 AfterBoost（2000，`녹색열쇠`）给道具槽上锁 | 挡 | 挡 |
| 定时水炸弹苍蝇 | 120 | 前一名在赛车手（含队友） | 到达后挂在目标车上倒计时 2000，在目标处爆开半径 15，范围内所有人困住 2000 + 蓝盾 1000 | 挡 | 挡 |
| 蜜蜂 | 132 | 前一名对手 | 减速 + 蜂蜜遮挡 4000 | 挡 | 挡 |
| 地雷类 | 17、45、82、83、129、130 | 17 一次横排三枚，夺旗赛及其他变体一枚，半径 2，存在 30000 | 炸飞 1500 | 挡 | 挡 |
| 水雷 | 37 | 身后左右各一枚，触发半径 2（Set `size`）；第一次被触发就爆开（Explode：半径 10，持续 1000），期间进入半径的人都被困，之后消失 | 困住 2000 + 蓝盾 | 挡 | 挡 |
| 巨型香蕉 | 85 | 丢在身后，半径 7.5 | 打转 2000 | 挡 | 挡 |
| 弹性陷阱 | 25 | 丢在身后，半径 3 | 被弹回（knockback 500） | 挡 | 挡 |
| 废油弹 | 46 | 丢在身后，半径 2 | 油污遮挡 2000 | 挡 | 挡 |
| 黄金盾牌 / 保护盾 | 36（2500）、81（4000） | 自己 | 无敌：挡所有攻击（含大魔王类），不挡乌云遮挡；挡下时显示自己的 Defend（`쉴드방어`） | — | — |
| 超级盾牌 | 18 | 自己 | 护盾 3000 + 加速 `SuperBoosterTime`（3500） | — | — |
| 警灯 / 防护警灯 | 24（3000）、106（200 + 2000 + 护盾） | 自己 | 加速，期间撞到的对手打转 2000（对手自报，护盾期间免疫且不消耗普通护盾） | — | — |
| 黄金磁铁 | 103 | 同磁铁 | 锁定成功才牵引 3000 并获得一次护盾 | — | — |
| 隐身 | 101 | 自己 | 7000：其他队伍看不见该车（小地图上也没有；队友半透明），对手不能瞄准 | — | — |
| 特殊加速器 | 31 | 自己 | 加速 `AnimalBoosterTime`（4000） | — | — |
| 雪精灵 | 112 | 同导弹（瞄准） | 缩小 2000 | 不挡 | 挡 |
| 黑云 | 1、115 | 所有落后的对手 | 黑云遮挡（`cloud2Effect_1`）| 不挡 | 不挡 |
| 恶魔阿哥 / R博士 | 38 / 23 | 所有对手 | 前后键颠倒（38）/ 所有方向键颠倒（23），5000 | 不挡 | 不挡 |
| 龙卷风 | 135 | 对手占全场第一时，仅放置一个 | 撞上停住 2000；不会被撞碎，站满 StateActive 5000 后消失（StateEnd `용오름_4_사라짐`）；模型按 `itemSize` 缩放（升起/消失 0.5，站立 0.8） | 挡 | 挡 |
| 符咒 | 137 | 全场第一名且为对手 | 4000：不能动、不能用道具；方向键 QTE 可提前脱出，保留最多 500 ms 的 `EscapeAffect`，其他定身和道具锁继续独立计时（`talisman` 贴图与音效） | 挡 | 挡 |

缺失音效回退：雪/毒水苍蝇、定时水炸弹苍蝇的 `trapped` → `waterBomb/trapped.ogg`；废油弹的 `eat`/`firing` → 香蕉；龙卷风、符咒的 `shield` → `shield/shield.ogg`。R博士、恶魔阿哥和大魔王一样不回退。

### C.5 其他规则修正
- 天使、电磁波、透视镜：从 `startAt + Use.life`（500）起生效（透视镜的服务器通知在使用时就发出，客户端从结束前 Affect.life 才显示）。
- 道具加速器的加速系数：车辆 XML 的 `BoosterAccelFactorItem`（1.6–1.8）覆盖到物理数据表的 `boostAccelFactorOnlyItem`（目前都是 1.5）。
- **脱出加速**由车身的 `UseExtendedAfterBooster` 或 `useExtendedAfterBoosterMore` 决定。普通水弹、水苍蝇、水雷支持两种配置。定时、冰冻、毒性等特殊水系需要后者。脱出后 1000 ms 内按 ↑ 触发瞬间加速（状态 2，`driftBoostTick`）。

### C.6 道具换位卡 / 道具变更卡（消耗品，按原版）
- 物品：类别 7。`7:1` 道具换位卡（计数）、`7:2` 道具变更卡（计数）、`7:3` 道具变更卡使用券（限时，期间无限变更）、`7:4` 道具换位卡使用券（限时，期间无限换位）。商城按原版 `stockCard.xml` 上架使用券 1/7/30 天（10/45/140 点券）；道具卡包等已有来源照旧；“我的物品”的精品道具里显示数量。
- 开赛时数据服务给每位车手 `changers {slot: 张数|-1(使用券), item: 张数|-1}`（随装备校验一起拿），游戏节点冻结。
- Alt 换位：有卡或券、槽 0 与槽 1 都有道具才执行，扣 1 张（券不扣）；道具锁期间也可以。
- Z 变更：有卡或券、槽 0 有道具、该道具是“新获得后还没变更过”（吃箱、获得表、开局道具都会重新允许）、没被道具锁：从变更表（`itemProb_indiChanger@zz` / `itemProb_teamChanger2@cn`）按当前名次组重抽槽 0（同样套限制），扣 1 张（券不扣）；之后直到下一个新道具前不能再变更。
- 回包都带 `changers {slot, item, itemArmed}`。HUD：有卡显示 `x张数`（最多三位），有券显示 ∞，不能用时用 `disableUv`，没有卡也没有券时不显示该行。
- 结算：`RaceSettlement` 带每人消耗的卡数，数据服务在同一事务里扣库存（不低于 0，按 raceId 幂等）。

### C.7 协议增补
- `grant`、`used`、`slots` 回包加 `changers`；新的推送 `{action:"slots", slots, changers, reason:"gain"|"start", itemId}`（获得表、开局道具）。
- `used` 和 `placed` 的可选 `objects` 给出同一次使用产生的额外障碍物。每个对象有独立的 `useId` 和 `point`，共享使用者和时间线。`slotRounds` 与 `slots` 一一对应，五发导弹记录剩余 1 到 5 发，其他槽为 0，没有五发导弹时可省略。详见 [协议](../SERVER_PROTOCOL.md)。
- `used` 加 `count`（双发导弹为 2，其他省略）；`hit` 请求与广播加可选 `shot`（0/1）与 `variant`（`"small"|"headband"|"bonus"|"quick"|"balloon"`），`by` 增加 `"kart"|"pet"|"eat"`；服务器按冻结装备与道具校验（不满足就拒绝该 `by`/`variant`）。
- 新事件 `{action:"lucci", amount, reason}` 只发给得到金币的人（HUD 提示）。

### C.8 赛中金币
金额统一 10（原版只给出飞碟奖励 `lucci='10'`，其余沿用 **[还原]**）：金币道具箱（`lucciItemCube`）、奇奇被飞碟击中（`lucciUfo`）、气球爆掉、吃掉地雷（`lucciMine`）。服务器累计到该车手本局奖励的金币里（结算时单独列 `bonusLucci`），数据服务的单局金币上限加上本局可能的赛中金币上限（每人每局最多 200）。

### C.9 结算称号
`stage_mqGameFinal.rho/title_icons/namemap@zz`：百发百中（`fail=0`，且至少命中一次）、铁壁防御（天使 5 次）、炮台模式（导弹类 10 次）、苍蝇之王（水苍蝇 10）、地毯式轰炸（水炸弹 10）、阴云密布（乌云类 10）、莫名吸引（磁铁 10）、入侵地球（飞碟 10）、速度战（加速器 10）、完美起步（起步加速成功）、唯我独尊（每圈过线都是第 1 且第 1 名完赛）、安全第一（全程没被道具命中）。中文名为 **[还原]**。服务器按本局使用/命中记录计算，结果行带 `titles`；结算界面的 `titleCont` 显示图标 `title_icons/<名>_1.png` 并每 1600 ms 轮换名称。

### C.10 界面补充
道具说明卡：本局第一次显示 `first`/`first_desc`（扳手图标），之后显示名称 + 图标 + Ctrl 动画 + 说明；倒计时期间左下角显示教程板（持有换位/变更卡时 `changerTuto`，组队赛 `avoidTeamkill`）。

## 附录 D：实现与本规格的差异（按原版数据修正）

- 电磁波在激活时解除飞碟减速，不接受 `by:"emp"`。服务器把届时可能受影响的队员放入 `used.targets`，包括飞碟已落下但命中报告仍在途的队员。客户端按实际命中时间结算，激活后才落下的飞碟继续生效。
- 提前挣脱水泡时受害者发 `escape {useId}`，服务器向其他人转发 `{action:"escaped", playerId, useId, itemId, hazardId?}`；被拒的使用会撤回本机已触发的效果，并用 `slots` 请求取回服务器的道具槽。
- 变更卡重抽同样经过限制与变换表（`changerTuto01@cn`“一定几率出现特殊道具”，而变更表里特殊道具权重为 0）；迅车开局道具也走完整变换（含 `transform@zz`）。
- `fired2Gain` 在被吃掉（香蕉防御 100% 的车也有香蕉→加速器的获得行）和被磁铁吸时也触发（`fired2Gain@cn:24` 有 magnet 行）。
- 22 条道具赛道在 `track@zz` 里没有 `level`，按 0 处理（定时水炸弹在这些赛道上变成水炸弹）。
- 毒性水炸弹类 27、28、29、44 无 EscapeAffect，结束后显示钥匙锁。冰冻水炸弹的 EscapeAffect 没有蓝盾模型。
- 黄金盾牌、保护盾、隐身和天使、电磁波、透视镜一样在 Use（500 ms）之后生效；黄金盾牌期间也不会被道具锁锁住。
- 被丢下的水雷第一次被触发（踩到、被护盾或装备挡住都算）就爆开：各客户端收到这次命中后，把它的区域换成 Explode 半径 10、持续 1000；服务器从第一次上报起只在 Explode.life（加 1000 容差）内接受其他人的上报。赛道预置地雷被吃掉后暂不从路上移除。
- 瞄准（导弹类、雪精灵、磁铁等“按住瞄准”的道具）：候选在镜头前方 30° 内、200 m 内，按偏离镜头方向最小的选；已锁上的目标在 42°、240 m 内保持，离开后还有 350 ms 宽限才丢失；宽限期间暂停锁定计时，隐身的对手和已退赛车手立即失去锁定。松开按键时再检查一次。同一目标持续 400 ms 才从绿圈变红圈（锁定），准星大小随进度变化。**[还原]**（骑手学校只说“按住 Ctrl 出现绿色准星，转向对准变红后松开”）。macOS 上 Ctrl+←/→ 是系统切换桌面的快捷键，瞄准时会吞掉转向，可在设置里把道具键改成别的键。
- 道具命中会按原版模型的 `firedkart` 节点带动受害车：水泡把车抬进泡里（约 3.6 m）并晃动，导弹爆炸把车抛起约 11 m 并前翻，香蕉 `당함` 原地转八圈，龙卷风把车抛起。只改画面上的车（物理、网络、特效模型都用原位置）；效果提前结束时车按重力落回。物理里原有的上浮/抛起/转圈数值归零。经典导弹、香蕉、地雷在车上不挂模型，车身效果不带道具编号，这时按 1500 ms 内刚命中这辆车的道具取带动模型（以前因此从不抛车）。
- 赛道预置危险物（`ToMovableObject` banana / mine / waterMine）的嵌套场景只是载体（pirate_I05 的香蕉是空节点，factory_I04 的螺旋桨机器人拖着水雷，gold_I06 的地雷是透明盒子加 `object@model="item01_trans"`）：道具赛在锚点处一直显示该道具 Set 状态的模型（有 `object@model` 时用同一文件夹里的那个模型），被触发后不移除；没有 `model` 的 mineHidden 不显示。竞速（含 50人乱斗）与计时赛只把载体当布景载入（准入 `item-hazard-scenery-admitted`，与发行版不同）：机器人照常飞行；嵌套场景里带载体模型（根节点下有 `Relement` 子节点：工厂的螺旋桨机器人、未来工厂 能量之源泉的 UFO 机器人、ice_I10 的企鹅、tomb_I09 的南瓜幽灵）的，在锚点处同样显示该道具的 Set 模型（`src/item/hazard-scenery-items.ts`，工厂 巨型齿轮按数据是香蕉）；只有隐藏标记网格的“光秃”危险物（路上的香蕉/地雷/水雷）不显示，免得看起来像陷阱却没有作用；`onlyItemGame` 的危险物仍不载入。载体上的**水雷**会困车（`src/item/hazard-traps.ts`，用户 2026-10-14 要求，非发行版行为）：碰到即进水泡 2000 ms（Affect），左右连按可提前脱出，之后 EscapeAffect 蓝盾 2000 ms；不给逃脱加速（竞速房没有道具加速可解释，避免反作弊误判）；不看装备特性。远端车没有服务器事件，各客户端按“碰到水雷后 800 ms 内从行驶（≥5 m/s）急停”显示它的水泡，开出 1 m 或满 2000 ms 结束 **[还原]**。香蕉、地雷仍只显示。
- 路障的三块可分别碎裂，收到 `removed` 后播放该块 StateEnd。龙卷风不可撞碎。
- 其他表现修正：道具锁的锁模型显示 Affect + Postaffect（3000，和 `자물쇠 피격.ogg` 2886 ms 一致），不再 1 秒就消失；黑云和乌云走同一个遮挡通道（`cloud2Effect_1`），不再和致盲导弹、蜜蜂、废油的遮挡互相顶替；水苍蝇等的蓝盾播 EscapeAffect 的 `trapped`；毒性水炸弹命中后持续禁用道具，水泡结束时开始显示 5 秒钥匙锁。若提前挣脱，服务端、HUD 和车身特效同步提前开始这 5 秒倒计时，其他来源的道具锁独立计时。
- 卡丁车 972/1263 的 cloud2→黑云按数据给 idx 1（Set 30000）；`cokeRocketWorldCup` 没有 idx，按 30 发放。
- 3 槽车的 Alt 只交换槽 0 与槽 1；称号“铁壁防御”因天使每局最多 2 次基本拿不到（原版数据如此）。
- 赛中金币每人每局最多 200，结算时单独列 `bonusLucci`，不乘经验/金币倍率。
