# 抽奖：寻宝、精品道具场与 BINGO2

本文是抽奖功能的约定，补充 `ECONOMY.md`。抽奖结果、材料数量、保底进度都以**数据服务**为准；浏览器只显示。

## 1. 已确认的产品决定（2026-10-09）

| 项 | 决定 |
| --- | --- |
| 范围 | 寻宝活动（原版 `RouletteStage`，`stage_/treasureHunt`）和精品道具场（原版 `GachaUseStage`，`stage_/gachaUse`），服务端与前端一起实现 |
| 活动期限 | 默认一直开放，不按原版日期（寻宝原版 2026-07-16 ~ 08-13）；管理员可在管理页面关闭任一活动或设置开放时段 |
| 材料来源 | 原版礼包按原版价格出售（界面“兑换”按钮），另有每日免费材料（管理员可改） |
| 寻宝概率 | 原版在服务端，客户端没有：按保底次数推算（第 3 节） |
| 抽到已永久拥有的道具 | 照原版“您已持有该道具，请重新尝试”：本次不消耗任何材料，请求停止（第 3、4 节） |

## 2. 数据（`internal/data/lottery/lottery.json`）

由 `client/tools/export-lottery-data.mjs` 从 mirror/p3553 导出（`--check` 校验是否过期；`go test ./internal/data/lottery` 校验版本号，**不要手改**）：

- `lotteries`：`zeta_/cn/lottery/lottery.xml` 中每个以 24 类道具为 id 的抽奖（220 个）。`sets` 为 rewardList 引用的奖池，**每次使用从每个奖池各抽一件**（原版“可获得共6种道具”的礼盒即 6 个奖池）。`key` 为 `needOther`：每次使用另外消耗 1 个的钥匙道具（幸运车胎、变形齿轮）；`clientNeedOther` 只是客户端显示用的道具，不消耗。单奖池在精品道具场沿用管理员时段。多奖池按原版时间选择当前奖池，我的物品开箱还会检查道具有效期。
- `rewardSets`：奖池，`weight` 为原版 `prob`（0 永不抽中），`notice` 为原版 `needToNotice`（精品道具），`summary` 为“可获得道具”列表的顺序。
- `mileage`：`lotteryMileage.xml` 中类型为 lottery 的保底（启程加速箱 24:1233 为 500 次，稀有重聚箱 24:1256 为 1000 和 1800 次）。`eventItemId` 是不累计保底的 [活动] 版本。
- `bingo`：`bingoGacha.xml`、`bingoGachaSet.xml` 与 `lotteryMileage.xml` 的当前 `bingoSet` 活动；保留 event、普通/活动宝石、25 项概率表、5 套最终奖励、两级连线奖池及各套积分门槛。号码变更表只保留数据，不开启已过期的旧道具功能（见第 10 节）。
- `treasureHunts`：`treasureHunt.xml` 的寻宝表（夏日主题，174 项）。`summary` 1–9 为九个格子，`acquireCount` 为保底次数（750/450/150/50）。材料：`material` 海洋寻宝放大镜（34:883）、`eventMaterial` [活动]海洋寻宝放大镜（34:884）、`otherMaterial` 幸运藏宝图（34:834）。
- `packs`：stock.kml 中正在出售、含抽奖道具或寻宝材料、或只含钥匙道具的原版礼包（493 个；规则同商店报价，但允许多物品礼包；含 `setEventTemp` 钩子、一天一次、特殊限制的除外）。
- `stocks`：上面引用的全部 stock 及其物品（数量、天数，0 为永久）。
- `items`：商店目录以外的道具名称（item.kml 中非商店分类的全部道具与被引用的道具），`count` 为可叠加（isAdditional），抽奖道具与材料带 `effect`（原版说明）。56:1 酷币记入 K币，62:1 电池记入点券，其余进库存。

## 3. 寻宝

