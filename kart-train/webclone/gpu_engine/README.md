# GPU simulation engine and policy adapters

The simulator owns physical stepping, live state, observation buffers, and physical safety gates. A model is an interchangeable policy runtime: it applies its checkpoint's action-space mask, reads the engine's observation tensors, and writes action tensors. Both stay in the same process and on the engine's device; inference and actions do not detour through CPU.

## Add a policy without changing the simulator

Implement `PolicyRuntime` for the checkpoint's model family and register a loader under its `policy_adapter` name. The runtime describes its observation size, action schema, cadence, and model metadata, then implements `sample_actions_into`. Keep checkpoint/model versions in checkpoint metadata and model implementation names; keep simulator, trainer, and shared tooling filenames generic.

`load_policy_runtime(path, device=..., webclone=...)` receives a device and source root, not a simulator instance. The engine constructs its observation/step bridge and passes the observation tensor to the runtime. Existing macro-policy compatibility is provided by the built-in `macro_ppo` and `rejoin_ppo` adapters.

## `frontier_explore` results and process status

| Exit code | Meaning |
| --- | --- |
| `0` | Full route passed the official JavaScript parity gate with 0 ULP; `best_route_8ms.json` is verified. |
| `1` | Runtime failure. |
| `2` | Invalid command-line arguments or configuration. |
| `3` | A reusable clean frontier or an unverified full-route candidate was saved. `candidate_finish_json` points to the pending candidate; it is not promoted to the verified best route. |
| `4` | Search completed without a reusable frontier or a verified route. |

Use `--verify-js` when a full-route candidate should be eligible for verified promotion. The machine-readable `frontier_summary.json` reports the same outcome in `status`, `finished`, `candidate_finished`, `frontier_ready`, and `exit_code`.
