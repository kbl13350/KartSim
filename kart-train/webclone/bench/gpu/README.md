# GPU tick rewrite — M1 CPU reference

`physref.py` is a float32-faithful Python port of the JS engine tick:

- `substep()` mirrors `advancePhysicsSubstep` (2 ms slice);
- `frame_header` / `frame_pre` / `frame_end` / `post_frame` mirror
  `advanceVehicleFrame` plus the `KartEnv.advance` animation-slot update;
- `DrivingInput` + `PageInput` + `handle_driving_command` mirror
  `DrivingInputAccumulator` and `handleVehicleDrivingCommand`
  (drift chords, instant boost, booster start).

`runcheck.py` replays a JS trace end to end (frames + substeps, queries taken
from the trace) and compares **every** runtime number/flag, the body, the wheel
runtime and the drift presentation fields with tolerance `0.0`.

## Baseline results

| trace | decisions | substeps / frames | frames exact | trajectory hash |
|---|---|---|---|---|
| `village_I04` cruise | 100 | 1600 / 200 | 200/200 | `413bbfbc41b6602fb3249910ae580c9daa30d567f0dbe1d0d443c398b448155d` |
| `village_I04` harsh | 400 | 6400 / 800 | 800/800 | `f59b5fdbde0fe7bc8d098f10e1b603a2b4ecfe48a35c2ac5cd22b0830dd8afeb` |
| `mine_R01` harsh | 100 | 1600 / 200 | 200/200 | `3683ff585e8463b5f2d6de5bc2d284c2d56223cdaa3905daa0356c0c21c41b86` |

The hash covers body position, linear/angular velocity, forward and up at every
frame end. `-0.0` and `+0.0` are canonicalised; nothing else is touched.

## Regenerating a trace

The probe has to be compiled next to the generated client sources, so copy it
into `webclone/KartSim-src/client/` first:

```powershell
$env:PATH='E:\scoop\apps\nodejs-lts\current;'+$env:PATH
cd webclone\KartSim-src\client
Copy-Item ..\..\bench\gpu\trace_substep.ts _trace_substep.ts
node esbuild-bench.mjs _trace_substep.ts _trace_substep.mjs
node _trace_substep.mjs village_I04 "$env:TEMP\i04-harsh400.json" 400 harsh
node _trace_substep.mjs village_I04 "$env:TEMP\i04-cruise.json" 100 cruise
node _trace_substep.mjs mine_R01 "$env:TEMP\mine-harsh.json" 100 harsh
```

`cruise` holds throttle with periodic steering/drift; `harsh` alternates
steering, braking, drift and boost and produces wall hits. Traces are 20–80 MB,
so they are written to `%TEMP%` and are **not** committed.

## Exporting the collision scene

`gpu/dump_scene.ts` writes the triangles and the 4 m XZ cell grid used by the
live Triton queries. Triangle columns 10/11 carry the raw `surface` and `rail`
road attributes; older 9/10-column dumps still load but have no attributes.

```powershell
$env:PATH='E:\scoop\apps\nodejs-lts\current;'+$env:PATH
cd webclone\KartSim-src\client
Copy-Item ..\..\bench\gpu\dump_scene.ts _dump_scene.ts
node esbuild-bench.mjs _dump_scene.ts _dump_scene.mjs
node _dump_scene.mjs mine_R01 "$env:TEMP\mine-tris.json" "$env:TEMP\mine-cells.json"
```

### Training-only virtual walls

The 3D section viewer (`webclone/map-viewer`, “虚拟墙” toggle) saves a variant to
`webclone/rl/virtual-walls/<base>-vw-<slug>.json`.  The same file can be passed
as the optional fifth argument when dumping the GPU scene:

```powershell
node _dump_scene.mjs village_I04 "$env:TEMP\i04-walls-tris.json" `
  "$env:TEMP\i04-walls-cells.json" ..\..\..\rl\virtual-walls\village_I04-vw-shortcut.json
```

The dump appends 12 collision triangles per wall; routes, observations and
rewards stay on the original track.  These variants are training-only: the
real game driver has no place to load them.

## Running the check

```powershell
cd webclone\bench\gpu
..\..\..\.venv\Scripts\python.exe runcheck.py "$env:TEMP\i04-harsh400.json"
```

Exit code `0` means every frame and the final trajectory hash match.

## M3 query gate

The Triton ray and OBB kernels live in `m3/query.py`. They are validated in two
separate gates:

```powershell
cd webclone\bench\gpu
..\..\..\.venv\Scripts\python.exe m3\check_queries.py `
  --tris "$env:TEMP\i04-tris.json" `
  --rays "$env:TEMP\i04-queries-real.json" `
  --cells "$env:TEMP\i04-cells.json" `
  --obb "$env:TEMP\i04-obb.json"
