# GPU tick engine — batch interface and learner handoff

Status (2026-12-02 evening): the batched single-context GPU live adapter
(`m4/gpu_live_server.py` + `m4/gpu_batch.py`, KRL1) is wired to PPO. Physics,
ray generation, nearest-hit search and payload assembly run on the GPU; action
decode, reward, route and observation stay on the CPU control layer. The live
path is bit-exact on `village_I04` (360/360 substeps) and the trace-staged
frame path still matches the JS hash (200/200). See "GPU live training path".

## What is bit-exact

The GPU engine reproduces the JS `KartEnv` substep, not an approximation. The
last validated runs compare the full body state after every frame:

| trace | frames | trajectory hash |
|---|---|---|
| `village_I04` cruise | 200 / 200 | `413bbfbc…b448155d` |
| `mine_R01` harsh | 200 / 200 | `3683ff58…6c0c21c41b86` |
| `village_I04` harsh (first 200) | 200 / 200 | `a13eb5dc…f5cc57d` |

Control-layer gates (`--gate-frame-pre --gate-frame-end --gate-post-frame`)
report 0 failing frames on all three.

## Throughput

One frame is 8 substeps of `0.00200000009 s`. At 256 environments:

| metric | value |
|---|---|
| frame wall time | 4.0 ms |
| end-to-end | 63.5k env-frames/s |
| end-to-end | ≈508k env-substeps/s |
| pure GPU substeps (no host layer) | 1.33M env-substeps/s |
| GPU substep time | 1.53 ms/frame |
| control layer (pre + end + post + keys) | 0.7 ms/frame |
| D2H/H2D + per-row transient reset | 1.8 ms/frame |

Run-to-run the batch number is 62–64k env-frames/s (62.4k on the last
measurement), so treat 63.5k as the typical case, not a guaranteed floor.

The 508k figure is the number the PPO side has to absorb. The remaining
11-call D2H merge was deliberately not done: it would buy little and the
version is frozen for correctness.

## GPU live training path (2026-12-02)

`m4/gpu_live_server.py` is the KRL1 server to put in `KART_ENV_SERVER`; it is
also what `webclone/rl/stress_train.py --server-command ...` drives.

| piece | implementation |
|---|---|
| physics / rays / queries | `m4/live_device.py`, `m4/k_live.py`, `m4/ray_grid.py` on one CUDA context |
| frame graph | eight 2 ms substeps captured as one CUDA Graph, replayed once per 16 ms frame |
| host sync | one packed D2H (`m4/k_pack.py`); no per-substep `.item()` |
| action/reward/route | scalar CPU control layer, identical to `m4/rl_ref.py` |
| observation | batched NumPy lidar (`m4/obs_batch.py` + `m4/ray_grid.py`) |

4 environments, `village_I04`, `repeat=2`, 8-second random-policy bench:

| metric | old scalar `rl_server.py` | GPU live |
|---|---|---|
| server batch | 212.8 ms | 13.4–14.2 ms |
| env-decisions/s | 17.9 | 281–298 |
| ratio | 1× | ≈16× |

Per-batch breakdown of the GPU live path (4 envs, two frames per decision):

| stage | ms/batch |
|---|---|
| physics (`sync_to_host` wait + packed D2H) | 5.86 |
| observation lidar | 4.49 |
| vehicle/route sync | 1.77 |
| control (pre/end/post/keys) | 0.77 |
| finish/reset | 0.27 |
| **step total** | **13.4–14.2** |

9-minute real PPO soak (1 worker × 4 envs, rollout 16, `repeat=2`, RTX 5060 Ti):

| metric | value |
|---|---|
| decisions | 99,904 in 557.5 s |
| E2E fps | mean 199.1, min 43, max 238 |
| sim / update share | 82.1% / 9.4% |
| GPU utilization | 32.3% mean, 48% peak |
| process-tree CPU | 100% mean (one core total, 12 processes) |
| machine CPU | 7–22% |
| RSS | 4.15 GB plateau from t≈211 s to t≈554 s |
| GPU memory | 1.34–1.52 GB |

Correctness gates for this path:

| gate | result |
|---|---|
| `check_live_gpu.py` (village_I04, 360 substeps, skip 3 OBB frames) | 360/360 exact |
| `run_frame.py --frames 200 --gate-post-frame` | 200/200 exact, JS hash identical |
| `check_collision/check_gauge/check_pre/check_terrain` | all exact |
| batched lidar vs scalar `_observe_rays_one` | max diff 0.0 |

