# kart-client

用 Unity 做的原生客户端（macOS、Windows、iOS、Android），和网页版用同一个服务端、同一个账号，能互相联机。
构建基础包、发布签名更新和部署静态文件请看 [四端热更新发布](UPDATES.md)。其他开发计划见 [PLAN.md](PLAN.md)。

- 驾驶使用 `../kart-native/src` 的 C++ 物理。初始版本通过原生插件运行，物理更新通过四端共用的 WebAssembly 模块运行。
- 四端正式构建统一使用 Unity 6000.7.1f1、URP。移动端 C# 更新使用 HybridCLR 10.0.0。
- 电脑版按网页版 1600 × 900 画布等比缩放，手机版使用触屏界面。
- 资源由网页版的加载代码离线转换。导出内容不进 git。

## 第一次运行

从 `kart-client/` 目录执行。需要 Unity 和目标平台模块、Node 22.18 以上、Google Chrome、Python 3.12 以上（带 Pillow、numpy、fonttools 和 cryptography），以及提供游戏资源的 `kart-train`。

1. 关闭 Unity，准备 HybridCLR 和本机的物理插件。下面以 macOS 为例。已有旧版资源时，迁移脚本把原件保存在 `.work/prehot/`，遇到冲突会停下并列出文件。首次导出前也可直接执行。

```bash
python3 tools/migrate_hot_resources.py
python3 tools/hybrid.py
sh native/build.sh mac
```

2. 导出资源。已完整迁移的资源可以复用。约 6 GB 的赛道、车辆、角色、音频等写入 `Content/`，索引、通用图片包和数据表写入 `Game/`。

```bash
python3 tools/content.py && python3 tools/item_content.py && python3 tools/wear.py && python3 tools/driving_content.py && python3 tools/items.py && python3 tools/solo_content.py && python3 tools/brave_course.py && python3 tools/school_content.py && python3 tools/city.py && python3 tools/myroom.py && python3 tools/social.py && python3 tools/season.py && python3 tools/lottery.py && python3 tools/sound_content.py && python3 tools/music.py && python3 tools/item_pictures.py && python3 tools/export.py && python3 tools/room_games.py
```

3. 比赛画面和手机版按键的图片：

```bash
python3 tools/touch_buttons.py && python3 tools/race_dash.py && python3 tools/ui_art.py && python3 tools/race2d.py && python3 tools/race2d.py pack && python3 tools/arena2d.py && python3 tools/school2d.py
```

4. 页面的图片和表。电脑版和手机版都要做：车库、小屋、社交、任务、抽奖和道具房间用的 `garage`、`myroom`、`social`、`season`、`clubs`、`signs`、`item-tracks` 这些文件也由这一步写出。

先从游戏资源里取出要用的图：

```bash
python3 tools/hud.py && python3 tools/lobby.py && python3 tools/solo_pictures.py && python3 tools/garage_cards.py && python3 tools/webui_arena.py art && python3 tools/webui_tamodes.py art && python3 tools/lottery.py films && python3 tools/lottery.py ground ms=30000
```

再用 `tools/webui/capture.mjs` 从一个正在运行的网页版拍下各个页面。这一步没有一条命令能全部做完：大厅以前的页面用 `tools/webui/entry.sh`，快速进入设置、账号信息、资源下载这三个窗口用 `tools/webui/windows.sh`，商城和礼物的窗口用 `tools/webui/shop.sh`，每个脚本开头写着它需要什么；房间的图用 `python3 tools/webui_rooms.py export`。

最后打包（`Unity/DesktopOnly/webui` 只随电脑版发布）：

```bash
python3 tools/webui.py && python3 tools/webui_rooms.py && python3 tools/webui_languages.py
```

5. 从 `GameFont.otf` 和 `Korean.ttf` 生成更新页用的小字体。用 Unity 打开 `Unity/`，运行 `Assets/Scenes/Race.unity`。编辑器直接读取本机的导出目录和 Unity 项目中的美术资源。

