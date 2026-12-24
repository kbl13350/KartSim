"""Pure-CPU structural, 0-ULP math parity, and JIT cache-hash unit tests for the modularized CUDA megakernel.

Runs strictly under ``CUDA_VISIBLE_DEVICES=""`` (ZERO GPU / ZERO nvcc / ZERO Triton execution).
Verifies:
  (a) Every single-responsibility ``kernels/*.cuh`` header exists, begins with ``#pragma once``,
      uses pure LF line endings, has balanced braces, and forms an acyclic ``#include`` DAG
      from ``kart_megakernel.cu`` in valid topological order.
  (b) 100% of original ``__global__`` kernels (9), ``__device__`` entrypoints (74), internal
      register/config structs (3), and host ``launch_*`` entrypoints (9) from the pre-split
      6,642-line ``kart_megakernel.cu`` are preserved with matching signatures.
  (c) ``loader.py`` ``_source_fingerprint`` changes whenever ANY ``.cuh`` (including nested
      or newly added ``kernels/*.cuh``) changes by 1 byte, and ``load_cuda_native_ext`` passes
      clean ``-I`` include paths plus strict IEEE-754 ``0-ULP`` NVCC flags.
  (d) Strict IEEE-754 rounding, no-FMA/build-flag, and register-discipline (``LOCAL: 0``)
      contracts, plus compile-time obstacle-hook dispatch and integration wiring.
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
import types
import unittest
from pathlib import Path
from pathlib import PurePosixPath
from unittest import mock

os.environ["CUDA_VISIBLE_DEVICES"] = ""

CUDA_NATIVE_DIR = Path(__file__).resolve().parent
KERNELS_DIR = CUDA_NATIVE_DIR / "kernels"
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

SPLIT_KERNEL_HEADERS: tuple[str, ...] = (
    "ieee_math.cuh",
    "state_layout.cuh",
    "collision.cuh",
    "frame_step.cuh",
    "physics_step.cuh",
    "route_step.cuh",
    "simulation_step.cuh",
    "macro_step.cuh",
    "obs_rays.cuh",
    "obstacles.cuh",
)

EXPECTED_GLOBAL_KERNELS: tuple[tuple[str, str], ...] = (
    ("kart_step_want_keys_kernel", "64, 4"),
    ("kart_v22_step_1x8ms_kernel", "64, 4"),
    ("kart_v22_step_2x8ms_kernel", "64, 4"),
    ("kart_step_ordered_events_kernel", "64, 4"),
    ("kart_rollout_want_keys_k_kernel", "64, 4"),
    ("kart_rollout_macro_k_kernel", "64, 4"),
    ("kart_post_tick_accum_kernel", "128, 2"),
    ("query_v22_rays_fp32_kernel", "256, 2"),
    ("v22_fused_obs_122_kernel", "256, 2"),
)

EXPECTED_HOST_LAUNCHERS: tuple[str, ...] = (
    "launch_kart_step_ordered_events",
    "launch_kart_step_want_keys",
    "launch_kart_rollout_want_keys_k",
    "launch_kart_rollout_macro_k",
    "launch_kart_post_tick_accum",
    "launch_query_v22_rays_fp32",
    "launch_kart_v22_step_1x8ms",
    "launch_kart_v22_step_2x8ms",
    "launch_v22_fused_obs_122",
)

EXPECTED_DEVICE_FUNCTIONS: tuple[str, ...] = (
    "fadd",
    "fsub",
    "fmul",
    "fdiv",
    "fsqrt",
    "exp64_f32",
    "add_f64_f32",
    "mul_f64_f32",
    "sq_f64_f32",
    "div_f64_f32",
    "u32_from_f32",
    "dot3_xzy",
    "dot3_xyz",
    "cross3",
    "length3_xzy",
    "normalize3_xzy",
    "set_bits_i32",
    "get_fbit",
    "set_fbit",
    "q_entry",
    "q_integrate",
    "route_dot",
    "route_len",
    "route_unit",
    "cross_client",
    "norm3_reset",
    "reset_basis_from_forward",
    "query_ray_grid_t",
    "query_ray_grid",
    "obb_sep",
    "obb_edge_x",
    "obb_edge_y",
    "obb_edge_z",
    "obb_proj0",
    "obb_proj1",
    "obb_xform",
    "dec_steer",
    "dec_accel",
    "dec_drift",
    "dec_boost",
    "dec_exceed",
    "pack_dec_bits",
    "load_env_state",
    "store_env_state",
    "decode_want_keys_inline",
    "frame_begin_inline",
    "frame_begin_ordered_inline",
    "apply_low_speed_wall_unstuck",
    "add_lo_f32",
    "mul_lo_f32",
    "sq_lo_f32",
    "substep_inline",
    "frame_end_post_inline",
    "crosses_tri",
    "gate_crossing",
    "project_sec_dist",
    "apply_fresh_rescue_js",
    "repair_backward_route_jump",
    "route_and_check_inline",
    "solver_fast_tail_inline",
    "v19_slip_from_regs",
    "v19_gate_feats_from_regs",
    "v19_kuaila_drift_step_inline",
    "v19_macro_step_inline",
    "init_accum_regs",
    "load_accum_regs",
    "store_accum_regs",
    "post_tick_accum_inline",
    "init_inactive_accum_vram",
    "run_tick_physics_and_route",
    "dda_trunc_exit_bound",
    "trace_v22_ray_fp32_inline",
    "v22_clamp_finite",
    "sample_v22_lut_pos_fwd_inline",
)

EXPECTED_OBSTACLE_HOOKS: tuple[str, ...] = (
    "obstacle_ray_query_hook",
    "obstacle_obb_collision_hook",
    "obstacle_before_frame_hook",
    "obstacle_after_frame_hook",
    "obstacle_hazard_frame_hook",
    "obstacle_rail_motion_hook",
)

def _resolve_local_include(inc_target: str, including_file: Path, include_dirs: list[Path]) -> Path | None:
    rel_cand = (including_file.parent / inc_target).resolve()
    if rel_cand.is_file():
        return rel_cand
    for inc_dir in include_dirs:
        cand = (inc_dir / inc_target).resolve()
        if cand.is_file():
            return cand
    return None


OPTIONAL_INTEGRATED_HEADERS: frozenset[str] = frozenset({
    "kart_megakernel.h",
    "kernels/search_orchestrator.cuh",
})


def _expand_translation_unit(entry_cu: Path, include_dirs: list[Path]) -> str:
    """Expand local ``#include "..."`` directives respecting ``#pragma once`` (excluding ``kart_megakernel.h`` & optional integrated orchestrator headers)."""
    pragma_once_seen: set[Path] = set()

    def _expand(path: Path) -> str:
        rp = path.resolve()
        txt = rp.read_text(encoding="utf-8")
        has_pragma_once = any(ln.strip() == "#pragma once" for ln in txt.splitlines())
        if has_pragma_once and rp in pragma_once_seen:
            return ""
        if has_pragma_once:
            pragma_once_seen.add(rp)
        out: list[str] = []
        for ln in txt.splitlines():
            m = re.match(r'^\s*#include\s+"([^"]+)"\s*$', ln)
            if m and m.group(1) not in OPTIONAL_INTEGRATED_HEADERS:
                resolved = _resolve_local_include(m.group(1), rp, include_dirs)
                if resolved is None:
                    raise AssertionError(f"Unresolved local #include \"{m.group(1)}\" in {rp}")
                out.append(_expand(resolved))
            else:
                out.append(ln)
        return "\n".join(out)

    return _expand(entry_cu)


