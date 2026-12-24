"""Pure-CPU static, ABI, and math regression tests for V22.6 CUDA Native Megakernel & Fused V22 Obs.

Runs strictly under ``CUDA_VISIBLE_DEVICES=""`` (ZERO GPU / ZERO nvcc / ZERO Triton execution).
Verifies:
  1. Strict IEEE-754 ``0-ULP`` nvcc flags preserved in ``loader.py`` & source fingerprint coverage.
  2. Cross-file C++/CUDA/pybind11 ABI consistency (``kart_megakernel.h``, ``kart_megakernel.cu``,
     ``kart_cuda_ext.cpp``, ``loader.py``) including pybind11 default-argument ordering rules.
  3. Issue 5: ``kart_v22_step_2x8ms_kernel`` + ``step_v22_2x8ms`` wrapper (uint8 & int32 zero-copy,
     sub-tick 0 early-termination freeze, 2-tick telemetry contract parity).
  4. Issue 6: ``query_v22_rays_fp32_kernel`` ``cell_min_y/max_y`` pre-cull + zero-write ``env_mask``,
     ``v22_fused_obs_122_kernel`` exact 122-channel coverage & warp-cooperative shuffle safety,
     ``V22ObsAssembler`` lazy VRAM dedup & single-kernel fused dispatch + Triton AST audit.
  5. Issue 7: ``pack_scene_obb_tri_f4`` bit-exact 0-ULP vertices (no ``a + ab`` reconstruction),
     ``build_cell_y_bounds`` exactness, ``substep_inline`` OBB float4 + cell Y-cull, and
     ``store_env_state<FAST_SPEED_MODE>`` conservative diff-write / cold-field audit.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import sys
import types
import unittest
from pathlib import Path

import numpy as np
import torch

os.environ["CUDA_VISIBLE_DEVICES"] = ""

CUDA_NATIVE_DIR = Path(__file__).resolve().parent
M4_DIR = CUDA_NATIVE_DIR.parent / "m4"
for _p in (CUDA_NATIVE_DIR, M4_DIR):
    _sp = str(_p)
    if _sp not in sys.path:
        sys.path.insert(0, _sp)

# The imports under this guard pull in triton, which has no macOS wheel. Without it the tests are skipped
# instead of failing at import; with it installed nothing changes.
_HAS_TRITON = importlib.util.find_spec("triton") is not None
_SKIP_NO_TRITON = (
    "缺少 triton 包（PyPI 上只有 Linux 版，没有 macOS 版）；这里的测试要导入 Triton 内核模块，请在装有 triton 的机器上运行"
)
if _HAS_TRITON:
    import loader as cuda_loader  # noqa: E402
    from k_obs import (  # noqa: E402
        V22CenterlineTable,
        V22ObsAssembler,
        _resolve_native_v22_fused_obs_fn,
        assemble_v22_obs_cpu_ref,
    )
    from macro_obs_contract import V22_OBS_DIM  # noqa: E402


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_cu_expanded(cu_path: Path) -> str:
    """Read ``kart_megakernel.cu`` expanding local ``#include "kernels/..."`` headers once in include order."""
    seen: set[Path] = set()

    def _expand(p: Path) -> str:
        rp = p.resolve()
        if rp in seen:
            return ""
        seen.add(rp)
        out_lines: list[str] = []
        for line in _read_text(rp).splitlines():
            m = re.match(r'^\s*#include\s+"(kernels/[^"]+\.cuh)"\s*$', line)
            if m:
                out_lines.append(_expand(cu_path.parent / m.group(1)))
            else:
                out_lines.append(line)
        return "\n".join(out_lines)

    return _expand(cu_path)


def _extract_fn_params(src: str, fn_name: str) -> list[str]:
    """Extract parameter list for a C++ function declaration/definition ``void <fn_name>(...)``."""
    cleaned = re.sub(r"//[^\n]*", "", src)
    m = re.search(rf"\bvoid\s+{re.escape(fn_name)}\s*\(", cleaned)
    if m is None:
        raise AssertionError(f"Function {fn_name} not found")
    i = m.end()
    depth = 1
    buf: list[str] = []
    while i < len(cleaned) and depth > 0:
        ch = cleaned[i]
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            if depth == 0:
                break
            buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    body = "".join(buf)
    return [p.strip() for p in body.split(",") if p.strip()]


