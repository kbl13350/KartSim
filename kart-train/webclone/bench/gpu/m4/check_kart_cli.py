"""Parity & regression gate for kart 1587, 36-arg CLI, and auto GPU asset export.

Compares ``ensure_gpu_assets`` + ``Server`` (36-arg CLI) + ``RlEnv`` + live
``gpu_live_server.py`` subprocess directly against Node ``env-server.mjs`` on
``village_R01`` with kart ``1587`` (疾影 迅), garage build, speed tier,
``lowSpeedExceedReward``, ``miniBoostReward``, ``gaugeReward``,
``localWallPenalty``, ``wallSpeedPenalty``, ``finishDriftGuard``, and KSV
pace/line rewards.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

M4_DIR = Path(__file__).resolve().parent
GPU_DIR = M4_DIR.parent
sys.path[:0] = [str(M4_DIR), str(GPU_DIR), str(GPU_DIR / "m2"), str(GPU_DIR / "m3")]

from gpu_assets import CLIENT_DIR, ensure_gpu_assets  # noqa: E402
from gpu_live_server import N_ACTIONS, Server  # noqa: E402
from live_queries import Scene  # noqa: E402
from ray_grid import RayGrid  # noqa: E402
from rl_ref import OBS_DIM, RlEnv, encode_action  # noqa: E402
from track_meta import TrackMeta  # noqa: E402


class KrlClient:
    """Binary KRL1 client for either Node env-server.mjs or Python gpu_live_server.py."""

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
    race_speed: int = 0,  # S1 speed tier
    race_version: str = "国服",
    ksv_reference: str = "",
    ksv_time_reward: float = 0.0,
    ksv_route_reward: float = 0.0,
    virtual_walls: str = "",
    kart_build: str = "e30h30w30b30x3s153575",
) -> list[str]:
    argv = [
        track,
        param,
        str(n),
        str(seed),
        mode,
        str(repeat),
        str(max_steps),
        str(official),
        str(laps),
        str(gauge_reward),
        str(flying_start),
        str(wall_penalty),
        str(start_section),
        str(kart),
        str(local_wall_penalty),
        str(local_section_start),
        str(local_section_end),
        str(equal_branches),
        str(wall_speed_penalty),
        str(finish_aware),
        str(finish_drift_guard),
        str(mini_boost_reward),
        str(low_speed_exceed_reward),
        str(reverse_start),
        str(shortcut_reward),
        str(shortcut_penalty),
        str(shortcut_practice),
        str(shortcut_walls),
        str(race_booster),
        str(race_speed),
        race_version,
        ksv_reference,
        str(ksv_time_reward),
        str(ksv_route_reward),
        virtual_walls,
        kart_build,
    ]
    assert len(argv) == 36
    return argv


def _make_synthetic_ksv_ref(path: Path, track_id: str = "village_R01") -> None:
    doc = {
        "format": "kart-ksv-reference-v1",
        "track": track_id,
        "timeMs": 120000.0,
        "finishProgress": 7400.0,
        "finishSpeed": 62.0,
        "samples": [[float(i * 100), float(i * 6.0)] for i in range(1201)],
        "line": [[float(i * 2), float(i * 0.5), float(i * 1.9)] for i in range(3701)],
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


def _make_synthetic_virtual_walls(path: Path, track_id: str = "village_I02") -> None:
    doc = {
        "version": 1,
        "track": track_id,
        "slug": "testwall",
        "name": "testwall",
        "walls": [
            {"id": "w1", "a": [9990.0, -50.0, 9990.0], "b": [9995.0, -50.0, 9995.0], "height": 2.0, "thickness": 0.2}
        ],
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


def check_guards_and_asset_cache() -> None:
    print("[1/5] Checking blocklist, CLI validation guards, and KART_GPU_TRACE mismatch handling...", flush=True)
    for bad_map in ("world_R06", "world_R06-track.1s", "world_r06-track.1s"):
        try:
            ensure_gpu_assets(bad_map, kart=1587)
        except SystemExit as exc:
            assert "world_R06" in str(exc), f"unexpected blocklist message: {exc}"
        else:
            raise AssertionError(f"Expected SystemExit for blocklisted map {bad_map}")

    # Subprocess check on gpu_live_server.py with blocklisted map
    proc = subprocess.run(
        [sys.executable, str(M4_DIR / "gpu_live_server.py"), "world_R06-track.1s", "practiceV1-param.xml", "1", "1", "bench"],
        cwd=str(CLIENT_DIR),
        env=_clean_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode != 0 and "world_R06" in (proc.stderr + proc.stdout), (
        f"gpu_live_server.py did not reject world_R06: rc={proc.returncode} out={proc.stdout} err={proc.stderr}"
    )

    # equalBranches on non-village_I02 must fail
    try:
        ensure_gpu_assets("village_R01", equal_branches=True)
    except ValueError as exc:
        assert "village_I02" in str(exc)
    else:
        raise AssertionError("Expected ValueError for equal_branches on village_R01")

    # KART_GPU_TRACE mismatch: if KART_GPU_TRACE has kart=0 while ensure_gpu_assets requests kart=1587,
    # ensure_gpu_assets must warn and export a matching kart=1587 template instead of using kart=0.
    a0 = ensure_gpu_assets("village_R01", kart=0, kart_explicit=True)
    saved_env = os.environ.get("KART_GPU_TRACE")
    try:
        os.environ["KART_GPU_TRACE"] = a0.init
        a1587 = ensure_gpu_assets("village_R01", kart=1587, kart_explicit=True)
        init_doc = json.loads(Path(a1587.init).read_text(encoding="utf-8"))
        assert init_doc["kartItemId"] == 1587, f"Expected kartItemId=1587, got {init_doc['kartItemId']}"
        assert Path(a1587.init).resolve() != Path(a0.init).resolve()
    finally:
        if saved_env is None:
            os.environ.pop("KART_GPU_TRACE", None)
        else:
            os.environ["KART_GPU_TRACE"] = saved_env
    print("  PASS: blocklist, validation guards, and KART_GPU_TRACE mismatch re-export verified.", flush=True)


def _scripted_action(step_idx: int) -> int:
    """Deterministic action sequence exercising rocket start, drift, mini-boost, nitro, dual-boost, exceed, and walls."""
    if step_idx == 0:
        return encode_action((0, 1, 0, 0, 0))  # forward-down right after GO -> rocket start!
    if step_idx < 15:
        return encode_action((0, 1, 0, 0, 0))  # accelerate straight
    if step_idx < 28:
        return encode_action((1, 1, 1, 0, 0))  # left drift to build gauge & slip
    if step_idx == 28:
        return encode_action((2, 0, 0, 0, 0))  # countersteer + release forward briefly
    if step_idx == 29:
        return encode_action((0, 1, 0, 0, 0))  # forward-down -> mini-boost!
    if step_idx < 45:
        return encode_action((2 if step_idx % 5 < 2 else 0, 1, 0, 1 if step_idx == 32 else 0, 1 if step_idx == 36 else 0))
    steer = 1 if (step_idx % 14) < 5 else (2 if (step_idx % 14) < 10 else (3 if step_idx % 14 == 10 else 0))
    accel = 2 if (step_idx % 31 == 0) else 1
    drift = 1 if (step_idx % 17 < 4) else 0
    boost = 1 if (step_idx % 19 == 0) else 0
    exceed = 1 if (step_idx % 23 == 0) else 0
    return encode_action((steer, accel, drift, boost, exceed))


def check_rl_ref_36arg_parity() -> None:
    print("[2/5] Checking 36-arg RlEnv parity vs Node env-server.mjs (kart=1587 疾影 迅 + Xun build + S1 + KSV + exceed + finishDriftGuard)...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        ksv_path = Path(tmp) / "village_R01_ref.json"
        _make_synthetic_ksv_ref(ksv_path, "village_R01")

        argv = _build_36_argv(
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
            race_speed=0,  # S1
            ksv_reference=str(ksv_path),
            ksv_time_reward=0.2,
            ksv_route_reward=0.15,
            kart_build="e30h30w30b30x3s153575",
        )

        env = _clean_env()
        node = KrlClient(["node", "env-server.mjs"], argv, cwd=CLIENT_DIR, env=env)
        try:
            # Build matching Python RlEnvs using Server's exact 36-arg parsing + shared Mulberry32 RNG
            srv_probe = Server(argv, init_batch=False)
            from rl_ref import Mulberry32

            shared_rng = Mulberry32(srv_probe.seed)
            opts = srv_probe.options
            opts.rng = shared_rng.random
            meta = TrackMeta(srv_probe.assets.meta)
            meta.lap_target = srv_probe.laps
            scene = Scene(srv_probe.assets.tris, srv_probe.assets.cells)
            grid = RayGrid(srv_probe.assets.tris, srv_probe.assets.cells)
            py_envs = [RlEnv(srv_probe.assets.init, meta, scene, grid, opts) for _ in range(2)]

            assert node.obs_dim == OBS_DIM == 82
            assert node.n_actions == N_ACTIONS == 96
            assert abs(node.lap_length - float(meta.lap_length)) < 1e-2, (
                f"lap_length mismatch: node={node.lap_length} py={meta.lap_length}"
            )

            node_obs0 = node.reset()
            py_obs0 = np.stack([e.reset().copy() for e in py_envs])
            reset_diff = float(np.max(np.abs(node_obs0 - py_obs0)))
            print(f"  initial reset max |obs_diff| across 2x82 floats = {reset_diff:.3e}", flush=True)
            assert reset_diff < 1e-5, f"Initial reset obs mismatch ({reset_diff}):\nnode={node_obs0}\npy={py_obs0}"

            max_obs_diff = 0.0
            max_rew_diff = 0.0
            resets_seen = 0
            exceed_seen = False
            dual_or_boost_seen = False
            wall_seen = False

            for t in range(160):
                acts = [_scripted_action(t + i * 7) for i in range(2)]
                n_next, n_final, n_tail = node.step(acts)

                p_next = np.zeros_like(n_next)
                p_final = np.zeros_like(n_final)
                p_tail = np.zeros_like(n_tail)
                for i, e in enumerate(py_envs):
                    rew, done = e.step(acts[i])
                    p_final[i] = e.obs
                    p_tail[i] = (rew, float(done), float(e.outcome), float(e.progress), float(e.steps), float(e.race_ms))
                    if e.obs[17] == 1.0 or e.obs[18] == 1.0:
                        dual_or_boost_seen = True
                    if e.obs[21] == 1.0 or e.obs[20] > 0.05:
                        exceed_seen = True
                    if e.obs[15] == 1.0:
                        wall_seen = True
                    if done:
                        resets_seen += 1
                        e.reset()
                    p_next[i] = e.obs

                obs_d = max(float(np.max(np.abs(n_next - p_next))), float(np.max(np.abs(n_final - p_final))))
                rew_d = float(np.max(np.abs(n_tail[:, 0] - p_tail[:, 0])))
                max_obs_diff = max(max_obs_diff, obs_d)
                max_rew_diff = max(max_rew_diff, rew_d)

                if obs_d > 1e-4 or rew_d > 1e-4 or not np.array_equal(n_tail[:, 1:3], p_tail[:, 1:3]):
                    bad_idx = int(np.argmax(np.abs(n_final - p_final)))
                    env_i, slot_j = divmod(bad_idx, OBS_DIM)
                    raise AssertionError(
                        f"Step {t} parity mismatch (env={env_i}, slot={slot_j}): "
                        f"obs_diff={obs_d:.3e} (node={n_final[env_i, slot_j]} vs py={p_final[env_i, slot_j]}), "
                        f"rew_diff={rew_d:.3e} (node={n_tail[:, 0]} vs py={p_tail[:, 0]}), "
                        f"done/outcome node={n_tail[:, 1:3]} vs py={p_tail[:, 1:3]}"
                    )

            print(
                f"  PASS: 160x2 decisions exact! max_obs_diff={max_obs_diff:.3e}, "
                f"max_reward_diff={max_rew_diff:.3e}, resets={resets_seen}, "
                f"boost_seen={dual_or_boost_seen}, exceed_gauge_seen={exceed_seen}, wall_seen={wall_seen}",
                flush=True,
            )
            assert resets_seen >= 2, "Expected at least 2 episode truncations/resets in 160 steps with max_steps=65"
        finally:
            node.close()


def check_shortcuts_equal_branches_virtual_walls() -> None:
    print("[3/5] Checking village_I02 equalBranches + shortcutReward/Penalty/Practice/Walls + reverseStart + teamBooster + virtualWalls vs Node env-server.mjs...", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        vw_path = Path(tmp) / "village_I02-vw-testwall.json"
        _make_synthetic_virtual_walls(vw_path, "village_I02")
        # Ensure village_I02 track.1s is extracted in cache so Node can open it directly without touching CLIENT_DIR
        pre_assets = ensure_gpu_assets(
            "village_I02",
            kart=1587,
            race_booster=True,
            race_speed=4,  # CN infinite (teamBoosterDirect=True!)
            equal_branches=True,
            shortcut_walls=True,
            virtual_walls=str(vw_path),
        )
        i02_track = CLIENT_DIR / "village_I02-track.1s"
        if not i02_track.is_file():
            i02_track = Path(pre_assets.cache_dir).parent / "_tracks" / "village_I02-track.1s"

        argv = _build_36_argv(
            track=str(i02_track),
            n=2,
            seed=19,
            mode="train",
            repeat=2,
            max_steps=50,
            official=0.0,
            laps=2,
            gauge_reward=0.2,
            flying_start=1,
            wall_penalty=0.4,
            kart=1587,
            equal_branches=1,
            wall_speed_penalty=0.01,
            finish_drift_guard=1,
            mini_boost_reward=0.3,
            low_speed_exceed_reward=0.2,
            reverse_start=1,
            shortcut_reward=4.0,
            shortcut_penalty=2.5,
            shortcut_practice=1.0,
            shortcut_walls=1,
            race_booster=1,
            race_speed=4,
            virtual_walls=str(vw_path),
            kart_build="",
        )
        env = _clean_env()
        node = KrlClient(["node", "env-server.mjs"], argv, cwd=CLIENT_DIR, env=env)
        try:
            srv_probe = Server(argv, init_batch=False)
            from rl_ref import Mulberry32

            shared_rng = Mulberry32(srv_probe.seed)
            opts = srv_probe.options
            opts.rng = shared_rng.random
            meta = TrackMeta(srv_probe.assets.meta)
            meta.lap_target = srv_probe.laps
            scene = Scene(srv_probe.assets.tris, srv_probe.assets.cells)
            grid = RayGrid(srv_probe.assets.tris, srv_probe.assets.cells)
            py_envs = [RlEnv(srv_probe.assets.init, meta, scene, grid, opts) for _ in range(2)]

            n_obs0 = node.reset()
            p_obs0 = np.stack([e.reset().copy() for e in py_envs])
            r_diff = float(np.max(np.abs(n_obs0 - p_obs0)))
            assert r_diff < 1e-5, f"village_I02 reset mismatch: {r_diff}"

            max_obs_d = 0.0
            max_rew_d = 0.0
            for t in range(45):
                # Reverse-start episode: accel=2 drives backward along forward route, plus boost presses for team nitro!
                act = encode_action((t % 3, 2 if t % 9 != 0 else 1, 0, 1 if t % 5 == 0 else 0, 0))
                n_next, n_final, n_tail = node.step([act, act])
                p_next = np.zeros_like(n_next)
                p_final = np.zeros_like(n_final)
                p_tail = np.zeros_like(n_tail)
                for i, e in enumerate(py_envs):
                    rew, done = e.step(act)
                    p_final[i] = e.obs
                    p_tail[i] = (rew, float(done), float(e.outcome), float(e.progress), float(e.steps), float(e.race_ms))
                    if done:
                        e.reset()
                    p_next[i] = e.obs
                obs_d = max(float(np.max(np.abs(n_next - p_next))), float(np.max(np.abs(n_final - p_final))))
                rew_d = float(np.max(np.abs(n_tail[:, 0] - p_tail[:, 0])))
                max_obs_d = max(max_obs_d, obs_d)
                max_rew_d = max(max_rew_d, rew_d)
                assert obs_d < 1e-4 and rew_d < 1e-4 and np.array_equal(n_tail[:, 1:3], p_tail[:, 1:3]), (
                    f"village_I02 step {t} mismatch: obs={obs_d} rew={rew_d}"
                )
            print(f"  PASS: village_I02 45x2 decisions exact! max_obs_diff={max_obs_d:.3e}, max_rew_diff={max_rew_d:.3e}", flush=True)
        finally:
            node.close()


def check_finish_drift_guard_near_line() -> None:
    print("[4/5] Checking finishDriftGuard action override on final lap...", flush=True)
    assets = ensure_gpu_assets("village_R01", kart=1587, laps=1)
    meta = TrackMeta(assets.meta)
    meta.lap_target = 1
    scene = Scene(assets.tris, assets.cells)
    grid = RayGrid(assets.tris, assets.cells)
    from rl_ref import RlOptions

    env_guard = RlEnv(assets.init, meta, scene, grid, RlOptions(laps=1, finish_drift_guard=True, finish_aware=True))
    env_noguard = RlEnv(assets.init, meta, scene, grid, RlOptions(laps=1, finish_drift_guard=False, finish_aware=True))
    env_guard.reset(force_official=False)
    env_noguard.reset(force_official=False)
    # Simulate final lap 10m from finish at 240 km/h: drift bit must be stripped when guard=True and kept when guard=False
    env_guard.obs[80] = 1.0
    env_guard.obs[81] = 0.010  # 10 metres remaining
    env_guard.vehicle.runtime.cachedDisplaySpeedKmh = 240.0
    env_noguard.obs[80] = 1.0
    env_noguard.obs[81] = 0.010
    env_noguard.vehicle.runtime.cachedDisplaySpeedKmh = 240.0

    drift_act = encode_action((1, 1, 1, 0, 0))
    nodrift_act = encode_action((1, 1, 0, 0, 0))
    assert env_guard.action_for(drift_act) == nodrift_act
    assert env_noguard.action_for(drift_act) == drift_act
    print("  PASS: finishDriftGuard strips drift within booster reach on final lap.", flush=True)


def check_gpu_live_server_cold_krl1() -> None:
    print("[5/5] Checking cold-start gpu_live_server.py KRL1 protocol (no KART_GPU_* env vars) vs Node env-server.mjs...", flush=True)
    argv = _build_36_argv(
        n=2,
        seed=123,
        mode="eval",
        repeat=2,
        max_steps=40,
        official=1.0,
        laps=2,
        gauge_reward=0.2,
        flying_start=0,
        wall_penalty=0.4,
        kart=1587,
        finish_drift_guard=1,
        mini_boost_reward=0.4,
        low_speed_exceed_reward=0.25,
        race_speed=0,
        kart_build="e30h30w30b30x3s153575",
    )
    env = _clean_env()
    node = KrlClient(["node", "env-server.mjs"], argv, cwd=CLIENT_DIR, env=env)
    gpu = KrlClient([sys.executable, str(M4_DIR / "gpu_live_server.py")], argv, cwd=CLIENT_DIR, env=env)
    try:
        assert (gpu.n, gpu.obs_dim, gpu.n_actions) == (node.n, node.obs_dim, node.n_actions) == (2, 82, 96)
        assert abs(gpu.lap_length - node.lap_length) < 1e-3, f"Header lapLength mismatch: {gpu.lap_length} vs {node.lap_length}"

        n_obs0 = node.reset()
        g_obs0 = gpu.reset()
        r_diff = float(np.max(np.abs(n_obs0 - g_obs0)))
        print(f"  KRL1 header exact (lapLength={gpu.lap_length:.2f}m); reset max |obs_diff|={r_diff:.3e}", flush=True)
        assert r_diff < 1e-5, f"gpu_live_server reset mismatch: {r_diff}"

        # Roll forward 25 decisions (neutral settle at t=0, rocket start at t=1 [48ms<=100ms], drift at t=12..18)
        max_obs = 0.0
        max_rew = 0.0
        for t in range(25):
            if t == 0:
                act = encode_action((0, 0, 0, 0, 0))
            else:
                act = encode_action((0 if t < 12 else (1 if t < 18 else 0), 1, 1 if 12 <= t < 18 else 0, 0, 0))
            n_next, n_final, n_tail = node.step([act, act])
            g_next, g_final, g_tail = gpu.step([act, act])
            assert np.isfinite(g_next).all() and np.isfinite(g_tail).all()
            obs_d = float(np.max(np.abs(n_next - g_next)))
            rew_d = float(np.max(np.abs(n_tail[:, 0] - g_tail[:, 0])))
            max_obs = max(max_obs, obs_d)
            max_rew = max(max_rew, rew_d)
        print(f"  PASS: gpu_live_server KRL1 25-step rollout max_obs_diff={max_obs:.3e}, max_rew_diff={max_rew:.3e}", flush=True)
        assert max_obs < 1e-4 and max_rew < 1e-4, f"gpu_live_server step mismatch: obs={max_obs} rew={max_rew}"
    finally:
        node.close()
        gpu_err = gpu.close()
        assert "RESULT shortcutEntries=" in gpu_err, f"Expected shortcutEntries footer on stderr, got: {gpu_err!r}"


def main() -> int:
    check_guards_and_asset_cache()
    check_rl_ref_36arg_parity()
    check_shortcuts_equal_branches_virtual_walls()
    check_finish_drift_guard_near_line()
    check_gpu_live_server_cold_krl1()
    print("ALL KART 1587 + 36-ARG CLI + AUTO GPU ASSET EXPORT GATES PASSED!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
