# kart-client

用 Unity 做的原生客户端（macOS、Windows、iOS、Android），和网页版用同一个服务端、同一个账号，能互相联机。
还没做的部分见 [PLAN.md](PLAN.md)。

- 驾驶手感：直接用 `../kart-native/src` 的 C++ 物理（计时赛、联机、道具赛、传送点、机关、会动的路面都在里面），编成 Unity 插件，不在 C# 里重写。
- 画面：Unity 6000.6.7f1，URP。
- 界面：电脑版照网页版 1:1 做（1600 × 900 的画布，等比缩放）；手机版照手游 KartRider Rush+ 的风格做。
- 游戏资源：不进 git。用网页版自己的加载代码离线转换，两边的数据来源相同。

## 第一次运行

需要 Unity 6000.6.7f1、Node 22.18 以上、Google Chrome、Python 3.10 以上（带 Pillow 和 numpy），以及已经装好的 `kart-train`（提供游戏资源）。

1. 编物理插件：

```bash
sh native/build.sh mac
```

2. 导出资源。全部导出约 5.5 GB，写到 `Content/`；中断了可以接着跑，已经有的不会重做：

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
python3 tools/webui.py && python3 tools/webui_rooms.py
```

5. 用 Unity 打开 `Unity/`，运行 `Assets/Scenes/Race.unity`。

`kart-train` 里的资源比仓库旧时，用环境变量 `KART_RESOURCE_ROOT` 指定另一份资源；`KARTSIM_CONTENT` 可以把 `Content/` 放到别处。

## 资源从哪里下载

安装包里只带 5 张赛道、2 辆车和 4 个角色。其余在用到时从 `https://kartweb.app/kart-client/` 下载，下载过的留在本机，离线也能用。
也就是说，要玩全部内容，网站上要能访问到 `Content/` 这个文件夹（约 6 GB）。镜像里**没有**它：Docker 部署时把它放进 `docker-data/kart-client/`，
或在 `.env` 里用 `KART_PACKS_DIR` 指向它；自己的 Nginx 见 [`server-go/README.md`](../server-go/README.md) 的“官网、游戏页与下载”。
没有时游戏能进，但选到安装包以外的赛道、车辆和外观会提示“服务器上没有这个资源包”。

## 换成自己的服务器

客户端只连一台服务器，登录页不问地址。要连自己的，改 `Unity/Assets/Scripts/Server.cs` 里的 `Server.Home` 再打包。
密码随请求发送，公网服务器要用 `https`，证书要有效（自签名的不行）；`http://` 只适合家里或本机的服务器，这时打出来的包才允许普通 http。

自己电脑上可以用这个小程序：它提供 `Content/`，其他请求转给原来的服务器（`docker-start.sh` 默认 `http://127.0.0.1:8780`）：

```bash
python3 tools/serve_content.py http://127.0.0.1:8780 --lan
```

然后把 `Server.Home` 改成 `http://这台电脑的地址:8788`。

## 账号

必须登录才能进首页；登录会记住，下次打开自动登录。商城、仓库、奖励、房间都在服务端，账号与网页版通用。

- 服务器固定为 `https://kartweb.app`。
- 同一账号在别处登录，这里会退出（服务端的规定）。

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

## 打包

Unity 菜单 `Kart/Build/…`，结果在 `Builds/`。先编对应平台的插件：

```bash
sh native/build.sh mac ios android
```

安卓的打包工具不接受带中文的路径。工程放在中文文件夹里时，用这个脚本代替菜单（它在别处复制一份再打）：

```bash
sh tools/build_android.sh
```

Windows 的插件在 Windows 上用 `native/build.bat` 编（VS 的 x64 Native Tools 命令行），或者在 Mac 上装好 MinGW-w64 后用 `sh native/build.sh windows`。

## 发布下载包