..\..\..\.venv\Scripts\python.exe m3\frame_queries.py "$env:TEMP\i04-cruise.json" `
  --tris "$env:TEMP\i04-tris.json" --cells "$env:TEMP\i04-cells.json"
```

| gate | result |
|---|---|
| 200k random rays, fraction bitwise | 199993 / 200000 (7 known 1-ulp cases) |
| 80k random OBB, matched triangle set | 78890 / 80000; the NumPy reference and the original spike both report the same 78890, so the remaining 1110 are in the recorded reference/data |
| village_I04 frame rays | 9600 / 9600 exact |
| village_I04 frame OBBs | 1600 / 1600 exact |
| generated query payloads in the full trace | 11200 / 11200 exact |
| full replay, 200 frames | 200 / 200 exact |
| trajectory hash | `413bbfbc…b448155d` (matches the M1/JS baseline) |

That replay uses the Triton query kernels for every ray/OBB payload while the
still-unported substep stages run in the CPU reference. It is a query-layer
integration gate, not yet a pure-GPU full tick: `rebuild_body_state`,
`probe_wheels`, `resolve_track_collision`, the gauge/timer consumers and the
frame-header/settle functions are still CPU. A 16-environment throughput number
would be misleading until those are moved into the persistent-state kernel.

## M4 core benchmark (partial)

`m4/bench_core.py` keeps the already-ported SoA tensors on the GPU and captures
the following sequence in a CUDA Graph:

`ray + OBB -> suspension -> longitudinal -> steering/tire -> drag/integrate -> orientation`

```powershell
cd webclone\bench\gpu
..\..\..\.venv\Scripts\python.exe m4\bench_core.py "$env:TEMP\i04-cruise.json" `
  --tris "$env:TEMP\i04-tris.json" --envs 1,16,256 --replays 500
```

| envs | eager | CUDA Graph | graph env-ticks/s |
|---|---|---|---|
| 1 | 162 us | 22.8 us | 43.9k |
| 16 | 161 us | 26.8–28.3 us | 0.56–0.60M |
| 256 | 160–181 us | 80–88 us | 2.9–3.2M |

Eager includes seven kernel-launch latencies; the graph number is the relevant
one. This is a **ported-core** number, not a full tick: `rebuild_body_state`,
`probe_wheels`, collision resolve, gauge/timer consumers and frame settle are
not in the measured graph yet.

## M4 continuous-frame replay

`m4/run_frame.py` closes the substep state machine over consecutive frames. The
whole substep chain runs on the GPU:

`timer -> pre (scan_special_road / rebuild_body_state / probe_wheels) -> post_pre -> suspension -> longitudinal -> steering -> pre_gauge -> drag/integrate -> post_gauge -> collision -> orientation -> shock`

The per-frame settle (`frame_header` / `frame_pre` / `frame_end` / `post_frame`)
and the key/animation-slot control layer stay on the host, per the agreed split.

```powershell
cd webclone\bench\gpu
..\..\..\.venv\Scripts\python.exe m4\run_frame.py "$env:TEMP\i04-cruise.json"
..\..\..\.venv\Scripts\python.exe m4\run_frame.py "$env:TEMP\i04-cruise.json" --graph
```

| trace | frames exact | trajectory hash |
|---|---|---|
| `village_I04` cruise | 200 / 200 | `413bbfbc41b6602fb3249910ae580c9daa30d567f0dbe1d0d443c398b448155d` |
| `village_I04` harsh (first 200) | 200 / 200 | `a13eb5dc7cdde4e8c73b0e0122d0e7c3d1dc13bb4b24cf80723daaa98f5cc57d` |
| `mine_R01` harsh | 200 / 200 | `3683ff585e8463b5f2d6de5bc2d284c2d56223cdaa3905daa0356c0c21c41b86` |

`--graph` captures the eight substeps of one frame into a single CUDA Graph; the
per-frame query/input payload is copied into an 8-row staging window first, so
one capture serves every frame.

| path | substeps/s (N=1) |
|---|---|
| eager launches | 390 |
| CUDA Graph | 6,206 |
| end-to-end, host-driven, graph | 3,390 (424 frames/s) |

Graph capture removes the Python-side launch cost: a single Triton launch from
Python costs ~77 us, while replaying an eight-kernel graph costs ~3 us of host
time. After that, the frame loop is bound by the host control layer
(`snapshot` 4.96 ms + `upload` 1.16 ms per frame, three snapshots per frame,
plus the pure-Python settle logic), not by the GPU substeps.

## M4 packed readback and batched graph

`m4/k_pack.py` packs the complete observable state (194 floats: body, wheels,
90 runtime numbers, 34 flags, gravity/special normals/staged forces) into one
buffer with one kernel, so a frame costs a single device-to-host copy instead of
~190 per-field `.item()` round trips. The frame settle only ever writes runtime
numbers/flags/gravity/specialNormal, so the upload side shrank from a full state
write to 128 scalars per settle point.

| host phase (N=1) | before | after |
|---|---|---|
| snapshot (x3) | 15.3 ms | 0.24 ms x2 |
| upload (x2) | 2.7 ms | 0.17 ms |
| GPU substeps | 1.44 ms | 1.31 ms |
| **frame total** | **24.6 ms** | **2.36 ms** |

`--envs N` replicates the trace across N environments; every kernel already uses
`tl.arange(0, N)`, so the same graph runs the whole 12-stage chain for a batch.
The per-frame query payload is staged in an `(8, N, ...)` window with one
broadcast copy per field.

```powershell
..\..\..\.venv\Scripts\python.exe m4\run_frame.py "$env:TEMP\i04-cruise.json" `
  --bench --graph --envs 256
```

