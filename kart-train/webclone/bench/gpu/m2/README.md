# M2 — Triton port of the vehicle tick

Incremental: each kernel is validated against the M1 Python reference on real
substep states before the next one is written.

## Precision rules (measured, see `probe.py`)

| primitive | naive Triton | required form |
|---|---|---|
| `f(a*b)` | may contract | `mul.rn.f32` (`ops.mul`) |
| `f(a*b + c)` | 119 / 8192 operand sets wrong (FMA contraction) | `mul` then `add` |
| `f(a/b)` | — | `div.rn.f32` (`ops.div`) |
| `f(sqrt(x))` | — | `sqrt.rn.f32` (`ops.sqrt`) |
| `f(Math.exp(x))` | f32 libdevice: 1521 / 8192 wrong | fp64 `libdevice.exp` then cast (`ops.exp64`) |

Never write `a * b + c` directly in a kernel; the compiler fuses it and the
result is no longer the JS rounding.

## Layout

Structure-of-arrays over environments: every vector is `[lanes, 3]`, every
runtime number / flag is `[lanes]`. The kernel grid is one program; lanes are
`tl.arange(0, N)` with `N` a power of two.

## Stages verified

```powershell
cd webclone\bench\gpu
..\..\..\.venv\Scripts\python.exe m2\probe.py "$env:TEMP\i04-cruise.json"
..\..\..\.venv\Scripts\python.exe m2\check_drag_integrate.py "$env:TEMP\i04-cruise.json"
..\..\..\.venv\Scripts\python.exe m2\check_orientation.py "$env:TEMP\i04-cruise.json"
..\..\..\.venv\Scripts\python.exe m2\check_forces.py "$env:TEMP\i04-cruise.json"
..\..\..\.venv\Scripts\python.exe m2\check_forces.py "$env:TEMP\mine-harsh.json"
..\..\..\.venv\Scripts\python.exe m2\check_steering.py "$env:TEMP\i04-cruise.json"
..\..\..\.venv\Scripts\python.exe m2\check_steering.py "$env:TEMP\mine-harsh.json"
..\..\..\.venv\Scripts\python.exe m2\check_steering.py "$env:TEMP\i04-harsh400.json"
```

| stage | cruise | mine_R01 harsh |
|---|---|---|
| `apply_velocity_drag` + `integrate_velocity` | 1600/1600 substeps, 4800/4800 bits | 1600/1600, 4800/4800 |
| `integrate_standard_orientation` (position + quaternion basis) | 1600/1600 substeps | 1600/1600 substeps |
| `apply_suspension` (force + torque) | 1600/1600 rows, 4800/4800 bits each | 1600/1600 rows, 4800/4800 bits each |
| `apply_longitudinal` (drive / brake / reverse) | 1600/1600 rows, all fields | 1600/1600 rows, all fields |
| `apply_steering_and_tires` (steering + drift state machine) | 1600/1600 rows, all 27 state fields | 1600/1600 rows; 6400/6400 extension |

The only residual difference is the sign of zero (`-0.0` vs `+0.0`) in
`body.forward`, which is the same divergence M1 already has against the JS
engine; `+0.0` and `-0.0` compare equal everywhere the engine compares them.

The steering checker reports sign-of-zero bits separately for every field.
All force, torque and state fields are currently `0` sign-of-zero differences.
The available traces are all on the `road == 0` surface; the `dirt` / `slip`
table branches and the motorcycle-only branches are implemented but not yet
exercised by a reference trace.