def _extract_call_args(src: str, fn_name: str) -> list[str]:
    """Extract top-level argument list from first call ``<fn_name>(...)``."""
    m = re.search(rf"\b{re.escape(fn_name)}\s*\(", src)
    if m is None:
        raise AssertionError(f"Call to {fn_name} not found")
    i = m.end()
    depth = 1
    args: list[str] = []
    cur: list[str] = []
    while i < len(src) and depth > 0:
        ch = src[i]
        if ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth -= 1
            if depth == 0:
                tok = "".join(cur).strip()
                if tok:
                    args.append(tok)
                break
            cur.append(ch)
        elif ch == "," and depth == 1:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    return args


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestV226CudaStatic(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.h_src = _read_text(CUDA_NATIVE_DIR / "kart_megakernel.h")
        cls.cu_src = _read_cu_expanded(CUDA_NATIVE_DIR / "kart_megakernel.cu")
        cls.cpp_src = _read_text(CUDA_NATIVE_DIR / "kart_cuda_ext.cpp")
        cls.loader_src = _read_text(CUDA_NATIVE_DIR / "loader.py")
        cls.obs_src = _read_text(M4_DIR / "k_obs.py")

    def test_01_strict_0ulp_nvcc_flags_and_fingerprint(self) -> None:
        """0-ULP iron rule: loader.py keeps exact IEEE-754 flags and fingerprints .h/.cu/.cpp."""
        for flag in ('"-O3"', '"--fmad=false"', '"--prec-div=true"', '"--prec-sqrt=true"'):
            self.assertIn(flag, self.loader_src, f"Missing mandatory 0-ULP flag {flag}")
        self.assertNotIn("--use_fast_math", self.loader_src.replace("NEVER use --use_fast_math", ""))
        fp = cuda_loader._source_fingerprint()
        self.assertEqual(len(fp), 12)
        self.assertRegex(fp, r"^[0-9a-f]{12}$")

    def test_02_cpp_cuda_abi_and_pybind11_arg_ordering(self) -> None:
        """All launcher signatures match across .h/.cu/.cpp and pybind11 default args are trailing."""
        # Struct fields
        for fld in ("obb_tri_f4_0", "obb_tri_f4_1", "obb_tri_f4_2", "cell_min_y", "cell_max_y"):
            self.assertIn(fld, self.h_src)
            self.assertIn(f'"{fld}"', self.cpp_src)
            self.assertIn(f'"{fld}"', self.loader_src)
        self.assertIn("const int32_t* official;", self.h_src)
        self.assertIn('"official"', self.cpp_src)
        self.assertIn('"official"', self.loader_src)

        # Launcher param-count parity across .h, .cu, and .cpp call sites
        for fn in (
            "launch_query_v22_rays_fp32",
            "launch_kart_v22_step_2x8ms",
            "launch_v22_fused_obs_122",
        ):
            p_h = _extract_fn_params(self.h_src, fn)
            p_cu = _extract_fn_params(self.cu_src, fn)
            a_cpp = _extract_call_args(self.cpp_src, fn)
            self.assertEqual(len(p_h), len(p_cu), f"{fn}: .h ({len(p_h)}) != .cu ({len(p_cu)})")
            self.assertEqual(len(p_h), len(a_cpp), f"{fn}: .h ({len(p_h)}) != .cpp call ({len(a_cpp)})")

        # pybind11 rule: non-default py::arg NEVER follows a defaulted py::arg
        pybind_block = self.cpp_src[self.cpp_src.index("PYBIND11_MODULE") :]
        for m in re.finditer(r'\.def\("([^"]+)"(.*?)(?=\n\s*\.def\(|\);)', pybind_block, re.S):
            meth = m.group(1)
            body = m.group(2)
            seen_default = False
            for am in re.finditer(r'py::arg\("([^"]+)"\)\s*(=)?', body):
                arg_name, has_def = am.group(1), bool(am.group(2))
                if has_def:
                    seen_default = True
                else:
                    self.assertFalse(
                        seen_default,
                        f"pybind11 error in {meth}: non-default py::arg('{arg_name}') follows default arg!",
                    )

        # All store_env_state calls inside kernels must pass <FAST_SPEED_MODE>
        bare_calls = re.findall(r"(?<!void )store_env_state\s*\(", self.cu_src)
        self.assertEqual(
            bare_calls,
            [],
            f"Found non-templated store_env_state(...) calls in kart_megakernel.cu: {bare_calls}",
        )

    def test_03_pack_scene_obb_tri_f4_0ulp_and_cell_y_bounds(self) -> None:
        """Issue 7: OBB float4 packs bit-exact original vertices & cell_y_bounds conservatively covers all tris."""
        rng = np.random.default_rng(2026)
        N = 37
        t_a = torch.from_numpy(rng.uniform(-500.0, 500.0, (N, 3)).astype(np.float32))
        t_b = torch.from_numpy(rng.uniform(-500.0, 500.0, (N, 3)).astype(np.float32))
        t_c = torch.from_numpy(rng.uniform(-500.0, 500.0, (N, 3)).astype(np.float32))
        t_miny = torch.minimum(torch.minimum(t_a[:, 1], t_b[:, 1]), t_c[:, 1])
        t_maxy = torch.maximum(torch.maximum(t_a[:, 1], t_b[:, 1]), t_c[:, 1])
        t_ny = torch.from_numpy(rng.uniform(-1.0, 1.0, (N,)).astype(np.float32))

        o0, o1, o2 = cuda_loader.pack_scene_obb_tri_f4(t_a, t_b, t_c, t_miny, t_maxy, t_ny)
        self.assertEqual(tuple(o0.shape), (N, 4))
        self.assertEqual(tuple(o1.shape), (N, 4))
        self.assertEqual(tuple(o2.shape), (N, 4))
        self.assertTrue(o0.is_contiguous() and o1.is_contiguous() and o2.is_contiguous())

        # Bit-exact 0-ULP equality (view as int32 to catch even -0.0 vs +0.0 / 1-ULP diffs)
        self.assertTrue(torch.equal(o0[:, :3].view(torch.int32), t_a.view(torch.int32)))
        self.assertTrue(torch.equal(o0[:, 3].view(torch.int32), t_miny.view(torch.int32)))
        self.assertTrue(torch.equal(o1[:, :3].view(torch.int32), t_b.view(torch.int32)))
        self.assertTrue(torch.equal(o1[:, 3].view(torch.int32), t_maxy.view(torch.int32)))
        self.assertTrue(torch.equal(o2[:, :3].view(torch.int32), t_c.view(torch.int32)))
        self.assertTrue(torch.equal(o2[:, 3].view(torch.int32), t_ny.view(torch.int32)))

        # Build CSR grid: 2x3 = 6 cells, cells 0, 2, 5 non-empty, cells 1, 3, 4 empty
        cell_lists = [[0, 5, 11], [], [2, 36], [], [], [7]]
        offsets = [0]
        items: list[int] = []
        for lst in cell_lists:
            items.extend(lst)
            offsets.append(len(items))
        grid_off = torch.tensor(offsets, dtype=torch.int32)
        grid_items = torch.tensor(items, dtype=torch.int32)

        cmin, cmax = cuda_loader.build_cell_y_bounds(grid_off, grid_items, t_miny, t_maxy, gw=2, gh=3)
        self.assertEqual(tuple(cmin.shape), (6,))
        self.assertEqual(tuple(cmax.shape), (6,))
        for ci, lst in enumerate(cell_lists):
            if not lst:
                self.assertTrue(np.isposinf(cmin[ci].item()), f"Empty cell {ci} min_y must be +inf")
                self.assertTrue(np.isneginf(cmax[ci].item()), f"Empty cell {ci} max_y must be -inf")
            else:
                exp_min = float(min(t_miny[t].item() for t in lst))
                exp_max = float(max(t_maxy[t].item() for t in lst))
                self.assertEqual(cmin[ci].item(), exp_min)
                self.assertEqual(cmax[ci].item(), exp_max)

        # Verify CUDA OBB loop uses obb_tri_f4_{0,1,2} and cell_min_y/max_y +-0.01f pre-cull
        self.assertIn("scene.obb_tri_f4_0[tri_i]", self.cu_src)
        self.assertIn("scene.obb_tri_f4_1[tri_i]", self.cu_src)
        self.assertIn("scene.obb_tri_f4_2[tri_i]", self.cu_src)
        self.assertIn("obb_y_lo_pad = fsub(b2, 0.01f)", self.cu_src)
        self.assertIn("obb_y_hi_pad = fadd(b5, 0.01f)", self.cu_src)

    def test_04_fused_obs_122_channel_coverage_and_triton_ast(self) -> None:
        """Issue 6: v22_fused_obs_122_kernel writes all 122 channels exactly once & Triton skips masked HBM writes."""
        k_start = self.cu_src.index("void v22_fused_obs_122_kernel(")
        k_end = self.cu_src.index("// Host Launchers", k_start)
        k_body = self.cu_src[k_start:k_end]

        # Collect all written indices in out_obs[base + ...]
        written: set[int] = set()
        for m in re.finditer(r"out_obs\[base\s*\+\s*(\d+)\]\s*=", k_body):
            idx = int(m.group(1))
            self.assertNotIn(idx, written, f"Duplicate write to obs[{idx}] in v22_fused_obs_122_kernel")
            written.add(idx)
        # Dynamic lane ranges verified explicitly:
        self.assertIn("out_obs[base + 79 + lane] = rv;", k_body)
        written.update(range(79, 86))
        self.assertIn("out_obs[base + 110 + (lane - 7)] = rv;", k_body)
        written.update(range(110, 115))
        self.assertIn("(lane < 9) ? (base + 43 + lane * 4) : (base + 94 + (lane - 9) * 4)", k_body)
        written.update(range(43, 79))
        written.update(range(94, 106))

        self.assertEqual(
            written,
            set(range(V22_OBS_DIM)),
            f"Channel mismatch! missing={sorted(set(range(V22_OBS_DIM)) - written)}, extra={sorted(written - set(range(V22_OBS_DIM)))}",
        )
        # Warp-cooperative shuffle safety & zero-write env_mask early exit
        self.assertIn("if ((env_mask != nullptr) && (env_mask[e] == 0)) return;", k_body)
        self.assertIn("__shfl_xor_sync(half_mask, min_wall, 4, 16)", k_body)
        self.assertIn("__shfl_sync(half_mask, w_hsin_lane, 0, 16)", k_body)
        self.assertIn("__shfl_sync(half_mask, w_hsin_lane, 2, 16)", k_body)
        self.assertIn("prev_slip[e] = slip_cl;", k_body)

        # query_v22_rays_fp32_kernel cell Y-cull & env_mask early exit
        ray_start = self.cu_src.index("trace_v22_ray_fp32_inline(")
        ray_end = self.cu_src.index("v22_clamp_finite(", ray_start)
        ray_body = self.cu_src[ray_start:ray_end]
        self.assertIn("__ldg(&scene.cell_min_y[cell])", ray_body)
        self.assertIn("__ldg(&scene.cell_max_y[cell])", ray_body)
        self.assertIn("if ((env_mask != nullptr) && (env_mask[env_id] == 0)) return;", ray_body)

        # Triton AST audit: zero NaN store in v22_prep_12_rays_kernel & HAS_MASK early skip in query_v22_rays_fp32_triton
        tree = ast.parse(self.obs_src)
        prep_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "v22_prep_12_rays_kernel")
        prep_src = ast.get_source_segment(self.obs_src, prep_fn) or ""
        self.assertNotIn('float("nan")', prep_src)
        self.assertNotIn("mask=in_bounds", prep_src.split("tl.store", 1)[1])

        triton_ray_fn = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "query_v22_rays_fp32_triton"
        )
        arg_names = [a.arg for a in triton_ray_fn.args.args]
        self.assertIn("env_mask_ptr", arg_names)
        self.assertIn("HAS_MASK", arg_names)
        for sub in ast.walk(triton_ray_fn):
            if isinstance(sub, ast.Attribute):
                self.assertNotEqual(sub.attr, "float64")
                self.assertNotEqual(sub.attr, "max")

    def test_05_assembler_lazy_vram_dedup_and_fused_dispatch(self) -> None:
        """Issue 6: V22ObsAssembler skips 13 redundant grid copies when fused CUDA hook is attached and dispatches 1-kernel path."""
        B = 4
        # Build lightweight mock vec_env (pure CPU) with fake gpu_grid & fused CUDA hook
        grid_to_calls = {"n": 0}

        class _SpyTensor(torch.Tensor):
            @staticmethod
            def __new__(cls, data):
                return torch.Tensor._make_subclass(cls, data, require_grad=False)

            def to(self, *args, **kwargs):
                grid_to_calls["n"] += 1
                return super().to(*args, **kwargs)

        z_f32 = lambda *sh: torch.zeros(sh, dtype=torch.float32)
        z_f64 = lambda *sh: torch.zeros(sh, dtype=torch.float64)
        z_i32 = lambda *sh: torch.zeros(sh, dtype=torch.int32)
        cl = V22CenterlineTable.make_synthetic_circle(radius=100.0, n_sections=4, device="cpu")

        fused_calls: list[dict] = []

        def _fake_fused_obs(**kwargs):
            fused_calls.append(kwargs)
            out_obs = kwargs["out_obs"]
            mask = kwargs.get("env_mask")
            if mask is None:
                out_obs.fill_(0.25)
            else:
                for i in range(B):
                    if int(mask[i].item()) != 0:
                        out_obs[i].fill_(0.75)
            return out_obs

        mock_env = types.SimpleNamespace(
            envs=B,
            device=torch.device("cpu"),
            env_laps=2,
            slot_cap=2,
            item_mode=False,
            team_booster=False,
            drift_max_gauge=4000.0,
            inst_gauge_len=1000.0,
            inst_min_usable=300.0,
            charger_dur=3000.0,
            gpu_grid=types.SimpleNamespace(
                tri_ax=_SpyTensor(torch.zeros(4)),
                tri_ay=_SpyTensor(torch.zeros(4)),
                tri_az=_SpyTensor(torch.zeros(4)),
                tri_abx=_SpyTensor(torch.zeros(4)),
                tri_aby=_SpyTensor(torch.zeros(4)),
                tri_abz=_SpyTensor(torch.zeros(4)),
                tri_acx=_SpyTensor(torch.zeros(4)),
                tri_acy=_SpyTensor(torch.zeros(4)),
                tri_acz=_SpyTensor(torch.zeros(4)),
                tri_min_y=_SpyTensor(torch.zeros(4)),
                tri_max_y=_SpyTensor(torch.zeros(4)),
                cell_min_y=_SpyTensor(torch.zeros(4)),
                cell_max_y=_SpyTensor(torch.zeros(4)),
            ),
            live_device=types.SimpleNamespace(
                s={
                    "pos": z_f32(B, 3),
                    "vel": z_f32(B, 3),
                    "ang": z_f32(B, 3),
                    "right": torch.tensor([[1.0, 0.0, 0.0]] * B),
                    "forward": torch.tensor([[0.0, 0.0, 1.0]] * B),
                    "hit": torch.ones(B, 4),
                    "grounded": torch.ones(B),
                },
                n_pack=z_f32(90, B),
                f_pack=z_f32(34, B),
            ),
            pos_lo=z_f64(B, 3),
            drift_time=z_f32(B),
            drift_dir=z_i32(B),
            nitro=z_i32(B),
            speed_slots=torch.full((B, 2), -1, dtype=torch.int32),
            slot_dis=z_i32(B, 2),
            wall_flag=z_i32(B),
            official=z_i32(B),
            now_ms=z_f64(B),
            start_at=z_f64(B),
            charger_exp=z_f64(B),
            route_sec=z_i32(B),
            route_lap=torch.ones(B, dtype=torch.int32),
            route_local=z_f32(B),
            route_dist=z_f32(B),
            _cuda_native_v22_fused_obs_122=_fake_fused_obs,
        )

        self.assertIs(_resolve_native_v22_fused_obs_fn(mock_env), _fake_fused_obs)
        asm = V22ObsAssembler(mock_env, centerline=cl)
        # Zero redundant 13-tensor grid copies & zero scratch ray buffers allocated!
        self.assertEqual(grid_to_calls["n"], 0)
        self.assertFalse(asm._triton_grid_ready)
        self.assertIsNone(asm._ray_origin)
        self.assertIsNone(asm._tri_ax_f32)

        held_3 = z_i32(B, 3)
        prev_act_6 = z_f32(B, 6)
        air_t = z_i32(B)
        prev_slip = z_f32(B)

        # Single-kernel dispatch (unmasked)
        out1 = asm.compute(held_3=held_3, prev_act_6=prev_act_6, airborne_ticks=air_t, prev_slip=prev_slip)
        self.assertEqual(len(fused_calls), 1)
        self.assertTrue(torch.all(out1 == 0.25))
        self.assertEqual(fused_calls[0]["n_bins_max"], cl.n_bins - 1)
        self.assertEqual(fused_calls[0]["n_sections"], cl.sec_offset.shape[0])

        # Single-kernel dispatch (masked: rows 0 & 2 unchanged = 0.25, rows 1 & 3 updated = 0.75)
        mask = torch.tensor([0, 1, 0, 1], dtype=torch.int32)
        out2 = asm.compute(
            held_3=held_3, prev_act_6=prev_act_6, airborne_ticks=air_t, prev_slip=prev_slip, env_mask=mask
        )
        self.assertEqual(len(fused_calls), 2)
        self.assertTrue(torch.all(out2[0] == 0.25))
        self.assertTrue(torch.all(out2[1] == 0.75))
        self.assertTrue(torch.all(out2[2] == 0.25))
        self.assertTrue(torch.all(out2[3] == 0.75))

        # Switching prefer_fused_cuda=False falls back cleanly to CPU reference
        asm.prefer_fused_cuda = False
        out_ref = asm.compute(held_3=held_3, prev_act_6=prev_act_6, airborne_ticks=air_t, prev_slip=prev_slip.clone())
        self.assertEqual(len(fused_calls), 2)
        expected = assemble_v22_obs_cpu_ref(
            mock_env, cl, held_3=held_3, prev_act_6=prev_act_6, airborne_ticks=air_t, prev_slip=prev_slip.clone()
        )
        self.assertTrue(torch.equal(out_ref, expected))

    def test_06_step_v22_2x8ms_wrapper_and_contract(self) -> None:
        """Issue 5: step_v22_2x8ms wrapper handles uint8/int32 zero-copy & matches telemetry column contract."""
        self.assertEqual(len(cuda_loader.V22_2X8MS_I32_COLS), cuda_loader.V22_2X8MS_I32_DIM)
        self.assertEqual(len(cuda_loader.V22_2X8MS_F32_COLS), cuda_loader.V22_2X8MS_F32_DIM)
        self.assertEqual(sorted(cuda_loader.V22_2X8MS_I32_COLS.values()), list(range(8)))
        self.assertEqual(sorted(cuda_loader.V22_2X8MS_F32_COLS.values()), list(range(4)))

        B = 4
        seen_calls: list[tuple] = []

        class _FakeCtx:
            def step_v22_2x8ms(self, wk0, wk1, out_i32, out_f32, act_t, heavy_kmh, blk):
                seen_calls.append((wk0, wk1, out_i32, out_f32, act_t, heavy_kmh, blk))
                out_i32[:, cuda_loader.V22_2X8MS_I32_COLS["grounded_4w_after"]] = 1
                out_f32[:, cuda_loader.V22_2X8MS_F32_COLS["last_speed_kmh"]] = 220.0

        eng = object.__new__(cuda_loader.CudaNativeEngine)
        eng.envs = B
        eng.device = torch.device("cpu")
        eng.block_threads = 64
        eng.ctx = _FakeCtx()
        eng.vec_env = types.SimpleNamespace(_k_active=torch.zeros((B,), dtype=torch.int32))
        eng._v22_2x8ms_i32 = torch.zeros((B, 8), dtype=torch.int32)
        eng._v22_2x8ms_f32 = torch.zeros((B, 4), dtype=torch.float32)
        eng._v22_wk0_u8 = torch.zeros((B, 7), dtype=torch.uint8)
        eng._v22_wk1_u8 = torch.zeros((B, 7), dtype=torch.uint8)

        # 1. Zero-copy uint8 path
        wk0_u8 = torch.ones((B, 7), dtype=torch.uint8)
        wk1_u8 = torch.zeros((B, 7), dtype=torch.uint8)
        oi, of = eng.step_v22_2x8ms(wk0_u8, wk1_u8, heavy_wall_slam_kmh=27.5)
        self.assertIs(seen_calls[-1][0], wk0_u8)
        self.assertIs(seen_calls[-1][1], wk1_u8)
        self.assertAlmostEqual(seen_calls[-1][5], 27.5)
        self.assertEqual(oi[:, 6].tolist(), [1, 1, 1, 1])
        self.assertEqual(of[:, 2].tolist(), [220.0, 220.0, 220.0, 220.0])

        # 2. Zero-copy int32 path (direct compatibility with V22ToggleEnvAdapter._wk_sub0/1)
        wk0_i32 = torch.ones((B, 7), dtype=torch.int32)
        wk1_i32 = torch.zeros((B, 7), dtype=torch.int32)
        eng.step_v22_2x8ms(wk0_i32, wk1_i32)
        self.assertIs(seen_calls[-1][0], wk0_i32)
        self.assertIs(seen_calls[-1][1], wk1_i32)

        # 3. Mixed dtypes auto-normalized cleanly to uint8 staging buffers
        eng.step_v22_2x8ms(wk0_i32, wk1_u8)
        self.assertEqual(seen_calls[-1][0].dtype, torch.uint8)
        self.assertEqual(seen_calls[-1][1].dtype, torch.uint8)

        # 4. Verify attach_cuda_native exposes both _cuda_native_v22_step_2x8ms & _cuda_native_v22_fused_obs_122
        self.assertIn("vec_env._cuda_native_v22_step_2x8ms = eng.step_v22_2x8ms", self.loader_src)
        self.assertIn("vec_env._cuda_native_v22_fused_obs_122 = eng.v22_fused_obs_122", self.loader_src)

    def test_07_v19_macro_step_inline_grounded_4w_gate_and_brace_balance(self) -> None:
        """Round-8 P0-2: Native CUDA v19_macro_step_inline suppresses airborne boost edges while exempting mid==21."""
        self.assertEqual(
            self.cu_src.count("{"),
            self.cu_src.count("}"),
            "Unbalanced braces in kart_megakernel.cu",
        )
        self.assertIn("uint8_t wheel_hit_mask;", self.cu_src)

        fn_start = self.cu_src.index("void v19_macro_step_inline(")
        fn_end = self.cu_src.index("struct AccumReg {", fn_start)
        fn_body = self.cu_src[fn_start:fn_end]

        self.assertIn("const bool grounded_4w = ((st.wheel_hit_mask & 0x0Fu) == 0x0Fu);", fn_body)
        self.assertIn("if ((!grounded_4w) && (mid != 21))", fn_body)
        self.assertIn("if (wk0 == 2) wk0 = 1;", fn_body)
        self.assertIn("wk5 = held_bs ? 1 : 0;", fn_body)
        self.assertIn("wk6 = held_ex ? 1 : 0;", fn_body)
        # Gate must execute BEFORE st.wk_cur and record_wk_out writes so physics & recorded actions stay 0-ULP identical
        gate_pos = fn_body.index("if ((!grounded_4w) && (mid != 21))")
        wk_cur_pos = fn_body.index("st.wk_cur[0] = static_cast<uint8_t>(wk0);")
        rec_pos = fn_body.index("record_wk_out[rec_base + 0] = static_cast<uint8_t>(wk0);")
        self.assertLess(gate_pos, wk_cur_pos)
        self.assertLess(wk_cur_pos, rec_pos)


if __name__ == "__main__":
    unittest.main(verbosity=2)
