"""Pure-CPU tests for ``gpu_engine.track_kart`` and ``gpu_engine.engine``."""

from __future__ import annotations

import json
import importlib
import importlib.util
import math
import os
import py_compile
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch

WEBCLONE_DIR = Path(__file__).resolve().parents[2]
if str(WEBCLONE_DIR) not in sys.path:
    sys.path.insert(0, str(WEBCLONE_DIR))

from gpu_engine.search import sanitize_open_loop_grounded_boosts  # noqa: E402
from gpu_engine import (  # noqa: E402
    EngineConfig,
    KartCudaEngine,
    SnapshotPool,
    TrackKartCatalog,
    apply_grounded_4w_gate,
    apply_repeat_down_latch,
    assert_scheme_a_clean,
    assert_scheme_a_json_doc,
    compute_airborne_boost_starts_np,
    compute_airborne_boost_starts_torch,
    compute_body_yaw_rad,
    edges_to_want_keys,
    export_8ms_fingering_json,
    is_scheme_a_clean,
    load_seed_want_keys,
    pack_track_obstacles,
    resolve_kart,
    resolve_track,
    resolve_track_and_kart,
    sanitize_want_keys_sub,
    verify_triple_admission_gate,
    want_keys_to_edges,
)


class MockCpuVecEnv:
    """Deterministic pure-CPU mock ``vec_env`` exercising ``KartCudaEngine`` & ``SnapshotPool`` without GPU."""

    def __init__(self, envs: int = 8, *, finish_prog_m: float = 200.0, tick_ms: int = 8) -> None:
        self.envs = int(envs)
        self.device = torch.device("cpu")
        self.tick_ms = int(tick_ms)
        self.lap_length = float(finish_prog_m) / 2.0
        self.env_laps = 2
        self.auto_reset = False
        self.dual_auto = False

        B = self.envs
        self.pos = torch.zeros((B, 3), dtype=torch.float32)
        self.vel = torch.zeros((B, 3), dtype=torch.float32)
        self.forward = torch.zeros((B, 3), dtype=torch.float32)
        self.forward[:, 2] = 1.0
        self.right = torch.zeros((B, 3), dtype=torch.float32)
        self.right[:, 0] = 1.0
        self.hit = torch.ones((B, 4), dtype=torch.float32)
        self.n_pack = torch.zeros((64, B), dtype=torch.float32)
        self.f_pack = torch.zeros((16, B), dtype=torch.float32)
        self.live_device = types.SimpleNamespace(
            s={"pos": self.pos, "vel": self.vel, "forward": self.forward, "right": self.right, "hit": self.hit},
            n_pack=self.n_pack,
            f_pack=self.f_pack,
        )

        self.obs_buf = torch.zeros((B, 160), dtype=torch.float32)
        self.final_obs_buf = torch.zeros((B, 160), dtype=torch.float32)
        self.tail_buf = torch.zeros((B, 6), dtype=torch.float32)
        self.held_keys = torch.zeros((B, 7), dtype=torch.int32)
        self.want_keys = torch.zeros((B, 7), dtype=torch.int32)
        self.route_dist = torch.zeros((B,), dtype=torch.float32)
        self.race_ms = torch.zeros((B,), dtype=torch.int32)
        self.steps = torch.zeros((B,), dtype=torch.int32)
        self.ended = torch.zeros((B,), dtype=torch.int32)
        self.rescues = torch.zeros((B,), dtype=torch.int32)
        self.dec_wall = torch.zeros((B,), dtype=torch.int32)
        self.nitro = torch.ones((B,), dtype=torch.int32) * 2
        self.slot_dis = torch.zeros((B, 2), dtype=torch.int32)
        self.drift_dir = torch.zeros((B,), dtype=torch.int32)
        self._finish_prog_m = float(finish_prog_m)

    def reset(self, *, force_official: bool = True) -> torch.Tensor:
        _ = force_official
        self.pos.zero_()
        self.vel.zero_()
        self.vel[:, 2] = 40.0
        self.forward.zero_()
        self.forward[:, 2] = 1.0
        self.hit.fill_(1.0)
        self.n_pack.zero_()
        self.n_pack[57, :] = 40.0 * 3.6
        self.f_pack.zero_()
        self.held_keys.zero_()
        self.route_dist.zero_()
        self.race_ms.zero_()
        self.steps.zero_()
        self.ended.zero_()
        self.rescues.zero_()
        self.dec_wall.zero_()
        self.nitro.fill_(2)
        self.drift_dir.zero_()
        return self.obs_buf

    def _cpu_extract_row(self, idx: int) -> dict[str, torch.Tensor]:
        return {
            "pos": self.pos[idx].clone(),
            "vel": self.vel[idx].clone(),
            "forward": self.forward[idx].clone(),
            "hit": self.hit[idx].clone(),
            "n_pack": self.n_pack[:, idx].clone(),
            "f_pack": self.f_pack[:, idx].clone(),
            "held_keys": self.held_keys[idx].clone(),
            "route_dist": self.route_dist[idx].clone(),
            "race_ms": self.race_ms[idx].clone(),
            "steps": self.steps[idx].clone(),
            "ended": self.ended[idx].clone(),
            "rescues": self.rescues[idx].clone(),
            "nitro": self.nitro[idx].clone(),
        }

    def _cpu_inject_row(self, row: dict[str, torch.Tensor], dst: int) -> None:
        self.pos[dst].copy_(row["pos"])
        self.vel[dst].copy_(row["vel"])
        self.forward[dst].copy_(row["forward"])
        self.hit[dst].copy_(row["hit"])
        self.n_pack[:, dst].copy_(row["n_pack"])
        self.f_pack[:, dst].copy_(row["f_pack"])
        self.held_keys[dst].copy_(row["held_keys"])
        self.route_dist[dst].copy_(row["route_dist"])
        self.race_ms[dst].copy_(row["race_ms"])
        self.steps[dst].copy_(row["steps"])
        self.ended[dst].copy_(row["ended"])
        self.rescues[dst].copy_(row["rescues"])
        self.nitro[dst].copy_(row["nitro"])

    def capture_snapshot(self, indices=None) -> dict[str, Any]:
        idxs = list(range(self.envs)) if indices is None else [int(i) for i in indices]
        return {"rows": [self._cpu_extract_row(i) for i in idxs], "size": len(idxs)}

    def restore_snapshot(self, snap: dict[str, Any], src_indices=None, dst_indices=None) -> None:
        rows = snap["rows"]
        s_idx = list(range(len(rows))) if src_indices is None else [int(i) for i in src_indices]
        d_idx = list(range(self.envs)) if dst_indices is None else [int(i) for i in dst_indices]
        if len(s_idx) == 1 and len(d_idx) > 1:
            s_idx = s_idx * len(d_idx)
        for si, di in zip(s_idx, d_idx):
            self._cpu_inject_row(rows[si], di)

    def step_want_keys(self, wk: torch.Tensor, *, solver_fast: bool = False, active_mask=None, copy: bool = False):
        _ = (solver_fast, copy)
        B = self.envs
        act = (
            torch.ones((B,), dtype=torch.bool)
            if active_mask is None
            else (torch.as_tensor(active_mask, dtype=torch.int32).reshape(B) != 0)
        )
        wk_i = torch.as_tensor(wk, dtype=torch.int32)
        self.dec_wall.zero_()
        for i in range(B):
            if not bool(act[i]) or int(self.ended[i]) != 0:
                continue
            row = wk_i[i]
            up_v, dn_v, lt_v, rt_v, dr_v, bs_v, ex_v = (int(row[c]) for c in range(7))
            base_spd = 62.0 if up_v > 0 else 45.0
            if up_v == 2:
                base_spd += 6.0
                self.n_pack[35, i] = 2.0
            if bs_v in (1, 2, 3) and int(self.nitro[i]) > 0:
                base_spd += 12.0
                self.n_pack[35, i] = 3.0
            if ex_v in (1, 2, 3):
                base_spd += 5.0
            if dn_v != 0:
                base_spd -= 15.0
            if dr_v != 0:
                self.f_pack[0, i] = 1.0
                if lt_v == 2 or rt_v == 2:
                    base_spd += 3.0  # low-slip #313 Kuaila speed advantage
                    self.vel[i, 0] = 0.40 * base_spd
                    self.vel[i, 2] = math.sqrt(max(0.0, 1.0 - 0.40 * 0.40)) * base_spd
                else:
                    base_spd -= 4.0  # uncontrolled scrub loss (slip ~0.71 rad >= 0.52)
                    self.vel[i, 0] = 0.65 * base_spd
                    self.vel[i, 2] = math.sqrt(max(0.0, 1.0 - 0.65 * 0.65)) * base_spd
            else:
                self.f_pack[0, i] = 0.0
                self.n_pack[34, i] = 1.0  # b50 ready after drift
                self.vel[i, 0] = 0.0
                self.vel[i, 2] = base_spd

            dt_s = self.tick_ms / 1000.0
            self.n_pack[57, i] = base_spd * 3.6
            self.pos[i, 2] += base_spd * dt_s
            self.route_dist[i] += base_spd * dt_s
            self.steps[i] += 1
            self.race_ms[i] = int(self.steps[i]) * self.tick_ms

            for c in range(5):
                self.held_keys[i, c] = 1 if int(row[c]) != 0 else 0
            for c in (5, 6):
                self.held_keys[i, c] = 0 if int(row[c]) in (0, 3) else 1

            if float(self.route_dist[i]) >= self._finish_prog_m:
                self.ended[i] = 1
        return self.obs_buf, self.final_obs_buf, self.tail_buf

    def close(self) -> None:
        pass