```bash
python3 tools/boot_font.py
```

`kart-train` 的资源比仓库旧时，用环境变量 `KART_RESOURCE_ROOT` 指定另一份资源。用 `KARTSIM_CONTENT` 指定其他 `Content/` 目录时，导出、运行和发布应使用相同的值。

开发版可以加 `-dev-files <kart-client 的绝对路径>` 读取本机导出文件。先用 Unity 菜单 `Kart/Build/Update art for active target` 为对应平台生成 `Builds/art/<平台>`。运行 `python3 tests/test_hot_resources.py` 可检查资源迁移和加载入口，Unity 导入后还会解析本机所有 KPK 的元数据。

## 更新剧情速度档位

网页和下载版共用 [剧情关卡解析器](../client/src/story/story-data.ts)。旧关卡优先读 `BaseParam.levelSpec`，0 和 1 对应 S1，2 对应 S2。缺少这个字段时才直接使用 `gameSpeed`。下载版从章节包读取已换算的 `mission.speed`，无需在 Unity 再换算一次。

已有完整资源时，在 `kart-client/` 重新导出章节并刷新目录。发布时需要配套更新 `Content/solo/chapters.kpk` 和 `Game/catalog.json`，以便四端按新摘要加载章节包。

```bash
KART_GAME_CLIENT="$PWD/../client" python3 tools/school_content.py chapters
python3 tools/export.py
```

## 增量导出人物服装和普通宠物

网页和 Unity 共用角色的服装适配表。服装用槽位 18，普通宠物用 21，可与槽位 52 的飞行宠物同时装备。商店试穿时，专属服装可以借用适配角色展示。实际装备保留玩家选定的角色，不匹配时仍穿原装。自带角色的车辆沿用车辆模型。

在 `kart-client/` 中执行。资源镜像需与服务端商品目录对应，包含赛季服装和宠物。若 `kart-train` 的镜像较旧，先把 `KART_RESOURCE_ROOT` 设为含有 `webclone/site/__p3553/resources` 和完整 `webclone/site/p3553/` 的目录。使用仓库的 `mirror/` 时需先取齐 LFS 实体文件，再将它链接到这个 `webclone/site` 路径。

```bash
export KART_GAME_CLIENT="$PWD/../client"
python3 tools/content.py riders &&
python3 tools/wear.py pet &&
python3 tools/export.py &&
python3 tests/wardrobe_packs.py
```

每个适配组合导出坐姿和摩托车／站姿两包。导出器也会为缺少 `roomClips` 的坐姿包补齐房间动作。每只普通宠物一包，包含待机和随车模型。最后一项检查服务端商品覆盖、资源索引、文件摘要及动作。跨端画面对照用 `tests/wear_look.py` 的 `wardrobe` 组。

发布时网页需要重新构建。Unity 需同时更新四端游戏代码、`Game/catalog.json`、`Game/languages.json`、`Content/riders/` 的新增和更新包以及 `Content/wear/pet-*.kpk`。资源按需加载，导出文件不进 Git。

## 界面语言

默认中文，可切换为 English 或 한국어。电脑版在「设置 → 显示/音量 → 语言」选择，点击「确定」生效，取消或按 Esc 保留原语言。手机版点大厅齿轮，在「我的账号」的音量下方选择语言，立即生效。登录页也可以切换。偏好保存在本机的 `PlayerPrefs` 键 `kartsim.language`，取值为 `zh-CN`、`en`、`ko`。

已有完整导出资源时，从 `kart-client/` 补齐三语资源可单独运行以下命令。

```bash
node tools/export_languages.mjs
python3 tools/webui_languages.py
python3 tools/boot_font.py
```

第一条命令也由 `tools/export.py` 执行。译文来自 `../client/src/i18n`、`tools/languages*.json`、`tools/language_tracks.json` 和 `tools/locale/*.json`。输出为 `Game/languages.json`。玩家输入、昵称和聊天原文应使用 `Text.Literal()` 或 `literal: true`。服务端开启房间聊天翻译后，译文跟随界面语言。

