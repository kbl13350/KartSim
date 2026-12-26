<div align="center">

# KartSim

**[English](#english) · [中文](#中文) · [한국어](#한국어)**

<a href="https://t.me/+lWZjfJ3tg6MyNTBl"><img alt="Telegram group" src="https://img.shields.io/badge/Telegram-Join%20the%20group-26A5E4?style=for-the-badge&logo=telegram&logoColor=white"></a>

### 💬 TG 交流群 · Telegram group · 텔레그램 커뮤니티<br>👉 <https://t.me/+lWZjfJ3tg6MyNTBl> 👈

</div>

> [!IMPORTANT]
> **Join our Telegram group:** <https://t.me/+lWZjfJ3tg6MyNTBl>. Ask questions, report bugs, share ideas and follow updates.<br>
> **加入 TG 交流群：** <https://t.me/+lWZjfJ3tg6MyNTBl>，提问、反馈问题、交流想法、获取更新。<br>
> **텔레그램 커뮤니티 참여:** <https://t.me/+lWZjfJ3tg6MyNTBl>. 질문, 버그 제보, 아이디어 공유, 업데이트 소식을 확인하세요.

---

## English

KartSim is a browser kart racing game. It is a rebuild of a web kart racing release (front end v39.11, resource version p3553). The repository has two parts. **`client/`** is a TypeScript client split into modules by feature. **`server-go/`** is a Go backend with accounts, an in-game economy, multiplayer rooms and races, and an admin console. The game's original resources are in `mirror/`.

Implemented: registration and login; levels and three currencies; shop and inventory; garage; multiplayer lobby, rooms and races, including the grip, ghost, blocking, giant, RP, LTE and item modes; time attack; My Room; clubs; license tests; treasure draws; quests; reward box; chat; and the admin console.

### Yaozhu City update

- Four Panda tracks and three Tomb tracks join the catalog. The picker lists 803 tracks after grouping duplicates, including 267 for item races. Server visibility settings still apply.
- The garage adds nine XUN karts, including Lava and Golden Reindeer. Four new riders join the cast.
- Open **Single Player → Story Mode → The Hidden City of Tomorrow** for 20 missions. Signed-in players keep progress and first clears across all 53 chapters and 851 missions. Offline practice stays on the device.
- The [season guide](server-go/SEASON.md) covers tier matchmaking, RP races, competitive time attack, Kart Pass 61, BINGO2, trade-ins, gifts and the original client event calendar. Open **Start → Quick entry → Language** to switch languages in game.
- Open **Notifications** on the taskbar to read the update again.

### What is open source

| Directory | What it is |
| --- | --- |
| [`client/`](client/README.md) | **Front-end source.** TypeScript + Vite browser client, split by feature: driving, physics, world, vehicles, UI, time attack, multiplayer, shop, My Room, club and so on. It also holds tests and the tools that export game data for the server. |
| [`server-go/`](server-go/README.md) | **Back-end source.** `kart-data` handles accounts, economy, profiles, history, the admin console and server lists, and is the only process that talks to MySQL and Redis. `kart-game` runs rooms and races, with players connected over WebSocket or WebRTC. `kart-migrate-sqlite` moves old SQLite data. Also here: the admin console source (`admin-ui/`, Vue 3 + Element Plus), tests, and Docker deployment files. |
| `mirror/` | **Resources.** The original release's static files plus the 1,956 game containers of resource version p3553 (`mirror/p3553`, about 4.48 GiB, stored with Git LFS). The client serves this directory as its static resource folder. Copyright in these resources belongs to their original owners. |
| [`kart-client/`](kart-client/README.md) | **Native client (Unity).** macOS, Windows, iOS and Android, on the same server and accounts as the web client. The desktop version follows the web interface, phones have touch controls. It connects to `https://kartweb.app`; game resources are not in git and have to be exported. |
| [`kart-train/`](kart-train/README.md) | **AI training panel (Python + Torch).** One-click training on 195 tracks, replays with key display, an offline AI driving page, KSV tools. It builds from this repository's `client/`, so the trainer and the game run one physics. It runs on your own computer only and is not part of an online deployment; a locally run game opens it from the home page's quick entry “AI 训练室” (AI Training Room). |
| [`FINGERING_STANDARD.md`](FINGERING_STANDARD.md) | **The key-input file standard** (`kart-ai-live-trajectory-v1`, 指法). One file format for the in-game AI leaderboard and `kart-train`. |
| [`server/`](server/README.md) | The earlier Java (Spring Boot) server, kept for reference only. It was written from the protocol the browser exposes; it is not decompiled. |
| Root scripts and docs | `run-full-local.sh`, `run-lan.sh`, `run-local.sh`, the end-to-end checks `server-smoke.mjs` and `server-special-smoke.mjs`, the resource downloader `download_resources.py`, and the protocol notes [`SERVER_PROTOCOL.md`](SERVER_PROTOCOL.md). |

#### Directory guide

```text
KartSim/
├── client/                  Front-end source (TypeScript + Vite)
│   ├── src/                 Game modules by feature (driving, physics, world, multiplayer, shop, myroom, club, ui …)
│   │   └── generated/       Compatibility modules generated from the original release bundle (being replaced step by step)
│   ├── tests/               Client tests
│   └── tools/               Build helpers and data export tools (economy, career, item race, license, lottery, club …)
├── server-go/               Back-end source (Go)
│   ├── cmd/                 kart-data, kart-game, kart-node, kart-migrate-sqlite
│   ├── internal/data/       Data service: accounts, economy, store, admin API …
│   ├── internal/game/       Game node: lobby, rooms, races, item race, WebSocket/WebRTC …
│   ├── internal/shared/     Contract and helpers shared by both services
│   ├── admin-ui/            Admin console source (Vue 3 + Element Plus)
│   ├── plugins/             Compiled anti-cheat plugin (anticheat.wasm)
│   ├── test/                Smoke tests, cluster tests, item race bots
│   └── scripts/             MySQL init scripts, dev dependencies (Docker Compose)
├── mirror/                  Resources (original release files + p3553 game containers, Git LFS)
├── kart-train/              AI training panel (Python + Torch), builds from client/, local use only
├── kart-client/             Native client (Unity) for macOS, Windows, iOS and Android
├── kart-native/             The same physics in C++: an optional faster engine for kart-train, and the driving of kart-client
├── server/                  Legacy Java server (reference only)
├── run-full-local.sh        Build and start data service + game node(s) + client locally
├── run-lan.sh               Same, served over HTTPS to other devices on the LAN
├── run-local.sh             Serve the original release mirror as is
├── SERVER_PROTOCOL.md       Original client protocol and the local extensions
└── FINGERING_STANDARD.md    The key-input file shared by the AI leaderboard and kart-train
```

### What is not open source

| Not published | What it is |
| --- | --- |
| `recovered/` | Readable code reconstructed from the original release bundle: formatted code, heuristic de-obfuscation output, analysis notes, a symbol index, and about 11,000 XML/BML configuration files decoded from the resource packs. |
| `apk_analysis/` | Unpacked and decompiled Android APK of the original game: decompiler output, IL2CPP metadata, and exported textures, icons and models. |
| `mirror/assets/*.decompiled/` | Decompiled output of the original audio decoder WebAssembly (`.wat`, wasm2c C code). The original `.wasm` itself stays in `mirror/`. |
| Anti-cheat plugin source | The detection rules of the game node's anti-cheat. Only the compiled plugin `server-go/plugins/anticheat.wasm` is published. The host side is open: plugin loading, the kick flow, the records and the plugin interface. See [`server-go/ANTICHEAT.md`](server-go/ANTICHEAT.md). |

These stay in the maintainers' local copies only. They are listed in `.gitignore` and are no longer uploaded.

#### Why they are not open source

1. **Copyright.** They are decompiled or reconstructed from someone else's software. They belong to the original rights holders, so we do not publish them as our source code.
2. **Not needed to build or run.** The client builds from `client/` and `mirror/`, and the server builds from `server-go/`. These directories were only research material used while rebuilding the game.
3. **Size and noise.** About 17,000 files and roughly 400 MB of intermediate analysis output. Leaving them out keeps the repository focused on code that can be maintained.
4. **Anti-cheat.** Publishing the detection rules would show cheat authors exactly how far they can go without being caught. That is why only the compiled plugin is published. A compiled plugin can still be analysed, so this raises the bar rather than guaranteeing secrecy.

What this means in practice:

- `client/src/generated/` still contains compatibility modules generated from the original release bundle. They are needed at runtime and are being replaced by hand-written modules. Regenerating them (`npm run generate`) needs the unpublished `recovered/`.
- Some client tests compare behaviour with the original release, and some data export tools read `recovered/`. Those only run in the maintainers' local copies. `npm run typecheck`, `npm run build` and the Go tests do not need it.

### One-click start with Docker

Requirements: Git LFS and Docker (Docker Desktop on macOS and Windows; Docker Engine with the compose plugin on Linux). Three images are built: `kartsim-client` (the web client behind Nginx), `kartsim-data` (data service, global lobby and admin console) and `kartsim-node` (game node). MySQL and Redis use their official images.

```sh
git lfs install && git lfs pull     # game resources in mirror/p3553 (about 3.5 GB)
./docker-start.sh                   # Windows: double-click docker-start.cmd
./docker-start.sh --pull            # or skip the build: use the prebuilt images on Docker Hub
```

The first run writes `.env` with random passwords and secrets, builds the images, starts everything, registers the admin account and prints its password. Open <http://localhost:8780/>: that is the official site, the game itself is at <http://localhost:8780/play/>. Other devices on the LAN use `https://<LAN IP>:8443/`, which has a self-signed certificate; you can put your own `cert.pem`/`key.pem` in `docker-data/tls/`. The admin console is at <http://localhost:8780/multiplayer/admin>. Ports, the admin name, the registration mode and the economy settings are in `.env`. Stop with `./docker-stop.sh` (`docker-stop.cmd`); the data stays in a Docker volume. The prebuilt images are [`kbl13350/kartsim-client`](https://hub.docker.com/r/kbl13350/kartsim-client), [`kbl13350/kartsim-data`](https://hub.docker.com/r/kbl13350/kartsim-data) and [`kbl13350/kartsim-node`](https://hub.docker.com/r/kbl13350/kartsim-node) (amd64 and arm64). A game node on another machine needs only `docker run kbl13350/kartsim-node` with the data service address and its key: see "用 Docker 运行" in [`server-go/NODE.md`](server-go/NODE.md).

### Quick start

Requirements: Git LFS, Node.js 22+, Go 1.26+, MySQL 8.4 and Redis 7.

```sh
git lfs install
git lfs pull                                              # game resources in mirror/p3553
mysql -h127.0.0.1 -P3306 -uroot -p < server-go/scripts/init-mysql.sql
# or: docker compose -f server-go/scripts/dev-deps.compose.yml up -d
./run-full-local.sh                                       # KART_GAME_NODES=2 starts two game nodes
```

Open the client at <http://127.0.0.1:8780/> (the script prints the exact address). The admin console is at <http://127.0.0.1:8787/multiplayer/admin>. Admins are set with `KART_ADMIN_USERNAMES`, for example `KART_ADMIN_USERNAMES=alice ./run-full-local.sh`.

- `./run-lan.sh` lets other devices on the LAN play over HTTPS.
- `./run-local.sh` serves the untouched original release at <http://127.0.0.1:8765/>.
- For a server-only deployment behind your own Nginx, use `server-go/docker-compose.yml`.
- To run game nodes on other machines (Linux or Windows), use `kart-node`, which sizes the player limit from the hardware: [`server-go/NODE.md`](server-go/NODE.md). Players share one lobby on the data service, and each race goes to the node with the lowest latency for its room: [`server-go/GLOBAL_LOBBY.md`](server-go/GLOBAL_LOBBY.md).
- Map Workshop: build your own track from the pieces and textures of every official track at <http://127.0.0.1:8780/editor.html> (or 地图工坊 on the home screen). A wizard picks a theme and a track shape, then you place buildings, trees, lights and more from a SimCity-style asset bar with a preview of every asset; add item boxes, test-drive it in time attack and publish it. Everyone can play published maps under Single Player → 地图工坊, and pick them in multiplayer speed rooms (item rooms too when the map has item boxes). Maps export as one `.kartmap` file: [`server-go/MAPS.md`](server-go/MAPS.md).
- More detail:
  - Environment variables, APIs, deployment and tests: [`server-go/README.md`](server-go/README.md)
  - Client development: [`client/README.md`](client/README.md)
  - Protocol: [`SERVER_PROTOCOL.md`](SERVER_PROTOCOL.md)

### Community

Telegram group: **<https://t.me/+lWZjfJ3tg6MyNTBl>**

---

## 中文

KartSim 是一款可以在浏览器里玩的卡丁车竞速游戏，是对一款网页版卡丁车发行版（前端 v39.11，资源版本 p3553）的重建，分为两部分：

- **`client/`**：按业务拆分模块的 TypeScript 客户端。
- **`server-go/`**：Go 后端，包含账号、经济系统、联机房间与比赛、管理后台。

游戏原有的资源放在 `mirror/`。

已实现的功能：

- 注册登录、等级与三种货币、商店与库存、车库。
- 联机大厅、房间与比赛，包括抓地、幽灵、挡人、巨人、RP、LTE、道具赛等模式。
- 计时赛、小屋、俱乐部、驾照考试、寻宝抽奖、任务、奖励箱、聊天。
- 管理后台。

### 本次更新 · 耀竹城

- 新增 4 张熊猫地图和 3 张墓地地图。合并重复地图后，选图目录共 803 张，其中 267 张支持道具赛。实际显示仍受服务器的地图可见性设置影响。
- 新增 9 辆迅系列赛车，包括熔岩、耀竹飞车和黄金驯鹿。威、筱、美宝、跑宝 4 位车手加入。
- 从 **单人游戏 → 故事模式 → 未知的尖端城市** 进入新章节，共 20 关。登录后，53 章共 851 关的进度和首通奖励按账号保存。离线练习只保存在本机。
- 在大厅参加个人等级赛、RP 竞速和道具赛、竞争排位赛、BINGO2、兑换与合成。第 61 期通行证于北京时间 2026 年 12 月 31 日 06:00 开放。详见[赛季玩法、日期与规则](server-go/SEASON.md)。
- 大厅沿用网页版的快速进入、轮播和三列活动区。多人游戏和等级赛共用竞速赛、道具赛、ETC 三个页签。大厅右上角和左下角 **全部菜单 → 快速进入 → 语言** 都能切换语言。
- 登录后点击任务栏的 **迷你提示窗**，可以再次查看更新。

### 开源了什么

| 目录 | 内容 |
| --- | --- |
| [`client/`](client/README.md) | **前端源码**。TypeScript + Vite 浏览器客户端，按驾驶、物理、世界、车辆、界面、计时赛、联机、商店、小屋、俱乐部等业务拆分；还包含测试，以及给服务端导出游戏数据的工具。 |
| [`server-go/`](server-go/README.md) | **后端源码**，包含：<br>• 数据服务 `kart-data`：账号、经济、档案、历史、管理后台、游戏服列表，是唯一访问 MySQL 与 Redis 的进程。<br>• 游戏节点 `kart-game`：房间与比赛，玩家经 WebSocket / WebRTC 连接。<br>• 旧数据迁移工具 `kart-migrate-sqlite`。<br>• 管理后台源码 `admin-ui/`（Vue 3 + Element Plus）、测试与 Docker 部署文件。 |
| `mirror/` | **资源**。原版发行文件，以及 p3553 资源版本的 1956 个游戏容器（`mirror/p3553`，约 4.48 GiB，用 Git LFS 存储）。客户端把它作为静态资源目录。资源版权归原权利人所有。 |
| [`kart-client/`](kart-client/README.md) | **原生客户端（Unity）**。macOS、Windows、iOS、Android，和网页版用同一个服务端和账号。电脑版界面照网页版做，手机版是触屏操作。固定连接 `https://kartweb.app`；游戏资源不在 git 里，要自己导出。 |
| [`kart-train/`](kart-train/README.md) | **AI 训练面板（Python + Torch）**。195 张图的一键训练、带按键显示的回放、离线 AI 驾驶页面、KSV 工具。它从本仓库的 `client/` 构建，训练端和游戏用的是同一份物理。只在自己的电脑上运行，线上不部署；本地运行的游戏可以从首页“快速进入”的“AI 训练室”打开它。 |
| [`FINGERING_STANDARD.md`](FINGERING_STANDARD.md) | **指法标准**（`kart-ai-live-trajectory-v1`）。游戏 AI 榜和 `kart-train` 共用的一种指法文件。 |
| [`server/`](server/README.md) | 早期的 Java（Spring Boot）服务端，仅作参考。它依据浏览器可见的协议编写，不是反编译结果。 |
| 根目录脚本与文档 | `run-full-local.sh`、`run-lan.sh`、`run-local.sh`，端到端检查 `server-smoke.mjs`、`server-special-smoke.mjs`，资源下载脚本 `download_resources.py`，协议说明 [`SERVER_PROTOCOL.md`](SERVER_PROTOCOL.md)。 |

#### 目录介绍

```text
KartSim/
├── client/                  前端源码（TypeScript + Vite）
│   ├── src/                 按业务划分的游戏模块（driving、physics、world、multiplayer、shop、myroom、club、ui …）
│   │   └── generated/       由原版发行包生成的兼容模块（正在逐步替换）
│   ├── tests/               客户端测试
│   └── tools/               构建辅助与数据导出工具（经济、生涯、道具赛、驾照、抽奖、俱乐部 …）
├── server-go/               后端源码（Go）
│   ├── cmd/                 kart-data、kart-game、kart-node、kart-migrate-sqlite
│   ├── internal/data/       数据服务：账号、经济、存储、管理接口 …
│   ├── internal/game/       游戏节点：大厅、房间、比赛、道具赛、WebSocket/WebRTC …
│   ├── internal/shared/     两个服务共用的协议约定与工具
│   ├── admin-ui/            管理后台源码（Vue 3 + Element Plus）
│   ├── plugins/             编译好的反作弊插件（anticheat.wasm）
│   ├── test/                冒烟测试、集群测试、道具赛机器人
│   └── scripts/             MySQL 初始化脚本、开发依赖（Docker Compose）
├── mirror/                  资源（原版发行文件 + p3553 游戏容器，Git LFS）
├── kart-train/              AI 训练面板（Python + Torch），从 client/ 构建，仅本地使用
├── kart-client/             原生客户端（Unity）：macOS、Windows、iOS、Android
├── kart-native/             同一套物理的 C++ 实现：kart-train 训练时可选的更快引擎，也是 kart-client 的驾驶物理
├── server/                  早期 Java 服务端（仅作参考）
├── run-full-local.sh        本机构建并启动数据服务 + 游戏节点 + 客户端
├── run-lan.sh               同上，并以 HTTPS 提供给局域网设备
├── run-local.sh             原样运行原版发行镜像
├── SERVER_PROTOCOL.md       原版客户端协议与本地扩展
└── FINGERING_STANDARD.md    指法标准：AI 榜和 kart-train 共用的指法文件
```

### 没有开源什么

| 未公开 | 内容 |
| --- | --- |
| `recovered/` | 从原版发行包还原的可读代码：排版代码、启发式反混淆输出、分析笔记、符号索引，以及从资源包解码出的约 1.1 万个 XML/BML 配置。 |
| `apk_analysis/` | 原版安卓 APK 的解包与反编译结果：反编译输出、IL2CPP 元数据，以及导出的贴图、图标、模型。 |
| `mirror/assets/*.decompiled/` | 原版音频解码 WebAssembly 的反编译结果（`.wat`、wasm2c 生成的 C 代码）。原始 `.wasm` 仍在 `mirror/` 中。 |
| 反作弊插件源码 | 游戏节点反作弊的检测规则。只公开编译好的插件 `server-go/plugins/anticheat.wasm`。宿主侧是公开的：插件加载、踢出流程、记录格式、插件接口，见 [`server-go/ANTICHEAT.md`](server-go/ANTICHEAT.md)。 |

这些内容只保留在维护者本地，已写入 `.gitignore`，之后不再上传。

#### 为什么不开源

1. **版权**：它们是对他人软件的反编译或还原，权利属于原权利人，我们不把它们当作自己的源码发布。
2. **构建和运行都不需要**：客户端由 `client/` 和 `mirror/` 构建，服务端由 `server-go/` 构建。这些目录只是重建游戏过程中的研究材料。
3. **体积与噪音**：约 1.7 万个文件、约 400 MB 的分析中间产物。去掉它们，仓库只保留可以维护的代码。
4. **反作弊**：公开检测规则，等于告诉外挂作者怎样刚好不被发现，所以只发布编译后的插件。编译产物仍然可以被分析，这样做只是提高门槛，不能保证规则绝对保密。

具体影响：

- `client/src/generated/` 仍有由原版发行包生成的兼容模块。运行时需要它们，正在逐步替换为手写模块。重新生成（`npm run generate`）需要未公开的 `recovered/`。
- 部分客户端测试要和原版逐项对照行为，部分数据导出工具会读取 `recovered/`，它们只能在维护者本地运行。`npm run typecheck`、`npm run build` 和 Go 测试不依赖它。

### Docker 一键启动

需要 Git LFS 和 Docker（macOS、Windows 用 Docker Desktop；Linux 用 Docker Engine 加 compose 插件）。会构建三个镜像：`kartsim-client`（网页客户端，Nginx 提供）、`kartsim-data`（数据服务，含全局大厅与管理后台）、`kartsim-node`（游戏节点）。MySQL 与 Redis 用官方镜像。

```sh
git lfs install && git lfs pull     # 拉取 mirror/p3553 游戏资源（约 3.5 GB）
./docker-start.sh                   # Windows：双击 docker-start.cmd
./docker-start.sh --pull            # 或者不在本机构建，直接用 Docker Hub 上的镜像
```

第一次运行会生成 `.env`（随机密码与密钥）、构建镜像并启动全部服务，自动注册管理员并打印密码。本机打开 <http://localhost:8780/>，这是官网，游戏在 <http://localhost:8780/play/>；局域网的其他设备打开 `https://<局域网 IP>:8443/`（自签名证书；也可以把自己的 `cert.pem`、`key.pem` 放进 `docker-data/tls/`）。管理后台：<http://localhost:8780/multiplayer/admin>。端口、管理员、注册方式、经济设置都在 `.env` 里。停止用 `./docker-stop.sh`（`docker-stop.cmd`），数据保留在 Docker 卷里。Docker Hub 上的镜像：[`kbl13350/kartsim-client`](https://hub.docker.com/r/kbl13350/kartsim-client)、[`kbl13350/kartsim-data`](https://hub.docker.com/r/kbl13350/kartsim-data)、[`kbl13350/kartsim-node`](https://hub.docker.com/r/kbl13350/kartsim-node)（amd64 与 arm64）。在其他机器上加游戏节点只要 `docker run kbl13350/kartsim-node` 并填数据服务地址与密钥，见 [`server-go/NODE.md`](server-go/NODE.md)“用 Docker 运行”。

### 快速开始

需要 Git LFS、Node.js 22+、Go 1.26+、MySQL 8.4 和 Redis 7。

```sh
git lfs install
git lfs pull                                              # 拉取 mirror/p3553 游戏资源
mysql -h127.0.0.1 -P3306 -uroot -p < server-go/scripts/init-mysql.sql
# 或者：docker compose -f server-go/scripts/dev-deps.compose.yml up -d
./run-full-local.sh                                       # KART_GAME_NODES=2 可同时启动两个游戏节点
```

客户端地址是 <http://127.0.0.1:8780/>（以脚本打印的为准），管理后台是 <http://127.0.0.1:8787/multiplayer/admin>。管理员用 `KART_ADMIN_USERNAMES` 指定，例如 `KART_ADMIN_USERNAMES=alice ./run-full-local.sh`。

- `./run-lan.sh`：让局域网设备通过 HTTPS 访问。
- `./run-local.sh`：在 <http://127.0.0.1:8765/> 原样运行原版发行镜像。
- 只部署服务端、前面用自己的 Nginx：使用 `server-go/docker-compose.yml`。
- 在其他机器（Linux 或 Windows）上加游戏节点：使用按硬件自动设置人数的 `kart-node`，见 [`server-go/NODE.md`](server-go/NODE.md)。所有玩家共用数据服务上的一个大厅，每局比赛自动去对全房间延迟最低的节点，见 [`server-go/GLOBAL_LOBBY.md`](server-go/GLOBAL_LOBBY.md)。
- 地图工坊：在 <http://127.0.0.1:8780/editor.html>（或首页“快速进入”的地图工坊）用所有官方赛道的物件和贴图拼自己的地图：向导里选主题和赛道形状，再像模拟城市一样从分类素材栏（每样素材都有预览）挑建筑、树木、路灯等点击摆放，放道具箱，在计时赛里试跑；发布后所有人都能在“单人游戏 → 地图工坊”里玩，多人竞速房（有道具箱时还有道具房）也能选。地图可以导出成一个 `.kartmap` 文件分享，见 [`server-go/MAPS.md`](server-go/MAPS.md)。
- 详细说明：
  - 环境变量、接口、部署与测试：[`server-go/README.md`](server-go/README.md)
  - 客户端开发：[`client/README.md`](client/README.md)
  - 协议：[`SERVER_PROTOCOL.md`](SERVER_PROTOCOL.md)

### 交流群

TG 交流群：**<https://t.me/+lWZjfJ3tg6MyNTBl>**

---

## 한국어

KartSim은 브라우저에서 즐기는 카트 레이싱 게임입니다. 웹 카트 레이싱 배포판(프런트엔드 v39.11, 리소스 버전 p3553)을 재구축한 프로젝트이며, 두 부분으로 나뉩니다.

- **`client/`**: 기능별 모듈로 나눈 TypeScript 클라이언트
- **`server-go/`**: 계정, 게임 내 경제, 멀티플레이 방과 레이스, 관리자 콘솔을 갖춘 Go 백엔드

게임 원본 리소스는 `mirror/`에 있습니다.

구현된 기능:

- 회원가입과 로그인, 레벨과 세 가지 재화, 상점과 인벤토리, 차고
- 멀티플레이 로비, 방과 레이스(그립, 고스트, 블로킹, 자이언트, RP, LTE, 아이템전 등 모드 포함)
- 타임어택, 마이룸, 클럽, 라이선스 시험, 보물찾기 뽑기, 퀘스트, 보상함, 채팅
- 관리자 콘솔

### 야오주성 업데이트

- 판다 트랙 4개와 공동묘지 트랙 3개가 추가되었습니다. 중복 트랙을 합치면 총 803개이며 이 중 267개에서 아이템전을 즐길 수 있습니다. 서버의 트랙 공개 설정이 적용됩니다.
- XUN 카트 9대와 신규 라이더 4명이 추가되었습니다.
- **싱글 플레이 → 시나리오 → 미지의 첨단 도시**에서 미션 20개에 도전하세요. 로그인 시 53개 챕터, 851개 미션의 진행 상황과 최초 클리어 보상이 계정에 저장됩니다. 오프라인 연습 기록은 기기에만 저장됩니다.
- 개인 등급전, RP 스피드전과 아이템전, 경쟁 랭킹전, 카트 패스 61, BINGO2, 교환소 및 선물 기능은 [시즌 안내](server-go/SEASON.md)를 참고하세요. 게임 내 언어 설정은 왼쪽 아래 전체 메뉴에서 열 수 있습니다.
- 로그인 후 작업 표시줄의 **알림**에서 업데이트 내용을 다시 볼 수 있습니다.

### 공개된 것

| 디렉터리 | 내용 |
| --- | --- |
| [`client/`](client/README.md) | **프런트엔드 소스.** TypeScript + Vite 브라우저 클라이언트입니다. 주행, 물리, 월드, 차량, UI, 타임어택, 멀티플레이, 상점, 마이룸, 클럽 등 기능별로 나뉘어 있습니다. 테스트와 서버용 게임 데이터 내보내기 도구도 들어 있습니다. |
| [`server-go/`](server-go/README.md) | **백엔드 소스.** 구성:<br>• `kart-data`: 계정, 경제, 프로필, 기록, 관리자 콘솔, 서버 목록 담당. MySQL과 Redis에 접근하는 유일한 프로세스입니다.<br>• `kart-game`: 방과 레이스 담당. 플레이어는 WebSocket/WebRTC로 접속합니다.<br>• `kart-migrate-sqlite`: 이전 SQLite 데이터 이전 도구<br>• 관리자 콘솔 소스 `admin-ui/`(Vue 3 + Element Plus), 테스트, Docker 배포 파일 |
| `mirror/` | **리소스.** 원본 배포판의 정적 파일과 리소스 버전 p3553의 게임 컨테이너 1,956개입니다(`mirror/p3553`, 약 4.48 GiB, Git LFS로 저장). 클라이언트가 정적 리소스 폴더로 사용합니다. 리소스의 저작권은 원저작권자에게 있습니다. |
| [`kart-client/`](kart-client/README.md) | **네이티브 클라이언트(Unity).** macOS, Windows, iOS, Android용이며 웹 클라이언트와 같은 서버와 계정을 사용합니다. 데스크톱은 웹 화면을 따르고, 휴대폰은 터치로 조작합니다. `https://kartweb.app`에 접속하며, 게임 리소스는 git에 없어 직접 내보내야 합니다. |
| [`kart-train/`](kart-train/README.md) | **AI 학습 패널(Python + Torch).** 195개 트랙 원클릭 학습, 키 입력이 표시되는 리플레이, 오프라인 AI 주행 페이지, KSV 도구. 이 저장소의 `client/`로 빌드하므로 학습 환경과 게임이 같은 물리를 사용합니다. 자신의 컴퓨터에서만 실행하며 온라인에는 배포하지 않습니다. 로컬에서 실행한 게임은 홈 화면 빠른 입장의 ‘AI 훈련실’에서 열 수 있습니다. |
| [`FINGERING_STANDARD.md`](FINGERING_STANDARD.md) | **키 입력 파일 표준**(`kart-ai-live-trajectory-v1`, 指法). 게임 내 AI 랭킹과 `kart-train`이 함께 쓰는 하나의 파일 형식. |
| [`server/`](server/README.md) | 초기 Java(Spring Boot) 서버로, 참고용으로만 남겨 두었습니다. 브라우저에서 보이는 프로토콜을 바탕으로 작성했으며 디컴파일 결과물이 아닙니다. |
| 루트 스크립트와 문서 | `run-full-local.sh`, `run-lan.sh`, `run-local.sh`, 종단 간 점검 `server-smoke.mjs`·`server-special-smoke.mjs`, 리소스 다운로드 스크립트 `download_resources.py`, 프로토콜 설명 [`SERVER_PROTOCOL.md`](SERVER_PROTOCOL.md). |

#### 디렉터리 안내

```text
KartSim/
├── client/                  프런트엔드 소스(TypeScript + Vite)
│   ├── src/                 기능별 게임 모듈(driving, physics, world, multiplayer, shop, myroom, club, ui …)
│   │   └── generated/       원본 배포 번들에서 생성한 호환 모듈(단계적으로 교체 중)
│   ├── tests/               클라이언트 테스트
│   └── tools/               빌드 보조 및 데이터 내보내기 도구(경제, 커리어, 아이템전, 라이선스, 뽑기, 클럽 …)
├── server-go/               백엔드 소스(Go)
│   ├── cmd/                 kart-data, kart-game, kart-node, kart-migrate-sqlite
│   ├── internal/data/       데이터 서비스: 계정, 경제, 저장소, 관리자 API …
│   ├── internal/game/       게임 노드: 로비, 방, 레이스, 아이템전, WebSocket/WebRTC …
│   ├── internal/shared/     두 서비스가 함께 쓰는 프로토콜 규약과 유틸리티
│   ├── admin-ui/            관리자 콘솔 소스(Vue 3 + Element Plus)
│   ├── plugins/             컴파일된 안티치트 플러그인(anticheat.wasm)
│   ├── test/                스모크 테스트, 클러스터 테스트, 아이템전 봇
│   └── scripts/             MySQL 초기화 스크립트, 개발용 의존 서비스(Docker Compose)
├── mirror/                  리소스(원본 배포 파일 + p3553 게임 컨테이너, Git LFS)
├── kart-train/              AI 학습 패널(Python + Torch), client/로 빌드, 로컬 전용
├── kart-client/             네이티브 클라이언트(Unity): macOS, Windows, iOS, Android
├── kart-native/             같은 물리의 C++ 구현: kart-train 학습에서 선택할 수 있는 더 빠른 엔진이자 kart-client의 주행 물리
├── server/                  초기 Java 서버(참고용)
├── run-full-local.sh        데이터 서비스 + 게임 노드 + 클라이언트를 로컬에서 빌드·실행
├── run-lan.sh               위와 같으며, 같은 LAN의 다른 기기에 HTTPS로 제공
├── run-local.sh             원본 배포 미러를 그대로 실행
├── SERVER_PROTOCOL.md       원본 클라이언트 프로토콜과 로컬 확장 설명
└── FINGERING_STANDARD.md    AI 랭킹과 kart-train이 함께 쓰는 키 입력 파일 표준
```

### 공개하지 않은 것

| 비공개 | 내용 |
| --- | --- |
| `recovered/` | 원본 배포 번들에서 복원한 읽기용 코드입니다. 정리된 코드, 휴리스틱 난독화 해제 결과, 분석 노트, 심볼 색인, 리소스 팩에서 디코딩한 XML/BML 설정 파일 약 11,000개가 들어 있습니다. |
| `apk_analysis/` | 원작 안드로이드 APK의 압축 해제·디컴파일 결과입니다. 디컴파일러 출력, IL2CPP 메타데이터, 추출한 텍스처·아이콘·모델이 들어 있습니다. |
| `mirror/assets/*.decompiled/` | 원본 오디오 디코더 WebAssembly의 디컴파일 결과(`.wat`, wasm2c C 코드)입니다. 원본 `.wasm` 파일은 `mirror/`에 그대로 있습니다. |
| 안티치트 플러그인 소스 | 게임 노드 안티치트의 탐지 규칙입니다. 컴파일된 플러그인 `server-go/plugins/anticheat.wasm`만 공개합니다. 호스트 쪽(플러그인 로딩, 강제 퇴장 흐름, 기록 형식, 플러그인 인터페이스)은 공개되어 있습니다. [`server-go/ANTICHEAT.md`](server-go/ANTICHEAT.md)를 참고하세요. |

이 내용들은 관리자의 로컬 사본에만 보관됩니다. `.gitignore`에 등록되어 앞으로 업로드되지 않습니다.

#### 공개하지 않는 이유

1. **저작권.** 다른 사람의 소프트웨어를 디컴파일하거나 복원한 결과물입니다. 권리는 원저작권자에게 있으므로 우리 소스 코드로 공개하지 않습니다.
2. **빌드와 실행에 필요 없음.** 클라이언트는 `client/`와 `mirror/`로, 서버는 `server-go/`로 빌드됩니다. 이 디렉터리들은 게임을 재구축하는 과정에서 쓴 연구 자료일 뿐입니다.
3. **용량과 잡음.** 파일 약 17,000개, 약 400 MB에 이르는 분석 중간 산출물입니다. 이를 빼야 저장소에 유지보수할 수 있는 코드만 남습니다.
4. **안티치트.** 탐지 규칙을 공개하면 치트 제작자에게 어디까지 하면 들키지 않는지 알려 주는 셈입니다. 그래서 컴파일된 플러그인만 공개합니다. 컴파일된 결과물도 분석은 가능하므로, 규칙을 완전히 숨긴다기보다 분석 난도를 높이는 조치입니다.

실제 영향:

- `client/src/generated/`에는 원본 배포 번들에서 생성한 호환 모듈이 아직 남아 있습니다. 실행에 필요하며, 직접 작성한 모듈로 단계적으로 교체하고 있습니다. 다시 생성(`npm run generate`)하려면 비공개 `recovered/`가 필요합니다.
- 일부 클라이언트 테스트는 원본과 동작을 비교하고, 일부 데이터 내보내기 도구는 `recovered/`를 읽습니다. 이것들은 관리자 로컬 사본에서만 실행됩니다. `npm run typecheck`, `npm run build`, Go 테스트에는 필요하지 않습니다.

### Docker 원클릭 실행

필요한 것: Git LFS, Docker(macOS·Windows는 Docker Desktop, Linux는 Docker Engine과 compose 플러그인). 이미지 세 개를 빌드합니다: `kartsim-client`(Nginx가 제공하는 웹 클라이언트), `kartsim-data`(데이터 서비스, 글로벌 로비와 관리자 콘솔 포함), `kartsim-node`(게임 노드). MySQL과 Redis는 공식 이미지를 씁니다.

```sh
git lfs install && git lfs pull     # mirror/p3553 게임 리소스 받기(약 3.5 GB)
./docker-start.sh                   # Windows: docker-start.cmd 더블클릭
./docker-start.sh --pull            # 또는 빌드 없이 Docker Hub의 이미지 사용
```

처음 실행하면 `.env`(무작위 비밀번호와 키)를 만들고, 이미지를 빌드해 모든 서비스를 시작하며, 관리자 계정을 등록하고 비밀번호를 출력합니다. 이 컴퓨터에서는 <http://localhost:8780/>(공식 사이트, 게임은 <http://localhost:8780/play/>), 같은 LAN의 다른 기기에서는 `https://<LAN IP>:8443/`을 엽니다(자체 서명 인증서이며, 직접 가진 `cert.pem`/`key.pem`을 `docker-data/tls/`에 넣어도 됩니다). 관리자 콘솔: <http://localhost:8780/multiplayer/admin>. 포트, 관리자, 가입 방식, 경제 설정은 `.env`에 있습니다. 중지는 `./docker-stop.sh`(`docker-stop.cmd`)이며 데이터는 Docker 볼륨에 남습니다. Docker Hub 이미지: [`kbl13350/kartsim-client`](https://hub.docker.com/r/kbl13350/kartsim-client), [`kbl13350/kartsim-data`](https://hub.docker.com/r/kbl13350/kartsim-data), [`kbl13350/kartsim-node`](https://hub.docker.com/r/kbl13350/kartsim-node)(amd64, arm64). 다른 서버에 게임 노드를 추가할 때는 데이터 서비스 주소와 키만 넣어 `docker run kbl13350/kartsim-node`를 실행하면 됩니다. [`server-go/NODE.md`](server-go/NODE.md)의 "用 Docker 运行"을 보세요.

### 빠른 시작

필요한 것: Git LFS, Node.js 22+, Go 1.26+, MySQL 8.4, Redis 7.

```sh
git lfs install
git lfs pull                                              # mirror/p3553 게임 리소스 받기
mysql -h127.0.0.1 -P3306 -uroot -p < server-go/scripts/init-mysql.sql
# 또는: docker compose -f server-go/scripts/dev-deps.compose.yml up -d
./run-full-local.sh                                       # KART_GAME_NODES=2 이면 게임 노드 2개 실행
```

클라이언트 주소는 <http://127.0.0.1:8780/>(스크립트가 출력하는 주소 기준), 관리자 콘솔은 <http://127.0.0.1:8787/multiplayer/admin>입니다. 관리자는 `KART_ADMIN_USERNAMES`로 지정합니다. 예: `KART_ADMIN_USERNAMES=alice ./run-full-local.sh`.

- `./run-lan.sh`: 같은 LAN의 기기가 HTTPS로 접속할 수 있습니다.
- `./run-local.sh`: 원본 배포 미러를 <http://127.0.0.1:8765/>에서 그대로 실행합니다.
- 서버만 배포하고 앞단에 직접 Nginx를 둘 때: `server-go/docker-compose.yml`을 사용합니다.
- 다른 서버(Linux 또는 Windows)에 게임 노드를 추가하려면 하드웨어에 맞춰 인원을 자동으로 정하는 `kart-node`를 사용합니다: [`server-go/NODE.md`](server-go/NODE.md). 모든 플레이어는 데이터 서비스의 로비 하나를 함께 쓰고, 각 레이스는 방 전체의 지연이 가장 낮은 노드에서 진행됩니다: [`server-go/GLOBAL_LOBBY.md`](server-go/GLOBAL_LOBBY.md).
- 맵 공방: <http://127.0.0.1:8780/editor.html>(또는 홈 화면의 地图工坊)에서 모든 공식 트랙의 오브젝트와 텍스처로 나만의 트랙을 만듭니다. 마법사에서 테마와 트랙 모양을 고르고, 심시티처럼 미리보기가 있는 분류별 에셋 바에서 건물·나무·가로등 등을 골라 배치하고 아이템 박스를 놓아 타임어택에서 시험 주행할 수 있습니다. 공개한 맵은 누구나 싱글 플레이 → 地图工坊에서 플레이하고, 멀티플레이 스피드 방(아이템 박스가 있으면 아이템 방도)에서 고를 수 있습니다. 맵은 `.kartmap` 파일 하나로 내보낼 수 있습니다: [`server-go/MAPS.md`](server-go/MAPS.md).
- 자세한 내용:
  - 환경 변수, API, 배포, 테스트: [`server-go/README.md`](server-go/README.md)
  - 클라이언트 개발: [`client/README.md`](client/README.md)
  - 프로토콜: [`SERVER_PROTOCOL.md`](SERVER_PROTOCOL.md)

### 커뮤니티

텔레그램 그룹: **<https://t.me/+lWZjfJ3tg6MyNTBl>**