_HAS_KART_PROFILES = bool(TrackKartCatalog(WEBCLONE_DIR).list_karts())
_HAS_SITE_PACKS = (
    (WEBCLONE_DIR / "site" / "__p3553" / "archive-index").is_file()
    and (WEBCLONE_DIR / "site" / "p3553").is_dir()
)
_HAS_INSTALLED_ESBUILD = (
    WEBCLONE_DIR / "KartSim-src" / "client" / "node_modules" / "esbuild" / "package.json"
).is_file()
_SKIP_NO_KART_PROFILES = (
    "缺少 kart-profiles.json（车型参数表）；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源与车型参数"
)
_SKIP_NO_TRACK_PACKS = (
    "缺少游戏赛道资源包（site/p3553）、esbuild 或 kart-profiles.json；请先运行 python kart-train/webclone/setup_env.py 准备运行环境"
)
# bench/gpu/cuda_native/__init__.py and bench/gpu/m4/gpu_vec_env.py import triton, which has no macOS wheel.
# Without it the dynamic-obstacle pack reports "obstacles_pack_not_installed" and GpuVecEnv cannot be imported.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；动态障碍打包模块和 GpuVecEnv 都要导入它，请在装有 triton 的机器上运行"
)


class TestHygieneAndTrackKartResolver(unittest.TestCase):
    def test_gpu_asset_exporter_selects_installed_client_with_esbuild(self) -> None:
        m4_dir = WEBCLONE_DIR / "bench" / "gpu" / "m4"
        if str(m4_dir) not in sys.path:
            sys.path.insert(0, str(m4_dir))
        gpu_assets = importlib.import_module("gpu_assets")
        if _HAS_INSTALLED_ESBUILD:
            self.assertEqual(gpu_assets.CLIENT_DIR.resolve(),
                             (WEBCLONE_DIR / "KartSim-src" / "client").resolve())
            self.assertTrue((gpu_assets.CLIENT_DIR / "node_modules" / "esbuild" / "package.json").is_file())
        else:
            self.assertIn(gpu_assets.CLIENT_DIR, gpu_assets._CLIENT_CANDIDATES)
        native = types.SimpleNamespace(
            track_id="beach_R02", supported=True, unsupported_types=(), has_moving_roads=True,
            to_cuda_native_dict=lambda *_args, **_kwargs: {},
            allocate_env_state=lambda *_args, **_kwargs: object(),
        )
        support = types.SimpleNamespace(
            track_id="beach_R02", available=True, supported=True, unsupported_types=(), native_bundle=native,
        )
        self.assertTrue(gpu_assets._has_verified_native_moving_roads("beach_R02", support))
        self.assertFalse(gpu_assets._has_verified_native_moving_roads("beach_R03", support))
        native.unsupported_types = ("moving_road",)
        self.assertFalse(gpu_assets._has_verified_native_moving_roads("beach_R02", support))
        exporter = (WEBCLONE_DIR / "bench" / "gpu" / "dump_init.ts").read_text("utf-8")
        self.assertIn("cfg.allowNativeMovingRoads === true", exporter)
        self.assertIn("isMovableRoad(triangle.roadDescriptor)", exporter)
        self.assertIn("movingRoadIssue(triangle.roadDescriptor, triangle.origin.mesh)", exporter)
        self.assertIn("unconsumedRoadIssues.length || runtimeIssues.length", exporter)

    def test_pure_lf_py_compile_and_zero_hardcoded_leaks(self) -> None:
        pkg_dir = WEBCLONE_DIR / "gpu_engine"
        banned_map = "village" + "_" + "R01"
        banned_kart = "16" + "36"
        py_files = sorted(pkg_dir.rglob("*.py"))
        self.assertGreaterEqual(len(py_files), 7)
        for p in py_files:
            py_compile.compile(str(p), doraise=True)
            raw = p.read_bytes()
            self.assertEqual(raw.count(b"\r\n"), 0, f"CRLF detected in {p}")
            txt = raw.decode("utf-8")
            self.assertNotIn(banned_map, txt, f"Hardcoded track leaked in {p}")
            self.assertNotIn(banned_kart, txt, f"Hardcoded kart leaked in {p}")

    def test_scheme_a_purity_guards(self) -> None:
        forbidden = (
            "local/reports/oMYSTICo_trace.json",
            "local/tech_coach/_top6_dataset/data.npz",
            "local/reports/ksv-ref-fast.json",
            "样本/competitor.json",
            "local/competitor_intel/run.json",
            "local/v18_exp_shards/shard0.npz",
            "traces/id_390_pb.json",
        )
        for bad in forbidden:
            self.assertFalse(is_scheme_a_clean(bad), bad)
            with self.assertRaises(ValueError):
                assert_scheme_a_clean(bad)
        self.assertTrue(is_scheme_a_clean("local/reports/self_generated_pb_8ms_fingering.json"))
        with self.assertRaises(ValueError):
            assert_scheme_a_json_doc({"source": "oMYSTICo_import", "race": {}})

    def test_299_map_catalog_and_generic_kart_resolution(self) -> None:
        catalog = TrackKartCatalog(WEBCLONE_DIR)
        all_tracks = catalog.list_tracks(include_obstacle_tracks=True)
        self.assertGreaterEqual(len(all_tracks), 250)

        t_speed = resolve_track("forest_r02", webclone=WEBCLONE_DIR)
        self.assertEqual(t_speed.track_id, "forest_R02")
        self.assertEqual(t_speed.game_type, "speed")
        self.assertEqual(t_speed.laps, 2)
        self.assertFalse(t_speed.in_static_blocklist)

        t_rail = resolve_track("beach_R03", strict_blocklist=False, webclone=WEBCLONE_DIR)
        self.assertTrue(t_rail.has_rails)
        self.assertTrue(t_rail.in_static_blocklist)
        if _HAS_SITE_PACKS and _HAS_INSTALLED_ESBUILD and _HAS_TRITON:
            t_rail_strict = resolve_track("beach_R03", strict_blocklist=True, webclone=WEBCLONE_DIR)
            self.assertEqual(t_rail_strict.track_id, "beach_R03")

        if not _HAS_KART_PROFILES:
            self.skipTest(_SKIP_NO_KART_PROFILES)
        k0 = resolve_kart(0, webclone=WEBCLONE_DIR)
        self.assertEqual(k0.kart_id, 0)
        self.assertEqual(k0.kart_build, "")

        k_custom = resolve_kart(1587, kart_build="e1080h1080c132393", validate_capability=False, webclone=WEBCLONE_DIR)
        self.assertEqual(k_custom.kart_id, 1587)
        self.assertEqual(k_custom.kart_build, "e1080h1080c132393")

    def test_strict_track_support_and_unknown_kart_fail_closed(self) -> None:
        catalog = TrackKartCatalog(WEBCLONE_DIR)
        dynamic_spec = catalog.resolve_track("brodi_R02", strict_blocklist=False)
        self.assertTrue(dynamic_spec.has_dynamic_obstacles or dynamic_spec.has_rails)
        unsupported = types.SimpleNamespace(
            available=True,
            supported=False,
            has_obstacles=False,
            has_rails=False,
            unsupported_types=("unsupported_geometry",),
            summary={"reason": "test"},
        )
        with mock.patch("gpu_engine.track_kart.pack_track_obstacles", return_value=unsupported) as pack:
            with self.assertRaisesRegex(ValueError, "requires supported dynamic obstacle/rail assets"):
                catalog.resolve_track("brodi_R02")
        pack.assert_called_once()
        hazard_native = types.SimpleNamespace(
            track_id="factory_I05", num_hazards=2, supported=True, unsupported_types=(),
            to_cuda_native_dict=lambda *_args, **_kwargs: {}, allocate_env_state=lambda *_args: object(),
        )
        hazard_bundle = types.SimpleNamespace(
            available=True, supported=True, has_obstacles=False, has_rails=False,
            unsupported_types=(), native_bundle=hazard_native, summary={"num_hazards": 2},
        )
        with mock.patch("gpu_engine.track_kart.pack_track_obstacles", return_value=hazard_bundle):
            resolved_hazard = catalog.resolve_track("factory_I05", strict_blocklist=True)
            self.assertEqual(resolved_hazard.track_id, "factory_I05")
        synthetic_profiles = {
            "1587": {"itemId": 1587, "systemKey": "test_kart", "engineGrade": 7,
                     "body": {}, "visual": {}, "box": {}, "clipMs": {}}
        }
        profile_ctx = (
            mock.patch.object(catalog, "_load_kart_profiles", return_value=synthetic_profiles)
            if not _HAS_KART_PROFILES
            else mock.patch.object(catalog, "_load_kart_profiles", wraps=catalog._load_kart_profiles)
        )
        with profile_ctx, mock.patch("gpu_engine.track_kart.pack_track_obstacles", return_value=unsupported) as pack:
            with self.assertRaisesRegex(ValueError, "requires supported dynamic obstacle/rail assets"):
                catalog.resolve(track="brodi_R02", kart=1587)
        pack.assert_called_once()
        with self.assertRaisesRegex(ValueError, "Unknown kart itemId"):
            catalog.resolve_kart(987654321, validate_capability=False)

        from gpu_engine import cli as cli_module

        with mock.patch.object(cli_module, "TrackKartCatalog") as catalog_type:
            catalog_type.return_value.resolve.return_value = object()
            cli_module._resolve_from_cli_args(
                types.SimpleNamespace(seed="", track="brodi_R02", kart="1587", laps=0, tick_ms=8, kart_build=""),
                load_assets=False,
            )
            self.assertIs(catalog_type.return_value.resolve.call_args.kwargs["strict_blocklist"], True)

    def test_road_descriptor_blocker_requires_a_verified_moving_road_pack(self) -> None:
        from gpu_engine.track_kart import _obstacle_pack_supports_track

        spec = types.SimpleNamespace(
            has_dynamic_obstacles=False, has_rails=False, blockers=("road-descriptor",),
        )
        native = types.SimpleNamespace(
            supported=True, unsupported_types=(), has_moving_roads=False,
            to_cuda_native_dict=lambda *_args, **_kwargs: {},
            allocate_env_state=lambda *_args, **_kwargs: object(),
        )
        bundle = types.SimpleNamespace(
            available=True, supported=True, native_bundle=native,
            has_obstacles=False, has_rails=False, has_hazards=False,
        )
        self.assertFalse(_obstacle_pack_supports_track(spec, bundle))
        native.has_moving_roads = True
        self.assertTrue(_obstacle_pack_supports_track(spec, bundle))

    def test_mine_track_pad_only_pack_is_supported_without_obstacles_or_rails(self) -> None:
        from gpu_engine.track_kart import _obstacle_pack_supports_track

        spec = types.SimpleNamespace(
            track_id="mine_R05", has_dynamic_obstacles=True, has_rails=False,
            blockers=(),
        )
        native = types.SimpleNamespace(
            to_cuda_native_dict=lambda *_args, **_kwargs: {},
            allocate_env_state=lambda *_args, **_kwargs: object(),
        )
        summary = {
            "track_id": "mine_R05", "abi_version": 1, "has_warpnext": 0,
            "support_flags": 0, "supported_types": ["oob_reset_kr", "road_factor_DF"],
            "num_obstacles": 0, "num_rails": 0, "num_pad_consumers": 987,
            "num_triggers": 0,
        }
        bundle = types.SimpleNamespace(
            available=True, supported=True, unsupported_types=(), native_bundle=native,
            has_obstacles=False, has_rails=False, has_hazards=False, summary=summary,
        )
        self.assertTrue(_obstacle_pack_supports_track(spec, bundle))
        bundle.unsupported_types = ("unsupported_geometry",)
        self.assertFalse(_obstacle_pack_supports_track(spec, bundle))

    @unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
    @unittest.skipUnless(_HAS_SITE_PACKS and _HAS_INSTALLED_ESBUILD and _HAS_KART_PROFILES, _SKIP_NO_TRACK_PACKS)
    def test_real_gpu_asset_gate_for_supported_and_unsupported_dynamic_maps(self) -> None:
        m4_dir = WEBCLONE_DIR / "bench" / "gpu" / "m4"
        if str(m4_dir) not in sys.path:
            sys.path.insert(0, str(m4_dir))
        gpu_assets = importlib.import_module("gpu_assets")
        catalog = TrackKartCatalog(WEBCLONE_DIR)

        supported_tracks = (
            ("abyss_I01", True, False, 4),
            ("beach_R03", False, True, 48),
        )
        gate_json = WEBCLONE_DIR / "rl" / "gpu-live-blocklist.json"
        gate_env = {
            "KART_GPU_TRACE": str(gate_json),
            "KART_GPU_META": str(gate_json),
            "KART_GPU_TRIS": str(gate_json),
            "KART_GPU_CELLS": str(gate_json),
        }
        # The env paths exercise ensure_gpu_assets' prebuilt return after its real
        # support gate; these returned paths are not loaded as simulation assets.
        with mock.patch.dict(os.environ, gate_env):
            for track_id, wants_obstacles, wants_rails, expected_count in supported_tracks:
                resolved = catalog.resolve(track=track_id, kart=1587, strict_blocklist=True)
                pack = resolved.obstacles
                self.assertIsNotNone(pack)
                assert pack is not None
                self.assertTrue(pack.available)
                self.assertTrue(pack.supported)
                self.assertEqual(pack.has_obstacles, wants_obstacles)
                self.assertEqual(pack.has_rails, wants_rails)
                self.assertIsNotNone(pack.native_bundle)
                if wants_obstacles:
                    self.assertEqual(int(pack.summary["num_obstacles"]), expected_count)
                else:
                    self.assertEqual(int(pack.summary["num_rails"]), expected_count)

                with self.assertRaises(SystemExit):
                    gpu_assets.ensure_gpu_assets(track_id)
                with self.assertRaises(SystemExit):
                    gpu_assets.ensure_gpu_assets(track_id, allow_dynamic_supported=True)
                self.assertEqual(
                    gpu_assets.check_track_supported(
                        track_id,
                        allow_dynamic_supported=True,
                        dynamic_support=pack,
                    ),
                    track_id,
                )
                assets = gpu_assets.ensure_gpu_assets(
                    track_id,
                    allow_dynamic_supported=True,
                    dynamic_support=pack,
                )
                self.assertEqual(assets.track_id, track_id)

        moving_road = catalog.resolve(track="beach_R02", kart=1587,
                                      strict_blocklist=True, load_assets=True)
        self.assertIsNotNone(moving_road.obstacles)
        assert moving_road.obstacles is not None
        self.assertTrue(moving_road.obstacles.supported)
        self.assertTrue(moving_road.obstacles.native_bundle.has_moving_roads)

    @unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
    @unittest.skipUnless(_HAS_SITE_PACKS and _HAS_INSTALLED_ESBUILD, _SKIP_NO_TRACK_PACKS)
    def test_strict_catalog_accepts_warpnext_and_moving_road_tracks(self) -> None:
        catalog = TrackKartCatalog(WEBCLONE_DIR)
        warp_tracks = (
            "abyss_R01", "abyss_R03", "brodi_R01", "camelot_R02", "desert_I10", "desert_R06",
            "fairy_I01", "fairy_R01", "fengshen_R01", "fengshen_R02", "god_I02", "god_R02",
            "god_R03", "ice_R01", "ice_R07", "ice_R08", "jurassic_R04", "mabi_R02", "maple_R02",
            "mine_R08", "nemo_I03", "nemo_R01", "nemo_R03", "nymph_R01", "sword_R01", "tomb_I05",
            "tomb_R03", "transFormer_I01", "world_R05",
        )
        for track_id in warp_tracks:
            with self.subTest(track=track_id):
                resolved = catalog.resolve_track(track_id, strict_blocklist=True)
                self.assertEqual(resolved.base_track_id, track_id)
        for supported_moving_road in ("beach_R02",):
            with self.subTest(track=supported_moving_road):
                resolved = catalog.resolve_track(supported_moving_road, strict_blocklist=True)
                self.assertEqual(resolved.base_track_id, supported_moving_road)

    @unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
    def test_from_assets_attaches_dynamic_obstacle_and_rail_packs(self) -> None:
        m4_dir = WEBCLONE_DIR / "bench" / "gpu" / "m4"
        if str(m4_dir) not in sys.path:
            sys.path.insert(0, str(m4_dir))
        gve = importlib.import_module("gpu_vec_env")

        class FakeMeta:
            lap_target = 0

        class FakeGrid:
            @staticmethod
            def from_files(*_args, **_kwargs):
                return "grid"

        class CaptureEnv:
            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs

        class NativePack:
            is_empty = False

            def to_cuda_native_dict(self, *_args, **_kwargs):
                return {}

            def allocate_env_state(self, _envs):
                return object()

        class EmptyNativePack(NativePack):
            is_empty = True

        obstacle_tensors = {"obs_nodes": torch.ones((2, 4), dtype=torch.float32)}
        rail_tensors = {"rail_sections": torch.ones((3, 2), dtype=torch.int32)}
        pack = NativePack()
        resolved_pack = types.SimpleNamespace(
            native_bundle=pack,
            is_empty=False,
            has_rails=True,
            to_torch=lambda _device: {**obstacle_tensors, **rail_tensors},
        )
        assets = {"init": "init.bin", "meta": FakeMeta(), "tris": "tris.bin", "cells": "cells.bin"}
        with mock.patch.object(gve, "TrackMeta", FakeMeta), mock.patch.object(gve, "Scene", return_value="scene"), mock.patch.object(gve, "GpuRayGrid", FakeGrid):
            env = gve.GpuVecEnv.from_assets.__func__(
                CaptureEnv,
                assets,
                options=types.SimpleNamespace(laps=2),
                envs=2,
                device="cpu",
                obstacles_bundle=resolved_pack,
                rail_bundle=resolved_pack,
            )
            self.assertIs(env.obstacles_bundle, pack)
            self.assertIs(env.obstacle_bundle, pack)
            self.assertIs(env.rail_bundle, pack)
            self.assertIs(env.obstacle_tensors["obs_nodes"], obstacle_tensors["obs_nodes"])
            self.assertIs(env.rail_tensors["rail_sections"], rail_tensors["rail_sections"])

            static_env = gve.GpuVecEnv.from_assets.__func__(
                CaptureEnv,
                assets,
                options=types.SimpleNamespace(laps=2),
                envs=2,
                device="cpu",
                obstacles_bundle=types.SimpleNamespace(
                    native_bundle=EmptyNativePack(),
                    is_empty=True,
                    to_torch=lambda _device: (_ for _ in ()).throw(AssertionError("empty packs are not materialized")),
                ),
                obstacle_tensors={"empty": torch.empty((0,), dtype=torch.uint8)},
                rail_tensors={"empty": torch.empty((0,), dtype=torch.uint8)},
            )
            with self.assertRaisesRegex(ValueError, "lack the CUDA-native pack interface"):
                gve.GpuVecEnv.from_assets.__func__(
                    CaptureEnv,
                    assets,
                    options=types.SimpleNamespace(laps=2),
                    envs=2,
                    device="cpu",
                    obstacles_bundle=types.SimpleNamespace(is_empty=False),
                )
        self.assertFalse(hasattr(static_env, "obstacles_bundle"))
        self.assertFalse(hasattr(static_env, "obstacle_tensors"))
        self.assertFalse(hasattr(static_env, "rail_tensors"))

    def test_snapshot_pool_captures_dynamic_obstacle_and_rail_state(self) -> None:
        vec_env = MockCpuVecEnv(envs=2)
        vec_env.rail_runtime_state = torch.tensor([[2, 3], [4, 5]], dtype=torch.int32)

        class NativeState:
            def __init__(self):
                self.values = torch.tensor([[7.0, 8.0], [9.0, 10.0]])

            def dynamic_state_tensors(self):
                return {"obs_phase": self.values}

        native = NativeState()
        snapshots = SnapshotPool(vec_env, capacity=2, native_engine=native)
        snapshots.save(1, env_idx=0)
        vec_env.rail_runtime_state[0].fill_(-1)
        native.values[0].fill_(-1)
        snapshots.restore(1, [0])
        self.assertEqual(vec_env.rail_runtime_state[0].tolist(), [2, 3])
        self.assertEqual(native.values[0].tolist(), [7.0, 8.0])

    def test_snapshot_pool_captures_warp_runtime_uint8_exactly(self) -> None:
        vec_env = MockCpuVecEnv(envs=2)

        class WarpNative:
            def __init__(self):
                self.state = torch.arange(176, dtype=torch.uint8).reshape(2, 88)

            def dynamic_state_tensors(self):
                return {"obs_warp_states": self.state}

        native = WarpNative()
        pool = SnapshotPool(vec_env, capacity=2, native_engine=native)
        expected = native.state[0].clone()
        pool.save(0, env_idx=0)
        native.state[0].zero_()
        pool.restore(0, [0])
        self.assertTrue(torch.equal(native.state[0], expected))
        self.assertEqual(float(torch.max(torch.abs(native.state[0].float() - expected.float()))), 0.0)

    def test_snapshot_pool_restores_moving_road_geometry_history_and_clock_bit_exactly(self) -> None:
        vec_env = MockCpuVecEnv(envs=2)

        class MovingRoadNative:
            def __init__(self):
                self.triangles = torch.arange(2 * 192, dtype=torch.uint8).reshape(2, 192)
                self.history = torch.arange(2 * 208, dtype=torch.uint8).reshape(2, 208)
                self.clock = torch.tensor([160.0, 176.0], dtype=torch.float64)

            def dynamic_state_tensors(self):
                return {
                    "obs_moving_road_tris": self.triangles,
                    "obs_moving_road_bind_states": self.history,
                    "obs_moving_road_last_update_ms": self.clock,
                }

        native = MovingRoadNative()
        pool = SnapshotPool(vec_env, capacity=2, native_engine=native)
        expected = (native.triangles[0].clone(), native.history[0].clone(), native.clock[0].clone())
        pool.save(0, env_idx=0)
        native.triangles[0].zero_()
        native.history[0].zero_()
        native.clock[0] = 0.0
        pool.restore(0, [0])
        actual = (native.triangles[0], native.history[0], native.clock[0])
        for restored, saved in zip(actual, expected):
            torch.testing.assert_close(restored, saved, rtol=0.0, atol=0.0)
            self.assertEqual(float(torch.max(torch.abs(restored.to(torch.float64) - saved.to(torch.float64)))), 0.0)

    def test_obstacles_pack_dynamic_bridge_and_seed_inference(self) -> None:
        t_obs = resolve_track("brodi_R02", strict_blocklist=False, webclone=WEBCLONE_DIR)
        fake_mod = types.ModuleType("obstacles_pack")
        fake_mod.pack_track_obstacles = lambda track_id, **_kw: {  # type: ignore[attr-defined]
            "supported": True,
            "num_obstacles": 4,
            "obs_transforms": np.ones((4, 12), dtype=np.float32),
            "obs_kinds": np.array([1, 1, 2, 3], dtype=np.int32),
        }
        with mock.patch.dict(sys.modules, {"bench.gpu.cuda_native.obstacles_pack": fake_mod}):
            bundle = pack_track_obstacles(t_obs, webclone=WEBCLONE_DIR)
        self.assertTrue(bundle.available)
        self.assertTrue(bundle.supported)
        self.assertTrue(bundle.has_obstacles)
        tensors = bundle.to_torch("cpu")
        self.assertEqual(tuple(tensors["obs_transforms"].shape), (4, 12))
        self.assertEqual(tensors["obs_kinds"].dtype, torch.int32)

        synthetic_profiles = {
            "1587": {"itemId": 1587, "systemKey": "test_kart", "engineGrade": 7,
                     "body": {}, "visual": {}, "box": {}, "clipMs": {}}
        }
        profile_ctx = (
            mock.patch.object(TrackKartCatalog, "_load_kart_profiles", return_value=synthetic_profiles)
            if not _HAS_KART_PROFILES
            else mock.patch.dict(os.environ, {}, clear=False)
        )
        with tempfile.TemporaryDirectory() as td, profile_ctx:
            seed_p = Path(td) / "clean_seed_8ms.json"
            wk = np.zeros((24, 7), dtype=np.int32)
            wk[:, 0] = 1
            base_res = resolve_track_and_kart("china_R01", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
            export_8ms_fingering_json(seed_p, wk, resolved=base_res, race_ms=192)
            inferred_res = resolve_track_and_kart(seed_json=seed_p, webclone=WEBCLONE_DIR)
            self.assertEqual(inferred_res.track.track_id, "china_R01")
            self.assertEqual(inferred_res.kart.kart_id, 1587)
            self.assertEqual(inferred_res.track.laps, 2)
            self.assertEqual(inferred_res.tick_ms, 8)
            self.assertEqual(inferred_res.physics_version, 2)
            doc = json.loads(seed_p.read_text(encoding="utf-8"))
            self.assertEqual(doc.pop("physicsVersion"), 2)
            seed_p.write_text(json.dumps(doc), encoding="utf-8")
            legacy = resolve_track_and_kart(seed_json=seed_p, webclone=WEBCLONE_DIR)
            self.assertEqual(legacy.physics_version, 1)
            saved = export_8ms_fingering_json(Path(td) / "saved.json", wk, resolved=legacy)
            self.assertEqual(load_seed_want_keys(saved)[1]["physicsVersion"], 1)
            for invalid in (0, 3, True, "2", None):
                doc["physicsVersion"] = invalid
                seed_p.write_text(json.dumps(doc), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "physicsVersion"):
                    load_seed_want_keys(seed_p)
                with self.assertRaisesRegex(ValueError, "physicsVersion"):
                    resolve_track_and_kart(seed_json=seed_p, webclone=WEBCLONE_DIR)


class TestLosslessCodecGuardsAndEngine(unittest.TestCase):
    def test_lossless_repeat_down_codec_and_strict_rejections(self) -> None:
        wk = np.zeros((32, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[3, 0] = 2          # 0ms UP_RETAP
        wk[6:22, 2:5] = 1     # L+R+Shift dual hold
        wk[8, 2] = 2          # Left #313 repeat_down
        wk[11, 3] = 2         # Right #313 repeat_down
        wk[14, 2:4] = 2       # Both repeat_down (Right then Left)
        wk[17:20, 5:7] = 1
        wk[18, 5:7] = 2       # Retap while held
        wk[24, 5:7] = 3       # 0ms tap+release
        edges, _, taps = want_keys_to_edges(wk)
        self.assertGreaterEqual(taps, 2)
        ticks = [{"t": i, "edges": e} for i, e in enumerate(edges)]
        roundtrip = edges_to_want_keys(ticks, strict=True)
        np.testing.assert_array_equal(roundtrip, wk)

        # Reject steering release+down retap in 1 tick under strict=True
        bad_retap = [
            {"edges": [{"action": 0, "down": True}, {"action": 4, "down": True}]},
            {"edges": [{"action": 0, "down": False}, {"action": 0, "down": True}]},
        ]
        with self.assertRaisesRegex(ValueError, "tick 1.*not losslessly"):
            edges_to_want_keys(bad_retap, strict=True)

        # Reject unsupported action IDs
        with self.assertRaisesRegex(ValueError, "tick 0.*not supported"):
            edges_to_want_keys([{"edges": [{"action": 11, "down": True}]}], strict=True)

    def test_repeat_down_anti_drift_break_latch_8ms_and_16ms(self) -> None:
        # Slot 0: drifting, only Left held (L=1, R=0, Shift=1), wants Right repeat_down (-1) -> enters (1, 1, 1) without releasing L!
        # Slot 1: drifting, both held (L=1, R=1, Shift=1), wants Left repeat_down (+1) -> emits (2, 1, 1) on sub0, (1, 1, 1) on sub1!
        prev_held = torch.tensor(
            [
                [1, 0, 1, 0, 1, 0, 0],
                [1, 0, 1, 1, 1, 0, 0],
            ],
            dtype=torch.int32,
        )
        wk_in = torch.tensor([[1, 0, 0, 1, 1, 0, 0], [1, 0, 1, 1, 1, 0, 0]], dtype=torch.int32)
        drifting = torch.tensor([True, True])
        rdir = torch.tensor([-1, 1], dtype=torch.int32)

        sub0 = apply_repeat_down_latch(wk_in, prev_held, drifting, rdown_dir=rdir, sub_tick_index=0)
        self.assertEqual(sub0[0, 2:5].tolist(), [1, 1, 1])
        self.assertEqual(sub0[1, 2:5].tolist(), [2, 1, 1])

        sub1 = apply_repeat_down_latch(wk_in, sub0.clamp(0, 1), drifting, rdown_dir=rdir, sub_tick_index=1, rdown_sustained_2x8ms=False)
        self.assertEqual(sub1[1, 2:5].tolist(), [1, 1, 1])

    def test_grounded_4w_gate_and_airborne_boost_counter(self) -> None:
        wk = np.zeros((6, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[1, 0] = 2  # airborne SBoost with b50 > 0 -> +1
        wk[3, 5] = 1  # airborne Nitro 0->1 -> +1
        wk[4, 6] = 3  # grounded Exceed -> 0
        g4 = np.array([True, False, True, False, True, True], dtype=np.bool_)
        b50 = np.array([0.0, 1.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
        self.assertEqual(compute_airborne_boost_starts_np(wk, g4, b50), 2)
        self.assertEqual(
            int(compute_airborne_boost_starts_torch(torch.as_tensor(wk), torch.as_tensor(g4), torch.as_tensor(b50)).item()),
            2,
        )

        # Gate clamps airborne starts while leaving grounded & M_SEED_HINT-exempted rows intact
        wk_b = torch.tensor(
            [
                [2, 0, 0, 0, 0, 3, 3],  # airborne, exempt -> untouched [2, 3, 3]
                [2, 0, 0, 0, 0, 2, 3],  # airborne, held=0 -> clamped [1, 0, 0]
                [2, 0, 0, 0, 0, 2, 2],  # airborne, held=1 -> clamped [1, 1, 1]
                [2, 0, 0, 0, 0, 3, 3],  # grounded, held=0 -> fires [2, 3, 3]
            ],
            dtype=torch.int32,
        )
        prev_h = torch.zeros((4, 7), dtype=torch.int32)
        prev_h[:, 0] = 1
        prev_h[2, 5:7] = 1
        gated = apply_grounded_4w_gate(
            wk_b,
            torch.tensor([False, False, False, True]),
            prev_held_7=prev_h,
            b50_pre=torch.ones((4,)),
            exempt_mask=torch.tensor([True, False, False, False]),
        )
        self.assertEqual([int(gated[0, 0]), int(gated[0, 5]), int(gated[0, 6])], [2, 3, 3])
        self.assertEqual([int(gated[1, 0]), int(gated[1, 5]), int(gated[1, 6])], [1, 0, 0])
        self.assertEqual([int(gated[2, 0]), int(gated[2, 5]), int(gated[2, 6])], [1, 1, 1])
        self.assertEqual([int(gated[3, 0]), int(gated[3, 5]), int(gated[3, 6])], [2, 3, 3])

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_snapshot_pool_engine_stepping_and_triple_admission_gate(self) -> None:
        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        mock_env = MockCpuVecEnv(envs=4, finish_prog_m=40.0, tick_ms=8)
        engine = KartCudaEngine(resolved, EngineConfig(envs=4, backend="cpu", device="cpu", snapshot_capacity=8), vec_env=mock_env)

        wk_seq = np.zeros((16, 4, 7), dtype=np.uint8)
        wk_seq[:, :, 0] = 1
        engine.reset()
        engine.snapshots.save(0, env_idx=0)
        t1 = engine.rollout_batch_8ms(wk_seq[:10])
        prog_after_10 = t1.prog_m.clone()

        # Restore from slot 0 and re-run identical 10 ticks -> exact 0-ULP determinism
        engine.snapshots.restore(0)
        t2 = engine.rollout_batch_8ms(wk_seq[:10])
        self.assertTrue(torch.equal(prog_after_10, t2.prog_m))

        # Body yaw uses forward vector, not velocity vector
        fwd = torch.tensor([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], dtype=torch.float32)
        byaw = compute_body_yaw_rad(fwd)
        self.assertAlmostEqual(float(byaw[0].item()), math.pi / 2.0, places=5)
        self.assertAlmostEqual(float(byaw[1].item()), 0.0, places=5)

        # Profile trajectory & run Triple Admission Gate
        single_wk = sanitize_want_keys_sub(np.ones((120, 7), dtype=np.int32) * np.array([1, 0, 0, 0, 0, 0, 0], dtype=np.int32))
        prof = engine.profile_trajectory(single_wk, snapshot_stride=20, capture_snapshots=True)
        self.assertEqual(prof.done, "finished")
        self.assertEqual(prof.airborne_starts, 0)
        self.assertIn(0, prof.snap_tick_to_row)

        with tempfile.TemporaryDirectory() as td:
            out_p = export_8ms_fingering_json(
                Path(td) / "verified_clean_8ms.json",
                prof.wk,
                resolved=resolved,
                race_ms=prof.race_ms,
                airborne_starts=0,
            )
            loaded_wk, _ = load_seed_want_keys(out_p, strict=True)
            np.testing.assert_array_equal(loaded_wk, prof.wk)

            # 1) Airborne violation fails closed
            bad_air = verify_triple_admission_gate(out_p, airborne_starts=1, run_js=False)
            self.assertFalse(bad_air.passed)
            self.assertEqual(bad_air.stage, "airborne_gate")

            # 2) Pure-CPU fingering validation passes
            ok_no_js = verify_triple_admission_gate(out_p, run_js=False)
            self.assertTrue(ok_no_js.passed)
            self.assertTrue(ok_no_js.fingering_ok)

            # 3) Full JS 0-ULP mock pass
            def _mock_js_runner(cmd, **_kw):
                if "fingering.py" in " ".join(str(x) for x in cmd):
                    return subprocess.CompletedProcess(cmd, 0, "OK", "")
                payload = {
                    "done": "finished",
                    "raceMs": prof.race_ms,
                    "ticks": prof.ticks,
                    "rescues": 0,
                    "strayedAtTick": -1,
                    "maxPosErr": 0,
                }
                return subprocess.CompletedProcess(cmd, 0, json.dumps(payload) + "\n", "")

            ok_js = engine.verify_trajectory(out_p, runner=_mock_js_runner)
            self.assertTrue(ok_js.passed)
            self.assertTrue(ok_js.js_zero_ulp)
        engine.close()

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_triple_admission_gate_resolves_repo_relative_seed_before_child_checks(self) -> None:
        import gpu_engine.js_gate as js_gate_mod

        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        with tempfile.TemporaryDirectory(dir=WEBCLONE_DIR) as td:
            seed_path = export_8ms_fingering_json(
                Path(td) / "relative_seed.json",
                np.asarray([[1, 0, 0, 0, 0, 0, 0]], dtype=np.int32),
                resolved=resolved,
                race_ms=8,
            )
            relative_seed = seed_path.relative_to(WEBCLONE_DIR)
            observed = {}

            def _mock_official_check(candidate: Path, track: str, **_kwargs):
                observed["candidate"] = Path(candidate)
                observed["exists_during_check"] = Path(candidate).is_file()
                return {
                    "passed": True,
                    "stage": "ok",
                    "expected_ms": 8,
                    "ticks": 1,
                    "js_summary": {"done": "running", "raceMs": 8, "ticks": 1, "maxPosErr": 0},
                }

            with mock.patch.object(js_gate_mod, "run_official_js_zero_ulp_check", side_effect=_mock_official_check):
                result = verify_triple_admission_gate(
                    relative_seed,
                    track=resolved.track.track_id,
                    expect_finish=False,
                    run_js=True,
                )

        self.assertTrue(result.passed, result.reason)
        self.assertTrue(observed["candidate"].is_absolute())
        self.assertTrue(observed["exists_during_check"])

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_cpp_search_orchestrator_cross_module_abi_delegation(self) -> None:
        resolved = resolve_track_and_kart("china_R01", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        mock_env = MockCpuVecEnv(envs=4, finish_prog_m=40.0, tick_ms=8)
        calls: list[str] = []

        class _FakeCudaSearchOrchestrator:
            def __init__(self, vec_env, **_kw):
                self.envs = int(vec_env.envs)

            def alloc_snapshot_bank(self, capacity: int) -> torch.Tensor:
                calls.append(f"alloc:{capacity}")
                return torch.zeros((capacity, 32), dtype=torch.int32)

            def capture_into_bank(self, bank: torch.Tensor, env_indices=None, bank_indices=None) -> torch.Tensor:
                calls.append(f"capture:{len(env_indices)}")
                return bank

            def restore_snapshot(self, bank: torch.Tensor, src_indices=None, dst_indices=None) -> None:
                calls.append(f"restore:{len(src_indices)}")

            def rollout_want_keys_batch(self, wk_seq: torch.Tensor, **_kw) -> dict[str, Any]:
                calls.append(f"rollout_wk:{tuple(wk_seq.shape)}")
                B = self.envs
                return {
                    "done_outcome": torch.tensor([1, 0, 0, 0], dtype=torch.int32),
                    "finish_tick": torch.tensor([20, -1, -1, -1], dtype=torch.int32),
                    "race_ms": torch.tensor([160.0, 0.0, 0.0, 0.0], dtype=torch.float32),
                    "prog_m": torch.tensor([40.5, 32.0, 31.0, 30.0], dtype=torch.float32),
                    "speed_kmh": torch.full((B,), 265.0, dtype=torch.float32),
                    "wall_hits": torch.zeros((B,), dtype=torch.int32),
                    "heavy_slams": torch.zeros((B,), dtype=torch.int32),
                    "max_wall_drop_kmh": torch.zeros((B,), dtype=torch.float32),
                    "total_rescues": torch.zeros((B,), dtype=torch.int32),
                    "airborne_starts": torch.zeros((B,), dtype=torch.int32),
                    "ps2_ticks": torch.full((B,), 6, dtype=torch.int32),
                    "rdown_ticks": torch.full((B,), 4, dtype=torch.int32),
                }

            def rollout_macro_batch(self, macro_cfg: torch.Tensor, segment_ticks: int, **_kw) -> dict[str, Any]:
                self.assert_cfg(macro_cfg)
                calls.append(f"rollout_macro:{tuple(macro_cfg.shape)}:{segment_ticks}")
                B = self.envs
                return {
                    "done_outcome": torch.zeros((B,), dtype=torch.int32),
                    "finish_tick": torch.full((B,), -1, dtype=torch.int32),
                    "race_ms": torch.zeros((B,), dtype=torch.float32),
                    "prog_m": torch.full((B,), 25.0, dtype=torch.float32),
                    "speed_kmh": torch.full((B,), 250.0, dtype=torch.float32),
                    "wall_hits": torch.zeros((B,), dtype=torch.int32),
                    "heavy_slams": torch.zeros((B,), dtype=torch.int32),
                    "max_wall_drop_kmh": torch.zeros((B,), dtype=torch.float32),
                    "total_rescues": torch.zeros((B,), dtype=torch.int32),
                    "airborne_starts": torch.zeros((B,), dtype=torch.int32),
                    "ps2_ticks": torch.zeros((B,), dtype=torch.int32),
                    "rdown_ticks": torch.zeros((B,), dtype=torch.int32),
                    "recorded_wk": torch.ones((segment_ticks, B, 7), dtype=torch.uint8),
                }

            @staticmethod
            def assert_cfg(cfg: torch.Tensor) -> None:
                assert cfg.shape[1] in (8, 10), f"Invalid macro_cfg dim: {cfg.shape}"

        fake_orch_mod = types.ModuleType("orchestrator")
        fake_orch_mod.CudaSearchOrchestrator = _FakeCudaSearchOrchestrator  # type: ignore[attr-defined]
        with mock.patch.dict(sys.modules, {"bench.gpu.cuda_native.orchestrator": fake_orch_mod}):
            eng = KartCudaEngine(
                resolved,
                EngineConfig(envs=4, backend="cpu", device="cpu", snapshot_capacity=4, use_cpp_orchestrator=True),
                vec_env=mock_env,
            )
            eng.snapshots.save(0, env_idx=0)
            eng.snapshots.restore(0)
            t_wk = eng.rollout_batch_8ms(np.ones((20, 4, 7), dtype=np.uint8))
            self.assertTrue(bool(t_wk.finished[0].item()))
            self.assertEqual(int(t_wk.race_ms[0].item()), 160)
            t_mc = eng.rollout_macro_batch_8ms(torch.zeros((4, 10), dtype=torch.float32), 20)
            self.assertIsNotNone(t_mc.recorded_wk)
            self.assertEqual(tuple(t_mc.recorded_wk.shape), (20, 4, 7))
            eng.close()
        self.assertTrue(any(c.startswith("alloc:") for c in calls))
        self.assertTrue(any(c.startswith("capture:") for c in calls))
        self.assertTrue(any(c.startswith("restore:") for c in calls))
        self.assertTrue(any(c.startswith("rollout_wk:") for c in calls))
        self.assertTrue(any(c.startswith("rollout_macro:") for c in calls))

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_orchestrator_attach_failure_is_reported_and_strict_mode_raises(self) -> None:
        resolved = resolve_track_and_kart("china_R01", 1587, webclone=WEBCLONE_DIR)
        vec_env = MockCpuVecEnv(envs=2)

        class BrokenOrchestrator:
            def __init__(self, *_args, **_kwargs):
                raise RuntimeError("native initialization failure")

        fake_module = types.ModuleType("orchestrator")
        fake_module.CudaSearchOrchestrator = BrokenOrchestrator  # type: ignore[attr-defined]
        with mock.patch.dict(sys.modules, {"bench.gpu.cuda_native.orchestrator": fake_module}):
            with self.assertWarnsRegex(RuntimeWarning, "native initialization failure"):
                engine = KartCudaEngine(
                    resolved,
                    EngineConfig(envs=2, backend="cpu", device="cpu", use_cpp_orchestrator=True),
                    vec_env=vec_env,
                )
            self.assertIn("native initialization failure", engine.orchestrator_attach_error or "")
            engine.close()
            with self.assertWarnsRegex(RuntimeWarning, "native initialization failure"):
                with self.assertRaisesRegex(RuntimeError, "native initialization failure"):
                    KartCudaEngine(
                        resolved,
                        EngineConfig(envs=2, backend="cpu", device="cpu", use_cpp_orchestrator=True),
                        vec_env=MockCpuVecEnv(envs=2),
                        strict_native=True,
                    )

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_subtick_eff_ms_preservation_and_strict_gt_heavy_slams(self) -> None:
        resolved = resolve_track_and_kart("china_R01", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        mock_env = MockCpuVecEnv(envs=4, finish_prog_m=200.0, tick_ms=8)
        eng = KartCudaEngine(
            resolved,
            EngineConfig(envs=4, backend="cpu", device="cpu", heavy_wall_slam_kmh=25.0, use_cpp_orchestrator=False),
            vec_env=mock_env,
        )
        accum = {
            "done_outcome": torch.tensor([1, 1, 0, 0], dtype=torch.int32),
            "finish_tick": torch.tensor([100, 100, -1, -1], dtype=torch.int32),
            "race_ms": torch.tensor([800, 800, 0, 0], dtype=torch.int32),
            "eff_ms": torch.tensor([799.35, 799.85, 0.0, 0.0], dtype=torch.float32),
            "prog_m": torch.tensor([201.0, 200.2, 150.0, 140.0], dtype=torch.float32),
            "speed_kmh": torch.full((4,), 240.0, dtype=torch.float32),
            "wall_hits": torch.tensor([1, 1, 0, 0], dtype=torch.int32),
            # Exact boundary 25.0 km/h MUST NOT count as heavy slam (strict >); 25.05 MUST count!
            "max_wall_drop_kmh": torch.tensor([25.0, 25.05, 0.0, 0.0], dtype=torch.float32),
            "total_rescues": torch.zeros((4,), dtype=torch.int32),
            "airborne_starts": torch.zeros((4,), dtype=torch.int32),
        }
        telem = eng.read_live_telemetry(accum=accum)
        self.assertAlmostEqual(float(telem.effective_ms[0].item()), 799.35, places=3)
        self.assertAlmostEqual(float(telem.effective_ms[1].item()), 799.85, places=3)
        self.assertLess(float(telem.effective_ms[0].item()), float(telem.effective_ms[1].item()))
        self.assertEqual(telem.heavy_slams.tolist(), [0, 1, 0, 0])
        eng.close()

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_profile_trajectory_computes_subtick_eff_ms_matching_orchestrator(self) -> None:
        resolved = resolve_track_and_kart("china_R01", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        # Pick finish_prog_m so the final tick overshoots the line mid-tick
        mock_env = MockCpuVecEnv(envs=2, finish_prog_m=23.5, tick_ms=8)
        eng = KartCudaEngine(
            resolved,
            EngineConfig(envs=2, backend="cpu", device="cpu", use_cpp_orchestrator=False),
            vec_env=mock_env,
        )
        wk = np.zeros((120, 7), dtype=np.int32)
        wk[:, 0] = 1
        prof = eng.profile_trajectory(wk, capture_snapshots=False)
        self.assertEqual(prof.done, "finished")
        self.assertGreaterEqual(prof.ticks, 2)
        cur_p = np.float32(prof.prog_m[-1])
        prev_p = np.float32(prof.prog_m[-2])
        fin_p = np.float32(eng.finish_line_prog_m)
        dp = np.float32(max(np.float32(1e-6), np.float32(cur_p - prev_p)))
        over = np.float32(max(np.float32(0.0), np.float32(cur_p - fin_p)))
        frac = np.float32(min(np.float32(1.0), np.float32(over / dp)))
        expected_eff = float(np.float32(np.float32(prof.race_ms) - np.float32(np.float32(8) * frac)))
        self.assertGreater(over, 0.0)
        self.assertLess(prof.effective_ms, float(prof.race_ms))
        self.assertEqual(prof.effective_ms, expected_eff)
        eng.close()

    def test_ensure_webclone_sys_path_accepts_str_path_and_none(self) -> None:
        from gpu_engine.track_kart import ensure_webclone_sys_path

        expected = WEBCLONE_DIR.resolve()
        self.assertEqual(ensure_webclone_sys_path(str(WEBCLONE_DIR)), expected)
        self.assertEqual(ensure_webclone_sys_path(WEBCLONE_DIR), expected)
        self.assertEqual(ensure_webclone_sys_path(None), expected)

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_snapshot_pool_rejects_negative_and_out_of_range_indices(self) -> None:
        vec_env = MockCpuVecEnv(envs=2, finish_prog_m=100.0, tick_ms=8)
        engine = KartCudaEngine(
            resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR),
            EngineConfig(envs=2, backend="cpu", device="cpu"), vec_env=vec_env,
        )
        pool = engine.snapshots
        for slot in (-1, pool.capacity):
            with self.subTest(slot=slot, operation="save"), self.assertRaises((IndexError, ValueError)):
                pool.save(slot, env_idx=0)
            with self.subTest(slot=slot, operation="restore"), self.assertRaises((IndexError, ValueError)):
                pool.restore(slot)

    def test_grounded_boost_sanitizer_respects_initial_held_state(self) -> None:
        wk = np.zeros((3, 7), dtype=np.int32)
        wk[:, 0] = 1
        wk[:, 5] = 0
        grounded = np.array([False, True, True], dtype=bool)
        init_held = np.zeros(7, dtype=np.int32)
        init_held[5] = 1
        from gpu_engine.search import sanitize_open_loop_grounded_boosts
        cleaned = sanitize_open_loop_grounded_boosts(wk, grounded, init_held=init_held)
        self.assertEqual(cleaned[0, 5], 1)
        self.assertEqual(compute_airborne_boost_starts_np(cleaned, grounded, init_held=init_held), 0)

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_admission_gate_allows_light_rub_and_blocks_excess_drop(self) -> None:
        from gpu_engine.engine import verify_triple_admission_gate
        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        wk = np.zeros((10, 7), dtype=np.int32)
        wk[:, 0] = 1
        doc = {"format": "kart-ai-live-trajectory-v1", "source": "self_generated",
               "timing": {"tickMs": 8, "repeat": 1},
               "race": {"trackId": resolved.track.track_id, "raceMs": 80, "laps": 2, "kart": {"itemId": 1587}},
               "v22_audit": {"airborne_starts": 0, "wall_ticks": 4, "rescues": 0, "heavy_slams": 0,
                             "max_wall_drop_kmh": 0.9},
               "ticks": [{"tick": i, "timeMs": i * 8, "edges": []} for i in range(10)]}
        path = WEBCLONE_DIR / "gpu_engine" / "tests" / "generated_rub.json"
        payload = [json.dumps(doc)]
        with mock.patch.object(Path, "is_file", return_value=True), \
             mock.patch.object(Path, "read_text", side_effect=lambda *_a, **_k: payload[0]), \
             mock.patch("fingering.standard_problems", return_value=[]):
            light = verify_triple_admission_gate(path, run_js=False)
            self.assertTrue(light.passed, light.reason)
            doc["v22_audit"]["max_wall_drop_kmh"] = 6.5
            payload[0] = json.dumps(doc)
            steep = verify_triple_admission_gate(path, run_js=False)
            self.assertFalse(steep.passed)
            self.assertEqual(steep.stage, "wall_drop_gate")

    @unittest.skipUnless(_HAS_KART_PROFILES, _SKIP_NO_KART_PROFILES)
    def test_gpu_engine_core_runs_without_experimental_rl_modules(self) -> None:
        """Verify standalone gpu_engine + js_gate never require experimental rl trainer modules."""
        import importlib
        import gpu_engine.js_gate as js_gate_mod

        blocked_rl = {
            "training_gate": None,
            "train_macro_ppo": None,
            "train_rejoin_policy": None,
            "v22_macro_transformer": None,
            "v23_conservative_value": None,
            "build_min_curv_raceline": None,
            "v18_chunk_policy": None,
        }
        resolved = resolve_track_and_kart("forest_R02", 1587, laps=2, tick_ms=8, webclone=WEBCLONE_DIR)
        with tempfile.TemporaryDirectory() as td:
            seed_path = export_8ms_fingering_json(
                Path(td) / "standalone_seed.json",
                np.asarray([[1, 0, 0, 0, 0, 0, 0]], dtype=np.int32),
                resolved=resolved,
                race_ms=8,
            )

            def _mock_js_runner(cmd, **_kw):
                joined = " ".join(str(x) for x in cmd)
                if "fingering.py" in joined:
                    return subprocess.CompletedProcess(cmd, 0, "OK", "")
                self.assertIn("gpu_engine.js_gate", joined)
                payload = {"done": "running", "raceMs": 8, "ticks": 1, "rescues": 0, "strayedAtTick": -1, "maxPosErr": 0}
                return subprocess.CompletedProcess(cmd, 0, json.dumps(payload) + "\n", "")

            with mock.patch.dict(sys.modules, blocked_rl):
                res = verify_triple_admission_gate(
                    seed_path,
                    track=resolved.track.track_id,
                    expect_finish=False,
                    run_js=True,
                    runner=_mock_js_runner,
                )
                self.assertTrue(res.passed, res.reason)
                self.assertTrue(res.js_zero_ulp)
                from gpu_engine.search import load_v22_rl_policy

                with self.assertRaisesRegex(RuntimeError, "Optional RL policy loader"):
                    load_v22_rl_policy(Path(td) / "dummy.pt")
        self.assertTrue(callable(js_gate_mod.run_official_js_zero_ulp_check))


if __name__ == "__main__":
    unittest.main()
