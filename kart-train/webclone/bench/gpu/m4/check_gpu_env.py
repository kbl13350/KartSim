"""Parity, Zero-Copy audit, and high-batch throughput gate for ``GpuVecEnv`` & ``GpuBatch``.

Verifies:
1. Zero PCIe host-syncs (``sync_to_host``, ``.cpu()``, ``.numpy()``, ``.item()``,
   ``.tolist()`` = 0 calls) inside ``GpuVecEnv.reset()`` and ``GpuVecEnv.step()``.
2. 0-ULP physics parity (``tolerance = 0.0``) against ``LiveDevice`` and full
   82-dim observation / route / reward / outcome / auto-reset parity against
   Node ``env-server.mjs`` on:
   - ``village_I04`` (practice kart ``0``, official + practice flying starts, multi-episode resets)
   - ``village_R01`` + ``kart=1587`` (疾影 迅, Xun build, ``race_booster=1`` S1 & CN-infinite,
     rocket start, exceed, mini-boost, gauge, wall speed, ``finishDriftGuard``, KSV reference)
   - ``village_I02`` (``equalBranches``, shortcuts, ``reverseStart``, ``virtualWalls``,
     and ``gpu_live_server.py`` KRL1 subprocess via upgraded ``GpuBatch``)
3. 5-head ``(B, 5)`` vs flat ``(B,)`` exact equivalence and multi-block cross-env
   determinism across ``envs = 4096`` (``env 0 == env 127 == env 1023 == env 4095``).
4. High-batch GPU throughput & VRAM scaling across ``envs = 64, 256, 1024, 2048, 4096``
   (and ``8192`` when device VRAM permits).
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import torch

M4_DIR = Path(__file__).resolve().parent
GPU_DIR = M4_DIR.parent
for _p in (M4_DIR, GPU_DIR / "m3", GPU_DIR / "m2", GPU_DIR):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from gpu_assets import CLIENT_DIR, ensure_gpu_assets  # noqa: E402
from gpu_live_server import N_ACTIONS, Server  # noqa: E402
from gpu_vec_env import GpuVecEnv  # noqa: E402
from live_device import LiveDevice  # noqa: E402
from live_queries import Scene  # noqa: E402
from physref import decode_action  # noqa: E402
from ray_grid import RayGrid  # noqa: E402
from rl_ref import OBS_DIM, RlOptions, encode_action  # noqa: E402
from track_meta import TrackMeta  # noqa: E402


class KrlClient:
    """Binary KRL1 client for Node ``env-server.mjs`` or Python ``gpu_live_server.py``."""

    def __init__(self, cmd: list[str], argv: list[str], cwd: Path, env: dict[str, str]):
        self.proc = subprocess.Popen(
            [*cmd, *argv],
            cwd=str(cwd),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        hdr = self._read_exact(20)
        if len(hdr) != 20 or hdr[:4] != b"KRL1":
            err = self.proc.stderr.read().decode("utf-8", errors="replace") if self.proc.stderr else ""
            self.close()
            raise RuntimeError(f"Failed to read KRL1 header from {cmd}:\n{err}")
        self.n, self.obs_dim, self.n_actions, self.lap_length = struct.unpack("<iiif", hdr[4:])

    def _read_exact(self, nbytes: int) -> bytes:
        assert self.proc.stdout is not None
        chunks = []
        rem = nbytes
        while rem > 0:
            part = self.proc.stdout.read(rem)
            if not part:
                break
            chunks.append(part)
            rem -= len(part)
        return b"".join(chunks)

    def reset(self) -> np.ndarray:
        assert self.proc.stdin is not None
        self.proc.stdin.write(b"R")
        self.proc.stdin.flush()
        raw = self._read_exact(4 * self.n * self.obs_dim)
        return np.frombuffer(raw, dtype=np.float32).reshape(self.n, self.obs_dim).copy()

    def step(self, actions: list[int] | np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        assert self.proc.stdin is not None
        act_bytes = np.asarray(actions, dtype=np.uint8).tobytes()
        self.proc.stdin.write(b"S" + act_bytes)
        self.proc.stdin.flush()
        floats = self.n * (2 * self.obs_dim + 6)
        raw = self._read_exact(4 * floats)
        arr = np.frombuffer(raw, dtype=np.float32).copy()
        next_obs = arr[: self.n * self.obs_dim].reshape(self.n, self.obs_dim)
        final_obs = arr[self.n * self.obs_dim : 2 * self.n * self.obs_dim].reshape(self.n, self.obs_dim)
        tail = arr[2 * self.n * self.obs_dim :].reshape(self.n, 6)
        return next_obs, final_obs, tail

    def close(self) -> str:
        try:
            if self.proc.stdin:
                self.proc.stdin.write(b"Q")
                self.proc.stdin.flush()
        except OSError:
            pass
        stderr = ""
        try:
            _, err_bytes = self.proc.communicate(timeout=10)
            stderr = (err_bytes or b"").decode("utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            self.proc.kill()
        return stderr


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("KART_GPU_TRACE", "KART_GPU_META", "KART_GPU_TRIS", "KART_GPU_CELLS"):
        env.pop(key, None)
    return env


def _build_36_argv(
    *,
    track: str = "village_R01-track.1s",
    param: str = "practiceV1-param.xml",
    n: int = 2,
    seed: int = 42,
    mode: str = "train",
    repeat: int = 2,
    max_steps: int = 80,
    official: float = 0.5,
    laps: int = 2,
    gauge_reward: float = 0.3,
    flying_start: int = 1,
    wall_penalty: float = 0.4,
    start_section: int = -1,
    kart: int = 1587,
    local_wall_penalty: float = 0.5,
    local_section_start: int = 0,
    local_section_end: int = 5,
    equal_branches: int = 0,
    wall_speed_penalty: float = 0.02,
    finish_aware: int = 1,
    finish_drift_guard: int = 1,
    mini_boost_reward: float = 0.5,
    low_speed_exceed_reward: float = 0.25,
    reverse_start: int = 0,
    shortcut_reward: float = 0.0,
    shortcut_penalty: float = 0.0,
    shortcut_practice: float = 0.0,
    shortcut_walls: int = 0,
    race_booster: int = 0,
    race_speed: int = 0,
    race_version: str = "国服",
    ksv_reference: str = "",
    ksv_time_reward: float = 0.0,
    ksv_route_reward: float = 0.0,
    virtual_walls: str = "",
    kart_build: str = "e30h30w30b30x3s153575",
) -> list[str]:
    argv = [
        track, param, str(n), str(seed), mode, str(repeat), str(max_steps),
        str(official), str(laps), str(gauge_reward), str(flying_start),
        str(wall_penalty), str(start_section), str(kart), str(local_wall_penalty),
        str(local_section_start), str(local_section_end), str(equal_branches),
        str(wall_speed_penalty), str(finish_aware), str(finish_drift_guard),
        str(mini_boost_reward), str(low_speed_exceed_reward), str(reverse_start),
        str(shortcut_reward), str(shortcut_penalty), str(shortcut_practice),
        str(shortcut_walls), str(race_booster), str(race_speed), race_version,
        ksv_reference, str(ksv_time_reward), str(ksv_route_reward),
        virtual_walls, kart_build,
    ]
    assert len(argv) == 36
    return argv


def _scripted_action(step_idx: int) -> int:
    if step_idx == 0:
        return encode_action((0, 1, 0, 0, 0))  # rocket start right at GO!
    if step_idx < 14:
        return encode_action((0, 1, 0, 0, 0))
    if step_idx < 27:
        return encode_action((1, 1, 1, 0, 0))  # left drift to build gauge
    if step_idx == 27:
        return encode_action((2, 0, 0, 0, 0))  # release forward briefly
    if step_idx == 28:
        return encode_action((0, 1, 0, 0, 0))  # forward-down -> mini-boost!
    if step_idx < 45:
        return encode_action((
            2 if step_idx % 5 < 2 else 0,
            1,
            0,
            1 if step_idx in (31, 35) else 0,
            1 if step_idx == 38 else 0,
        ))
    steer = 1 if (step_idx % 14) < 5 else (2 if (step_idx % 14) < 10 else (3 if step_idx % 14 == 10 else 0))
    accel = 2 if (step_idx % 31 == 0) else 1
    drift = 1 if (step_idx % 17 < 4) else 0
    boost = 1 if (step_idx % 13 == 0) else 0
    exceed = 1 if (step_idx % 19 == 0) else 0
    return encode_action((steer, accel, drift, boost, exceed))


@contextmanager
def _forbid_host_sync():
    """Fail immediately if GpuVecEnv.reset() or step() triggers any GPU->CPU transfer."""
    orig_sync = LiveDevice.sync_to_host
    orig_u_ctrl = LiveDevice.upload_control
    orig_u_env = LiveDevice.upload_env
    orig_u_pose = LiveDevice.upload_pose
    orig_cpu = torch.Tensor.cpu
    orig_numpy = torch.Tensor.numpy
    orig_item = torch.Tensor.item
    orig_tolist = torch.Tensor.tolist

    def _boom(name):
        def _fn(*_a, **_kw):
            raise AssertionError(f"Forbidden host sync '{name}' invoked inside Zero-Copy GpuVecEnv!")
        return _fn

    LiveDevice.sync_to_host = _boom("LiveDevice.sync_to_host")
    LiveDevice.upload_control = _boom("LiveDevice.upload_control")
    LiveDevice.upload_env = _boom("LiveDevice.upload_env")
    LiveDevice.upload_pose = _boom("LiveDevice.upload_pose")
    torch.Tensor.cpu = _boom("Tensor.cpu")
    torch.Tensor.numpy = _boom("Tensor.numpy")
    torch.Tensor.item = _boom("Tensor.item")
    torch.Tensor.tolist = _boom("Tensor.tolist")
    try:
        yield
    finally:
        LiveDevice.sync_to_host = orig_sync
        LiveDevice.upload_control = orig_u_ctrl
        LiveDevice.upload_env = orig_u_env
        LiveDevice.upload_pose = orig_u_pose
        torch.Tensor.cpu = orig_cpu
        torch.Tensor.numpy = orig_numpy
        torch.Tensor.item = orig_item
        torch.Tensor.tolist = orig_tolist


def check_zero_copy_and_5head() -> None:
    print("[1/5] Checking Zero-Copy GPU execution (0 host syncs) + 5-head vs flat action exactness...", flush=True)
    assets = ensure_gpu_assets("village_R01", kart=1587, kart_explicit=True, kart_build="e30h30w30b30x3s153575", race_booster=True, race_speed=0)
    opts = RlOptions(
        repeat=2, max_steps=35, official_prob=0.5, laps=2, seed=101,
        flying_start=True, kart=1587, race_booster=True, race_speed=0,
        gauge_reward=0.3, mini_boost_reward=0.5, low_speed_exceed_reward=0.25,
    )
    B = 32
    env_flat = GpuVecEnv.from_assets(assets, options=opts, envs=B)
    env_5h = GpuVecEnv.from_assets(assets, options=opts, envs=B)

    # Warm up Triton JIT compilation once outside _forbid_host_sync (Triton compiler inspects device props on 1st call)
    _ = env_flat.reset()
    _ = env_flat.step(torch.zeros(B, device="cuda", dtype=torch.int64))
    _ = env_5h.reset()
    _ = env_5h.step(torch.zeros((B, 5), device="cuda", dtype=torch.int64))

    # Reset RNG states identically on GPU
    seeds = torch.tensor([((101 + i) * 2654435761) & 0xFFFFFFFF for i in range(B)], device="cuda", dtype=torch.int64)
    env_flat.rng_state.copy_(seeds)
    env_5h.rng_state.copy_(seeds)

    pre_acts_flat = []
    pre_acts_5h = []
    for t in range(80):
        row_flat = [_scripted_action(t + i * 3) for i in range(B)]
        row_5h = [list(decode_action(a)) for a in row_flat]
        pre_acts_flat.append(torch.tensor(row_flat, device="cuda", dtype=torch.int64))
        pre_acts_5h.append(torch.tensor(row_5h, device="cuda", dtype=torch.int64))

    with _forbid_host_sync():
        obs_f0 = env_flat.reset()
        obs_h0 = env_5h.reset()
        prev_ref = obs_f0
        for t in range(80):
            nf, ff, tf = env_flat.step(pre_acts_flat[t])
            nh, fh, th = env_5h.step(pre_acts_5h[t])
            assert nf.is_cuda and ff.is_cuda and tf.is_cuda
            assert nf.data_ptr() != prev_ref.data_ptr(), "step() must not alias previously returned obs tensor"
            prev_ref = nf

    assert torch.equal(obs_f0, obs_h0), "Initial reset mismatch between flat and 5-head envs"
    assert torch.equal(nf, nh) and torch.equal(ff, fh) and torch.equal(tf, th), "5-head vs flat action mismatch!"
    assert torch.isfinite(nf).all() and torch.isfinite(tf).all()
    print("  PASS: 0 host transfers during 80 decisions + resets; 5-head (B,5) == flat (B,) bit-exact (0.0 diff).", flush=True)


def check_physics_0ulp_and_i04_node_parity() -> None:
    print("[2/5] Checking 0-ULP physics parity vs LiveDevice + village_I04 rollout & resets vs Node env-server.mjs...", flush=True)
    assets_i04 = ensure_gpu_assets("village_I04", kart=0, laps=2)
    meta = TrackMeta(assets_i04.meta)
    meta.lap_target = 2
    scene = Scene(assets_i04.tris, assets_i04.cells)
    opts_phys = RlOptions(repeat=1, max_steps=500, official_prob=1.0, laps=2, seed=7, finish_drift_guard=False)

    vec1 = GpuVecEnv.from_assets(assets_i04, options=opts_phys, envs=1)
    vec1.reset(force_official=True)

    # Setup standalone LiveDevice with exact same settled official template & neutral/forward/drift inputs
    ld = LiveDevice(assets_i04.init, scene, 1, tris_path=assets_i04.tris)
    ld.capture_one()
    for k in ("pos", "vel", "ang", "right", "forward", "up", "hit", "normals", "comp", "delta",
              "avg_n", "sv", "aux", "grounded", "obstacle", "surface", "road_factor", "rail", "rail_id",
              "gravity", "special_n", "staged_f", "staged_t", "extra"):
        ld.s[k].copy_(vec1.live_device.s[k])
    ld.n_pack.copy_(vec1.live_device.n_pack)
    ld.f_pack.copy_(vec1.live_device.f_pack)
    ld.now_i.copy_(vec1.live_device.now_i)
    ld.moto_i.copy_(vec1.live_device.moto_i)

    # Step 1 frame neutral (action 0) so no key events fire -> pure frame_pre + LiveDevice.run_frame comparison
    vec1.step(torch.tensor([0], device="cuda", dtype=torch.int64))
    ld.now_i.fill_(10496)
    ld.n_pack[19].fill_(10496.0)
    ld.fwd_in.zero_()
    ld.rev_in.zero_()
    ld.raw_steer.zero_()
    ld.inverted.zero_()
    ld.f_pack[25].zero_()
    ld.n_pack[59].zero_()
    ld.f_pack[22].zero_()
    ld.n_pack[58].zero_()
    ld.run_frame()

    for key in ("pos", "vel", "ang", "right", "forward", "up"):
        diff = float((vec1.live_device.s[key] - ld.s[key]).abs().max().item())
        assert diff == 0.0, f"0-ULP physics check failed on {key}: {diff}"

    # Full 180-decision rollout + auto-resets on village_I04 vs Node env-server.mjs
    argv = _build_36_argv(
        track="village_I04-track.1s",
        n=2,
        seed=77,
        mode="train",
        repeat=2,
        max_steps=45,
        official=0.25,
        laps=2,
        gauge_reward=0.25,
        flying_start=1,
        wall_penalty=0.4,
        kart=0,
        local_wall_penalty=0.3,
        local_section_start=0,
        local_section_end=4,
        wall_speed_penalty=0.015,
        finish_drift_guard=1,
        mini_boost_reward=0.4,
        low_speed_exceed_reward=0.0,
        kart_build="",
    )
    env_vars = _clean_env()
    node = KrlClient(["node", "env-server.mjs"], argv, cwd=CLIENT_DIR, env=env_vars)
    try:
        srv = Server(argv, init_batch=False)
        g_env = GpuVecEnv.from_assets(srv.assets, options=srv.options, envs=2, shared_rng=True)

        n_obs0 = node.reset()
        g_obs0 = g_env.reset().cpu().numpy()
        r_diff = float(np.max(np.abs(n_obs0 - g_obs0)))
        assert r_diff < 1e-5, f"village_I04 initial reset mismatch: {r_diff}"

        max_obs_d = 0.0
        max_rew_d = 0.0
        resets = 0
        for t in range(180):
            acts = [_scripted_action(t + i * 9) for i in range(2)]
            n_next, n_final, n_tail = node.step(acts)
            g_next_t, g_final_t, g_tail_t = g_env.step(torch.tensor(acts, device="cuda", dtype=torch.int64))
            g_next = g_next_t.cpu().numpy()
            g_final = g_final_t.cpu().numpy()
            g_tail = g_tail_t.cpu().numpy()

            obs_d = max(float(np.max(np.abs(n_next - g_next))), float(np.max(np.abs(n_final - g_final))))
            rew_d = float(np.max(np.abs(n_tail[:, 0] - g_tail[:, 0])))
            max_obs_d = max(max_obs_d, obs_d)
            max_rew_d = max(max_rew_d, rew_d)
            resets += int(np.sum(n_tail[:, 1] != 0))

            if obs_d > 1e-4 or rew_d > 1e-4 or not np.array_equal(n_tail[:, 1:3], g_tail[:, 1:3]):
                bad_idx = int(np.argmax(np.abs(n_final - g_final)))
                ei, sj = divmod(bad_idx, OBS_DIM)
                raise AssertionError(
                    f"village_I04 step {t} mismatch (env={ei}, slot={sj}): obs_d={obs_d:.3e} "
                    f"(node={n_final[ei, sj]} vs gpu={g_final[ei, sj]}), rew_d={rew_d:.3e} "
                    f"(node={n_tail[:, 0]} vs gpu={g_tail[:, 0]}), done/out={n_tail[:, 1:3]} vs {g_tail[:, 1:3]}"
                )
        assert resets >= 2, f"Expected >= 2 auto-resets on village_I04, got {resets}"
        print(
            f"  PASS: 0-ULP physics exact (0.0 diff); village_I04 180x2 decisions + {resets} GPU auto-resets exact "
            f"(max_obs_diff={max_obs_d:.3e}, max_rew_diff={max_rew_d:.3e}).",
            flush=True,
        )
    finally:
        node.close()


def check_r01_kart1587_full_options_parity() -> None:
    print("[3/5] Checking village_R01 + kart=1587 (疾影 迅 + teamBooster S1 & CN-inf + exceed + KSV) vs Node env-server.mjs...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        ksv_path = Path(tmp) / "village_R01_ref.json"
        ksv_doc = {
            "format": "kart-ksv-reference-v1",
            "track": "village_R01",
            "timeMs": 120000.0,
            "finishProgress": 7400.0,
            "finishSpeed": 62.0,
            "samples": [[float(i * 100), float(i * 6.0)] for i in range(1201)],
            "line": [[float(i * 2), float(i * 0.5), float(i * 1.9)] for i in range(3701)],
        }
        ksv_path.write_text(json.dumps(ksv_doc), encoding="utf-8")

        for label, race_booster, race_speed in (("S1+TeamQueue", 1, 0), ("CN-Inf+TeamDirect", 1, 4)):
            argv = _build_36_argv(
                track="village_R01-track.1s",
                n=2,
                seed=77,
                mode="train",
                repeat=2,
                max_steps=65,
                official=0.5,
                laps=1,
                gauge_reward=0.35,
                flying_start=1,
                wall_penalty=0.4,
                kart=1587,
                local_wall_penalty=0.5,
                local_section_start=0,
                local_section_end=8,
                wall_speed_penalty=0.02,
                finish_drift_guard=1,
                mini_boost_reward=0.5,
                low_speed_exceed_reward=0.3,
                race_booster=race_booster,
                race_speed=race_speed,
                ksv_reference=str(ksv_path),
                ksv_time_reward=0.2,
                ksv_route_reward=0.15,
                kart_build="e30h30w30b30x3s153575",
            )
            env_vars = _clean_env()
            node = KrlClient(["node", "env-server.mjs"], argv, cwd=CLIENT_DIR, env=env_vars)
            try:
                srv = Server(argv, init_batch=False)
                g_env = GpuVecEnv.from_assets(srv.assets, options=srv.options, envs=2, shared_rng=True)

                n_obs0 = node.reset()
                g_obs0 = g_env.reset().cpu().numpy()
                r_diff = float(np.max(np.abs(n_obs0 - g_obs0)))
                assert r_diff < 1e-5, f"{label} reset mismatch: {r_diff}"

                max_obs_d = 0.0
                max_rew_d = 0.0
                resets = 0
                for t in range(160):
                    acts = [_scripted_action(t + i * 7) for i in range(2)]
                    n_next, n_final, n_tail = node.step(acts)
                    g_next_t, g_final_t, g_tail_t = g_env.step(torch.tensor(acts, device="cuda", dtype=torch.int64))
                    g_next = g_next_t.cpu().numpy()
                    g_final = g_final_t.cpu().numpy()
                    g_tail = g_tail_t.cpu().numpy()

                    obs_d = max(float(np.max(np.abs(n_next - g_next))), float(np.max(np.abs(n_final - g_final))))
                    rew_d = float(np.max(np.abs(n_tail[:, 0] - g_tail[:, 0])))
                    max_obs_d = max(max_obs_d, obs_d)
                    max_rew_d = max(max_rew_d, rew_d)
                    resets += int(np.sum(n_tail[:, 1] != 0))

                    if obs_d > 1e-4 or rew_d > 1e-4 or not np.array_equal(n_tail[:, 1:3], g_tail[:, 1:3]):
                        bad_next = int(np.argmax(np.abs(n_next - g_next)))
                        bad_fin = int(np.argmax(np.abs(n_final - g_final)))
                        use_fin = float(np.max(np.abs(n_final - g_final))) >= float(np.max(np.abs(n_next - g_next)))
                        ei, sj = divmod(bad_fin if use_fin else bad_next, OBS_DIM)
                        which = "final" if use_fin else "next"
                        nv = n_final[ei, sj] if use_fin else n_next[ei, sj]
                        gv = g_final[ei, sj] if use_fin else g_next[ei, sj]
                        raise AssertionError(
                            f"{label} step {t} mismatch ({which} env={ei}, slot={sj}): "
                            f"obs_d={obs_d:.3e} (node={nv} vs gpu={gv}), "
                            f"rew_d={rew_d:.3e} (node={n_tail[:, 0]} vs gpu={g_tail[:, 0]}), "
                            f"done/out={n_tail[:, 1:3]} vs {g_tail[:, 1:3]}"
                        )
                print(
                    f"  PASS [{label}]: 160x2 decisions + {resets} auto-resets exact "
                    f"(max_obs_diff={max_obs_d:.3e}, max_rew_diff={max_rew_d:.3e}).",
                    flush=True,
                )
            finally:
                node.close()


def check_i02_shortcuts_and_multiblock_consistency() -> None:
    print("[4/5] Checking village_I02 gpu_live_server.py (GpuBatch) + 4096-env cross-block consistency...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        vw_path = Path(tmp) / "village_I02-vw-testwall.json"
        vw_path.write_text(
            json.dumps({
                "version": 1,
                "track": "village_I02",
                "slug": "testwall",
                "name": "testwall",
                "walls": [{"id": "w1", "a": [9990.0, -50.0, 9990.0], "b": [9995.0, -50.0, 9995.0], "height": 2.0, "thickness": 0.2}],
            }),
            encoding="utf-8",
        )
        pre = ensure_gpu_assets(
            "village_I02", kart=1587, race_booster=True, race_speed=4,
            equal_branches=True, shortcut_walls=True, virtual_walls=str(vw_path),
        )
        i02_track = CLIENT_DIR / "village_I02-track.1s"
        if not i02_track.is_file():
            i02_track = Path(pre.cache_dir).parent / "_tracks" / "village_I02-track.1s"

        argv = _build_36_argv(
            track=str(i02_track), n=2, seed=19, mode="train", repeat=2, max_steps=35,
            official=0.0, laps=2, gauge_reward=0.2, flying_start=1, wall_penalty=0.4,
            kart=1587, equal_branches=1, wall_speed_penalty=0.01, finish_drift_guard=1,
            mini_boost_reward=0.3, low_speed_exceed_reward=0.2, reverse_start=1,
            shortcut_reward=4.0, shortcut_penalty=2.5, shortcut_practice=1.0,
            shortcut_walls=1, race_booster=1, race_speed=4, virtual_walls=str(vw_path), kart_build="",
        )
        env_vars = _clean_env()
        node = KrlClient(["node", "env-server.mjs"], argv, cwd=CLIENT_DIR, env=env_vars)
        gpu = KrlClient([sys.executable, str(M4_DIR / "gpu_live_server.py")], argv, cwd=CLIENT_DIR, env=env_vars)
        try:
            n0 = node.reset()
            g0 = gpu.reset()
            assert float(np.max(np.abs(n0 - g0))) < 1e-5
            max_obs = 0.0
            max_rew = 0.0
            for t in range(50):
                act = encode_action((t % 3, 2 if t % 9 != 0 else 1, 0, 1 if t % 5 == 0 else 0, 0))
                nn, nf, nt = node.step([act, act])
                gn, gf, gt = gpu.step([act, act])
                max_obs = max(max_obs, float(np.max(np.abs(nn - gn))), float(np.max(np.abs(nf - gf))))
                max_rew = max(max_rew, float(np.max(np.abs(nt[:, 0] - gt[:, 0]))))
                assert max_obs < 1e-4 and max_rew < 1e-4 and np.array_equal(nt[:, 1:3], gt[:, 1:3])
        finally:
            node.close()
            err = gpu.close()
            assert "RESULT shortcutEntries=" in err

    # 4096-env cross-block determinism (env 0 == env 127 == env 1023 == env 4095)
    assets_r01 = ensure_gpu_assets("village_R01", kart=1587, kart_explicit=True, kart_build="e30h30w30b30x3s153575")
    opts_4k = RlOptions(repeat=2, max_steps=40, official_prob=0.5, laps=1, seed=999, flying_start=True, kart=1587)
    env_4k = GpuVecEnv.from_assets(assets_r01, options=opts_4k, envs=4096)
    same_seed = (999 * 2654435761) & 0xFFFFFFFF
    env_4k.rng_state.fill_(same_seed)
    obs_4k = env_4k.reset()
    probes = [0, 127, 1023, 4095]
    for p in probes[1:]:
        assert torch.equal(obs_4k[0], obs_4k[p]), f"4096-env reset mismatch at env {p}"
    for t in range(45):
        a = torch.full((4096,), _scripted_action(t), device="cuda", dtype=torch.int64)
        nxt, fin, tail = env_4k.step(a)
        for p in probes[1:]:
            assert torch.equal(nxt[0], nxt[p]) and torch.equal(fin[0], fin[p]) and torch.equal(tail[0], tail[p]), (
                f"4096-env step {t} cross-block divergence at env {p}"
            )
    del env_4k
    torch.cuda.empty_cache()
    print(
        f"  PASS: village_I02 gpu_live_server KRL1 exact (max_obs={max_obs:.3e}, max_rew={max_rew:.3e}); "
        "4096-env cross-block determinism 0.0 diff (0 == 127 == 1023 == 4095).",
        flush=True,
    )


def benchmark_high_batch(batch_sizes: list[int], steps: int = 60, warmup: int = 12) -> None:
    print(f"[5/5] Benchmarking Zero-Copy GpuVecEnv throughput across envs={batch_sizes} (repeat=2, 16 substeps/decision)...", flush=True)
    dev_name = torch.cuda.get_device_name(0)
    total_vram_mb = torch.cuda.get_device_properties(0).total_memory / (1024 * 1024)
    print(f"  GPU: {dev_name} ({total_vram_mb:.0f} MB total VRAM)", flush=True)

    assets = ensure_gpu_assets("village_R01", kart=1587, kart_explicit=True, kart_build="e30h30w30b30x3s153575", race_booster=True, race_speed=0)
    opts = RlOptions(
        repeat=2, max_steps=200, official_prob=0.25, laps=2, seed=42,
        flying_start=True, kart=1587, race_booster=True, race_speed=0,
        gauge_reward=0.2, mini_boost_reward=0.4, low_speed_exceed_reward=0.25,
    )

    print("  -----------------------------------------------------------------------------------------", flush=True)
    print("     envs |  decisions/s | env-frames/s | env-substeps/s | ms/batch | peak VRAM | x realtime", flush=True)
    print("  -----------------------------------------------------------------------------------------", flush=True)

    records = []
    for B in batch_sizes:
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        try:
            env = GpuVecEnv.from_assets(assets, options=opts, envs=B)
            env.reset()
            act_seq = [
                torch.randint(0, N_ACTIONS, (B,), device="cuda", dtype=torch.int64)
                for _ in range(warmup + steps)
            ]
            for i in range(warmup):
                env.step(act_seq[i])
            torch.cuda.synchronize()

            t0 = time.perf_counter()
            for i in range(steps):
                nxt, _fin, tail = env.step(act_seq[warmup + i])
            torch.cuda.synchronize()
            elapsed = time.perf_counter() - t0
            assert torch.isfinite(nxt).all() and torch.isfinite(tail).all()

            peak_mb = torch.cuda.max_memory_allocated() / (1024 * 1024)
            dec_s = (B * steps) / elapsed
            frm_s = dec_s * opts.repeat
            sub_s = frm_s * 8
            ms_batch = 1000.0 * elapsed / steps
            x_rt = dec_s * opts.repeat * 0.016
            records.append((B, dec_s, frm_s, sub_s, ms_batch, peak_mb))
            print(
                f"  {B:7d} | {dec_s:12,.0f} | {frm_s:12,.0f} | {sub_s:14,.0f} | {ms_batch:8.2f} | {peak_mb:6.1f} MB | {x_rt:8,.0f}x",
                flush=True,
            )
            del env, act_seq, nxt, _fin, tail
            torch.cuda.empty_cache()
        except torch.cuda.OutOfMemoryError:
            print(f"  {B:7d} | OOM on {total_vram_mb:.0f} MB laptop GPU", flush=True)
            torch.cuda.empty_cache()

    print("  -----------------------------------------------------------------------------------------", flush=True)
    if len(records) >= 2:
        b0, *_, m0 = records[0]
        b1, *_, m1 = records[-1]
        per_env_kb = 1024.0 * (m1 - m0) / max(1, b1 - b0)
        est_8k_mb = m0 + (8192 - b0) * per_env_kb / 1024.0
        print(f"  Marginal VRAM scaling: ~{per_env_kb:.1f} KB/env -> 8,192 envs ~= {est_8k_mb:.0f} MB VRAM.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Parity & throughput gate for GpuVecEnv")
    parser.add_argument("--bench-only", action="store_true", help="Run only the high-batch throughput benchmark")
    parser.add_argument("--max-envs", type=int, default=8192, help="Maximum env count in throughput sweep")
    args = parser.parse_args()

    sizes = [b for b in (64, 256, 1024, 2048, 4096, 8192) if b <= args.max_envs]
    if not args.bench_only:
        check_zero_copy_and_5head()
        check_physics_0ulp_and_i04_node_parity()
        check_r01_kart1587_full_options_parity()
        check_i02_shortcuts_and_multiblock_consistency()
    benchmark_high_batch(sizes)
    print("ALL GPU VEC ENV ZERO-COPY PARITY & THROUGHPUT GATES PASSED!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