- 每次抽：优先用 [活动]放大镜，没有再用普通放大镜，同时消耗 1 张藏宝图。用 [活动]放大镜的抽奖**不计入也不重置保底**（原版“活动放大镜不参与保底次数变更”）。
- 概率（百万分比，`lottery/draw.go`）：保底道具 1/(2×保底次数)（天蝎 迅 0.0666%、黑鲨 迅 0.1111%、蓝色威龙 迅 0.3333%、超负荷高级部件 迅 1%）；其余 5 个格子道具各 0.5%；剩下 165 件平分剩余概率（各约 0.58%，合计约 96%，即“神秘魔方”格）。
- 保底：每个保底道具一个计数（`lottery_counters`：`hunt:<表id>:<stockId>` = 上次获得后的计数抽数）。计数抽时，若某保底道具的计数 + 1 ≥ 保底次数则直接给它（多个同时到期先给次数短的）；获得后只把该道具的计数清零（原版“只重置已获得道具的保底获得计数”）。已永久拥有的保底道具到期时不再强制，计数清零后正常抽。
- 稀有度（格子与结果的原版图）：保底道具按次数从长到短为 ultimate、legend、unique、epic，其他格子 rare，其余 normal。
- 10 个使用为一次请求（最多 10 次，材料不足即停）；10 个使用（连续）是浏览器连续发 10 抽请求，直到玩家停止、材料不足或抽到已拥有道具。

## 4. 精品道具场

- 列出账号持有的全部抽奖道具（任何来源，包括探险队补给箱等宝箱），再加上有原版礼包出售、且正在开放的抽奖（新到旧）。
- 每次使用消耗 1 个抽奖道具和 1 个钥匙道具（若有），从每个奖池各抽一件；一次请求最多 10 次。有保底的抽奖每次使用 +1 积分，积分到达某个奖励即发放，到达最后一个后从 0 重新开始。
- 道具发放：可叠加道具累加数量（上限 1,000,000）；租用道具从 max(现在, 到期) 起续期；永久道具让租用变为永久。抽到的任一非叠加道具已永久拥有时，本次使用不消耗任何东西，请求停止（`stopped.code = ALREADY_OWNED`）。礼包购买时已永久拥有的道具跳过（`owned:true`），不退款。
- 每日免费（每个北京日、每个活动一次，打开界面时自动领取）：寻宝默认 [活动]海洋寻宝放大镜 ×5 + 幸运藏宝图 ×5；精品道具场默认 [活动]光明骑士幸运宝石 ×5 + 幸运车胎 ×5。

圣诞礼物包裹 24:1255 有 15 个时段，其中 7 个提供限量奖励。`lottery_quota` 按抽奖编号、开始时间和奖品编号累计发放量。抽中限量品且有库存时替换常规奖品。未中、库存耗尽或已永久持有时继续抽普通奖池。库存和扣费在同一事务中提交。

## 5. 活动开关（`lottery_activities`）

活动 id：`treasureHunt`（寻宝）、`gacha`（精品道具场整体）、`bingo`（BINGO2）、`lottery:<道具id>`（单个扭蛋）。普通扭蛋需要 `gacha` 与单品都开放；当前 Bingo 宝石需要 `bingo` 与单品都开放，无论从 Bingo、精品道具还是“我的物品”入口使用。没有设置行时一直开放、用默认每日道具。管理员可设 `enabled`、`start`/`end`（Unix 毫秒，[start, end)）以及 `treasureHunt`/`gacha`/`bingo` 的每日道具（最多 8 种，数量 1–1000，天数 0–365）。礼包只在它出售的东西所属活动开放时可买。

## 6. 接口（都需要 Bearer 会话；POST 套账号写入限流）

