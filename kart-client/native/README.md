# 热更新物理引擎

在 `kart-client/` 执行。首次构建原生插件需要 Python 3 和 Git。脚本把指定提交的 [wasm3](https://github.com/wasm3/wasm3/tree/28ecb9af6d2040e474a70f7cb7f43666740141fb) 取到 `native/build/`。离线构建时，可设置 `WASM3_ROOT` 指向同一提交的本机副本，目录应包含 `source/wasm3.h`。安装包需附带 [wasm3 的 MIT 许可](wasm3-LICENSE)。

| 目标 | 命令 | 环境及产物 |
| --- | --- | --- |
| 通用物理更新 | `sh native/build.sh wasm` | 使用 Unity WebGL 模块的 Emscripten。生成 `native/kartclient.wasm`，四端共用 |
| macOS | `sh native/build.sh mac` | Apple Clang，arm64 与 x86_64 通用动态库 |
| iOS | `sh native/build.sh ios` | Xcode 的 iPhoneOS SDK，arm64 静态库 |
| iOS 模拟器 | `sh native/build.sh ios-simulator` | 单独输出 `native/build/ios-simulator/libkartclient.a`，只替换模拟器 Xcode 工程中的库 |
| Android | `sh native/build.sh android` | Android NDK，arm64-v8a，支持 16 KB 页 |
| Windows | `sh native/build.sh windows` 或 `native\build.bat` | macOS 交叉编译可用 MinGW-w64 或 Zig 0.14.1（`ZIG` 指定路径）。Windows 本机使用 VS x64 Native Tools 命令行 |

原生插件默认写入 `Unity/Assets/Plugins/`，可用 `PLUGINS` 指定暂存目录。默认从本机 Unity 6000.6.7f1 取编译工具，设置 `UNITY_ROOT` 可换目录，也可分别指定 `ANDROID_NDK`、`EMSCRIPTEN_TOOLS`（含 `emscripten`、`binaryen` 和 `llvm` 的目录）。找不到 Unity 的 Emscripten 时脚本会使用 PATH 中的 `em++`。使用的工具链需支持 `-fwasm-exceptions -sWASM_LEGACY_EXCEPTIONS=0`。

## 校验物理版本

在新的工作树检出已构建的产物与对应的 `native/stamps/*.json` 后即可离线校验，无需安装编译器、下载 wasm3 或启动 Unity。

| 命令 | 校验范围 |
| --- | --- |
| `python3 native/build.py check` | WASM 和四端插件 |
| `python3 native/build.py check macos windows` | WASM 和指定的平台插件，Android 和 iOS 分别用 `android` 和 `ios` |
| `python3 native/build.py check wasm` | 只检查物理热更新，适用于不重打基础包的发布 |

每次成功构建都会记录该目标的源码版本与产物 SHA-256。四端和 WASM 共用的版本覆盖编译清单中的 C++ 源文件、物理头文件及公共编译选项。原生插件另记录 `bridge.cpp`、`bridge.h` 和固定的 wasm3 提交。源码按逻辑相对路径及统一的 LF 换行计算，二进制文件按原始字节计算。设置 `PLUGINS` 时，暂存插件的记录写在其目录下的 `stamps/`，模拟器记录单独放在模拟器库旁。

校验只读。缺少记录、文件被替换或源码版本不同都会使检查失败。请恢复配套的产物和记录，或重新编译报错的目标。例如改过公共物理源码后要打 Android 基础包，先运行 `sh native/build.sh wasm android`，再运行 `python3 native/build.py check android`。请将生成的记录与对应产物一起纳入版本管理。

## 基础包和增量发布

- iOS 真机和模拟器都用 wasm3 的显式内存边界检查（`d_m3GuardedMemory=0`）。默认的保护区即使只保留一个槽也需要超过 8 GiB 连续虚拟地址。此选项计入原生插件的版本记录。更换已有 IPA 中的加载器需要重打基础包。
- 当前固定版本的 wasm3 在调用 `m3_LoadModule` 后接管模块，即使加载失败也由 `m3_FreeRuntime` 统一释放。升级依赖时请核对 `wasm3.h` 的所有权约定，并测试首次加载和替换过程中超出内存上限的情况。
- 打基础包前，用同一份源码编译该平台插件和 `wasm`。基础包记录的 Wasm 摘要表示内置引擎版本。若两者不同步，新客户端可能错误地跳过物理更新。
- 以后只改物理参数或引擎实现时，重编 `wasm`，再用 `tools/update.py` 生成和签名发布文件。搭配 C# API 变化时，同批发布对应的游戏程序集。下载、验签及缓存由基础包处理。版本相同走内置引擎，版本不同通过 wasm3 解释执行。
- `bridge.h` 对应 `Unity/Assets/Base/Native.cs`，这五个入口和 16 字节单元布局属于基础包。改变它们或 wasm3 运行能力需要升级基础包。`kart_client.h` 中新增的 `KC_API` 声明在构建时自动写入 `gateway_list.h`。
- 引擎以名称及参数个数查找函数。句柄按原值传递，其余指针由调用方固定地址并通过 `Cell.In/Out/Both` 标记长度与方向。Wasm 使用自己的线性内存，文本结果使用 `Native.Text` 复制。一次启动只选择一次引擎，比赛存续期间禁止切换。加载无效模块时旧引擎仍可使用。
- 玩家单人、任务、联机分别通过 `kc_step_inputs`、`kc_mission_inputs`、`kc_race_inputs` 提交按时间排列的中间按键状态和最终状态。一次提交只处理一拍，联机仍由比赛循环单独推进物理。新增入口沿用基础包的固定桥，旧底包需要配套的 Wasm 和游戏程序集。AI v1 和指法回放保持原有规则。

## 指法与录像

新比赛使用第 2 版射线物理。按键指法回放在 `kc_reset` 或 `kc_start` 前调用一次 `kc_set_physics_version`。只影响这个句柄的下一次单人开赛，旧指法和未标版本的指法选 1，新指法选 2，未知版本返回 0。开发版的 `-dev-keys` 旧掩码默认选 1，可用 `-dev-physics-version 2` 指定新版。`-dev-ai-v1` 只控制按键解释顺序，`-dev-keyboard` 走玩家输入。已有 KSV 录像和幽灵车按保存的位置播放，无须重算物理。

## Mac 回归

Unity 已导入项目、`Content/` 和 `Game/catalog.json` 已准备好后执行。

```sh
bash tests/physics-update.sh
bash tests/physics-update.sh /path/to/village_R01_k1587_NoFly_98.288_rpt1-AI榜.json
bash tests/physics-update.sh --all
```

第一条利用实际 C# 物理调用层比较单人、任务及联机道具状态，覆盖同拍换向、短按、起步喷、内置、加载更新、错误更新和恢复内置。第二条还逐拍核对指定的 16 ms 指法，基准为 98,288 ms、零救援。用该指法的前段作为玩家输入，另测同拍松按油门、氮气、手动双重和超负荷。第三条对目录中每条赛道对比两种引擎开赛后的 256 拍状态。
