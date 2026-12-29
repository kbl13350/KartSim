# 四端热更新发布

以下命令从 `kart-client/` 执行。先在本机准备并测试，再向服务器复制文件。生成安装包和发布更新是两个独立操作。

| 目录或网址 | 内容 |
| --- | --- |
| `Builds/` | Unity 基础包、各平台编译的游戏程序集和美术资源 |
| `/download/` | 官网展示的安装包及 `latest.json`，由 [release.py](tools/release.py) 生成 |
| `/kart-client/latest` | 四端共用的一份签名更新清单，客户端启动时检查 |
| `/kart-client/files/ab/ab…` | 按内容摘要存放的不可变文件，包括按需下载的赛道和车辆等 |

### 正式服资源域名

- 更新清单固定从 `https://kartweb.app/kart-client/latest` 读取并验签，保持 `no-store`。不要改 `Home.Address` 或 `Files.AddressOf`，启动器用主站地址、公钥和平台确定本地缓存目录。
- 自 1.1.3 热更起，赛道、车辆、角色等按需文件先请求 `https://kartweb.org/kart-client/files/ab/<32位摘要>.bin`。源站将它映射到原文件。不要发重定向。保留无后缀的主站原路径作为回退。只缓存按内容摘要命名的文件，保留原始字节、长度和分段响应。
- 已安装的 1.1.0 启动器仍从主站下载启动文件。以后用本树重打底包时，启动文件也会优先使用资源域名，仍以主站原地址续传。已有文件名和签名格式不变。开发服与本地文件不切换域名。
- 在新底包或热更发布前，从两个域名核对文件长度、SHA-256、`206 Content-Range`，并确认重复下载能命中边缘缓存。可用 `python3.12 -m unittest discover -s tests -p test_download_alias.py` 验证传输失败、冷却、校验错误和续传。测试需要 Unity 编辑器及已导入的项目依赖。

旧版客户端没有更新入口，玩家需要先安装一次支持热更新的基础包。基础包包含启动器、内置游戏逻辑和原生物理。首次启动需要联网获取可用版本和启动资源。启动之后会预取其余常用文件，赛道等大资源按需下载。

## 1. 准备发行公钥

在发行机器上使用带 `cryptography` 和 `fonttools` 的 Python 3.10 或更新版本。以下用 `python3` 表示这个解释器。

```sh
python3 -m pip install cryptography fonttools
KEY="$HOME/.kart/updates.pem"
python3 tools/update.py keygen --key "$KEY"
python3 tools/update.py export-key --key "$KEY"
```

- `keygen` 只做一次。已有发行私钥时跳过。生成的 PEM 不带口令，在 POSIX 系统上权限为 `0600`。把它放在受保护的仓库外目录，保留安全备份。不要把私钥放进应用、镜像、代码库、静态目录或上传到分发服务器。
- `export-key` 生成 [UpdateKey.cs](Unity/Assets/Base/UpdateKey.cs)，里面只有公钥。四端基础包和服务器上的验签工具必须使用同一份发行公钥。更换公钥要重新分发基础包。开发测试另用一对密钥和独立的输出目录。
- 清单首行是 `KARTUPDATE1`、空格、Base64 签名和换行。签名对象是后面的原始 UTF-8 JSON 字节。发布端用 [cryptography 的 RSA 签名接口](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/rsa/) 和客户端约定的 RSA-3072、PKCS#1 v1.5、SHA-256。请原样传输整个文件，改动换行或文字都会导致验签失败。

## 2. 构建基础包和更新内容

按 [README](README.md) 导出资源。首次构建先准备 HybridCLR 和启动字体，再核对已有的物理模块。校验通过时可直接复用。

```sh
python3 tools/hybrid.py
python3 tools/boot_font.py
python3 native/build.py check macos windows android ios
```

只打部分基础包时，`check` 后仅列出相应平台。只做更新时用 `python3 native/build.py check wasm`。若产物缺失或源码变动，按 [原生编译说明](native/README.md) 补齐工具链后重编相应模块，例如 `sh native/build.sh wasm mac windows android ios`。原生脚本单独查找 Unity WebGL 的 Emscripten 和 Android NDK。可以指定 `UNITY_ROOT`，也可分别设置 `EMSCRIPTEN_TOOLS` 和 `ANDROID_NDK`。

设定一个大于上次发布序号的正整数。四端使用同一份源文件和相同序号。首次发行时，基础包中的序号可以和更新相同。客户端会拒绝低于基础包序号的更新。`--version` 默认读取 Unity 的 `bundleVersion`。