先生成中文界面、移动端 Game 数据和 Content/solo 内容，再执行第二条命令。它读取已有语言图片和 `tools/webui_captions.json`、`tools/locale_art/*.json` 的像素区域、文字和排版，保留原图。桌面图在 `Unity/DesktopOnly/webui/en` 和 `ko` 中。比赛、驾照及移动端使用 `Game/locale-ui.pak`，进入剧情时加载 `Game/locale-cards.pak`。新增界面或活动后须重新导出和检查，未匹配的普通文案仍按原文显示。

### 语言验收

在已完成资源导出的客户端目录运行。C# 检查需要 .NET SDK，可将 `UNITY_CONTENTS` 指向本机 Unity.app/Contents。最后一项在隔离副本中运行 Unity Play Mode，需要可用的图形设备和 `UNITY` 指向的编辑器。

```bash
node tools/audit_languages.mjs
python3 tools/audit_data_languages.py --full --report .work/language-data.json
node --test tests/export_languages.test.mjs
python3 -m unittest discover -s tests -p 'test_*languages.py'
python3 -m unittest discover -s tests -p 'test_locale_pictures.py'
python3 tools/locale_audit/run.py --unity "$UNITY"
```

`.work/language-audit.tsv` 列出每个 C# 文件的文案匹配情况。数据检查覆盖导出包和服务端配置，排除内部资源标识等非显示字段。图像测试检查排版边界、章节卡片所有状态和两种语言的文件。Play Mode 检查登录、四个设置页签、移动账号、输入保留、图像切换，以及 `webui` 目录下每棵窗口树的绘制和隐藏文案。逐窗结果与截图在 `.work/locale-ui-check`。模板测试无法验证所有账号、限时活动、联网状态和设备尺寸，长文仍需语境复核。

热更新一起发布游戏代码、译文表、两份图片语言包、含韩文字体的美术包及桌面图片目录 `webui/en`、`webui/ko`。启动检查更新页的文字和小字体随基础包发布。韩文字体使用 Noto Sans KR Bold 子集，授权见 `Unity/Assets/GameFont/Art/KoreanLicense.bytes`。

## 资源从哪里下载

支持热更新的基础包首次启动需要联网。它从 `https://kartweb.app/kart-client/latest` 读取并验证签名清单，下载本次启动所需的资源、平台美术包，以及与内置版本不同的游戏代码和物理模块。
登录页或首页加载成功后，客户端在后台预取其余常用资源。赛道、车辆和角色等按需下载并缓存。已安装的版本在更新服务暂时不可用时可从缓存启动，登录和联机仍需连接游戏服务器。

服务器在 `/kart-client/` 下提供发布工具生成的 `latest` 和 `files/`。Docker 的静态目录默认在 `docker-data/kart-client/`，可用 `KART_PACKS_DIR` 修改。发布顺序与历史版本保留方式见 [UPDATES.md](UPDATES.md)。

## 换成自己的服务器

账号和更新服务共用 `Unity/Assets/Base/Release.cs` 中的 `KartBase.Home.Address`。要更换生产服务器，修改该地址后重新打基础包。公网使用有有效证书的 HTTPS 服务。

本机测试更新时，按 [UPDATES.md](UPDATES.md) 生成签名更新目录，运行以下命令启动本地服务。

```bash
python3 tools/serve_content.py http://127.0.0.1:8787 --port 8795 --updates Builds/update/kart-client
```

开发版启动参数 `-dev-update http://127.0.0.1:8795/kart-client` 只切换更新地址。要同时测试账号服务，请在开发包中将 `Home.Address` 指向自己的服务。

## 账号

必须登录才能进首页；登录会记住，下次打开自动登录。商城、仓库、奖励、房间都在服务端，账号与网页版通用。