| 路径 | 说明 |
| --- | --- |
| `GET /api/lottery/items` | `{version, items:[{category,itemId,name,count?,effect?}]}`（ETag = 版本，gzip） |
| `GET /api/lottery/treasure-hunt` | `{activity{open,enabled,start,end}, huntId, theme, slots:[{slot,rarity,stockId,items,chance,acquireCount?,counter?,remaining?}], others{rewards,chance}, materials{material,eventMaterial?,other:{category,itemId,name,owned}}, packs, daily{available,claimed,items}, rewards}`；`chance` 为百万分比 |
| `POST /api/lottery/treasure-hunt/draw` | `{requestId, count: 1\|10}` → `{draws:[{stocks,items,slot?,rarity,pity?,event?}], stopped?{code,item?}, wallet, holdings{"34:883":n…}, counters, slots}`；关闭时 403 `LOTTERY_CLOSED`，`count` 其他值 400 `INVALID_COUNT` |
| `GET /api/lottery/gacha` | `{activity, daily, lotteries:[{itemId,name,owned,featured,open,key?}]}` |
| `GET /api/lottery/gacha/{itemId}` | `{lottery{itemId,name,caption,desc,effect,dialog,sets,rewards}, activity, owned, key?, summary:[{stockId,notice,items}], mileage?{points,event,prizes:[{points,items}]}, packs, daily}`；未知 404 `LOTTERY_NOT_FOUND` |
| `POST /api/lottery/gacha/draw` | `{requestId, itemId, count: 1..10}` → 同寻宝结果（另有 `prizes` 为保底奖励，`draws[].notice`） |
| `POST /api/lottery/packs/buy` | `{requestId, stockId, expectedPrice?, expectedCurrency?}` → `{wallet, items, purchaseId}`；错误同商店购买（`PRICE_CHANGED`、`EXP_REQUIRED`、`INSUFFICIENT_FUNDS`、`REQUEST_ID_CONFLICT`），另有 404 `PACK_NOT_FOUND`、403 `LOTTERY_CLOSED`。写入 `purchases`（`offer_id` = `p<stockId>`）与 `wallet_ledger`（原因 `purchase`，计入商城累计消费） |
| `POST /api/lottery/daily` | `{activity: "treasureHunt"\|"gacha"\|"bingo"}` → `{items, wallet}`；当天已领 409 `ALREADY_CLAIMED`，没有道具 409 `NOTHING_TO_CLAIM`；`gacha` 与 `bingo` 共用当天领取额度 |
| `GET /api/admin/lottery` | 管理员：`{activities:[…], lotteries:[{itemId,name}], serverTime}` |
| `PUT /api/admin/lottery` | 管理员：`{activity, enabled, start?, end?, daily?}` 保存，或 `{activity, reset:true}` 恢复默认 |

抽奖请求以 `requestId` 幂等（`lottery_draws` 保存结果，同一 id 重放返回原结果；类型、对象或次数不同 409 `REQUEST_ID_CONFLICT`）；一次也没抽成的请求不保存，可用同一 id 重试。货币道具的流水原因为 `lottery`（每日免费为 `lotterydaily`）。

## 7. 存储（抽奖基础 v8，Bingo 面板 v29）

```
lottery_draws(account_id, request_id, kind 'treasure'|'gacha'|'bingo-select'|'bingo-board'|'bingo-mileage', ref, count, result_json, created_at, PK(account_id, request_id))
lottery_counters(account_id, counter, value, updated_at, PK(account_id, counter))   -- hunt:<id>:<stockId> / mileage:<itemId>
lottery_daily(account_id, activity, day, created_at, PK(account_id, activity, day))
lottery_activities(activity PK, enabled, start_at NULL, end_at NULL, daily_json NULL, updated_by, updated_at)
bingo_boards(account_id, event_id, state_json, updated_at, PK(account_id, event_id))
```

材料用完后库存行保留在数量 0（道具图鉴仍算收藏过），`GET /api/inventory` 不再列出数量为 0 的行。

## 8. 与“我的物品”开箱的关系

“我的物品”的开箱（`POST /api/inventory/open`，与赛车探险队一起实现）与这里共用 `lottery.json`，但保留它自己的规则：按原版 rewardList 期限（过期 `LOTTERY_NOT_IN_PERIOD`）、把列出的奖池合并后只抽一件、`rpLimit` 需要经验、抽到已永久拥有的单件道具时按原版 `retryCount` 重抽。精品道具场打开同一个箱子时按本文规则（每个奖池各一件、管理员开关、已拥有则停止不消耗）。两边的规则以后如需统一再定。