```sh
SERIAL=2026122701
VERSION=1.1
python3 tools/build_hot.py --serial "$SERIAL" --version "$VERSION"
```

[构建脚本](tools/build_hot.py) 默认使用 Unity `6000.7.1f1`，请安装相应的目标模块。用 `--unity` 或环境变量 `UNITY` 指定编辑器可执行文件，命令行参数优先。未指定时会查找 Hub 安装位置和本机 `.work/mobile-root/6000.7.1f1/Unity.app/Contents/MacOS/Unity`。

- 默认按平台依次构建更新内容和基础包。可加 `--systems macos windows android ios` 中的部分平台，或用 `--only update`、`--only base` 只生成对应产物。加 `--development` 可生成开发版，正式发布时去掉该参数。
- 构建前会检查物理源码、Wasm 与待打包平台的原生插件是否匹配。只生成更新内容或签名时检查 Wasm。物理源码变更后，先重编所需模块。
- 脚本按工程、编辑器和平台创建隔离副本，复用每个副本的 `Library`，输出日志路径。环境变量 `KART_BUILD_DIR` 可指定缓存父目录。Android 需要纯 ASCII 路径。构建成功后，已有目标会移到 `Builds/.previous/`，请按需保留或清理历史副本。
- 基础包输出到 `Builds/macOS`、`Builds/Windows`、`Builds/Android` 和 `Builds/iOS`。移动基础包自动生成 AOT 补充元数据。iOS 产物是 Xcode 工程，请用 Release 配置构建真机 IPA。可由发行方签名，也可在下载后由用户自行签名。

以下命令分别用于只重打 Android 基础包、准备下一次四端更新。旧入口 `sh tools/build_android.sh --serial "$SERIAL" --version "$VERSION"` 与第一条命令等效。

```sh
python3 tools/build_hot.py --serial "$SERIAL" --version "$VERSION" --systems android --only base
SERIAL=2026122702
VERSION=1.2
python3 tools/build_hot.py --serial "$SERIAL" --version "$VERSION" --only update
```

[HotBuild.Update](Unity/Assets/Editor/HotBuild.cs) 同时编译 C# 和美术包。已有兼容的美术包且该平台美术未变时，可用 `KartClient.Editor.HotBuild.Code` 只重编程序集。发布工具会读取以下文件。

| 输入 | 用途 |
| --- | --- |
| `Builds/code/<平台>/Kart.Game.dll`、`source.txt`、`serial.txt`、`profile.txt` | 编译后的程序集名为 `Kart.Game.U<序号>`。代码来源标记相同时客户端直接用内置程序集。构建和签名都会检查编辑器版本及开发或正式模式 |
| `Builds/art/<平台>` | 对应平台的 Unity AssetBundle 文件 |
| `native/kartclient.wasm` | 四端共享的物理更新。与基础包标记相同时用内置原生物理 |
| `Game/`、`Content/` | 通用资源、索引和索引指向的文件。可用 `--content` 或 `KARTSIM_CONTENT` 指定其他 Content 目录 |
| `Unity/DesktopOnly/webui/` | 两个桌面端共享，含 `en` 和 `ko` 两套语言图片。根目录散文件及每个一级子目录分别生成 ZIP，内容没变就能复用 |

