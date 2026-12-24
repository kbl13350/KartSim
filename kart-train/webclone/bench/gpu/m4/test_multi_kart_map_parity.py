"""Lightweight silent multi-kart & multi-map GPU vs JS parity regression suite.

Designed to finish in <15s with minimal GPU/CPU load (strictly ``envs=2``,
``55..85`` steps per case) while verifying frame-by-frame ``obs`` / ``final_obs``
/ ``reward`` / ``done`` / ``outcome`` parity between ``GpuVecEnv`` and live Node
``env-server.mjs`` across:

1. Blocklist normalization (case, path prefixes, ``-track.1s``, ``-vw-<slug>``,
   and newly audited moving-obstacle maps) + asset cache key isolation.
2. Two-wheel motorcycle + V1 3-slot + wall-collision gauge + Team Nitro queue
   (``kart=1415`` ``protoBikeV1`` on ``village_I04``, ``race_booster=1, speed=7``).
3. Non-moto V1 3-slot + Team Nitro direct (``speed=4``) + 1-lap point-to-point
   finish crossing (``kart=51454`` on ``village_I11``, ``laps=1``).
4. Xun generation + charger + garage build + ``DJ`` directional jump pad road
   consumer (``kart=1636`` ``whiteKnightXUN`` on ``northeu_R02`` section 35).
5. Classic non-exceed / non-dual / empty-clips kart + ``*_rvs`` reverse track
   ``.rho`` auto-extraction + ``BS`` boost strip & ``DF`` drag (``kart=1``
   ``burst1`` on ``china_I05_rvs``).
6. Non-auto-transform kart + multi-branch shortcut track + ``equalBranches`` +
   ``reverseStart`` + v2 shaping penalties (``kart=853`` ``soundWave`` on
   ``village_I02``).
"""

from __future__ import annotations

import importlib.util
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import torch

M4_DIR = Path(__file__).resolve().parent
GPU_DIR = M4_DIR.parent
WEBCLONE_DIR = GPU_DIR.parent.parent
RL_DIR = WEBCLONE_DIR / "rl"
for _p in (M4_DIR, GPU_DIR / "m3", GPU_DIR / "m2", GPU_DIR, RL_DIR):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from blocklist import assert_supported, normalize_track_id  # noqa: E402
from gpu_assets import (  # noqa: E402
    CLIENT_DIR,
    DEFAULT_CACHE_ROOT,
    _trace_matches_request,
    check_track_supported,
    ensure_gpu_assets,
)

# The imports under this guard pull in triton, which has no macOS wheel. Without it the tests are skipped
# instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)
if _HAS_TRITON:
    from gpu_vec_env import GpuVecEnv  # noqa: E402
    from rl_ref import OBS_DIM, RlOptions, WALL_PENALTY_M, encode_action  # noqa: E402
import train as rl_train  # noqa: E402