## 9. 前端

- 大厅右侧“活动”面板（原版 mq 大厅 `eventmenu_pop`，按钮图 `stage_/mainMenu` 的 `event_thg_0x`、`limitedGacha_0x`）：寻宝活动、精品道具。
- 两个界面按原版 BML（运行时从资源库读取 `stage_window@zz`）用商店的 BML 组件渲染在 1080 高的虚拟屏幕上，全屏覆盖（含任务栏），Esc 或右上角关闭。原版 3D 场景（格子特效、扭蛋机背景、道具模型）用原版 2D 贴图代替：结果光效 `아이템출현광원_<稀有度>`、扭蛋背景 `통합가챠BG_<尺寸>`，道具图片用商店的车库快照。
- 代码：`client/src/lottery/`（`lottery-api.ts` 接口与校验，`treasure-hunt-view.ts`，`gacha-view.ts`，`lottery-shell.ts` 共用的全屏舞台、对话框与“兑换”窗口），入口 `client/src/timeattack/ready-lottery.ts`。

## 10. BINGO2（2026-10-16）

### 原版资源确认的规则

当前 `eventId = 16`，普通宝石为 `24:1241`，活动宝石为 `24:1242`，每次都消耗 `24:862` 幸运车胎。面板 5×5，横排 5 条、竖排 5 条、对角线 2 条，共 12 条连线奖励；全部 25 格激活后可领取最终奖励。

| setId | 最终 stockId | 奖励 | 积分门槛 |
| --- | --- | --- | --- |
| 1 | 32337 | 光明骑士迅 | 900 |
| 2 | 32338 | 音律迅 | 600 |
| 3 | 30415 | 黑骑士迅 | 900 |
| 4 | 30416 | 海德拉迅 | 600 |
| 5 | 30132 | 超负荷稀有部件迅 | 400 |

积分由 5 套面板共享，普通宝石成功使用一次加 1 分，活动宝石不加分。任一号码激活后不能换最终奖励，直到领取并重置面板。集齐面板领取只重置面板、保留积分；通过积分领取则同时把积分清零。连抽遇到面板完成或当前奖励积分达标立即停止，不自动领奖。未命中任何格时允许选择其他奖励；重复选择当前奖励不重洗面板。

每日默认发活动宝石 ×5、车胎 ×5。Bingo 与原精品道具入口共用一个北京日领取额度，实际继续使用 `lottery_daily.activity = gacha`，迁移前已经领过的玩家不能再领一份。管理员可分别配置两入口的赠品，但每天只能从其中一个入口领取一次。

进入 BINGO 时自动领取当日可领的免费材料。点击宝石区可兑换礼包，放大镜显示全部面板最终奖。单抽由活动宝石转为普通宝石时会先提示。网页连抽按已确认的同一种宝石和车胎数设定上限，每轮最多十次，逐次发送带独立请求 ID 的单抽。停止连抽后不再发送下一次，已经送达服务端的一次仍正常结算。旧接口保留事务式十抽。

### 明确属于本项目的兼容规则

客户端资源没有原服务端抽号算法，也没有解释两级奖池如何分配到 12 条线。以下规则已实现并测试，但不声称是官方算法：

- 根据原版 `White_1..50` / `Red_1..50` 资源，面板从 1–50 无放回抽 25 个不同号码。
- 用已激活格数 `n` 索引原表 `duplicateProbs[n]`，将值除以 10000 作为抽到新未激活格的概率；命中时在未激活格中均匀抽取，未命中时在已激活号码与板外号码中均匀抽取。表名本身不足以证明该概率语义，故保留本条明确说明。
- 创建面板时，10 条横/竖线从 `level2` 按原权重抽奖励，两条对角线从 `level1` 抽奖励；各线独立抽取，可重复。奖品在面板创建时确定并持久化，刷新不会重抽。
- 连线自动发奖且每轮每条线最多一次；连线或最终奖已永久拥有、或叠加后超出库存数量上限时，整组奖替换为该套 `replaceStockId = 10775`（30 酷币）。普通宝石本身的抽奖继续沿用第 4 节的已拥有则停止规则。
- 当前 CN 主窗口已没有换号按钮。旧字符串和概率表仍保留，但换号卡 `23:30027` 的原说明已于 2017 年到期，且当前表没有有效道具引用，因此本次不开放换号、付费换板或换礼物卡操作。