首次加入语言切换时，按 [界面语言](README.md#界面语言) 补齐导出资源，四端均需重新构建美术包以包含韩文字体。`Game/languages.json` 与 `Game/locale-ui.pak` 在启动时下载，`Game/locale-cards.pak` 随剧情按需读取。三份文件均需纳入同一次更新。仅更新游戏内容时，旧基础包的检查更新页仍显示中文。

更新引入不兼容的原生接口、启动器、运行时或必须新增的 AOT 支持时，先修改 `BaseInfo.Generation` 并重新打基础包。把匹配的新安装包放上官网后，再发布带有新 `--base` 代数的清单。更低代数的客户端会提示重新下载安装。

## 3. 在本机生成并核验

```sh
python3 tools/update.py publish --key "$KEY" --serial "$SERIAL" --version "$VERSION" \
  --base 1 --notes "修正赛道显示和车辆表现"
python3 tools/update.py verify
```

默认生成 `Builds/update/kart-client/`，包含 `files/` 和 `latest`。两个命令都可以指定 `--out`。工具默认要求四个平台齐全，单平台测试可在 `publish` 加 `--systems macos --out Builds/test-update/kart-client`。一个已有清单的目录不能在后续更新中丢掉之前的平台。

正式签名要求每个平台的 `profile.txt` 均为 `6000.7.1f1 release`。测试开发版时，在 `build_hot.py` 和 `update.py publish` 都加 `--development`，使用测试密钥和独立的 `--out` 目录。此时仅接受 `6000.7.1f1 development`。缺少记录、使用其他编辑器版本或混用构建模式都会被拒绝，请按目标配置重新编译。

同一目录可以反复生成更高序号的更新。工具会校验已有文件，仅补上缺失的内容，最后一次性替换 `latest`。每次都保留历史文件，方便旧客户端请求资源和失败回退。清单里每个对象使用 SHA-256 的前 32 位十六进制字符，前两位用于分目录。文件校验会追踪游戏索引中的赛道、车辆、小屋和音频等间接引用。

在本机试下载时，以下命令默认只监听本机，游戏服务请求转发到指定的测试节点。

```sh
python3 tools/serve_content.py http://127.0.0.1:8787 --port 8795 --updates Builds/update/kart-client
```

开发版加启动参数 `-dev-update http://127.0.0.1:8795/kart-client`。先试全新安装，再试同一基础包切到更高序号、断网、断点续传和重新启动。正式包使用固定的 HTTPS 地址。

## 4. 发布至静态目录

Docker 的 `KART_PACKS_DIR` 默认为仓库根目录下的 `docker-data/kart-client/`。独立 Nginx 的目录布局见 [服务器说明](../server-go/README.md)。清单禁用缓存，`files/` 允许长期缓存和 Range 请求。旧客户端使用的 `tracks/` 等分类目录可与两者并存。

1. 先将本机输出中的 `files/` 增量复制到服务端静态目录下的 `files/`，保留旧文件。把新的 `latest` 单独传到静态目录以外的中转路径。
2. 在服务器使用同版 `tools/update.py`、发行公钥 `Unity/Assets/Base/UpdateKey.cs` 和带 `cryptography` 的 Python，执行下列命令。全程无需上传私钥。以下路径为 Docker 默认目录示例。
3. 核验线上清单与本机一致，检查客户端启动。只有安装包本身更新时才需重新运行 `python3 tools/release.py`。

```sh
python3 tools/update.py activate --manifest /srv/staging/latest --out ../docker-data/kart-client
python3 tools/update.py verify --out ../docker-data/kart-client
```

`activate` 在签名、递增序号、基础包代数、平台集和全部资源校验通过后才切换线上清单。缺文件时先补传再运行。若上一次进程被强制终止并留下 `.publishing` 空目录，先确认没有其他发布进程，再用 `rmdir` 移除该空目录。

### 发布 iOS 安装包

默认用 `python3 tools/release.py --ios <已签名的真机.ipa>`。工具原样保留 IPA 并检查包结构，签名有效性和设备安装资格须另行验证。

若由用户自行签名，使用 Xcode 的 `iphoneos` 目标和 Release 配置，关闭构建阶段的代码签名（`CODE_SIGNING_ALLOWED=NO`），将完整的 `.app` 按 `Payload/<应用名>.app/` 目录结构打成 IPA。发布时显式指定以下选项。

```sh
python3 tools/release.py --ios Builds/iOS/KartClient.ipa --unsigned-ios
```

该模式要求未签名的 arm64 真机包。工具检查主程序的架构和目标平台、Unity 启动配置、网络传输设置、基础包版本信息和 AOT 文件。已有代码签名或内嵌描述文件的包会被拒绝。工具保留上传前的文件内容，并在下载目录的 `latest.json` 写入 `packages.ios.signing = "user"`。官网应提示用户下载后先用自己的证书和匹配的描述文件签名，再安装到符合条件的设备。热更新清单仍需使用发行方的更新私钥签名。

## 5. 回退和自测

客户端会记录已经通过验证的最高序号。新版本连续两次未到达首屏时，若有兼容的本机成功版本，启动器会回退并跳过故障序号。全新安装没有可回退的历史版本。服务端需要撤回更新时，将上一个稳定版本用更高的新序号重新构建并发布，直接换回旧清单会被客户端的降级保护拦住。

```sh
python3 -m unittest discover -s tests -p 'test*.py' -v
```

测试使用临时密钥与小型样品。运行时测试还需已导入的 Unity 工程和编辑器自带的 Roslyn、Mono，可用环境变量 `UNITY` 指定编辑器路径。它直接编译 [Release.cs](Unity/Assets/Base/Release.cs) 和 [Journal.cs](Unity/Assets/Base/Journal.cs)，覆盖签名、篡改、冲突、回退、损坏文件及压缩包路径检查。各端的完整启动仍需用对应平台包验证。