| envs | eager env-substeps/s | graph env-substeps/s | graph env-frames/s |
|---|---|---|---|
| 1 | 390 | 6,121 | 765 |
| 16 | — | 96,132 | 12,017 |
| 256 | — | 1,330,264 | 166,283 |

These numbers were re-measured after the substep scratch buffers were resized
from one row to `envs` rows: above 32 environments the old buffers were written
past their end, so earlier 16/256 runs produced the right timing on corrupted
values.

At 256 environments one graph replay covers 256 x 8 substeps in ~1.53 ms. The
batch is a replica benchmark: every environment replays the same recorded state
and query payload, so the number measures kernel throughput and excludes both
BVH traversal and the per-environment Python control layer. Double-buffered
readback was not worth wiring up: after packing, the D2H copy is ~8 us at 256
environments against a 1.53 ms GPU frame, and the next real bottleneck is the
per-environment host control layer, not the transfer.

## M4 end-to-end batch

Without `--bench`, `--envs N` runs the real loop: GPU substeps plus the scalar
control layer, with every vehicle's `runtime.numbers` / `runtime.flags` bound to
a contiguous row of the batched host arrays, so no per-environment snapshot or
upload is needed.

```powershell
..\..\..\.venv\Scripts\python.exe m4\run_frame.py "$env:TEMP\i04-cruise.json" `
  --graph --envs 256 --timing
```

| trace | frames exact | trajectory hash | env-frames/s |
|---|---|---|---|
| `village_I04` cruise | 200 / 200 (env 0) | `413bbfbc…b448155d` | 63,889 |
| `village_I04` harsh (first 200) | 200 / 200 (env 0) | `a13eb5dc…f5cc57d` | 63,533 |
| `mine_R01` harsh | 200 / 200 (env 0) | `3683ff58…6c0c21c41b86` | 63,559 |

Per frame at 256 environments: 4.0 ms total.

| phase | ms/frame |
|---|---|
| GPU substeps (8 per frame) | 1.53 |
| control: `frame_pre` + `frame_end` + `post_frame` + keys | 0.7 |
| D2H/H2D + per-row transient reset | 1.8 |

An earlier note in this file estimated ~150 ms for the control layer at 256
environments. That was wrong: it measured per-environment `snapshot` / `upload`
round trips, which the packed readback removed. The control logic itself is
8 ms, already single-digit.

## M4 vectorised `frame_end`

`m4/frame_end_vec.py` reimplements `physref.frame_end` as array operations
(`cache_display_speed`, `expire_charger`, `update_dual_booster`,
`update_team_slot_window`, `settle_wall_gauge`). Every `f()` (Math.fround) call
is reproduced at the same point, and `update_team_gauge` raises instead of
guessing when the team booster is enabled, since it is a no-op in the traces.

The gate runs both implementations on the same pre-frame state and compares all
90 numbers and 34 flags bitwise:

```powershell
..\..\..\.venv\Scripts\python.exe m4\run_frame.py "$env:TEMP\i04-cruise.json" `
  --graph --gate-frame-end
```

| trace | frames | numbers + flags exact |
|---|---|---|
| `village_I04` cruise | 200 | 0 failing frames |
| `village_I04` harsh (first 200) | 200 | 0 failing frames |
| `mine_R01` harsh | 200 | 0 failing frames |