- 服务器固定为 `https://kartweb.app`。
- 同一账号在别处登录，这里会退出（服务端的规定）。

手机和平板点大厅左上角头像进入「我的账号」。可直接修改昵称。永久删除账号需要重新输入当前账号名和密码。删除后无法恢复，原账号的车辆、余额和进度会清除，共享聊天、战绩、已发布地图和审计记录保留。请先退出多人大厅和卡丁城，处理车队、情侣关系和待领取的赠礼。

在「仓库 → 卡丁车」打开车辆详情，点「删除车辆」并确认。每次删除一辆，不返还材料或货币。基础车辆和已装备、锁定、展示或探险中的车辆受保护。

## 操作

| | 键盘 | 手柄 |
|---|---|---|
| 驾驶 | 方向键或 WASD | 左摇杆，RT 油门，LT 倒车 |
| 漂移 | Shift | A 或 RB |
| 氮气；道具赛里用道具 | 空格或 Ctrl | X 或 LB |
| 爆发 | X | Y |
| 极速方程的激进加速 | 空格 | |
| 交换道具 | Alt | |
| 变更道具 | Z | |
| 复位 | R | Select |
| 暂停 | Esc | Start |
| 开始；暂停或结算时重新开始 | 回车 | A |

小屋里：方向键或 WASD 走路，滚轮拉近拉远，回车聊天；手机上左下角是摇杆，两指拉近拉远。

卡丁城里另有：E 上下车，L 上锁，F 加油或呼叫救援，T 对话，M 地图，G 车库，P 收音机，H 操作说明，回车聊天，Esc 离开；手机上这些都是按钮，车停着，按“起步”才走，按“停车”停下。

GO 前后 0.1 秒内按下油门有起步加速，一直按住则没有。

车库里装的部件、等级、加点、改装和超频会改变开车的手感，规则和网页版相同；手机版也能改。房间名里写了速度档位（标准、S0–S3、真无限、L1–L3、Pro、韩服等）时，
这一局按名字里的档位开，也和网页版一样。

手机上的触屏按键照手游布局，自动加速，没有油门键：左右方向键、DRIFT 漂移、N₂O 氮气、火苗（漂移结束时按出小喷，
倒数到 GO 的瞬间按是起步加速）、梯形刹车键、复位。按键图片外面一圈也算按到，手指可以从一个键滑到另一个键。

### 手机大厅和设置

- 从大厅的「开放世界」进入卡丁城。首次进入需要下载城市地图。打开城内菜单可离开卡丁城。
- 点击右上角齿轮切换语言、调节音量或开关局内飞行宠物。点「大厅音乐」右边的曲名，搜索或翻页选曲，点选试听，再点「保存」。返回会取消试听，选择「默认音乐」并保存可恢复原曲。
- 装备车牌、宠物和飞行宠物后，大厅任务下方会显示图标，点图标打开对应的仓库分类。普通宠物显示头像，飞行宠物可在比赛中跟随。带固定车牌的车型保留原车牌。

已有导出目录升级时，运行 `python3 tools/webui_garage.py` 重新打包手机车牌，按上面的音乐和目录导出步骤更新曲库。「KARTSTORY」取自本机主界面音乐资源。更新时同时带上 `Game/garage.json`、`Game/garage.pak`、`Game/music/songs.json` 和配套的 `Content/music/main-KartStory.ogg`。用 `python3 tests/test_phone_assets.py` 核对资源。

### 自定义触屏按键

点大厅右上角齿轮，在「转向方式」选择「左右按键」或「方向盘」。可沿轮缘旋转，也可以从中心左右拖动，松手回正。两种方式分别保留转向控件的位置和大小。

在设置或「我的账号」中打开「自定义按键」。单人比赛也可从暂停菜单进入。切换「竞速赛」和「道具赛」可以查看各自的按键。转向、漂移、小喷、刹车、爆发和复位由两种模式共用。

