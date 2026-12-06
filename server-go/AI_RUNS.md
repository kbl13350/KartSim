# AI 榜

单人游戏 → AI 榜 → 选择地图与原厂车辆 → 开始（F5）→ 选择指法 JSON → 自动跑图。主界面复用原版排位计时赛 BML、车辆预览、赛道卡片、设置与前十名列表；AI 开始免费，不调用普通排位报名或扣除 500 金币。原厂车辆默认采用当前已选的可用车型，纸箱或不可用车型回退到疾影迅。切换地图立即刷新相应排行榜（每张图一个榜：标准速度、个人赛、赛道自带圈数），仅显示完赛记录。全部记录与我的上传作为辅助管理入口，保留未完成、取消和待生成记录。纸箱车型（含资源标识 dummyBox、显示为“神秘车辆”的车型）不能选择，服务端同样拒绝。每份上传独立保存。所有登录玩家可以查询、下载原始 JSON 和 KSV、查看跑法、与 AI 对战；只有上传者可以提交结果或删除记录。

点击排行榜上的一条记录有两个选择（全部记录 / 我的上传里是两个同名按钮）：

- **查看跑法**：下载这条记录的原始指法，在普通比赛画面里用记录的赛道、原厂车辆和设置重跑一遍，画面左下角显示 AI 按下的键（方向键、Shift 漂移、Ctrl 氮气；文件里用到 Alt、空格、R 时一并显示）。不读 KSV，不上传，不保存任何结果，也不占用玩家当前选择的赛道、车辆和待上传文件。一帧内按下又松开的点按会多亮约 0.1 秒。
- **与 AI 对战**：下载这条记录的 KSV，作为影子（和“我的幻影”一样的半透明车）放到赛道上，玩家用自己的车和人物正常比赛，赛道、圈数、速度和模式与这条记录相同。需要已完赛且有录像的记录。这一场不计入计时赛纪录、奖励和 AI 榜；回到 AI 榜后提示双方用时和胜负（用时少于 AI 才算赢）。

指法文件的完整定义见仓库根目录的[指法标准](../FINGERING_STANDARD.md)，训练面板 `kart-train/` 导出的指法就是这一种文件。首版接受国服 p3553 的 `kart-ai-live-trajectory-v1`：最大 8 MiB，1–37,500 帧，每帧 16 ms，连续的 `tick` 和 `timeMs`，有序 `edges`（action 0、1、2、3、4、5、6、8、11；down 为布尔值）。地图和车型以开始前的界面选择为准。速度固定为标准速度，模式固定为个人赛，圈数固定为赛道资源自带的圈数（资源没有写明时为 2 圈），界面上都不能切换，也不跟随玩家自己的计时赛设置。起跑槽位和按键时间轴来自文件。原始文件保持不变，待生成记录再次跑图使用已保存的选择。车辆参数、碰撞体、起点来自当前资源；文件的轨迹、调校和声明成绩不用于计算。禁用玩家车库调校、宠物加成、自动前进、无缝氮气及自动二段加速。

浏览器以固定步长依次执行按键、当前物理、赛道判定与录像。渲染卡顿保留待执行时间，暂停和页面隐藏冻结模拟；重新开始清空输入游标和录像。7 秒倒计时不消耗指法。KSV v12 包含倒计时，最多记录 10 分钟指法及其倒计时。

运行状态为 `pending`、`finished`、`unfinished`、`cancelled`。只有 `finished` 获得成绩和排名；按地图、圈数、速度、模式分别排名，用时升序、上传时间和 ID 作为同成绩次序。文件执行完未过终点为 `unfinished`，仍保存过程录像。主动退出为 `cancelled`。AI 不调用普通成绩、个人最佳或奖励结算，不受普通榜前十录像清理影响。

选车复用单人游戏原版车库的卡片、车型分类、搜索和 3D 预览，列出完整可用目录（含未拥有的国服和台服车辆），不受账号背包限制。仅展示选车功能，使用独立原厂装备草稿；确定或取消均不改写玩家原车库。纸箱车仍禁止使用。KSV 保留原有 16 位编码，在资源加载与服务端校验时按无符号车辆编号识别台服车型。

## HTTP API

所有接口使用现有 Bearer 登录会话，账号身份由服务端读取。

