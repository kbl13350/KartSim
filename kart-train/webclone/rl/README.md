# GPU 加速强化学习训练体系（`webclone/rl`）

本目录在 `gpu_engine`（`pr/gpu-engine`）之上构建了完整的 **GPU 同设备强化学习训练、目标条件化纠偏（Rejoin）、保守价值集成、搜索-RL 闭环接力、Repeat-Action 蒸馏及 `live/` 离线驾驶接入** 体系。

> **当前阶段与算力说明**
> 本分支（`feat/rl-trainers`）的端到端训练链路、检查点导出、`gpu_engine` 闭环搜索接力（`mab_greedy` / `dp` / `cash`）、`live/` 高频驾驶驱动以及官方 JavaScript **0-ULP** 验真闸门均已在真实 GPU 上跑通验证。由于近期 Colab 高配 GPU（A100 / G4）算力紧缺且较难抢到连续机时，跨全图库的大规模超参扫参与极限收敛调优尚未全部铺开，留待后续算力充裕时持续完善；核心 GPU 仿真与搜索引擎（`pr/gpu-engine`）可独立合入与使用，不依赖本目录的实验性训练器。

---

## 目录

1. [端到端训练与搜索协同流水线](#端到端训练与搜索协同流水线)
2. [核心模块与文件清单](#核心模块与文件清单)
3. [观测空间、动作空间与网络架构](#观测空间动作空间与网络架构)
4. [训练脚本详尽用法与推荐配置](#训练脚本详尽用法与推荐配置)
   - [4.1 纯几何最小曲率走线生成（`build_min_curv_raceline.py`）](#41-纯几何最小曲率走线生成build_min_curv_racelinepy)
   - [4.2 宏动作 GPU PPO 主训练器（`train_macro_ppo.py`）](#42-宏动作-gpu-ppo-主训练器train_macro_ppopy)
   - [4.3 目标条件化 Rejoin 纠偏策略（`train_rejoin_policy.py`）](#43-目标条件化-rejoin-纠偏策略train_rejoin_policypy)
   - [4.4 保守价值集成与三重防幻觉闸门（`v23_conservative_value.py`）](#44-保守价值集成与三重防幻觉闸门v23_conservative_valuepy)
   - [4.5 弯道掉速物理审计（`audit_corner_bleeding.py`）](#45-弯道掉速物理审计audit_corner_bleedingpy)
   - [4.6 Repeat-Action 蒸馏与 `live/` 浏览器司机导出（`repeat_distill.py`）](#46-repeat-action-蒸馏与-live-浏览器司机导出repeat_distillpy)
5. [Scheme A 纯净性约束与官方 JS 0-ULP 闸门](#scheme-a-纯净性约束与官方-js-0-ulp-闸门)
6. [与 `gpu_engine` 的解耦对接方式](#与-gpu_engine-的解耦对接方式)
7. [测试与验证清单](#测试与验证清单)

---

## 端到端训练与搜索协同流水线

```mermaid
flowchart LR
    R["1. 纯几何走线\nbuild_min_curv_raceline.py"] --> P1["2. 宏动作 PPO\ntrain_macro_ppo.py\n(16ms -> 8ms ar6)"]
    P1 -->|"自产 0-ULP PB JSON"| P2["3. Rejoin 纠偏策略\ntrain_rejoin_policy.py\n(135维 8ms 8头)"]
    P1 -->|"自产 0-ULP 轨迹"| P3["4. 保守价值集成\nv23_conservative_value.py\n(K=4 Randomized Priors)"]
    P1 --> S["5. GPU 搜索精调闭环\npython -m gpu_engine\nmab_greedy / dp / cash"]
    P2 --> S
    P3 --> S
    R --> S
    S -->|"--verify-js 0-ULP"| PB["认证 8ms 指法 PB\n(Scheme A 纯净)"]
    PB -.->|"Exit Feedback / SIL 反哺"| P1
    PB -.->|"Repeat-Action 蒸馏"| LIVE["6. live/ 浏览器离线司机\nrepeat_distill.py + live-driver.ts"]
```

---

## 核心模块与文件清单

### 训练器与策略网络（`webclone/rl/`）

| 文件 | 职责说明 |
| --- | --- |
| `train_macro_ppo.py` | GPU 同设备 On-Policy PPO 主训练器：支持 `16ms`（`action_repeat=2`）与 `8ms`（`action_repeat=1`, `--target-8ms-profile`）、自产 PB 引导的 PBRS/Go-Explore、自模仿学习（SIL / AWR + KL 回滚）、Teacher KL 门控退火、Exit-Feedback 闭环反哺 |
| `v22_macro_transformer.py` | 共享网络与 ABI 定义：17-Token `MacroTransformerSimBaActorCritic`（默认 ~4.65M / lite ~1.22M）与 `SimBaActorCritic`（默认 ~4.34M / lite ~1.13M）、`independent` / `ar6` 自回归多头、严格 FP32 Critic 与 `RunningObsNorm` |
| `train_rejoin_policy.py` | 135 维 8ms 8 头目标条件化 Rejoin 纠偏策略训练器：从自产 0-ULP PB 构造状态扰动与前瞻目标，训练短视界回轨/冲刺接力网络，专供 `gpu_engine` 搜索分叉后闭环回归 |
| `v23_conservative_value.py` | 123 维 K=4 保守剩余时间价值集成（Osband Randomized Priors，冻结先验 `alpha_prior = 15.0 ms`）+ 三重防幻觉闸门 + 在线分层校准（`V23ValueCalibrationStats`） |
| `v18_chunk_policy.py` | V18 4 步动作分块（`K=4`, 32ms）+ 因果 1D-Conv 时序策略网络与滑窗时间集成（`TemporalEnsembleState`），与 `live/live-policy.ts` 保持 FP32 对齐 |
| `build_min_curv_raceline.py` | 100% 纯几何 TUMFTM 最小曲率闭环走线求解器（仅基于赛道几何，零外部参考轨迹） |
| `audit_corner_bleeding.py` | 纯 CPU Node.js 逐弯物理掉速审计工具：定位慢漂、撞墙掉速、集气与氮气浪费弯段 |
| `repeat_action.py` / `repeat_distill.py` | `kart-action-repeat-v2` 高频重复按键动作编码、从授权原始边沿轨迹蒸馏策略与导出部署权重 |
| `training_gate.py` | 训练阶段验收与 JS 重放桥接层（复导出 `gpu_engine.js_gate` 的官方 0-ULP 校验接口，避免重复实现） |
| `action_space.py` / `fingering.py` / `model_import.py` / `train.py` | 动作编解码、标准指法读写、模型导入与通用训练入口扩展 |
| `gpu-live-blocklist.json` / `kart-profiles.ts` | GPU 实时仿真准入清单与车辆参数导出脚本 |

### `live/` 联动改动（`webclone/live/`）

| 文件 | 职责说明 |
| --- | --- |
| `repeat-action.ts` / `repeat-policy.ts` | 浏览器端 `repeat-action` 状态解码与策略推理模块 |
| `export_policy.py` / `live.py` | 导出支持 `repeat-action` 与新策略格式的离线驾驶权重包 |
| `live-driver.ts` / `live-policy.ts` / `live-observe.ts` / `live-hook.ts` / `live-ref.ts` / `live-trajectory.ts` | 离线游戏司机接入高频重复动作推理、观测对齐与边界空指针防护 |
| `test-repeat.ts` / `test-live-driver.cjs` / `test_live.py` | 针对 `repeat-action` 与 `live-driver` 的 TypeScript / Node / Python 回归测试 |

---

## 观测空间、动作空间与网络架构

### 1. 122 / 123 / 124 维 17-Token 语义观测契约（`v22_macro_transformer.py`）

基础观测 `V22_OBS_DIM = 122`（`float32`）按零重叠、零遗漏重排为 16 个语义 Token + 1 个可学习 `[STRAT]` 策略 CLS Token（共 17 个 Token）：

| Token 组 | 维度 | 物理含义 |
| --- | --- | --- |
| `T0` 运动学 | 22 维（`[0:13] + [38:43] + [106:110]`） | 车体速度、局部三轴速度、滑移角、角速度、姿态与贴地状态 |
| `T1` 氮气与漂移经济 | 35 维（`[13:33] + [86:94] + [115:122]`；开启 `--obs-include-one-drift` 时 +1 维 → 36 维） | 集气进度、氮气槽/激活态、瞬喷/双喷窗口、Exceed 能量与连漂状态 |
| `T2` 墙体与路肩激光雷达 | 12 维（`[79:86] + [110:115]`） | 12 路 GPU 射线墙距探测 |
| `T3` 上拍动作记忆 | 5 维（`[33:38]`；开启 `--obs-include-raw-steer` 时 +1 维 → 6 维） | 上一决策步按键与原始转向符号 |
| `T4..T15` 前瞻路点 | 12 × 4 = 48 维（`[43:79] + [94:106]`） | 固定距离 `(8, 16, 26, 38, 52, 68, 86, 108, 134, 165, 200, 245)` 米处的 12 个前瞻路点 |

- **123 维**（`--obs-include-raw-steer`）：追加 `raw_steer_sign`，供 8ms 精控与保守价值网络使用。
- **124 维**（`--obs-include-raw-steer --obs-include-one-drift`）：追加 `one_drift` 标志。
- **135 维**（`train_rejoin_policy.py`）：在 123 维基础上追加 12 维目标条件化相对状态（相对目标横向偏移、航向角差、速度差、剩余距离/时间等）。

### 2. 动作头模式

- **6 头模式（默认）**：`[left, right, drift, nitro, exceed, sboost_tap]`，支持 `direct` / `toggle` 两种按键模式，原生允许 `L+R` 叠加。
- **8 头模式（`--enable-rdown-head`）**：额外增加 `[rdown_l, rdown_r]` 快拉/对称下拉控制头，可配合 `--rdown-sustained-2x8ms` 适配 16ms 跨拍保持。
- **解码模式**：
  - `--head-mode independent`：各 Bernoulli 动作头条件独立采样；
  - `--head-mode ar6`：自回归顺序条件化采样（捕获转向、漂移、喷气、快拉之间的强联合依赖，推荐用于 8ms 精细控制）。

### 3. 严格 FP32 Critic

无论训练是否启用 `--bf16` 混合精度，`MacroTransformerSimBaActorCritic` 与 `SimBaActorCritic` 内部均对 Critic 分支强制 `autocast(enabled=False)` 并以纯 `float32` 投影计算价值，避免 5,500+ 步长视界下的低精度数值漂移。

---

## 训练脚本详尽用法与推荐配置

以下命令默认在 `kart-train/webclone/` 目录运行。

### 4.1 纯几何最小曲率走线生成（`build_min_curv_raceline.py`）

仅依据赛道资产目录求解闭环最小曲率走线，供 `train_macro_ppo.py`、`gpu_engine rebuild` / `dp` / `mab_greedy` 使用：

```bash
python rl/build_min_curv_raceline.py \
  --track village_R01 \
  --ds-m 1.6 \
  --margin-m 0.75 \
  --out-json local/reports/village_R01_raceline.json \
  --out-npz local/reports/village_R01_raceline.npz
```

### 4.2 宏动作 GPU PPO 主训练器（`train_macro_ppo.py`）

**阶段 A：从零起步 / 16ms 宏动作训练（快速学会跑完并收敛主体走线）**

```bash
python -u rl/train_macro_ppo.py \
  --track village_R01 --kart 1636 --laps 2 \
  --env-backend cuda_native --envs 2048 --eval-envs 64 \
  --arch macro_transformer --model-preset default --head-mode ar6 \
  --action-repeat 2 --key-mode toggle \
  --enable-rdown-head --obs-include-raw-steer --obs-include-one-drift \
  --bf16 --pure-time-reward \
  --heavy-wall-slam-kmh 5.0 --pb-max-wall-drop-kmh 5.0 \
  --out-dir local/runs/macro_ppo_stageA
```

**阶段 B：8ms 精细微调（`--target-8ms-profile` + Teacher KL 门控退火 + 自产 PB 引导）**

```bash
python -u rl/train_macro_ppo.py \
  --target-8ms-profile \
  --track village_R01 --kart 1636 --laps 2 \
  --env-backend cuda_native --envs 2048 --eval-envs 64 \
  --arch macro_transformer --model-preset default --head-mode ar6 \
  --init-from local/runs/macro_ppo_stageA/best.pt \
  --teacher-ckpt local/runs/macro_ppo_stageA/best.pt \
  --teacher-kl-coef 0.05 --teacher-kl-anneal-rounds 80 --teacher-eval-gated \
  --ref-pb-json local/runs/macro_ppo_stageA/best_pb_8ms.json \
  --seed-sil --sil-mode awr --sil-rollback \
  --bf16 --out-dir local/runs/macro_ppo_stageB_8ms
```

关键稳定性护栏参数：
- `--freeze-obs-norm` / `--auto-critic-warmup-rounds`：跨阶段切换或精调时防止观测归一化漂移与 Critic 冷启动破坏策略；
- `--assert-rollout-parity`：首轮检查未更新参数下的 log-prob / value 复现误差（容差 `1e-5` / `1e-4`）；
- `--sil-max-kl` / `--sil-max-policy-age` / `--sil-rollback`：防止过时或偏移过大的 SIL 样本拉崩在线策略；
- `--exit-feedback-dir`：定时扫描 `gpu_engine` 搜索器产出的更优弯道出口，形成「搜索 → RL 吸收 → 搜索再突破」正循环。

### 4.3 目标条件化 Rejoin 纠偏策略（`train_rejoin_policy.py`）

以自产 0-ULP 8ms PB 为参考，训练在局部状态扰动（横向偏移、航向角差、车速差、滑移差、集气差）后快速闭环回归主线的 135 维 8ms 8 头策略：

```bash
python -u rl/train_rejoin_policy.py \
  --ref-pb-json local/runs/macro_ppo_stageB_8ms/best_pb_8ms.json \
  --track village_R01 --kart 1636 --laps 2 \
  --backend cuda_native --envs 2048 --rounds 400 \
  --preset default --bf16 \
  --init-from-rl local/runs/macro_ppo_stageB_8ms/best.pt \
  --out-dir local/runs/rejoin_8ms
```

产出的 `best.pt` 可直接通过 `--rejoin-ckpt` 传给 `gpu_engine cash`、`gpu_engine dp` 和 `gpu_engine mab_greedy`，用于把局部弯道快拉/重构的领先优势闭环兑现为全程更快的 0-ULP 完赛轨迹。

### 4.4 保守价值集成与三重防幻觉闸门（`v23_conservative_value.py`）

该模块为 `gpu_engine dp` 提供残余完赛时间估计 $J_k(s)$（毫秒，越小越快）及分布外不确定性 $\sigma_J(s)$：

1. **Randomized Priors（$K=4$）**：
   $$J_k(s) = T_{\text{self\_best}}(p(s)) + \Delta f_k^\theta(s) + \alpha_{\text{prior}} f_k^{\text{prior}}(s),\quad \alpha_{\text{prior}} = 15.0\text{ ms}$$
   冻结随机先验头在分布内会被训练抵消（$\sigma_J \to 0$），在分布外保持发散（$\sigma_J > 18\text{ ms}$）。
2. **保守增益下界（LCB on Gain）**：
   $$\Delta V_{\text{LCB}}(s) = (\mu_J(s_{\text{ref}}) - \mu_J(s)) - \beta \sigma_J(s),\quad \beta = 1.5$$
3. **三重防幻觉闸门（`score_candidates_with_triple_gate`）**：
   - **闸门 1（运动学预检）**：物理时间差 `dt_kin_ms < -3.0 ms` 直接否决；`sigma_J > 10.0 ms` 且 `dt_kin_ms < +2.0 ms` 直接否决。
   - **闸门 2（不确定性熔断与限幅）**：`sigma_J > 18.0 ms` 时价值加分清零，否则限幅在 `[-25.0, +25.0] ms`（默认权重 `w_val = 0.25`）。
   - **闸门 3（真实完赛在线校准）**：仅 0-ULP 真实完赛样本进入 `online_calibrate_step`（Bootstrap 掩码 `Bernoulli(0.75)` + Huber 校准）及按进度/车速/横偏分桶的 `V23ValueCalibrationStats`。

### 4.5 弯道掉速物理审计（`audit_corner_bleeding.py`）

对自产 8ms 指法 JSON 执行纯 CPU Node.js 逐弯审计，输出结构化掉速报告：

```bash
python rl/audit_corner_bleeding.py \
  --fingering local/runs/macro_ppo_stageB_8ms/best_pb_8ms.json \
  --track village_R01 --kart 1636 \
  --out local/reports/corner_bleeding_audit.json
```

### 4.6 Repeat-Action 蒸馏与 `live/` 浏览器司机导出（`repeat_distill.py`）

从显式授权的原始边沿轨迹数据集蒸馏 `kart-action-repeat-v2` 策略，并导出供 `live/live-driver.ts` + `live/repeat-policy.ts` 加载的部署文件：

```bash
# 1. 训练蒸馏模型
python rl/repeat_distill.py train path/to/raw_edge_dataset.pt local/runs/repeat_v2/ckpt.pt \
  --steps 20000 --batch 512 --hidden 256 --lr 3e-4

# 2. 导出 live 推理权重
python rl/repeat_distill.py export local/runs/repeat_v2/ckpt.pt local/runs/repeat_v2/export.json \
  --metadata path/to/metadata.json
```

---

## Scheme A 纯净性约束与官方 JS 0-ULP 闸门

所有训练器、Rejoin、价值集成与导出工具统一遵守 **STRICT Scheme A** 规范：
- **零外部作弊输入**：`assert_scheme_a_path` / `assert_scheme_a_clean` 拒绝任何外部非自产参考路径。
- **物理洁净控制**：默认开启落地四轮氮气护栏（`--grounded-boost-guard`）、重撞墙掉速上限（`--heavy-wall-slam-kmh` / `--pb-max-wall-drop-kmh`）与零空中起步检查。
- **官方 JS 0-ULP 验真**：通过 `rl/training_gate.py`（底层直接委托 `gpu_engine/js_gate.py`）调用 Node.js 官方 `KartEnv` 验证完赛毫秒、救援次数、偏离拍与最大位置误差 `maxPosErr == 0`。

---

## 与 `gpu_engine` 的解耦对接方式

- `gpu_engine` 不硬依赖 `rl/`；当用户在同一环境中启用本分支并传入 `--rl-ckpt`、`--rejoin-ckpt` 或 `--policy-ckpt` 时，`gpu_engine/policy.py` 根据检查点元数据自动匹配内置适配器名 `macro_ppo` 或 `rejoin_ppo`，在 GPU 同设备上执行观测准备与动作采样。
- 若未来新增全新策略架构，只需在检查点中写入 `"policy_adapter": "<adapter_name>"` 并通过 `gpu_engine.register_policy_adapter(...)` 注册加载器即可，无需修改 `gpu_engine` 或 `cuda_native` 核心代码。

---

## 测试与验证清单

在 `kart-train/webclone/` 目录下运行全部 RL 与 `live/` 回归测试：

```bash
# 1. RL 全部新增与扩展单元测试（11 个测试文件）
python -m unittest \
  rl/test_macro_ppo.py \
  rl/test_min_curv_raceline.py \
  rl/test_ordered_events.py \
  rl/test_pbrs_and_guards.py \
  rl/test_ppo_stability_guards.py \
  rl/test_rejoin_policy.py \
  rl/test_rejoin_value_calibration.py \
  rl/test_repeat_action.py \
  rl/test_rl_upgrades.py \
  rl/test_train_device.py \
  rl/test_training_pipeline.py

# 2. live/ 驱动与 repeat-action 测试
python -m unittest live/test_live.py
node live/test-live-driver.cjs
```