直接拖动按键换位置。选中按键后，拖动顶部滑条或点减号、加号调整大小，范围为原尺寸的 60% 到 160%，每次增减 5%。按键太近时，先移开再放大。点「保存」写入本机，点「取消」或返回放弃本次调整。「恢复默认」也需要保存才会生效。

网页版在「SIM → 驾驶设置 → 调整按键」中拖动按键，拖蓝色双箭头方块调宽高。网页配置保存在当前浏览器，与下载版分开。

## 打包

先按 [UPDATES.md](UPDATES.md) 准备发行公钥和更新序号。打基础包时，使用同一份物理源码编译目标平台的原生插件和 WebAssembly 模块。工具链和各平台的命令见 [物理构建说明](native/README.md)。

下面以 Android 为例，`101` 是示例更新序号。只重新编译更新内容时，在第二条命令后加 `--only update`。

```bash
sh native/build.sh wasm android
python3 tools/build_hot.py --serial 101 --version 1.1 --systems android
```

构建结果在 `Builds/`。四个平台都准备好后，按 [UPDATES.md](UPDATES.md) 生成并核验签名更新。仅更新游戏内容时可复用原来的基础包。

## 发布下载包

1. 在 Unity Player Settings 中设置四端相同的版本号。安卓的 Bundle Version Code 每次递增。
2. 构建正式版。iOS 的 Xcode 工程需签名并导出真机 IPA，默认路径为 `Builds/iOS/KartClient.ipa`。缺少安装包的平台不会出现在 `latest.json` 里。
3. 整理供官网下载的安装包和包含版本、大小、SHA-256 的 `latest.json`。

```bash
python3 tools/release.py
```

结果写到仓库根目录的 `docker-data/download/`（不进 git）。包在别处时用 `--macos`、`--android`、`--windows`（指定文件夹）、`--ios` 指定。`--out` 可换输出目录，`--clean` 会删掉其他版本的旧安装包。macOS 的包只能在 Mac 上整理，脚本会解压并检查签名。检查用例在 `tests/test_release.py`。

4. 确认对应的签名更新已就绪。官网安装包放到 `/download/`，最后上传 `latest.json`。Docker 默认读取 `docker-data/download/`。游戏内更新使用独立的 `/kart-client/latest`。

签名：

- **macOS**：Unity 打出来的只有临时签名，没有经过苹果公证。下载后第一次打开会被拦下，要先打开一次，再到“系统设置 > 隐私与安全性”最下面点“仍要打开”
  （打开过后约一小时内有这个按钮），输入密码确认；只需一次。有 Apple 开发者账号的话，先用 Developer ID 签名并公证 `KartClient.app`，再运行 `release.py`，就没有这一步。
- **安卓**：默认用这台电脑的 Android 调试密钥，能安装，但以后换了密钥，玩家要先卸载旧版。正式发布最好从第一版起就用自己的密钥，并且保管好它，不要放进 git：

```bash
A=/Applications/Unity/Hub/Editor/6000.7.1f1/PlaybackEngines/AndroidPlayer
export JAVA_HOME=$A/OpenJDK
$JAVA_HOME/bin/keytool -genkeypair -keystore ~/kart.jks -alias kart -keyalg RSA -keysize 2048 -validity 10000   # 只做一次
$A/SDK/build-tools/36.0.0/apksigner sign --ks ~/kart.jks Builds/Android/KartClient.apk                          # 每次打包以后，release.py 以前
```

- **Windows**：程序没有签名，第一次运行时 SmartScreen 可能提示，点“更多信息 > 仍要运行”。

## 目录