| 接口 | 请求及行为 |
| --- | --- |
| `POST /api/ai-runs` | multipart：`requestId`、`file`（JSON）、`selection`（JSON：trackId/kartId/laps/speed/booster，兼容旧客户端省略圈数、速度、模式时采用文件设置）。同账号同 requestId 同文件同选择重试返回原记录，不同文件或选择返回 409。不同 requestId 总是保留独立记录。 |
| `GET /api/ai-runs` | `trackId`、`laps`、`speed`、`booster`（0 个人 / 1 组队）、`mine=true`、`status`（pending/finished/unfinished/cancelled）、`page`；每页 10 条，返回 rows/total/page/pageSize。 |
| `POST /api/ai-runs/{id}/result` | multipart：`result` JSON（status/elapsedMs/runMs/runtimeVersion）、`replay` KSV。只能完成自己的 pending；相同结果重试返回原记录，冲突返回 409。取消时可无录像。 |
| `GET /api/ai-runs/{id}/source` | 原始 JSON 字节，下载附件。 |
| `GET /api/ai-runs/{id}/replay` | 生成的 KSV 字节，下载附件；尚无录像返回 404。 |
| `DELETE /api/ai-runs/{id}` | 删除自己的记录及文件，越权和不存在均返回 404。 |

结果 runMs 必须为 16 的倍数且不超过指法时长。完赛 elapsedMs 等于 runMs；未完成必须消耗完整指法、elapsedMs 为 0。KSV 校验包括有界解压、校验和、v12 单车结构、地图、车型、速度、起跑槽位、成绩及时间轴。运行版本为 p3553、AI 规则版本及构建源码/资源清单哈希。服务端不重新模拟物理，AI 榜成绩属于客户端提交结果。

数据库迁移 27 创建独立 `ai_runs`。原始文件、配置、账号、状态、版本及 KSV 在同一记录保存。没有录像数量裁剪。上线需要同时更新客户端和 kart-data。迁移 25、26 留给已在线上使用的公告与聊天功能；迁移器按已执行版本集合运行，允许 GitHub 源码暂时保留这两个版本号。

反向代理须允许 8 MiB 文件加 multipart 请求头：在 `/api/ai-runs` 和 `/api/ai-runs/` 路径设置 `client_max_body_size 9m`，仍由接口校验 8 MiB 文件上限。构建生产客户端时使用 `VITE_MULTIPLAYER_SAME_ORIGIN=1 npm run build`。

保存失败时，浏览器 IndexedDB 按后端与登录账号保留结果（禁用时使用页面内存），AI 榜提供重试保存和本地下载。刷新后打开 AI 榜仍能重试。服务端 pending 没有本地结果时可通过“重新跑图”继续。

## 验证

`go test ./internal/data/airuns` 验证文件及 KSV 格式。设置 `KART_TEST_MYSQL_DSN` 后执行 `go test ./internal/data/api -run '^TestAIRun'`，使用隔离测试数据库验证鉴权、幂等、筛选、排名、保存和全部录像保留。

客户端运行 `node --import ./src/physics/node-raw-test-hook.mjs --import tsx --test src/timeattack/ai-race.test.ts src/timeattack/ai-run-selection.test.ts src/timeattack/replay-file.test.ts`。可用 `AI_INPUT_FIXTURE` 指向用户附件，检查全部 5,770 帧和 2,666 个事件。覆盖 30/60/144 Hz、卡顿、同帧脉冲、人工输入隔离、暂停/恢复、重置、未完成及取消、十分钟录制边界。

真实游戏联调脚本为 `client/tools/test-ai-runs-browser.mjs`：在隔离数据服务与构建预览（默认 8781）上运行，`PLAYWRIGHT_MODULE` 指向 Playwright 模块、`AI_INPUT_FIXTURE` 指向附件。验证原版准备界面、F5 上传、地图榜切换、原厂车辆限制和免费开始；验证不同帧调度的 KSV 逐字节一致、保存失败的 IndexedDB 恢复、待生成重跑、重启/退出、跨账号下载、查看跑法和与 AI 对战。截图、实际 KSV 与结果写入 `output/ai-runs/`。该脚本会在测试服务创建账号和上传记录。

既有差分测试依赖缺失的 `recovered/formatted/index.js`，无法作为本工作区验收项；不伪造该文件或修改生成代码。使用已接入的 TypeScript 模块。