The first live-gate bug was a payload bug: `build_payload_kernel` reconstructed
every wheel contact point from the body centre instead of the generated wheel
ray origin. Flat ground hid it; on a cambered surface the right wheels differed
by 1 ulp. It now uses the per-wheel `main_o/main_m` ray. The second fix was the
special-road probe: the HW initial probe is `-2 * half_up`, not `-10`.

### Map coverage

Two different paths must not be conflated:

| path | maps | dynamic obstacles / rails |
|---|---|---|
| default `train.py` (`node env-server.mjs`) | all 299 `trainable:true` rows in `webclone/rl/maps.json` | full JS `KartEnv`: `obstacle-scene.ts` updates moving obstacles; rails/triggers/events run as in the page |
| GPU live `m4/gpu_live_server.py` | `village_I04` live; `mine_R01` only through the trace gate | static collision mesh only |

The "81 newly admitted maps" are the exact set added to `trainable` by commit
`1dc898c` (maps whose only blocker was a moving obstacle). They contain 506
moving obstacles; 10 of them also carry rail triangles:

```
beach_I01, beach_I02, beach_R01, brodi_I01, brodi_R02, china_R02, china_R02_rvs,
china_R04, china_R04_rvs, desert_I06, factory_I06, factory_I07, factory_R01,
factory_R03, forest_I06, forest_R06, gold_R02, ice_I06, jurassic_I01,
jurassic_R01, jurassic_R03, mechanic_I01, mechanic_R01, mine_I04, moonhill_I02,
moonhill_I02_rvs, moonhill_I04, moonhill_I04_rvs, moonhill_I05,
moonhill_I05_rvs, nemo_C02, nemo_R02, pirate_I02, pirate_I02_rvs, pirate_I04,
pirate_I04_rvs, steam_R01, sword_I02, tomb_I03, tomb_I04, transFormer_R02,
village_A07, village_I12, wkc_R09, world_I02, world_I05, world_R03, world_R06,
mine_I06, camelot_R01, fengshen_I04, northeu_I10_kd, village_I15, china_R09,
village_I14, village_R13, village_R14, maple_I02, nymph_I04, abyss_R04,
maple_I01, maple_I03, ice_I08, god_R01, olympos_I02, camelot_R03, olympos_R02,
olympos_I01, camelot_I03, camelot_I02, camelot_I01, abyss_R05, abyss_I01,
god_I01, god_I03, mine_I08, mine_R07, ice_I11, tomb_R06, tomb_I10, tomb_R07
```

`gpu/dump_scene.ts` exports only `world.surface.triangles` + the 4 m cell grid
and the per-triangle `surface` / `rail` string attributes. It does **not**
export `ToMovableObject` state, obstacle transforms, event triggers, moving
platforms or `triggerPhase` state. `m4/live_queries.Scene` is static and
`LiveQueryStream` always reports `obstacle=False`.

Consequences for the GPU live path:

- Static friction surfaces are covered: `dirt`, `slip` (ice), `DFx.y` road
  drag (already validated).
- Moving obstacles would be **silently ignored** by the static mesh (the car
  can pass through them). The blocklist prevents every known such map from
  reaching this path; an unlisted new map must be triaged first.
- Rails are only latched on entry (`motionMode=1`); rail path following is not
  implemented. 21 trainable maps carry rail triangles.
- Warp/teleport (`warpnext`), moving roads, scripted events and `triggerPhase`
  consumers are not implemented.
- Training-only virtual walls are static boxes exported by the 3D section
  viewer (`webclone/rl/virtual-walls/*.json`). They add collision triangles to
  the dump and the JS `KartEnv`; they are not loadable by the real game driver
  and do not make dynamic mechanics safe.
- Missing scene assets fail loudly at startup, and every known map with
  unsupported mechanics fails loudly through the blocklist. An unlisted map
  can still produce physics that is not the game's, so new maps must be
  checked against the live-path gate before use.

GPU live-path blocklist: `webclone/rl/gpu-live-blocklist.json` contains the 81
maps above plus every map with `railTriangles > 0` (92 unique tracks at HEAD).
`m4/blocklist.py::assert_supported()` is called at process start by both
`gpu_live_server.py` and `rl_server.py`; a blocked map exits with
`GPU live path refuses map <id>: ...` instead of silently training on a
different world. Example: `world_R06` exits because it is both in the 81 and
carries rail triangles. Training does not sample maps randomly: `--map` selects
one track per run, so this is a launch-time guard.

## Python API surface

`m4/run_frame.py` owns the engine. The usable pieces today:

```python
state = LiveDevice(trace, scene, envs)      # SoA buffers on the GPU
graph = state.capture_one()                 # 8-substep frame in one CUDA Graph
state.prepare_substep()                     # live ray generation + query + payload
state.substep(0)                            # one 2 ms substep
graph.replay() / state.run_frame()          # whole frame
host = state.sync_to_host()                 # one packed D2H
...edit host rows...
state.upload_control(host, vehicles)        # H2D of numbers/flags/gravity
```

`sync_to_host()` returns persistent NumPy views (no per-frame allocation):

| key | shape | dtype | content |
|---|---|---|---|
| `num` | `(envs, 90)` | float64 | every JS runtime number |
| `flg` | `(envs, 34)` | int64 | every JS runtime flag |
| `pos` / `vel` / `ang` | `(envs, 3)` | float32 | body state |
| `fwd` / `up` | `(envs, 3)` | float32 | body basis |
| `gravity` / `special` | `(envs, 3)` | float32 | frame gravity, special normal |
| `grounded` | `(envs,)` | bool | wheel contact |
| `surface` | `(envs,)` | int32 | surface code (see `SURFACE_CODES`) |

Rows are bound once with `attach_rows()`; the scalar control layer writes
directly into `num` / `flg` and never rebuilds runtime objects.

## Actions

The learner's five heads are `[4, 3, 2, 2, 2]` (`steer`, `accel`, `drift`,
`boost`, `exceed`), encoded to 0..95 by `rl/action_space.py`. In the engine an
action becomes seven key booleans via `physref.keys_for(action)`:

| key | source |
|---|---|
| `left` / `right` | steer 1/2, or both for 3 |
| `up` / `down` | accel 1/2 |
| `drift` | drift = 1 |
| `boost` | boost = 1 |
| `exceed` | exceed = 1 |

Each environment owns a `PageInput`, which applies edge-triggered key changes
into the 90-number runtime row (the same dispatcher as `KartEnv.applyKeys`).
The scalar control layer then computes the per-frame derived inputs.

## What the current batch runner is, and is not

`run_batch()` is a deterministic replay harness, not a training environment:

- every environment replays the *same* recorded trace and the *same* recorded
  actions (`trace["actions"][frame // 2]`);
- wheel-ray and OBB results are the recorded `trace["substeps"][i]["queries"]`,
  staged into per-substep buffers;
- 256 "environments" are replicas of one initial state, used to measure and
  validate the batched datapath;
- there is no episode reset, reward, termination or observation assembly in
  this path.

That is why it can validate bit-exactness and throughput, and why it cannot
drive a policy yet.

## Contract for the PPO adapter

The learner (`webclone/rl/train.py`) expects:

| item | value |
|---|---|
| observation | 82 × float32 (`kartrl.ts` `observe()`) |
| action | 5 heads `[4, 3, 2, 2, 2]`, id 0..95 |
| decision period | `repeat` frames, default 2 (32 ms) |
| tick | `0.016 s` |

Observation blocks (`CAR_DIM = 33`):

| indices | count | content |
|---|---|---|
| 0–13 | 14 | speeds, yaw, body basis, steering, drift, gauges |
| 14–21 | 8 | physics-state one-hots, animation slot, instant-accel |
| 22–25 | 4 | charger state |
| 26 | 1 | start-frame flag |
| 27–31 | 5 | previous action |
| 32 | 1 | airborne |
| 33–57 | 25 | `N_GATES = 5` gates × 5 |
| 58–79 | 22 | 11 rays × (distance, drop) |
| 80–81 | 2 | finish context |

### Minimum adapter shape

1. `reset(env_ids, start_state)` — write the initial body/runtime/wheel rows
   into the GPU buffers and reset the per-row transients (`refresh_rows`
   already does the transient part).
2. `queries(env_ids, frame)` — fill the per-substep ray/OBB staging buffers
   from the live scene. The M3 kernels (`m3/query.py`) already implement the
   ray and OBB primitives; this is the missing wiring, not new physics.
3. `step(actions)` — encode actions with `keys_for`, run `PageInput` dispatch
   + `vec_frame_pre`, replay the graph, `sync_to_host`, then `vec_frame_end`
   and `vec_post_frame`.
4. `observe(env_ids)` — assemble the 82 floats from the host rows and the
   route/gate metadata.

### Known gaps to close before PPO

- `run_batch()` action source is the recorded trace; replace with the policy
  action per environment and per decision frame.
- Live ray queries are proven bit-exact
  (`m4/live_queries.py`, see `README.md`), but the batch loop still stages the
  recorded payloads. The remaining work is a GPU-side staging pass: compute the
  six wheel/special ray origins from the body state, run the query kernel, and
  write `w_*` / `mr_*` / `hw_*` for each substep instead of copying `full`.
  OBB hits, MR/HW sampling and the supplemental recovery rays are not live yet.