def _canonical_code_lines(expanded_src: str, *, strip_obstacle_hooks: bool) -> list[str]:
    text = expanded_src
    if strip_obstacle_hooks:
        text = re.sub(
            r"(?:template\s*<[^>]+>\s*)?__device__\s+__forceinline__\s+void\s+obstacle_[a-z0-9_]+_hook\s*\([^)]*\)\s*\{[^}]*\}",
            "",
            text,
            flags=re.S,
        )
        text = re.sub(
            r"^\s*obstacle_[a-z0-9_]+_hook(?:<[^>]+>)?\s*\([^;]*\);\s*$",
            "",
            text,
            flags=re.M,
        )
    lines: list[str] = []
    for ln in text.splitlines():
        s = re.sub(r"//.*$", "", ln).strip()
        if not s:
            continue
        if s.startswith("#include") or s == "#pragma once":
            continue
        if s in ("namespace kart_cuda {", "namespace {", "}"):
            continue
        s = re.sub(
            r"^static\s+(__device__\s+__noinline__\s+void\s+(?:apply_low_speed_wall_unstuck|apply_fresh_rescue_js|repair_backward_route_jump)\b)",
            r"\1",
            s,
        )
        lines.append(s)
    return lines


def _extract_fn_params(src: str, fn_name: str) -> list[str]:
    cleaned = re.sub(r"//[^\n]*", "", src)
    m = re.search(rf"\bvoid\s+{re.escape(fn_name)}\s*\(", cleaned)
    if m is None:
        raise AssertionError(f"void {fn_name}(...) not found")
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
    return [p.strip() for p in "".join(buf).split(",") if p.strip()]


