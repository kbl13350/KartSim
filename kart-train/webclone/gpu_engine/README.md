# GPU 仿真与搜索引擎（`gpu_engine`）

`gpu_engine` 是 KartSim 面向 GPU 并行仿真、轨迹验证与分段搜索优化构建的**地图无关、车型无关、严格 IEEE-754 0-ULP** 统一引擎层。它位于 `kart-train/webclone/gpu_engine/`，底层驱动原生 CUDA C++ Megakernel（`bench/gpu/cuda_native/`）与 Triton 向量化环境（`bench/gpu/m4/`），并与实验性 RL 训练脚本（`rl/`）保持**完全解耦**——在不安装或屏蔽 `rl/` 实验模块的前提下，引擎本身即可独立导入、仿真、搜索、验收并通过全部测试。

---

## 目录

1. [核心设计原则](#核心设计原则)
2. [整体架构与模块地图](#整体架构与模块地图)
3. [环境依赖与双后端机制](#环境依赖与双后端机制)
4. [Python API 快速上手](#python-api-快速上手)
5. [PolicyRuntime 插件化策略接口](#policyruntime-插件化策略接口)
6. [统一 CLI 参考（11 个子命令）](#统一-cli-参考11-个子命令)
7. [赛道与动态机关物理覆盖范围](#赛道与动态机关物理覆盖范围)
8. [测试与 0-ULP 校验](#测试与-0-ulp-校验)
9. [常见问题与与 RL 分支的关系](#常见问题与与-rl-分支的关系)

---

## 核心设计原则

指法顶层的 `physicsVersion` 决定射线求交的运算顺序。新训练默认写入 `2`，按 X、Z、Y 顺序逐步舍入。传入 `--seed` 后，回放、继续优化、JS 验收和再次导出都沿用该文件的版本。缺失字段按 `1` 处理，其他未知值会报错。用 Python API 回放时，请用 `KartCudaEngine.from_track_kart(seed_json=path)` 创建引擎，以便按版本选择初始状态缓存。

1. **严格 0-ULP 物理一致性**
   所有 GPU 仿真步进（原生 CUDA C++ 与 Triton）均与官方 JavaScript `KartEnv` 保持逐拍、逐字段 IEEE-754 比特级对齐（禁用 FMA 融合与快速数学近似），任何晋级成绩均可经 `gpu_engine/js_gate.py` 调用官方 Node.js 引擎复验。
2. **地图无关与车型无关**
   所有赛道（`.1s` / 资产缓存）与车型参数（`kart-profiles.json`、`practiceV1-param.xml`、车库改件码 `--kart-build`）统一由 `TrackKartCatalog`（`track_kart.py`）解析，引擎及搜索器内部不硬编码特定赛道或车辆 ID。
3. **严格 Scheme A 纯净性闸门**
   `verify` 及全部搜索晋级流程强制执行 Scheme A 三重准入：禁止引用外部作弊/参考路径、禁止空中起步（`airborne_starts == 0`）、撞墙与重撞控制（`max_wall_ticks` / `max_wall_drop_kmh`）、标准指法格式校验及官方 JS 0-ULP 验真。
4. **仿真器与策略模型彻底解耦**
   仿真器只消费物理按键动作、维护状态与观测缓冲；神经网络策略作为同设备可插拔的 `PolicyRuntime` 接入，推理与动作采样全程停留在 GPU 显存内，不绕行 CPU，也不把训练器代码耦合进核心引擎。

---

## 整体架构与模块地图

```mermaid
flowchart TD
    CLI["python -m gpu_engine (cli.py)\n11 个子命令 + --dry-run"] --> Search["搜索与优化层\nsearch.py / mab_greedy.py / frontier_explorer.py"]
    CLI --> Gate["官方 JS 0-ULP 闸门\njs_gate.py"]
    Search --> Engine["统一引擎封装\nKartCudaEngine (engine.py)"]
    Search -.->|"可选同设备策略"| Policy["PolicyRuntime 插件边界\npolicy.py / policy_actions.py"]
    Engine --> Catalog["赛道与车型目录\ntrack_kart.py"]
    Engine --> Native["首选后端: CUDA C++ Megakernel\nbench/gpu/cuda_native/"]
    Engine --> Triton["自动回退后端: Triton GpuVecEnv\nbench/gpu/m4/"]
    Native --> ObsPack["动态机关/滑轨/移动路面/传送门/陷阱打包\nobstacles_pack.py + kernels/obstacles.cuh"]
```

### `gpu_engine/` 模块职责

| 文件 | 职责说明 |
| --- | --- |
| `__init__.py` | 公开 API 导出入口（引擎、目录、搜索算子、策略注册、`js_gate` 校验函数） |
| `__main__.py` / `cli.py` | 统一命令行入口 `python -m gpu_engine <子命令>`，支持全子命令纯 CPU `--dry-run` 预检 |
| `track_kart.py` | `TrackKartCatalog` 赛道/车型通用解析器、Scheme A 路径洁净检查（`assert_scheme_a_clean`）、动态机关资产探测 |
| `engine.py` | `EngineConfig`、`KartCudaEngine`、8ms 指法无损编解码（`load_seed_want_keys` / `export_8ms_fingering_json`）、轨迹体检（`profile_trajectory`）、三重准入闸门（`verify_triple_admission_gate`） |
| `js_gate.py` | 独立于 `rl/` 的官方 Node.js 0-ULP 重放校验器（`read_fingering_summary` / `verify_js_replay` / `run_official_js_zero_ulp_check`） |
| `policy.py` | 模型中立的 `PolicyRuntime` 协议、`PolicyDescription`、`register_policy_adapter` 与 `load_policy_runtime` 注册表 |
| `policy_actions.py` | 动作合法性掩码计算（如氮气保护、双喷/连喷约束），不依赖实验性训练器代码 |
| `search.py` | 统一 GPU 搜索算子库：`WindowOptimizer`、`MacroBeamSearcher`、`KuailaTransplanter`、`CornerRebuilder`、`HandoffCasher`、`BellmanDPSweeper` |
| `mab_greedy.py` | 地图/车型无关的多臂赌博机分段贪心精调器（支持 `key_edge_mutate`、`kuaila_rdown`、`rlink_chain`、`apex_rebuild`、`drag_boost_chain` 及 `HandoffCasher` 闭环兑现） |
| `frontier_explorer.py` | 零种子、零中线依赖的严格洁净前向边界探索器（支持回溯、空间/航向分箱、可选策略先验） |
| `tests/` | 108 项覆盖目录解析、无损编解码、搜索算子、边界探索、MAB 精调与 CLI 契约的单元测试 |

### 底层 GPU 后端目录

- **`bench/gpu/cuda_native/`**：单线程单环境寄存器常驻 CUDA C++ Megakernel、`SnapshotBank`、`CudaSearchOrchestrator` 及全套动态机关 GPU 移植。详见 [bench/gpu/cuda_native/README.md](../bench/gpu/cuda_native/README.md)。
- **`bench/gpu/m4/`**：Triton `GpuVecEnv`、场景三角网格与 4m XZ 网格资产缓存（`gpu_assets.py`、`track_meta.py`）、观测组装器（`k_obs.py`、`k_obs_rl.py`、`macro_obs_contract.py`）、有序事件回放（`ordered_events.py`）与赛道准入表（`blocklist.py`）。

---

## 环境依赖与双后端机制

### 依赖项

- **Python**：3.10+（推荐 3.11+；需安装支持 CUDA 的 PyTorch）
- **Node.js**：v20+（开启 `--verify-js` 或运行 `verify` 时调用官方 JS 物理校验需要）
- **原生 CUDA C++ 后端（`--backend cuda_native`，默认）**：
  - Linux / Colab：`nvcc`（CUDA 12.x / 13.x）+ `g++` + `ninja`
  - Windows：`nvcc` + MSVC（`cl.exe`）+ `ninja`
  - 若当前机器缺少 C++ 编译器或 `ninja`，请传入 `--backend triton`（或引擎在非严格模式下自动回退到 Triton）。

### 编译缓存与 0-ULP 强制标志

`cuda_native` 通过 `torch.utils.cpp_extension` + Ninja 进行 3-TU 并行增量编译：

- **默认缓存目录**：`${KART_CUDA_NATIVE_CACHE_DIR}`（未设置时优先 `${TRITON_CACHE_DIR}/kart_cuda_native`，否则系统临时目录 `/tmp/kart_cuda_native`）下的 `sm_<架构>_incremental/`。
- **强制 IEEE-754 0-ULP 标志**：`-O3 --fmad=false --prec-div=true --prec-sqrt=true`（严禁 `--use_fast_math` 或 FMA 收缩）。
- **CUDA 13 (`sm_120`, Blackwell) 编译耗时**：首次全量 3-TU 并行编译约 **50 秒**（静态核心 `kart_megakernel.cu` ~32s、障碍 rollout ~21s、障碍 step ~50s）；后续加载直接复用缓存 `.so`，耗时 <1 秒。

---

## Python API 快速上手

以下示例均在 `kart-train/webclone/` 目录（或将其加入 `PYTHONPATH`）下运行：

### 1. 初始化引擎并体检一条 8ms 指法轨迹

```python
from gpu_engine import (
    EngineConfig,
    KartCudaEngine,
    load_seed_want_keys,
    verify_triple_admission_gate,
)

# 1) 构造引擎（支持按赛道 ID / 车型 ID 自动解析）
cfg = EngineConfig(
    track="village_R01",
    kart=1636,
    laps=2,
    tick_ms=8,
    envs=1,
    backend="cuda_native",  # 无 MSVC/nvcc 时改为 "triton"
)
engine = KartCudaEngine(cfg)

# 2) 加载 8ms 指法 JSON 并在 GPU 上完整重放体检
wk = load_seed_want_keys("path/to/seed_8ms_fingering.json")
profile = engine.profile_trajectory(wk)
print(
    f"race_ms={profile['race_ms']}, wall_ticks={profile['wall_ticks']}, "
    f"heavy_slams={profile['heavy_slams']}, airborne_starts={profile['airborne_starts']}"
)

# 3) 运行三重准入 + 官方 JS 0-ULP 验收
gate = verify_triple_admission_gate(
    "path/to/seed_8ms_fingering.json",
    max_wall_ticks=0,
    run_js=True,
)
assert gate.passed and gate.js_zero_ulp, gate.reason
```

### 2. 纯 CPU 干跑预检（无需 GPU）

所有 CLI 命令与配置解析均可先在无 GPU 环境下验证赛道、车型、圈数、动态机关支持状态与 Scheme A 路径洁净性：

```bash
CUDA_VISIBLE_DEVICES="" python -m gpu_engine bench --track village_R01 --kart 1636 --dry-run
```

---

## PolicyRuntime 插件化策略接口

`gpu_engine/policy.py` 定义了模型中立的同设备推理协议，允许在不修改 CUDA 内核和搜索算法的前提下接入任意策略家族：

```python
from pathlib import Path
from typing import Mapping, Any
import torch
from gpu_engine.policy import (
    PolicyDescription,
    PolicyRuntime,
    register_policy_adapter,
    load_policy_runtime,
)

def load_my_policy(
    checkpoint_path: Path,
    device: torch.device,
    webclone: Path,
    checkpoint: Mapping[str, Any],
) -> PolicyRuntime:
    # 构建模型并放到 device，返回实现 PolicyRuntime 协议的实例：
    # - description: PolicyDescription (声明 adapter/obs_dim/action_dim/action_repeat 等)
    # - prepare_observations(engine_observer, parent_indices, states) -> None
    # - sample_actions_into(observations, temperatures, actions, mask_invalid_actions=...) -> None
    # - constrain_actions(observations, actions) -> None
    ...

register_policy_adapter("my_custom_policy", load_my_policy)
```

- 检查点在顶层或 `model_config` 中写入 `"policy_adapter": "my_custom_policy"` 即可被 `load_policy_runtime(path, device=..., webclone=...)` 自动发现。
- 内置兼容适配器名 `macro_ppo` 与 `rejoin_ppo`（依赖 `feat/rl-trainers` 分支提供的网络定义；未安装时会在加载阶段抛出清晰提示，不影响纯物理仿真与无策略搜索）。

---

## 统一 CLI 参考（11 个子命令）

统一入口：`python -m gpu_engine <子命令> [参数]`（工作目录：`kart-train/webclone/`）。

### 通用引擎参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--track` | `""` | 赛道 ID（如 `village_R01`）或 `.1s` 路径；提供 `--seed` 时自动推断 |
| `--kart` | `""` | 车型 `itemId`（如 `1636`）或 `systemKey`；提供 `--seed` 时自动推断 |
| `--kart-build` | `""` | 可选车库改件码 |
| `--laps` | `0` | 覆盖圈数（`0` 表示沿用赛道或种子默认圈数） |
| `--tick-ms` | `8` | 仿真拍长（毫秒） |
| `--backend` | `cuda_native` | `cuda_native` / `triton` / `cpu` |
| `--envs` | 因命令而异 | 并行 GPU 环境数 |
| `--verify-js` | `False` | 完赛路线晋级前强制执行官方 Node.js 0-ULP 校验 |
| `--dry-run` | `False` | 纯 CPU 校验配置并输出 JSON 计划，不申请 GPU |

### 子命令速查表

| 子命令 | 作用 | 默认 `--envs` | 典型用途 |
| --- | --- | --- | --- |
| `replay` | 在 GPU 上重放 8ms 轨迹并输出物理/空中/撞墙体检，可选重新导出指法 JSON | `1` | 核验已有轨迹在 GPU 引擎上的完赛毫秒与碰撞指标 |
| `verify` | 执行严格 Scheme A 三重准入闸门（`airborne==0`、撞墙上限、指法合法、JS 0-ULP） | — | 任何新纪录入库或提交榜单前的最终验收 |
| `bench` | 测试任意赛道 + 车型的 GPU 融合 rollout 吞吐（M env-ticks/s） | `8192` | 评测本机或云端 GPU 的仿真速度 |
| `frontier_explore` | 无种子、无参考中线的严格洁净前向边界探索 | `2048` | 从零开荒新地图，产出首条干净完赛路线或可续跑边界 |
| `beam` | 29 基元滚动时域宏动作束搜索（Receding-Horizon Macro Beam Search） | `8192` | 基于离散驾驶基元的快速路线探索 |
| `window` | 滑窗/扇区限幅与稀疏按键边沿微调优化器 | `4096` | 对已有完赛轨迹的局部时间窗口做精确边沿微调 |
| `kuaila` | 搓漂检测与对称 `#313` `repeat_down` 低滑移快拉移植器 | `2048` | 诊断慢漂段并生成更低滑移的快拉接力前缀 |
| `rebuild` | 基于纯几何最小曲率走线的弯道掉速诊断与复合弯重构器 | `2048` | 定位高损失弯道并重构入弯/出弯动作段 |
| `cash` | 三路闭环接力兑现器（Active-Track / RL-Sprint + Phase-Shift） | `512` | 将 `.npz` 局部加速前缀闭环兑现为全程更快的 0-ULP 完赛轨迹 |
| `dp` | N 扇区倒序 Bellman DP 扫描（可选保守价值集成三重防幻觉闸门） | `2048` | 从终点倒推逐扇区组合 `window`/`kuaila`/`rebuild`/`cash` 系统提速 |
| `mab_greedy` | 多臂赌博机驱动的分段贪心精调器（整合 5 类变异算子与闭环兑现） | `2048` | 对已有 PB 轨迹进行长时间自动弯道寻优与 0-ULP 晋级 |

### 典型命令行示例

```bash
# 1. 吞吐基准测试（任意赛道 + 车型）
python -m gpu_engine bench --track village_R01 --kart 1636 --envs 4096 --k-ticks 40 --backend cuda_native

# 2. 官方三重准入 + JS 0-ULP 验真
python -m gpu_engine verify --seed path/to/pb_8ms_fingering.json --max-wall-ticks 0

# 3. 零种子前向边界探索（可配合 --policy-ckpt 加速）
python -m gpu_engine frontier_explore \
  --track village_R01 --kart 1636 --laps 2 --tick-ms 8 \
  --backend cuda_native --envs 2048 --verify-js \
  --out-dir local/runs/frontier_v01

# 4. 对已有 8ms PB 执行分段贪心精调（mab_greedy）
python -m gpu_engine mab_greedy \
  --track village_R01 --kart 1636 --laps 2 --tick-ms 8 \
  --backend cuda_native --envs 2048 --verify-js \
  --seed path/to/seed_8ms_fingering.json \
  --work-dir local/runs/mab_polish \
  --iterations 100 \
  --max-wall-ticks 24 --max-segment-wall-ticks 8 --max-wall-drop 5.0

# 5. N 扇区倒序 Bellman DP 扫描（可叠加走线、RL/Rejoin 与价值集成检查点）
python -m gpu_engine dp \
  --track village_R01 --kart 1636 --laps 2 --tick-ms 8 \
  --backend cuda_native --envs 2048 --verify-js \
  --seed path/to/seed_8ms_fingering.json \
  --work-dir local/runs/bellman_dp \
  --num-sectors 16 --overlap-ticks 80
```

### `frontier_explore` 进程退出码契约

| 退出码 | 含义 |
| --- | --- |
| `0` | 全程完赛路线已通过官方 JavaScript 0-ULP 验收；`best_route_8ms.json` 为已认证最佳路线 |
| `1` | 运行期异常 |
| `2` | 命令行参数或配置错误（如 `--tick-ms` 非 `8`、`--filter-ticks` 非 `1`） |
| `3` | 已保存可复用的洁净前向边界，或产出了尚未经 JS 认证的全程候选（见 `candidate_finish_json`），未晋级为官方认证最佳路线 |
| `4` | 搜索结束但未获得可复用边界或完赛路线 |

同目录下的机器可读汇总文件 `frontier_summary.json` 同步记录 `status`、`finished`、`candidate_finished`、`frontier_ready` 与 `exit_code`。

---

## 赛道与动态机关物理覆盖范围

GPU 引擎与 `bench/gpu/cuda_native/obstacles_pack.py` 已覆盖 KartSim 完整赛道物理特性，并对未验证机关族采取 **fail-closed（拒绝静默错误仿真）** 原则：

- **静态几何与特殊路面**：4m XZ 网格射线与 SAT OBB 碰撞、加速带/跳台/集气带消费器、沙地/冰面/泥地摩擦系数、双喷/连喷/氮气/Exceed/集气槽与救援状态机。
- **动态障碍与碾压机关**：PRS 动画节点层级（四元数/单轴/欧拉旋转、平移/缩放插值、V8 fdlibm `sin`/`cos`）、每拍双缓冲三角形快照、运动速度向量传递与碾压压扁响应。
- **移动路面（Moving Roads）**：支持动态变换父节点的移动路面射线、OBB 碰撞与表面速度耦合。
- **3D 滑轨（Rails）**：解析权威 `rail.bml` 配置，完整支持滑轨捕获、样条巡航姿态、漂移喷气与脱离着陆状态机。
- **传送门（`warpnext`）**：标准传送与接滑轨落地状态机及逐位快照支持。
- **动态触发器与道具陷阱（Hazards）**：缩放/事件重力触发器（含 3000ms 重装锁存）、水苍蝇/地雷/香蕉皮/力场区等陷阱扫描与挣脱规则。

---

## 测试与 0-ULP 校验

在 `kart-train/webclone/` 目录下运行：

```bash
# 1. gpu_engine 单元测试（108 项，不依赖 rl/ 实验模块）
python -m unittest discover -s gpu_engine/tests -p "test_*.py"

# 2. cuda_native 契约、ABI、动态机关与主机 0-ULP 校验（84 项）
python -m unittest discover -s bench/gpu/cuda_native -p "test_*.py"

# 3. m4 观测投影与宏观测契约单测
python -m unittest bench/gpu/m4/test_macro_obs_contract.py bench/gpu/m4/test_obs_projection_and_fp32.py

# 4. 需要 CUDA GPU 的端到端 0-ULP 与多车多图对齐测试
python -m unittest bench/gpu/m4/test_gpu_engine.py bench/gpu/m4/test_multi_kart_map_parity.py
```

---

## 常见问题与与 RL 分支的关系

- **Windows 本机提示缺少 `cl.exe` 或 `ninja` 怎么办？**
  `cuda_native` 需要本地 C++ 编译器与 Ninja；Windows 未装 VS Build Tools 时，使用 `--backend triton` 即可直接在 CUDA GPU 上以 0-ULP 运行全部引擎功能。
- **为什么 RL 训练脚本不在本分支？**
  本分支（`pr/gpu-engine`）专注于稳定、独立、零耦合的 GPU 仿真与搜索核心。配套的 GPU 加速 RL 训练器（Macro-PPO、Rejoin 纠偏、保守价值集成与 `live/` 高频驾驶支持）位于独立叠层分支 `feat/rl-trainers`（详尽中文文档见 `kart-train/webclone/rl/README.md`），通过 `PolicyRuntime` 与本引擎对接。由于近期 Colab 高配 GPU 算力紧缺且难抢，大规模多图训练与极限收敛留待后续算力充裕时持续完善。