- No episode reset / start-line spawn / outcome detection in the GPU path.
- `m4/frame_end_vec.py` raises `NotImplementedError` for team booster gauge
  control; the current traces are solo. Team-mode PPO needs that branch.
- `DFx.y` road drag is now staged per substep: `m4/k_pre.py` selects the first
  contacting wheel's factor (`m4/road_factor.py`, bit-exact with
  `continuous-motion.ts`), and `k_drag_integrate.py` consumes it. `DF1` (bare,
  non-five-character) falls back to `1.0`, as in the game.
- `gpu/dump_scene.ts` exports collision triangles with `surface` / `rail`
  attributes (columns 10/11) and the cell grid. Older 9/10-column dumps still
  load, but carry no attributes. `m4/live_queries.py` returns them in
  `hit_dict["a"]`, so live `physref`/RL runs see dirt, `slip` (ice) and `DFx.y`
  exactly like the trace path.
- Known terrain: `wkc_R02 S017-S030` dirt; `factory_I07 S036-S037` ice (`slip`).
  The factory dump must be regenerated with `dump_scene.ts` on a machine that
  has the map assets; this workspace only has `mine_R01` / `pirate_R05` DF
  triangles to exercise the live gate.
- `Device` is built from a trace: static tuning, shape and query-buffer
  geometry come from it. A live adapter should keep the buffers but fill them
  per frame (see item 2) rather than construct a `Device` per episode.

### Track metadata

`gpu-track-meta.ts` dumps the route data that observations and rewards need:
section frames and gate triangles, `gateIn` / `gateOut` / `next` / `chord` /
`sectionDistance` / `lapLength`, finish distances, practice starts and the
finish-drift guard.

```powershell
cd webclone\bench
node build-research.mjs ../KartSim-src/client gpu-track-meta.ts "$env:TEMP\gpu-track-meta.mjs"
cd ..\KartSim-src\client
copy kart-profiles.json "$env:TEMP\kart-profiles.json"   # bundle reads it next to itself
node "$env:TEMP\gpu-track-meta.mjs" village_I04 "$env:TEMP\i04-meta.json"
```

The loader side is `m4/track_meta.py` (sections, gates, route projection).

## Suggested integration order

1. Stand up a 16-environment Python adapter with fixed actions and compare its
   observations and outcomes against `env-server` for one short episode.
2. Replace recorded actions with policy actions at `repeat = 2`; keep the
   recorded queries for one more pass to isolate action-path bugs.
3. Wire `m3/query.py` to a live scene and remove the trace dependency; gate
   one full frame against the JS reference before scaling.
4. Scale to 256 environments and feed the learner. At 63.5k env-frames/s the
   rollout budget is ~31.7k env-decisions/s at `repeat = 2`; if the learner
   cannot absorb that, batch the observations rather than slowing the engine.

## Python reference RL server

`m4/rl_ref.py` is the correctness-first PPO adapter.  It uses the live scene
queries and ports `reset()`, route progress, reward/termination and the 82-float
`observe()` from `kartrl.ts`.  It is intentionally scalar: use it to validate
the learner contract, not as the final throughput path.

`m4/rl_server.py` speaks the existing `KRL1` protocol and can be selected
without changing the Node default:

```powershell
$env:KART_ENV_SERVER = "D:\proj\kart-share-next\KartSim-Train\.venv\Scripts\python.exe D:\proj\kart-share-next\KartSim-Train\webclone\bench\gpu\m4\rl_server.py"
$env:KART_GPU_TRACE = "$env:TEMP\i04-cruise.json"
$env:KART_GPU_META  = "$env:TEMP\i04-meta.json"
$env:KART_GPU_TRIS  = "$env:TEMP\i04-tris.json"
$env:KART_GPU_CELLS = "$env:TEMP\i04-cells.json"
```

The server accepts the same leading positional arguments as `env-server.ts`
(track, param, envs, seed, mode, repeat, maxSteps, officialProb, laps,
gaugeReward, flyingStart, wallPenalty, startSection), so `train.py` can launch
it directly.  `KART_GPU_*` names the trace and the dumped triangle/cell set; the
trace only supplies the vehicle catalogue and the initial body/runtime template.

Smoke test:

```powershell
cd webclone\bench\gpu
..\..\..\.venv\Scripts\python.exe m4\check_rl_server.py
```

It verifies the header (`82` observations, `96` actions, lap length), a reset
payload, one step payload, and finite `next/final/tail` values.  The scalar
path currently measures about 18 decisions/s on one environment; the remaining
GPU work is to make the batched `Device` stage live queries per substep so the
same contract runs at the 256-environment rate.
