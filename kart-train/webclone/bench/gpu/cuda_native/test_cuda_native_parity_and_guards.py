"""CPU-only parity and guard regressions for CUDA Native (never builds/launches CUDA)."""
from __future__ import annotations

import importlib.util
import os
import re
import sys
import unittest
import warnings
from pathlib import Path
from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch

os.environ["CUDA_VISIBLE_DEVICES"] = ""
ROOT = Path(__file__).resolve().parent
for _p in (ROOT, ROOT.parent.parent.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import numpy as np
import torch
import obstacles_pack as op

# The imports under this guard pull in triton, which has no macOS wheel. Without it the tests are skipped
# instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)
if _HAS_TRITON:
    import loader
    import orchestrator


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _function_body(source: str, signature: str) -> str:
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 1
    for pos in range(opening + 1, len(source)):
        if source[pos] == "{":
            depth += 1
        elif source[pos] == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:pos]
    raise AssertionError(f"unclosed function body: {signature}")


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class FloorGridAbsNormalTests(unittest.TestCase):
    def test_fast_and_fallback_match_at_abs_normal_boundaries_and_nan(self):
        cut = np.float32(loader.WALL_NORMAL_Y_F32)
        vals = np.array([
            1.0, -1.0,
            np.nextafter(cut, np.float32(-np.inf)), cut,
            np.nextafter(cut, np.float32(np.inf)),
            np.nextafter(-cut, np.float32(-np.inf)), -cut,
            np.nextafter(-cut, np.float32(np.inf)), 0.0, np.nan,
        ], dtype=np.float32)
        items = np.arange(vals.size, dtype=np.int32)
        fast_off = np.arange(vals.size + 1, dtype=np.int32)
        fallback_items = np.concatenate((np.array([-1], dtype=np.int32), items))
        slow_off = np.arange(1, vals.size + 2, dtype=np.int32)
        fast = loader.build_floor_grid(torch.from_numpy(fast_off), torch.from_numpy(items), torch.from_numpy(vals), vals.size, 1, 1)
        fallback = loader.build_floor_grid(torch.from_numpy(slow_off), torch.from_numpy(fallback_items), torch.from_numpy(vals), vals.size, 1, 1)
        expected = np.arange(vals.size, dtype=np.int32)[~(np.abs(vals) < cut)]
        np.testing.assert_array_equal(fast[1].numpy()[:expected.size], expected)
        np.testing.assert_array_equal(fallback[1].numpy()[:expected.size], expected)
        self.assertEqual(int(fast[0][-1]), expected.size)
        self.assertEqual(int(fallback[0][-1]), expected.size)


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class SchedulingAndSourceContracts(unittest.TestCase):
    def test_six_physical_launchers_dispatch_obstacle_templates(self):
        source = _read("kart_megakernel.cu")
        static_dispatch = (
            ("launch_kart_step_ordered_events", "kart_step_ordered_events_kernel"),
            ("launch_kart_step_want_keys", "kart_step_want_keys_kernel"),
            ("launch_kart_rollout_want_keys_k", "kart_rollout_want_keys_k_kernel"),
            ("launch_kart_rollout_macro_k", "kart_rollout_macro_k_kernel"),
            ("launch_kart_v22_step_1x8ms", "kart_v22_step_1x8ms_kernel"),
            ("launch_kart_v22_step_2x8ms", "kart_v22_step_2x8ms_kernel"),
        )
        for name, kernel in static_dispatch:
            with self.subTest(launcher=name):
                body = _function_body(source, f"void {name}(")
                self.assertIn("scene.has_obstacles != 0u && env.has_obstacles != 0u", body)
                self.assertRegex(body, rf"{name}_obstacles\(")
                self.assertIn(f"{kernel}<true, false>", body)
                self.assertIn(f"{kernel}<false, false>", body)
        step_tu = _read("kart_megakernel_obs_step.cu")
        rollout_tu = _read("kart_megakernel_obs_rollout.cu")
        for kernel in ("kart_step_ordered_events_kernel", "kart_step_want_keys_kernel", "kart_v22_step_1x8ms_kernel", "kart_v22_step_2x8ms_kernel"):
            self.assertRegex(step_tu, rf"{kernel}<false, true>")
        for kernel in ("kart_rollout_want_keys_k_kernel", "kart_rollout_macro_k_kernel"):
            self.assertRegex(rollout_tu, rf"{kernel}<false, true>")
        self.assertNotRegex(source, r"kart_(?:step|rollout|v22).*kernel<(?:true|false),\s*true")

    def test_obs_cuda_translation_units_are_registered_and_fingerprinted(self):
        loader_src = _read("loader.py")
        for source in ("kart_megakernel_obs_step.cu", "kart_megakernel_obs_rollout.cu"):
            self.assertIn(f'CUDA_NATIVE_DIR / "{source}"', loader_src)
        self.assertIn("for p in _iter_native_source_files(root)", loader_src)
        header = _read("kart_megakernel.h")
        for launcher in (
            "launch_kart_step_ordered_events_obstacles", "launch_kart_step_want_keys_obstacles",
            "launch_kart_v22_step_1x8ms_obstacles", "launch_kart_v22_step_2x8ms_obstacles",
            "launch_kart_rollout_want_keys_k_obstacles", "launch_kart_rollout_macro_k_obstacles",
        ):
            self.assertIn(launcher, header)
        v22 = _read("kernels/simulation_step.cuh")
        self.assertNotIn("typename WkT", v22)
        self.assertIn("bool wk_is_u8", v22)
        self.assertIn("wk_is_u8 ? static_cast<int32_t>(wk0_u8", v22)
        self.assertIn("wk_is_u8 ? static_cast<int32_t>(wk1_u8", v22)
        self.assertIn("_source_fingerprint_groups", loader_src)
        self.assertIn("core_hash", loader_src)
        self.assertIn("obstacle_hash", loader_src)
        self.assertIn("clone_outputs: bool = False", loader_src)

    def test_obstacle_hooks_are_implemented_and_tensors_are_pinned(self):
        physics = _read("kernels/physics_step.cuh")
        collision = _read("kernels/collision.cuh")
        hooks = (
            (physics, "obstacle_before_frame_hook("),
            (physics, "obstacle_after_frame_hook("),
            (physics, "obstacle_rail_motion_hook("),
            (collision, "obstacle_ray_query_hook("),
            (collision, "obstacle_obb_collision_hook("),
        )
        for source, signature in hooks:
            with self.subTest(hook=signature):
                body = _function_body(source, signature)
                code = re.sub(r"/\*.*?\*/|//[^\n]*", "", body, flags=re.S).strip()
                self.assertTrue(code, f"empty obstacle hook: {signature}")
        self.assertIn("pinned_tensors_", _read("kart_cuda_ext.cpp"))

    def test_rail_motion_hook_is_wired_to_native_dynamics_and_snapshot_state(self):
        physics = _read("kernels/physics_step.cuh")
        obstacles = _read("kernels/obstacles.cuh")
        loader_src = _read("loader.py")
        orch = _read("orchestrator.py")
        self.assertIn("obs_apply_vehicle_rail_dynamics", obstacles)
        self.assertIn("obs_integrate_vehicle_rail_basis", obstacles)
        self.assertIn("rail_full", physics)
        self.assertIn("full_physics", physics)
        self.assertIn("dynamic_state_tensors", loader_src)
        self.assertIn("_snapshot_extra_tensors", orch)

    def test_interval_validation_and_default_are_wired(self):
        py = _read("orchestrator.py")
        cpp = _read("search_orchestrator.h")
        ext = _read("kart_cuda_ext.cpp")
        self.assertGreaterEqual(py.count("early_stop_check_interval: int = 1"), 2)
        self.assertGreaterEqual(py.count('raise ValueError("early_stop_check_interval must be >= 0")'), 2)
        self.assertGreaterEqual(cpp.count("early_stop_check_interval = 1"), 2)
        self.assertGreaterEqual(cpp.count("early_stop_check_interval >= 0"), 2)
        self.assertGreaterEqual(ext.count('py::arg("early_stop_check_interval") = 1'), 2)
        self.assertIn("early_stop_check_interval == 1", cpp)
        self.assertIn("early_stop_check_interval > 1", cpp)

    def test_native_attach_diagnostic_and_strict_mode_contract(self):
        orch = _read("orchestrator.py")
        self.assertIn("last_attach_error: str | None", orch)
        self.assertIn("warnings.warn(self.last_attach_error", orch)
        self.assertIn("if self.strict_native:", orch)

    def test_grid_traversal_has_no_small_candidate_caps_or_local_hit_array(self):
        state = _read("kernels/state_layout.cuh")
        collision = _read("kernels/collision.cuh")
        physics = _read("kernels/physics_step.cuh")
        self.assertNotIn("visited < MAX_RAY_CELLS", collision)
        self.assertNotIn("o_visited < MAX_OBB_CELLS", physics)
        self.assertNotIn("hit_tris[MAX_OBB_HITS]", physics)
        self.assertNotRegex(physics, r"\b(?:int|float|double)\s+\w+\s*\[\s*[A-Za-z_]\w*\s*\]")
        self.assertIn("__dsqrt_rn", _read("kernels/route_step.cuh"))
        self.assertIn('#include "kernels/obstacles.cuh"', _read("kart_megakernel.cu"))
        self.assertIn("void obstacle_before_frame_hook", _read("kernels/physics_step.cuh"))
        self.assertIn("void obstacle_after_frame_hook", _read("kernels/physics_step.cuh"))
        self.assertIn("void obstacle_rail_motion_hook", _read("kernels/physics_step.cuh"))
        self.assertIn("void obstacle_ray_query_hook", collision)
        self.assertIn("void obstacle_obb_collision_hook", collision)

    def test_tie_break_and_build_flags_are_explicit(self):
        collision = _read("kernels/collision.cuh")
        self.assertRegex(collision, r"if\s*\(t\s*<=\s*best\)")
        self.assertIn("__fsqrt_rn", _read("kernels/ieee_math.cuh"))
        loader_src = _read("loader.py")
        self.assertIn("--fmad=false", loader_src)
        self.assertNotRegex(loader_src, r"(?m)^\s*['\"]--use_fast_math['\"]")


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class AuditFeatureCpuContracts(unittest.TestCase):
    def test_rail_pack_and_kernel_match_client_dynamics_contract(self):
        repo_root = ROOT.parents[4]
        client = (repo_root / "client/src/driving/rail-dynamics.ts").read_text(encoding="utf-8")
        pack = _read("obstacles_pack.py")
        loader_src = _read("loader.py")
        extension = _read("kart_cuda_ext.cpp")
        physics = _read("kernels/physics_step.cuh")
        obstacle = _read("kernels/obstacles.cuh")

        for token in ("railRecords", "defaultRailConfig", "sections", "frames", "railCaptureDistance"):
            self.assertIn(token, pack)
        for token in ("obs_rail_configs", "obs_rail_sections", "obs_rail_frames", "obs_rail_states"):
            self.assertIn(token, extension)
        self.assertIn("to_cuda_native_dict", pack)
        self.assertIn("_obstacle_env_bindings", loader_src)
        for token in ("produceRailFrame", "boundedSpeed", "config.accelFactor", "gravityFactor", "railRelativeOrientation"):
            self.assertIn(token, client)
        for token in ("obs_produce_vehicle_rail_frame", "bounded_speed", "cfg.accel_factor", "cfg.gravity_factor", "rail_rel_orient"):
            self.assertIn(token, obstacle)
        self.assertIn("obs_apply_vehicle_rail_dynamics", physics)
        self.assertIn("obs_update_route_sections", physics)
        self.assertIn("obs_return_vehicle_to_road", physics)
        self.assertIn("obs_integrate_vehicle_rail_basis", physics)
        self.assertIn("set_fbit(st.f_bits, 27, true)", physics)
        self.assertIn("st.n6_tg_chg = static_cast<float>(kart.team_gauge_charge)", physics)
        self.assertIn("st.n21_last_pending = static_cast<float>(kart.last_committed_pending)", physics)
        self.assertIn("set_fbit(st.f_bits, 4, kart.drift_gauge_window != 0)", physics)
        self.assertIn("if constexpr (HAS_OBSTACLES)", physics)
        self.assertIn("scene.obstacles_scene.num_rail_sections <= 0", physics)

    def test_all_context_obstacle_pointers_use_uint8_storage_on_real_packs(self):
        cpp = _read("kart_cuda_ext.cpp")
        pointer_names = re.findall(
            r'req_obstacle_(?:mut_)?ptr<[^>]+>\(\s*(?:scene_d|env_d),\s*"(obs_[^"]+)"',
            cpp,
        )
        self.assertEqual(len(pointer_names), 32)
        self.assertEqual(len(set(pointer_names)), 32)

        client_dir, site_dir = op.resolve_client_and_site_dirs()
        has_packs = bool(
            client_dir
            and site_dir
            and (site_dir / "p3553").is_dir()
            and (client_dir / "node_modules" / "esbuild" / "package.json").is_file()
        )
        if not has_packs:
            self.skipTest(
                "缺少游戏赛道资源包（site/p3553）或 esbuild；请先运行 python kart-train/webclone/setup_env.py 准备游戏资源"
            )
        for track_id in ("abyss_I01", "beach_R03"):
            with self.subTest(track_id=track_id):
                bundle = op.pack_track_obstacles(track_id)
                scene_tensors = bundle.to_cuda_native_dict("cpu")
                batch = 2
                env_state = bundle.allocate_env_state(batch)
                abi_state = env_state.to_torch("cpu", abi_storage=True)
                env_tensors = env_state.to_cuda_native_dict("cpu")
                all_tensors = {**scene_tensors, **env_tensors}
                self.assertTrue(bundle.has_rails if track_id == "beach_R03" else bundle.has_moving_obstacles)

                for name in pointer_names:
                    with self.subTest(tensor=name):
                        tensor = all_tensors[name]
                        self.assertIsInstance(tensor, torch.Tensor)
                        self.assertEqual(tensor.dtype, torch.uint8)
                        self.assertTrue(tensor.is_contiguous())

                engine = object.__new__(loader.CudaNativeEngine)
                engine.envs = batch
                engine._obstacle_env_bindings = env_tensors
                dynamic_tensors = engine.dynamic_state_tensors()
                node_matrices = dynamic_tensors["obs_node_matrices"]
                self.assertEqual(abi_state["node_matrices"].dtype, torch.uint8)
                self.assertEqual(
                    tuple(node_matrices.shape),
                    (batch, max(1, bundle.num_nodes), 16 * 8),
                )
                self.assertEqual(node_matrices.numel(), batch * max(1, bundle.num_nodes) * 16 * 8)
                self.assertEqual(int(node_matrices.data_ptr()) % 8, 0)

                snapshot = orchestrator.SnapshotBank(
                    row_major_items=[("obs_node_matrices", node_matrices)],
                    envs=batch,
                    force_cpu_fallback=True,
                )
                saved = snapshot.save()
                original = node_matrices.clone()
                node_matrices.fill_(0xA5)
                snapshot.restore(saved)
                self.assertTrue(torch.equal(node_matrices, original))

                # The float pool is a numeric double tensor, not a POD byte view.
                self.assertEqual(scene_tensors["obs_prs_f64_pool"].dtype, torch.float64)

    def test_targeted_hashes_isolate_obstacle_tu_changes(self):
        class Source:
            def __init__(self, name, data):
                self.name = name
                self.data = data

            def relative_to(self, _root):
                return PurePosixPath(self.name)

            def read_bytes(self):
                return self.data

        core = Source("kart_megakernel.cu", b"core")
        obstacle = Source("kart_megakernel_obs_step.cu", b"obstacle-a")
        files = [core, obstacle]
        with patch.object(loader, "_iter_native_source_files", return_value=files):
            full_a, core_a, obstacle_a = loader._source_fingerprint_groups(ROOT)
            obstacle.data = b"obstacle-b"
            full_b, core_b, obstacle_b = loader._source_fingerprint_groups(ROOT)
            self.assertNotEqual(full_a, full_b)
            self.assertEqual(core_a, core_b)
            self.assertNotEqual(obstacle_a, obstacle_b)
        self.assertIn('resolve_build_dir(sm, "incremental"', _read("loader.py"))
        self.assertIn('mod_name = f"kart_cuda_native_sm{sm}"', _read("loader.py"))

    def test_dynamic_map_state_is_snapshotted_and_restored_on_cpu(self):
        engine = object.__new__(loader.CudaNativeEngine)
        engine.envs = 2
        engine._obstacle_env_bindings = {
            "obs_rail_states": torch.arange(16, dtype=torch.uint8).reshape(2, 8),
            "obs_trigger_states": torch.arange(8, dtype=torch.uint8).reshape(2, 4),
            "obs_moving_road_tris": torch.arange(2 * 96, dtype=torch.uint8).reshape(2, 96),
            "obs_moving_road_bind_states": torch.arange(2 * 104, dtype=torch.uint8).reshape(2, 104),
            "obs_moving_road_last_update_ms": torch.tensor([8.0, 16.0], dtype=torch.float64),
        }
        rail_before = engine._obstacle_env_bindings["obs_rail_states"].clone()
        trigger_before = engine._obstacle_env_bindings["obs_trigger_states"].clone()
        road_before = {name: value.clone() for name, value in engine._obstacle_env_bindings.items()
                       if name.startswith("obs_moving_road_")}
        holder = object.__new__(orchestrator.CudaSearchOrchestrator)
        holder._native_engine = engine
        extras = orchestrator.CudaSearchOrchestrator._snapshot_extra_tensors(holder)
        env = SimpleNamespace(envs=2, device=torch.device("cpu"), pos_lo=torch.zeros((2, 3)))
        bank = orchestrator.SnapshotBank(env, extra_tensors=extras, force_cpu_fallback=True)
        snapshot = bank.save()
        engine._obstacle_env_bindings["obs_rail_states"].fill_(0)
        engine._obstacle_env_bindings["obs_trigger_states"].fill_(0)
        for name in road_before:
            engine._obstacle_env_bindings[name].zero_()
        bank.restore(snapshot)
        self.assertTrue(torch.equal(engine._obstacle_env_bindings["obs_rail_states"], rail_before))
        self.assertTrue(torch.equal(engine._obstacle_env_bindings["obs_trigger_states"], trigger_before))
        for name, expected in road_before.items():
            self.assertTrue(torch.equal(engine._obstacle_env_bindings[name], expected))
            if expected.dtype == torch.float64:
                self.assertEqual(float(torch.max(torch.abs(engine._obstacle_env_bindings[name] - expected))), 0.0)
        self.assertIn("KartSnapshotBank(\n                [t for _, t in self._items]", _read("orchestrator.py"))

    def test_warp_state_uint8_snapshot_round_trip_is_bit_exact(self):
        engine = object.__new__(loader.CudaNativeEngine)
        engine.envs = 2
        states = torch.arange(176, dtype=torch.uint8).reshape(2, 88)
        engine._obstacle_env_bindings = {"obs_warp_states": states}
        holder = object.__new__(orchestrator.CudaSearchOrchestrator)
        holder._native_engine = engine
        extras = orchestrator.CudaSearchOrchestrator._snapshot_extra_tensors(holder)
        env = SimpleNamespace(envs=2, device=torch.device("cpu"), pos_lo=torch.zeros((2, 3)))
        bank = orchestrator.SnapshotBank(env, extra_tensors=extras, force_cpu_fallback=True)
        saved = states.clone()
        snapshot = bank.save()
        states.zero_()
        bank.restore(snapshot)
        self.assertTrue(torch.equal(states, saved))
        self.assertEqual(float(torch.max(torch.abs(states.float() - saved.float()))), 0.0)

    def test_moving_road_collision_and_static_fast_path_guards(self):
        collision = _read("kernels/collision.cuh")
        physics = _read("kernels/physics_step.cuh")
        obstacles = _read("kernels/obstacles.cuh")
        self.assertIn("if (scene.obstacles_scene.num_moving_road_triangles > 0)", collision)
        self.assertIn("obs_hook_moving_road_ray", collision)
        self.assertIn("obs_triangle_intersects_obb", physics)
        self.assertIn("num_moving_road_triangles > 0", physics)
        self.assertIn("moving_surface_vx", physics)
        self.assertIn("obs_update_moving_roads", physics)
        self.assertIn("obs_update_moving_roads(\n                    e, scene.obstacles_scene, *obs_env, st.now_ms, false)", physics)
        self.assertIn("scene.num_moving_road_triangles <= 0", obstacles)
        self.assertNotIn("double vertices[", obstacles)
        moving_update = _function_body(
            obstacles[obstacles.rindex("void obs_update_moving_roads("):],
            "void obs_update_moving_roads(",
        )
        self.assertNotRegex(moving_update, r"\b(?:double|float|int32_t)\s+\w+\s*\[\s*\d+")
        self.assertIn("env_id < 0 || env_id >= env.num_envs", moving_update)
        self.assertIn("!rebase && history[0].has_prev_center", moving_update)
        self.assertIn("env.moving_road_last_update_ms[env_id] = now", moving_update)
        self.assertIn("obs_f32_sqrt(obs_f32_add(obs_f32_add", moving_update)
        self.assertIn("obs_triangle_intersects_obb", physics)
        self.assertIn("stored_vx = fsub(vx, moving_surface_vx)", physics)
        self.assertIn("const float px_o = add_lo_f32", physics)

    def test_moving_road_extraction_covers_descriptor_issues_and_isolates_track_failures(self):
        source = op._NODE_EXTRACTOR_TS
        self.assertIn("packedMovingRoadDescriptors.add(triangle.roadDescriptor)", source)
        self.assertIn("packedMovingRoadDescriptors.has(issue.descriptor)", source)
        self.assertIn("track_extraction_failed:${detail}", source)
        self.assertIn("trackExtractionError: detail", source)
        self.assertIn("movingRoadExtractionComplete: false", source)
        self.assertIn("movingRoadSupported: false", source)
        self.assertIn("readArchivePath(`${folder}/item.bml`)", source)
        self.assertIn("frame.position[0] - frame.forward[0] * 0.2", source)
        self.assertNotIn("frame.position.x - frame.forward.x", source)

    def test_moving_road_sources_keep_lf_scheme_a_and_local_spill_guards(self):
        edited = (
            ROOT / "kart_cuda_ext.cpp", ROOT / "kernels/collision.cuh",
            ROOT / "kernels/obstacles.cuh", ROOT / "kernels/obstacles_abi.h",
            ROOT / "kernels/physics_step.cuh", ROOT / "obstacles_pack.py",
            ROOT / "test_cuda_native_parity_and_guards.py", ROOT / "test_obstacles_port.py",
            ROOT.parent / "m4/blocklist.py",
            ROOT.parent.parent.parent / "gpu_engine/track_kart.py",
            ROOT.parent.parent.parent / "gpu_engine/tests/test_track_kart_and_engine.py",
        )
        forbidden = ("oMYSTICo", "_top6_dataset", "ksv-ref-", "样本/")
        for path in edited:
            content = path.read_bytes()
            self.assertNotIn(b"\r\n", content, f"CRLF found in {path}")
        for path in edited[:6] + (ROOT.parent / "m4/blocklist.py",):
            source = path.read_text("utf-8")
            for token in forbidden:
                self.assertNotIn(token, source, f"Scheme-A leak {token!r} in {path}")
        obstacles = _read("kernels/obstacles.cuh")
        update = _function_body(obstacles[obstacles.rindex("void obs_update_moving_roads("):],
                                  "void obs_update_moving_roads(")
        self.assertIn("scene.num_moving_road_triangles <= 0", update)
        for signature in ("obs_update_moving_roads(", "obs_hook_moving_road_ray(",
                          "obs_moving_road_bounds_overlap_obb(", "obs_moving_road_overlaps_obb("):
            start = obstacles.rindex(signature) if signature.startswith("obs_update") else obstacles.index(signature)
            body = _function_body(obstacles[start:], signature)
            self.assertNotRegex(body, r"\b(?:double|float|int32_t)\s+\w+\s*\[\s*\w+")

    def test_hazard_state_is_in_dynamic_snapshot_and_restores_exactly(self):
        engine = object.__new__(loader.CudaNativeEngine)
        engine.envs = 2
        states = torch.arange(480, dtype=torch.uint8).reshape(2, 240)
        engine._obstacle_env_bindings = {"obs_hazard_states": states}
        discovered = engine.dynamic_state_tensors()
        self.assertIs(discovered["obs_hazard_states"], states)
        holder = object.__new__(orchestrator.CudaSearchOrchestrator)
        holder._native_engine = engine
        extras = orchestrator.CudaSearchOrchestrator._snapshot_extra_tensors(holder)
        env = SimpleNamespace(envs=2, device=torch.device("cpu"), pos_lo=torch.zeros((2, 3)))
        bank = orchestrator.SnapshotBank(env, extra_tensors=extras, force_cpu_fallback=True)
        expected = states.clone()
        snapshot = bank.save()
        states.zero_()
        bank.restore(snapshot)
        torch.testing.assert_close(states, expected, rtol=0.0, atol=0.0)

    def test_hazard_cpu_escape_and_swept_rules_have_exact_contract(self):
        sys.path.insert(0, str(ROOT))
        import obstacles_pack as pack
        self.assertTrue(pack.hazard_swept_through((0, 0, 0), (4, 0, 0), (2, 0, 0), 0.5, 50))
        self.assertFalse(pack.hazard_swept_through((0, 0, 0), (20, 0, 0), (10, 0, 0), 0.5, 1))
        self.assertEqual(pack.hazard_escape_duration(2000, pressed=True), 1880)
        self.assertEqual(pack.hazard_escape_duration(550, pressed=True), 500)
        self.assertTrue(pack.hazard_active_in_mode("waterMine", carried=True, only_item_game=True, item_mode=False))
        self.assertFalse(pack.hazard_active_in_mode("banana", carried=True, only_item_game=False, item_mode=False))
        self.assertTrue(pack.hazard_active_in_mode("waterMine", carried=False, only_item_game=False, item_mode=True))
        self.assertTrue(pack.hazard_active_in_mode("banana", carried=False, only_item_game=True, item_mode=True))

    def test_native_attach_failure_warns_and_strict_mode_raises(self):
        class BrokenEngine:
            def __init__(self, *_args, **_kwargs):
                raise ValueError("test compile failure")

        def shell(strict):
            obj = object.__new__(orchestrator.CudaSearchOrchestrator)
            obj.vec_env = object()
            obj._base_env = object()
            obj.block_threads = 64
            obj.strict_native = strict
            obj._native_engine = None
            obj._cpp_ext = None
            obj._cpp_orch = None
            return obj

        with patch.object(loader, "CudaNativeEngine", BrokenEngine):
            obj = shell(False)
            with self.assertWarnsRegex(RuntimeWarning, "ValueError: test compile failure"):
                obj._try_bind_cpp_native(cache_dir=None, verbose=False)
            self.assertIn("KartSearchOrchestrator native attach failed", obj.last_attach_error)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                with self.assertRaisesRegex(RuntimeError, "ValueError: test compile failure"):
                    shell(True)._try_bind_cpp_native(cache_dir=None, verbose=False)
        cpu_env = SimpleNamespace(envs=1, device="cpu")
        with self.assertWarnsRegex(RuntimeWarning, "strict_native requires CUDA"):
            with self.assertRaisesRegex(RuntimeError, "device=cpu is not CUDA"):
                orchestrator.CudaSearchOrchestrator(cpu_env, strict_native=True)

    def test_clone_outputs_protects_both_fused_entrypoints(self):
        class Context:
            def __init__(self):
                self.counter = 0

            def step_v22_1x8ms(self, _wk, out_i, out_f, _active, _heavy, _block):
                self.counter += 1
                out_i.fill_(self.counter)
                out_f.fill_(self.counter + 0.25)

            def step_v22_2x8ms(self, _wk0, _wk1, out_i, out_f, _active, _heavy, _block):
                self.counter += 1
                out_i.fill_(self.counter)
                out_f.fill_(self.counter + 0.25)

        for entry in ("step_v22_1x8ms", "step_v22_2x8ms"):
            with self.subTest(entry=entry):
                engine = object.__new__(loader.CudaNativeEngine)
                engine.envs = 2
                engine.device = torch.device("cpu")
                engine.block_threads = 64
                engine._v22_wk0_u8 = torch.zeros((2, 7), dtype=torch.uint8)
                engine._v22_wk1_u8 = torch.zeros((2, 7), dtype=torch.uint8)
                engine._v22_2x8ms_i32 = torch.zeros((2, 8), dtype=torch.int32)
                engine._v22_2x8ms_f32 = torch.zeros((2, 4), dtype=torch.float32)
                engine._prep_active_mask = lambda *_args: None
                engine.ctx = Context()
                wk = torch.zeros((2, 7), dtype=torch.uint8)
                invoke = (lambda clone: engine.step_v22_1x8ms(wk, clone_outputs=clone)) if entry == "step_v22_1x8ms" else (
                    lambda clone: engine.step_v22_2x8ms(wk, wk, clone_outputs=clone)
                )

                aliased_i, aliased_f = invoke(False)
                expected_i = aliased_i.clone()
                invoke(False)
                self.assertEqual(aliased_i.data_ptr(), engine._v22_2x8ms_i32.data_ptr())
                self.assertFalse(torch.equal(aliased_i, expected_i))

                safe_i, safe_f = invoke(True)
                saved_i, saved_f = safe_i.clone(), safe_f.clone()
                invoke(False)
                self.assertNotEqual(safe_i.data_ptr(), engine._v22_2x8ms_i32.data_ptr())
                self.assertTrue(torch.equal(safe_i, saved_i))
                self.assertTrue(torch.equal(safe_f, saved_f))

    def test_obstacles_header_guards_against_cuda_forceinline_explosion(self):
        obstacles = _read("kernels/obstacles.cuh")
        self.assertIn("#define KART_OBS_INLINE inline", obstacles)
        self.assertIn("#define KART_OBS_NOINLINE __noinline__ inline", obstacles)
        self.assertNotIn("#define KART_OBS_INLINE __forceinline__", obstacles)
        for hub in (
            "obs_rem_pio2",
            "obs_js_sin",
            "obs_js_cos",
            "obs_sample_rotation",
            "obs_local_matrix",
            "obs_render_node_range",
            "obs_render_all_models",
            "obs_update_track_hazards",
            "obs_update_moving_roads",
            "obs_apply_vehicle_rail_dynamics",
            "obs_hook_ray_query_idx_f32",
            "obs_hook_substep_collide",
            "obs_hook_tick_advance_f32",
        ):
            self.assertRegex(
                obstacles,
                rf"KART_OBS_HD\s+KART_OBS_NOINLINE\s+[^\n;]*\b{hub}\s*\(",
                f"{hub} must remain KART_OBS_NOINLINE to prevent CUDA 13 cicc/ptxas IR explosion",
            )

    def test_no_crlf_in_cuda_native_text(self):
        for p in ROOT.rglob("*"):
            if p.is_file() and p.suffix in {".py", ".cu", ".cuh", ".cpp", ".h"} and not any(part.startswith("tmp") for part in p.relative_to(ROOT).parts):
                self.assertNotIn(bytes((13, 10)), p.read_bytes(), str(p))


if __name__ == "__main__":
    unittest.main()
