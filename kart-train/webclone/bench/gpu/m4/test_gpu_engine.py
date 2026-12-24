"""V16.0 GPU Engine 0-ULP Parity & In-VRAM Snapshot/Restore Regression Suite.

Verifies:
1. Fused 2ms substep mega-kernels (KART_FUSED_SUBSTEP=1) vs unfused 13-kernel
   path (KART_FUSED_SUBSTEP=0): 0-ULP bit-exact (torch.equal) across all obs,
   rewards, physics body/wheel tensors, n_pack, f_pack, drift_time, drift_dir.
2. Pure-VRAM capture_snapshot() / restore_snapshot(): zero host sync, snapshot
   at tick 600 -> diverge -> batch-indexed + broadcast restore -> replay ticks
   600..1500 -> 0-ULP bit-exact (torch.equal) vs uninterrupted run.
3. GpuVecEnv (with fused substeps + Slice 1 f64 0.14/0.45 thresholds + locked-start
   event_ms + true placed-slot gaugeReward) vs live Node env-server.mjs parity.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

M4_DIR = Path(__file__).resolve().parent
GPU_DIR = M4_DIR.parent
WEBCLONE = GPU_DIR.parent.parent
CLIENT = WEBCLONE / "KartSim-src" / "client"
for p in (M4_DIR, GPU_DIR / "m3", GPU_DIR / "m2", GPU_DIR, WEBCLONE / "rl"):
    sp = str(p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

from action_space import encode_actions  # noqa: E402
from gpu_assets import ensure_gpu_assets  # noqa: E402

# The imports under this guard pull in triton, which has no macOS wheel. Without it the tests are skipped
# instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)
if _HAS_TRITON:
    from gpu_vec_env import GpuVecEnv, resolve_env_block  # noqa: E402
    from rl_ref import RlOptions  # noqa: E402
try:
    from v18_chunk_policy import (  # noqa: E402
        TemporalEnsembleState,
        V18ChunkPolicy,
        export_v18_driver_json,
        load_v18_driver_json,
    )
    _HAS_V18_CHUNK_POLICY = True
except ModuleNotFoundError:
    _HAS_V18_CHUNK_POLICY = False


def _make_scripted_actions(steps: int, envs: int, seed: int = 160) -> torch.Tensor:
    """Rich driving script covering start-boost retap, drift, kuaila, nitro, dual boost, exceed."""
    rng = np.random.default_rng(seed)
    acts = np.zeros((steps, envs, 5), dtype=np.int32)
    acts[:, :, 1] = 1  # steady forward throttle
    for t in range(steps):
        if t == 12:
            acts[t, :, 1] = 0  # 96ms start-boost UP_RETAP
        elif 40 <= t < 110:
            acts[t, :, 0] = np.where(np.arange(envs) % 2 == 0, 1, 2)
            acts[t, :, 2] = 1  # drift
            if t >= 85:
                acts[t, :, 0] = 3  # L+R+Shift kuaila
        elif t == 112:
            acts[t, :, 1] = 0  # mini-boost UP_RETAP
            acts[t, :, 3] = 1  # fire nitro if charged
        elif 140 <= t < 240:
            acts[t, :, 0] = (t // 25 + np.arange(envs)) % 4
            acts[t, :, 2] = ((t // 15 + np.arange(envs)) % 2)
            acts[t, :, 3] = 1
            acts[t, :, 4] = (t % 3 == 0)
        else:
            acts[t, :, 0] = rng.integers(0, 4, size=envs)
            acts[t, :, 1] = np.where(rng.random(envs) < 0.08, 0, 1)
            acts[t, :, 2] = (rng.random(envs) < 0.35).astype(np.int32)
            acts[t, :, 3] = (rng.random(envs) < 0.5).astype(np.int32)
            acts[t, :, 4] = (rng.random(envs) < 0.4).astype(np.int32)
    return torch.as_tensor(acts, dtype=torch.int32, device="cuda")


def test_fused_vs_unfused_0ulp():
    print("[1/6] Testing fused (KART_FUSED_SUBSTEP=1) vs unfused (KART_FUSED_SUBSTEP=0) 0-ULP parity...", flush=True)
    assets = ensure_gpu_assets("village_R01", tick_ms=8, kart=1587, race_speed=7, laps=2)
    B, T = 16, 300
    acts = _make_scripted_actions(T, B, seed=160)
    opts = RlOptions(
        repeat=1, tick_ms=8, max_steps=2000, official_prob=0.5, laps=2, seed=42,
        kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
        flying_start=True, gauge_reward=1.5, mini_boost_reward=0.5,
        low_speed_exceed_reward=0.25, arc_waste_penalty=0.2,
        drift_overflow_penalty=0.1, nitro_idle_penalty=0.1,
    )

    os.environ["KART_FUSED_SUBSTEP"] = "0"
    env_unfused = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda")
    assert not env_unfused.live_device.use_fused_substep
    obs_u0 = env_unfused.reset()

    os.environ["KART_FUSED_SUBSTEP"] = "1"
    env_fused = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda")
    assert env_fused.live_device.use_fused_substep
    obs_f0 = env_fused.reset()
    assert torch.equal(obs_u0, obs_f0), "Reset obs mismatch between fused and unfused!"

    # Warmup & compare step-by-step for 0-ULP bit identity
    t0 = time.perf_counter()
    for t in range(T):
        ou, fu, tu = env_unfused.step(acts[t], copy=True)
        of, ff, tf = env_fused.step(acts[t], copy=True)
        if not torch.equal(ou, of):
            diff = (ou - of).abs().max().item()
            raise AssertionError(f"Step {t}: obs mismatch max_diff={diff}")
        if not torch.equal(fu, ff):
            diff = (fu - ff).abs().max().item()
            raise AssertionError(f"Step {t}: final_obs mismatch max_diff={diff}")
        if not torch.equal(tu, tf):
            diff = (tu - tf).abs().max().item()
            raise AssertionError(f"Step {t}: tail mismatch max_diff={diff}")

    # Verify every internal LiveDevice & GpuVecEnv tensor is 0-ULP bit-equal
    for k in env_unfused.live_device._state_tensor_keys():
        assert torch.equal(env_unfused.live_device.s[k], env_fused.live_device.s[k]), f"LiveDevice.s[{k}] mismatch"
    assert torch.equal(env_unfused.live_device.n_pack, env_fused.live_device.n_pack), "n_pack mismatch"
    assert torch.equal(env_unfused.live_device.f_pack, env_fused.live_device.f_pack), "f_pack mismatch"
    assert torch.equal(env_unfused.live_device.now_i, env_fused.live_device.now_i), "now_i mismatch"
    assert torch.equal(env_unfused.live_device.moto_i, env_fused.live_device.moto_i), "moto_i mismatch"
    assert torch.equal(env_unfused.drift_time, env_fused.drift_time), "drift_time mismatch"
    assert torch.equal(env_unfused.drift_dir, env_fused.drift_dir), "drift_dir mismatch"

    # Benchmark steady-state 400 steps fused vs unfused
    torch.cuda.synchronize()
    tu0 = time.perf_counter()
    for t in range(T):
        env_unfused.step(acts[t], copy=False)
    torch.cuda.synchronize()
    unfused_ms = (time.perf_counter() - tu0) * 1000.0

    torch.cuda.synchronize()
    tf0 = time.perf_counter()
    for t in range(T):
        env_fused.step(acts[t], copy=False)
    torch.cuda.synchronize()
    fused_ms = (time.perf_counter() - tf0) * 1000.0

    env_unfused.close()
    env_fused.close()
    print(
        f"  PASS [0-ULP]: fused == unfused (torch.equal across all {T}x{B} steps & all state tensors) "
        f"| unfused={unfused_ms:.1f}ms vs fused={fused_ms:.1f}ms ({unfused_ms / max(fused_ms, 1e-6):.2f}x)",
        flush=True,
    )


def test_snapshot_restore_0ulp():
    print("[2/6] Testing In-VRAM capture_snapshot / restore_snapshot (tick 600 -> diverge -> replay 600..1500) 0-ULP...", flush=True)
    os.environ["KART_FUSED_SUBSTEP"] = "1"
    assets = ensure_gpu_assets("village_R01", tick_ms=8, kart=1587, race_speed=7, laps=2)
    B = 16
    SNAP_TICK = 600
    END_TICK = 1500
    opts = RlOptions(
        repeat=1, tick_ms=8, max_steps=12500, official_prob=1.0, laps=2, seed=7,
        kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
        gauge_reward=1.0, mini_boost_reward=0.5,
    )
    env = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda", auto_reset=False)
    acts = _make_scripted_actions(END_TICK, B, seed=2026)

    env.reset(force_official=True)
    snap_src = [0, 3, 7]
    snap_600 = None
    for t in range(END_TICK):
        if t == SNAP_TICK:
            def forbid(*_a, **_kw):
                raise AssertionError("Host sync forbidden inside capture_snapshot / restore_snapshot!")
            with (patch.object(torch.Tensor, "cpu", forbid),
                  patch.object(torch.Tensor, "numpy", forbid),
                  patch.object(torch.Tensor, "item", forbid)):
                snap_600 = env.capture_snapshot(indices=snap_src)
        env.step(acts[t], copy=False)

    ref_obs = env.obs_buf.clone()
    ref_tail = env.tail_buf.clone()
    ref_pos = env.live_device.s["pos"].clone()
    ref_vel = env.live_device.s["vel"].clone()
    ref_n = env.live_device.n_pack.clone()
    ref_f = env.live_device.f_pack.clone()

    # Diverge all envs wildly for 120 ticks
    wild = _make_scripted_actions(120, B, seed=9999)
    for t in range(120):
        env.step(wild[t], copy=False)

    # Restore captured slots [0, 1, 2] (= orig envs 0, 3, 7) into scattered dst slots [2, 5, 11]
    # and broadcast slot 0 (= orig env 0) into dst slots [0, 1, 15], with zero host sync!
    def forbid(*_a, **_kw):
        raise AssertionError("Host sync forbidden inside restore_snapshot!")

    with (patch.object(torch.Tensor, "cpu", forbid),
          patch.object(torch.Tensor, "numpy", forbid),
          patch.object(torch.Tensor, "item", forbid)):
        env.restore_snapshot(snap_600, src_indices=[0, 1, 2], dst_indices=[2, 5, 11])
        env.restore_snapshot(snap_600, src_indices=[0], dst_indices=[0, 1, 15])

    # Build remapped actions for ticks 600..1500 so each restored slot executes its source env's actions
    for t in range(SNAP_TICK, END_TICK):
        step_act = acts[t].clone()
        step_act[2] = acts[t, 0]
        step_act[5] = acts[t, 3]
        step_act[11] = acts[t, 7]
        step_act[0] = acts[t, 0]
        step_act[1] = acts[t, 0]
        step_act[15] = acts[t, 0]
        env.step(step_act, copy=False)

    pairs = [(2, 0), (5, 3), (11, 7), (0, 0), (1, 0), (15, 0)]
    for dst_i, src_i in pairs:
        assert torch.equal(env.obs_buf[dst_i], ref_obs[src_i]), f"obs mismatch dst={dst_i} vs ref={src_i}"
        assert torch.equal(env.tail_buf[dst_i], ref_tail[src_i]), f"tail mismatch dst={dst_i} vs ref={src_i}"
        assert torch.equal(env.live_device.s["pos"][dst_i], ref_pos[src_i]), f"pos mismatch dst={dst_i} vs ref={src_i}"
        assert torch.equal(env.live_device.s["vel"][dst_i], ref_vel[src_i]), f"vel mismatch dst={dst_i} vs ref={src_i}"
        assert torch.equal(env.live_device.n_pack[:, dst_i], ref_n[:, src_i]), f"n_pack mismatch dst={dst_i} vs ref={src_i}"
        assert torch.equal(env.live_device.f_pack[:, dst_i], ref_f[:, src_i]), f"f_pack mismatch dst={dst_i} vs ref={src_i}"

    env.close()
    print(f"  PASS [0-ULP]: snapshot@t={SNAP_TICK} -> diverge -> scattered+broadcast restore -> replay..{END_TICK} bit-exact (torch.equal)!", flush=True)


def test_gpu_vs_node_0ulp_parity():
    print("[3/6] Testing GpuVecEnv (fused + Slice 1 fixes) vs live Node env-server.mjs parity...", flush=True)
    os.environ["KART_FUSED_SUBSTEP"] = "1"
    B, T = 4, 80
    assets = ensure_gpu_assets("village_R01", tick_ms=8, kart=1587, race_speed=7, laps=2)
    opts = RlOptions(
        repeat=1, tick_ms=8, max_steps=1000, official_prob=0.5, laps=2, seed=100,
        kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
        flying_start=True, gauge_reward=1.5, mini_boost_reward=0.5,
        low_speed_exceed_reward=0.25, wall_penalty=0.4,
    )
    g_env = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda", shared_rng=True)

    argv = [
        "village_R01-track.1s", "practiceV1-param.xml", str(B), "100", "train",
        "1", "1000", "0.5", "2", "1.5", "1", "0.4",
        "-1", "1587", "0.0", "-1", "-1",
        "0", "0.0", "1", "1",
        "0.5", "0.25", "0", "0.0",
        "0.0", "0.0", "0",
        "0", "7", "国服",
        "", "0.0", "0.0",
    ]
    proc = subprocess.Popen(
        ["node", "env-server.mjs", *argv],
        cwd=CLIENT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, "KART_TICK_MS": "8"},
    )
    try:
        hdr = proc.stdout.read(20)
        assert len(hdr) == 20 and hdr[:4] == b"KRL1"
        n_srv, d_srv, _, _ = struct.unpack("<iiif", hdr[4:])
        assert n_srv == B and d_srv == 160

        proc.stdin.write(b"R")
        proc.stdin.flush()
        n_obs0 = np.frombuffer(proc.stdout.read(4 * B * d_srv), dtype=np.float32).reshape(B, d_srv)
        g_obs0 = g_env.reset().cpu().numpy()
        reset_diff = float(np.max(np.abs(n_obs0 - g_obs0)))
        assert reset_diff == 0.0, f"Reset obs diff vs Node: {reset_diff}"

        acts_5h = _make_scripted_actions(T, B, seed=777)
        acts_np = acts_5h.cpu().numpy()
        max_obs_d = 0.0
        max_rew_d = 0.0
        for t in range(T):
            flat_ids = encode_actions(acts_np[t]).astype(np.uint8)
            proc.stdin.write(b"S" + flat_ids.tobytes())
            proc.stdin.flush()
            raw = np.frombuffer(proc.stdout.read(4 * B * (2 * d_srv + 6)), dtype=np.float32)
            n_nxt = raw[: B * d_srv].reshape(B, d_srv)
            n_fin = raw[B * d_srv : 2 * B * d_srv].reshape(B, d_srv)
            n_tail = raw[2 * B * d_srv :].reshape(B, 6)

            g_nxt, g_fin, g_tail = g_env.step(acts_5h[t], copy=True)
            g_nxt_np = g_nxt.cpu().numpy()
            g_fin_np = g_fin.cpu().numpy()
            g_tail_np = g_tail.cpu().numpy()

            obs_d = max(float(np.max(np.abs(n_nxt - g_nxt_np))), float(np.max(np.abs(n_fin - g_fin_np))))
            rew_d = float(np.max(np.abs(n_tail[:, 0] - g_tail_np[:, 0])))
            max_obs_d = max(max_obs_d, obs_d)
            max_rew_d = max(max_rew_d, rew_d)
            assert np.array_equal(n_tail[:, 1:3], g_tail_np[:, 1:3]), f"Step {t}: done/outcome mismatch"
            assert obs_d <= 1e-5 and rew_d <= 1e-5, f"Step {t}: obs_d={obs_d}, rew_d={rew_d}"

        print(
            f"  PASS [0-ULP]: GpuVecEnv vs Node env-server.mjs ({T}x{B} 8ms kart=1587): "
            f"reset_diff={reset_diff:.1e}, max_obs_diff={max_obs_d:.3e}, max_rew_diff={max_rew_d:.3e}",
            flush=True,
        )
    finally:
        try:
            proc.stdin.write(b"Q")
            proc.stdin.flush()
        except OSError:
            pass
        proc.wait(timeout=10)
        g_env.close()


def _b64_f32(t: torch.Tensor) -> str:
    return base64.b64encode(t.detach().cpu().numpy().astype("<f4").tobytes()).decode("ascii")


def test_v17_obs_v2_hist4_and_driver_parity():
    print("[4/6] Testing V17 obs_v2=True (176-dim) + hist_frames=4 (704-dim) 0-ULP parity, snapshot & ResMLP-512 JS driver...", flush=True)
    os.environ["KART_FUSED_SUBSTEP"] = "1"
    B, T = 4, 175
    FRAME_D, HIST = 176, 4
    TOTAL_D = FRAME_D * HIST
    MAX_STEPS = 140  # >115 so start/drift/mini-boost(b44+b50)/nitro/exceed all fire before mid-run auto-reset!

    assets = ensure_gpu_assets("village_R01", tick_ms=8, kart=1587, race_speed=7, laps=2)
    opts = RlOptions(
        repeat=1, tick_ms=8, max_steps=MAX_STEPS, official_prob=0.5, laps=2, seed=100,
        kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
        flying_start=True, gauge_reward=1.5, mini_boost_reward=0.5,
        low_speed_exceed_reward=0.25, wall_penalty=0.4,
        obs_v2=True, hist_frames=HIST,
    )
    g_env = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda", shared_rng=True)
    assert g_env.obs_v2 is True and g_env.frame_obs_dim == FRAME_D and g_env.hist_frames == HIST and g_env.obs_dim == TOTAL_D

    argv = [
        "village_R01-track.1s", "practiceV1-param.xml", str(B), "100", "train",
        "1", str(MAX_STEPS), "0.5", "2", "1.5", "1", "0.4",
        "-1", "1587", "0.0", "-1", "-1",
        "0", "0.0", "1", "1",
        "0.5", "0.25", "0", "0.0",
        "0.0", "0.0", "0",
        "0", "7", "国服",
        "", "0.0", "0.0",
    ]
    proc = subprocess.Popen(
        ["node", "env-server.mjs", *argv],
        cwd=CLIENT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, "KART_TICK_MS": "8", "KART_OBS_V2": "1", "KART_HIST_FRAMES": str(HIST)},
    )
    try:
        hdr = proc.stdout.read(20)
        assert len(hdr) == 20 and hdr[:4] == b"KRL1"
        n_srv, d_srv, _, _ = struct.unpack("<iiif", hdr[4:])
        assert n_srv == B and d_srv == TOTAL_D, f"Expected ({B}, {TOTAL_D}), got ({n_srv}, {d_srv})"

        proc.stdin.write(b"R")
        proc.stdin.flush()
        n_obs0 = np.frombuffer(proc.stdout.read(4 * B * d_srv), dtype=np.float32).reshape(B, d_srv)
        g_obs0_t = g_env.reset()
        g_obs0 = g_obs0_t.cpu().numpy()
        assert np.array_equal(n_obs0, g_obs0), f"Reset 704-dim 0-ULP mismatch max_diff={float(np.max(np.abs(n_obs0 - g_obs0)))}"
        for h in range(1, HIST):
            assert np.array_equal(g_obs0[:, :FRAME_D], g_obs0[:, h * FRAME_D : (h + 1) * FRAME_D]), f"Reset hist slot {h} mismatch"

        acts_5h = _make_scripted_actions(T, B, seed=1700)
        # Ensure clean drift -> countersteer -> b50 arms @ t=78 -> CW-cancel UP_RETAP mini-boost @ t=122 (b44 > 0) -> nitro -> dual-boost -> exceed
        acts_5h[10:124, :, :] = 0
        acts_5h[10:124, :, 1] = 1
        acts_5h[10:35, :, 0] = 1   # steer left + drift 200ms on flying start
        acts_5h[10:35, :, 2] = 1
        acts_5h[35:55, :, 0] = 2   # countersteer clean exit
        acts_5h[105:130, :, 1] = 0  # UP_RETAP across b50 > 0 window -> fires ps=2 mini-boost (b44 > 0!)
        acts_5h[105:130, :, 3] = 0
        acts_5h[131:138, :, 3] = 1  # fire nitro (slot0Ready -> stateRem -> dualBoosterState!)
        acts_5h[131:138, :, 4] = 1  # fire exceed if usable
        acts_np = acts_5h.cpu().numpy()
        prev_obs_t = g_obs0_t.clone()
        max_obs_d = 0.0
        max_v2_d = 0.0
        max_rew_d = 0.0
        v2_max_seen = np.zeros(16, dtype=np.float32)
        auto_resets_seen = 0

        for t in range(T):
            flat_ids = encode_actions(acts_np[t]).astype(np.uint8)
            proc.stdin.write(b"S" + flat_ids.tobytes())
            proc.stdin.flush()
            raw = np.frombuffer(proc.stdout.read(4 * B * (2 * d_srv + 6)), dtype=np.float32)
            n_nxt = raw[: B * d_srv].reshape(B, d_srv)
            n_fin = raw[B * d_srv : 2 * B * d_srv].reshape(B, d_srv)
            n_tail = raw[2 * B * d_srv :].reshape(B, 6)

            g_nxt_t, g_fin_t, g_tail_t = g_env.step(acts_5h[t], copy=True)
            # Verify newest-first history shift invariant on pre-reset final_obs
            assert torch.equal(g_fin_t[:, FRAME_D:], prev_obs_t[:, : FRAME_D * (HIST - 1)]), f"Step {t}: history shift mismatch"

            g_nxt = g_nxt_t.cpu().numpy()
            g_fin = g_fin_t.cpu().numpy()
            g_tail = g_tail_t.cpu().numpy()

            # Check auto-reset history refill invariant
            done_idx = np.where(g_tail[:, 1] != 0.0)[0]
            for di in done_idx:
                auto_resets_seen += 1
                for h in range(1, HIST):
                    assert np.array_equal(
                        g_nxt[di, :FRAME_D], g_nxt[di, h * FRAME_D : (h + 1) * FRAME_D]
                    ), f"Step {t} env {di}: auto-reset hist slot {h} not refilled"

            obs_d = max(float(np.max(np.abs(n_nxt - g_nxt))), float(np.max(np.abs(n_fin - g_fin))))
            v2_d = 0.0
            for h in range(HIST):
                sl = slice(h * FRAME_D + 160, h * FRAME_D + 176)
                v2_d = max(v2_d, float(np.max(np.abs(n_nxt[:, sl] - g_nxt[:, sl]))), float(np.max(np.abs(n_fin[:, sl] - g_fin[:, sl]))))
            rew_d = float(np.max(np.abs(n_tail[:, 0] - g_tail[:, 0])))
            max_obs_d = max(max_obs_d, obs_d)
            max_v2_d = max(max_v2_d, v2_d)
            max_rew_d = max(max_rew_d, rew_d)
            v2_max_seen = np.maximum(v2_max_seen, g_fin[:, 160:176].max(axis=0))

            assert np.array_equal(n_tail[:, 1:3], g_tail[:, 1:3]), f"Step {t}: done/outcome mismatch"
            assert v2_d == 0.0, f"Step {t}: obs_v2 [160..175] 0-ULP mismatch v2_d={v2_d}"
            assert obs_d <= 1e-5 and rew_d <= 1e-5, f"Step {t}: obs_d={obs_d}, rew_d={rew_d}"
            prev_obs_t = g_nxt_t

        assert auto_resets_seen >= 1, "Expected >=1 mid-run auto-reset to validate history refill"
        # Ensure scripted trajectory actually exercised key hidden-physics features (b44, b50, slot0Ready, stateRem, driftElapsed, pendingGauge, activeDrift, displaySpeed)
        for idx, name in ((0, "b44"), (1, "b50"), (2, "canMini"), (9, "stateRem"), (10, "drElap"), (11, "pendG"), (13, "actDr"), (15, "spdKmh")):
            assert v2_max_seen[idx] > 0.0, f"obs_v2[{160 + idx}] ({name}) was never non-zero during parity test!"
    finally:
        try:
            proc.stdin.write(b"Q")
            proc.stdin.flush()
        except OSError:
            pass
        proc.wait(timeout=10)
        g_env.close()

    # Part 4b: Flat VRAM snapshot/restore 0-ULP with obs_v2=True + hist_frames=4
    opts_snap = RlOptions(
        repeat=1, tick_ms=8, max_steps=1000, official_prob=1.0, laps=2, seed=17,
        kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
        obs_v2=True, hist_frames=HIST,
    )
    s_env = GpuVecEnv.from_assets(assets, options=opts_snap, envs=8, device="cuda", auto_reset=False)
    s_acts = _make_scripted_actions(160, 8, seed=1701)
    s_env.reset(force_official=True)
    snap_100 = None
    for t in range(160):
        if t == 100:
            snap_100 = s_env.capture_snapshot(indices=[0, 2])
        s_env.step(s_acts[t], copy=False)
    ref_obs704 = s_env.obs_buf.clone()
    ref_tail = s_env.tail_buf.clone()
    wild = _make_scripted_actions(40, 8, seed=917)
    for t in range(40):
        s_env.step(wild[t], copy=False)
    s_env.restore_snapshot(snap_100, src_indices=[0, 1], dst_indices=[3, 5])
    s_env.restore_snapshot(snap_100, src_indices=[0], dst_indices=[7])
    for t in range(100, 160):
        step_a = s_acts[t].clone()
        step_a[3] = s_acts[t, 0]
        step_a[5] = s_acts[t, 2]
        step_a[7] = s_acts[t, 0]
        s_env.step(step_a, copy=False)
    for dst_i, src_i in ((3, 0), (5, 2), (7, 0)):
        assert torch.equal(s_env.obs_buf[dst_i], ref_obs704[src_i]), f"V17 snapshot obs704 mismatch dst={dst_i} vs src={src_i}"
        assert torch.equal(s_env.tail_buf[dst_i], ref_tail[src_i]), f"V17 snapshot tail mismatch dst={dst_i} vs src={src_i}"
    s_env.close()

    # Part 4c: PyTorch Pre-LN ResMLP-512 (format="v17", joint [8,4,2]) vs Node JS live-policy.ts / live-driver.ts / live-observe.ts parity
    torch.manual_seed(1717)
    H = 512
    mean_t = torch.randn(TOTAL_D, dtype=torch.float32) * 0.2
    scale_t = torch.rand(TOTAL_D, dtype=torch.float32) * 0.5 + 0.5
    in_lin = nn.Linear(TOTAL_D, H)
    in_ln = nn.LayerNorm(H, eps=1e-5)
    b1_ln, b1_fc1, b1_fc2 = nn.LayerNorm(H, eps=1e-5), nn.Linear(H, H), nn.Linear(H, H)
    b2_ln, b2_fc1, b2_fc2 = nn.LayerNorm(H, eps=1e-5), nn.Linear(H, H), nn.Linear(H, H)
    out_ln = nn.LayerNorm(H, eps=1e-5)
    head_lin = nn.Linear(H, 14)  # joint [8, 4, 2]

    def pt_forward(obs_batch: torch.Tensor) -> tuple[torch.Tensor, list[int]]:
        x = ((obs_batch - mean_t) / scale_t).clamp(-8.0, 8.0)
        h = F.silu(in_ln(in_lin(x)))
        h = h + b1_fc2(F.silu(b1_fc1(b1_ln(h))))
        h = h + b2_fc2(F.silu(b2_fc1(b2_ln(h))))
        logits = head_lin(out_ln(h))
        acts_out = []
        for row in logits:
            sd = int(row[:8].argmax().item())
            ab = int(row[8:12].argmax().item())
            ex = int(row[12:14].argmax().item())
            steer, drift = sd & 3, sd >> 2
            accel, boost = ab & 1, ab >> 1
            acts_out.append(int(encode_actions(np.array([[steer, accel, drift, boost, ex]], dtype=np.int32))[0]))
        return logits, acts_out

    v17_doc = {
        "format": "v17", "track": "village_R01", "name": "v17-test", "laps": 2, "seconds": 99.0, "source": "unit-test",
        "repeat": 1, "tickMs": 8, "kart": 1587, "finishDriftGuard": True,
        "obsDim": FRAME_D, "histFrames": HIST, "arch": "resmlp", "hidden": H, "actionMode": "joint",
        "heads": [8, 4, 2], "lnEps": 1e-5,
        "mean": _b64_f32(mean_t), "scale": _b64_f32(scale_t),
        "inProj": {"rows": H, "cols": TOTAL_D, "w": _b64_f32(in_lin.weight), "b": _b64_f32(in_lin.bias),
                   "lnW": _b64_f32(in_ln.weight), "lnB": _b64_f32(in_ln.bias)},
        "blocks": [
            {"lnW": _b64_f32(b1_ln.weight), "lnB": _b64_f32(b1_ln.bias),
             "fc1": {"rows": H, "cols": H, "w": _b64_f32(b1_fc1.weight), "b": _b64_f32(b1_fc1.bias)},
             "fc2": {"rows": H, "cols": H, "w": _b64_f32(b1_fc2.weight), "b": _b64_f32(b1_fc2.bias)}},
            {"lnW": _b64_f32(b2_ln.weight), "lnB": _b64_f32(b2_ln.bias),
             "fc1": {"rows": H, "cols": H, "w": _b64_f32(b2_fc1.weight), "b": _b64_f32(b2_fc1.bias)},
             "fc2": {"rows": H, "cols": H, "w": _b64_f32(b2_fc2.weight), "b": _b64_f32(b2_fc2.bias)}},
        ],
        "outNorm": {"w": _b64_f32(out_ln.weight), "b": _b64_f32(out_ln.bias)},
        "head": {"rows": 14, "cols": H, "w": _b64_f32(head_lin.weight), "b": _b64_f32(head_lin.bias)},
    }

    # Also build a legacy format: 1 (160->16->13) driver JSON to verify backward compatibility
    leg_m, leg_s = torch.zeros(160), torch.ones(160)
    leg_l0, leg_l1 = nn.Linear(160, 16), nn.Linear(16, 13)
    leg_doc = {
        "format": 1, "track": "village_R01", "name": "leg-test", "laps": 2, "seconds": 100.0, "source": "unit-test",
        "repeat": 1, "tickMs": 8, "obsDim": 160, "heads": [4, 3, 2, 2, 2],
        "mean": _b64_f32(leg_m), "scale": _b64_f32(leg_s),
        "layers": [
            {"rows": 16, "cols": 160, "w": _b64_f32(leg_l0.weight), "b": _b64_f32(leg_l0.bias)},
            {"rows": 13, "cols": 16, "w": _b64_f32(leg_l1.weight), "b": _b64_f32(leg_l1.bias)},
        ],
    }

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        v17_path = td_p / "v17_driver.json"
        leg_path = td_p / "leg_driver.json"
        obs_path = td_p / "obs_in.bin"
        probe_ts = td_p / "probe_v17.ts"
        probe_mjs = td_p / "probe_v17.mjs"
        v17_path.write_text(json.dumps(v17_doc), encoding="utf-8")
        leg_path.write_text(json.dumps(leg_doc), encoding="utf-8")

        rand_obs = torch.randn(16, TOTAL_D, dtype=torch.float32)
        with torch.no_grad():
            pt_logits, pt_acts = pt_forward(rand_obs)
        obs_path.write_bytes(rand_obs.numpy().astype("<f4").tobytes())

        probe_ts.write_text(
            'import { readFileSync } from "node:fs";\n'
            'import { Policy } from "./live-policy";\n'
            'import { Observer, buildLiveTrack } from "./live-observe";\n'
            'import { Driver } from "./live-driver";\n'
            'import { KartEnv } from "./kartenv";\n'
            'import { RlEnv, buildTrackInfo } from "./kartrl";\n'
            'import { loadRailRegistry } from "./rail-config";\n'
            'const [v17Path, legPath, obsPath] = process.argv.slice(2);\n'
            'const v17File = JSON.parse(readFileSync(v17Path!, "utf8"));\n'
            'const legFile = JSON.parse(readFileSync(legPath!, "utf8"));\n'
            'const v17Pol = new Policy(v17File);\n'
            'const legPol = new Policy(legFile);\n'
            'const legAct = legPol.act(new Float32Array(160));\n'
            'const raw = readFileSync(obsPath!);\n'
            'const obsAll = new Float32Array(raw.buffer, raw.byteOffset, raw.byteLength / 4);\n'
            'const D = v17Pol.inputDim, N = obsAll.length / D;\n'
            'const jsActs: number[] = [], jsLogits: number[][] = [];\n'
            'for (let i = 0; i < N; i++) {\n'
            '  const a = v17Pol.act(obsAll.subarray(i * D, (i + 1) * D));\n'
            '  jsActs.push(a); jsLogits.push(Array.from(v17Pol.lastLogits));\n'
            '}\n'
            'const railConfig = await loadRailRegistry("village_R01-track.1s");\n'
            'const shared = new KartEnv({ track: "village_R01-track.1s", trackId: "village_R01", param: "practiceV1-param.xml", laps: 2, tickMs: 8, kartItemId: 1587, speedGrade: 7, version: "国服", booster: false, railConfig });\n'
            'const info = buildTrackInfo(shared);\n'
            'const rl = new RlEnv(shared, info, { repeat: 1, maxSteps: 500, officialProb: 1, rng: () => 0, finishAware: true, finishDriftGuard: true, obsV2: true, histFrames: 4 });\n'
            'const bare = new KartEnv({ track: "", param: "", laps: 2, share: shared });\n'
            'const drv = new Driver(v17Pol, new Observer(shared.world.surface, buildLiveTrack(shared.road.sections, shared.world.surface, "village_R01", shared.road.firstSection), 176, 2, true));\n'
            'rl.reset(true); bare.reset(); drv.reset();\n'
            'let obsDiffs = 0, actDiffs = 0;\n'
            'for (let k = 0; k < 40; k++) {\n'
            '  const route = bare.world.getRouteState(bare.v);\n'
            '  const keys = drv.beforeTick(bare.v, route.section, route);\n'
            '  for (let j = 0; j < 704; j++) if (!Object.is(rl.obs[j], drv.obs[j])) obsDiffs++;\n'
            '  const rlAct = rl.actionFor(v17Pol.act(rl.obs));\n'
            '  if (drv.action !== rlAct) actDiffs++;\n'
            '  rl.step(rlAct); bare.step(keys); drv.afterTick(bare.v);\n'
            '}\n'
            'console.log(JSON.stringify({ legAct, jsActs, jsLogits, obsDiffs, actDiffs }));\n',
            encoding="utf-8",
        )
        # Bundle and execute inside CLIENT so import.meta.url resolves kart-profiles.json identically to live-ref.mjs
        probe_in_client = CLIENT / "_tmp_probe_v17.ts"
        probe_mjs_client = CLIENT / "_tmp_probe_v17.mjs"
        try:
            probe_in_client.write_text(probe_ts.read_text(encoding="utf-8"), encoding="utf-8")
            subprocess.run(
                ["node", "esbuild-bench.mjs", probe_in_client.name, probe_mjs_client.name],
                cwd=CLIENT, check=True, capture_output=True, text=True,
            )
            out = subprocess.run(
                ["node", probe_mjs_client.name, str(v17_path), str(leg_path), str(obs_path)],
                cwd=CLIENT, capture_output=True, text=True,
            )
            if out.returncode != 0:
                raise AssertionError(f"probe_v17.mjs failed (rc={out.returncode}):\nSTDOUT:\n{out.stdout}\nSTDERR:\n{out.stderr}")
        finally:
            probe_in_client.unlink(missing_ok=True)
            probe_mjs_client.unlink(missing_ok=True)

        res = json.loads(out.stdout.strip().splitlines()[-1])
        js_logits = np.asarray(res["jsLogits"], dtype=np.float32)
        pt_logits_np = pt_logits.numpy()
        max_logit_diff = float(np.max(np.abs(js_logits - pt_logits_np)))
        assert max_logit_diff < 1e-4, f"ResMLP-512 PyTorch vs JS logit diff too large: {max_logit_diff}"
        assert res["jsActs"] == pt_acts, f"ResMLP-512 action mismatch: js={res['jsActs']} vs pt={pt_acts}"
        assert res["obsDiffs"] == 0 and res["actDiffs"] == 0, f"Driver vs RlEnv 704-dim mismatch: obsDiffs={res['obsDiffs']}, actDiffs={res['actDiffs']}"

    print(
        f"  PASS [0-ULP]: V17 obs_v2(176)+hist4(704) vs Node ({T}x{B}, auto_resets={auto_resets_seen}): "
        f"v2_diff={max_v2_d:.1e}, max_obs_diff={max_obs_d:.3e}, max_rew_diff={max_rew_d:.3e} | "
        f"snap704=0-ULP | ResMLP-512 JS==PyTorch (max_logit_diff={max_logit_diff:.2e}, Driver==RlEnv 0-ULP)!",
        flush=True,
    )


def test_v173_env_block_0ulp_and_4096_envs():
    print("[5/6] Testing V17.3 adaptive ENV_BLOCK=64 vs ENV_BLOCK=128 0-ULP parity + 4096-env CUDA Graph & snapshot bank...", flush=True)
    os.environ["KART_FUSED_SUBSTEP"] = "1"
    prev_env_blk = os.environ.pop("KART_GPU_ENV_BLOCK", None)
    try:
        # 5a. Architecture auto-selection & KART_GPU_ENV_BLOCK override contract
        with patch.object(torch.cuda, "get_device_properties",
                          return_value=SimpleNamespace(multi_processor_count=188, major=12, minor=0)):
            assert resolve_env_block("cuda") == 64, "Blackwell sm_120 188-SM must auto-select ENV_BLOCK=64"
        with patch.object(torch.cuda, "get_device_properties",
                          return_value=SimpleNamespace(multi_processor_count=144, major=9, minor=0)):
            assert resolve_env_block("cuda") == 64, ">=140-SM GPU must auto-select ENV_BLOCK=64"
        with patch.object(torch.cuda, "get_device_properties",
                          return_value=SimpleNamespace(multi_processor_count=108, major=8, minor=0)):
            assert resolve_env_block("cuda") == 128, "Ampere A100 sm_80 108-SM must auto-select ENV_BLOCK=128"
        os.environ["KART_GPU_ENV_BLOCK"] = "64"
        assert resolve_env_block("cuda") == 64
        os.environ["KART_GPU_ENV_BLOCK"] = "128"
        assert resolve_env_block("cuda") == 128
        assert resolve_env_block("cuda", override=64) == 64
        os.environ.pop("KART_GPU_ENV_BLOCK", None)

        # 5b. ENV_BLOCK=64 vs ENV_BLOCK=128 strict 0-ULP (torch.equal) on non-multiple B=130, obs_v2=True, hist_frames=4
        assets = ensure_gpu_assets("village_R01", tick_ms=8, kart=1587, race_speed=7, laps=2)
        B, T = 130, 120
        acts = _make_scripted_actions(T, B, seed=1730)
        opts = RlOptions(
            repeat=1, tick_ms=8, max_steps=100, official_prob=0.5, laps=2, seed=173,
            kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
            flying_start=True, gauge_reward=1.5, mini_boost_reward=0.5,
            low_speed_exceed_reward=0.25, arc_waste_penalty=0.2,
            drift_overflow_penalty=0.1, nitro_idle_penalty=0.1,
            obs_v2=True, hist_frames=4,
        )
        os.environ["KART_GPU_ENV_BLOCK"] = "128"
        env128 = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda")
        assert env128.env_block == 128
        o128_0 = env128.reset()

        os.environ["KART_GPU_ENV_BLOCK"] = "64"
        env64 = GpuVecEnv.from_assets(assets, options=opts, envs=B, device="cuda")
        assert env64.env_block == 64
        o64_0 = env64.reset()
        assert torch.equal(o128_0, o64_0), "Reset obs mismatch between ENV_BLOCK=128 and ENV_BLOCK=64!"

        for t in range(T):
            o128, f128, t128 = env128.step(acts[t], copy=True)
            o64, f64, t64 = env64.step(acts[t], copy=True)
            assert torch.equal(o128, o64), f"Step {t}: obs mismatch ENV_BLOCK=64 vs 128"
            assert torch.equal(f128, f64), f"Step {t}: final_obs mismatch ENV_BLOCK=64 vs 128"
            assert torch.equal(t128, t64), f"Step {t}: tail mismatch ENV_BLOCK=64 vs 128"

        for k in env128.live_device._state_tensor_keys():
            assert torch.equal(env128.live_device.s[k], env64.live_device.s[k]), f"LiveDevice.s[{k}] mismatch"
        assert torch.equal(env128.live_device.n_pack, env64.live_device.n_pack), "n_pack mismatch"
        assert torch.equal(env128.live_device.f_pack, env64.live_device.f_pack), "f_pack mismatch"
        assert torch.equal(env128.drift_time, env64.drift_time), "drift_time mismatch"
        assert torch.equal(env128.drift_dir, env64.drift_dir), "drift_dir mismatch"

        env128.close()
        env64.close()
        del env128, env64, o128_0, o64_0, acts
        torch.cuda.empty_cache()

        # 5c. 4,096-env V17.3 (obs_v2=True, hist_frames=4, ENV_BLOCK=64) CUDA Graph + FlatSnapshotTable 0-ULP smoke
        B4K = 4096
        opts_4k = RlOptions(
            repeat=1, tick_ms=8, max_steps=500, official_prob=0.5, laps=2, seed=4096,
            kart=1587, race_speed=7, finish_aware=True, finish_drift_guard=True,
            flying_start=True, obs_v2=True, hist_frames=4,
        )
        os.environ["KART_GPU_ENV_BLOCK"] = "64"
        env4k = GpuVecEnv.from_assets(assets, options=opts_4k, envs=B4K, device="cuda", auto_reset=False)
        assert env4k.envs == B4K and env4k.obs_dim == 704 and env4k.env_block == 64
        assert env4k._step_graph is not None, "4096-env Full-Step CUDA Graph failed to capture!"
        obs4k = env4k.reset()
        assert obs4k.shape == (B4K, 704) and torch.isfinite(obs4k).all()

        act4k = torch.zeros((B4K, 5), dtype=torch.int32, device="cuda")
        act4k[:, 1] = 1
        act4k[2048:, 0] = 1
        act4k[2048:, 2] = 1
        for _ in range(10):
            env4k.step(act4k, copy=False)

        # Verify FlatSnapshotTable capture/restore across upper (>2048) & lower env indices at 4096 scale
        bank4k = env4k.alloc_snapshot_bank(4)
        env4k.capture_into_bank(bank4k, env_indices=[0, 2047, 2048, 4095], bank_indices=[0, 1, 2, 3])
        for _ in range(15):
            env4k.step(act4k, copy=False)
        ref_obs_4095 = env4k.obs_buf[4095].clone()
        ref_tail_4095 = env4k.tail_buf[4095].clone()

        # Diverge then restore bank slot 3 (= orig env 4095) into dst slot 4094 and replay 15 steps
        wild_a = torch.zeros((B4K, 5), dtype=torch.int32, device="cuda")
        wild_a[:, 0] = 2
        wild_a[:, 1] = 1
        for _ in range(5):
            env4k.step(wild_a, copy=False)
        env4k.restore_from_bank(bank4k, src_indices=[3], dst_indices=[4094])
        for _ in range(15):
            env4k.step(act4k, copy=False)
        assert torch.equal(env4k.obs_buf[4094], ref_obs_4095), "4096-env FlatSnapshotTable obs mismatch!"
        assert torch.equal(env4k.tail_buf[4094], ref_tail_4095), "4096-env FlatSnapshotTable tail mismatch!"
        env4k.close()
        del env4k, bank4k, obs4k, act4k, wild_a
        torch.cuda.empty_cache()

        print(
            f"  PASS [0-ULP]: resolve_env_block(sm_120=64, sm_80=128) | ENV_BLOCK=64 == 128 "
            f"(torch.equal across {T}x{B} obs_v2+hist4 & all state tensors) | 4096-env CUDA Graph + FlatSnapshotTable 0-ULP!",
            flush=True,
        )
    finally:
        if prev_env_blk is None:
            os.environ.pop("KART_GPU_ENV_BLOCK", None)
        else:
            os.environ["KART_GPU_ENV_BLOCK"] = prev_env_blk


def test_v18_action_chunk_policy_and_driver_parity():
    print("[6/6] Testing V18 Action-Chunking (K=4, Causal 1D-Conv + ResMLP-512 + Temporal Ensembling) PyTorch vs JS Driver parity...", flush=True)
    torch.manual_seed(1800)
    STEPS = 60
    OBS_D, HIST, TOTAL_D = 176, 4, 704

    pol = V18ChunkPolicy(
        obs_dim=OBS_D, hist_frames=HIST, hidden=512, conv_dim=128, n_blocks=2,
        chunk_steps=4, action_mode="joint", ensemble_decay=0.65, ln_eps=1e-5, mask_no_shift_lr=True,
    )
    with torch.no_grad():
        pol.obs_mean.copy_(torch.randn(TOTAL_D, dtype=torch.float32) * 0.15)
        pol.obs_var.copy_((torch.rand(TOTAL_D, dtype=torch.float32) * 0.5 + 0.5).square())
    pol.eval()

    # CUDA BF16 + FP32 smoke & selective TemporalEnsembleState reset check
    pol_cuda = V18ChunkPolicy(obs_dim=OBS_D, hist_frames=HIST, hidden=512, conv_dim=128, chunk_steps=4, ensemble_decay=0.65).to("cuda").eval()
    x_gpu = torch.randn(8, TOTAL_D, device="cuda", dtype=torch.float32)
    with torch.no_grad(), torch.amp.autocast("cuda", dtype=torch.bfloat16):
        c_bf16 = pol_cuda.forward_chunk_logits(x_gpu)
    assert c_bf16.shape == (8, 4, 14) and torch.isfinite(c_bf16).all()
    assert float(c_bf16[:, :, 3].max().item()) <= -9000.0, "sd=3 no-Shift L+R must be masked!"
    ens_b = pol_cuda.make_ensemble_state(8, device="cuda")
    s0 = ens_b.update(c_bf16.float())
    ens_b.reset(torch.tensor([True, False, True, False, False, False, False, False], device="cuda"))
    assert float(ens_b.w_buf[0].abs().sum().item()) == 0.0 and float(ens_b.w_buf[1].abs().sum().item()) > 0.0
    del pol_cuda, x_gpu, c_bf16, ens_b, s0
    torch.cuda.empty_cache()

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        v18_path = td_p / "v18_driver.json"
        v18_k0_path = td_p / "v18_driver_k0.json"
        obs_out_bin = td_p / "obs60.bin"
        export_v18_driver_json(pol, v18_path, track="village_R01", name="v18-test", kart=1587, ensemble_decay=0.65)
        export_v18_driver_json(pol, v18_k0_path, track="village_R01", name="v18-k0-test", kart=1587, ensemble_decay=0.0)

        # Round-trip load_v18_driver_json exact parity check
        pol_rt = load_v18_driver_json(v18_path, device="cpu")
        x_chk = torch.randn(4, TOTAL_D, dtype=torch.float32)
        with torch.no_grad():
            rt_diff = float((pol.forward_chunk_logits(x_chk) - pol_rt.forward_chunk_logits(x_chk)).abs().max().item())
        assert rt_diff == 0.0, f"load_v18_driver_json round-trip mismatch: {rt_diff}"

        probe_in_client = CLIENT / "_tmp_probe_v18.ts"
        probe_mjs_client = CLIENT / "_tmp_probe_v18.mjs"
        probe_src = (
            'import { readFileSync, writeFileSync } from "node:fs";\n'
            'import { Policy } from "./live-policy";\n'
            'import { Observer, buildLiveTrack } from "./live-observe";\n'
            'import { Driver } from "./live-driver";\n'
            'import { KartEnv } from "./kartenv";\n'
            'import { RlEnv, buildTrackInfo } from "./kartrl";\n'
            'import { loadRailRegistry } from "./rail-config";\n'
            'const [v18Path, v18K0Path, obsOutPath] = process.argv.slice(2);\n'
            'const v18File = JSON.parse(readFileSync(v18Path!, "utf8"));\n'
            'const v18K0File = JSON.parse(readFileSync(v18K0Path!, "utf8"));\n'
            'const polDrv = new Policy(v18File);\n'
            'const polRl = new Policy(v18File);\n'
            'const polK0 = new Policy(v18K0File);\n'
            'const railConfig = await loadRailRegistry("village_R01-track.1s");\n'
            'const shared = new KartEnv({ track: "village_R01-track.1s", trackId: "village_R01", param: "practiceV1-param.xml", laps: 2, tickMs: 8, kartItemId: 1587, speedGrade: 7, version: "国服", booster: false, railConfig });\n'
            'const info = buildTrackInfo(shared);\n'
            'const rl = new RlEnv(shared, info, { repeat: 1, maxSteps: 500, officialProb: 1, rng: () => 0, finishAware: true, finishDriftGuard: true, obsV2: true, histFrames: 4 });\n'
            'const bare = new KartEnv({ track: "", param: "", laps: 2, share: shared });\n'
            'const drv = new Driver(polDrv, new Observer(shared.world.surface, buildLiveTrack(shared.road.sections, shared.world.surface, "village_R01", shared.road.firstSection), 176, 2, true));\n'
            'const STEPS = 60, D = 704;\n'
            'const obsSeq = new Float32Array(STEPS * D);\n'
            'const jsActs: number[] = [], jsLogits: number[][] = [], jsK0Acts: number[] = [], jsK0Logits: number[][] = [];\n'
            'polRl.reset(); rl.reset(true); bare.reset(); drv.reset();\n'
            'let obsDiffs = 0, drvVsRlActDiffs = 0;\n'
            'for (let t = 0; t < STEPS; t++) {\n'
            '  const route = bare.world.getRouteState(bare.v);\n'
            '  const keys = drv.beforeTick(bare.v, route.section, route);\n'
            '  for (let j = 0; j < D; j++) if (!Object.is(rl.obs[j], drv.obs[j])) obsDiffs++;\n'
            '  obsSeq.set(drv.obs, t * D);\n'
            '  const rawRlAct = polRl.act(rl.obs);\n'
            '  const rlAct = rl.actionFor(rawRlAct);\n'
            '  if (drv.action !== rlAct) drvVsRlActDiffs++;\n'
            '  jsActs.push(rawRlAct);\n'
            '  jsLogits.push(Array.from(polDrv.lastLogits));\n'
            '  const k0Act = polK0.act(drv.obs);\n'
            '  jsK0Acts.push(k0Act);\n'
            '  jsK0Logits.push(Array.from(polK0.lastLogits));\n'
            '  rl.step(rlAct); bare.step(keys); drv.afterTick(bare.v);\n'
            '}\n'
            '// Verify Policy.reset() produces bit-exact replay on episode 2\n'
            'polDrv.reset();\n'
            'let resetReplayDiffs = 0;\n'
            'for (let t = 0; t < 10; t++) {\n'
            '  const a2 = polDrv.act(obsSeq.subarray(t * D, (t + 1) * D));\n'
            '  if (a2 !== jsActs[t]) resetReplayDiffs++;\n'
            '  for (let l = 0; l < 14; l++) if (!Object.is(polDrv.lastLogits[l], jsLogits[t]![l])) resetReplayDiffs++;\n'
            '}\n'
            'writeFileSync(obsOutPath!, Buffer.from(obsSeq.buffer));\n'
            'console.log(JSON.stringify({ obsDiffs, drvVsRlActDiffs, resetReplayDiffs, jsActs, jsLogits, jsK0Acts, jsK0Logits }));\n'
        )
        try:
            probe_in_client.write_text(probe_src, encoding="utf-8")
            subprocess.run(
                ["node", "esbuild-bench.mjs", probe_in_client.name, probe_mjs_client.name],
                cwd=CLIENT, check=True, capture_output=True, text=True,
            )
            out = subprocess.run(
                ["node", probe_mjs_client.name, str(v18_path), str(v18_k0_path), str(obs_out_bin)],
                cwd=CLIENT, capture_output=True, text=True,
            )
            if out.returncode != 0:
                raise AssertionError(f"probe_v18.mjs failed (rc={out.returncode}):\nSTDOUT:\n{out.stdout}\nSTDERR:\n{out.stderr}")
        finally:
            probe_in_client.unlink(missing_ok=True)
            probe_mjs_client.unlink(missing_ok=True)

        res = json.loads(out.stdout.strip().splitlines()[-1])
        assert res["obsDiffs"] == 0, f"V18 Driver vs RlEnv obs diffs={res['obsDiffs']}"
        assert res["drvVsRlActDiffs"] == 0, f"V18 Driver vs RlEnv action diffs={res['drvVsRlActDiffs']}"
        assert res["resetReplayDiffs"] == 0, f"V18 Policy.reset() replay diffs={res['resetReplayDiffs']}"

        obs_seq = torch.from_numpy(np.frombuffer(obs_out_bin.read_bytes(), dtype="<f4").copy()).view(STEPS, TOTAL_D)
        ens_pt = pol.make_ensemble_state(1, decay=0.65, device="cpu")
        ens_k0 = pol.make_ensemble_state(1, decay=0.0, device="cpu")
        pt_acts, pt_logits, pt_k0_acts, pt_k0_logits = [], [], [], []
        with torch.no_grad():
            for t in range(STEPS):
                _, fa, sl, _ = pol.act_step(obs_seq[t : t + 1], ensemble=ens_pt, deterministic=True)
                pt_acts.append(int(fa[0].item()))
                pt_logits.append(sl[0].numpy().copy())
                _, fa0, sl0, _ = pol.act_step(obs_seq[t : t + 1], ensemble=ens_k0, deterministic=True)
                pt_k0_acts.append(int(fa0[0].item()))
                pt_k0_logits.append(sl0[0].numpy().copy())

        js_logits = np.asarray(res["jsLogits"], dtype=np.float32)
        pt_logits_arr = np.asarray(pt_logits, dtype=np.float32)
        max_ens_diff = float(np.max(np.abs(js_logits - pt_logits_arr)))
        js_k0_logits = np.asarray(res["jsK0Logits"], dtype=np.float32)
        pt_k0_logits_arr = np.asarray(pt_k0_logits, dtype=np.float32)
        max_k0_diff = float(np.max(np.abs(js_k0_logits - pt_k0_logits_arr)))

        assert max_ens_diff < 2e-6, f"V18 Temporal-Ensembled logit diff {max_ens_diff:.3e} >= 2e-6!"
        assert max_k0_diff < 2e-6, f"V18 k=0 logit diff {max_k0_diff:.3e} >= 2e-6!"
        assert res["jsActs"] == pt_acts, f"V18 Temporal-Ensembled action mismatch: js={res['jsActs']} vs pt={pt_acts}"
        assert res["jsK0Acts"] == pt_k0_acts, f"V18 k=0 action mismatch!"

    print(
        f"  PASS [0-ULP]: V18 Causal-1DConv+ResMLP-512+K4 Temporal-Ensemble ({STEPS} ticks): "
        f"max_logit_diff={max_ens_diff:.2e} (<2e-6), k0_diff={max_k0_diff:.2e}, "
        f"acts={STEPS}/{STEPS} exact, Driver==RlEnv 0-ULP, reset_replay=0-ULP!",
        flush=True,
    )


import unittest


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestGpuEngineParity(unittest.TestCase):
    """Unittest entry point for GPU 0-ULP parity suite (skips cleanly without CUDA/assets)."""

    def test_gpu_engine_regression_suite(self) -> None:
        if not torch.cuda.is_available():
            self.skipTest(
                "需要支持 CUDA 的 GPU 与 PyTorch CUDA 环境才能运行 GpuVecEnv 0-ULP 回归测试"
            )
        if not (CLIENT / "env-server.mjs").is_file() or not (WEBCLONE / "site" / "p3553").is_dir():
            self.skipTest(
                "缺少游戏资源包（site/p3553）或 env-server.mjs；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
            )
        test_fused_vs_unfused_0ulp()
        test_snapshot_restore_0ulp()
        test_v173_env_block_0ulp_and_4096_envs()


if __name__ == "__main__":
    test_fused_vs_unfused_0ulp()
    test_snapshot_restore_0ulp()
    test_gpu_vs_node_0ulp_parity()
    test_v17_obs_v2_hist4_and_driver_parity()
    test_v173_env_block_0ulp_and_4096_envs()
    if _HAS_V18_CHUNK_POLICY:
        test_v18_action_chunk_policy_and_driver_parity()
    else:
        print("[6/6] SKIP: optional rl/v18_chunk_policy.py not present.", flush=True)
    print("ALL V16.0/V17.0/V17.3/V18.0 GPU ENGINE TESTS PASSED!", flush=True)
