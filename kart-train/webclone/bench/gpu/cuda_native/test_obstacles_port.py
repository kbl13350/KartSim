"""Pure-CPU verification suite for dynamic obstacles, crushers, pads, 3D rails & triggers.

Validates:
  1. Static header & ABI contracts (`obstacles_abi.h` & `obstacles.cuh` `#pragma once`,
     acyclic includes, explicit IEEE-754 `__fadd_rn/__fsub_rn/__fmul_rn/__fdiv_rn/__fsqrt_rn`,
     zero FMA contraction, dual `__host__ __device__`, POD byte-offset alignment parity,
     Scheme-A purity, and documented 3-line megakernel hooks).
  2. Real repo track packing across ALL 299 trainable maps (including all 109 previously
     isolated `gpu-live-blocklist.json` dynamic-obstacle/rail tracks) + unsupported non-trainable
     track diagnostics + pure-Python `KNS1` v2 `.kns` binary parsing + PyTorch CPU tensor export.
  3. Strict `0-ULP` IEEE-754 bit-for-bit parity against live upstream JS `KartSim`
     (`buildObstacleManager` + `ObstacleSurface` ray/OBB/snapshot `Digest` oracle + V8 `Math.sin/cos`)
     at both `dt = 16ms` and `dt = 8ms`, including `<333ms` distance throttling and mid-race rescue.
  4. Kart-vs-obstacle collision response (`drivenIntoSurface`, `1.618f` relative recoil,
     high rebound, `press100` hard-stop, `press` directional crusher, `0.4s` stuck reset,
     suppression countdown), boost/jump/pull pad consumers (`BS/JM/DJ/BH/MZ/bcharge`),
     3D rail spline state machine (`0 -> 1 -> 2 -> 3 -> 6 -> 0`), and dynamic `TrackEvent`
     scale/gravity triggers with 3000ms `EventCollisionLatch`.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

os.environ["CUDA_VISIBLE_DEVICES"] = ""

CUDA_NATIVE_DIR = Path(__file__).resolve().parent
if str(CUDA_NATIVE_DIR) not in sys.path:
    sys.path.insert(0, str(CUDA_NATIVE_DIR))

import numpy as np
import obstacles_pack as op

BENCH_DIR = CUDA_NATIVE_DIR.parent.parent
_OFFICIAL_TRACK_INVENTORY: list[dict[str, object]] | None = None


def _official_playable_track_inventory() -> list[dict[str, object]]:
    """Read the official mirror inventory through its existing track-info producer."""
    global _OFFICIAL_TRACK_INVENTORY
    if _OFFICIAL_TRACK_INVENTORY is not None:
        return _OFFICIAL_TRACK_INVENTORY
    client_dir, site_dir = op.resolve_client_and_site_dirs()
    if (
        client_dir is None
        or site_dir is None
        or not (site_dir / "p3553").is_dir()
        or not (client_dir / "node_modules" / "esbuild" / "package.json").is_file()
    ):
        raise unittest.SkipTest(
            "缺少游戏资源包（site/p3553）或 esbuild；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
        )
    webclone = Path(op.WEBCLONE_DIR)
    build_script = webclone / "bench" / "build-research.mjs"
    inventory_script = webclone / "bench" / "track-info.ts"
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest("Node.js is required to read the official p3553 inventory")
    env = os.environ.copy()
    env["KART_RESOURCE_ROOT"] = str(webclone.parent)
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundled = root / "track-info.mjs"
            inventory = root / "playable-tracks.json"
            try:
                subprocess.run([node, str(build_script), str(client_dir), str(inventory_script), str(bundled)],
                               cwd=str(client_dir), env=env, check=True, capture_output=True, text=True)
                subprocess.run([node, str(bundled), "--list", str(inventory)],
                               cwd=str(client_dir), env=env, check=True, capture_output=True, text=True)
            except subprocess.CalledProcessError as exc:
                if "EPERM" in f"{exc.stdout or ''}{exc.stderr or ''}":
                    raise unittest.SkipTest("sandbox blocks the official inventory compiler process") from exc
                raise
            _OFFICIAL_TRACK_INVENTORY = json.loads(inventory.read_text("utf-8"))
            return _OFFICIAL_TRACK_INVENTORY
    except PermissionError as exc:
        raise unittest.SkipTest(f"system temp directory is not writable: {exc}") from exc


def _extract_cpp_function(source: str, signature: str) -> str:
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 1
    for pos in range(opening + 1, len(source)):
        if source[pos] == "{": depth += 1
        elif source[pos] == "}":
            depth -= 1
            if depth == 0: return source[opening + 1:pos]
    raise AssertionError(f"unclosed C++ function {signature}")


class TestObstaclesAbiAndStaticContracts(unittest.TestCase):
    def test_abi_and_cuh_headers_exist_and_are_self_contained(self) -> None:
        self.assertTrue(op.ABI_HEADER_PATH.is_file())
        self.assertTrue(op.CUH_HEADER_PATH.is_file())
        abi_src = op.ABI_HEADER_PATH.read_text("utf-8")
        cuh_src = op.CUH_HEADER_PATH.read_text("utf-8")

        self.assertIn("#pragma once", abi_src)
        self.assertIn("#pragma once", cuh_src)

        abi_includes = re.findall(r'^\s*#include\s+[<"]([^>"]+)[>"]', abi_src, flags=re.MULTILINE)
        cuh_includes = re.findall(r'^\s*#include\s+[<"]([^>"]+)[>"]', cuh_src, flags=re.MULTILINE)
        self.assertEqual(set(abi_includes), {"cstddef", "cstdint"})
        self.assertIn("obstacles_abi.h", cuh_includes)
        for inc in cuh_includes:
            self.assertIn(inc, {"obstacles_abi.h", "cmath", "cstdint", "cstring", "limits"})

    def test_ieee754_intrinsics_no_fma_and_dual_host_device(self) -> None:
        cuh_src = op.CUH_HEADER_PATH.read_text("utf-8")
        for intr in (
            "__fadd_rn",
            "__fsub_rn",
            "__fmul_rn",
            "__fdiv_rn",
            "__fsqrt_rn",
            "__dadd_rn",
            "__dsub_rn",
            "__dmul_rn",
            "__ddiv_rn",
            "__dsqrt_rn",
            "__double2float_rn",
        ):
            self.assertIn(intr, cuh_src, f"Missing IEEE-754 intrinsic {intr}")

        self.assertIn("FP_CONTRACT OFF", cuh_src)
        self.assertIn("__host__ __device__", cuh_src)

        # Strip comments and verify zero FMA intrinsics exist in executable code
        code_only = re.sub(r"/\*.*?\*/", "", cuh_src, flags=re.DOTALL)
        code_only = re.sub(r"//[^\n]*", "", code_only)
        for forbidden_fma in ("__fmaf_rn", "__fma_rn", "std::fma", "fmaf("):
            self.assertNotIn(forbidden_fma, code_only)

        # Verify documented 3-line hooks + reset hook are present
        for hook in (
            "obs_hook_ray_query_idx_f32",
            "obs_hook_ray_override_f32",
            "obs_hook_substep_collide",
            "obs_hook_tick_advance_f32",
            "obs_hook_env_reset",
        ):
            self.assertIn(hook, code_only)

    def test_scheme_a_purity_across_all_new_files(self) -> None:
        forbidden_tokens = ("oMYSTICo", "_top6_dataset", "ksv-ref-", "\u6837\u672c/")
        for path in (
            op.ABI_HEADER_PATH,
            op.CUH_HEADER_PATH,
            Path(op.__file__),
        ):
            txt = path.read_text("utf-8")
            for tok in forbidden_tokens:
                self.assertNotIn(tok, txt, f"Forbidden token {tok!r} in {path.name}")

    def test_all_pod_struct_sizes_alignments_and_byte_offsets_match(self) -> None:
        report = op.verify_abi_header_alignment()
        self.assertEqual(op.KART_OBSTACLES_ABI_VERSION, 2)
        self.assertIn("KART_OBSTACLES_ABI_VERSION = 2u", op.ABI_HEADER_PATH.read_text("utf-8"))
        self.assertEqual(len(report), len(op.ABI_STRUCT_DTYPES))
        for sname, meta in report.items():
            dt, expected_sz = op.ABI_STRUCT_DTYPES[sname]
            self.assertEqual(meta["sizeof"], expected_sz)
            self.assertEqual(meta["alignof"], 8)
            self.assertEqual(dt.itemsize, expected_sz)
            if sname not in ("KartWarpConfig", "KartWarpSectionTarget", "KartWarpRuntimeState", "MovingRoadGroupABI"):
                self.assertEqual(dt.alignment, 8)
        self.assertEqual(report["MovingRoadTriangleABI"]["fields"], {
            "local_a": (0, 24), "local_b": (24, 24), "local_c": (48, 24),
            "auxiliary": (72, 24), "node_idx": (96, 4), "surface_code": (100, 4),
            "rail_id": (104, 4), "pad_consumer_idx": (108, 4),
            "road_factor": (112, 4), "reserved0": (116, 4),
            "local_bounds_min": (120, 12), "local_bounds_max": (132, 12),
        })
        self.assertEqual(report["MovingRoadGroupABI"]["fields"], {
            "node_start": (0, 4), "node_count": (4, 4),
            "triangle_start": (8, 4), "triangle_count": (12, 4),
        })
        self.assertEqual(report["MovingRoadRuntimeStateABI"]["fields"], {
            "normal": (0, 24), "motion": (24, 24), "prev_center": (48, 24),
            "bounds_min": (72, 12), "bounds_max": (84, 12),
            "has_prev_center": (96, 4), "reserved0": (100, 4),
        })

    def test_real_playable_hazard_lineage_inventory(self) -> None:
        rows = _official_playable_track_inventory()
        playable = [row for row in rows if row.get("gameType") in ("item", "speed")]
        cache = op._cache_root() / "tracks_v1"
        kinds = ("waterMine", "banana", "mine", "mineHidden")
        counts = {kind: 0 for kind in kinds}
        for row in playable:
            source = cache / f"{row['track']}.json"
            if not source.is_file():
                self.skipTest("cached original track-scene extracts are unavailable")
            raw = json.loads(source.read_text("utf-8"))
            reasons = set(raw.get("unsupportedReasons", ()))
            hazards = raw.get("hazards", [])
            for kind in kinds:
                counts[kind] += int(
                    any(hazard.get("kind") == kind for hazard in hazards)
                    or f"runtime_object:{kind}" in reasons
                )
        self.assertEqual(counts, {"waterMine": 9, "banana": 6, "mine": 2, "mineHidden": 1})

    def test_cached_real_hazard_maps_pack_descriptors_and_carriers(self) -> None:
        cache = op._cache_root() / "tracks_v1"
        hazard_tracks = ("factory_I05", "factory_R01", "ice_I10", "tomb_I09", "gold_I06")
        if not all((cache / f"{name}.json").is_file() and
                   isinstance(json.loads((cache / f"{name}.json").read_text("utf-8")).get("hazards"), list)
                   for name in hazard_tracks):
            self.skipTest("hazard-enabled track extraction is unavailable in this sandbox")
        tracks = {name: op.pack_track_obstacles(name) for name in
                  hazard_tracks}
        self.assertGreater(tracks["factory_I05"].num_hazards, 0)
        self.assertTrue(np.any((tracks["factory_I05"].hazards["kind"] == op.KART_HAZARD_WATER_MINE) &
                               ((tracks["factory_I05"].hazards["flags"] & op.KART_HAZARD_CARRIED) != 0)))
        self.assertTrue(np.any((tracks["ice_I10"].hazards["kind"] == op.KART_HAZARD_BANANA) &
                               ((tracks["ice_I10"].hazards["flags"] & op.KART_HAZARD_ONLY_ITEM_GAME) != 0)))
        for bundle in tracks.values():
            self.assertTrue(np.all(bundle.hazards["radius"] > 0.0))
            self.assertTrue(np.all(bundle.hazards["cooldown_ms"] == op.ITEM_HAZARD_COOLDOWN_MS))

    def test_hazard_pack_abi_and_snapshot_payload(self) -> None:
        bundle = op.pack_raw_scene_dict({"trackId": "hazard_rules", "hazards": [
            {"id": 7, "kind": "waterMine", "carried": True, "clientPos": [1, 2, 3],
             "radius": 2, "effectMs": 2000, "escapeShieldMs": 2000, "cooldownMs": 3000,
             "nodes": [{"parent": -1, "prs": -1, "position": [1, 2, 3], "scale": [1, 1, 1],
                        "basis": [1, 0, 0, 0, 1, 0, 0, 0, 1]}]},
            {"id": 8, "kind": "banana", "carried": False, "clientPos": [4, 5, 6],
             "radius": 2, "effectMs": 2000},
        ]})
        self.assertTrue(bundle.supported)
        self.assertEqual(bundle.num_hazards, 2)
        tensors = bundle.to_cuda_native_dict()
        self.assertEqual(tensors["obs_hazards"].dtype, __import__("torch").uint8)
        self.assertEqual(tensors["obs_hazards"].numel(), 2 * op.HAZARD_DESCRIPTOR_DTYPE.itemsize)
        state = bundle.allocate_env_state(2).to_cuda_native_dict()
        self.assertEqual(state["obs_hazard_states"].shape, (2, 2 * op.HAZARD_ENV_STATE_DTYPE.itemsize))
        self.assertEqual(int(bundle.hazards[0]["anchor_node_idx"]), 0)
        self.assertTrue(bool(int(bundle.hazards[0]["flags"]) & op.KART_HAZARD_CARRIED))
        header = op.ABI_HEADER_PATH.read_text("utf-8")
        self.assertIn("static_assert(sizeof(HazardDescriptorABI) == 72", header)
        self.assertIn("static_assert(sizeof(HazardEnvStateABI) == 120", header)
        source = (CUDA_NATIVE_DIR / "kernels" / "obstacles.cuh").read_text("utf-8")
        self.assertIn("HazardEnvStateABI* hazard_states", header)
        self.assertIn("obs_update_track_hazards", source)

    def test_track_hazard_descriptors_respect_official_carried_and_mode_rules(self) -> None:
        raw = op.pack_raw_scene_dict({
            "trackId": "hazard_rules",
            "hazards": [
                {"id": 7, "kind": "waterMine", "carried": True, "clientPos": [1, 2, 3],
                 "radius": 2, "effectMs": 2000, "escapeShieldMs": 2000, "cooldownMs": 3000,
                 "nodes": [{"parent": -1, "prs": -1, "position": [1, 2, 3], "scale": [1, 1, 1],
                            "basis": [1, 0, 0, 0, 1, 0, 0, 0, 1]}]},
                {"id": 8, "kind": "banana", "carried": False, "onlyItemGame": False,
                 "clientPos": [4, 5, 6], "radius": 2, "effectMs": 2000},
            ],
        })
        self.assertTrue(raw.supported)
        self.assertEqual(raw.num_hazards, 2)
        self.assertEqual(int(raw.hazards[0]["kind"]), op.KART_HAZARD_WATER_MINE)
        self.assertEqual(int(raw.hazards[0]["flags"]), op.KART_HAZARD_CARRIED)
        self.assertEqual(float(raw.hazards[0]["radius"]), 2.0)
        self.assertEqual(float(raw.hazards[0]["effect_ms"]), 2000.0)
        exported = raw.allocate_env_state(2).to_cuda_native_dict()
        self.assertEqual(exported["obs_hazard_states"].dtype, __import__("torch").uint8)
        self.assertTrue(exported["obs_hazard_states"].is_contiguous())
        self.assertEqual(op.HAZARD_DESCRIPTOR_DTYPE.itemsize, 72)
        self.assertEqual(op.HAZARD_ENV_STATE_DTYPE.itemsize, 120)
        self.assertTrue(op.hazard_swept_through((0, 0, 0), (4, 0, 0), (2, 0, 0), 0.5, 50))
        self.assertFalse(op.hazard_swept_through((0, 0, 0), (20, 0, 0), (10, 0, 0), 0.5, 1))
        self.assertFalse(op.hazard_swept_through((1, 0, 0), (4, 0, 0), (0, 0, 0), 0.5, 50))
        self.assertEqual(op.hazard_escape_duration(2000, pressed=True), 1880)
        self.assertEqual(op.hazard_escape_duration(560, pressed=True), 500)
        self.assertEqual(op.hazard_escape_duration(500, pressed=True), 500)
        self.assertEqual(op.hazard_escape_duration(550, pressed=True, elapsed_ms=100), 430)
        self.assertEqual(op.ITEM_HAZARD_COOLDOWN_MS, 3000.0)
        self.assertTrue(op.hazard_active_in_mode("waterMine", carried=True, only_item_game=True, item_mode=False))
        self.assertFalse(op.hazard_active_in_mode("waterMine", carried=False, only_item_game=False, item_mode=False))
        self.assertFalse(op.hazard_active_in_mode("banana", carried=True, only_item_game=False, item_mode=False))
        self.assertTrue(op.hazard_active_in_mode("banana", carried=False, only_item_game=True, item_mode=True))

    def test_real_map_hazard_descriptors_and_carrier_modes(self) -> None:
        expected = ("factory_I05", "factory_R01", "ice_I10", "tomb_I09", "gold_I06")
        sources = [Path(op._cache_root(), "tracks_v1", f"{name}.json") for name in expected]
        if not all(path.is_file() and "hazards" in json.loads(path.read_text("utf-8")) for path in sources):
            self.skipTest("current hazard-enabled original track extracts are unavailable")
        tracks = {name: op.pack_track_obstacles(name) for name in expected}
        for bundle in tracks.values():
            self.assertGreater(bundle.num_hazards, 0)
            self.assertTrue(np.all(bundle.hazards["radius"] > 0))
            self.assertTrue(np.all(bundle.hazards["cooldown_ms"] == 3000.0))
        self.assertTrue(np.any((tracks["factory_I05"].hazards["kind"] == op.KART_HAZARD_WATER_MINE) &
                               ((tracks["factory_I05"].hazards["flags"] & op.KART_HAZARD_CARRIED) != 0)))
        self.assertTrue(np.any((tracks["ice_I10"].hazards["kind"] == op.KART_HAZARD_BANANA) &
                               (tracks["ice_I10"].hazards["flags"] & op.KART_HAZARD_ONLY_ITEM_GAME)))

    def test_ptxas_local_zero_no_recursion_and_no_dynamic_local_arrays(self) -> None:
        cuh_src = op.CUH_HEADER_PATH.read_text("utf-8")
        code_only = re.sub(r"/\*.*?\*/", "", cuh_src, flags=re.DOTALL)
        code_only = re.sub(r"//[^\n]*", "", code_only)

        # 1. Zero recursive functions anywhere in `obstacles.cuh` (PTXAS hardware stack free).
        fn_pat = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\([^;{}]*\)\s*\{")
        pos = 0
        while True:
            m = fn_pat.search(code_only, pos)
            if not m:
                break
            fname = m.group(1)
            if fname in ("if", "for", "while", "switch"):
                pos = m.end()
                continue
            depth = 1
            i = m.end()
            while i < len(code_only) and depth > 0:
                if code_only[i] == "{":
                    depth += 1
                elif code_only[i] == "}":
                    depth -= 1
                i += 1
            body = code_only[m.end() : i - 1]
            self.assertIsNone(
                re.search(r"\b" + re.escape(fname) + r"\s*\(", body),
                f"Recursive __device__ call found in {fname}()",
            )
            pos = i

        # 2. Zero runtime-indexed local tables or dynamic local-array pointer switches.
        for forbidden_spill in (
            "npio2_hw[",
            "double y[2]",
            "q[axis + 1]",
            "ekf[",
            "vkf[",
            "last_kf[",
            "diag[",
            "entries[",
            "imag[",
            "wpf[3]",
            "basis = sampled_basis",
        ):
            self.assertNotIn(
                forbidden_spill,
                code_only,
                f"Potential PTXAS .local spill pattern {forbidden_spill!r} found in obstacles.cuh",
            )

        self.assertIn("#pragma unroll", code_only)

    def test_moving_road_transform_velocity_and_ray_precedence_contract(self) -> None:
        identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        self.assertEqual(op.moving_road_transform_vertex((1, 2, 3), identity), (1, 3, -2))
        translate = list(identity)
        translate[12:15] = [2, 4, 6]
        before = [op.moving_road_transform_vertex(p, identity) for p in ((0,0,0),(1,0,0),(0,1,0))]
        after = [op.moving_road_transform_vertex(p, translate) for p in ((0,0,0),(1,0,0),(0,1,0))]
        normal = op.moving_road_normal(after)
        self.assertEqual(normal, (0.0, 1.0, 0.0))
        self.assertEqual(op.moving_road_normal((after[0], after[0], after[0])), (1.0, 1.0, 1.0))
        velocity = op.moving_road_surface_velocity(after, before, 20)
        self.assertTrue(np.allclose(velocity, (100.0, 300.0, -200.0), rtol=0, atol=0.003))
        self.assertEqual(op.moving_road_surface_velocity(after, before, 0, (1.25, -2.0, 0.5)),
                         (1.25, -2.0, 0.5))
        fraction = op.ray_triangle_fraction_0ulp(
            after[0], [after[1][i] - after[0][i] for i in range(3)],
            [after[2][i] - after[0][i] for i in range(3)],
            (2.25, 7.0, -4.25), (0.0, -2.0, 0.0),
        )
        self.assertIsNotNone(fraction)
        source = op.CUH_HEADER_PATH.read_text("utf-8")
        self.assertIn("obs_hook_moving_road_ray", source)
        self.assertIn("obs_moving_road_overlaps_obb", source)
        ray_body = _extract_cpp_function(source, "obs_hook_moving_road_ray(")
        self.assertIn("fraction > best", ray_body)
        self.assertIn("KART_MOVING_ROAD_RAY_TAG_BASE - best_road", ray_body)

    def test_moving_road_scene_pack_contains_parent_prs_geometry_and_env_history(self) -> None:
        prs = {"phaseWord": 0, "frequency": 1.0, "cycleMode": 0,
               "position": {"type": 1, "times": [0, 100], "values": [0, 0, 0, 1, 0, 0], "range": [0, 100]},
               "rotationKind": 0, "rotationRange": [0, 0], "scale": None}
        raw = {"trackId": "moving_road_scene_contract", "sections": [],
               "movingRoadSupported": True, "movingRoadExtractionComplete": True,
               "unsupportedReasons": ["moving_road"],
               "movingRoadTriangles": [{
                   "mesh": "moving_strip",
                   "triangles": [{"localVertices": [[0,0,0],[1,0,0],[0,1,0]],
                                 "auxiliaryDirection": [0,0,1]}],
                   "attributes": [{"name": "surface", "value": "DF1.0"},
                                  {"name": "movable", "value": "true"}],
                   "nodes": [
                       {"parent": -1, "position": [1,2,3], "scale": [1,1,1],
                        "basis": [1,0,0,0,1,0,0,0,1], "prs": prs},
                       {"parent": 0, "position": [0,0,0], "scale": [1,1,1],
                        "basis": [1,0,0,0,1,0,0,0,1], "prs": None},
                   ],
               }]}
        with patch.object(op, "_MAPS_CACHE", {"moving_road_scene_contract": {
            "track": "moving_road_scene_contract",
            "blockers": ["moving-road", "road-descriptor"],
        }}):
            bundle = op.pack_raw_scene_dict(raw)
        self.assertTrue(bundle.supported, bundle.report.unsupported_reasons)
        self.assertEqual(bundle.support_flags, 0)
        self.assertTrue(bundle.has_moving_roads)
        self.assertEqual(bundle.num_moving_road_groups, 1)
        self.assertEqual(bundle.moving_road_triangles.dtype.itemsize, 144)
        self.assertEqual(tuple(bundle.moving_road_triangles[0]["local_bounds_min"]), (0.0, 0.0, 0.0))
        self.assertEqual(tuple(bundle.moving_road_triangles[0]["local_bounds_max"]), (1.0, 1.0, 0.0))
        self.assertEqual(int(bundle.moving_road_groups[0]["node_count"]), 2)
        self.assertEqual(int(bundle.moving_road_triangles[0]["node_idx"]), 1)
        prs_idx = int(bundle.nodes[0]["prs_idx"])
        position = bundle.prs_tracks[prs_idx]["position"]
        self.assertEqual(int(position["present"]), 1)
        np.testing.assert_array_equal(
            bundle.prs_f64_pool[position["key_offset"]:position["key_offset"] + 2], [0.0, 100.0]
        )
        np.testing.assert_array_equal(
            bundle.prs_f64_pool[position["val_offset"]:position["val_offset"] + 6],
            [0.0, 0.0, 0.0, 1.0, 0.0, 0.0],
        )
        parent_pose = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 1.5, 2.0, 3.0, 1)
        self.assertEqual(op.moving_road_transform_vertex((0, 0, 0), parent_pose), (1.5, 3.0, -2.0))
        self.assertEqual(float(bundle.moving_road_triangles[0]["road_factor"]), 1.0)
        self.assertGreaterEqual(int(bundle.moving_road_triangles[0]["pad_consumer_idx"]), 0)
        self.assertEqual(int(bundle.nodes[0]["flags"]), 4)
        self.assertEqual(bundle.allocate_env_state(3).moving_road_tris.shape, (3, 1))
        self.assertEqual(bundle.allocate_env_state(3).moving_road_bind_states.dtype.itemsize, 104)
        self.assertEqual(bundle.allocate_env_state(3).moving_road_last_update_ms.dtype, np.float64)
        exported = bundle.to_cuda_native_dict("cpu")
        self.assertEqual(exported["obs_moving_road_triangles"].dtype, __import__("torch").uint8)
        self.assertEqual(int(exported["obs_num_moving_road_triangles"]), 1)
        env_export = bundle.allocate_env_state(3).to_cuda_native_dict("cpu")
        self.assertEqual(tuple(env_export["obs_moving_road_tris"].shape), (3, 96))
        self.assertEqual(tuple(env_export["obs_moving_road_bind_states"].shape), (3, 104))

    def test_legacy_moving_road_cache_refresh_does_not_depend_on_rl_subset(self) -> None:
        self.assertTrue(op._moving_road_cache_needs_refresh({
            "movingRoad": True, "unsupportedReasons": ["moving_road"],
        }))
        self.assertTrue(op._moving_road_cache_needs_refresh({
            "unsupportedReasons": ["moving_road:missing_prs"],
        }))
        self.assertTrue(op._moving_road_cache_needs_refresh({
            "movingRoadTriangles": [{"nodes": [], "triangles": []}],
        }))
        self.assertTrue(op._moving_road_cache_needs_refresh({}, ["moving-road"]))
        self.assertFalse(op._moving_road_cache_needs_refresh({
            "movingRoadExtractionComplete": True,
            "movingRoadSupported": True,
            "movingRoadTriangles": [{"nodes": [{}], "triangles": [{}]}],
        }))
        self.assertTrue(op._warp_target_cache_needs_refresh({
            "sections": [{"surface": "warpnext", "destPosition": [None, None, -3.0]}],
        }))
        self.assertTrue(op._warp_target_cache_needs_refresh({
            "sections": [{"surface": "warpnext", "destForward": [None, None, 1.0]}],
        }))
        self.assertFalse(op._warp_target_cache_needs_refresh({
            "sections": [{"surface": "warpnext", "destPosition": [1.0, 2.0, 3.0]}],
        }))
        self.assertTrue(op._item_hazard_cache_needs_refresh({
            "unsupportedReasons": ["track_extraction_failed:ITEM_HAZARD_COOLDOWN_MS is not defined"],
        }))
        self.assertFalse(op._item_hazard_cache_needs_refresh({
            "unsupportedReasons": ["track_extraction_failed:unrelated geometry error"],
        }))

    def test_warp_target_nulls_fall_back_to_finite_destination_frame(self) -> None:
        bundle = op.pack_raw_scene_dict({
            "trackId": "warp_target_null_contract",
            "sections": [
                {"surface": "warpnext", "destSection": 1,
                 "destPosition": [None, None, -3.0], "destForward": [None, None, 1.0],
                 "destUp": [None, None, 1.0], "frames": [], "outgoing": []},
                {"frames": [{"position": [10.0, 20.0, -30.0],
                             "forward": [1.0, 2.0, 3.0], "up": [0.0, 1.0, 0.0]}]},
            ],
        })
        target = bundle.warp_sections[0]
        self.assertTrue(np.isfinite(target["position"]).all())
        self.assertTrue(np.isfinite(target["forward"]).all())
        self.assertTrue(np.isfinite(target["up"]).all())
        np.testing.assert_array_equal(target["position"], np.asarray([9.8, 19.6, -30.6], dtype=np.float32))
        np.testing.assert_array_equal(target["forward"], [1.0, 2.0, 3.0])
        np.testing.assert_array_equal(target["up"], [0.0, 1.0, 0.0])

    def test_water_mine_hazard_paths_match_item_archive(self) -> None:
        index_path = Path(op.WEBCLONE_DIR) / "site" / "__p3553" / "archive-index"
        if not index_path.is_file():
            self.skipTest(
                "缺少 site/__p3553/archive-index；请先运行 python kart-train/webclone/setup_env.py 下载游戏资源索引"
            )
        index = json.loads(zlib.decompress(index_path.read_bytes()).decode("utf-8"))
        item_archive = next(entry for entry in index["rho"] if entry["name"].lower() == "item.rho")
        paths = {str(entry["path"]).lower() for entry in item_archive["files"]}
        for folder in ("watermine", "banana", "mine"):
            with self.subTest(folder=folder):
                self.assertIn(f"{folder}/item.bml", paths)
        self.assertIn("readArchivePath(`${folder}/item.bml`)", op._NODE_EXTRACTOR_TS)
        self.assertNotIn("readArchivePath(`item/${folder}/item.bml`)", op._NODE_EXTRACTOR_TS)
        self.assertIn('import { ITEM_RULES } from "./src/item/item-catalog.ts";', op._NODE_EXTRACTOR_TS)
        self.assertIn("const ITEM_HAZARD_COOLDOWN_MS = ITEM_RULES.hazardCooldownMs;", op._NODE_EXTRACTOR_TS)
        self.assertIn("cooldownMs: ITEM_HAZARD_COOLDOWN_MS", op._NODE_EXTRACTOR_TS)
        item_catalog = Path(op.resolve_client_and_site_dirs()[0]) / "src" / "item" / "item-catalog.ts"
        self.assertRegex(item_catalog.read_text("utf-8"), r"hazardCooldownMs:\s*3_000")
        self.assertEqual(op.ITEM_HAZARD_COOLDOWN_MS, 3000.0)

    def test_unvalidated_moving_road_pack_is_fail_closed(self) -> None:
        prs = {"phaseWord": 0, "frequency": 1.0, "cycleMode": 0,
               "position": {"type": 1, "times": [0, 100],
                            "values": [0, 0, 0, 1, 0, 0], "range": [0, 100]},
               "rotationKind": 0, "rotationRange": [0, 0], "scale": None}
        road = {"attributes": [{"name": "surface", "value": "DF1.0"},
                                {"name": "movable", "value": "true"}],
                "nodes": [{"parent": -1, "position": [0, 0, 0], "scale": [1, 1, 1],
                           "basis": [1, 0, 0, 0, 1, 0, 0, 0, 1], "prs": prs}],
                "triangles": [{"localVertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]]}]}
        bundle = op.pack_raw_scene_dict({"trackId": "unvalidated_moving_road",
                                         "movingRoadTriangles": [road]})
        self.assertFalse(bundle.supported)
        self.assertEqual(bundle.support_flags & op.KART_UNSUPPORTED_MOVING_ROAD,
                         op.KART_UNSUPPORTED_MOVING_ROAD)
        self.assertIn("moving_road", bundle.unsupported_types)

    def test_track_extraction_failure_is_reported_and_fail_closed(self) -> None:
        bundle = op.pack_raw_scene_dict({
            "trackId": "track_extraction_failure",
            "unsupportedReasons": ["track_extraction_failed:unsupported scene node"],
        })
        self.assertFalse(bundle.supported)
        self.assertEqual(bundle.support_flags & op.KART_UNSUPPORTED_PRS_FORMAT,
                         op.KART_UNSUPPORTED_PRS_FORMAT)
        self.assertIn("track_extraction_failed", bundle.unsupported_types)
        self.assertIn("track_extraction_failed:unsupported scene node",
                      bundle.report.unsupported_reasons)

    def test_moving_road_host_cuda_helpers_sample_geometry_surface_velocity_and_queries(self) -> None:
        compiler = shutil.which("g++") or shutil.which("c++")
        if not compiler:
            self.skipTest("host C++ compiler is unavailable")
        source = r'''#include "obstacles.cuh"
#include <cassert>
using namespace kart_gpu::obstacles;
int main() {
  // #27, village_R01 triangle 1716. Test the actual dual host/device implementation.
  const float a[] = {320.05035f, 26.849836f, -1116.332f};
  const float ab[] = {320.03f - a[0], 0, -1086.332f - a[2]};
  const float ac[] = {400.0489f - a[0], 46.84984f - a[1], -1116.2775f - a[2]};
  for (int v = 1; v <= 2; ++v) {
    double t;
    assert(obs_ray_triangle_fraction(a, ab, ac,
        obs_vec(328.1436f, 29.667374f, -1108.2222f),
        obs_vec(-.095013484f, -.98609227f, .13636135f), &t, v));
    const float f = static_cast<float>(t);
    uint32_t word;
    std::memcpy(&word, &f, sizeof(word));
    assert(word == (v == 1 ? 0x3f52e633u : 0x3f52e631u));
    const float zero[] = {0, 0, 0}, z[] = {0, 0, 1}, x[] = {1, 0, 0};
    for (int sign = -1; sign <= 1; sign += 2) {
      const float d = sign * 0.0001f;
      assert(obs_ray_triangle_fraction(zero, z, x, obs_vec(.25, d/2, .25), obs_vec(0, -d, 0), &t, v));
      assert(t == 0.5);
    }
  }

  double pool[8] = {0, 100, 0, 0, 0, 1, 0, 0};
  PrsTrackABI prs{}; prs.phase_word = 0; prs.frequency = 1; prs.cycle_mode = 2;
  prs.position.present = 1; prs.position.type = 1; prs.position.width = 3;
  prs.position.key_count = 2; prs.position.key_offset = 0; prs.position.val_offset = 2;
  ObstacleNodeABI nodes[2]{};
  nodes[0].base_scale[0] = nodes[0].base_scale[1] = nodes[0].base_scale[2] = 1;
  nodes[0].base_basis[0] = nodes[0].base_basis[4] = nodes[0].base_basis[8] = 1;
  nodes[0].prs_idx = 0; nodes[0].parent_idx = -1;
  nodes[1].base_scale[0] = nodes[1].base_scale[1] = nodes[1].base_scale[2] = 1;
  nodes[1].base_basis[0] = nodes[1].base_basis[4] = nodes[1].base_basis[8] = 1;
  nodes[1].base_pos[0] = 1; nodes[1].prs_idx = -1; nodes[1].parent_idx = 0;
  MovingRoadGroupABI group{}; group.node_start = 0; group.node_count = 2;
  group.triangle_start = 0; group.triangle_count = 1;
  MovingRoadTriangleABI source{}; source.node_idx = 1;
  source.local_a[0] = 0; source.local_a[1] = 0; source.local_a[2] = 0;
  source.local_b[0] = 1; source.local_b[1] = 0; source.local_b[2] = 0;
  source.local_c[0] = 0; source.local_c[1] = 1; source.local_c[2] = 0;
  ObstaclesSceneView scene{}; scene.num_nodes = 2; scene.num_prs_tracks = 1;
  scene.nodes = nodes; scene.prs_tracks = &prs; scene.prs_f64_pool = pool;
  scene.num_moving_road_groups = 1; scene.num_moving_road_triangles = 1;
  scene.moving_road_groups = &group; scene.moving_road_triangles = &source;
  double matrices[32]{}; PrsRuntimeABI runtimes[1]{};
  ObstacleTriangleABI triangles[1]{}; MovingRoadRuntimeStateABI history[1]{}; double clock[1]{};
  ObstaclesEnvView env{}; env.num_envs = 1; env.node_matrices = matrices;
  env.prs_runtimes = runtimes; env.moving_road_tris = triangles;
  env.moving_road_bind_states = history; env.moving_road_last_update_ms = clock;
  // The first nonzero PRS sample anchors the animation clock at 50 ms.
  obs_update_moving_roads(0, scene, env, 50, false);
  obs_update_moving_roads(0, scene, env, 70, false);
  assert(triangles[0].a[0] == 1.2f);
  assert(triangles[0].normal[1] > 0.99f);
  assert(triangles[0].motion[0] > 9.99f && triangles[0].motion[0] < 10.01f);
  assert(history[0].bounds_min[0] == 1.2f && history[0].bounds_max[0] == 2.2f);
  float fraction = INFINITY; int32_t index = -1;
  assert(obs_hook_moving_road_ray(0, scene, env, 1.95f, 1.0f, -0.25f,
    0.0f, -2.0f, 0.0f, false, &fraction, &index));
  assert(fraction > 0.49f && fraction < 0.51f && obs_is_moving_road_ray_idx(index));
  fraction = 0.5f; index = 7;
  assert(obs_hook_moving_road_ray(0, scene, env, 1.95f, 1.0f, -0.25f,
    0.0f, -2.0f, 0.0f, false, &fraction, &index));
  assert(obs_decode_moving_road_ray_idx(index) == 0);
  obs_update_moving_roads(0, scene, env, 70, false);
  assert(triangles[0].motion[0] > 9.99f && triangles[0].motion[0] < 10.01f);
  ObsObbBox box{}; box.center = obs_vec(1.95, 0.1, -0.25);
  box.axes[0] = obs_vec(1,0,0); box.axes[1] = obs_vec(0,1,0); box.axes[2] = obs_vec(0,0,1);
  box.half_extents[0] = box.half_extents[1] = box.half_extents[2] = 0.1;
  int32_t count = 0;
  assert(obs_moving_road_overlaps_obb(0, scene, env, box, &count) && count == 1);
  obs_update_moving_roads(0, scene, env, 70, true);
  assert(triangles[0].motion[0] == 0.0f && clock[0] == 70.0);
  obs_update_moving_roads(0, scene, env, 90, false);
  assert(triangles[0].motion[0] > 9.99f && triangles[0].motion[0] < 10.01f);
}
'''
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                cpp, exe = root / "moving_road.cpp", root / "moving_road.exe"
                cpp.write_text(source, encoding="utf-8", newline="\n")
                subprocess.run([compiler, "-std=c++17", "-O0",
                    f"-I{CUDA_NATIVE_DIR / 'kernels'}", str(cpp), "-o", str(exe)],
                    check=True, capture_output=True, text=True)
                subprocess.run([str(exe)], check=True, capture_output=True, text=True)
        except PermissionError as exc:
            self.skipTest(f"system temp directory is not writable in this sandbox: {exc}")

    def test_hazard_host_rules_match_sweep_escape_cooldown_and_mode(self) -> None:
        compiler = shutil.which("g++") or shutil.which("c++")
        if not compiler:
            self.skipTest("host C++ compiler is unavailable")
        source = r'''#include "obstacles.cuh"
#include <cassert>
using namespace kart_gpu::obstacles;
int main() {
  HazardDescriptorABI hazard{}; hazard.kind=KART_HAZARD_WATER_MINE;
  hazard.flags=KART_HAZARD_CARRIED; hazard.anchor_node_idx=-1;
  hazard.client_pos[0]=2.0; hazard.radius=0.5; hazard.effect_ms=2000.0;
  hazard.escape_shield_ms=2000.0; hazard.cooldown_ms=3000.0;
  ObstaclesSceneView scene{}; scene.num_hazards=1; scene.hazards=&hazard;
  HazardEnvStateABI state{}; ObstaclesEnvView env{}; env.num_envs=1; env.hazard_states=&state;
  HazardVehicleState kart{}; kart.pos[0]=4.0; kart.forward[0]=0.0; kart.forward[2]=1.0;
  state.has_prev=1; state.prev_pos[0]=0.0;
  obs_update_track_hazards(0,scene,env,kart,1000.0,50.0,false,0);
  assert(state.trap_remaining_ms==2000.0 && state.triggered_at_ms==1000.0);
  state.trap_remaining_ms=1000.0; state.escape_held=0;
  obs_update_track_hazards(0,scene,env,kart,1008.0,0.0,false,1);
  assert(state.trap_remaining_ms==880.0);
  state.trap_remaining_ms=550.0; state.escape_held=0;
  obs_update_track_hazards(0,scene,env,kart,1008.0,0.0,false,1);
  assert(state.trap_remaining_ms==500.0);
  state.trap_remaining_ms=8.0; state.escape_shield_remaining_ms=0.0; state.inside=1;
  state.prev_pos[0]=4.0; state.prev_pos[1]=state.prev_pos[2]=0.0;
  obs_update_track_hazards(0,scene,env,kart,1016.0,8.0,false,0);
  assert(state.trap_remaining_ms==0.0 && state.escape_shield_remaining_ms==2000.0);
  state.escape_shield_remaining_ms=0.0; state.triggered=1; state.triggered_at_ms=1000.0;
  state.inside=0; state.prev_pos[0]=2.0; state.prev_pos[1]=state.prev_pos[2]=0.0;
  kart.pos[0]=2.0;
  obs_update_track_hazards(0,scene,env,kart,2000.0,0.0,false,0);
  assert(state.triggered_at_ms==1000.0);
  hazard.flags=KART_HAZARD_ONLY_ITEM_GAME; state.triggered=0; state.inside=0;
  kart.pos[0]=4.0; state.prev_pos[0]=4.0;
  obs_update_track_hazards(0,scene,env,kart,4000.0,0.0,false,0);
  assert(state.triggered==0);
  kart.pos[0]=2.0; state.prev_pos[0]=4.0; state.inside=0;
  obs_update_track_hazards(0,scene,env,kart,4000.0,0.0,true,0);
  assert(state.triggered==1);
  hazard.kind=KART_HAZARD_FORCE_ZONE; hazard.flags=KART_HAZARD_CARRIED;
  hazard.effect_ms=450.0; state=HazardEnvStateABI{};
  kart.pos[0]=2.0; kart.vel[0]=0.0; kart.vel[2]=20.0;
  obs_update_track_hazards(0,scene,env,kart,5000.0,0.0,false,0);
  assert(state.knockback_remaining_ms==450.0 && kart.vel[2]==-10.0);
  assert(obs_hazard_knockback_active(0,scene,env));
  hazard.kind=KART_HAZARD_BANANA; hazard.effect_ms=300.0; state=HazardEnvStateABI{};
  kart.pos[0]=2.0; state.prev_pos[0]=4.0;
  obs_update_track_hazards(0,scene,env,kart,6000.0,0.0,true,0);
  assert(state.spin_remaining_ms==300.0 && obs_hazard_knockback_active(0,scene,env));
  hazard.kind=KART_HAZARD_MINE; hazard.effect_ms=1000.0; state=HazardEnvStateABI{};
  kart.pos[0]=2.0; state.prev_pos[0]=4.0;
  obs_update_track_hazards(0,scene,env,kart,7000.0,0.0,true,0);
  assert(state.launch_remaining_ms==1000.0 && obs_hazard_holds_vehicle(0,scene,env));
}
'''
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                cpp = root / "hazard_host_test.cpp"
                exe = root / "hazard_host_test.exe"
                cpp.write_text(source, encoding="utf-8", newline="\n")
                subprocess.run([compiler, "-std=c++17", "-O0", f"-I{CUDA_NATIVE_DIR / 'kernels'}", str(cpp), "-o", str(exe)], check=True, capture_output=True, text=True)
                subprocess.run([str(exe)], check=True, capture_output=True, text=True)
        except PermissionError as exc:
            self.skipTest(f"system temp directory is not writable in this sandbox: {exc}")


class TestRealRepoTracksPackingAnd299CatalogAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        client_dir, site_dir = op.resolve_client_and_site_dirs()
        node_exe = shutil.which("node")
        if not (
            node_exe
            and client_dir
            and site_dir
            and (site_dir / "p3553").is_dir()
            and (client_dir / "node_modules" / "esbuild" / "package.json").is_file()
        ):
            raise unittest.SkipTest(
                "缺少游戏赛道资源包（site/p3553）、esbuild 或 Node.js；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
            )
        cls.audit = op.audit_track_catalog(trainable_only=True)

    def test_full_299_trainable_catalog_and_109_blocklist_recovery(self) -> None:
        a = self.audit
        self.assertEqual(a["total_tracks"], 299)
        self.assertEqual(a["supported_tracks"], 299)
        self.assertEqual(a["unsupported_tracks"], 0)
        # rl/gpu-live-blocklist.json lists 92 tracks on main; the 109-track list this was written against is not
        # there. Whatever the list holds, every track on it has to be recovered.
        self.assertGreater(a["legacy_blocklist_total"], 0)
        self.assertEqual(a["legacy_blocklist_recovered"], a["legacy_blocklist_total"])
        self.assertEqual(a["static_tracks"], 186)
        self.assertEqual(a["obs_only_tracks"], 89)
        self.assertEqual(a["rail_only_tracks"], 13)
        self.assertEqual(a["both_obs_and_rail_tracks"], 11)
        self.assertEqual(a["dynamic_tracks_total"], 113)

    def test_representative_obstacle_crusher_rail_and_static_tracks(self) -> None:
        bundles = self.audit["bundles"]

        # 1. Heavy crusher + rotating obstacle track (`brodi_R02`)
        brodi = bundles["brodi_R02"]
        self.assertTrue(brodi.supported)
        self.assertTrue(brodi.report.in_legacy_gpu_blocklist)
        self.assertEqual(brodi.num_models, 21)
        self.assertEqual(brodi.num_nodes, 82)
        self.assertEqual(brodi.num_prs_tracks, 25)
        self.assertEqual(brodi.num_bindings, 1760)
        self.assertEqual(brodi.max_committed_tris, 1016)
        self.assertIn("crusher_press", brodi.report.supported_types)

        # 2. Combined moving-obstacle + rail track (`china_R04`)
        china_r04 = bundles["china_R04"]
        self.assertTrue(china_r04.supported)
        self.assertTrue(china_r04.has_moving_obstacles)
        self.assertTrue(china_r04.has_rails)
        self.assertEqual(china_r04.num_models, 1)
        self.assertEqual(china_r04.report.num_rail_triangles, 30)
        self.assertGreaterEqual(china_r04.num_rail_configs, 4)

        # 3. Route-section + triangle rail track (`forest_I06`)
        forest_i06 = bundles["forest_I06"]
        self.assertTrue(forest_i06.supported)
        self.assertEqual(forest_i06.num_models, 2)
        self.assertEqual(forest_i06.report.num_rail_triangles, 63)
        self.assertEqual(forest_i06.report.num_rail_sections, 6)

        # 4. Pure static track (`village_R01`) + case/slug normalization
        village = op.pack_track_obstacles("VILLAGE_r01-vw-s01-track.1s")
        self.assertEqual(village.track_id, "village_R01")
        self.assertTrue(village.supported)
        self.assertEqual(village.num_models, 0)
        self.assertFalse(village.has_moving_obstacles)
        self.assertFalse(village.has_rails)

        # 5. PyTorch CPU tensor export, `Mapping` cross-module contract & batched env allocation
        import torch
        from collections.abc import Mapping as AbcMapping

        self.assertIsInstance(brodi, AbcMapping)
        brodi_dict = dict(brodi)
        self.assertTrue(brodi_dict["supported"])
        self.assertEqual(brodi_dict["num_obstacles"], 21)
        for t_key, np_arr in brodi_dict["tensors"].items():
            t_cpu = torch.as_tensor(np.ascontiguousarray(np_arr), device=torch.device("cpu")).contiguous()
            self.assertEqual(t_cpu.device.type, "cpu", f"Bad device on {t_key}")

        scene_tensors = brodi.to_torch(device="cpu")
        self.assertEqual(scene_tensors["num_models"], 21)
        self.assertTrue(scene_tensors["models"].is_contiguous())
        self.assertEqual(scene_tensors["models"].device.type, "cpu")
        env_tensors = brodi.allocate_env_state(4).to_torch(device="cpu")
        self.assertEqual(tuple(env_tensors["node_matrices"].shape), (4, 82, 16))
        self.assertEqual(tuple(env_tensors["pending_models"].shape), (4, 8))

    def test_unsupported_non_trainable_tracks_report_exact_reasons(self) -> None:
        # `beach_R02` has a packed PRS-driven road; malformed moving roads remain fail-closed below.
        unpacked = op.pack_tracks_batch(["beach_R02", "brodi_R01"])
        beach_r02 = unpacked["beach_R02"]
        self.assertTrue(beach_r02.supported, beach_r02.report.unsupported_reasons)
        self.assertTrue(beach_r02.has_moving_roads)
        self.assertNotIn("moving_road", beach_r02.report.unsupported_types)

        brodi_r01 = unpacked["brodi_R01"]
        self.assertTrue(brodi_r01.supported, brodi_r01.report.unsupported_reasons)
        self.assertTrue(brodi_r01.has_warpnext)
        self.assertIn("warpnext", brodi_r01.report.supported_types)

    def test_warpnext_real_track_coverage_and_targets(self) -> None:
        warp_tracks = (
            "abyss_R01", "abyss_R03", "brodi_R01", "camelot_R02", "desert_I10", "desert_R06",
            "fairy_I01", "fairy_R01", "fengshen_R01", "fengshen_R02", "god_I02", "god_R02",
            "god_R03", "ice_R01", "ice_R07", "ice_R08", "jurassic_R04", "mabi_R02", "maple_R02",
            "mine_R08", "nemo_I03", "nemo_R01", "nemo_R03", "nymph_R01", "sword_R01", "tomb_I05",
            "tomb_R03", "transFormer_I01", "world_R05",
        )
        bundles = op.pack_tracks_batch(warp_tracks)
        self.assertEqual(len(bundles), 29)
        for track_id, bundle in bundles.items():
            self.assertEqual(bundle.has_warpnext, 1)
            self.assertNotIn("special_surface", bundle.unsupported_types)
            self.assertTrue(bundle.supported, (track_id, bundle.report.unsupported_reasons))
            self.assertEqual(bundle.unsupported_types, ())
            self.assertEqual(bundle.warp_sections.shape, (bundle.num_rail_sections,))
            warp_rows = [i for i, s in enumerate(bundle.rail_sections)
                         if int(s["surface_kind"]) == op.KART_ROUTE_SURF_WARPNEXT]
            self.assertTrue(warp_rows, track_id)
            for i in warp_rows:
                target = bundle.warp_sections[i]
                self.assertGreaterEqual(int(target["dest_section"]), 0)
                self.assertTrue(np.isfinite(target["position"]).all())
                self.assertTrue(np.isfinite(target["forward"]).all())
                self.assertTrue(np.isfinite(target["up"]).all())
            self.assertEqual(bundle.allocate_env_state(2).warp_states.dtype, op.WARP_RUNTIME_DTYPE)

    def test_playable_track_inventory_supports_all_moving_road_maps(self) -> None:
        rows = _official_playable_track_inventory()
        playable = [row for row in rows
                    if row.get("gameType") in ("speed", "item") and int(row.get("laps") or 0) > 0]
        moving = [row for row in playable if "moving-road" in (row.get("blockers") or ())]
        self.assertEqual(len(playable), 381)
        self.assertEqual(sum(row.get("gameType") == "speed" for row in playable), 163)
        self.assertEqual(sum(row.get("gameType") == "item" for row in playable), 218)
        self.assertEqual(len(moving), 25)
        try:
            bundles = op.pack_tracks_batch([str(row["track"]) for row in moving])
        except subprocess.CalledProcessError as exc:
            if "EPERM" in f"{exc.stdout or ''}{exc.stderr or ''}":
                self.skipTest("sandbox blocks the official track-scene compiler process")
            raise
        blocked = [track for track, bundle in bundles.items()
                   if not bundle.supported or bundle.support_flags != 0
                   or not bundle.has_moving_roads or bundle.unsupported_types]
        self.assertEqual(blocked, [])

    def test_unsupported_obstacle_lineages_remain_fail_closed(self) -> None:
        for name in ("moving_road", "waterMine", "banana", "mine", "mineHidden"):
            with self.subTest(name=name):
                bundle = op.pack_raw_scene_dict({
                    "trackId": f"unsupported_{name}",
                    "unsupportedReasons": [f"runtime_object:{name}"],
                })
                self.assertFalse(bundle.supported)
                self.assertTrue(bundle.unsupported_types)

    def test_malformed_moving_road_stays_fail_closed(self) -> None:
        bundle = op.pack_raw_scene_dict({
            "trackId": "malformed_moving_road",
            "movingRoadTriangles": [{"nodes": [], "triangles": [], "attributes": []}],
        })
        self.assertFalse(bundle.supported)
        self.assertIn("moving_road", bundle.unsupported_types)

    def test_warpnext_host_state_contracts_and_scene_wiring(self) -> None:
        src = op.CUH_HEADER_PATH.read_text("utf-8")
        for helper in ("obs_warp_blocks_driving", "obs_warp_teleport", "obs_complete_warp_next_rail_landing"):
            self.assertIn(helper, src)
        abi = op.ABI_HEADER_PATH.read_text("utf-8")
        self.assertIn("KartWarpRuntimeState", abi)
        self.assertIn("KartWarpRuntimeState* warp_states", abi)
        scene = op.pack_tracks_batch(("brodi_R01",))["brodi_R01"]
        env = scene.allocate_env_state(1).to_cuda_native_dict()
        self.assertEqual(env["obs_warp_states"].dtype, __import__("torch").uint8)
        self.assertIn("obs_has_warpnext", scene.to_cuda_native_dict())

    def test_warpnext_host_helpers_standard_fairy_and_rail_landing(self) -> None:
        compiler = shutil.which("g++") or shutil.which("c++")
        if not compiler:
            self.skipTest("host C++ compiler is unavailable")
        source = r'''#include "obstacles.cuh"
#include <cassert>
using namespace kart_gpu::obstacles;
int main() {
  KartWarpConfig cfg{}; cfg.out_type = 1; cfg.out_time = 100.0f;
  KartWarpSectionTarget target{}; target.dest_section = 1;
  target.position[0] = 12.5; target.position[1] = 3.0; target.position[2] = -7.0;
  target.forward[2] = 1.0; target.up[1] = 1.0;
  RailSectionABI sections[2]{}; sections[1].surface_includes_rail = 1;
  ObstaclesSceneView scene{}; scene.has_warpnext = 1; scene.num_rail_sections = 2;
  scene.warp_config = &cfg; scene.warp_sections = &target; scene.rail_sections = sections;
  RailEnvStateABI rail{}; rail.route_section = 0; rail.route_distance = 4.0;
  ObstacleKartStateABI kart{}; kart.vel[0] = 5.0; kart.ang_vel[1] = 2.0;
  KartWarpRuntimeState state{};
  obs_warp_enter(scene, state, 0);
  assert(state.phase == 1 && state.blocks_driving && state.warp_press_protected);
  assert(obs_warp_blocks_driving(state));
  obs_warp_teleport(scene, state, rail, kart, false);
  assert(kart.pos[0] == 12.5 && kart.vel[0] == 5.0 && rail.route_section == 0);
  assert(state.pending_rail_landing);
  assert(obs_complete_warp_next_rail_landing(scene, state, rail));
  assert(rail.route_section == 1 && rail.route_distance == 0.0 && !state.pending_rail_landing);
  rail.route_section = 0; kart.vel[0] = 5.0; kart.ang_vel[1] = 2.0;
  obs_warp_teleport(scene, state, rail, kart, true);
  assert(kart.vel[0] == 0.0 && kart.ang_vel[1] == 0.0 && rail.route_section == 1);
  state = KartWarpRuntimeState{}; cfg.in_type = 1;
  obs_warp_enter(scene, state, 0);
  assert(state.phase == 6 && !obs_warp_blocks_driving(state) && !state.warp_press_protected);
  kart.vel[0] = 7.0;
  obs_warp_teleport(scene, state, rail, kart, false);
  assert(kart.vel[0] == 7.0 && state.pending_rail_landing);
}
'''
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                cpp = root / "warp_host_test.cpp"
                exe = root / "warp_host_test.exe"
                cpp.write_text(source, encoding="utf-8", newline="\n")
                subprocess.run(
                    [compiler, "-std=c++17", "-O0", f"-I{CUDA_NATIVE_DIR / 'kernels'}", str(cpp), "-o", str(exe)],
                    check=True, capture_output=True, text=True,
                )
                subprocess.run([str(exe)], check=True, capture_output=True, text=True)
        except PermissionError as exc:
            self.skipTest(f"system temp directory is not writable in this sandbox: {exc}")

    def test_catalog_admits_verified_dynamic_event_packs_and_keeps_unknowns_closed(self) -> None:
        for track_id in ("castle_R02", "steam_R02"):
            bundle = op.pack_track_obstacles(track_id)
            self.assertTrue(bundle.supported, bundle.report.unsupported_reasons)
            self.assertGreater(bundle.num_triggers, 0)
        unknown = op.pack_raw_scene_dict({
            "trackId": "unknown_runtime_case",
            "unsupportedReasons": ["runtime_object:mysteryHazard"],
        })
        self.assertFalse(unknown.supported)
        self.assertIn("runtime_object:mysteryHazard", unknown.report.unsupported_types)

    def test_stale_runtime_catalog_blockers_do_not_hide_packed_event_triggers(self) -> None:
        # Both catalogs predate the packed event implementation and retain
        # truncated runtime-object blockers despite the complete trigger payload.
        packed = op.pack_tracks_batch(["castle_R02", "steam_R02"])
        for track_id in ("castle_R02", "steam_R02"):
            bundle = packed[track_id]
            self.assertTrue(bundle.supported, (track_id, bundle.report.unsupported_reasons))
            self.assertGreater(bundle.num_triggers, 0)
            self.assertIn("dynamic_trigger", bundle.report.supported_types)

        # Truly unknown mechanics remain fail-closed; only the stale catalog
        # diagnostics are ignored in favor of extracted scene evidence.
        unknown = op.pack_raw_scene_dict({
            "trackId": "unknown_runtime_case",
            "unsupportedReasons": ["runtime_object:mysteryHazard"],
        })
        self.assertFalse(unknown.supported)
        self.assertIn("runtime_object:mysteryHazard", unknown.report.unsupported_types)

    def test_pure_python_kns_v2_binary_scene_parser(self) -> None:
        # Build a minimal valid KNS1 v2 binary blob in memory and verify pure-Python parsing
        chunks: list[bytes] = []
        w_tag = lambda t: chunks.append(t.encode("latin1"))
        w_i32 = lambda v: chunks.append(struct.pack("<i", int(v)))
        w_f64 = lambda v: chunks.append(struct.pack("<d", float(v)))
        w_f64s = lambda vs: chunks.append(struct.pack(f"<{len(vs)}d", *(float(x) for x in vs)))

        def w_str(s: str) -> None:
            enc = s.encode("utf-16le")
            w_i32(len(enc) // 2)
            chunks.append(enc)

        w_tag("KNS1"); w_i32(2)
        w_tag("META"); w_str("china_R04"); w_f64s([2, 16]); w_i32(1); w_f64s([7, 0, 464])
        w_tag("VEHI"); w_i32(0); w_f64s([0.75, 1.05, 1, 1, 0.6]); w_i32(0); w_i32(0)
        w_tag("VISU"); w_f64(0); w_i32(0); w_f64(0); w_i32(0)
        w_tag("DESC"); w_i32(1); w_i32(1); w_str("BS1.5"); w_i32(1); w_str("highSpeed")
        w_tag("TRIS"); w_i32(1); w_f64s([0] * 15); w_i32(0); w_f64s([0] * 6)
        w_tag("CELL"); w_i32(0)
        w_tag("SECT"); w_i32(1); w_f64(20.0); w_str("rail"); w_i32(1); w_i32(2)
        w_f64s([0, 0, 0, 0, 0, 1, 0, 1, 0]); w_f64s([0, 0, 20, 0, 0, 1, 0, 1, 0])
        w_i32(0); w_i32(0)
        w_tag("WRLD"); w_i32(0); w_i32(0); w_i32(0); w_f64(0); w_f64s([0] * 9)
        w_i32(1); w_f64(12.0); w_i32(1); w_i32(1); w_i32(1); w_str("highSpeed"); w_f64s([15, 85, 1.2, 1.0, 0.5])
        w_f64s([13.8, 83.3, 1.0, 1.0, 0.5])
        w_tag("OBST"); w_i32(1); w_f64(0.7); w_i32(1); w_i32(1)
        w_f64s([0, 1, 0]); w_i32(1); w_i32(1); w_i32(2); w_f64s([0, 100]); w_f64s([0, 0, 0, 10, 0, 0]); w_f64s([0, 100])
        w_i32(0); w_i32(0)
        w_i32(1); w_i32(-1); w_i32(0); w_f64s([0, 0, 0]); w_f64s([1, 1, 1]); w_f64s([1, 0, 0, 0, 1, 0, 0, 0, 1])
        w_i32(1); w_i32(0); w_i32(0); w_f64s([0, 0, 0, 1, 0, 0, 0, 1, 0])
        w_tag("INFO"); w_i32(1); w_f64s([0] * 12); w_i32(0); w_f64s([20, 20]); w_i32(0); w_i32(0); w_f64(0)
        w_i32(0); w_f64s([0] * 8); w_i32(0); w_i32(0); w_i32(0); w_i32(0); w_i32(0)
        w_tag("KSVR"); w_i32(0)
        w_tag("SUPP"); w_i32(1); w_str("")
        w_tag("END!")

        with tempfile.TemporaryDirectory() as tmpd:
            kns_file = Path(tmpd) / "synthetic.kns"
            kns_file.write_bytes(b"".join(chunks))
            bundle = op.pack_track_obstacles(kns_file)
            self.assertTrue(bundle.supported)
            self.assertEqual(bundle.num_models, 1)
            self.assertEqual(bundle.num_pad_consumers, 1)
            self.assertEqual(int(bundle.pad_consumers[0]["kind"]), op.KART_PAD_BS)
            self.assertEqual(int(bundle.pad_consumers[0]["rail_cfg_idx"]), 0)
            self.assertEqual(bundle.report.num_rail_triangles, 1)


_JS_ORACLE_TRACE_TS = r"""
import { closeSync, fstatSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import { inflateSync } from "node:zlib";
import * as formats from "./src/generated/formats.js";
import * as driving from "./src/generated/driving.js";
import { RhoReader } from "./src/codecs/rho.ts";
import { Rho5Reader } from "./src/codecs/rho5.ts";
import { extractTrackRoute, itemGameOnly } from "./src/resources/track-model-admission.ts";
import { createTrackWorld } from "./src/world/create-track-world.ts";
import { StaticTrackSurface } from "./src/world/static-track-surface.ts";
import { installWorldOverrides } from "./src/world/install.ts";
import { buildObstacleManager } from "__BENCH_DIR__/obstacle-scene.ts";
import { admitStationaryRoads } from "__BENCH_DIR__/stationary-roads.ts";

class MiniObstacleWorld {}
installWorldOverrides(MiniObstacleWorld as any);

const F: any = formats, D: any = driving;
const [siteDir, trackId, tickMsStr, ticksStr, outPath, physicsVersion] = process.argv.slice(2);
const tickMs = Number(tickMsStr);
const ticks = Number(ticksStr);
const mirror = siteDir!.replace(/\\/g, "/").replace(/\/?$/, "/");
const index = JSON.parse(inflateSync(readFileSync(`${mirror}__p3553/archive-index`)).toString("utf8"));
const rhoByName = new Map<string, any>();
for (const r of index.rho ?? []) rhoByName.set(String(r.name).toLowerCase(), r);

async function readTrackBytes(tid: string): Promise<Uint8Array> {
  const reverse = /_rvs$/i.test(tid);
  const srcId = reverse ? tid.replace(/_rvs$/i, "") : tid;
  const tf = reverse ? "track_rvs.1s" : "track.1s";
  const entry = rhoByName.get(`track_${srcId}.rho`.toLowerCase());
  if (entry && entry.files.some((f: any) => f.path === tf)) {
    const buf = readFileSync(`${mirror}p3553/${entry.name}`);
    const source = {
      name: entry.name, size: buf.length,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
      slice: (s = 0, e = buf.length) => ({ arrayBuffer: async () => { const sub = buf.subarray(s, e); return sub.buffer.slice(sub.byteOffset, sub.byteOffset + sub.byteLength); } }),
    };
    return new Uint8Array(await new RhoReader(source as any, entry).read(tf));
  }
  const tp = `track_/${srcId}/${tf}`.toLowerCase();
  const r5 = (index.rho5 ?? []).find((p: any) => p.files.some((f: any) => String(f.path).toLowerCase() === tp));
  const parts = [...r5.parts].sort((a: any, b: any) => a.id - b.id).map((p: any) => {
    const full = `${mirror}p3553/${p.name}`;
    const fd = openSync(full, "r"); const size = fstatSync(fd).size; closeSync(fd);
    const rd = (s: number, e: number) => { const h = openSync(full, "r"); try { const b = new Uint8Array(e - s); readSync(h, b, 0, b.length, s); return b.buffer; } finally { closeSync(h); } };
    return { name: p.name, size, arrayBuffer: async () => rd(0, size), slice: (s = 0, e = size) => ({ arrayBuffer: async () => rd(s, e) }) };
  });
  return new Uint8Array(await new Rho5Reader(r5, parts as any).read(`track_/${srcId}/${tf}`));
}

const parsed: any = F.y9(await readTrackBytes(trackId!));
const road: any = admitStationaryRoads(extractTrackRoute(parsed, "time-attack", {})).road;
const obsObjs = (parsed.root?.trackObjects ?? []).filter((o: any) => !itemGameOnly(o));
const manager = buildObstacleManager(obsObjs);
const frames: any[] = road.sections.flatMap((s: any) => s.frames);

const group = () => ({ name: "", matrixAutoUpdate: false, matrixWorldNeedsUpdate: false, add() { return undefined; } });
const world: any = createTrackWorld(MiniObstacleWorld as any, {
  resourceVersion: "p3553", trackId: "headless", sections: road.sections,
  firstSection: road.firstSection, lastSection: road.lastSection,
  roadIssues: [], deferredRoadTriangles: [], runtimeIssues: [],
  collisionTriangles: [], start: road.start, lapTarget: 2,
  railConfig: undefined, railCaptureDistance: 4,
} as any, group(), undefined, undefined, undefined, {
  makeGroup: group, p3553ObbQuery: D.Oo, legacyObbQuery: D.Oo,
  isRailDescriptor: (descriptor: unknown) => !!F.Ri(descriptor),
  movingDescriptorIssue: F.Fl,
  makeStaticSurface: () => ({ queryBest: () => Number.POSITIVE_INFINITY, buildHit: () => undefined, queryObb: () => [] }),
  makeMovingSurface: () => { throw new Error("moving road not wired"); },
  makeObstacleSurface: () => { throw new Error("obstacle not wired"); },
} as any);
world.physicsVersion = Number(physicsVersion);

const f32 = Math.fround;
const cell = new Float64Array(1), words = new Uint32Array(cell.buffer), bits = new BigUint64Array(cell.buffer);
const hex = (v: number | boolean): string => { cell[0] = Number(v); return bits[0]!.toString(16).padStart(16, "0"); };

class Digest {
  a = 2166136261; b = 0x9e3779b9;
  mix(value: number): void {
    let lo: number, hi: number;
    if (value !== value) { lo = 0; hi = 0x7ff80000; }
    else { cell[0] = value; lo = words[0]!; hi = words[1]!; }
    this.a = Math.imul(this.a ^ lo, 16777619); this.a = Math.imul(this.a ^ hi, 16777619);
    this.b = Math.imul(this.b ^ hi, 2246822519); this.b = Math.imul(this.b ^ lo, 3266489917);
  }
  vec(v: any): void { this.mix(v.x); this.mix(v.y); this.mix(v.z); }
}
const PRESS: Record<string, number> = { "hard-stop": 1, directional: 2 };

let now = 10_000;
manager.reset(10_000 + 2 * tickMs);
const outLines: string[] = [];
for (let k = 0; k < ticks; k++) {
  now += tickMs;
  if (k > 0 && k % 97 === 0) manager.reset(now + tickMs);
  const frame = frames[Math.floor(k / 3) % frames.length];
  const p = { x: frame.position.x, y: f32(frame.position.y + 0.5), z: frame.position.z };
  const values: (number | boolean)[] = [now];
  manager.run(world, now, () => {
    const down = world.rayQuery({ x: p.x, y: f32(p.y + 10), z: p.z }, { x: 0, y: -100, z: 0 }, false);
    values.push(down ? down.fraction : -1, down?.obstacleSource === true, down ? down.point.y : 0,
      down ? down.normal.y : 0, down ? down.surfaceVelocity.x : 0, down ? down.surfaceVelocity.y : 0, down ? down.surfaceVelocity.z : 0);
    const ahead = world.rayQuery({ x: p.x, y: f32(p.y + 1), z: p.z },
      { x: f32(frame.forward.x * 30), y: 0, z: f32(frame.forward.z * 30) }, true);
    values.push(ahead ? ahead.fraction : -1, ahead?.obstacleSource === true);
    const overlaps = world.queryObstacleObb({ center: { x: p.x, y: f32(p.y + 0.5), z: p.z },
      axes: [{ x: 1, y: 0, z: 0 }, { x: 0, y: 0, z: 1 }, { x: 0, y: 1, z: 0 }], halfExtents: [3, 3, 2] });
    const boxDigest = new Digest();
    for (const ov of overlaps) {
      boxDigest.vec(ov.normal); boxDigest.vec(ov.motion); boxDigest.mix(ov.velFactor);
      boxDigest.mix(PRESS[ov.pressMode as string] ?? 0);
    }
    values.push(overlaps.length, boxDigest.a >>> 0, boxDigest.b >>> 0);
    world.updateObstacles(now, p);
    world.registerObstaclePair(p);
    world.commitObstacleSnapshot();
  });
  const digest = new Digest();
  const tris = manager.snapshot();
  for (const t of tris) {
    digest.vec(t.a); digest.vec(t.b); digest.vec(t.c); digest.vec(t.normal); digest.vec(t.motion);
    digest.mix(t.velFactor);
  }
  values.push(tris.length, digest.a >>> 0, digest.b >>> 0, world.obstacleSurface?.triangles.length ?? 0);
  outLines.push(values.map(hex).join(" "));
}
writeFileSync(outPath!, outLines.join("\n"));
"""


class TestZeroUlpUpstreamJsParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client_dir, cls.site_dir = op.resolve_client_and_site_dirs()
        cls.node_exe = shutil.which("node")
        cls.oracle_mjs: Path | None = None
        has_esbuild = bool(cls.client_dir and (cls.client_dir / "node_modules" / "esbuild" / "package.json").is_file())
        has_packs = bool(cls.site_dir and (cls.site_dir / "p3553").is_dir())
        if cls.client_dir and cls.site_dir and cls.node_exe and has_esbuild and has_packs:
            # The imported JS physics can change even when this probe is unchanged.
            cache = tempfile.TemporaryDirectory()
            cls.addClassCleanup(cache.cleanup)
            tmp_ts = Path(cache.name) / "oracle.ts"
            out_mjs = Path(cache.name) / "oracle.mjs"
            tmp_ts.write_text(_JS_ORACLE_TRACE_TS.replace("__BENCH_DIR__", BENCH_DIR.as_posix()), "utf-8")
            subprocess.run(
                [cls.node_exe, str(BENCH_DIR / "build-research.mjs"), str(cls.client_dir),
                 str(tmp_ts), str(out_mjs)],
                cwd=str(BENCH_DIR), check=True, capture_output=True, text=True,
            )
            cls.oracle_mjs = out_mjs

    def test_v8_fdlibm_sin_cos_zero_ulp_vs_node_v8(self) -> None:
        if self.node_exe is None:
            self.skipTest("未找到 Node.js，请先安装 Node.js 22+ 或运行 setup_env.py 后执行 V8 fdlibm 0-ULP 对拍")
        # js_sin / js_cos reproduce what V8 returns on x86-64. An arm64 Node is built with fused multiply-add inside
        # the same fdlibm kernels, so about one call in 200 differs there by one unit in the last place
        # (measured for kart-native, see kart-native/src/jsmath.h).
        node_arch = subprocess.run(
            [self.node_exe, "-p", "process.arch"], check=True, capture_output=True, text=True
        ).stdout.strip()
        if node_arch != "x64":
            self.skipTest(
                f"本机 Node.js 是 {node_arch} 版：它的 Math.sin/cos 与 x86-64 版偶尔差 1 ULP，"
                "而 js_sin/js_cos 对拍的是 x86-64 结果；请用 x64 版 Node.js 运行这项逐位对拍"
            )
        angles = [
            0.0,
            -0.0,
            1e-12,
            -1e-12,
            0.25,
            0.7853981633974483,
            1.5707963267948966,
            3.141592653589793,
            -6.283185307179586,
            123.456789,
            -9876.54321,
            65432.109876,
        ]
        for k in range(1, 200):
            angles.append(float(k) * 0.37123456789 - 35.0)
        js_code = (
            "const a = JSON.parse(process.argv[1]);"
            "const b = new Float64Array(1), u = new BigUint64Array(b.buffer);"
            "const h = x => { b[0] = x; return u[0].toString(16).padStart(16, '0'); };"
            "console.log(JSON.stringify(a.map(x => [h(Math.sin(x)), h(Math.cos(x))])));"
        )
        proc = subprocess.run(
            [self.node_exe, "-e", js_code, json.dumps(angles)],
            check=True,
            capture_output=True,
            text=True,
        )
        js_pairs = json.loads(proc.stdout)
        for ang, (sin_hex, cos_hex) in zip(angles, js_pairs):
            self.assertEqual(op.f64_hex(op.js_sin(ang)), sin_hex, f"sin mismatch at {ang}")
            self.assertEqual(op.f64_hex(op.js_cos(ang)), cos_hex, f"cos mismatch at {ang}")

    def _assert_zero_ulp_track_trace(self, track_id: str, tick_ms: int, ticks: int, physics_version: int = 2) -> None:
        if self.oracle_mjs is None:
            self.skipTest(
                "缺少 Node.js / esbuild / site/p3553 游戏资源包；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
            )
        assert self.node_exe and self.site_dir and self.oracle_mjs

        with tempfile.TemporaryDirectory() as tmpd:
            out_txt = Path(tmpd) / "js_trace.txt"
            subprocess.run(
                [
                    self.node_exe,
                    str(self.oracle_mjs),
                    str(self.site_dir),
                    track_id,
                    str(tick_ms),
                    str(ticks),
                    str(out_txt),
                    str(physics_version),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            js_lines = [ln.strip().split(" ") for ln in out_txt.read_text("utf-8").splitlines() if ln.strip()]

        bundle = op.pack_track_obstacles(track_id)
        sim = op.CpuObstacleSimulator(bundle, num_envs=1, physics_version=physics_version)
        frames = bundle.rail_frames
        self.assertGreater(len(frames), 0)

        now = 10_000.0
        sim.reset(10_000.0 + 2.0 * tick_ms, env_id=0)
        obb_axes = [(1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)]
        obb_he = (3.0, 3.0, 2.0)

        self.assertEqual(len(js_lines), ticks)
        for k in range(ticks):
            now += float(tick_ms)
            if k > 0 and k % 97 == 0:
                sim.reset(now + float(tick_ms), env_id=0)
            fr = frames[(k // 3) % len(frames)]
            px = float(fr["position"][0])
            py = op.f32(float(fr["position"][1]) + 0.5)
            pz = float(fr["position"][2])
            fx = float(fr["forward"][0])
            fz = float(fr["forward"][2])

            down = sim.query_ray((px, op.f32(py + 10.0), pz), (0.0, -100.0, 0.0), False, None, env_id=0)
            ahead = sim.query_ray(
                (px, op.f32(py + 1.0), pz),
                (op.f32(fx * 30.0), 0.0, op.f32(fz * 30.0)),
                True,
                None,
                env_id=0,
            )
            ov_cnt, ov_ha, ov_hb = sim.digest_obb_overlaps(
                (px, op.f32(py + 0.5), pz), obb_axes, obb_he, env_id=0
            )
            sim.step_tick(now, (px, py, pz), env_id=0)
            tri_cnt, d_ha, d_hb = sim.digest_current_triangles(env_id=0)
            surf_cnt = int(sim.state.committed_tri_count[0])

            py_vals = [
                now,
                down["fraction"] if down else -1.0,
                bool(down and down["obstacleSource"]),
                down["point"][1] if down else 0.0,
                down["normal"][1] if down else 0.0,
                down["surfaceVelocity"][0] if down else 0.0,
                down["surfaceVelocity"][1] if down else 0.0,
                down["surfaceVelocity"][2] if down else 0.0,
                ahead["fraction"] if ahead else -1.0,
                bool(ahead and ahead["obstacleSource"]),
                float(ov_cnt),
                float(ov_ha),
                float(ov_hb),
                float(tri_cnt),
                float(d_ha),
                float(d_hb),
                float(surf_cnt),
            ]
            py_hex = [op.f64_hex(v) for v in py_vals]
            self.assertEqual(
                py_hex,
                js_lines[k],
                f"0-ULP mismatch on {track_id} (dt={tick_ms}ms) at tick k={k}",
            )

    def test_zero_ulp_parity_across_real_tracks_at_16ms_and_8ms(self) -> None:
        # `brodi_R02`: 21 obstacles (19 directional crushers + rotating + 8-pair cap + throttle)
        # `beach_R01`: multi-node hierarchies + 18 PRS tracks
        # `factory_I07`: 21 obstacles + composite Euler type-4 cubic Hermite & quaternion tracks
        self._assert_zero_ulp_track_trace("brodi_R02", tick_ms=16, ticks=160)
        self._assert_zero_ulp_track_trace("brodi_R02", tick_ms=8, ticks=160)
        self._assert_zero_ulp_track_trace("brodi_R02", tick_ms=8, ticks=80, physics_version=1)
        self._assert_zero_ulp_track_trace("beach_R01", tick_ms=16, ticks=160)
        self._assert_zero_ulp_track_trace("factory_I07", tick_ms=8, ticks=160)


class TestCollisionRailPadAndTriggerPhysics(unittest.TestCase):
    def test_kart_obstacle_wall_recoil_hard_press_and_directional_crusher(self) -> None:
        # Synthetic track with 2 controllable obstacles: a wall gate and a press100 crusher
        raw_scene = {
            "trackId": "test_collision",
            "startObstaclePhaseMs": 464.0,
            "movingRoad": False,
            "unsupportedReasons": [],
            "descriptors": [],
            "staticTriDesc": [],
            "railTriCount": 0,
            "firstSection": 0,
            "hasRailCaptureDistance": False,
            "railCaptureDistance": 0.0,
            "hasRailConfig": False,
            "railRecords": [],
            "defaultRailConfig": None,
            "sections": [],
            "obstacles": [
                {
                    "velFactor": 1.0,
                    "pressMode": op.KART_OBS_PRESS_NONE,
                    "markers": ["ob"],
                    "tracks": [],
                    "nodes": [
                        {
                            "parent": -1,
                            "prs": -1,
                            "position": [0.0, 0.0, 0.0],
                            "scale": [1.0, 1.0, 1.0],
                            "basis": [1, 0, 0, 0, 1, 0, 0, 0, 1],
                        }
                    ],
                    # Vertical wall facing -Z at z=1.0 (normal = (0, 0, -1) opposing approaching +Z kart)
                    "bindings": [
                        {"state": 0, "node": 0, "a": [-2.0, -1.0, 0.0], "b": [2.0, -1.0, 3.0], "c": [2.0, -1.0, 0.0]},
                        {"state": 0, "node": 0, "a": [-2.0, -1.0, 0.0], "b": [-2.0, -1.0, 3.0], "c": [2.0, -1.0, 3.0]},
                    ],
                },
                {
                    "velFactor": 1.0,
                    "pressMode": op.KART_OBS_PRESS_HARD_STOP,
                    "markers": ["ob", "press100"],
                    "tracks": [],
                    "nodes": [
                        {
                            "parent": -1,
                            "prs": -1,
                            "position": [20.0, 0.0, 0.0],
                            "scale": [1.0, 1.0, 1.0],
                            "basis": [1, 0, 0, 0, 1, 0, 0, 0, 1],
                        }
                    ],
                    "bindings": [
                        {"state": 1, "node": 0, "a": [-2.0, -1.0, 0.0], "b": [2.0, -1.0, 3.0], "c": [2.0, -1.0, 0.0]},
                    ],
                },
            ],
            "triggers": [],
        }
        bundle = op.pack_raw_scene_dict(raw_scene)
        sim = op.CpuObstacleSimulator(bundle, num_envs=1)
        sim.reset(16.0)
        sim.step_tick(32.0, (0.0, 0.5, 0.5))

        # 1. Ordinary low-normal wall obstacle hit -> wall recoil + drift gauge preserve + reset timer
        kart = op.make_default_kart_state()
        kart["pos"] = (0.0, 0.0, 0.4)
        kart["vel"] = (2.0, 0.0, 25.0)
        kart["pending_gauge"] = 1000.0
        hit = sim.resolve_kart_collision(kart, dt_s=0.002)
        self.assertTrue(hit)
        self.assertEqual(int(kart["giant_obstacle_low_hit"]), 1)
        self.assertEqual(int(kart["collision_motion_hit"]), 1)
        self.assertLess(float(kart["vel"][2]), 0.0)
        self.assertEqual(float(kart["pending_gauge"]), 500.0)
        self.assertEqual(int(kart["wall_gauge_window_triggered"]), 1)

        # Accumulate > 0.4s continuous obstacle contact -> `automatic_reset_request`
        for _ in range(205):
            kart["vel"] = (0.0, 0.0, 10.0)
            sim.resolve_kart_collision(kart, dt_s=0.002)
        self.assertEqual(int(kart["automatic_reset_request"]), 1)

        # 2. `press100` hard-stop crusher -> zeros velocity, sets 500ms suppression & latch
        sim.step_tick(48.0, (20.0, 0.5, 0.5))
        kart2 = op.make_default_kart_state()
        kart2["pos"] = (20.0, 0.0, 0.4)
        kart2["vel"] = (0.0, 0.0, 30.0)
        kart2["ang_vel"] = (0.5, 1.2, -0.3)
        sim.resolve_kart_collision(kart2, dt_s=0.002)
        self.assertEqual(tuple(float(v) for v in kart2["vel"]), (0.0, 0.0, 0.0))
        self.assertEqual(tuple(float(v) for v in kart2["ang_vel"]), (0.0, 0.0, 0.0))
        self.assertEqual(int(kart2["obstacle_suppression_latch"]), 1)
        self.assertEqual(int(kart2["press_protected_1c0"]), 1)
        self.assertEqual(float(kart2["obstacle_suppression_rem_ms"]), 500.0)

        # While latched, subsequent obstacle OBB queries are suppressed; after 500ms latch clears
        self.assertFalse(sim.resolve_kart_collision(kart2, dt_s=0.002))
        sim.advance_suppression(kart2, 500.0)
        self.assertEqual(int(kart2["obstacle_suppression_latch"]), 0)
        self.assertEqual(int(kart2["press_protected_1c0"]), 0)
        self.assertEqual(int(kart2["visual_scale_restore_pending"]), 1)

    def test_boost_jump_and_charge_pad_consumers(self) -> None:
        raw_scene = {
            "trackId": "test_pads",
            "startObstaclePhaseMs": 464.0,
            "movingRoad": False,
            "unsupportedReasons": [],
            "descriptors": [
                {"index": 0, "surface": "BS2.5", "rail": "", "triCount": 4},
                {"index": 1, "surface": "JM1.2/2.0", "rail": "", "triCount": 2},
                {"index": 2, "surface": "DJ10/20/15", "rail": "", "triCount": 2},
                {"index": 3, "surface": "bcharge", "rail": "", "triCount": 2},
            ],
            "staticTriDesc": [0, 1, 2, 3],
            "railTriCount": 0,
            "firstSection": 0,
            "hasRailCaptureDistance": False,
            "railCaptureDistance": 0.0,
            "hasRailConfig": False,
            "railRecords": [],
            "defaultRailConfig": None,
            "sections": [],
            "obstacles": [],
            "triggers": [],
        }
        bundle = op.pack_raw_scene_dict(raw_scene)
        self.assertTrue(bundle.has_pads)
        sim = op.CpuObstacleSimulator(bundle)
        kart = op.make_default_kart_state()
        kart["vel"] = (0.0, 0.0, 20.0)
        kart["wheels_aux_dir"] = (0.0, 0.0, 1.0)

        # BS2.5 -> forward boost force along auxiliaryDirection
        force_bs = sim.apply_pad_consumer(0, kart, dt_s=0.002)
        self.assertGreater(force_bs[2], 10000.0)
        self.assertEqual(int(kart["road_action_code"]), 13)

        # JM1.2/2.0 -> vertical + directional jump impulse + 0.3s cooldown
        sim.apply_pad_consumer(1, kart, dt_s=0.002)
        self.assertGreater(float(kart["vel"][1]), 20.0)
        self.assertAlmostEqual(float(kart["road_cooldown"]), float(np.float32(0.3)), places=6)

        # DJ10/20/15 (after cooldown expires) -> sets velocity `(10, 15, -20)`
        kart["road_cooldown"] = 0.0
        sim.apply_pad_consumer(2, kart, dt_s=0.002)
        self.assertEqual(tuple(float(v) for v in kart["vel"]), (10.0, 15.0, -20.0))

        # bcharge -> adds 1.6 committed gauge
        sim.apply_pad_consumer(3, kart, dt_s=0.002)
        self.assertAlmostEqual(float(kart["committed_gauge"]), float(np.float32(1.6)), places=6)

    def test_3d_rail_state_machine_capture_cruise_and_exit_on_real_track(self) -> None:
        client_dir, site_dir = op.resolve_client_and_site_dirs()
        if not (
            shutil.which("node")
            and client_dir
            and site_dir
            and (site_dir / "p3553").is_dir()
            and (client_dir / "node_modules" / "esbuild" / "package.json").is_file()
        ):
            self.skipTest(
                "缺少游戏赛道资源包（site/p3553）、esbuild 或 Node.js；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
            )
        bundle = op.pack_track_obstacles("beach_R03")
        self.assertTrue(bundle.has_rails)
        sim = op.CpuObstacleSimulator(bundle, num_envs=1)
        sim.reset(16.0)

        # Find a rail section and a rail pad descriptor on `beach_R03`
        rail_sec_idx = next(
            i for i in range(bundle.num_rail_sections)
            if int(bundle.rail_sections[i]["surface_includes_rail"]) != 0
        )
        rail_pad_idx = next(
            i for i in range(bundle.num_pad_consumers)
            if int(bundle.pad_consumers[i]["rail_cfg_idx"]) >= 0
        )
        non_rail_pad_idx = next(
            (i for i in range(bundle.num_pad_consumers) if int(bundle.pad_consumers[i]["rail_cfg_idx"]) < 0),
            -1,
        )
        f0 = bundle.rail_frames[int(bundle.rail_sections[rail_sec_idx]["frame_start"])]

        kart = op.make_default_kart_state()
        kart["pos"] = (float(f0["position"][0]), float(f0["position"][1]), float(f0["position"][2]))
        kart["vel"] = (
            float(f0["forward"][0]) * 40.0,
            float(f0["forward"][1]) * 40.0,
            float(f0["forward"][2]) * 40.0,
        )
        kart["body_speed"] = 40.0
        kart["local_forward_speed"] = 40.0
        kart["local_right_speed"] = 0.0
        kart["wheels_rail_contact_pad_idx"] = rail_pad_idx
        kart["wheels_road_pad_idx"] = rail_pad_idx
        sim.state.rail_states[0]["route_section"] = rail_sec_idx

        # Mode 0 -> Mode 1 (capture wait) on first rail contact
        sim.step_rail_substep(kart, dt_s=0.002)
        self.assertEqual(int(sim.state.rail_states[0]["motion_mode"]), op.KART_RAIL_MODE_CAPTURE_WAIT)

        # Advance past 10ms capture delay -> Mode 2 (locked entry) -> Mode 3 (locked cruise)
        modes_visited = {int(sim.state.rail_states[0]["motion_mode"])}
        for _ in range(150):
            sim.step_rail_substep(kart, dt_s=0.002, forward=1.0)
            modes_visited.add(int(sim.state.rail_states[0]["motion_mode"]))
        self.assertIn(op.KART_RAIL_MODE_LOCKED_ENTRY, modes_visited)
        self.assertIn(op.KART_RAIL_MODE_LOCKED_CRUISE, modes_visited)

        # Advance onto a non-rail route section -> Mode 6 release + 600000 lift force -> Mode 0 road
        non_rail_sec = next(
            i for i in range(bundle.num_rail_sections)
            if int(bundle.rail_sections[i]["surface_includes_rail"]) == 0
            and int(bundle.rail_sections[i]["frame_count"]) >= 2
        )
        nf0 = bundle.rail_frames[int(bundle.rail_sections[non_rail_sec]["frame_start"])]
        sim.state.rail_states[0]["route_section"] = non_rail_sec
        kart["pos"] = (float(nf0["position"][0]), float(nf0["position"][1]), float(nf0["position"][2]))
        sim.step_rail_substep(kart, dt_s=0.002)
        self.assertEqual(int(sim.state.rail_states[0]["motion_mode"]), op.KART_RAIL_MODE_RELEASE_6)
        self.assertEqual(float(kart["staged_ext_force"][1]), 600000.0)

        if non_rail_pad_idx >= 0:
            kart["wheels_rail_contact_pad_idx"] = -1
            kart["wheels_road_pad_idx"] = non_rail_pad_idx
            for _ in range(60):
                sim.step_rail_substep(kart, dt_s=0.002)
            self.assertEqual(int(sim.state.rail_states[0]["motion_mode"]), op.KART_RAIL_MODE_ROAD)

    def test_dynamic_event_trigger_scale_gravity_and_3000ms_rearm_latch(self) -> None:
        raw_scene = {
            "trackId": "test_triggers",
            "startObstaclePhaseMs": 464.0,
            "movingRoad": False,
            "unsupportedReasons": [],
            "descriptors": [],
            "staticTriDesc": [],
            "railTriCount": 0,
            "firstSection": 0,
            "hasRailCaptureDistance": False,
            "railCaptureDistance": 0.0,
            "hasRailConfig": False,
            "railRecords": [],
            "defaultRailConfig": None,
            "sections": [],
            "obstacles": [],
            "triggers": [
                {
                    "hasScale": 1,
                    "scalePercent": 180.0,
                    "hasGravity": 1,
                    "gravityDivisor": 3.0,
                    "tracks": [],
                    "nodes": [
                        {
                            "parent": -1,
                            "prs": -1,
                            "position": [0.0, 0.0, 0.0],
                            "scale": [1.0, 1.0, 1.0],
                            "basis": [1, 0, 0, 0, 1, 0, 0, 0, 1],
                        }
                    ],
                    "bindings": [
                        {"nodeIdx": 0, "a": [-3.0, 0.0, 0.0], "b": [3.0, 0.0, 0.0], "c": [0.0, 0.0, 4.0]},
                    ],
                    "points": [
                        {"nodeIdx": 0, "pos": [-3.0, 0.0, 0.0]},
                        {"nodeIdx": 0, "pos": [3.0, 0.0, 0.0]},
                        {"nodeIdx": 0, "pos": [0.0, 0.0, 4.0]},
                    ],
                }
            ],
        }
        bundle = op.pack_raw_scene_dict(raw_scene)
        self.assertTrue(bundle.has_triggers)
        sim = op.CpuObstacleSimulator(bundle, num_envs=1)
        sim.reset(1000.0)
        sim.step_tick(1016.0, (0.0, 0.5, 0.0))

        kart = op.make_default_kart_state()
        kart["current_update_ms"] = 1016.0
        kart["pos"] = (0.0, 0.0, 0.0)
        kart["vel"] = (0.0, 0.0, 40.0)
        kart["ang_vel"] = (0.0, 5.0, 0.0)

        # First overlap fires trigger: scale -> 1.8, gravity_divisor -> 3.0, vel /= 4, ang_vel /= 5
        fired = sim.resolve_dynamic_triggers(kart)
        self.assertEqual(fired, 1)
        self.assertEqual(int(kart["event_scale_mode"]), 1)
        self.assertAlmostEqual(float(kart["event_scale_target"][0]), float(np.float32(1.8)), places=6)
        self.assertEqual(float(kart["gravity_divisor"]), 3.0)
        self.assertEqual(float(kart["vel"][2]), 10.0)
        self.assertEqual(float(kart["ang_vel"][1]), 1.0)

        # Immediate re-overlap before 3000ms rearm does NOT fire
        kart["current_update_ms"] = 2500.0
        self.assertEqual(sim.resolve_dynamic_triggers(kart), 0)

        # Move away after >= 3000ms to rearm latch, then re-enter -> fires a second time!
        kart["pos"] = (50.0, 0.0, 50.0)
        kart["current_update_ms"] = 4100.0
        self.assertEqual(sim.resolve_dynamic_triggers(kart), 0)
        self.assertEqual(int(sim.state.trigger_states[0, 0]["armed"]), 1)

        kart["pos"] = (0.0, 0.0, 0.0)
        kart["current_update_ms"] = 4116.0
        self.assertEqual(sim.resolve_dynamic_triggers(kart), 1)
        self.assertEqual(int(sim.state.trigger_states[0, 0]["fire_count"]), 2)


if __name__ == "__main__":
    unittest.main()