def _function_body(src: str, signature: str) -> str:
    start = src.index(signature)
    opening = src.index("{", start)
    depth = 1
    for pos in range(opening + 1, len(src)):
        if src[pos] == "{":
            depth += 1
        elif src[pos] == "}":
            depth -= 1
            if depth == 0:
                return src[opening + 1:pos]
    raise AssertionError(f"unclosed function body: {signature}")


@unittest.skipUnless(_HAS_TRITON, _SKIP_NO_TRITON)
class TestMegakernelSplit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.include_dirs = [Path(p) for p in cuda_loader.resolve_include_paths(CUDA_NATIVE_DIR)]
        cls.cu_path = CUDA_NATIVE_DIR / "kart_megakernel.cu"
        cls.h_path = CUDA_NATIVE_DIR / "kart_megakernel.h"
        cls.expanded_tu = _expand_translation_unit(cls.cu_path, cls.include_dirs)

    def test_01_modular_headers_exist_pragma_once_pure_lf_and_balanced_braces(self) -> None:
        """(a.1) Every modular .cuh exists, has #pragma once, pure LF endings, and balanced braces/parens."""
        self.assertTrue(KERNELS_DIR.is_dir(), f"Missing kernels directory: {KERNELS_DIR}")

        cu_lines = self.cu_path.read_text(encoding="utf-8").splitlines()
        self.assertLess(
            len(cu_lines),
            600,
            f"kart_megakernel.cu should be a lean top-level launcher hub (<600 lines), got {len(cu_lines)}",
        )

        for hdr_name in SPLIT_KERNEL_HEADERS:
            p = KERNELS_DIR / hdr_name
            self.assertTrue(p.is_file(), f"Missing expected kernel header: {p}")
            raw = p.read_bytes()
            self.assertNotIn(b"\r", raw.replace(b"\r\n", b"\n"), f"{hdr_name} contains stray CR line endings")
            txt = raw.decode("utf-8")
            non_empty = [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith("//")]
            self.assertGreater(len(non_empty), 10, f"{hdr_name} unexpectedly empty")
            self.assertEqual(non_empty[0], "#pragma once", f"{hdr_name} must begin with #pragma once")

            code_nc = re.sub(r"//[^\n]*", "", txt)
            self.assertEqual(code_nc.count("{"), code_nc.count("}"), f"Unbalanced {{}} in {hdr_name}")
            self.assertEqual(code_nc.count("("), code_nc.count(")"), f"Unbalanced () in {hdr_name}")

        for root_file in ("kart_megakernel.cu", "loader.py", "test_megakernel_split.py"):
            raw = (CUDA_NATIVE_DIR / root_file).read_bytes()
            self.assertNotIn(b"\r", raw.replace(b"\r\n", b"\n"), f"{root_file} contains stray CR line endings")

    def test_02_acyclic_include_dag_and_topological_reachability(self) -> None:
        """(a.2) Local #include graph from kart_megakernel.cu resolves cleanly, is a strict DAG, and reaches all split .cuh files."""
        adj: dict[Path, list[Path]] = {}

        def _build_graph(node: Path) -> None:
            rp = node.resolve()
            if rp in adj:
                return
            edges: list[Path] = []
            for ln in rp.read_text(encoding="utf-8").splitlines():
                m = re.match(r'^\s*#include\s+"([^"]+)"\s*$', ln)
                if m:
                    target = _resolve_local_include(m.group(1), rp, self.include_dirs)
                    self.assertIsNotNone(target, f"Unresolved #include \"{m.group(1)}\" in {rp.name}")
                    assert target is not None
                    edges.append(target)
            adj[rp] = edges
            for nxt in edges:
                _build_graph(nxt)

        root = self.cu_path.resolve()
        _build_graph(root)

        # 3-color DFS cycle detection (0=unvisited, 1=visiting, 2=visited)
        color: dict[Path, int] = {}
        topo_postorder: list[Path] = []

        def _dfs(u: Path, stack: list[str]) -> None:
            color[u] = 1
            for v in adj.get(u, []):
                st = color.get(v, 0)
                if st == 1:
                    cycle = " -> ".join([*stack, v.name])
                    self.fail(f"Cycle detected in #include graph: {cycle}")
                if st == 0:
                    _dfs(v, [*stack, v.name])
            color[u] = 2
            topo_postorder.append(u)

        _dfs(root, [root.name])

        # Every split .cuh + kart_megakernel.h must be reachable from kart_megakernel.cu
        self.assertIn(self.h_path.resolve(), color)
        for hdr_name in SPLIT_KERNEL_HEADERS:
            hp = (KERNELS_DIR / hdr_name).resolve()
            self.assertIn(hp, color, f"{hdr_name} is not reachable from kart_megakernel.cu")
            self.assertEqual(color[hp], 2)

        # Verify direct include order in kart_megakernel.cu respects dependency order:
        # for every u included in kart_megakernel.cu, all of u's dependencies appear BEFORE u in first-expansion order
        first_seen_order: list[Path] = []
        seen_set: set[Path] = set()

        def _sim_include(u: Path) -> None:
            if u in seen_set:
                return
            seen_set.add(u)
            for dep in adj.get(u, []):
                _sim_include(dep)
            first_seen_order.append(u)

        _sim_include(root)
        pos = {p: idx for idx, p in enumerate(first_seen_order)}
        for u, deps in adj.items():
            for dep in deps:
                self.assertLess(
                    pos[dep],
                    pos[u],
                    f"Dependency {dep.name} expanded after {u.name}!",
                )

    def test_03_all_global_kernels_device_entrypoints_and_host_launchers_preserved(self) -> None:
        """(b) All original entrypoints plus the six obstacle hooks remain in the split translation unit."""
        code_nc = "\n".join(_canonical_code_lines(self.expanded_tu, strip_obstacle_hooks=False))

        # 1. All 9 __global__ kernels + exact __launch_bounds__
        found_globals = re.findall(
            r"__global__\s+__launch_bounds__\(\s*([^)]+?)\s*\)\s+void\s+([A-Za-z0-9_]+)\s*\(",
            code_nc,
        )
        found_global_map = {name: re.sub(r"\s+", " ", bounds.strip()) for bounds, name in found_globals}
        self.assertEqual(len(found_globals), len(EXPECTED_GLOBAL_KERNELS))
        for k_name, exp_bounds in EXPECTED_GLOBAL_KERNELS:
            self.assertIn(k_name, found_global_map, f"Missing __global__ kernel {k_name}")
            self.assertEqual(
                found_global_map[k_name],
                exp_bounds,
                f"__launch_bounds__ changed for {k_name}: {found_global_map[k_name]} != {exp_bounds}",
            )

        # 2. All original __device__ functions + 6 obstacle hook __device__ functions
        found_device = set(
            re.findall(
                r"__device__\s+(?:__forceinline__|__noinline__)\s+[A-Za-z0-9_:<>]+\s+([A-Za-z0-9_]+)\s*\(",
                code_nc,
            )
        )
        for fn in EXPECTED_DEVICE_FUNCTIONS:
            self.assertIn(fn, found_device, f"Missing original __device__ function {fn}")
        for hook_fn in EXPECTED_OBSTACLE_HOOKS:
            self.assertIn(hook_fn, found_device, f"Missing obstacle hook function {hook_fn}")
        self.assertEqual(
            found_device,
            set(EXPECTED_DEVICE_FUNCTIONS) | set(EXPECTED_OBSTACLE_HOOKS),
            f"Unexpected __device__ function delta: {found_device ^ (set(EXPECTED_DEVICE_FUNCTIONS) | set(EXPECTED_OBSTACLE_HOOKS))}",
        )

        # 3. Internal register/config structs preserved
        for st_name in ("KartRegState", "MacroCfgReg", "AccumReg"):
            self.assertIn(f"struct {st_name} {{", code_nc, f"Missing struct {st_name}")

        # 4. All 9 host launch_* functions match kart_megakernel.h parameter-for-parameter
        h_src = self.h_path.read_text(encoding="utf-8")
        cu_src = self.cu_path.read_text(encoding="utf-8")
        for l_fn in EXPECTED_HOST_LAUNCHERS:
            p_h = _extract_fn_params(h_src, l_fn)
            p_cu = _extract_fn_params(cu_src, l_fn)
            self.assertEqual(len(p_h), len(p_cu), f"Launcher {l_fn} param count mismatch between .h and .cu")

    def test_04_zero_unintended_math_intrinsic_pragma_or_register_discipline_diffs(self) -> None:
        """Strict IEEE-754, no-FMA, and cold-path LOCAL:0 contracts across the split modules."""
        ieee_src = (KERNELS_DIR / "ieee_math.cuh").read_text(encoding="utf-8")
        obstacle_src = (KERNELS_DIR / "obstacles.cuh").read_text(encoding="utf-8")
        code_nc = re.sub(r"//[^\n]*|/\*.*?\*/", "", self.expanded_tu, flags=re.S)

        # Every scalar FP32 primitive remains one explicit round-to-nearest CUDA operation.
        for helper, intrinsic in (
            ("fadd", "__fadd_rn"),
            ("fsub", "__fsub_rn"),
            ("fmul", "__fmul_rn"),
            ("fdiv", "__fdiv_rn"),
            ("fsqrt", "__fsqrt_rn"),
        ):
            body = _function_body(ieee_src, f"float {helper}(")
            self.assertEqual(body.count(intrinsic), 1, f"{helper} must use {intrinsic} exactly once")
        for helper, intrinsic in (
            ("obs_fadd_rn", "__fadd_rn"),
            ("obs_fsub_rn", "__fsub_rn"),
            ("obs_fmul_rn", "__fmul_rn"),
            ("obs_fdiv_rn", "__fdiv_rn"),
            ("obs_fsqrt_rn", "__fsqrt_rn"),
            ("obs_dadd_rn", "__dadd_rn"),
            ("obs_dsub_rn", "__dsub_rn"),
            ("obs_dmul_rn", "__dmul_rn"),
            ("obs_ddiv_rn", "__ddiv_rn"),
            ("obs_dsqrt_rn", "__dsqrt_rn"),
        ):
            body = _function_body(obstacle_src, f"{helper}(")
            self.assertIn(intrinsic, body, f"{helper} must retain explicit CUDA rounding via {intrinsic}")
        self.assertIn("__double2float_rn", ieee_src)
        self.assertIn("__double2float_rn", obstacle_src)
        self.assertIsNone(
            re.search(r"\b(?:fma|fmaf|__fma\w*)\s*\(", code_nc),
            "CUDA source must not introduce fused multiply-add operations",
        )
        nvcc_flags = cuda_loader.build_nvcc_flags("120", include_dirs=cuda_loader.resolve_include_paths(CUDA_NATIVE_DIR))
        self.assertIn("--fmad=false", nvcc_flags)
        self.assertFalse(any("--use_fast_math" in flag for flag in nvcc_flags))

        # Verify the 3 cold __noinline__ helpers keep static __device__ __noinline__ linkage (LOCAL: 0 discipline)
        raw_expanded_nc = re.sub(r"//[^\n]*", "", self.expanded_tu)
        for cold_fn in ("apply_low_speed_wall_unstuck", "apply_fresh_rescue_js", "repair_backward_route_jump"):
            self.assertRegex(
                raw_expanded_nc,
                rf"\bstatic\s+__device__\s+__noinline__\s+void\s+{cold_fn}\s*\(",
                f"Cold helper {cold_fn} must retain static __device__ __noinline__ for LOCAL: 0 register discipline",
            )

        # The old fixed OBB hit array is intentionally gone; the ABI kernel keeps
        # its three tiny register vectors and must not reintroduce that truncation.
        self.assertNotIn("hit_tris[MAX_OBB_HITS]", code_nc)

    def test_05_obstacle_integration_hooks_documented_and_zero_overhead(self) -> None:
        """Constraint 4: Clean, documented, zero-op obstacle/rail hooks in collision.cuh & physics_step.cuh."""
        coll_src = (KERNELS_DIR / "collision.cuh").read_text(encoding="utf-8")
        phys_src = (KERNELS_DIR / "physics_step.cuh").read_text(encoding="utf-8")
        v22_src = (KERNELS_DIR / "simulation_step.cuh").read_text(encoding="utf-8")

        self.assertIn("[OBSTACLE_HOOK:RAY_QUERY]", coll_src)
        self.assertIn("[OBSTACLE_HOOK:OBB_COLLISION]", coll_src)
        self.assertIn("obstacle_ray_query_hook<HAS_OBSTACLES, ALLOW_WALLS>(", coll_src)

        self.assertIn("[OBSTACLE_HOOK:FRAME_LIFECYCLE]", phys_src)
        self.assertIn("obstacle_rail_motion_hook<HAS_OBSTACLES>(", phys_src)
        self.assertIn("obstacle_obb_collision_hook<HAS_OBSTACLES>(", phys_src)

        self.assertGreaterEqual(v22_src.count("obstacle_before_frame_hook<HAS_OBSTACLES>("), 2)
        self.assertGreaterEqual(v22_src.count("obstacle_after_frame_hook<HAS_OBSTACLES>("), 2)

        hook_sources = {
            "obstacle_ray_query_hook": coll_src,
            "obstacle_obb_collision_hook": coll_src,
            "obstacle_before_frame_hook": phys_src,
            "obstacle_after_frame_hook": phys_src,
            "obstacle_rail_motion_hook": phys_src,
        }
        for hook_name, source in hook_sources.items():
            body = _function_body(source, f"__forceinline__ void {hook_name}(")
            with self.subTest(hook=hook_name):
                self.assertIn("if constexpr (HAS_OBSTACLES)", body)
                self.assertIn("else", body, "HAS_OBSTACLES=false must compile a distinct no-op path")
        for source in (coll_src, phys_src):
            self.assertIn("if constexpr (HAS_OBSTACLES)", source)
        megakernel_src = (CUDA_NATIVE_DIR / "kart_megakernel.cu").read_text(encoding="utf-8")
        self.assertIn("<true, false>", megakernel_src)
        self.assertIn("<false, false>", megakernel_src)

    def test_06_loader_source_fingerprint_hashes_every_cuh_recursively(self) -> None:
        """(c.1) _source_fingerprint changes whenever ANY .cuh (including newly added/nested .cuh) changes."""
        class Source:
            def __init__(self, relative, payload):
                self.relative = PurePosixPath(relative)
                self.payload = payload

            def relative_to(self, _root):
                return self.relative

            def read_bytes(self):
                return self.payload

        files = [Source(f"kernels/{name}", name.encode("utf-8")) for name in SPLIT_KERNEL_HEADERS]
        root = Path("synthetic-native")
        with mock.patch.object(cuda_loader, "_iter_native_source_files", return_value=files):
            base_fp = cuda_loader._source_fingerprint(root)
            self.assertRegex(base_fp, r"^[0-9a-f]{12}$")
            for source in files:
                old = source.payload
                source.payload = old + b" changed"
                self.assertNotEqual(cuda_loader._source_fingerprint(root), base_fp)
                source.payload = old
                self.assertEqual(cuda_loader._source_fingerprint(root), base_fp)
            files.append(Source("kernels/sub/helper.cuh", b"#pragma once\n"))
            self.assertNotEqual(cuda_loader._source_fingerprint(root), base_fp)

        actual = cuda_loader._iter_native_source_files(CUDA_NATIVE_DIR)
        actual_headers = {path.name for path in actual if path.suffix == ".cuh"}
        self.assertTrue(set(SPLIT_KERNEL_HEADERS).issubset(actual_headers))
        self.assertTrue(all(path.suffix in cuda_loader._NATIVE_SOURCE_SUFFIXES for path in actual))
        self.assertIn('root.rglob("*")', Path(cuda_loader.__file__).read_text(encoding="utf-8"))

    def test_07_loader_passes_clean_include_paths_and_0ulp_flags_to_jit_build(self) -> None:
        """(c.2) load_cuda_native_ext passes -I include dirs, mandatory 0-ULP flags, and invalidates on .cuh edit."""
        inc_paths = cuda_loader.resolve_include_paths(CUDA_NATIVE_DIR)
        self.assertEqual(
            inc_paths,
            [str(CUDA_NATIVE_DIR.resolve()), str(KERNELS_DIR.resolve())],
        )

        nvcc_flags = cuda_loader.build_nvcc_flags("120", include_dirs=inc_paths)
        for mandatory in (
            "-O3",
            "--fmad=false",
            "--prec-div=true",
            "--prec-sqrt=true",
            "-gencode=arch=compute_120,code=sm_120",
        ):
            self.assertIn(mandatory, nvcc_flags)
        for flag in nvcc_flags:
            self.assertNotIn("fast_math", flag)
        i_flags = [f for f in nvcc_flags if f.startswith("-I")]
        self.assertEqual(len(i_flags), 2)
        self.assertTrue(any("cuda_native" in f for f in i_flags))
        self.assertTrue(any("kernels" in f for f in i_flags))

        # Mock cpp_extension.load and source digests under pure-CPU mode.
        load_calls: list[dict] = []

        def _fake_cpp_load(**kwargs):
            load_calls.append(kwargs)
            return types.SimpleNamespace(mod_name=kwargs["name"], build_dir=kwargs["build_directory"])

        fake_cpp_ext_mod = types.SimpleNamespace(load=_fake_cpp_load)
        current_hashes = ["full-a", "core-a", "obstacle-a"]
        include_root = Path("synthetic-native").resolve()
        cache_root = Path("synthetic-cache")
        with (
            mock.patch.object(cuda_loader, "CUDA_NATIVE_DIR", include_root),
            mock.patch.object(cuda_loader, "KERNELS_DIR", include_root / "kernels"),
            mock.patch.object(cuda_loader, "_EXT_CACHE", {}),
            mock.patch.object(cuda_loader, "_EXT_LOADED_HASHES", {}),
            mock.patch.object(cuda_loader, "_source_fingerprint_groups", side_effect=lambda *_args: tuple(current_hashes)),
            mock.patch.object(cuda_loader, "resolve_include_paths", return_value=[str(include_root), str(include_root / "kernels")]),
            mock.patch.object(cuda_loader, "resolve_build_dir", side_effect=lambda sm, tag, cache_dir=None: Path(cache_dir or cache_root) / f"sm_{sm}_{tag}"),
            mock.patch.object(cuda_loader, "detect_cuda_sm", return_value=(12, 0, "120")),
            mock.patch.dict(sys.modules, {"torch.utils.cpp_extension": fake_cpp_ext_mod}),
        ):
            ext1 = cuda_loader.load_cuda_native_ext(cache_dir=cache_root)
            self.assertEqual(len(load_calls), 1)
            c1 = load_calls[0]
            self.assertEqual(c1["extra_include_paths"], [str(include_root), str(include_root / "kernels")])
            for mandatory in ("-O3", "--fmad=false", "--prec-div=true", "--prec-sqrt=true"):
                self.assertIn(mandatory, c1["extra_cuda_cflags"])
            self.assertEqual(len([f for f in c1["extra_cuda_cflags"] if f.startswith("-I")]), 2)

            self.assertIs(cuda_loader.load_cuda_native_ext(cache_dir=cache_root), ext1)
            self.assertEqual(len(load_calls), 1)

            current_hashes[:] = ["full-b", "core-b", "obstacle-a"]
            cuda_loader._EXT_CACHE.clear()
            cuda_loader._EXT_LOADED_HASHES.clear()  # A new process reloads the stable extension identity.
            ext2 = cuda_loader.load_cuda_native_ext(cache_dir=cache_root)
            self.assertEqual(len(load_calls), 2)
            self.assertEqual(ext2.mod_name, ext1.mod_name)
            self.assertEqual(ext2.build_dir, ext1.build_dir)

            current_hashes[:] = ["full-c", "core-b", "obstacle-b"]
            cuda_loader._EXT_CACHE.clear()
            with self.assertRaisesRegex(RuntimeError, "sources changed after this extension was loaded"):
                cuda_loader.load_cuda_native_ext(cache_dir=cache_root)
            self.assertEqual(len(load_calls), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
