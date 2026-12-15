# 原生 CUDA C++ 0-ULP Megakernel（`bench/gpu/cuda_native`）

`bench/gpu/cuda_native/` 是 KartSim GPU 仿真引擎的高性能原生后端。它将原本分散在数十个 Triton kernel 中的 2ms 物理子步、射线/OBB 碰撞、帧首尾结算、路线推进、观测射线以及全套动态机关逻辑融合为**单线程单环境（1 CUDA thread = 1 env）寄存器常驻 Megakernel**，在零拷贝复用 `GpuVecEnv` 既有 SoA 显存张量的同时，保持与官方 JavaScript `KartEnv` 严格的 **IEEE-754 0-ULP** 逐位一致。

---

## 目录

1. [为什么需要原生 CUDA C++ Megakernel](#为什么需要原生-cuda-c-megakernel)
2. [源码布局与 3-TU 增量构建架构](#源码布局与-3-tu-增量构建架构)
3. [严格 IEEE-754 0-ULP 工程规范](#严格-ieee-754-0-ulp-工程规范)
4. [CUDA 13 (`sm_120`) 编译防膨胀机制（`KART_OBS_NOINLINE`）](#cuda-13-sm_120-编译防膨胀机制kart_obs_noinline)
5. [动态机关打包器与 ABI 契约](#动态机关打包器与-abi-契约)
6. [SnapshotBank 与 CudaSearchOrchestrator](#snapshotbank-与-cudasearchorchestrator)
7. [编译环境、缓存与测试验证](#编译环境缓存与测试验证)

---

## 为什么需要原生 CUDA C++ Megakernel

- **消除 launch 开销与中间显存往返**：每个 8ms 仿真拍包含 4 个 2ms 物理子步，按算子拆分执行会触发约 50 次 kernel launch 及大量射线/OBB/状态中间张量的 HBM 读写；Megakernel 将整拍车辆状态装入寄存器结构体 `KartRegState`，一次性走完所有阶段后再写回 SoA 显存。
- **零拷贝兼容既有张量布局**：`CudaNativeEngine` 直接绑定 `GpuVecEnv` 的现成 VRAM 指针，不额外复制一份场景或状态副本。
- **融合决策步与多步 Rollout**：提供 `1x8ms`、`2x8ms` 融合决策步（直接打包碰撞/重撞/速度/救援遥测，消除多次 Python `.item()` 同步）以及 `rollout_want_keys_k` / `rollout_macro_k` 多拍融合推进，大幅提升搜索与 RL 采样吞吐。

---

## 源码布局与 3-TU 增量构建架构

为避免改动动态机关代码导致全量重编，构建系统（`loader.py`）将 CUDA 源码拆分为 1 个 C++ 绑定单元 + **3 个 CUDA 编译单元（TU）**，并在固定目录 `sm_<arch>_incremental/` 中交给 Ninja 并行增量编译：

### 顶层文件

| 文件 | 职责 |
| --- | --- |
| `loader.py` | SM 架构探测、源码分组指纹（`full` / `core` / `obstacle_tu`）、0-ULP NVCC 标志构造、`load_cuda_native_ext` JIT 加载与 `CudaNativeEngine` 封装 |
| `kart_cuda_ext.cpp` | PyBind11 扩展入口：`KartCudaContext`、`KartSnapshotBank` 及搜索编排 C++ 绑定，负责固定张量引用（Pin）防止指针悬空 |
| `kart_megakernel.h` | 跨 TU 共享数据结构（`SceneView`、`RouteView`、`SimConfig`、`EnvView`）与主机启动函数声明 |
| `kart_megakernel.cu` | **静态核心 TU**：编译全部 `HAS_OBSTACLES=false` 的快速/完整内核（`<true, false>` 与 `<false, false>`）、后处理累加、12 路观测射线及融合 122 维观测内核 |
| `kart_megakernel_obs_step.cu` | **动态机关单步 TU**：编译 4 个 `<false, true>` 单步内核（`ordered_events`、`want_keys`、`v22_step_1x8ms`、`v22_step_2x8ms`） |
| `kart_megakernel_obs_rollout.cu` | **动态机关 Rollout TU**：编译 2 个 `<false, true>` 多步推进内核（`rollout_want_keys_k`、`rollout_macro_k`） |
| `obstacles_pack.py` | 从赛道二进制/资产包提取动态障碍、移动路面、3D 滑轨、传送门、触发器与道具陷阱，构建 POD 张量包并执行 fail-closed 准入校验 |
| `orchestrator.py` / `search_orchestrator.h` | `SnapshotBank`（0-ULP 逐位状态快照/分支克隆）与 `CudaSearchOrchestrator`（多步搜索推进、早停、空中起步审计与宏动作 2 阶段缓冲） |

### `kernels/*.cuh` 设备头文件

| 头文件 | 职责 |
| --- | --- |
| `ieee_math.cuh` | 显式 IEEE-754 单舍入运算原语（`__fadd_rn`、`__fmul_rn`、`__fdiv_rn` 等，严禁 FMA） |
| `state_layout.cuh` | `KartRegState` 寄存器状态布局及 SoA 显存 `load_env_state` / `store_env_state` |
| `collision.cuh` | 内联 4m XZ 网格射线查询（`float4` 向量化 `__ldg` 加载）、SAT OBB 三角形碰撞、低速墙角脱困与障碍射线/OBB 钩子 |
| `frame_step.cuh` | 帧首/帧尾逻辑：按键解码、事件队列派发、跳台/重力/障碍抑制、集气/双喷/氮气计时结算 |
| `physics_step.cuh` | 2ms 物理子步 13 阶段：轮探测、悬挂、驱动/转向/轮胎、地面消费器、阻力积分、姿态与障碍/滑轨钩子 |
| `route_step.cuh` | 路线投影、圈数与检查点推进、逆行跳变修复与新鲜救援（冷路径保持 `static __device__ __noinline__` 以遵守 `LOCAL: 0` 寄存器纪律） |
| `simulation_step.cuh` | 每拍物理+路线驱动与 4 个单步 `__global__` Megakernel 定义 |
| `macro_step.cuh` | 多拍 `want_keys` 与宏动作 `rollout_k` 融合推进内核及遥测累加 |
| `obs_rays.cuh` | 12 路 FP32 墙距激光雷达射线查询与 122 维融合观测内核（`v22_fused_obs_122_kernel`） |
| `search_orchestrator.cuh` | 批量快照 gather/scatter 与搜索指标归约内核 |
| `obstacles_abi.h` | 主机与设备共享的 POD 结构体 ABI（严格校验 `sizeof`、`alignof` 与字段字节偏移） |
| `obstacles.cuh` | 主机/设备双端（`__host__ __device__`）0-ULP 动态机关完整实现：V8 fdlibm `sin`/`cos`、PRS 动画、移动路面、3D 滑轨、传送门、动态触发器与道具陷阱 |

---

## 严格 IEEE-754 0-ULP 工程规范

1. **强制编译参数**（`loader.py::build_nvcc_flags`）：
   ```text
   -O3 --fmad=false --prec-div=true --prec-sqrt=true -gencode=arch=compute_<SM>,code=sm_<SM>
   ```
   单元测试会强制拦截任何引入 `--use_fast_math` 或去掉 `--fmad=false` 的改动。
2. **显式单舍入与 V8 fdlibm 数学对齐**：
   `obstacles.cuh` 在 CUDA 侧使用 `__fadd_rn` / `__dadd_rn` / `__double2float_rn` 等显式舍入内建函数，在主机 C++ 侧声明 `#pragma STDC FP_CONTRACT OFF`；并移植了 V8 fdlibm `obs_rem_pio2` / `obs_js_sin` / `obs_js_cos`，经单元测试证明与 Node.js V8 保持 0-ULP 一致。
3. **静态赛道零开销快速路径**：
   所有动态机关钩子均由模板参数 `if constexpr (HAS_OBSTACLES)` 门控。当 `HAS_OBSTACLES == false`（即 `kart_megakernel.cu` 中的全部静态内核）时，障碍钩子编译期彻底消除为 0 指令、0 寄存器。
4. **冷路径与寄存器纪律**：
   `apply_low_speed_wall_unstuck`、`apply_fresh_rescue_js`、`repair_backward_route_jump` 强制保留 `static __device__ __noinline__`，防止热点主循环寄存器溢出（`LOCAL: 0`）。

---

## CUDA 13 (`sm_120`) 编译防膨胀机制（`KART_OBS_NOINLINE`）

`kernels/obstacles.cuh` 体量约 3,758 行（183 个函数）。如果全量标记 `__forceinline__`，在 `HAS_OBSTACLES=true` 时会触发指数级递归展开：

- `obs_local_matrix` → `obs_sample_rotation` → 4× `obs_axis_quaternion`（展开 8 份完整 fdlibm `obs_js_sin`/`obs_js_cos`）
- `obs_render_node_range` 调用 2 次 `obs_local_matrix` → `obs_render_all_models` 调用 3 次 `obs_render_node_range`
- 再被内联进 `kart_megakernel_obs_step.cu` 的 4 个 `<false, true>` Megakernel（其中 `kart_v22_step_2x8ms_kernel` 展开两拍）

这会导致 CUDA 13.0（Blackwell `sm_120`）的 `cicc` 陷入超过 30 分钟的 IR 优化卡死（2.76 GB RSS）及 `ptxas` 超过 3.7 GB 内存膨胀。

**当前防回归设计**：
- 在 `__CUDACC__` 下将 `KART_OBS_INLINE` 定义为普通 `inline`（让 `-O3` 自主内联单行数学封装），并新增 `KART_OBS_NOINLINE`（`__noinline__ inline`）标记 `obs_rem_pio2`、`obs_js_sin`、`obs_js_cos`、`obs_sample_rotation`、`obs_local_matrix`、`obs_render_node_range`、`obs_render_all_models` 及全部顶层 `obs_hook_*` / `obs_update_*` / `obs_apply_vehicle_rail_dynamics` 等 26 个核心枢纽函数。
- 在严格保留 `--fmad=false --prec-div=true --prec-sqrt=true` 且**零浮点语义变化**的前提下，真实 CUDA 13.0 (`sm_120`, RTX PRO 6000) 编译实测结果：

| 编译单元 | 优化前 | 优化后 | 说明 |
| --- | --- | --- | --- |
| `kart_megakernel_obs_step.cu` | > 30 分钟卡死 | **`49.71s`** | `rc=0`，PTX 体积与 `ptxas` 内存暴降 |
| `kart_megakernel_obs_rollout.cu` | `12 分 36 秒` | **`21.46s`** | `rc=0`，提速约 35 倍 |
| `kart_megakernel.cu`（静态核心） | `~34s`（6,043,368 B） | **`32.32s`**（6,043,368 B） | **逐字节完全不变**，静态赛道零性能影响 |

`test_cuda_native_parity_and_guards.py::test_obstacles_header_guards_against_cuda_forceinline_explosion` 持续守卫该契约，防止后续改动重新引入 `__forceinline__` 膨胀。

---

## 动态机关打包器与 ABI 契约

`obstacles_pack.py` 将地图中的动态机关转为统一扁平张量字典并挂载到 `CudaNativeEngine`：

- **纯 Python KNS v2 二进制场景解析器**：无需外部游戏客户端运行时即可提取动画模型、PRS 轨道与移动路面三角面。
- **POD 字节视图传递**：结构体数组（节点、绑定、滑轨段、触发器、传送目标、陷阱状态等）统一以 `torch.uint8` 连续内存传递，`prs_f64_pool` 使用 `torch.float64` 数值张量；所有结构体尺寸与字段偏移均由 `test_obstacles_port.py` 与主机编译器交叉校验。
- **Fail-Closed 安全准入**：解析失败、数据残缺或命中未支持机关家族时，明确标记不可用并拒绝静默降级运行错误物理。

---

## SnapshotBank 与 CudaSearchOrchestrator

- **`SnapshotBank`**：对每个环境的完整物理状态（含 `float64`/`float32`/`int64`/`uint8` SoA 数组与全部动态机关/滑轨/移动路面/传送门/陷阱状态）执行 0-ULP 逐位保存、恢复与跨槽位无竞争克隆（`clone_slots`），保留 `-0.0`、次正规数与 NaN 位模式。
- **`CudaSearchOrchestrator`**：在单次 C++/CUDA 调用内完成多拍推进、全灭/全完赛早停、空中起步审计及宏动作两阶段缓冲，消除 Python 层逐拍循环瓶颈。

---

## 编译环境、缓存与测试验证

### 环境变量

| 变量 | 说明 |
| --- | --- |
| `KART_CUDA_NATIVE_CACHE_DIR` | 指定 `cuda_native` 编译缓存根目录（默认落在 `TRITON_CACHE_DIR/kart_cuda_native` 或系统临时目录 `kart_cuda_native`） |
| `TORCH_CUDA_ARCH_LIST` | 加载器自动按当前 GPU 计算能力写入（如 `12.0`、`8.6`），调用结束后自动恢复原值 |

### 运行全套单元测试

在 `kart-train/webclone/` 目录下执行：

```bash
# 运行全部 5 个 cuda_native 测试文件（84 项：契约、分拆、ABI、fdlibm 0-ULP、真实动态图 16ms/8ms 0-ULP）
python -m unittest discover -s bench/gpu/cuda_native -p "test_*.py" -v
```

测试文件清单：
- `test_cpp_orchestrator_contract.py`：PyBind11 签名、`SnapshotBank` 逐位保真、引用 Pin 防悬空与编排器等价性
- `test_cuda_native_parity_and_guards.py`：3-TU 增量构建、0-ULP 标志、`KART_OBS_NOINLINE` 防膨胀守卫、动态地图快照与 LF 换行检查
- `test_cuda_static.py`：CUDA 静态语法、模板与接口契约检查
- `test_megakernel_split.py`：头文件分拆完整性、`if constexpr (HAS_OBSTACLES)` 隔离与冷路径 `__noinline__` 校验
- `test_obstacles_port.py`：POD ABI 偏移对齐、299 图目录审计、V8 fdlibm `sin`/`cos` 0-ULP 及真实动态赛道 16ms/8ms 0-ULP 主机对齐
