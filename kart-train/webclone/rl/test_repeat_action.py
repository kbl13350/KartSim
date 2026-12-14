"""Cloud-only raw-edge -> trained six-head checkpoint -> export -> live/GPU gate.

  python rl/test_repeat_action.py --source-manifest authorized-own-pbs.json --output /tmp/repeat-v2

Run only in an isolated cloud checkout; prepare and page bundling write client outputs.
The manifest must explicitly enumerate own-pb-authorized paths. No source discovery.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "KartSim-src" / "client"
for directory in (ROOT, ROOT / "rl", ROOT / "live", ROOT / "bench" / "gpu" / "m4"):
    sys.path.insert(0, str(directory))
from repeat_action import HEADS, append_repeat, metadata, repeat_label, validate_choices, validate_metadata
from repeat_distill import RepeatDataset, load_checkpoint, save_checkpoint, supervised_loss, train, step_policy


def run(argv, *, cwd=CLIENT, timeout=180):
    result = subprocess.run([str(arg) for arg in argv], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if result.stdout.strip():
        print(result.stdout.strip(), flush=True)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {argv}\n{result.stderr[-6000:]}")
    return result


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rejected(fn):
    try:
        fn()
    except (ValueError, RuntimeError, KeyError):
        return
    raise AssertionError("invalid schema was accepted")


def schema_gate():
    for repeat in range(5):
        ordinary = [{"action": 2, "down": True}]
        assert repeat_label(append_repeat(ordinary, repeat), ordinary) == repeat
    rejected(lambda: validate_choices(np.array([[3,1,1,0,0,5]])))
    rejected(lambda: validate_choices(np.zeros((2,5), dtype=np.int64)))
    rejected(lambda: validate_metadata({**metadata(), "repeatOrder": [[],[1],[0],[0,1],[1,0]]}))
    rejected(lambda: validate_metadata({**metadata(), "actionSchema": "unknown"}))
    rejected(lambda: supervised_loss(torch.zeros(1,18), torch.tensor([[4,0,0,0,0,0]])))


def prepare():
    import train as legacy_train
    legacy_train.prepare("village_R01")
    live = load_module("_repeat_live", ROOT / "live" / "live.py")
    live.bundle_reference(legacy_train)
    for source in (ROOT / "live" / "test-repeat.ts", ROOT / "local" / "tech_coach" / "extract_repeat_dataset_v2.ts"):
        shutil.copyfile(source, CLIENT / source.name)
        run(["node", "esbuild-bench.mjs", source.name, source.with_suffix(".mjs").name])
    return live


def dataset_gate(manifest_path, out):
    manifest = json.loads(manifest_path.read_text("utf-8-sig"))
    assert manifest.get("schema") == "kart-repeat-sources-v1" and manifest.get("sources")
    sources = []
    for source in manifest["sources"]:
        assert source.get("authorization") == "own-pb-authorized", "gate requires explicitly authorized own PBs"
        path = (manifest_path.parent / source["path"]).resolve()
        assert path.is_file(), path
        sources.append({**source, "path": str(path)})
    fixture, expected = out / "original-fixture.json", out / "original-fixture-choices.json"
    run(["node", "test-repeat.mjs", "fixture", fixture, expected])
    sources.append({"path": str(fixture), "authorization": "synthetic-original"})
    combined = out / "authorized-sources.json"
    combined.write_text(json.dumps({"schema": manifest["schema"], "sources": sources}), "utf-8")
    dataset_dir = out / "dataset"
    run(["node", "extract_repeat_dataset_v2.mjs", combined, dataset_dir], timeout=300)
    dataset = RepeatDataset(dataset_dir)
    for source in dataset.summary["sources"][:-1]:
        assert source["validRows"] > 0 and sum(source["repeatCounts"][1:]) > 0, "own PB must supply real repeat supervision"
    assert all(count > 0 for count in dataset.repeat_counts), dataset.repeat_counts
    fixture_rows = dataset.meta[:,0] == len(sources) - 1
    assert dataset.valid[fixture_rows].all(), "all original fixture rows must be exactly representable"
    np.testing.assert_array_equal(dataset.actions[fixture_rows], json.loads(expected.read_text("utf-8")))
    # Equal held keys have distinct none/L/R/LR/RL labels and exact real raw-down suffixes.
    selected = np.flatnonzero(fixture_rows)[1:6]
    assert dataset.actions[selected,5].tolist() == list(range(5))
    for row in selected:
        actual = dataset.events[row,:dataset.lengths[row]].tolist()
        expected_suffix = [[], [[0,1]], [[1,1]], [[0,1],[1,1]], [[1,1],[0,1]]][dataset.actions[row,5]]
        assert actual == expected_suffix
    return dataset


def assert_tensor_tree(actual, expected):
    if isinstance(actual, torch.Tensor):
        assert torch.equal(actual.cpu(), expected.cpu())
    elif isinstance(actual, dict):
        assert actual.keys() == expected.keys()
        for key in actual:
            assert_tensor_tree(actual[key], expected[key])
    elif isinstance(actual, (list, tuple)):
        assert len(actual) == len(expected)
        for a, b in zip(actual, expected):
            assert_tensor_tree(a, b)
    else:
        assert actual == expected


def model_gate(dataset, out, steps):
    checkpoint = out / "trained-repeat.pt"
    evidence = train(SimpleNamespace(dataset=out / "dataset", output=checkpoint, resume=None, hidden=64,
                                   steps=steps, batch=128, lr=1e-3, seed=47))
    model, original = load_checkpoint(checkpoint)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
    optimizer.load_state_dict(original["optimizer"])
    again = out / "roundtrip-repeat.pt"
    save_checkpoint(again, model, optimizer, steps=original["trainedSteps"],
                    dataset_summary=dataset.summary, repeat_counts=dataset.repeat_counts)
    loaded, restored = load_checkpoint(again)
    assert_tensor_tree(model.state_dict(), loaded.state_dict())
    assert_tensor_tree(original["optimizer"], restored["optimizer"])
    export = load_module("_repeat_export", ROOT / "live" / "export_policy.py")
    exported = out / "repeat-driver.json"
    export.export(checkpoint, exported, "village_R01", "repeat-v2 gate", 2, 0, "original-plus-own-pb",
                  {"kart": 1636, "finishDriftGuard": False})
    rejected(lambda: export.export(checkpoint, out / "invalid.json", "village_R01", "", 2, 0, "", {"tickMs": 16}))
    corrupt = {**original, "eventSchema": "unknown"}
    torch.save(corrupt, out / "invalid-schema.pt")
    rejected(lambda: load_checkpoint(out / "invalid-schema.pt"))
    inputs = dataset.obs[dataset.valid_indices[:128]]
    inputs.astype("<f4").tofile(out / "forward-obs.bin")
    run(["node", "test-repeat.mjs", "forward", exported, out / "forward-obs.bin", out / "forward-ts.json"])
    ts = json.loads((out / "forward-ts.json").read_text("utf-8"))
    with torch.no_grad():
        logits = model(torch.from_numpy(inputs)).numpy()
        choices = model.act(torch.from_numpy(inputs)).numpy()
    np.testing.assert_allclose([row["logits"] for row in ts], logits, rtol=2e-5, atol=2e-5)
    np.testing.assert_array_equal([row["choice"] for row in ts], choices)
    # A real legacy 5-head checkpoint goes through the same exporter and TS Policy.
    legacy = {"policy": {key: value.clone() for key, value in model.state_dict().items()},
              "heads": [4,3,2,2,2], "args": {"tick_ms": 8, "repeat": 1}}
    for suffix in ("weight", "bias"):
        legacy["policy"][f"actor.4.{suffix}"] = legacy["policy"][f"actor.4.{suffix}"][:13].clone()
    torch.save(legacy, out / "legacy-five-head.pt")
    export.export(out / "legacy-five-head.pt", out / "legacy-five-head.json", "village_R01", "legacy", 2, 0, "fixture")
    run(["node", "test-repeat.mjs", "forward", out / "legacy-five-head.json", out / "forward-obs.bin", out / "legacy-ts.json"])
    old_ts = json.loads((out / "legacy-ts.json").read_text("utf-8"))
    np.testing.assert_array_equal([row["choice"] for row in old_ts], export.reference(out / "legacy-five-head.pt", inputs))
    run(["node", "test-repeat.mjs", "legacy", out / "legacy-five-head.json"])
    evidence.update({"checkpointTensorEquality": True, "pythonTsForward": True, "legacyFiveHead": True})
    return model.cuda().eval(), exported, evidence


def live_gpu_gate(model, exported, out, *, gpu):
    run(["node", "test-repeat.mjs", "driver", exported, out / "driver-events.json", out / "driver-obs.bin"])
    recorded = json.loads((out / "driver-events.json").read_text("utf-8"))
    js_obs = np.fromfile(out / "driver-obs.bin", dtype="<f4").reshape(-1,176)
    with torch.no_grad():
        np.testing.assert_array_equal(model.act(torch.as_tensor(js_obs, device="cuda")).cpu().numpy(), recorded["choices"])
    if not gpu:
        return {"liveDriver": True, "gpu": "not-run"}
    from test_ordered_events import run_js, assert_gpu_frame
    from gpu_engine import EngineConfig, KartCudaEngine
    from bench.gpu.cuda_native import CudaNativeEngine
    fixture = json.loads((out / "original-fixture.json").read_text("utf-8"))
    cases = {"model": recorded["ticks"], "fixture": fixture["ticks"]}
    oracle = run_js(cases, CLIENT, CLIENT / "village_R01-track.1s")
    result = {}
    for backend in ("triton", "cuda_native"):
        env = KartCudaEngine.from_track_kart(
            "village_R01", 1636, config=EngineConfig(envs=1, backend="triton", hist_frames=1, obs_v2=True)
        ).vec_env
        try:
            native = CudaNativeEngine(env) if backend == "cuda_native" else None
            env.reset(force_official=True)
            for tick, expected in enumerate(oracle["model"]):
                actual_obs = env.obs_buf.detach().cpu().numpy()[0]
                np.testing.assert_array_equal(actual_obs, js_obs[tick], err_msg=f"{backend}.obs{tick}")
                if native is None:
                    _, choices, events, lengths = step_policy(env, model)
                else:
                    # Native uses the same real trained model and GPU decoder before its own dispatch.
                    from repeat_distill import ordinary_keys_torch
                    from repeat_action import ordered_events_torch
                    with torch.no_grad():
                        choices = model.act(env.obs_buf)
                        wanted, pulses = ordinary_keys_torch(env, choices)
                        events, lengths = ordered_events_torch(env.held_keys, wanted, pulses, choices[:,5])
                        native.step_ordered_events(events, lengths)
                np.testing.assert_array_equal(choices.cpu().numpy()[0], recorded["choices"][tick])
                actual = events[0,:int(lengths[0])].cpu().tolist()
                assert actual == [[e["action"], int(e["down"])] for e in recorded["ticks"][tick]["edges"]]
                assert_gpu_frame(env, expected, path=f"{backend}.model.tick{tick}")
            env.reset(force_official=True)
            for tick, expected in enumerate(oracle["fixture"]):
                rows = [fixture["ticks"][tick]["edges"]]
                (native.step_edges if native else env.step_edges)(rows)
                assert_gpu_frame(env, expected, path=f"{backend}.fixture.tick{tick}")
            result[backend] = {"modelTicks": len(recorded["ticks"]), "fixtureTicks": len(fixture["ticks"]), "fullState": True}
        finally:
            env.close()
    return {"liveDriver": True, "gpu": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=128)
    parser.add_argument("--skip-gpu", action="store_true", help="record incomplete acceptance while shared engine is unavailable")
    parser.add_argument("--skip-page-build", action="store_true")
    args = parser.parse_args()
    if not torch.cuda.is_available():
        raise RuntimeError("run this gate on the cloud GPU, never on the local host")
    torch.set_float32_matmul_precision("highest")
    if args.steps < 1:
        parser.error("steps must be positive")
    args.output = args.output.resolve(); args.output.mkdir(parents=True, exist_ok=True)
    evidence = {"status": "running", "device": torch.cuda.get_device_name(), "schema": metadata()}
    result_path = args.output / "acceptance.json"
    try:
        schema_gate(); live = prepare()
        dataset = dataset_gate(args.source_manifest.resolve(), args.output)
        evidence["dataset"] = {"repeatCounts": dataset.repeat_counts, "sources": dataset.summary["sources"]}
        model, exported, evidence["training"] = model_gate(dataset, args.output, args.steps)
        evidence["execution"] = live_gpu_gate(model, exported, args.output, gpu=not args.skip_gpu)
        if not args.skip_page_build:
            live.build(True)
        evidence["pageBundle"] = not args.skip_page_build
        evidence["status"] = "partial" if args.skip_gpu or args.skip_page_build else "PASS"
    except BaseException as error:
        evidence.update(status="FAIL", error=f"{type(error).__name__}: {error}")
        raise
    finally:
        result_path.write_text(json.dumps(evidence, indent=2), "utf-8")
        print(json.dumps({"status": evidence["status"], "evidence": str(result_path)}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
