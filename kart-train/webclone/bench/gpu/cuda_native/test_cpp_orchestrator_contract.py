"""Pure-CPU contract, ABI, SnapshotBank, and metric-parity tests for C++ Search Orchestrator.

Runs strictly under ``CUDA_VISIBLE_DEVICES=""`` (ZERO GPU / ZERO nvcc / ZERO Triton execution).
Verifies:
  1. 100% backward compatibility of all existing ``KartCudaContext`` pybind11 entrypoints in
     ``kart_cuda_ext.cpp`` + complete new ``KartSnapshotBank`` & ``KartSearchOrchestrator`` bindings.
  2. Header consistency across ``search_orchestrator.h``, ``kernels/search_orchestrator.cuh``, and
     ``kart_cuda_ext.cpp``: NVCC header isolation, CUDA Graph capture safety (zero D2H sync inside
     capture, warmup state save/restore), IEEE-754 ``__fsub_rn/__fmul_rn/__fdiv_rn`` intrinsics,
     and strict Scheme A / map-agnostic / kart-agnostic hygiene.
  3. ``SnapshotBank`` 0-ULP bitwise preservation across ``float32`` (including ``-0.0``, subnormals,
     NaN payloads), ``float64``, ``int32``, ``int64``, ``uint8``/``bool``, and strided transposed
     SoA ``n_pack`` / ``f_pack``, plus ``save`` / ``restore`` / ``gather`` / ``scatter`` and
     race-free overlapping ``clone_slots``.
  4. ``CudaSearchOrchestrator`` pure-CPU fallback equivalence against explicit tick-by-tick reference
     replay: ``airborne_starts``, ``wall_hits``, ``heavy_slams``, ``max_wall_drop_kmh``, ``rescues``,
     ``finish_tick``, ``eff_ms``, ``prog_m``, budget fail-fast deactivation, early-stop when all
     envs finish or fail, and multi-segment ``rollout_macro_batch`` with intermediate ``stage_bank``.
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
import types
import unittest
import ast
from pathlib import Path
from typing import Any

os.environ["CUDA_VISIBLE_DEVICES"] = ""

import numpy as np
import torch

CUDA_NATIVE_DIR = Path(__file__).resolve().parent
BENCH_GPU_DIR = CUDA_NATIVE_DIR.parent
for _p in (CUDA_NATIVE_DIR, BENCH_GPU_DIR):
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
    from cuda_native.orchestrator import (  # noqa: E402
        CudaSearchOrchestrator,
        SnapshotBank,
        discover_env_snapshot_tensors,
        resolve_env_finish_line_prog,
    )


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class MockDeterministicKartVecEnv:
    """Map-agnostic & kart-agnostic deterministic pure-CPU physics mock matching GpuVecEnv SoA layout."""

    def __init__(
        self,
        envs: int = 6,
        *,
        lap_length: float = 412.5,
        env_laps: int = 2,
        tick_ms: int = 8,
        repeat: int = 1,
        stride_pad: int = 4,
    ) -> None:
        self.envs = int(envs)
        self.device = torch.device("cpu")
        self.lap_length = float(lap_length)
        self.env_laps = int(env_laps)
        self.tick_ms = int(tick_ms)
        self.repeat = int(repeat)
        self.auto_reset = False
        self.step_calls = 0

        B = self.envs
        se = B + int(stride_pad)
        n_pack_full = torch.zeros((90, se), dtype=torch.float32)
        f_pack_full = torch.zeros((34, se), dtype=torch.float32)
        n_pack_full[57, :B] = 180.0  # initial speed_kmh

        self.live_device = types.SimpleNamespace(
            s={
                "pos": torch.zeros((B, 3), dtype=torch.float32),
                "vel": torch.zeros((B, 3), dtype=torch.float32),
                "ang": torch.zeros((B, 3), dtype=torch.float32),
                "right": torch.tensor([[1.0, 0.0, 0.0]] * B, dtype=torch.float32),
                "forward": torch.tensor([[0.0, 0.0, 1.0]] * B, dtype=torch.float32),
                "up": torch.tensor([[0.0, 1.0, 0.0]] * B, dtype=torch.float32),
                "hit": torch.ones((B, 4), dtype=torch.float32),
                "grounded": torch.ones((B,), dtype=torch.float32),
            },
            n_pack=n_pack_full,
            f_pack=f_pack_full,
            now_i=torch.zeros((B,), dtype=torch.int64),
            moto_i=torch.zeros((B,), dtype=torch.int64),
            seconds=torch.zeros((B,), dtype=torch.float32),
            fwd_in=torch.zeros((B,), dtype=torch.float32),
            rev_in=torch.zeros((B,), dtype=torch.float32),
            raw_steer=torch.zeros((B,), dtype=torch.float32),
            inverted=torch.zeros((B,), dtype=torch.float32),
        )
        self.pos_lo = torch.zeros((B, 3), dtype=torch.float64)
        self.vel_lo = torch.zeros((B, 3), dtype=torch.float64)
        self.held_keys = torch.zeros((B, 7), dtype=torch.int32)
        self.want_keys = torch.zeros((B, 7), dtype=torch.int32)
        self.route_dist = torch.zeros((B,), dtype=torch.float32)
        self.route_lap = torch.ones((B,), dtype=torch.int32)
        self.route_sec = torch.zeros((B,), dtype=torch.int32)
        self.race_ms = torch.zeros((B,), dtype=torch.float32)
        self.now_ms = torch.zeros((B,), dtype=torch.float64)
        self.steps = torch.zeros((B,), dtype=torch.int32)
        self.wall_flag = torch.zeros((B,), dtype=torch.int32)
        self.dec_wall = torch.zeros((B,), dtype=torch.int32)
        self.rescues = torch.zeros((B,), dtype=torch.int32)
        self.ended = torch.zeros((B,), dtype=torch.int32)
        self.nitro = torch.ones((B,), dtype=torch.int32)
        self.macro_rdown_step = torch.full((B,), -100, dtype=torch.int32)
        self.macro_rdown_dir = torch.zeros((B,), dtype=torch.int32)
        self._k_acc_i32 = torch.zeros((B, 6), dtype=torch.int32)
        self._k_acc_f32 = torch.zeros((B, 8), dtype=torch.float32)

        # Programmable per-(tick, env) environment hazards for deterministic testing
        self.airborne_schedule: set[tuple[int, int]] = set()
        self.b50_schedule: set[tuple[int, int]] = set()
        self.wall_drop_schedule: dict[tuple[int, int], float] = {}
        self.rescue_schedule: set[tuple[int, int]] = set()
        self.fall_schedule: set[tuple[int, int]] = set()

    @property
    def finish_line_m(self) -> float:
        return self.lap_length * float(self.env_laps)

    def sync_hazards_for_next_step(self) -> None:
        """Update pre-step wheel contact & b50 window from current ``self.steps`` counter."""
        n_pack = self.live_device.n_pack
        hit = self.live_device.s["hit"]
        for e in range(self.envs):
            st = int(self.steps[e].item())
            if (st, e) in self.airborne_schedule:
                # 3 wheels grounded, 1 wheel airborne -> NOT 4-wheel grounded!
                hit[e] = torch.tensor([1.0, 1.0, 1.0, 0.0], dtype=torch.float32)
            else:
                hit[e] = torch.ones((4,), dtype=torch.float32)
            n_pack[34, e] = 120.0 if (st, e) in self.b50_schedule else 0.0

    def step_want_keys(
        self,
        want_keys: torch.Tensor | np.ndarray,
        *,
        copy: bool = False,
        solver_fast: bool = True,
        active_mask: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        del copy, solver_fast
        self.step_calls += 1
        wk = torch.as_tensor(want_keys, dtype=torch.int32)
        B = self.envs
        dt_ms = float(self.tick_ms * self.repeat)
        dt_s = dt_ms / 1000.0
        n_pack = self.live_device.n_pack
        f_pack = self.live_device.f_pack

        for e in range(B):
            if active_mask is not None and int(active_mask[e].item()) == 0:
                continue
            st = int(self.steps[e].item())
            row = wk[e]
            self.want_keys[e].copy_(row)

            # Update held_keys using exact megakernel edge transitions: 1/2 -> held=1, 0/3 -> held=0
            for k in range(7):
                vk = int(row[k].item())
                self.held_keys[e, k] = 1 if vk in (1, 2) else 0

            spd = float(n_pack[57, e].item())
            if int(row[0].item()) in (1, 2):
                spd = min(310.0, spd + 3.0)
            if int(row[5].item()) in (1, 2, 3):
                spd = min(330.0, spd + 8.0)
                n_pack[35, e] = 2.0
            else:
                n_pack[35, e] = 0.0

            self.dec_wall[e] = 0
            self.wall_flag[e] = 0
            f_pack[25, e] = 0.0
            w_drop = self.wall_drop_schedule.get((st, e))
            if w_drop is not None:
                self.dec_wall[e] = 1
                f_pack[25, e] = 1.0
                spd = max(20.0, spd - float(w_drop))

            if (st, e) in self.rescue_schedule:
                self.rescues[e] += 1

            n_pack[57, e] = spd
            dp = (spd / 3.6) * dt_s
            new_dist = float(self.route_dist[e].item()) + dp
            self.route_dist[e] = new_dist
            self.live_device.s["pos"][e, 2] = new_dist
            self.pos_lo[e, 2] = float(new_dist) * 1e-7
            self.steps[e] = st + 1
            self.race_ms[e] = float(self.steps[e].item()) * dt_ms
            self.now_ms[e] = float(self.race_ms[e].item())

            if (st, e) in self.fall_schedule:
                self.ended[e] = 2
            elif new_dist >= self.finish_line_m:
                self.ended[e] = 1
            else:
                self.ended[e] = 0

        self.sync_hazards_for_next_step()
        dummy = torch.zeros((B, 4), dtype=torch.float32)
        return dummy, dummy, dummy

    def rollout_macro(
        self,
        macro_cfg: torch.Tensor,
        K: int,
        *,
        active_mask: torch.Tensor | None = None,
        start_tick: int = 0,
        seg_offset: int = 0,
        finish_line_prog: float | None = None,
        seed_wk_k: torch.Tensor | None = None,
        seed_shift: torch.Tensor | None = None,
        record_wk_out: torch.Tensor | bool = False,
        reset_rdown_state: bool = False,
        solver_fast: bool = True,
        deactivate_done: bool = True,
        return_accum: bool = False,
    ):
        del start_tick, seg_offset, finish_line_prog, seed_wk_k, seed_shift, solver_fast
        if reset_rdown_state:
            self.macro_rdown_step.fill_(-100)
            self.macro_rdown_dir.zero_()

        B = self.envs
        act = (
            (active_mask.to(torch.int32) != 0).to(torch.int32)
            if active_mask is not None
            else torch.ones((B,), dtype=torch.int32)
        )
        wall_ticks = torch.zeros((B,), dtype=torch.int32)
        ps2_ticks = torch.zeros((B,), dtype=torch.int32)
        rdown_ticks = torch.zeros((B,), dtype=torch.int32)
        fd_step = torch.full((B,), -1, dtype=torch.int32)
        fd_out = torch.zeros((B,), dtype=torch.int32)
        fd_rms = torch.zeros((B,), dtype=torch.float32)
        max_wdrop = torch.zeros((B,), dtype=torch.float32)
        fd_prog = torch.zeros((B,), dtype=torch.float32)
        fd_pprog = torch.zeros((B,), dtype=torch.float32)

        rec_t = record_wk_out if isinstance(record_wk_out, torch.Tensor) else None
        for s in range(int(K)):
            wk_s = torch.zeros((B, 7), dtype=torch.int32)
            for e in range(B):
                mid = int(macro_cfg[e, 0].item())
                wk_s[e, 0] = 1
                if mid == 5:
                    wk_s[e, 5] = 2 if s == 0 else 1
                if mid == 9 and (s % 2 == 0):
                    wk_s[e, 2] = 2
            if rec_t is not None:
                rec_t[s].copy_(wk_s.to(torch.uint8))

            spd_pre = self.live_device.n_pack[57, :B].clone()
            prog_pre = self.route_dist.clone()
            self.step_want_keys(wk_s, active_mask=act)
            spd_post = self.live_device.n_pack[57, :B]

            for e in range(B):
                if int(act[e].item()) == 0:
                    continue
                if int(wk_s[e, 2].item()) == 2 or int(wk_s[e, 3].item()) == 2:
                    rdown_ticks[e] += 1
                if float(self.live_device.n_pack[35, e].item()) == 2.0:
                    ps2_ticks[e] += 1
                if int(self.dec_wall[e].item()) != 0:
                    wall_ticks[e] += 1
                    wd = max(0.0, float(spd_pre[e].item() - spd_post[e].item()))
                    if wd > float(max_wdrop[e].item()):
                        max_wdrop[e] = wd
                end_e = int(self.ended[e].item())
                if end_e != 0 and int(fd_step[e].item()) < 0:
                    fd_step[e] = s + 1
                    fd_out[e] = end_e
                    fd_rms[e] = self.race_ms[e]
                    fd_prog[e] = self.route_dist[e]
                    fd_pprog[e] = prog_pre[e]
                    if deactivate_done:
                        act[e] = 0

        dummy = torch.zeros((B, 4), dtype=torch.float32)
        if not return_accum:
            return dummy, dummy, dummy
        acc = {
            "wall_ticks": wall_ticks,
            "ps2_ticks": ps2_ticks,
            "rdown_ticks": rdown_ticks,
            "low_slip_k_ticks": torch.zeros((B,), dtype=torch.int32),
            "first_done_step": fd_step,
            "first_done_outcome": fd_out,
            "first_done_race_ms": fd_rms,
            "min_spd": torch.full((B,), 120.0, dtype=torch.float32),
            "max_wdrop": max_wdrop,
            "first_done_prog": fd_prog,
            "first_done_prev_prog": fd_pprog,
            "misfire_retaps": torch.zeros((B,), dtype=torch.float32),
        }
        return dummy, dummy, dummy, acc


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestCppOrchestratorContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cpp_src = _read_text(CUDA_NATIVE_DIR / "kart_cuda_ext.cpp")
        cls.h_src = _read_text(CUDA_NATIVE_DIR / "search_orchestrator.h")
        cls.cuh_src = _read_text(CUDA_NATIVE_DIR / "kernels" / "search_orchestrator.cuh")
        cls.py_src = _read_text(CUDA_NATIVE_DIR / "orchestrator.py")

    def test_01_backward_compatible_pybind11_declarations_and_arg_order(self) -> None:
        """All 11 original KartCudaContext methods stay 100% intact + new C++ orchestrator bindings obey pybind11 rules."""
        legacy_methods = (
            "bind_all",
            "step_ordered_events",
            "step_want_keys",
            "rollout_want_keys_k",
            "rollout_macro_k",
            "post_tick_accum",
            "query_v22_rays_fp32",
            "step_v22_1x8ms",
            "step_v22_2x8ms",
            "v22_fused_obs_122",
        )
        for meth in legacy_methods:
            self.assertIn(f'.def("{meth}"', self.cpp_src, f"Missing legacy KartCudaContext method: {meth}")

        # Verify new C++ classes and methods
        self.assertIn('"KartSnapshotBank"', self.cpp_src)
        self.assertIn('"KartSearchOrchestrator"', self.cpp_src)
        for meth in ("alloc_bank", "save", "capture", "restore", "gather", "scatter", "clone_slots"):
            self.assertIn(f'.def("{meth}"', self.cpp_src, f"Missing KartSnapshotBank binding: {meth}")
        for meth in ("rollout_want_keys_batch", "rollout_macro_batch", "reset_graphs"):
            self.assertIn(f'.def("{meth}"', self.cpp_src, f"Missing KartSearchOrchestrator binding: {meth}")
        self.assertIn('.def_static("has_fused_cuda_kernels"', self.cpp_src)
        self.assertIn("py::keep_alive<1, 2>()", self.cpp_src)

        # Strict pybind11 rule across EVERY .def(...) & py::init(...) in PYBIND11_MODULE:
        # No non-default py::arg(...) may ever follow a defaulted py::arg(...) = ...
        pybind_block = self.cpp_src[self.cpp_src.index("PYBIND11_MODULE") :]
        for m in re.finditer(r'\.def\((.*?)(?=\n\s*\.def|\);)', pybind_block, re.S):
            body = m.group(1)
            seen_default = False
            for am in re.finditer(r'py::arg\("([^"]+)"\)\s*(=)?', body):
                arg_name, has_def = am.group(1), bool(am.group(2))
                if has_def:
                    seen_default = True
                else:
                    self.assertFalse(
                        seen_default,
                        f"pybind11 arg-order violation: non-default py::arg('{arg_name}') follows default in:\n{body}",
                    )

    def test_cpp_rollout_call_arity_matches_pybind_bindings(self) -> None:
        """Catch positional-call drift before it reaches the CUDA extension at runtime."""
        tree = ast.parse(self.py_src)
        methods = ("rollout_want_keys_batch", "rollout_macro_batch")
        for method in methods:
            calls = [
                node for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == method
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "_cpp_orch"
            ]
            self.assertEqual(len(calls), 1, f"Expected one _cpp_orch.{method} call")
            self.assertEqual(len(calls[0].keywords), 0, f"Expected positional ABI call for {method}")

            binding_start = self.cpp_src.index(f'.def("{method}"')
            binding_end = self.cpp_src.find("\n        .def(", binding_start + 1)
            if binding_end < 0:
                binding_end = self.cpp_src.index("\n        .def_static(", binding_start + 1)
            binding = self.cpp_src[binding_start:binding_end]
            bound_arity = len(re.findall(r'py::arg\("', binding))
            self.assertEqual(
                len(calls[0].args), bound_arity,
                f"orchestrator.py _cpp_orch.{method} passes {len(calls[0].args)} args; pybind declares {bound_arity}",
            )

    def test_02_headers_cuda_graph_safety_and_scheme_a_hygiene(self) -> None:
        """Verify NVCC header isolation, balanced delimiters, CUDA Graph zero-D2H-sync capture, & map/kart agnosticism."""
        self.assertTrue(self.h_src.startswith("#pragma once"))
        self.assertTrue(self.cuh_src.startswith("#pragma once"))

        for name, src in (
            ("kart_cuda_ext.cpp", self.cpp_src),
            ("search_orchestrator.h", self.h_src),
            ("kernels/search_orchestrator.cuh", self.cuh_src),
        ):
            self.assertEqual(src.count("{"), src.count("}"), f"Unbalanced braces in {name}")
            self.assertEqual(src.count("("), src.count(")"), f"Unbalanced parens in {name}")

        # NVCC isolation: <torch/extension.h> in search_orchestrator.h must only appear AFTER !defined(__CUDACC__)
        guard_pos = self.h_src.index("#if !defined(__CUDACC__)")
        torch_inc_pos = self.h_src.index("#include <torch/extension.h>")
        self.assertGreater(torch_inc_pos, guard_pos)
        self.assertNotIn("torch/extension.h", self.cuh_src)

        # Hook parity between SearchOrchestratorCudaHooks and AutoRegisterSearchOrchestratorKernels
        hook_fields = (
            "launch_snapshot_xfer",
            "launch_bank_gather_scatter",
            "launch_init_metrics",
            "launch_pre_tick_audit",
            "launch_post_tick_reduce",
            "launch_count_active",
        )
        for hf in hook_fields:
            self.assertIn(f"(*{hf})", self.h_src)
            self.assertIn(f"h.{hf} =", self.cuh_src)

        # Strict IEEE-754 intrinsics in .cuh (zero --use_fast_math)
        for intr in ("__fsub_rn", "__fmul_rn", "__fdiv_rn"):
            self.assertIn(intr, self.cuh_src)
        self.assertNotIn("use_fast_math", self.cuh_src)

        # CUDA Graph capture safety: zero D2H sync or host copy between BeginCapture and EndCapture
        cap_begin = self.h_src.index("cudaStreamBeginCapture(")
        cap_end = self.h_src.index("cudaStreamEndCapture(", cap_begin)
        cap_region = self.h_src[cap_begin:cap_end]
        for forbidden in ("cudaStreamSynchronize", "cudaDeviceSynchronize", "cudaMemcpyDeviceToHost", ".item<", ".cpu("):
            self.assertNotIn(forbidden, cap_region, f"Forbidden sync/D2H op {forbidden} inside CUDA Graph capture!")

        # Verify warmup saves and restores all_env_tensors_ around lazy capture
        fn_start = self.h_src.index("get_or_capture_chunk_graph(")
        fn_end = self.h_src.index("void fold_macro_segment_accum(", fn_start)
        fn_body = self.h_src[fn_start:fn_end]
        self.assertIn("saved_env.push_back(t.clone())", fn_body)
        self.assertIn("all_env_tensors_[i].copy_(saved_env[i])", fn_body)

        # Verify update_device_cfg uses stack-local pageable arrays (zero async pinned-buffer overwrite race)
        self.assertNotIn("h_cfg_i32_pinned_", self.h_src)
        self.assertNotIn("h_cfg_f32_pinned_", self.h_src)
        self.assertIn("int32_t hi[ORCH_CFG_I32_COUNT];", self.h_src)
        self.assertIn("float hf[ORCH_CFG_F32_COUNT];", self.h_src)

        # Verify snapshot_bank_gather_scatter_kernel places count on grid.x (maxGridSize[0] = 2^31-1, not grid.y 65535)
        gs_start = self.cuh_src.index("void snapshot_bank_gather_scatter_kernel(")
        gs_end = self.cuh_src.index("void orchestrator_init_metrics_kernel(", gs_start)
        self.assertIn("const int32_t m = static_cast<int32_t>(blockIdx.x);", self.cuh_src[gs_start:gs_end])
        self.assertIn("dim3 grid(static_cast<uint32_t>(count), gy > 0 ? gy : 1u, 1u);", self.cuh_src)

        # Map-agnostic, kart-agnostic, and Strict Scheme A hygiene (zero hardcoded map/kart/competitor leaks)
        for name, src in (
            ("search_orchestrator.h", self.h_src),
            ("kernels/search_orchestrator.cuh", self.cuh_src),
            ("orchestrator.py", self.py_src),
        ):
            for banned in ("village_R01", "1636", "7543.1", "oMYSTICo", "_top6_dataset", "ksv-ref"):
                self.assertNotIn(banned, src, f"Hardcoded map/kart/Scheme-A leak {banned!r} in {name}")

    def test_03_snapshot_bank_0ulp_bitwise_gather_scatter_and_overlapping_clone(self) -> None:
        """SnapshotBank preserves 0-ULP bit patterns (-0.0, subnormals, NaNs, f64, i64, u8, SoA) & race-free clone_slots."""
        env = MockDeterministicKartVecEnv(envs=4, stride_pad=5)
        extra_u8 = torch.tensor([[1, 0, 2], [0, 3, 1], [2, 2, 0], [3, 1, 2]], dtype=torch.uint8)
        extra_bool = torch.tensor([True, False, True, False], dtype=torch.bool)

        # Populate challenging IEEE-754 bit patterns: -0.0, subnormal, custom quiet-NaN payload, large float64, int64
        env.live_device.s["pos"][0] = torch.tensor([-0.0, float.fromhex("0x1p-140"), 42.5], dtype=torch.float32)
        nan_bits = torch.tensor([0x7FC12345, 0xFFC54321, 0x3F800000], dtype=torch.uint32).view(torch.int32)
        env.live_device.s["vel"][1].view(torch.int32).copy_(nan_bits)
        env.pos_lo[:, 0] = torch.tensor([1e-13, -2.5e-12, 3.141592653589793, -0.0], dtype=torch.float64)
        env.live_device.now_i[:] = torch.tensor([10**14 + 1, 10**14 + 2, -99999999999, 77], dtype=torch.int64)
        for e in range(4):
            env.live_device.n_pack[:, e] = torch.arange(90, dtype=torch.float32) + float(e * 100)
            env.live_device.f_pack[:, e] = (torch.arange(34, dtype=torch.float32) + float(e * 10)) * 0.25
        # Sentinel values in padding columns [4..8] of strided SoA must NEVER be clobbered by restore!
        env.live_device.n_pack[:, 4:] = -777.0
        env.live_device.f_pack[:, 4:] = -888.0

        sb = SnapshotBank(env, extra_tensors={"u8_tag": extra_u8, "flag_b": extra_bool})
        self.assertFalse(sb.is_cpp_native)
        self.assertGreater(sb.row_u32, 90 + 34)

        orig_pos_bits = env.live_device.s["pos"].view(torch.int32).clone()
        orig_vel_bits = env.live_device.s["vel"].view(torch.int32).clone()
        orig_pos_lo_bits = env.pos_lo.view(torch.int64).clone()
        orig_now_i = env.live_device.now_i.clone()
        orig_npack_bits = env.live_device.n_pack[:, :4].view(torch.int32).clone()
        orig_fpack_bits = env.live_device.f_pack[:, :4].view(torch.int32).clone()
        orig_u8 = extra_u8.clone()
        orig_bool = extra_bool.clone()

        bank = sb.save()
        self.assertEqual(tuple(bank.shape), (4, sb.row_u32))

        # Corrupt all live tensors
        env.live_device.s["pos"].fill_(999.0)
        env.live_device.s["vel"].zero_()
        env.pos_lo.fill_(123.456)
        env.live_device.now_i.zero_()
        env.live_device.n_pack[:, :4].zero_()
        env.live_device.f_pack[:, :4].zero_()
        extra_u8.zero_()
        extra_bool.fill_(False)

        # Full restore -> bit-exact 0-ULP match (including -0.0 & exact NaN payload!) and untouched SoA padding
        sb.restore(bank)
        self.assertTrue(torch.equal(env.live_device.s["pos"].view(torch.int32), orig_pos_bits))
        self.assertTrue(torch.equal(env.live_device.s["vel"].view(torch.int32), orig_vel_bits))
        self.assertTrue(torch.equal(env.pos_lo.view(torch.int64), orig_pos_lo_bits))
        self.assertTrue(torch.equal(env.live_device.now_i, orig_now_i))
        self.assertTrue(torch.equal(env.live_device.n_pack[:, :4].view(torch.int32), orig_npack_bits))
        self.assertTrue(torch.equal(env.live_device.f_pack[:, :4].view(torch.int32), orig_fpack_bits))
        self.assertTrue(torch.all(env.live_device.n_pack[:, 4:] == -777.0))
        self.assertTrue(torch.all(env.live_device.f_pack[:, 4:] == -888.0))
        self.assertTrue(torch.equal(extra_u8, orig_u8))
        self.assertTrue(torch.equal(extra_bool, orig_bool))

        # Gather subset [3, 1] -> 2-slot bank, then broadcast slot 1 -> envs [0, 2]
        sub_bank = sb.gather(bank, [3, 1])
        self.assertEqual(tuple(sub_bank.shape), (2, sb.row_u32))
        sb.restore(sub_bank, src_indices=1, dst_indices=[0, 2])
        self.assertTrue(torch.equal(env.live_device.s["vel"][0].view(torch.int32), orig_vel_bits[1]))
        self.assertTrue(torch.equal(env.live_device.s["vel"][2].view(torch.int32), orig_vel_bits[1]))
        self.assertTrue(torch.equal(env.live_device.n_pack[:, 0].view(torch.int32), orig_npack_bits[:, 1]))

        # Overlapping in-place clone_slots: src=[2, 0, 2, 1] -> dst=[0, 1, 2, 3]
        expected_perm = bank.index_select(0, torch.tensor([2, 0, 2, 1], dtype=torch.long)).clone()
        bank_copy = bank.clone()
        sb.clone_slots(bank_copy, src_indices=[2, 0, 2, 1], dst_indices=[0, 1, 2, 3])
        self.assertTrue(torch.equal(bank_copy, expected_perm))

    def test_04_multi_step_metrics_airborne_audit_and_reference_equivalence(self) -> None:
        """Single-call CudaSearchOrchestrator matches explicit tick-by-tick replay on all metrics & layouts."""
        B, T = 5, 18
        base_tick = 100

        def _make_configured_env() -> MockDeterministicKartVecEnv:
            e = MockDeterministicKartVecEnv(envs=B, lap_length=3.6, env_laps=2, tick_ms=8, repeat=1)
            # finish_line = 7.2m (~14 ticks at ~180..230 km/h, 0.40..0.52 m/tick)
            # Env 0: clean fast finisher (nitro ignited while 4w grounded, stays held across airborne jump at t=4)
            e.airborne_schedule.add((4, 0))  # holding already-active nitro at t=4 must NOT count as airborne_start!
            # Env 1: ignites nitro (v5=2) while airborne at t=3, and sboost (v0=2, b50>0) while airborne at t=6 -> 2 airborne_starts
            e.airborne_schedule.update({(3, 1), (6, 1), (8, 1)})
            e.b50_schedule.add((6, 1))  # b50>0 at t=6 -> counts! At t=8 b50==0 so v0=2 does NOT count!
            # Env 2: hits wall twice: light brush (12 km/h drop) at t=2, heavy slam (35 km/h drop > 25) at t=7
            e.wall_drop_schedule[(2, 2)] = 12.0
            e.wall_drop_schedule[(7, 2)] = 35.0
            # Env 3: triggers 1 rescue at t=5
            e.rescue_schedule.add((5, 3))
            # Env 4: falls off track (ended=2) at t=6
            e.fall_schedule.add((6, 4))
            e.sync_hazards_for_next_step()
            return e

        wk = np.zeros((T, B, 7), dtype=np.uint8)
        wk[:, :, 0] = 1  # accelerate
        # Env 0: ignite nitro at t=1 (grounded), hold v5=1 across t=2..8 (including airborne t=4), #313 repeat_down at t=2,4
        wk[1, 0, 5] = 2
        wk[2:9, 0, 5] = 1
        wk[2, 0, 2] = 2
        wk[4, 0, 3] = 2
        # Env 1: airborne nitro tap at t=3, airborne sboost at t=6 (b50>0) and t=8 (b50==0)
        wk[3, 1, 5] = 2
        wk[6, 1, 0] = 2
        wk[8, 1, 0] = 2
        # Env 2: exceed ignition while grounded at t=1
        wk[1, 2, 6] = 3

        # 1. Explicit tick-by-tick reference replay
        ref_env = _make_configured_env()
        fin_prog = resolve_env_finish_line_prog(ref_env)
        self.assertAlmostEqual(fin_prog, 7.2)

        ref_air = np.zeros(B, dtype=np.int32)
        ref_wall = np.zeros(B, dtype=np.int32)
        ref_slam = np.zeros(B, dtype=np.int32)
        ref_wdrop = np.zeros(B, dtype=np.float32)
        ref_resc = np.zeros(B, dtype=np.int32)
        ref_fintick = np.full(B, -1, dtype=np.int32)
        ref_donestep = np.full(B, -1, dtype=np.int32)
        ref_outcome = np.zeros(B, dtype=np.int32)
        ref_eff = np.full(B, 999999.0, dtype=np.float32)
        ref_prog = np.zeros(B, dtype=np.float32)
        ref_ps2 = np.zeros(B, dtype=np.int32)
        ref_rdown = np.zeros(B, dtype=np.int32)
        alive = np.ones(B, dtype=np.int32)

        for t in range(T):
            for e in range(B):
                if alive[e] == 0:
                    continue
                if wk[t, e, 2] == 2 or wk[t, e, 3] == 2:
                    ref_rdown[e] += 1
                g4 = bool((ref_env.live_device.s["hit"][e, :4] > 0.5).all().item())
                if not g4:
                    h5 = int(ref_env.held_keys[e, 5].item()) != 0
                    h6 = int(ref_env.held_keys[e, 6].item()) != 0
                    b50 = float(ref_env.live_device.n_pack[34, e].item()) > 0.0
                    v0, v5, v6 = int(wk[t, e, 0]), int(wk[t, e, 5]), int(wk[t, e, 6])
                    if (
                        (v5 in (2, 3) or (v5 == 1 and not h5))
                        or (v6 in (2, 3) or (v6 == 1 and not h6))
                        or (v0 == 2 and b50)
                    ):
                        ref_air[e] += 1
            spd_pre = ref_env.live_device.n_pack[57, :B].clone().numpy()
            prog_pre = ref_env.route_dist.clone().numpy()
            ref_env.step_want_keys(wk[t], active_mask=torch.as_tensor(alive, dtype=torch.int32))
            for e in range(B):
                if alive[e] == 0:
                    continue
                cur_p = float(ref_env.route_dist[e].item())
                cur_s = float(ref_env.live_device.n_pack[57, e].item())
                ref_prog[e] = cur_p
                if float(ref_env.live_device.n_pack[35, e].item()) == 2.0:
                    ref_ps2[e] += 1
                if int(ref_env.dec_wall[e].item()) != 0:
                    ref_wall[e] += 1
                    wd = max(0.0, float(spd_pre[e]) - cur_s)
                    ref_wdrop[e] = max(ref_wdrop[e], wd)
                    if wd > 25.0:
                        ref_slam[e] += 1
                ref_resc[e] = max(ref_resc[e], int(ref_env.rescues[e].item()))
                end_e = int(ref_env.ended[e].item())
                if end_e != 0 and ref_donestep[e] < 0:
                    ref_donestep[e] = t + 1
                    ref_outcome[e] = end_e
                    if end_e == 1:
                        ref_fintick[e] = base_tick + t + 1
                        dp = max(1e-6, cur_p - float(prog_pre[e]))
                        over = max(0.0, cur_p - fin_prog)
                        ref_eff[e] = float(ref_env.race_ms[e].item()) - 8.0 * min(1.0, over / dp)
                    alive[e] = 0

        # 2. Orchestrator evaluation (time-major uint8)
        orch_env = _make_configured_env()
        orch = CudaSearchOrchestrator(orch_env)
        self.assertFalse(orch.is_cpp_native)
        res = orch.evaluate_sequences(wk, base_tick=base_tick, return_numpy=True)

        # Verify expected domain outcomes first:
        self.assertEqual(ref_air.tolist(), [0, 2, 0, 0, 0])
        self.assertEqual(ref_wall.tolist(), [0, 0, 2, 0, 0])
        self.assertEqual(ref_slam.tolist(), [0, 0, 1, 0, 0])
        self.assertEqual(ref_resc.tolist(), [0, 0, 0, 1, 0])
        self.assertEqual(int(ref_outcome[0]), 1)  # Env 0 finished cleanly
        self.assertEqual(int(ref_outcome[4]), 2)  # Env 4 fell

        # Bit-for-bit / 0-ULP equivalence against reference loop
        np.testing.assert_array_equal(res["airborne_starts"], ref_air)
        np.testing.assert_array_equal(res["wall_hits"], ref_wall)
        np.testing.assert_array_equal(res["heavy_slams"], ref_slam)
        np.testing.assert_allclose(res["max_wall_drop_kmh"], ref_wdrop, rtol=0.0, atol=0.0)
        np.testing.assert_array_equal(res["rescues"], ref_resc)
        np.testing.assert_array_equal(res["finish_tick"], ref_fintick)
        np.testing.assert_array_equal(res["done_step"], ref_donestep)
        np.testing.assert_array_equal(res["done_outcome"], ref_outcome)
        np.testing.assert_allclose(res["eff_ms"], ref_eff, rtol=0.0, atol=1e-5)
        np.testing.assert_allclose(res["prog_m"], ref_prog, rtol=0.0, atol=0.0)
        np.testing.assert_array_equal(res["ps2_ticks"], ref_ps2)
        np.testing.assert_array_equal(res["rdown_ticks"], ref_rdown)
        self.assertEqual(res["clean"].tolist(), [True, False, False, False, False])

        # 3. Batch-major (B, T, 7) int32 layout + snapshot restore must produce 100% identical outputs
        orch_env2 = _make_configured_env()
        orch2 = CudaSearchOrchestrator(orch_env2)
        init_bank = orch2.save_snapshot()
        wk_bm_i32 = torch.as_tensor(np.ascontiguousarray(wk.transpose(1, 0, 2)), dtype=torch.int32)
        res_bm = orch2.evaluate_sequences(
            wk_bm_i32,
            time_major=False,
            restore_bank=init_bank,
            base_tick=base_tick,
            return_numpy=True,
        )
        for key in (
            "airborne_starts",
            "wall_hits",
            "heavy_slams",
            "max_wall_drop_kmh",
            "rescues",
            "finish_tick",
            "done_step",
            "done_outcome",
            "eff_ms",
            "prog_m",
            "ps2_ticks",
            "rdown_ticks",
            "clean",
        ):
            np.testing.assert_array_equal(res_bm[key], res[key], err_msg=f"Mismatch on {key} for batch-major input")

    def test_05_early_stop_budget_fail_fast_and_macro_stage_bank(self) -> None:
        """Early-stop terminates before T when all envs finish/fail, & macro 2-phase stage_bank captures commit horizon."""
        B, T = 3, 60
        env = MockDeterministicKartVecEnv(envs=B, lap_length=2.4, env_laps=1, tick_ms=8, repeat=1)
        # Env 0 crosses 2.4m in ~6 ticks; Env 1 hits wall at t=2; Env 2 ignites airborne nitro at t=3
        env.wall_drop_schedule[(2, 1)] = 10.0
        env.airborne_schedule.add((3, 2))
        env.sync_hazards_for_next_step()

        orch = CudaSearchOrchestrator(env)
        parent_bank = orch.save_snapshot(env_indices=[0])  # 1-slot root snapshot
        out_bank = orch.alloc_snapshot_bank(B)

        wk = np.zeros((T, B, 7), dtype=np.uint8)
        wk[:, :, 0] = 1
        wk[3, 2, 5] = 2  # airborne nitro on Env 2 at t=3 -> step 4

        res = orch.evaluate_sequences(
            wk,
            restore_bank=parent_bank,
            capture_out_bank=out_bank,
            max_wall_hits=0,
            max_rescues=0,
            max_airborne_starts=0,
            early_stop=True,
            return_numpy=True,
        )

        # Env 0 finished (outcome=1), Env 1 & Env 2 failed budget (outcome=-1 at steps 3 and 4)
        self.assertEqual(int(res["done_outcome"][0]), 1)
        self.assertEqual(int(res["done_outcome"][1]), -1)
        self.assertEqual(int(res["done_outcome"][2]), -1)
        self.assertEqual(int(res["done_step"][1]), 3)
        self.assertEqual(int(res["done_step"][2]), 4)
        self.assertLess(res["steps_executed"], 10)
        self.assertEqual(env.step_calls, res["steps_executed"])

        # Re-running with early_stop=False from parent_bank yields 0-ULP identical metrics!
        res_no_es = orch.evaluate_sequences(
            wk,
            restore_bank=parent_bank,
            max_wall_hits=0,
            max_rescues=0,
            max_airborne_starts=0,
            early_stop=False,
            return_numpy=True,
        )
        for key in ("airborne_starts", "wall_hits", "finish_tick", "done_step", "done_outcome", "eff_ms", "prog_m"):
            np.testing.assert_array_equal(res_no_es[key], res[key])

        # Multi-segment rollout_macro_batch with receding-horizon stage_bank capture after segment 0
        macro_env = MockDeterministicKartVecEnv(envs=2, lap_length=200.0, env_laps=1)
        macro_orch = CudaSearchOrchestrator(macro_env)
        root_bank = macro_orch.save_snapshot()
        stage_bank = macro_orch.alloc_snapshot_bank(2)
        final_bank = macro_orch.alloc_snapshot_bank(2)

        mcfg = np.zeros((2, 2, 10), dtype=np.float32)
        mcfg[0, 0, 0] = 5.0  # seg 0 env 0: nitro boost macro
        mcfg[0, 1, 0] = 9.0  # seg 0 env 1: repeat_down macro
        mcfg[1, :, 0] = 1.0  # seg 1: cruise

        m_res = macro_orch.evaluate_macros(
            mcfg,
            [6, 10],
            restore_bank=root_bank,
            capture_stage_bank=stage_bank,
            capture_out_bank=final_bank,
            record_wk=True,
        )
        self.assertEqual(m_res["steps_executed"], 16)
        self.assertEqual(tuple(m_res["recorded_wk"].shape), (16, 2, 7))
        self.assertGreater(int(m_res["ps2_ticks"][0].item()), 0)
        self.assertGreater(int(m_res["rdown_ticks"][1].item()), 0)
        prog_final = m_res["prog_m"].clone()

        # Restoring stage_bank must put macro_env back at exact segment-0 boundary (step == 6 < 16)!
        macro_orch.restore_snapshot(stage_bank)
        self.assertEqual(macro_env.steps.tolist(), [6, 6])
        self.assertTrue(torch.all(macro_env.route_dist < prog_final))
        self.assertTrue(torch.all(macro_env.route_dist > 0.0))

        # Restoring final_bank puts macro_env back at step == 16 with exact prog_final
        macro_orch.restore_snapshot(final_bank)
        self.assertEqual(macro_env.steps.tolist(), [16, 16])
        self.assertTrue(torch.equal(macro_env.route_dist, prog_final))

    def test_06_single_env_2d_broadcast_active_mask_and_pre_ended_parent(self) -> None:
        """Verify 2D (T, 7) inputs, broadcast_single_wk, active_mask isolation, auto_reset restore, & pre-ended parent freeze."""
        # 1. Single-env 2D (T, 7) trajectory
        env1 = MockDeterministicKartVecEnv(envs=1, lap_length=2.0, env_laps=1)
        env1.auto_reset = True
        orch1 = CudaSearchOrchestrator(env1)
        wk_2d = np.zeros((12, 7), dtype=np.uint8)
        wk_2d[:, 0] = 1
        r1 = orch1.evaluate_sequences(wk_2d, base_tick=50)
        self.assertTrue(bool(r1["finished"][0].item()))
        self.assertGreater(int(r1["finish_tick"][0].item()), 50)
        # auto_reset must be restored back to True after rollout
        self.assertTrue(env1.auto_reset)

        # 2. Multi-env broadcast_single_wk + active_mask isolation + pre-ended beam parent freeze
        env4 = MockDeterministicKartVecEnv(envs=4, lap_length=10.0, env_laps=1)
        # Pre-finish env 0 before snapshot capture (simulating an already-finished beam parent in parent_bank)
        env4.ended[0] = 1
        env4.race_ms[0] = 1024.0
        env4.route_dist[0] = 10.15
        orch4 = CudaSearchOrchestrator(env4)
        p_bank = orch4.save_snapshot()

        res4 = orch4.evaluate_sequences(
            wk_2d,
            broadcast_single_wk=True,
            restore_bank=p_bank,
            active_mask=[1, 0, 1, 0],
            base_tick=200,
            deactivate_done=True,
            return_numpy=True,
        )
        # Env 0 was pre-finished: frozen immediately at done_step=0, finish_tick=200, prog_m=10.15
        self.assertEqual(int(res4["done_step"][0]), 0)
        self.assertEqual(int(res4["done_outcome"][0]), 1)
        self.assertEqual(int(res4["finish_tick"][0]), 200)
        self.assertAlmostEqual(float(res4["prog_m"][0]), 10.15, places=5)
        self.assertEqual(int(env4.steps[0].item()), 0)

        # Envs 1 & 3 were masked inactive: 0 steps, 0 prog_m
        self.assertEqual(int(env4.steps[1].item()), 0)
        self.assertEqual(int(env4.steps[3].item()), 0)
        self.assertEqual(float(res4["prog_m"][1]), 0.0)
        self.assertEqual(float(res4["prog_m"][3]), 0.0)

        # Env 2 ran all 12 steps cleanly
        self.assertEqual(int(env4.steps[2].item()), 12)
        self.assertGreater(float(res4["prog_m"][2]), 4.5)

    def test_07_top_level_import_binds_cpp_native_loader(self) -> None:
        """Top-level `import orchestrator` (__package__ == '') resolves `from loader import CudaNativeEngine` cleanly."""
        import orchestrator as top_orch

        self.assertIn(top_orch.__package__, ("", None))

        class _MockCppOrch:
            def __init__(self, ctx: Any, env_d: dict[str, Any], snap_bank: Any) -> None:
                self.ctx = ctx
                self.env_d = env_d
                self.snap_bank = snap_bank

        class _MockExt:
            KartSnapshotBank = object
            KartSearchOrchestrator = _MockCppOrch

        class _MockCudaNativeEngine:
            def __init__(self, base_env: Any, **kwargs: Any) -> None:
                self.base_env = base_env
                self.kwargs = kwargs
                self.ctx = object()
                self.ext = _MockExt()

            def _build_dicts(self) -> tuple[dict, dict, dict, dict]:
                return {}, {}, {}, {"route_dist": self.base_env.route_dist}

        fake_loader = types.ModuleType("loader")
        fake_loader.CudaNativeEngine = _MockCudaNativeEngine  # type: ignore[attr-defined]

        env = MockDeterministicKartVecEnv(envs=2)
        orch = top_orch.CudaSearchOrchestrator(env, force_cpu_fallback=True)
        self.assertFalse(orch.is_cpp_native)

        prev_loader = sys.modules.get("loader")
        sys.modules["loader"] = fake_loader
        try:
            orch._try_bind_cpp_native(cache_dir=None, verbose=False)
        finally:
            if prev_loader is None:
                sys.modules.pop("loader", None)
            else:
                sys.modules["loader"] = prev_loader

        self.assertTrue(orch.is_cpp_native)
        self.assertIsInstance(orch._native_engine, _MockCudaNativeEngine)
        self.assertIsInstance(orch._cpp_orch, _MockCppOrch)

    def test_08_orchestrator_uses_build_env_dict_without_invalidating_pinned_scene(self) -> None:
        """P0 regression: binding/rebinding CudaSearchOrchestrator must NEVER clear _pinned_refs or call _build_dicts."""
        import orchestrator as top_orch

        class _MockCppBank:
            pass

        class _MockCppOrch:
            def __init__(self, ctx: Any, env_d: dict[str, Any], snap_bank: Any) -> None:
                self.ctx = ctx
                self.env_d = env_d
                self.snap_bank = snap_bank
                self.rebind_calls = 0

            def rebind(self, ctx: Any, env_d: dict[str, Any], snap_bank: Any) -> None:
                self.ctx = ctx
                self.env_d = env_d
                self.snap_bank = snap_bank
                self.rebind_calls += 1

        class _MockExt:
            @staticmethod
            def KartSnapshotBank(*args: Any, **kwargs: Any) -> Any:
                return _MockCppBank()

            KartSearchOrchestrator = _MockCppOrch

        env = MockDeterministicKartVecEnv(envs=2)
        pinned_scene_t = torch.arange(16, dtype=torch.int32)
        orig_ptr = int(pinned_scene_t.data_ptr())

        class _MockNativeEngine:
            def __init__(self, base_env: Any) -> None:
                self.vec_env = base_env
                self.ctx = object()
                self.ext = _MockExt()
                self._pinned_refs = [pinned_scene_t]
                self.build_dicts_calls = 0
                self.build_env_dict_calls = 0
                self.refresh_calls = 0

            def _build_dicts(self) -> tuple[dict, dict, dict, dict]:
                self.build_dicts_calls += 1
                raise AssertionError("Orchestrator must call build_env_dict(), not _build_dicts()!")

            def build_env_dict(self) -> dict[str, Any]:
                self.build_env_dict_calls += 1
                return {"route_dist": self.vec_env.route_dist}

            def refresh_bindings(self) -> None:
                self.refresh_calls += 1

        eng = _MockNativeEngine(env)
        env._cuda_native_engine = eng

        orch = top_orch.CudaSearchOrchestrator(env, force_cpu_fallback=True)
        fake_loader = types.ModuleType("loader")
        fake_loader.CudaNativeEngine = _MockNativeEngine  # type: ignore[attr-defined]
        prev_loader = sys.modules.get("loader")
        sys.modules["loader"] = fake_loader
        try:
            orch._try_bind_cpp_native(cache_dir=None, verbose=False)
            orch.refresh_bindings()
        finally:
            if prev_loader is None:
                sys.modules.pop("loader", None)
            else:
                sys.modules["loader"] = prev_loader

        self.assertEqual(eng.build_dicts_calls, 0)
        self.assertGreaterEqual(eng.build_env_dict_calls, 2)
        self.assertEqual(eng.refresh_calls, 1)
        self.assertEqual(len(eng._pinned_refs), 1)
        self.assertEqual(int(eng._pinned_refs[0].data_ptr()), orig_ptr)

    def test_09_loader_scene_derived_cache_and_cpp_context_pinning(self) -> None:
        """P0 regression: loader._build_dicts preserves _pinned_refs & scene derived data_ptr; C++ pins tensors."""
        import loader as loader_mod

        B = 2
        ntri = 2
        gw, gh = 2, 2
        sc = types.SimpleNamespace(
            t_a=torch.tensor([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=torch.float32),
            t_b=torch.tensor([[1.0, 0.0, 0.0], [2.0, 0.0, 0.0]], dtype=torch.float32),
            t_c=torch.tensor([[0.0, 0.0, 1.0], [1.0, 0.0, 1.0]], dtype=torch.float32),
            t_ab=torch.tensor([[1.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=torch.float32),
            t_ac=torch.tensor([[0.0, 0.0, 1.0], [0.0, 0.0, 1.0]], dtype=torch.float32),
            t_ny=torch.tensor([1.0, 0.0], dtype=torch.float32),
            t_miny=torch.tensor([0.0, -1.0], dtype=torch.float32),
            t_maxy=torch.tensor([0.0, 2.0], dtype=torch.float32),
            t_normal=torch.tensor([[0.0, 1.0, 0.0], [1.0, 0.0, 0.0]], dtype=torch.float32),
            t_surface=torch.zeros((ntri,), dtype=torch.int32),
            t_factor=torch.ones((ntri,), dtype=torch.float32),
            t_rail=torch.zeros((ntri,), dtype=torch.int32),
            t_aux=torch.zeros((ntri, 4), dtype=torch.float32),
            t_rc_id=torch.full((ntri,), -1, dtype=torch.int32),
            t_rc_kind=torch.zeros((ntri,), dtype=torch.int32),
            t_rc_params=torch.zeros((ntri, 4), dtype=torch.float32),
            grid_off=torch.tensor([0, 2, 2, 2, 2], dtype=torch.int32),
            grid_items=torch.tensor([0, 1], dtype=torch.int32),
            gx0=0,
            gy0=0,
            gw=gw,
            gh=gh,
            count=ntri,
        )
        ld = types.SimpleNamespace(
            live_scene=sc,
            KMAX=4,
            has_special=False,
            has_consumers=False,
            dt=0.004,
            shape_c={
                "half_w": torch.tensor([0.5]),
                "half_l": torch.tensor([1.0]),
                "raw_h": torch.tensor([0.5]),
                "sx": torch.tensor([1.0]),
                "sy": torch.tensor([1.0]),
            },
            wheel_pos=torch.tensor([0.5]),
            obb_voff=torch.tensor([0.2]),
            obb_hx=torch.tensor([0.5]),
            obb_hy=torch.tensor([0.3]),
            obb_hz=torch.tensor([1.0]),
            s={
                "pos": torch.zeros((B, 3), dtype=torch.float32),
                "vel": torch.zeros((B, 3), dtype=torch.float32),
                "ang": torch.zeros((B, 3), dtype=torch.float32),
                "right": torch.zeros((B, 3), dtype=torch.float32),
                "forward": torch.zeros((B, 3), dtype=torch.float32),
                "up": torch.zeros((B, 3), dtype=torch.float32),
                "hit": torch.ones((B, 4), dtype=torch.float32),
                "normals": torch.zeros((B, 4, 3), dtype=torch.float32),
                "comp": torch.zeros((B, 4), dtype=torch.float32),
                "delta": torch.zeros((B, 4), dtype=torch.float32),
                "avg_n": torch.zeros((B, 3), dtype=torch.float32),
                "sv": torch.zeros((B, 3), dtype=torch.float32),
                "aux": torch.zeros((B, 4), dtype=torch.float32),
                "grounded": torch.ones((B,), dtype=torch.int32),
                "obstacle": torch.zeros((B,), dtype=torch.int32),
                "surface": torch.zeros((B,), dtype=torch.int32),
                "road_factor": torch.ones((B,), dtype=torch.float32),
                "rail": torch.zeros((B,), dtype=torch.int32),
                "rail_id": torch.zeros((B,), dtype=torch.int32),
                "rc_id": torch.zeros((B,), dtype=torch.int32),
                "gravity": torch.zeros((B, 3), dtype=torch.float32),
                "special_n": torch.zeros((B, 3), dtype=torch.float32),
                "staged_f": torch.zeros((B, 3), dtype=torch.float32),
                "staged_t": torch.zeros((B, 3), dtype=torch.float32),
                "force": torch.zeros((B, 3), dtype=torch.float32),
                "torque": torch.zeros((B, 3), dtype=torch.float32),
                "extra": torch.zeros((B, 4), dtype=torch.float32),
            },
            n_pack=torch.zeros((64, B), dtype=torch.float32),
            f_pack=torch.zeros((32, B), dtype=torch.float32),
            now_i=torch.zeros((B,), dtype=torch.int32),
            moto_i=torch.zeros((B,), dtype=torch.int32),
            fwd_in=torch.zeros((B,), dtype=torch.float32),
            rev_in=torch.zeros((B,), dtype=torch.float32),
            raw_steer=torch.zeros((B,), dtype=torch.float32),
            inverted=torch.zeros((B,), dtype=torch.int32),
            visual_mode=torch.zeros((B,), dtype=torch.int32),
            mode0=torch.zeros((B,), dtype=torch.int32),
            item_mode_t=torch.zeros((B,), dtype=torch.int32),
            substep_consts=torch.zeros((16,), dtype=torch.float32),
        )
        gm = types.SimpleNamespace(
            n_sections=1,
            first=0,
            lap_target=2,
            sec_len=torch.ones((1,), dtype=torch.float32),
            out_start=torch.zeros((2,), dtype=torch.int32),
            out_to=torch.zeros((1,), dtype=torch.int32),
            out_final=torch.zeros((1,), dtype=torch.int32),
            out_norm=torch.zeros((1, 3), dtype=torch.float32),
            out_tri=torch.zeros((1, 9), dtype=torch.float32),
            in_start=torch.zeros((2,), dtype=torch.int32),
            in_from=torch.zeros((1,), dtype=torch.int32),
            in_norm=torch.zeros((1, 3), dtype=torch.float32),
            in_tri=torch.zeros((1, 9), dtype=torch.float32),
            frame_start=torch.zeros((2,), dtype=torch.int32),
            frame_pos=torch.zeros((1, 3), dtype=torch.float32),
            frame_fwd=torch.zeros((1, 3), dtype=torch.float32),
            frame_up=torch.zeros((1, 3), dtype=torch.float32),
            frame_prefix=torch.zeros((1,), dtype=torch.float32),
            gate_out_c=torch.zeros((1, 3), dtype=torch.float32),
            gate_out_n=torch.zeros((1, 3), dtype=torch.float32),
            next_sec=torch.zeros((1,), dtype=torch.int32),
            chord=torch.ones((1,), dtype=torch.float32),
            progress_metres=torch.zeros((1,), dtype=torch.float32),
            branch_start=torch.zeros((2,), dtype=torch.int32),
            branch_exits=torch.zeros((1,), dtype=torch.int32),
            shortcut_preferred=torch.zeros((1,), dtype=torch.int32),
            has_branch=False,
        )
        fake_vec = types.SimpleNamespace(
            envs=B,
            live_device=ld,
            gpu_meta=gm,
            substeps_per_tick=2,
            repeat=1,
            tick_ms=8,
            slot_cap=2,
            env_laps=2,
            anim_max_state=8,
            drift_max_gauge=1.0,
            drift_boost_tick=1.0,
            normal_booster_time=3.0,
            team_booster_time=3.5,
            start_booster_time=1.0,
            inst_gauge_len=1.0,
            inst_min_usable=0.5,
            inst_cooldown_u32=0,
            inst_min_vel_loss=0.0,
            charge_wall=0.0,
            charge_wall_added=0.0,
            charger_use_count_u32=0,
            charger_use_time=0.0,
            dual_trans_low=0.0,
            dual_tick_min=0.0,
            dual_tick_max=0.0,
            wall_coll_cooldown_u32=0,
            wall_max_loss=0.0,
            wall_min_loss=0.0,
            auto_charge_low_vis=0.0,
            transform_time_vis=0.0,
            options=types.SimpleNamespace(shortcut_reward=0.0, shortcut_penalty=0.0),
            item_mode=False,
            team_booster=False,
            team_direct=False,
            grip_mode=False,
            dual_enabled=True,
            dual_auto=False,
            dual_auto_arm=False,
            transform_auto=False,
            js_parity=True,
        )
        for attr in (
            "pos_lo", "vel_lo", "fresh_vec", "fresh_num", "fresh_flg",
            "anim_has_clip", "anim_dur", "anim_next", "held_keys", "ordered_held",
            "ordered_rescues", "ordered_valid", "ordered_acc_meta", "ordered_tacho_ms",
            "want_keys", "decoded", "acc_i32", "drift_time", "drift_dir",
            "speed_slots", "slot_dis", "nitro", "team_q", "team_q_len", "team_win_end",
            "anim_state", "anim_entered", "anim_override", "anim_last_ps",
            "saved_accel", "saved_drag", "last_pos", "route_sec", "route_lap",
            "route_local", "route_comp", "route_dist", "rl_sec", "rl_base",
            "sec_before", "steps", "wall_flag", "official", "prev_act",
            "now_ms", "start_at", "race_ms", "charger_exp", "low_spd_at",
            "shortcut_bonus", "shortcut_awarded", "shortcut_base_lap",
            "shortcut_choices", "shortcut_entries", "rescues", "rescue_grace",
            "act_active", "ended", "dec_wall", "dec_rescued", "dec_nitro_grants",
            "macro_rdown_step", "macro_rdown_dir", "_k_running", "_k_pre_ps",
            "_k_acc_i32", "_k_acc_f32",
        ):
            setattr(fake_vec, attr, torch.zeros((B,), dtype=torch.float32))

        eng = object.__new__(loader_mod.CudaNativeEngine)
        eng.vec_env = fake_vec
        eng.envs = B
        eng._pinned_refs = []
        eng._scene_derived_cache = {}

        scene1, route1, cfg1, env1 = eng._build_dicts()
        eng._update_pinned_refs(scene1, route1, env1)
        pinned_before = list(eng._pinned_refs)
        self.assertGreater(len(pinned_before), 50)

        derived_keys = (
            "floor_grid_off", "floor_grid_items",
            "tri_f4_0", "tri_f4_1", "tri_f4_2",
            "obb_tri_f4_0", "obb_tri_f4_1", "obb_tri_f4_2",
            "cell_min_y", "cell_max_y",
        )
        ptrs1 = {k: int(scene1[k].data_ptr()) for k in derived_keys}

        # Repeated _build_dicts() MUST NOT clear _pinned_refs and MUST reuse exact derived tensors
        scene2, _, _, env2 = eng._build_dicts()
        self.assertEqual(len(eng._pinned_refs), len(pinned_before))
        for k in derived_keys:
            self.assertEqual(int(scene2[k].data_ptr()), ptrs1[k], f"Derived tensor '{k}' reallocated!")
            self.assertIs(scene2[k], scene1[k])

        env_only = eng.build_env_dict()
        self.assertEqual(set(env_only.keys()), set(env1.keys()))
        self.assertEqual(set(env2.keys()), set(env1.keys()))
        for k, t in env1.items():
            self.assertEqual(int(env_only[k].data_ptr()), int(t.data_ptr()))

        # Static C++ contract check: KartCudaContext retains strong at::Tensor refs in pinned_tensors_
        cpp_src = (Path(__file__).resolve().parent / "kart_cuda_ext.cpp").read_text(encoding="utf-8")
        self.assertIn("std::vector<at::Tensor> pinned_tensors_;", cpp_src)
        self.assertIn("pinned_tensors_.swap(next_pinned);", cpp_src)
        self.assertIn("collect_dict_tensors(scene_d, next_pinned);", cpp_src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