| | |
|---|---|
| `native/` | 物理插件的 C 接口和各平台编译脚本 |
| `tools/*_content.py`、`content.py`、`wear.py` | 把赛道、车、角色、道具、装备、驾驶特效各导出成一个个资源包；网页部分在 `tools/export/` |
| `tools/myroom.py`、`social.py` | 小屋的房间、窗口和表；奖励箱、好友、聊天、俱乐部的窗口 |
| `tools/season.py`、`lottery.py` | 任务、通行证和各个活动的窗口；寻宝、精品道具场、BINGO2 |
| `tools/solo_content.py`、`school_content.py`、`school2d.py` | 计时赛的其他玩法；驾照考试、故事模式、挑战赛 |
| `tools/city.py`、`tools/city/` | 卡丁城：地图、路网、路人、任务、油量表、天空和收音机的歌（场景本身由 `content.py` 导出）；`tools/city/traffic.py`、`words.py` 拿网页版核对车流和任务的文字 |
| `tools/sound_content.py`、`music.py` | 车和赛道的声音；音乐和界面的声音 |
| `tools/export.py` | 写出 `Game/catalog.json`、音频索引和界面音效，导出游戏字体 |
| `tools/migrate_hot_resources.py` | 迁移旧版 Unity 工程中已导出的本地资源 |
| `tools/build_hot.py`、`tools/update.py` | 构建各平台基础包和更新内容，生成并验证签名清单 |
| `tools/serve_content.py` | 本机提供资源包的小服务器 |
| `tools/webui*.py`、`tools/webui/` | 电脑版界面的图片；`webui_arena.py` 是等级赛和模式信息窗口（手机版的图也由它做） |
| `tools/arena2d.py`、`room_games.py`、`item_content.py arena`、`brave_course.py` | 特殊玩法：比赛画面的图、规则数据 `room-games.json`、场景里的东西、勇者的反方向赛道 |
| `tools/touch_buttons.py`、`race_dash.py`、`ui_art.py`、`item_pictures.py`、`item_icons.py` | 手机版按键、时速表和氮气条、标题画面、商品图片、图标 |
| `Unity/Assets/Scripts/` | 比赛流程 `RaceGame`，画面 `TrackView` / `TrackShow` / `KartView`，物理接口 `KartPhysics`，电脑版页面 `Desktop*`，手机版页面 `Lobby` / `Menus` / `OnlinePages` |
| `Unity/Assets/Scripts/Online/` | 联机：连接 `LobbyClient` / `RaceLink`，运动帧 `MotionCodec` / `RemoteFleet`，比赛 `MultiRace`，道具赛 `Item*`，页面 `Desktop*` / `Mobile*`；特殊玩法 `RoomGames` / `MultiRaceGames` / `*Show`，等级赛 `Tier*`；车手动作 `Rider*`，驾驶特效 `Kart*`；`Dev*` 只在开发版里 |
| `Unity/Assets/Base/` | 启动、验签、缓存、回退、资源读取和物理调用 |
| `Unity/Assets/{Shaders,Icons,GameTouch,GameFont}/Art/` | 四端美术包的源文件 |
| `Unity/Assets/Editor/HotArt.cs`、`HotBuild.cs` | 按目标平台打美术包、编译更新代码、准备基础包 |
| `Unity/Assets/Editor/ProjectSetup.cs` | 工程设置和打包（菜单 `Kart`） |
| `tests/` | 和网页版的对照测试，用法写在各文件开头 |

## 和网页版对照

判断对错的标准是网页版自己的代码，下面的检查都是两边跑同样的输入再比较：

| | |
|---|---|
| `../kart-native/tests/` | 物理：单人、联机、道具、传送点、机关、会动的路面，逐拍比较每一位；用法见 `tests/tracks/run.py` 开头 |
| `tests/replay_check.py` | 录下的按键在插件里走一遍，位置和成绩必须相同 |
| `tests/motion_codec.mjs`、`remote_fleet_check.mjs` | 运动帧逐字节相同；其他车手的位置、碰撞范围和显示 |
| `tests/items/` | 道具赛的规则 |
| `tests/track_pictures.py`、`track_measure.py` | 每条赛道同一机位的画面 |
| `tests/kart_look.py`、`wear_look.py`、`effects_look.py` | 每辆车、每件装备、驾驶特效的画面 |