### 接口和幂等

所有接口都需要 Bearer 会话，写入使用现有账号限流和 UUID 请求 ID。

| 接口 | 请求 / 返回 |
| --- | --- |
| `GET /api/lottery/bingo` | 返回下述 `BingoState`；首次打开为账号创建面板，后续读取同一面板 |
| `POST /api/lottery/bingo/select` | `{requestId,setId}` → `BingoResult` |
| `POST /api/lottery/bingo/draw` | `{requestId,itemId,count:1\|10}` → `BingoResult`，只接受当前普通/活动宝石 |
| `POST /api/lottery/bingo/claim` | `{requestId,mode:"board"\|"mileage"}` → `BingoResult` |

```ts
type BingoState = {
  activity: { open: boolean; enabled: boolean; start: number | null; end: number | null };
  eventId: number; setId: number; points: number;
  sets: { id: number; mileagePoints: number; rewards: DrawnItem[] }[];
  board: {
    round: number;
    cells: { index: number; number: number; marked: boolean }[];
    lines: { index: number; cells: number[]; stockId: number; rewards: DrawnItem[];
             complete: boolean; rewarded: boolean }[];
    completedLines: number[]; rewardedLines: number[];
    lastNumber: number | null; complete: boolean;
  };
  canSelect: boolean; canClaimMileage: boolean;
  materials: { regular: ItemRef; event: ItemRef; key: ItemRef };
  packs: Pack[]; daily: Daily; serverTime: number;
};
type BingoResult = {
  bingo: BingoState;
  draws: (Draw & { bingo?: { number: number; duplicate: boolean; lines: number[] } })[];
  prizes: Draw[]; wallet: Wallet; holdings: Record<string, number>;
  stopped?: { code: string; item?: DrawnItem };
};
```

格索引为 0–24，线索引 0–4 为行、5–9 为列、10–11 为对角线；`duplicate` 表示此次未激活新格（包括板外号码）。所有数组即便为空也返回 `[]`；未抽号的 `lastNumber` 为 `null`。`DrawnItem`、`Draw`、`ItemRef`、`Pack`、`Daily`、`Wallet` 延续现有抽奖接口格式。

错误包括 `BINGO_UNAVAILABLE`、`INVALID_BINGO_SET`、`INVALID_BINGO_MODE`、`BINGO_BOARD_LOCKED`、`BINGO_NOT_READY`，另沿用登录、活动关闭、请求 ID 和次数校验。连抽停止原因在 `stopped.code`：`BINGO_COMPLETE`、`BINGO_MILEAGE_READY`、`INSUFFICIENT_ITEMS`、`ALREADY_OWNED`、`LOTTERY_EMPTY`。

卡片、材料扣除、连线/最终发奖、积分和请求结果在同一账号钱包锁及 MySQL 事务中提交。选板与领奖即使没有普通抽奖也保存幂等记录；同一个请求在重置后重放仍返回第一次的面板快照，不再发奖或修改现存卡片。无一次成功抽取的 draw 保留既有“可重试、不保存”规则。

旧 `POST /api/lottery/gacha/draw` 与 `POST /api/inventory/open` 使用当前 Bingo 宝石时，在实际成功消耗的同一事务里推进同一面板和积分。旧开箱仍保留第 8 节的原日期、奖池合并与重抽规则；不能绕过 Bingo 关闭、全盘完成和积分达标的限制。管理记录可筛选 `bingo-select`、`bingo-board`、`bingo-mileage`；宝石抽取继续记录为 `gacha`。