class KrlNodeClient:
    """Minimal binary KRL1 client for live Node ``env-server.mjs`` parity checks."""

    def __init__(self, argv: list[str]):
        env = dict(os.environ)
        for key in ("KART_GPU_TRACE", "KART_GPU_META", "KART_GPU_TRIS", "KART_GPU_CELLS"):
            env.pop(key, None)
        self.proc = subprocess.Popen(
            ["node", "env-server.mjs", *argv],
            cwd=str(CLIENT_DIR),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._ready = False
        self.n = 0
        self.obs_dim = 0
        self.n_actions = 0
        self.lap_length = 0.0

    def wait_ready(self) -> None:
        if self._ready:
            return
        hdr = self._read_exact(20)
        if len(hdr) != 20 or hdr[:4] != b"KRL1":
            err = self.proc.stderr.read().decode("utf-8", errors="replace") if self.proc.stderr else ""
            self.close()
            raise RuntimeError(f"Failed to read KRL1 header from env-server.mjs:\n{err}")
        self.n, self.obs_dim, self.n_actions, self.lap_length = struct.unpack("<iiif", hdr[4:])
        self._ready = True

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

    def step(self, actions: list[int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        assert self.proc.stdin is not None
        self.proc.stdin.write(b"S" + np.asarray(actions, dtype=np.uint8).tobytes())
        self.proc.stdin.flush()
        floats = self.n * (2 * self.obs_dim + 6)
        arr = np.frombuffer(self._read_exact(4 * floats), dtype=np.float32).copy()
        next_obs = arr[: self.n * self.obs_dim].reshape(self.n, self.obs_dim)
        final_obs = arr[self.n * self.obs_dim : 2 * self.n * self.obs_dim].reshape(self.n, self.obs_dim)
        tail = arr[2 * self.n * self.obs_dim :].reshape(self.n, 6)
        return next_obs, final_obs, tail

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.write(b"Q")
                self.proc.stdin.flush()
        except OSError:
            pass
        try:
            self.proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _track_arg_for_node(track_id: str) -> str:
    in_client = CLIENT_DIR / f"{track_id}-track.1s"
    if in_client.is_file():
        return f"{track_id}-track.1s"
    extracted = DEFAULT_CACHE_ROOT / "_tracks" / f"{track_id}-track.1s"
    if extracted.is_file():
        return str(extracted.resolve())
    return f"{track_id}-track.1s"


def _build_39_argv(
    *,
    track: str,
    n: int = 2,
    seed: int = 42,
    mode: str = "train",
    repeat: int = 2,
    max_steps: int = 80,
    official: float = 0.5,
    laps: int = 2,
    gauge_reward: float = 0.25,
    flying_start: int = 1,
    wall_penalty: float = 0.4,
    start_section: int = -1,
    kart: int = 0,
    local_wall_penalty: float = 0.0,
    local_section_start: int = -1,
    local_section_end: int = -1,
    equal_branches: int = 0,
    wall_speed_penalty: float = 0.02,
    finish_aware: int = 1,
    finish_drift_guard: int = 1,
    mini_boost_reward: float = 0.4,
    low_speed_exceed_reward: float = 0.2,
    reverse_start: int = 0,
    shortcut_reward: float = 0.0,
    shortcut_penalty: float = 0.0,
    shortcut_practice: float = 0.0,
    shortcut_walls: int = 0,
    race_booster: int = 0,
    race_speed: int = 7,
    race_version: str = "国服",
    ksv_reference: str = "",
    ksv_time_reward: float = 0.0,
    ksv_route_reward: float = 0.0,
    virtual_walls: str = "",
    kart_build: str = "",
    arc_waste_penalty: float = 0.0,
    drift_overflow_penalty: float = 0.0,
    nitro_idle_penalty: float = 0.0,
) -> list[str]:
    argv = [
        track, "practiceV1-param.xml", str(n), str(seed), mode, str(repeat), str(max_steps),
        str(official), str(laps), str(gauge_reward), str(flying_start),
        str(wall_penalty), str(start_section), str(kart), str(local_wall_penalty),
        str(local_section_start), str(local_section_end), str(equal_branches),
        str(wall_speed_penalty), str(finish_aware), str(finish_drift_guard),
        str(mini_boost_reward), str(low_speed_exceed_reward), str(reverse_start),
        str(shortcut_reward), str(shortcut_penalty), str(shortcut_practice),
        str(shortcut_walls), str(race_booster), str(race_speed), race_version,
        ksv_reference, str(ksv_time_reward), str(ksv_route_reward),
        virtual_walls, kart_build,
        str(arc_waste_penalty), str(drift_overflow_penalty), str(nitro_idle_penalty),
    ]
    assert len(argv) == 39
    return argv


def _drive_action(step_idx: int, *, reverse_mode: bool = False) -> int:
    if reverse_mode:
        # Hold reverse throttle (accel=2) with mild steering, drift, and booster taps
        steer = 1 if (step_idx % 12) < 3 else (2 if (step_idx % 12) < 6 else 0)
        drift = 1 if (14 <= step_idx < 22) else 0
        boost = 1 if step_idx in (10, 28, 44) else 0
        return encode_action((steer, 2, drift, boost, 0))
    if step_idx == 0:
        return encode_action((0, 1, 0, 0, 0))  # rocket start
    if step_idx < 8:
        return encode_action((0, 1, 1 if step_idx == 4 else 0, 1 if step_idx == 3 else 0, 0))
    # Two clean drift + commit cycles to charge normal & team gauges, then fire nitro + exceed
    if 8 <= step_idx < 20:
        return encode_action((1, 1, 1, 0, 0))
    if step_idx == 20:
        return encode_action((2, 0, 0, 0, 0))
    if step_idx == 21:
        return encode_action((0, 1, 0, 0, 0))
    if 26 <= step_idx < 38:
        return encode_action((2, 1, 1, 0, 0))
    if step_idx == 38:
        return encode_action((1, 0, 0, 0, 0))
    if step_idx == 39:
        return encode_action((0, 1, 0, 0, 0))
    steer = 1 if (step_idx % 10) < 3 else (2 if (step_idx % 10) < 6 else 0)
    boost = 1 if step_idx in (23, 25, 42, 46, 52, 60, 68) else 0
    exceed = 1 if step_idx in (24, 44, 62) else 0
    return encode_action((steer, 1, 0, boost, exceed))


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class MultiKartMapParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not torch.cuda.is_available():
            raise unittest.SkipTest(
                "需要支持 CUDA 的 GPU 与 PyTorch CUDA 环境才能运行多图多车 GPU 0-ULP 对拍测试"
            )
        if not (CLIENT_DIR / "env-server.mjs").is_file():
            resources = WEBCLONE_DIR / "site" / "__p3553" / "resources"
            esbuild_pkg = CLIENT_DIR / "node_modules" / "esbuild" / "package.json"
            if not resources.is_file() or not esbuild_pkg.is_file():
                raise unittest.SkipTest(
                    "缺少游戏资源包（site/__p3553/resources）或 esbuild；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
                )
            rl_train.prepare("village_I04")

    def _run_parity(
        self,
        label: str,
        track_id: str,
        steps: int,
        *,
        action_fn=None,
        obs_tol: float = 1e-4,
        rew_tol: float = 1e-4,
        **kwargs,
    ) -> tuple[GpuVecEnv, list[np.ndarray]]:
        n_envs = int(kwargs.get("n", 2))
        seed = int(kwargs.get("seed", 42))
        mode = str(kwargs.get("mode", "train"))
        eval_mode = mode == "eval"
        laps = int(kwargs.get("laps", 2))
        kart = int(kwargs.get("kart", 0))
        kart_build = str(kwargs.get("kart_build", ""))
        race_booster = bool(kwargs.get("race_booster", 0))
        race_speed = int(kwargs.get("race_speed", 7))
        race_version = str(kwargs.get("race_version", "国服"))
        equal_branches = bool(kwargs.get("equal_branches", 0))
        shortcut_walls = bool(kwargs.get("shortcut_walls", 0)) and not eval_mode
        virtual_walls = str(kwargs.get("virtual_walls", ""))
        start_sec_raw = int(kwargs.get("start_section", -1))

        assets = ensure_gpu_assets(
            track_id,
            kart=kart,
            kart_explicit=True,
            kart_build=kart_build,
            race_booster=race_booster,
            race_speed=race_speed,
            race_version=race_version,
            laps=laps,
            equal_branches=equal_branches,
            shortcut_walls=shortcut_walls,
            virtual_walls=virtual_walls,
        )
        opts = RlOptions(
            repeat=int(kwargs.get("repeat", 2)),
            max_steps=int(kwargs.get("max_steps", 80)),
            official_prob=1.0 if eval_mode else float(kwargs.get("official", 0.5)),
            laps=laps,
            seed=seed,
            gauge_reward=float(kwargs.get("gauge_reward", 0.25)),
            flying_start=bool(kwargs.get("flying_start", 1)),
            wall_penalty=float(kwargs.get("wall_penalty", WALL_PENALTY_M)),
            start_section=start_sec_raw if start_sec_raw >= 0 else None,
            kart=kart,
            kart_build=kart_build,
            race_booster=race_booster,
            race_speed=race_speed,
            race_version=race_version,
            local_wall_penalty=float(kwargs.get("local_wall_penalty", 0.0)),
            local_section_start=int(kwargs.get("local_section_start", -1)),
            local_section_end=int(kwargs.get("local_section_end", -1)),
            equal_branches=equal_branches,
            wall_speed_penalty=float(kwargs.get("wall_speed_penalty", 0.02)),
            finish_aware=True,
            finish_drift_guard=bool(kwargs.get("finish_drift_guard", 1)),
            mini_boost_reward=float(kwargs.get("mini_boost_reward", 0.4)),
            low_speed_exceed_reward=float(kwargs.get("low_speed_exceed_reward", 0.2)),
            reverse_start=bool(kwargs.get("reverse_start", 0)),
            shortcut_reward=float(kwargs.get("shortcut_reward", 0.0)),
            shortcut_penalty=float(kwargs.get("shortcut_penalty", 0.0)),
            shortcut_practice=float(kwargs.get("shortcut_practice", 0.0)),
            shortcut_walls=shortcut_walls,
            virtual_walls=virtual_walls,
            arc_waste_penalty=0.0 if eval_mode else float(kwargs.get("arc_waste_penalty", 0.0)),
            drift_overflow_penalty=0.0 if eval_mode else float(kwargs.get("drift_overflow_penalty", 0.0)),
            nitro_idle_penalty=0.0 if eval_mode else float(kwargs.get("nitro_idle_penalty", 0.0)),
        )
        track_arg = _track_arg_for_node(assets.track_id)
        argv = _build_39_argv(track=track_arg, **kwargs)
        node = KrlNodeClient(argv)
        try:
            g_env = GpuVecEnv.from_assets(assets, options=opts, envs=n_envs, shared_rng=True)
            node.wait_ready()
            tails: list[np.ndarray] = []
            n_obs0 = node.reset()
            g_obs0 = g_env.reset().cpu().numpy()
            assert np.all(np.isfinite(g_obs0)), f"{label}: non-finite initial GPU obs"
            init_diff = float(np.max(np.abs(n_obs0 - g_obs0)))
            self.assertLess(init_diff, obs_tol, f"{label}: reset obs diff {init_diff:.3e}")

            B = int(kwargs.get("n", 2))
            for t in range(steps):
                if action_fn is not None:
                    acts = [action_fn(t, i) for i in range(B)]
                else:
                    acts = [_drive_action(t + i * 5) for i in range(B)]
                n_next, n_final, n_tail = node.step(acts)
                g_next_t, g_final_t, g_tail_t = g_env.step(
                    torch.tensor(acts, device="cuda", dtype=torch.int64)
                )
                g_next = g_next_t.cpu().numpy()
                g_final = g_final_t.cpu().numpy()
                g_tail = g_tail_t.cpu().numpy()
                tails.append(g_tail)

                self.assertTrue(np.all(np.isfinite(g_next)), f"{label} step {t}: non-finite next_obs")
                self.assertTrue(np.all(np.isfinite(g_tail)), f"{label} step {t}: non-finite tail")

                obs_d = max(
                    float(np.max(np.abs(n_next - g_next))),
                    float(np.max(np.abs(n_final - g_final))),
                )
                rew_d = float(np.max(np.abs(n_tail[:, 0] - g_tail[:, 0])))
                if obs_d > obs_tol or rew_d > rew_tol or not np.array_equal(n_tail[:, 1:3], g_tail[:, 1:3]):
                    bad = int(np.argmax(np.abs(n_final - g_final)))
                    ei, sj = divmod(bad, OBS_DIM)
                    self.fail(
                        f"{label} step {t} mismatch (env={ei}, obs[{sj}]): "
                        f"obs_d={obs_d:.3e} (js={n_final[ei, sj]:.6f} vs gpu={g_final[ei, sj]:.6f}), "
                        f"rew_d={rew_d:.3e} (js={n_tail[:, 0]} vs gpu={g_tail[:, 0]}), "
                        f"done/out js={n_tail[:, 1:3]} vs gpu={g_tail[:, 1:3]}"
                    )
        finally:
            node.close()
        return g_env, tails

    def test_1_blocklist_and_cache_isolation(self) -> None:
        blocked_inputs = [
            "world_R06",
            "WORLD_r06",
            "C:/tracks/world_R06-track.1s",
            "../sub/Beach_R03-TRACK.1S",
            "world_R06-vw-tight",
            "CASTLE_I05-VW-v1",
            "castle_I05",
            "moonhill_R04",
            "pirate_R01_rvs",
            "abyss_I03",
            "gold_R03",
        ]
        for raw in blocked_inputs:
            with self.subTest(raw=raw):
                with self.assertRaises(SystemExit):
                    assert_supported(raw)
                with self.assertRaises(SystemExit):
                    check_track_supported(raw)
                with self.assertRaises(SystemExit):
                    rl_train.assert_gpu_map_supported(raw)

        self.assertEqual(normalize_track_id("C:/a/b/village_I04-vw-s1-track.1s"), "village_I04")
        self.assertEqual(check_track_supported("VILLAGE_i04-vw-test"), "village_I04")

        # Verify _trace_matches_request rejects mismatched trackId, laps, kart, build, booster, speed
        a_i04 = ensure_gpu_assets("village_I04", kart=0, laps=2)
        self.assertTrue(
            _trace_matches_request(
                a_i04.init, track_id="village_I04", laps=2, kart=0,
                kart_explicit=True, kart_build="", race_booster=False, race_speed=7, race_version="国服",
            )
        )
        self.assertFalse(
            _trace_matches_request(
                a_i04.init, track_id="village_R01", laps=2, kart=0,
                kart_explicit=True, kart_build="", race_booster=False, race_speed=7, race_version="国服",
            )
        )
        self.assertFalse(
            _trace_matches_request(
                a_i04.init, track_id="village_I04", laps=1, kart=0,
                kart_explicit=True, kart_build="", race_booster=False, race_speed=7, race_version="国服",
            )
        )
        self.assertFalse(
            _trace_matches_request(
                a_i04.init, track_id="village_I04", laps=2, kart=1587,
                kart_explicit=True, kart_build="", race_booster=False, race_speed=7, race_version="国服",
            )
        )

    def test_2_motorcycle_v1_3slot_and_team_nitro_queue(self) -> None:
        # kart=1415 (protoBikeV1): real 2-wheel motorcycle + 3 speed slots + exceed + wallCollGauge + Team Nitro queue
        g_env, _ = self._run_parity(
            "Moto-V1-3Slot-TeamQueue",
            "village_I04",
            steps=65,
            max_steps=120,
            n=2,
            seed=31,
            official=0.0,
            laps=2,
            flying_start=1,
            kart=1415,
            race_booster=1,
            race_speed=7,
        )
        self.assertEqual(g_env.slot_cap, 3)
        self.assertTrue(bool(g_env.live_device.tuning.get("motorcycleType")))
        # Confirm drift commits actually charged the GPU team nitro meter / queue
        tg_val = g_env.live_device.n_pack[4].detach().cpu().numpy()
        tg_qlen = g_env.team_q_len.detach().cpu().numpy()
        slots = g_env.speed_slots.detach().cpu().numpy()
        team_active = bool(np.any(tg_val > 0.0) or np.any(tg_qlen > 0) or np.any(slots == 14))
        self.assertTrue(team_active, f"Expected Team Nitro gauge/slot activity, got val={tg_val}, qlen={tg_qlen}, slots={slots}")
        g_env.close()

    def test_3_v1_3slot_team_direct_and_1lap_finish(self) -> None:
        # kart=51454 (tw51454_candyV1): 3-slot V1 car + CN-infinite direct team nitro (speed=4)
        # village_I11: 1-lap point-to-point course (3 sections, final gate) -> crosses finish line!
        g_env, tails = self._run_parity(
            "V1-3Slot-TeamDirect-1LapFinish",
            "village_I11",
            steps=68,
            action_fn=lambda t, _i: encode_action((0, 1, 0, 1 if (t % 6 == 1) else 0, 1 if t in (15, 35, 55) else 0)),
            n=2,
            seed=19,
            repeat=10,
            official=1.0,
            laps=1,
            flying_start=1,
            kart=51454,
            race_booster=1,
            race_speed=4,
            max_steps=200,
        )
        self.assertEqual(g_env.slot_cap, 3)
        finished_count = sum(int(np.sum((tl[:, 1] == 1.0) & (tl[:, 2] == 1.0))) for tl in tails)
        self.assertGreaterEqual(finished_count, 1, "Expected >=1 1-lap finish crossing on village_I11")
        g_env.close()

    def test_4_xun_charger_build_and_dj_jump_pad(self) -> None:
        # kart=1636 (whiteKnightXUN): 2 slots + exceed + chargerEnabled=True + garage build
        # northeu_R02 section 35: DJ0/-45/67 directional jump pad consumer + jumpHint
        g_env, _ = self._run_parity(
            "Xun-1636-Charger-DJJumpPad",
            "northeu_R02",
            steps=50,
            action_fn=lambda t, _i: encode_action((0, 1, 0, 1 if t in (2, 18, 34) else 0, 1 if t == 8 else 0)),
            n=2,
            seed=55,
            official=0.0,
            start_section=35,
            laps=2,
            flying_start=1,
            kart=1636,
            kart_build="e30h30w30b30x3s153575",
        )
        self.assertTrue(g_env.live_device.has_consumers)
        self.assertGreater(g_env.charger_use_count_u32, 0)
        g_env.close()

    def test_5_classic_kart_reverse_track_and_boost_strip(self) -> None:
        # kart=1 (burst1): classic kart with instAccelGaugeLength=0, dualBoosterEnabled=False, empty clipMs={}
        # china_I05_rvs: reverse track extracted from .rho with BS3.0 boost strips + DF0.5/DF0.7 drag + reset surfaces
        g_env, _ = self._run_parity(
            "Classic-Burst1-ReverseTrack-BS",
            "china_I05_rvs",
            steps=50,
            n=2,
            seed=88,
            official=0.5,
            laps=2,
            flying_start=1,
            kart=1,
        )
        self.assertEqual(g_env.inst_gauge_len, 0.0)
        self.assertFalse(g_env.dual_enabled)
        self.assertEqual(g_env.anim_max_state, 0)
        self.assertTrue(g_env.live_device.has_consumers)
        g_env.close()

    def test_6_shortcut_branches_reverse_start_and_v2_shaping(self) -> None:
        # kart=853 (soundWave): isTransformAutoCharge=False, no exceed, no dual
        # village_I02: multi-branch shortcut track + equalBranches + shortcutReward/Penalty + reverseStart + v2 shaping
        g_env, _ = self._run_parity(
            "NonAutoTransform-Shortcuts-ReverseStart-V2Shaping",
            "village_I02",
            steps=50,
            action_fn=lambda t, i: _drive_action(t + i * 3, reverse_mode=True),
            n=2,
            seed=105,
            official=0.0,
            laps=3,
            flying_start=0,
            kart=853,
            equal_branches=1,
            reverse_start=1,
            shortcut_reward=8.0,
            shortcut_penalty=4.0,
            shortcut_practice=1.0,
            arc_waste_penalty=0.1,
            drift_overflow_penalty=0.2,
            nitro_idle_penalty=0.2,
        )
        self.assertFalse(g_env.transform_auto)
        g_env.close()


if __name__ == "__main__":
    t0 = time.perf_counter()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(MultiKartMapParityTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    elapsed = time.perf_counter() - t0
    print(f"\nTotal multi-kart/multi-map parity runtime: {elapsed:.2f}s", flush=True)
    sys.exit(0 if result.wasSuccessful() else 1)
