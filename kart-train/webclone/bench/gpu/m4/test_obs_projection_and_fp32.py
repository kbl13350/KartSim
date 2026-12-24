from pathlib import Path
import importlib.util
import json
import math
import inspect
import sys
import types
import unittest
from unittest import mock

import numpy as np
import torch

M4_DIR = Path(__file__).resolve().parent
WEBCLONE_DIR = M4_DIR.parents[2]
for _path in (M4_DIR, M4_DIR.parent, M4_DIR.parent.parent, M4_DIR.parent / "m2", M4_DIR.parent / "cuda_native"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# The imports under this guard pull in triton, which has no macOS wheel. Without it the tests are skipped
# instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)
if _HAS_TRITON:
    import k_obs_rl
    from k_obs_rl import GpuRayGrid
    from k_obs import V22CenterlineTable, _project_polyline_xz
    from macro_toggle_adapter import V22ToggleEnvAdapter

REPORTS = WEBCLONE_DIR / "local" / "reports"
META_PATH = WEBCLONE_DIR.parent / ".cache" / "gpu-assets" / "village_R01_k1636_s7_t8ms_fc203c412fc3" / "meta.json"


def village_centerline() -> "V22CenterlineTable":
    with np.load(REPORTS / "village_R01_raceline_1p6m_wc75.npz") as data:
        ring_xz = data["center_xz"].astype(np.float64)
    closed = np.vstack((ring_xz, ring_xz[0]))
    ds = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    arc = np.concatenate(([0.0], np.cumsum(ds)))
    n_bins = int(math.ceil(float(arc[-1])))
    sample_s = np.linspace(0.0, float(arc[-1]), n_bins + 1)
    pos = np.zeros((n_bins + 1, 3), dtype=np.float32)
    pos[:, 0] = np.interp(sample_s, arc, closed[:, 0])
    pos[:, 2] = np.interp(sample_s, arc, closed[:, 1])
    fwd = np.zeros_like(pos)
    delta = pos[2:, [0, 2]] - pos[:-2, [0, 2]]
    norm = np.maximum(np.linalg.norm(delta, axis=1), 1e-12)
    fwd[1:-1, 0] = delta[:, 0] / norm
    fwd[1:-1, 2] = delta[:, 1] / norm
    fwd[0] = fwd[-2]
    fwd[-1] = fwd[0]
    pos[-1] = pos[0]
    return V22CenterlineTable(
        torch.from_numpy(pos), torch.from_numpy(fwd), torch.zeros(1), float(arc[-1])
    )


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class ObsProjectionTests(unittest.TestCase):
    def test_probe_kernels_declare_fp32_toggle(self):
        for kernel in (k_obs_rl._query_cell_box, k_obs_rl.ground_probe_kernel, k_obs_rl.lidar_march_kernel):
            params = inspect.signature(kernel).parameters
            if "FP32" in params:
                self.assertEqual(params["FP32"].default, False)
            else:
                self.assertIn("FP32", getattr(kernel, "arg_names", ()))

    def test_closed_loop_phase_rotation_preserves_projection(self):
        n = 256
        t = np.arange(n) * (2 * math.pi / n)
        ref = np.column_stack((60 * np.cos(t), 40 * np.sin(t)))
        values = np.column_stack((np.cos(t), np.sin(t)))
        expected = np.column_stack((np.cos(t), np.sin(t)))
        for shift in (n // 4, n // 2):
            rotated = np.roll(ref, shift, axis=0)
            rotated_values = np.roll(values, shift, axis=0)
            mapped = _project_polyline_xz(ref, rotated, rotated_values)
            np.testing.assert_allclose(mapped, expected, atol=0.002)

    def test_hairpin_parallel_reverse_straight_rejects_opposing_lane(self):
        # Two 8m-spaced parallel lanes, followed by a tight hairpin (radius 5m).
        n = 120
        lower_x = np.linspace(0, 80, n // 2, endpoint=False)
        upper_x = np.linspace(80, 0, n // 2, endpoint=False)
        ref = np.vstack((np.column_stack((lower_x, np.zeros_like(lower_x))),
                         np.column_stack((upper_x, np.full_like(upper_x, 8.0)))))
        # Closed polyline connector is under 25m; query is exactly the lower lane.
        values = np.column_stack((np.arange(n), np.zeros(n)))
        q = ref.copy()
        fwd = np.roll(q, -1, axis=0) - np.roll(q, 1, axis=0)
        fwd /= np.maximum(np.linalg.norm(fwd, axis=1, keepdims=True), 1e-12)
        mapped = _project_polyline_xz(q, ref, values, fwd)
        np.testing.assert_allclose(mapped[:, 0], np.arange(n), atol=1e-8)
        self.assertLess(float(np.max(np.linalg.norm(np.diff(ref, axis=0), axis=1))), 25.0)

    def test_figure_eight_crossing_keeps_continuous_phase(self):
        n = 800
        t = np.arange(n) * (2 * math.pi / n)
        # A lemniscate: the center crossing is revisited with a distinct tangent and height.
        q = np.column_stack((45 * np.sin(t), 24 * np.sin(2 * t)))
        height = 8 * np.sin(t)
        ref = q.copy()
        vals = np.column_stack((np.arange(n, dtype=np.float64), height))
        fwd = np.roll(q, -1, axis=0) - np.roll(q, 1, axis=0)
        fwd /= np.maximum(np.linalg.norm(fwd, axis=1, keepdims=True), 1e-12)
        mapped = _project_polyline_xz(q, ref, vals, fwd)
        phase = mapped[:, 0]
        increments = np.diff(phase)
        self.assertGreater(float(np.min(increments)), -1e-9)
        self.assertLess(float(np.max(increments)), 2.0)
        crossing = np.where(np.linalg.norm(q, axis=1) < 0.4)[0]
        self.assertGreaterEqual(len(crossing), 2)
        self.assertLess(float(np.ptp(mapped[crossing, 1])), 1e-8)
        self.assertTrue(np.isfinite(mapped).all())

    def test_village_racelines_project_smoothly_without_seam_jump_or_error(self):
        if not (REPORTS / "village_R01_raceline_1p6m_wc75.npz").is_file():
            self.skipTest("local village raceline report is not present in clean checkout")
        center = village_centerline()
        self.assertGreater(center.lap_length, 3000)
        for name in ("village_R01_raceline_1p6m_wc75.json", "village_R01_tight_raceline.json"):
            with self.subTest(raceline=name):
                table = V22CenterlineTable.from_raceline_json(REPORTS / name, base_centerline=center, device="cpu")
                points = table.lut_pos.numpy().astype(np.float64)
                step = np.linalg.norm(np.diff(points, axis=0), axis=1)
                self.assertTrue(np.isfinite(points).all())
                self.assertLess(float(np.max(step[:-1])), 1.2)
                self.assertLess(float(np.linalg.norm(points[-1] - points[0])), 1e-6)
                # Returned line stays within 1cm of the source reference optimized path,
                # evaluated using the same segment projection as the loader.
                with np.load(REPORTS / name.replace(".json", ".npz")) as data:
                    ref = data["center_xz"].astype(np.float64)
                    opt = data["opt_xz"].astype(np.float64)
                q = center._lut_pos_np[:-1, [0, 2]]
                tangent = center._lut_fwd_np[:-1, [0, 2]]
                projected = _project_polyline_xz(q, ref, opt, tangent)
                err = np.linalg.norm(points[:-1][:, [0, 2]] - projected, axis=1)
                self.assertLess(float(np.max(err)), 0.01)
                self.assertEqual(int(np.count_nonzero(err >= 0.01)), 0)
                self.assertTrue((np.diff(points[:, 0]) ** 2 + np.diff(points[:, 2]) ** 2 > 0).all())
                with np.load(REPORTS / name.replace(".json", ".npz")) as data:
                    left_clearance = data["safe_left_m"] - data["opt_offset_left_m"]
                    right_clearance = data["safe_right_m"] + data["opt_offset_left_m"]
                self.assertGreaterEqual(float(min(left_clearance.min(), right_clearance.min())), 0.0)

    def test_obs_fp32_switch_passes_flag_and_fp32_geometry(self):
        grid = GpuRayGrid([], [], device="cpu")
        pos = torch.ones((2, 3), dtype=torch.float32)
        below = torch.zeros((2,), dtype=torch.float32)
        ground = torch.zeros((2,), dtype=torch.float64)
        grid.set_obs_fp32(True)
        with mock.patch.object(k_obs_rl, "ground_probe_kernel") as launch:
            launch.__getitem__.return_value.return_value = None
            grid.probe_ground(pos, below, ground, 2)
        args, kwargs = launch.__getitem__.return_value.call_args
        self.assertIs(args[7], grid.tri_ax_f32)
        self.assertIs(args[16], grid.tri_min_y_f32)
        self.assertTrue(kwargs["FP32"])
        grid.set_obs_fp32(False)
        with mock.patch.object(k_obs_rl, "ground_probe_kernel") as launch:
            launch.__getitem__.return_value.return_value = None
            grid.probe_ground(pos, below, ground, 2, obs_fp32=True)
        args, kwargs = launch.__getitem__.return_value.call_args
        self.assertIs(args[7], grid.tri_ax_f32)
        self.assertTrue(kwargs["FP32"])

        raceline_npz = REPORTS / "village_R01_raceline_1p6m_wc75.npz"
        if raceline_npz.is_file():
            with np.load(raceline_npz) as data:
                vals64 = torch.from_numpy(data["center_xz"].astype(np.float64))
        else:
            ang = np.linspace(0.0, 2.0 * math.pi, 512, endpoint=False, dtype=np.float64)
            vals64 = torch.from_numpy(np.stack([180.0 * np.cos(ang), 140.0 * np.sin(ang)], axis=-1))
        fp64_ref = vals64.numpy()
        fp32_round = vals64.float().double().numpy()
        err = np.abs(fp32_round - fp64_ref)
        self.assertLess(float(np.quantile(err, 0.99)), 3e-5)
        self.assertLess(float(err.max()), 3e-5)

    def test_zero_pos_buffer_reuses_pointer_and_remains_zero(self):
        grid = GpuRayGrid([], [], device="cpu")
        pos = torch.randn((4, 3), dtype=torch.float32)
        below = torch.zeros((4,), dtype=torch.float32)
        ground = torch.zeros((4,), dtype=torch.float64)
        with mock.patch.object(k_obs_rl, "ground_probe_kernel") as launch:
            launch.__getitem__.return_value.return_value = None
            grid.probe_ground(pos, below, ground, 4)
            first_ptr = launch.__getitem__.return_value.call_args.args[0][1].data_ptr()
            grid.probe_ground(pos, below, ground, 4)
            second_ptr = launch.__getitem__.return_value.call_args.args[0][1].data_ptr()
        self.assertEqual(first_ptr, second_ptr)
        cached = next(iter(grid._zero_pos_buffers.values()))
        self.assertTrue(torch.count_nonzero(cached).item() == 0)

    def test_adapter_obs_fp32_option_reaches_assembler(self):
        class Env:
            envs = 1
            device = torch.device("cpu")
            auto_reset = True
            max_steps = 10
            official_max_steps = 10
            env_laps = 1
            lap_length = 1000.0

        env = Env()
        with mock.patch("macro_toggle_adapter.V22ObsAssembler") as assembler:
            V22ToggleEnvAdapter(env, obs_fp32=True, use_cuda_graph=False)
        self.assertTrue(assembler.call_args.kwargs["obs_fp32"])

    def test_gauge_cap_prefers_assembler_and_defaults_to_calibrated_value(self):
        class Env:
            envs = 1
            device = torch.device("cpu")
            auto_reset = True
            max_steps = 10
            official_max_steps = 10
            env_laps = 1
            lap_length = 1000.0
            drift_max_gauge = 4000.0

        env = Env()
        with mock.patch("macro_toggle_adapter.V22ObsAssembler") as assembler:
            assembler.return_value = types.SimpleNamespace(
                obs_buf=torch.zeros((1, 122)), final_obs_buf=torch.zeros((1, 122)),
                centerline=None, drift_max_gauge=3740.0,
            )
            adapter = V22ToggleEnvAdapter(env, use_cuda_graph=False)
        self.assertAlmostEqual(float(adapter._sboost_gcap_95_f32), 0.95 * 3740.0, places=3)

        with mock.patch("macro_toggle_adapter.V22ObsAssembler") as assembler:
            assembler.return_value = types.SimpleNamespace(
                obs_buf=torch.zeros((1, 122)), final_obs_buf=torch.zeros((1, 122)),
                centerline=None, drift_max_gauge=None,
            )
            fallback = V22ToggleEnvAdapter(env, use_cuda_graph=False)
        self.assertAlmostEqual(float(fallback._sboost_gcap_95_f32), 0.95 * 3740.0, places=3)

    def test_track_length_prefers_gpu_meta_lap_distance(self):
        class Env:
            env_laps = 2
            gpu_meta = types.SimpleNamespace(lap_distance=3455.0)
            total_route_m = None

        obj = V22ToggleEnvAdapter.__new__(V22ToggleEnvAdapter)
        obj.vec_env = Env()
        obj.assembler = types.SimpleNamespace(centerline=types.SimpleNamespace(lap_length=3771.5))
        obj._explicit_centerline = False
        self.assertEqual(obj._resolve_track_length_m(), 6910.0)


if __name__ == "__main__":
    unittest.main()