`tools/release.py` 把 `Builds/` 里打好的包做成官网下载页用的文件：各平台的安装包和写着版本、大小、SHA-256 的 `latest.json`。

1. 改版本号：Unity 的 Player Settings 里的 Version，各平台必须相同；安卓的 Bundle Version Code 每次加一，比手机上装的小就装不上。
2. 按上面的“打包”打正式版：菜单 `Kart/Build/macOS`、`Kart/Build/Windows`，安卓用 `sh tools/build_android.sh`。没打的平台不会出现在 `latest.json` 里。
3. 整理：

```bash
python3 tools/release.py
```

结果写到仓库根目录的 `docker-data/download/`（不进 git）。包在别处时用 `--macos`、`--android`、`--windows` 指定（Windows 给文件夹），`--out` 换输出位置，
`--clean` 删掉其他版本的旧安装包。版本、架构和最低系统从包里读出；开发版、连接的服务器不是 https 的包会被拒绝。macOS 的包只能在 Mac 上整理，
它解压一遍，确认签名仍然有效。检查用的例子在 `tests/test_release.py`。

4. 放到网站上：
   - 安装包放到 `/download/`。Docker 部署直接读 `docker-data/download/`；其他服务器自己上传，先传安装包，最后传 `latest.json`。
   - 资源包，即 `Content/` 里的全部内容，放到 `/kart-client/`。安装包按哈希值认资源包，所以两者要来自同一次导出：重新导出过资源，就要重新打包并一起更新，
     旧版安装包会下载不到改过的资源包。

签名：

- **macOS**：Unity 打出来的只有临时签名，没有经过苹果公证。下载后第一次打开会被拦下，要先打开一次，再到“系统设置 > 隐私与安全性”最下面点“仍要打开”
  （打开过后约一小时内有这个按钮），输入密码确认；只需一次。有 Apple 开发者账号的话，先用 Developer ID 签名并公证 `KartClient.app`，再运行 `release.py`，就没有这一步。
- **安卓**：默认用这台电脑的 Android 调试密钥，能安装，但以后换了密钥，玩家要先卸载旧版。正式发布最好从第一版起就用自己的密钥，并且保管好它，不要放进 git：

```bash
A=/Applications/Unity/Hub/Editor/6000.6.7f1/PlaybackEngines/AndroidPlayer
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
| `tools/export.py` | 做资源目录 `catalog.json`，选出随安装包带的那几个 |
| `tools/serve_content.py` | 本机提供资源包的小服务器 |
| `tools/webui*.py`、`tools/webui/` | 电脑版界面的图片；`webui_arena.py` 是等级赛和模式信息窗口（手机版的图也由它做） |
| `tools/arena2d.py`、`room_games.py`、`item_content.py arena`、`brave_course.py` | 特殊玩法：比赛画面的图、规则数据 `room-games.json`、场景里的东西、勇者的反方向赛道 |
| `tools/touch_buttons.py`、`race_dash.py`、`ui_art.py`、`item_pictures.py`、`item_icons.py` | 手机版按键、时速表和氮气条、标题画面、商品图片、图标 |
| `Unity/Assets/Scripts/` | 比赛流程 `RaceGame`，画面 `TrackView` / `TrackShow` / `KartView`，物理接口 `KartPhysics`，电脑版页面 `Desktop*`，手机版页面 `Lobby` / `Menus` / `OnlinePages` |
| `Unity/Assets/Scripts/Online/` | 联机：连接 `LobbyClient` / `RaceLink`，运动帧 `MotionCodec` / `RemoteFleet`，比赛 `MultiRace`，道具赛 `Item*`，页面 `Desktop*` / `Mobile*`；特殊玩法 `RoomGames` / `MultiRaceGames` / `*Show`，等级赛 `Tier*`；车手动作 `Rider*`，驾驶特效 `Kart*`；`Dev*` 只在开发版里 |
| `Unity/Assets/Shaders/Resources/` | 着色器 |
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