Vectorising `frame_end` cut it from 5.9 ms to ~0.3 ms at 256 environments and
took the end-to-end loop from 19.9k to 35.0k env-frames/s, with the trajectory
hashes unchanged. `frame_pre` (1.17 ms) and the per-row bind (1.96 ms) are the
next candidates.

## M4 vectorised `frame_pre` and `post_frame`

`m4/frame_pre_vec.py` covers `apply_jump_surface_tuning`, `update_event_gravity`,
`advance_obstacle_suppression` and `settle_instant_wall_charge`;
`m4/post_frame_vec.py` covers the `KartAnimation` slot state machine. Both are
gated the same way as `frame_end`:

```powershell
..\..\..\.venv\Scripts\python.exe m4\run_frame.py "$env:TEMP\i04-cruise.json" `
  --graph --gate-frame-pre --gate-frame-end --gate-post-frame
```

The gate earned its keep: on `mine_R01` frame 158 the first `frame_pre` draft
missed the four motion-report resets (`collisionMotionHit`,
`collisionMotionStrength`, `landingMotionTrigger`,
`landingShockAudioStrength`) that `advanceVehicleFrame` performs before the
event systems run. The comparison flagged `num[59]` and `flag[25]` immediately.

After all three stages moved to arrays, the host staging became persistent: the
runtime rows are attached once and `sync_to_host` overwrites them in place, so
the per-environment object no longer mirrors body/gravity/special — the key
dispatcher only needs `numbers`/`flags` and `wheels.surface`.

| step | env-frames/s (256 envs) |
|---|---|
| `frame_end` vectorised | 35.0k |
| + persistent host rows, `frame_pre` | 44.9k |
| + `post_frame` vectorised, trimmed transients | 63.5k |

## Terrain gate: dirt / slip tires

Sand and ice maps use the `slip` surface tag; `dirt` is the separate legacy
tag with its own `TIRE_ROAD_TABLE` row. Both are rare, so the three recorded
traces never exercise either branch. `m4/check_terrain.py` injects the two
surfaces into states taken from a real trace and compares M1 against
`steering_kernel`:

```powershell
..\..\..\.venv\Scripts\python.exe m4\check_terrain.py "$env:TEMP\i04-cruise.json"
```

It runs 8 scenarios per seed (dirt/slip × ordinary/active drift/decay/
`forwardOneShot`) and compares force, torque and all 25 steering outputs
bitwise. The gate immediately found two latent bugs in the kernel:

| branch | M1 | old kernel |
|---|---|---|
| `road = 1` ordinary speed denominator | 340 | 120 |
| `road = 2` ordinary speed denominator | 180 | 340 |
| `forwardOneShot` bail-out limit, `road = 1` | 0.6 | 1.0 |

After the fix both traces pass every lane:

| trace | lanes | force/torque | 25 outputs |
|---|---|---|---|
| `village_I04` cruise | 192 | exact | exact |
| `mine_R01` harsh | 192 | exact | exact |

The 200-frame `village_I04` trace still hashes to
`413bbfbc…b448155d`, so the change does not touch the road = 0 path.

## Live ray queries

`m4/live_queries.py` replaces the recorded ray payloads with real queries
against the dumped triangle set and the game's 4 m XZ cell grid. It covers the
standard-road path: the two special-road probes, the four wheel probes and the
supplemental recovery probe. OBB payloads are still replayed (the dumps used by
the gate contain no OBB hits on these traces).

The gate loads each recorded `before` state, runs one M1 substep with the live
stream, and compares both the hit payloads and the full after-state:

```powershell
..\..\..\.venv\Scripts\python.exe m4\check_live_queries.py "$env:TEMP\i04-cruise.json" `
  --tris "$env:TEMP\i04-tris.json" --cells "$env:TEMP\i04-cells.json"
..\..\..\.venv\Scripts\python.exe m4\check_live_queries.py "$env:TEMP\mine-harsh.json" `
  --tris "$env:TEMP\mine-tris.json" --cells "$env:TEMP\mine-cells.json"
```

| trace | substeps | hit payloads | full state |
|---|---|---|---|
| `village_I04` cruise | 1600 / 1600 | 9600 / 9600 | exact |
| `mine_R01` harsh | 1600 / 1600 | 9600 / 9600 | exact |

Point, normal, fraction, surface/rail attributes and the downstream physics all
match bit for bit. `physref.QueryStream.ray()` now forwards the ray origin,
movement and wall flag (the recorded stream ignores them), so the same M1 code
drives both paths.
