"""JIT compiler, disk cache, and drop-in ``CudaNativeEngine`` wrapper for the V20.0 Native CUDA C++ Megakernel.

Compiles ``kart_megakernel.cu`` + ``kart_cuda_ext.cpp`` via ``torch.utils.cpp_extension.load`` with
strict IEEE-754 ``0-ULP`` flags (``-O3 --fmad=false --prec-div=true --prec-sqrt=true``) targeting the
active GPU's exact architecture (e.g. ``sm_80`` on A100, ``sm_120`` on RTX PRO 6000 Blackwell).

``CudaNativeEngine(vec_env)`` binds zero-copy to ``GpuVecEnv``'s existing SoA VRAM tensors and provides
a 100% drop-in compatible interface (``step_want_keys``, ``rollout_want_keys`` / ``rollout_want_keys_graph``,
``rollout_macro`` / ``rollout_macro_graph``, ``compute_obs_now``, ``read_solver_state``).
"""

from __future__ import annotations

import hashlib
import os
import shlex
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import torch
import triton

CUDA_NATIVE_DIR = Path(__file__).resolve().parent
KERNELS_DIR = CUDA_NATIVE_DIR / "kernels"
M4_DIR = CUDA_NATIVE_DIR.parent / "m4"
for _p in (M4_DIR, CUDA_NATIVE_DIR.parent / "m3", CUDA_NATIVE_DIR.parent / "m2", CUDA_NATIVE_DIR.parent):
    _sp = str(_p)
    if _sp not in sys.path:
        sys.path.insert(0, _sp)

from k_obs_rl import (  # noqa: E402
    V19_MACRO_CFG_DIM,
    finish_and_car_obs_kernel,
    shift_obs_history_kernel,
    snapshot_v2_before_kernel,
    v2_shaping_kernel,
)

_EXT_CACHE: dict[tuple[str, str], Any] = {}
_EXT_LOADED_HASHES: dict[str, tuple[str, str]] = {}

WALL_NORMAL_Y_F32 = np.float32(0.6499999761581421)

# V22.6 2x8ms fused megakernel telemetry column contracts
V22_2X8MS_I32_DIM = 8
V22_2X8MS_F32_DIM = 4
V22_2X8MS_I32_COLS: dict[str, int] = {
    "wall_hit_count": 0,
    "heavy_slam_count": 1,
    "any_done_sub0": 2,
    "ended_any": 3,
    "last_physics_state": 4,
    "step_rescued": 5,
    "grounded_4w_after": 6,
    "ended_sub0": 7,
}
V22_2X8MS_F32_COLS: dict[str, int] = {
    "wall_speed_drop_kmh": 0,
    "max_wall_drop_kmh": 1,
    "last_speed_kmh": 2,
    "spd_before_kmh": 3,
}


def build_floor_grid(
    grid_off: torch.Tensor,
    grid_items: torch.Tensor,
    t_ny: torch.Tensor,
    gw: int,
    gh: int,
    cell_max: int,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Pre-build a floor-only CSR cell grid (``!(abs(t_ny) < WALL_NORMAL_Y_F32)``) preserving exact cell order.

    100% ``0-ULP`` equivalent to scanning ``grid_off / grid_items`` with ``allow_walls=False``
    and skipping ``t_ny[tri] < WALL_NORMAL_Y_F32`` (including ``cell_max`` per-cell truncation).
    """
    dev = grid_off.device
    slots = max(0, int(gw) * int(gh))
    off_np = grid_off.detach().cpu().numpy().astype(np.int32, copy=False)
    items_np = grid_items.detach().cpu().numpy().astype(np.int32, copy=False)
    ny_np = t_ny.detach().cpu().numpy().astype(np.float32, copy=False)

    if slots == 0 or off_np.size <= 1 or items_np.size == 0 or ny_np.size == 0:
        f_off = torch.zeros((max(1, slots + 1),), device=dev, dtype=torch.int32)
        f_items = torch.zeros((1,), device=dev, dtype=torch.int32)
        return f_off, f_items

    n_cells = min(slots, int(off_np.size) - 1)
    max_tri = int(ny_np.size)
    cmax = max(0, int(cell_max))

    starts = np.clip(off_np[:n_cells], 0, items_np.size)
    ends = np.maximum(starts, np.clip(off_np[1 : n_cells + 1], 0, items_np.size))
    counts = ends - starts

    if (
        int(counts.max(initial=0)) <= cmax
        and int(starts[0]) == 0
        and int(ends[-1]) == items_np.size
        and (n_cells <= 1 or np.array_equal(ends[:-1], starts[1:]))
    ):
        safe_idx = np.clip(items_np, 0, max_tri - 1)
        keep = (items_np >= 0) & (items_np < max_tri) & (~(np.abs(ny_np[safe_idx]) < WALL_NORMAL_Y_F32))
        f_items_np = items_np[keep].astype(np.int32, copy=False)
        prefix = np.zeros(items_np.size + 1, dtype=np.int32)
        np.cumsum(keep.astype(np.int32), out=prefix[1:])
        f_off_np = np.zeros(slots + 1, dtype=np.int32)
        f_off_np[:n_cells] = prefix[starts]
        f_off_np[n_cells:] = prefix[ends[-1]]
    else:
        f_off_np = np.zeros(slots + 1, dtype=np.int32)
        chunks: list[np.ndarray] = []
        cur = 0
        for ci in range(n_cells):
            s0 = int(starts[ci])
            e0 = min(int(ends[ci]), s0 + cmax)
            f_off_np[ci] = cur
            if e0 > s0:
                seg = items_np[s0:e0]
                valid = (seg >= 0) & (seg < max_tri)
                if np.any(valid):
                    seg_v = seg[valid]
                    seg_k = seg_v[~(np.abs(ny_np[seg_v]) < WALL_NORMAL_Y_F32)]
                    if seg_k.size:
                        chunks.append(seg_k.astype(np.int32, copy=False))
                        cur += int(seg_k.size)
        f_off_np[n_cells:] = cur
        f_items_np = np.concatenate(chunks) if chunks else np.zeros((0,), dtype=np.int32)

    if f_items_np.size == 0:
        f_items_np = np.zeros((1,), dtype=np.int32)

    return (
        torch.as_tensor(f_off_np, device=dev, dtype=torch.int32).contiguous(),
        torch.as_tensor(f_items_np, device=dev, dtype=torch.int32).contiguous(),
    )


def pack_scene_tri_f4(
    t_a: torch.Tensor,
    t_ab: torch.Tensor,
    t_ac: torch.Tensor,
    t_ny: torch.Tensor,
    t_miny: torch.Tensor,
    t_maxy: torch.Tensor,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Pack triangle ray-query geometry into three 16-byte aligned ``(N, 4)`` float32 arrays.

    Layout:
      - ``tri_f4_0``: ``{ax,  ay,  az,  ny}``
      - ``tri_f4_1``: ``{abx, aby, abz, miny}``
      - ``tri_f4_2``: ``{acx, acy, acz, maxy}``
    """
    tri_f4_0 = torch.cat([t_a.to(torch.float32), t_ny.to(torch.float32).unsqueeze(1)], dim=1).contiguous()
    tri_f4_1 = torch.cat([t_ab.to(torch.float32), t_miny.to(torch.float32).unsqueeze(1)], dim=1).contiguous()
    tri_f4_2 = torch.cat([t_ac.to(torch.float32), t_maxy.to(torch.float32).unsqueeze(1)], dim=1).contiguous()
    return tri_f4_0, tri_f4_1, tri_f4_2


def pack_scene_obb_tri_f4(
    t_a: torch.Tensor,
    t_b: torch.Tensor,
    t_c: torch.Tensor,
    t_miny: torch.Tensor,
    t_maxy: torch.Tensor,
    t_ny: torch.Tensor,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Pack exact original triangle vertices for 0-ULP 128-bit ``LDG.E.128`` OBB SAT loads.

    Layout (never reconstructs ``b = a + ab`` so vertices remain bit-exact 0-ULP!):
      - ``obb_tri_f4_0``: ``{ax, ay, az, miny}``
      - ``obb_tri_f4_1``: ``{bx, by, bz, maxy}``
      - ``obb_tri_f4_2``: ``{cx, cy, cz, ny}``
    """
    obb_tri_f4_0 = torch.cat([t_a.to(torch.float32), t_miny.to(torch.float32).unsqueeze(1)], dim=1).contiguous()
    obb_tri_f4_1 = torch.cat([t_b.to(torch.float32), t_maxy.to(torch.float32).unsqueeze(1)], dim=1).contiguous()
    obb_tri_f4_2 = torch.cat([t_c.to(torch.float32), t_ny.to(torch.float32).unsqueeze(1)], dim=1).contiguous()
    return obb_tri_f4_0, obb_tri_f4_1, obb_tri_f4_2


def build_cell_y_bounds(
    grid_off: torch.Tensor,
    grid_items: torch.Tensor,
    t_miny: torch.Tensor,
    t_maxy: torch.Tensor,
    gw: int,
    gh: int,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Precompute conservative per-cell ``[cell_min_y, cell_max_y]`` bounds over full CSR cells.

    Empty cells store ``(+inf, -inf)`` so ``(c_max_y < y_lo) || (c_min_y > y_hi)`` skips them in 1 branch.
    Covers the entire ``[grid_off[c], grid_off[c+1])`` span (conservative superset for both rays & OBB).
    """
    dev = grid_off.device
    slots = max(1, int(gw) * int(gh))
    off_np = grid_off.detach().cpu().numpy().astype(np.int32, copy=False)
    items_np = grid_items.detach().cpu().numpy().astype(np.int32, copy=False)
    miny_np = t_miny.detach().cpu().numpy().astype(np.float32, copy=False)
    maxy_np = t_maxy.detach().cpu().numpy().astype(np.float32, copy=False)

    c_min = np.full((slots,), np.float32(np.inf), dtype=np.float32)
    c_max = np.full((slots,), np.float32(-np.inf), dtype=np.float32)

    n_cells = min(slots, max(0, int(off_np.size) - 1))
    ntri = int(miny_np.size)
    if n_cells > 0 and items_np.size > 0 and ntri > 0:
        starts = np.clip(off_np[:n_cells], 0, items_np.size)
        ends = np.maximum(starts, np.clip(off_np[1 : n_cells + 1], 0, items_np.size))
        counts = ends - starts
        total_refs = int(counts.sum())
        if total_refs > 0:
            if (
                int(starts[0]) == 0
                and int(ends[-1]) == items_np.size
                and (n_cells <= 1 or np.array_equal(ends[:-1], starts[1:]))
            ):
                cell_ids = np.repeat(np.arange(n_cells, dtype=np.int32), counts)
                tri_ids = items_np
            else:
                cell_ids = np.repeat(np.arange(n_cells, dtype=np.int32), counts)
                tri_ids = np.concatenate([items_np[int(s) : int(e)] for s, e in zip(starts, ends) if e > s])
            valid = (tri_ids >= 0) & (tri_ids < ntri)
            if np.any(valid):
                vc = cell_ids[valid]
                vt = tri_ids[valid]
                np.minimum.at(c_min, vc, miny_np[vt])
                np.maximum.at(c_max, vc, maxy_np[vt])

    return (
        torch.as_tensor(c_min, device=dev, dtype=torch.float32).contiguous(),
        torch.as_tensor(c_max, device=dev, dtype=torch.float32).contiguous(),
    )


_NATIVE_SOURCE_SUFFIXES: frozenset[str] = frozenset({".h", ".hpp", ".cuh", ".cu", ".cpp"})


def _iter_native_source_files(base_dir: Path | os.PathLike | None = None) -> list[Path]:
    """Return all C++/CUDA headers and sources under ``base_dir`` (including ``kernels/*.cuh``) in deterministic order."""
    root = CUDA_NATIVE_DIR if base_dir is None else Path(base_dir).resolve()
    files: list[Path] = []
    for p in root.rglob("*"):
        if (not p.is_file()) or (p.suffix.lower() not in _NATIVE_SOURCE_SUFFIXES):
            continue
        rel_parts = p.relative_to(root).parts
        if any(part.startswith(".") or part == "__pycache__" for part in rel_parts):
            continue
        files.append(p)
    files.sort(key=lambda p: p.relative_to(root).as_posix())
    return files


def _source_fingerprint(base_dir: Path | os.PathLike | None = None) -> str:
    """Compute a 12-hex-char SHA-256 fingerprint over all ``.h/.cuh/.cu/.cpp`` files (including ``kernels/*.cuh``)."""
    root = CUDA_NATIVE_DIR if base_dir is None else Path(base_dir).resolve()
    h = hashlib.sha256()
    for p in _iter_native_source_files(root):
        rel = p.relative_to(root).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()[:12]


def _source_fingerprint_groups(base_dir: Path | os.PathLike | None = None) -> tuple[str, str, str]:
    """Return ``(full, core, obstacle_tu)`` fingerprints for incremental ninja builds.

    Headers remain part of the core fingerprint because both static and obstacle
    translation units include them.  Editing an obstacle-only ``.cu`` therefore
    reuses the core object cache while ninja recompiles just that TU.
    """
    root = CUDA_NATIVE_DIR if base_dir is None else Path(base_dir).resolve()
    files = _iter_native_source_files(root)

    def digest(selected: list[Path]) -> str:
        h = hashlib.sha256()
        for p in selected:
            rel = p.relative_to(root).as_posix()
            h.update(rel.encode("utf-8")); h.update(b"\0"); h.update(p.read_bytes()); h.update(b"\0")
        return h.hexdigest()[:12]

    obstacle_names = {"kart_megakernel_obs_step.cu", "kart_megakernel_obs_rollout.cu"}
    obstacle_files = [p for p in files if p.name in obstacle_names]
    return digest(files), digest([p for p in files if p not in obstacle_files]), digest(obstacle_files)


def resolve_include_paths(base_dir: Path | os.PathLike | None = None) -> list[str]:
    """Return ordered include directories (``cuda_native/`` and ``cuda_native/kernels/``) for C++/NVCC compilation."""
    root = CUDA_NATIVE_DIR if base_dir is None else Path(base_dir).resolve()
    inc = [str(root)]
    kernels_dir = root / "kernels"
    if kernels_dir.is_dir():
        inc.append(str(kernels_dir))
    return inc


def build_nvcc_flags(sm: str, include_dirs: list[str] | None = None) -> list[str]:
    """Build strict IEEE-754 ``0-ULP`` NVCC flags plus explicit ``-I`` include directory flags."""
    # MANDATORY 0-ULP IEEE-754 flags: NEVER use --use_fast_math or FMA contraction!
    flags = [
        "-O3",
        "--fmad=false",
        "--prec-div=true",
        "--prec-sqrt=true",
        f"-gencode=arch=compute_{sm},code=sm_{sm}",
    ]
    for inc in (include_dirs or ()):
        flags.append(f"-I{inc}" if os.name == "nt" else f"-I{shlex.quote(inc)}")
    return flags


def detect_cuda_sm(device: torch.device | str | int | None = None) -> tuple[int, int, str]:
    """Return ``(major, minor, 'XX')`` for the target CUDA device (e.g. ``(8, 0, '80')`` or ``(12, 0, '120')``)."""
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available; V20 Native CUDA Megakernel requires a CUDA GPU.")
    dev = torch.device("cuda" if device is None else device)
    major, minor = torch.cuda.get_device_capability(dev)
    return int(major), int(minor), f"{major}{minor}"


def resolve_build_dir(sm: str, src_hash: str, cache_dir: str | os.PathLike | None = None) -> Path:
    if cache_dir is not None:
        root = Path(cache_dir)
    elif os.environ.get("KART_CUDA_NATIVE_CACHE_DIR"):
        root = Path(os.environ["KART_CUDA_NATIVE_CACHE_DIR"])
    elif os.environ.get("TRITON_CACHE_DIR"):
        root = Path(os.environ["TRITON_CACHE_DIR"]) / "kart_cuda_native"
    else:
        root = Path(tempfile.gettempdir()) / "kart_cuda_native"
    build_dir = root / f"sm_{sm}_{src_hash}"
    build_dir.mkdir(parents=True, exist_ok=True)
    return build_dir


def load_cuda_native_ext(
    *,
    device: torch.device | str | int | None = None,
    cache_dir: str | os.PathLike | None = None,
    verbose: bool = False,
) -> Any:
    """JIT-compile (or load cached) ``kart_v20_cuda`` PyTorch C++/CUDA extension for the runtime SM."""
    major, minor, sm = detect_cuda_sm(device)
    src_hash, core_hash, obstacle_hash = _source_fingerprint_groups()
    key = (sm, src_hash)
    cached = _EXT_CACHE.get(key)
    if cached is not None:
        return cached
    # Stable module identity and build folder let Ninja reuse unaffected TU
    # objects after source edits; Python cannot safely hot-unload a loaded module.
    mod_name = f"kart_cuda_native_sm{sm}"
    loaded_hash = _EXT_LOADED_HASHES.get(mod_name)
    target_hashes = (src_hash, core_hash, obstacle_hash)
    if loaded_hash is not None and loaded_hash != target_hashes:
        raise RuntimeError(
            "cuda_native sources changed after this extension was loaded in-process; restart Python to rebuild safely"
        )

    from torch.utils.cpp_extension import load as cpp_ext_load

    # A stable per-SM directory preserves Ninja's dependency/object graph across
    # rebuilds; grouped hashes above retain core/obstacle change diagnostics.
    build_dir = resolve_build_dir(sm, "incremental", cache_dir=cache_dir)
    sources = [
        str(CUDA_NATIVE_DIR / "kart_cuda_ext.cpp"),
        str(CUDA_NATIVE_DIR / "kart_megakernel.cu"),
        str(CUDA_NATIVE_DIR / "kart_megakernel_obs_step.cu"),
        str(CUDA_NATIVE_DIR / "kart_megakernel_obs_rollout.cu"),
    ]

    if os.name == "nt":
        extra_cflags = ["/O2", "/std:c++20"]
    else:
        # Omit -std=... so PyTorch's own default (-std=c++20 on PyTorch 2.x / -std=c++17 on older builds) applies cleanly.
        extra_cflags = ["-O3"]

    include_dirs = resolve_include_paths(CUDA_NATIVE_DIR)
    extra_cuda_cflags = build_nvcc_flags(sm, include_dirs=include_dirs)

    prev_arch = os.environ.get("TORCH_CUDA_ARCH_LIST")
    os.environ["TORCH_CUDA_ARCH_LIST"] = f"{major}.{minor}"
    try:
        ext = cpp_ext_load(
            name=mod_name,
            sources=sources,
            extra_cflags=extra_cflags,
            extra_cuda_cflags=extra_cuda_cflags,
            extra_include_paths=include_dirs,
            build_directory=str(build_dir),
            verbose=bool(verbose),
        )
    finally:
        if prev_arch is None:
            os.environ.pop("TORCH_CUDA_ARCH_LIST", None)
        else:
            os.environ["TORCH_CUDA_ARCH_LIST"] = prev_arch

    _EXT_CACHE[key] = ext
    _EXT_LOADED_HASHES[mod_name] = target_hashes
    return ext


class CudaNativeEngine:
    """Zero-copy Native CUDA C++ Register-Resident Megakernel engine wrapping ``GpuVecEnv``.

    Operates directly in-place on ``vec_env``'s existing SoA VRAM tensors with ``1 CUDA thread = 1 env``,
    eliminating ~50 kernel launches/tick and all intermediate ray/OBB/payload HBM round-trips while
    maintaining strict IEEE-754 ``0-ULP`` parity with Triton ``GpuVecEnv`` and JS ``KartEnv``.
    """

    is_cuda_native: bool = True

    def __init__(
        self,
        vec_env: Any,
        *,
        block_threads: int = 64,
        cache_dir: str | os.PathLike | None = None,
        verbose: bool = False,
    ) -> None:
        if block_threads not in (32, 64):
            raise ValueError(f"CudaNativeEngine block_threads must be 32 or 64, got {block_threads}")
        self.vec_env = vec_env
        dev = torch.device(vec_env.device)
        if dev.type == "cuda" and dev.index is None:
            dev = torch.device("cuda", torch.cuda.current_device())
        self.device: torch.device = dev
        self.envs: int = int(vec_env.envs)
        self.block_threads: int = int(block_threads)
        # Dynamic obstacle packs are optional.  Keep the discovery deliberately
        # duck-typed so existing static ``GpuVecEnv`` callers need no API change.
        self._obstacle_bundle = self._discover_obstacle_bundle(vec_env)
        self._obstacle_scene_bindings: dict[str, Any] = {}
        self._obstacle_env_bindings: dict[str, Any] = {}
        if self._obstacle_bundle is not None:
            self._obstacle_scene_bindings = self._obstacle_bundle.to_cuda_native_dict(str(self.device))
            self._obstacle_env_state = self._obstacle_bundle.allocate_env_state(self.envs)
            self._obstacle_env_bindings = self._obstacle_env_state.to_cuda_native_dict(str(self.device))
        else:
            self._obstacle_env_state = None
        self.ext = load_cuda_native_ext(device=self.device, cache_dir=cache_dir, verbose=verbose)

        self._pinned_refs: list[torch.Tensor] = []
        self._scene_derived_cache: dict[tuple[Any, ...], tuple[torch.Tensor, ...]] = {}
        self._rec_wk_cache: dict[int, torch.Tensor] = {}
        self._seed_wk_cache: dict[int, torch.Tensor] = {}
        self._wk_step_graph_full: Any = None
        self._wk_step_graph_attempted: bool = False
        self.last_macro_wk: torch.Tensor | None = None
        self._v22_2x8ms_i32 = torch.zeros((self.envs, V22_2X8MS_I32_DIM), device=self.device, dtype=torch.int32)
        self._v22_2x8ms_f32 = torch.zeros((self.envs, V22_2X8MS_F32_DIM), device=self.device, dtype=torch.float32)
        self._v22_wk0_u8 = torch.zeros((self.envs, 7), device=self.device, dtype=torch.uint8)
        self._v22_wk1_u8 = torch.zeros((self.envs, 7), device=self.device, dtype=torch.uint8)
        self.ctx = self._build_context()

    @staticmethod
    def _discover_obstacle_bundle(vec_env: Any) -> Any | None:
        """Find an already-packed track bundle without importing or parsing maps.

        Producers may expose either spelling on the env or its live device.  An
        empty bundle is treated exactly like the historical static-track path.
        """
        owners = (vec_env, getattr(vec_env, "live_device", None), getattr(vec_env, "gpu_meta", None))
        for owner in owners:
            if owner is None:
                continue
            for name in ("obstacles_bundle", "obstacle_bundle", "packed_obstacles"):
                candidate = getattr(owner, name, None)
                if candidate is None:
                    continue
                if bool(getattr(candidate, "is_empty", False)):
                    continue
                if hasattr(candidate, "to_cuda_native_dict") and hasattr(candidate, "allocate_env_state"):
                    return candidate
        return None

    def _pin(self, t: torch.Tensor) -> torch.Tensor:
        return t

    def _update_pinned_refs(
        self,
        scene_d: dict[str, Any],
        route_d: dict[str, Any],
        env_d: dict[str, Any],
    ) -> None:
        new_pinned: list[torch.Tensor] = []
        for d in (scene_d, route_d, env_d):
            for v in d.values():
                if isinstance(v, torch.Tensor):
                    new_pinned.append(v)
        self._pinned_refs = new_pinned

    def _get_or_build_scene_derived(self, sc: Any, ld: Any) -> tuple[torch.Tensor, ...]:
        cache_key = (
            int(sc.grid_off.data_ptr()),
            int(sc.grid_items.data_ptr()),
            int(sc.t_a.data_ptr()),
            int(sc.t_b.data_ptr()),
            int(sc.t_c.data_ptr()),
            int(sc.t_ab.data_ptr()),
            int(sc.t_ac.data_ptr()),
            int(sc.t_ny.data_ptr()),
            int(sc.t_miny.data_ptr()),
            int(sc.t_maxy.data_ptr()),
            int(sc.gw),
            int(sc.gh),
            int(ld.KMAX),
            int(sc.count),
        )
        cached = self._scene_derived_cache.get(cache_key)
        if cached is not None:
            return cached
        floor_grid_off, floor_grid_items = build_floor_grid(
            sc.grid_off, sc.grid_items, sc.t_ny, int(sc.gw), int(sc.gh), int(ld.KMAX)
        )
        tri_f4_0, tri_f4_1, tri_f4_2 = pack_scene_tri_f4(
            sc.t_a, sc.t_ab, sc.t_ac, sc.t_ny, sc.t_miny, sc.t_maxy
        )
        obb_tri_f4_0, obb_tri_f4_1, obb_tri_f4_2 = pack_scene_obb_tri_f4(
            sc.t_a, sc.t_b, sc.t_c, sc.t_miny, sc.t_maxy, sc.t_ny
        )
        cell_min_y, cell_max_y = build_cell_y_bounds(
            sc.grid_off, sc.grid_items, sc.t_miny, sc.t_maxy, int(sc.gw), int(sc.gh)
        )
        derived = (
            floor_grid_off,
            floor_grid_items,
            tri_f4_0,
            tri_f4_1,
            tri_f4_2,
            obb_tri_f4_0,
            obb_tri_f4_1,
            obb_tri_f4_2,
            cell_min_y,
            cell_max_y,
        )
        self._scene_derived_cache[cache_key] = derived
        return derived

    def build_env_dict(self) -> dict[str, Any]:
        """Build the live ``env_d`` binding dict without clearing pinned scene refs or reallocating geometry."""
        env = self.vec_env
        ld = env.live_device
        s = ld.s

        normals_flat = s["normals"].reshape(self.envs, 12)
        if not normals_flat.is_contiguous():
            raise RuntimeError("LiveDevice s['normals'] must be contiguous")

        B = self.envs
        return {
            "pos": s["pos"],
            "pos_lo": env.pos_lo,
            "vel": s["vel"],
            "vel_lo": env.vel_lo,
            "ang": s["ang"],
            "right": s["right"],
            "forward": s["forward"],
            "up": s["up"],
            "hit": s["hit"],
            "normals": normals_flat,
            "comp": s["comp"],
            "delta": s["delta"],
            "avg_n": s["avg_n"],
            "sv": s["sv"],
            "aux": s["aux"],
            "grounded": s["grounded"],
            "obstacle": s["obstacle"],
            "surface": s["surface"],
            "road_factor": s["road_factor"],
            "rail": s["rail"],
            "rail_id": s["rail_id"],
            "rc_id": s["rc_id"],
            "gravity": s["gravity"],
            "special_n": s["special_n"],
            "staged_f": s["staged_f"],
            "staged_t": s["staged_t"],
            "force": s["force"],
            "torque": s["torque"],
            "extra": s["extra"],
            "n_pack": ld.n_pack,
            "f_pack": ld.f_pack,
            "now_i": ld.now_i,
            "moto_i": ld.moto_i,
            "fwd_in": ld.fwd_in[:B],
            "rev_in": ld.rev_in[:B],
            "raw_steer": ld.raw_steer[:B],
            "inverted": ld.inverted[:B],
            "visual_mode": ld.visual_mode,
            "mode0": ld.mode0,
            "item_mode_t": ld.item_mode_t,
            "substep_consts": ld.substep_consts,
            "fresh_vec": env.fresh_vec,
            "fresh_num": env.fresh_num,
            "fresh_flg": env.fresh_flg,
            "anim_has_clip": env.anim_has_clip,
            "anim_dur": env.anim_dur,
            "anim_next": env.anim_next,
            "held_keys": env.held_keys,
            "ordered_held": env.ordered_held,
            "ordered_rescues": env.ordered_rescues,
            "ordered_valid": env.ordered_valid,
            "ordered_acc_meta": env.ordered_acc_meta,
            "ordered_tacho_ms": env.ordered_tacho_ms,
            "want_keys": env.want_keys,
            "decoded": env.decoded,
            "acc_i32": env.acc_i32,
            "drift_time": env.drift_time,
            "drift_dir": env.drift_dir,
            "speed_slots": env.speed_slots,
            "slot_dis": env.slot_dis,
            "nitro": env.nitro,
            "team_q": env.team_q,
            "team_q_len": env.team_q_len,
            "team_win_end": env.team_win_end,
            "anim_state": env.anim_state,
            "anim_entered": env.anim_entered,
            "anim_override": env.anim_override,
            "anim_last_ps": env.anim_last_ps,
            "saved_accel": env.saved_accel,
            "saved_drag": env.saved_drag,
            "last_pos": env.last_pos,
            "route_sec": env.route_sec,
            "route_lap": env.route_lap,
            "route_local": env.route_local,
            "route_comp": env.route_comp,
            "route_dist": env.route_dist,
            "rl_sec": env.rl_sec,
            "rl_base": env.rl_base,
            "sec_before": env.sec_before,
            "steps": env.steps,
            "wall_flag": env.wall_flag,
            "official": env.official,
            "prev_act": env.prev_act,
            "now_ms": env.now_ms,
            "start_at": env.start_at,
            "race_ms": env.race_ms,
            "charger_exp": env.charger_exp,
            "low_spd_at": env.low_spd_at,
            "shortcut_bonus": env.shortcut_bonus,
            "shortcut_awarded": env.shortcut_awarded,
            "shortcut_base_lap": env.shortcut_base_lap,
            "shortcut_choices": env.shortcut_choices,
            "shortcut_entries": env.shortcut_entries,
            "rescues": env.rescues,
            "rescue_grace": env.rescue_grace,
            "act_active": env.act_active,
            "ended": env.ended,
            "dec_wall": env.dec_wall,
            "dec_rescued": env.dec_rescued,
            "dec_nitro_grants": env.dec_nitro_grants,
            "macro_rdown_step": env.macro_rdown_step,
            "macro_rdown_dir": env.macro_rdown_dir,
            "k_running": env._k_running,
            "k_pre_ps": env._k_pre_ps,
            "k_acc_i32": env._k_acc_i32,
            "k_acc_f32": env._k_acc_f32,
        }

    def _build_dicts(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        env = self.vec_env
        ld = env.live_device
        sc = ld.live_scene
        gm = env.gpu_meta

        (
            floor_grid_off,
            floor_grid_items,
            tri_f4_0,
            tri_f4_1,
            tri_f4_2,
            obb_tri_f4_0,
            obb_tri_f4_1,
            obb_tri_f4_2,
            cell_min_y,
            cell_max_y,
        ) = self._get_or_build_scene_derived(sc, ld)

        scene_d: dict[str, Any] = {
            "t_a": self._pin(sc.t_a),
            "t_b": self._pin(sc.t_b),
            "t_c": self._pin(sc.t_c),
            "t_ab": self._pin(sc.t_ab),
            "t_ac": self._pin(sc.t_ac),
            "t_ny": self._pin(sc.t_ny),
            "t_miny": self._pin(sc.t_miny),
            "t_maxy": self._pin(sc.t_maxy),
            "t_normal": self._pin(sc.t_normal),
            "t_surface": self._pin(sc.t_surface),
            "t_factor": self._pin(sc.t_factor),
            "t_rail": self._pin(sc.t_rail),
            "t_aux": self._pin(sc.t_aux),
            "t_rc_id": self._pin(sc.t_rc_id),
            "t_rc_kind": self._pin(sc.t_rc_kind),
            "t_rc_params": self._pin(sc.t_rc_params),
            "grid_off": self._pin(sc.grid_off),
            "grid_items": self._pin(sc.grid_items),
            "floor_grid_off": self._pin(floor_grid_off),
            "floor_grid_items": self._pin(floor_grid_items),
            "tri_f4_0": self._pin(tri_f4_0),
            "tri_f4_1": self._pin(tri_f4_1),
            "tri_f4_2": self._pin(tri_f4_2),
            "obb_tri_f4_0": self._pin(obb_tri_f4_0),
            "obb_tri_f4_1": self._pin(obb_tri_f4_1),
            "obb_tri_f4_2": self._pin(obb_tri_f4_2),
            "cell_min_y": self._pin(cell_min_y),
            "cell_max_y": self._pin(cell_max_y),
            "gx0": int(sc.gx0),
            "gy0": int(sc.gy0),
            "gw": int(sc.gw),
            "gh": int(sc.gh),
            "ntri": int(sc.count),
            "cell_max": int(ld.KMAX),
            "physics_version": int(env.physics_version),
            "has_special": bool(ld.has_special),
            "has_consumers": bool(ld.has_consumers),
        }

        route_d: dict[str, Any] = {
            "n_sections": int(gm.n_sections),
            "first_sec": int(gm.first),
            "lap_target": int(gm.lap_target),
            "sec_len": self._pin(gm.sec_len),
            "out_start": self._pin(gm.out_start),
            "out_to": self._pin(gm.out_to),
            "out_final": self._pin(gm.out_final),
            "out_norm": self._pin(gm.out_norm),
            "out_tri": self._pin(gm.out_tri),
            "in_start": self._pin(gm.in_start),
            "in_from": self._pin(gm.in_from),
            "in_norm": self._pin(gm.in_norm),
            "in_tri": self._pin(gm.in_tri),
            "frame_start": self._pin(gm.frame_start),
            "frame_pos": self._pin(gm.frame_pos),
            "frame_fwd": self._pin(gm.frame_fwd),
            "frame_up": self._pin(gm.frame_up),
            "frame_prefix": self._pin(gm.frame_prefix),
            "gate_out_c": self._pin(gm.gate_out_c),
            "gate_out_n": self._pin(gm.gate_out_n),
            "next_sec": self._pin(gm.next_sec),
            "chord": self._pin(gm.chord),
            "progress_metres": self._pin(gm.progress_metres),
            "branch_start": self._pin(gm.branch_start),
            "branch_exits": self._pin(gm.branch_exits),
            "shortcut_pref": self._pin(gm.shortcut_preferred),
            "has_branch": bool(gm.has_branch),
        }

        cfg_d: dict[str, Any] = {
            "envs": int(env.envs),
            "substeps_per_tick": int(env.substeps_per_tick),
            "repeat": int(env.repeat),
            "tick_ms": int(env.tick_ms),
            "slot_cap": int(env.slot_cap),
            "env_laps": int(env.env_laps),
            "anim_max_state": int(env.anim_max_state),
            "substep_dt": float(ld.dt),
            "raw_half_w": float(ld.shape_c["half_w"][0].item()),
            "raw_half_l": float(ld.shape_c["half_l"][0].item()),
            "raw_h": float(ld.shape_c["raw_h"][0].item()),
            "scale_x": float(ld.shape_c["sx"][0].item()),
            "scale_y": float(ld.shape_c["sy"][0].item()),
            "wheel_pos": float(ld.wheel_pos[0].item()),
            "obb_voff": float(ld.obb_voff[0].item()),
            "obb_hx": float(ld.obb_hx[0].item()),
            "obb_hy": float(ld.obb_hy[0].item()),
            "obb_hz": float(ld.obb_hz[0].item()),
            "drift_max_gauge": float(env.drift_max_gauge),
            "drift_boost_tick": float(env.drift_boost_tick),
            "normal_booster_time": float(env.normal_booster_time),
            "team_booster_time": float(env.team_booster_time),
            "start_booster_time": float(env.start_booster_time),
            "inst_gauge_len": float(env.inst_gauge_len),
            "inst_min_usable": float(env.inst_min_usable),
            "inst_cooldown_u32": int(env.inst_cooldown_u32) & 0xFFFFFFFF,
            "inst_min_vel_loss": float(env.inst_min_vel_loss),
            "charge_wall": float(env.charge_wall),
            "charge_wall_added": float(env.charge_wall_added),
            "charger_use_count_u32": int(env.charger_use_count_u32) & 0xFFFFFFFF,
            "charger_use_time": float(env.charger_use_time),
            "dual_trans_low": float(env.dual_trans_low),
            "dual_tick_min": float(env.dual_tick_min),
            "dual_tick_max": float(env.dual_tick_max),
            "wall_coll_cooldown_u32": int(env.wall_coll_cooldown_u32) & 0xFFFFFFFF,
            "wall_max_loss": float(env.wall_max_loss),
            "wall_min_loss": float(env.wall_min_loss),
            "auto_charge_low_vis": float(env.auto_charge_low_vis),
            "transform_time_vis": float(env.transform_time_vis),
            "shortcut_reward": float(env.options.shortcut_reward),
            "shortcut_penalty": float(env.options.shortcut_penalty),
            "item_mode": bool(env.item_mode),
            "team_booster": bool(env.team_booster),
            "team_direct": bool(env.team_direct),
            "grip_mode": bool(env.grip_mode),
            "dual_enabled": bool(env.dual_enabled),
            "dual_auto": bool(env.dual_auto),
            "dual_auto_arm": bool(env.dual_auto_arm),
            "transform_auto": bool(env.transform_auto),
            "js_parity": bool(env.js_parity),
            "zero_drop_v8": False,
        }

        env_d = self.build_env_dict()
        if getattr(self, "_obstacle_scene_bindings", None):
            scene_d.update({k: self._pin(v) if isinstance(v, torch.Tensor) else v
                            for k, v in self._obstacle_scene_bindings.items()})
            scene_d["obs_enabled"] = True
        if getattr(self, "_obstacle_env_bindings", None):
            env_d.update({k: self._pin(v) if isinstance(v, torch.Tensor) else v
                          for k, v in self._obstacle_env_bindings.items()})
        return scene_d, route_d, cfg_d, env_d

    def dynamic_state_tensors(self) -> dict[str, torch.Tensor]:
        """Return mutable per-environment obstacle/rail workspaces for snapshots.

        Scene descriptors are immutable and deliberately excluded.  The returned
        tensors are the same live allocations bound into ``KartCudaContext``;
        SnapshotBank can therefore capture rail cursors, spline frames, animated
        triangles, and trigger latches without a second copy or a GPU round trip.
        """
        bindings = getattr(self, "_obstacle_env_bindings", {})
        out: dict[str, torch.Tensor] = {}
        for name, value in bindings.items():
            if not isinstance(value, torch.Tensor) or value.ndim < 1:
                continue
            if int(value.shape[0]) == self.envs:
                out[name] = value
            elif value.ndim == 1 and int(value.numel()) % self.envs == 0:
                out[name] = value.reshape(self.envs, -1)
        return out

    def _build_context(self) -> Any:
        scene_d, route_d, cfg_d, env_d = self._build_dicts()
        ctx = self.ext.KartCudaContext(scene_d, route_d, cfg_d, env_d)
        self._update_pinned_refs(scene_d, route_d, env_d)
        return ctx

    def refresh_bindings(self) -> None:
        self._wk_step_graph_full = None
        self._wk_step_graph_attempted = False
        scene_d, route_d, cfg_d, env_d = self._build_dicts()
        self.ctx.bind_all(scene_d, route_d, cfg_d, env_d)
        self._update_pinned_refs(scene_d, route_d, env_d)

    def _prep_active_mask(self, active: Any, active_mask: Any) -> torch.Tensor | None:
        src = active if active is not None else active_mask
        if src is None:
            return None
        if isinstance(src, torch.Tensor):
            t = src.to(device=self.device, dtype=torch.int32, non_blocking=(src.device == self.device))
        else:
            t = torch.as_tensor(src, device=self.device, dtype=torch.int32)
        if t.shape != (self.envs,):
            raise ValueError(f"Expected active_mask of shape ({self.envs},), got {tuple(t.shape)}")
        if not t.is_contiguous():
            t = t.contiguous()
        self.vec_env._k_active.copy_(t)
        return self.vec_env._k_active

    def _snapshot_v2_before_if_needed(self) -> None:
        env = self.vec_env
        if not env._has_v2_shaping:
            return
        B = self.envs
        env_blk = env.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = env.live_device
        snapshot_v2_before_kernel[(blocks,)](
            ld.s["pos"], env.pos_lo, env.potential,
            ld.n_pack, ld.n_pack.stride(0), env.obs_buf, env.obs_buf.stride(0),
            env._v2_pos0, env._v2_pot0, env._v2_ps0, env._v2_b50_0, env._v2_acc0, env._v2_dr0,
            env._v2_t03_0, env._v2_g0_0, env._v2_g1_0,
            B, BLOCK=env_blk,
        )

    def _finish_full_obs_tick(
        self,
        *,
        run_lidar: bool = True,
        copy_final_obs: bool = True,
        ordered: bool = False,
        defer_auto_reset: bool = False,
    ) -> None:
        """Exact full-obs / reward / lidar / auto-reset epilogue when ``solver_fast=False``."""
        env = self.vec_env
        B = self.envs
        env_blk = env.env_block
        blocks = triton.cdiv(B, env_blk)
        ld = env.live_device
        s = ld.s
        stride_env = ld.n_pack.stride(0)

        env.gpu_grid.probe_ground(s["pos"], env.below_buf, env.ground_buf, B, env_mask=None, pos_lo=env.pos_lo)
        if env.hist_frames > 1:
            shift_obs_history_kernel[(B,)](
                env.obs_buf, env.obs_buf.stride(0),
                FRAME_DIM=env.frame_obs_dim, HIST_FRAMES=env.hist_frames, BLOCK_D=env._hist_block_d,
            )

        finish_and_car_obs_kernel[(blocks,)](
            env.decoded, env.sec_before, env.dec_wall, env.dec_rescued, env.ended,
            s["pos"], env.pos_lo, s["vel"], s["ang"], s["right"], s["forward"],
            ld.n_pack, ld.f_pack, stride_env,
            env.below_buf, env.ground_buf,
            env.drift_time, env.drift_dir, env.nitro,
            env.official, env.now_ms, env.start_at, env.race_ms, env.charger_exp,
            env.steps, env.wall_flag, env.prev_act, env.prev_spd,
            env.rl_sec, env.rl_base, env.potential, env.start_pot, env.best_pot, env.best_step,
            env.progress, env.gauge_prev, env.boosters_prev, env.mini_prev,
            env.ex_active, env.ex_win, env.ex_cd, env.ex_start, env.ex_peak,
            env.shortcut_bonus, env.last_route_dist, env.last_race_ms,
            env.ksv_anc_ms, env.ksv_anc_race,
            env.rescues, env.best_dist, env.rescue_grace, env.guard_lap,
            env.creep_step, env.creep_prog, env.missing_gnd,
            env.route_sec, env.route_lap, env.route_local, env.route_dist,
            env.gpu_meta.gate_in_c, env.gpu_meta.gate_in_n, env.gpu_meta.gate_out_c, env.gpu_meta.gate_out_n,
            env.gpu_meta.next_sec, env.gpu_meta.progress_metres,
            bool(env.gpu_meta.has_section_distance), env.gpu_meta.section_distance, env.gpu_meta.lap_distance,
            env.gpu_meta.jump_hint, bool(env.gpu_meta.has_finish), env.gpu_meta.finish_first,
            env.gpu_meta.finish_regular, env.gpu_meta.finish_final, env.env_laps,
            bool(env.gpu_ksv.enabled), env.gpu_ksv.times, env.gpu_ksv.progress, env.gpu_ksv.n_samples,
            env.gpu_ksv.line_p, env.gpu_ksv.line_x, env.gpu_ksv.line_z, env.gpu_ksv.n_line,
            env.gpu_ksv.gap_lo, env.gpu_ksv.gap_hi, env.gpu_ksv.n_gaps,
            env.gpu_ksv.time_ms, env.gpu_ksv.finish_progress, env.gpu_ksv.finish_speed,
            float(env.options.ksv_time_reward), float(env.options.ksv_route_reward),
            env.repeat, env.tick_ms, env.max_steps, env.official_max_steps,
            env.stall_decisions, env.creep_decisions, env.gnd_grace_decisions,
            float(env.options.wall_penalty), float(env.options.local_wall_penalty),
            int(env.options.local_section_start), int(env.options.local_section_end),
            float(env.options.wall_speed_penalty), float(env.options.gauge_reward),
            float(env.options.mini_boost_reward), float(env.options.low_speed_exceed_reward),
            float(getattr(env.options, "time_penalty", 0.0) or 0.0),
            env.drift_max_gauge, env.inst_gauge_len, env.charger_use_count_u32, env.charger_dur,
            FINISH_AWARE=bool(env.options.finish_aware), JS_PARITY=env.js_parity,
            obs_ptr=env.obs_buf, obs_stride=env.obs_buf.stride(0), tail_ptr=env.tail_buf,
            dec_nitro_grants_ptr=env.dec_nitro_grants, rew_f64_ptr=env.rew_f64,
            envs=B, BLOCK=env_blk, HAS_NITRO_IDLE=bool(env._nitro_idle != 0.0),
            speed_slots_ptr=env.speed_slots, slot_dis_ptr=env.slot_dis, inst_min_usable=env.inst_min_usable,
            SLOTS=env.slot_cap, ITEM_MODE=env.item_mode, TEAM_BOOSTER=env.team_booster, OBS_V2=env.obs_v2,
            ORDERED=ordered, ordered_acc_ptr=env.acc_i32,
        )

        if env._has_v2_shaping:
            v2_shaping_kernel[(blocks,)](
                env._v2_pos0, env._v2_pot0, env._v2_ps0, env._v2_b50_0, env._v2_acc0, env._v2_dr0,
                env._v2_t03_0, env._v2_g0_0, env._v2_g1_0, env.rl_sec,
                s["pos"], env.pos_lo, env.potential, env.dec_rescued,
                env.obs_buf, env.obs_buf.stride(0), env.nitro,
                ld.n_pack, stride_env, env.tail_buf, env.rew_f64,
                env.repeat, env.tick_ms, env.slot_cap,
                env._arc_waste, env._drift_overflow, env._nitro_idle, float(env.options.mini_boost_reward),
                B, REVERSE_START=bool(env.options.reverse_start), BLOCK=env_blk,
            )

        if run_lidar:
            env.gpu_grid.march_lidar(s["pos"], s["forward"], s["right"], env.ground_buf, env.obs_buf, B, env_mask=None, pos_lo=env.pos_lo)

        if copy_final_obs:
            env.final_obs_buf.copy_(env.obs_buf)
        if env.auto_reset and not defer_auto_reset:
            torch.ne(env.tail_buf[:, 1], 0.0, out=env.done_mask_i32)
            env._run_reset_And_observe(env.done_mask_i32, None)

    # ------------------------------------------------------------------
    # Public Drop-In API (100% compatible with GpuVecEnv V19.3 / V20.0)
    # ------------------------------------------------------------------
    def step_edges(self, rows, **kwargs):
        from ordered_events import pack_ordered_events
        events, lengths = pack_ordered_events(rows)
        return self.step_ordered_events(events, lengths, **kwargs)

    def step_ordered_events(self, events, lengths, *, copy=False, solver_fast=False, active_mask=None):
        env = self.vec_env
        ev, ln, _ = env._prepare_ordered_events(events, lengths)
        frozen = env._capture_ordered_inactive(active_mask)
        act_t = self._prep_active_mask(None, active_mask)
        fast = bool(solver_fast)
        if not fast:
            self._snapshot_v2_before_if_needed()
        self.ctx.step_ordered_events(ev, ln, act_t, fast, self.block_threads)
        if fast:
            if env.auto_reset:
                torch.ne(env.ended, 0, out=env.done_mask_i32)
                env._run_reset_And_observe(env.done_mask_i32, None)
        else:
            if act_t is not None:
                inactive = act_t == 0
                env.ended.masked_fill_(inactive, 0)
                env.dec_wall.masked_fill_(inactive, 0)
                env.dec_rescued.masked_fill_(inactive, 0)
                env.dec_nitro_grants.masked_fill_(inactive, 0)
            self._finish_full_obs_tick(ordered=True)
        env._restore_ordered_inactive(frozen)
        if copy:
            return env.obs_buf.clone(), env.final_obs_buf.clone(), env.tail_buf.clone()
        return env.obs_buf, env.final_obs_buf, env.tail_buf

    def _run_full_wk_tick_eager(self, wk: torch.Tensor, act_t: torch.Tensor | None) -> None:
        """Execute one full-obs (`solver_fast=False`) want_keys tick: C++ megakernel + full obs/lidar/auto-reset."""
        self._snapshot_v2_before_if_needed()
        self.ctx.step_want_keys(wk, act_t, False, self.block_threads)
        if act_t is not None:
            ina = act_t == 0
            self.vec_env.ended.masked_fill_(ina, 0)
            self.vec_env.dec_wall.masked_fill_(ina, 0)
            self.vec_env.dec_rescued.masked_fill_(ina, 0)
            self.vec_env.dec_nitro_grants.masked_fill_(ina, 0)
        self._finish_full_obs_tick(run_lidar=True, copy_final_obs=True)

    def _get_or_capture_full_wk_step_graph(self) -> Any:
        """Lazily capture a 1-replay CUDA Graph for unmasked `step_want_keys(solver_fast=False)`.

        Eliminates per-tick Python launch overhead for the C++ megakernel + full-obs/lidar/auto-reset
        epilogue on both large RL batches (`envs=8192`) and small eval/self-play envs (`envs=4/8`).
        """
        if self._wk_step_graph_attempted:
            return self._wk_step_graph_full
        self._wk_step_graph_attempted = True
        env = self.vec_env
        if (
            self.device.type != "cuda"
            or (not getattr(env, "_use_step_graph", True))
            or (not hasattr(env, "_save_graph_capture_state"))
            or (not hasattr(env, "_restore_graph_capture_state"))
        ):
            return None
        with torch.inference_mode(False), torch.no_grad():
            saved = env._save_graph_capture_state()
            try:
                env.want_keys.zero_()
                env.want_keys[:, 0] = 1
                env._run_reset_And_observe(None, True)
                stream = torch.cuda.Stream(device=self.device)
                stream.wait_stream(torch.cuda.current_stream(self.device))
                with torch.cuda.stream(stream):
                    for _ in range(2):
                        self._run_full_wk_tick_eager(env.want_keys, None)
                torch.cuda.current_stream(self.device).wait_stream(stream)
                env._run_reset_And_observe(None, True)
                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    self._run_full_wk_tick_eager(env.want_keys, None)
                self._wk_step_graph_full = graph
            except RuntimeError:
                self._wk_step_graph_full = None
            finally:
                env._restore_graph_capture_state(saved)
                del saved
        return self._wk_step_graph_full

    def step_want_keys(
        self,
        want_keys: torch.Tensor | np.ndarray,
        *,
        copy: bool = False,
        solver_fast: bool = False,
        active_mask: torch.Tensor | np.ndarray | None = None,
        active: torch.Tensor | np.ndarray | None = None,
        use_graph: bool | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        env = self.vec_env
        B = self.envs
        if isinstance(want_keys, torch.Tensor):
            if want_keys.shape != (B, 7):
                raise ValueError(f"Expected want_keys of shape ({B}, 7), got {tuple(want_keys.shape)}")
            if want_keys is not env.want_keys:
                env.want_keys.copy_(want_keys, non_blocking=(want_keys.device == self.device))
            wk = env.want_keys
        else:
            wk_in = torch.as_tensor(want_keys, device=self.device, dtype=torch.int32)
            if wk_in.shape != (B, 7):
                raise ValueError(f"Expected want_keys of shape ({B}, 7), got {tuple(wk_in.shape)}")
            env.want_keys.copy_(wk_in)
            wk = env.want_keys

        act_t = self._prep_active_mask(active, active_mask)
        fast = bool(solver_fast)

        if fast:
            self.ctx.step_want_keys(wk, act_t, True, self.block_threads)
            if env.auto_reset:
                torch.ne(env.ended, 0, out=env.done_mask_i32)
                env._run_reset_And_observe(env.done_mask_i32, None)
        elif act_t is None and (use_graph is not False):
            capturing = (self.device.type == "cuda") and torch.cuda.is_current_stream_capturing()
            graph = None if capturing else self._get_or_capture_full_wk_step_graph()
            if graph is not None:
                graph.replay()
            else:
                self._run_full_wk_tick_eager(wk, None)
        else:
            self._run_full_wk_tick_eager(wk, act_t)

        if copy:
            return env.obs_buf.clone(), env.final_obs_buf.clone(), env.tail_buf.clone()
        return env.obs_buf, env.final_obs_buf, env.tail_buf

    def rollout_want_keys(
        self,
        wk_seq_k: torch.Tensor | np.ndarray,
        *,
        active: torch.Tensor | np.ndarray | None = None,
        active_mask: torch.Tensor | np.ndarray | None = None,
        start_tick: int = 0,
        solver_fast: bool = True,
        deactivate_done: bool = False,
        refresh_tail_obs: bool = False,
        skip_intermediate_lidar: bool | None = None,
        use_graph: bool | None = None,
        copy: bool = False,
        return_accum: bool = False,
    ):
        """Run ``K`` consecutive ``(K, B, 7)`` ``want_keys`` ticks via the register-resident CUDA megakernel."""
        del use_graph  # Native C++ megakernel already fuses K ticks into 1 single kernel launch
        env = self.vec_env
        B = self.envs
        if isinstance(wk_seq_k, torch.Tensor):
            if wk_seq_k.ndim != 3 or wk_seq_k.shape[1] != B or wk_seq_k.shape[2] != 7:
                raise ValueError(f"Expected wk_seq_k of shape (K, {B}, 7), got {tuple(wk_seq_k.shape)}")
            K = int(wk_seq_k.shape[0])
            wk_u8 = wk_seq_k.to(device=self.device, dtype=torch.uint8, non_blocking=(wk_seq_k.device == self.device))
            if not wk_u8.is_contiguous():
                wk_u8 = wk_u8.contiguous()
        else:
            arr = np.asarray(wk_seq_k, dtype=np.uint8)
            if arr.ndim != 3 or arr.shape[1] != B or arr.shape[2] != 7:
                raise ValueError(f"Expected wk_seq_k of shape (K, {B}, 7), got {tuple(arr.shape)}")
            K = int(arr.shape[0])
            wk_u8 = torch.as_tensor(arr, device=self.device, dtype=torch.uint8).contiguous()
        if K <= 0:
            raise ValueError(f"K must be >= 1, got {K}")

        act_t = self._prep_active_mask(active, active_mask)
        masked = (act_t is not None) or bool(deactivate_done)
        fast = bool(solver_fast)
        deact = bool(deactivate_done)
        base_t = int(start_tick)

        if fast and (not refresh_tail_obs) and (not env.auto_reset):
            # Pure 1-launch register-resident K-tick CUDA megakernel!
            self.ctx.rollout_want_keys_k(
                wk_u8, K, 0, K, base_t, act_t,
                True, True, deact, True, self.block_threads,
            )
        elif fast and refresh_tail_obs and (not env.auto_reset):
            tail_start = max(0, K - env.hist_frames)
            if tail_start > 0:
                self.ctx.rollout_want_keys_k(
                    wk_u8, K, 0, tail_start, base_t, act_t,
                    True, True, deact, True, self.block_threads,
                )
            for step_i in range(tail_start, K):
                is_first = step_i == 0
                self.ctx.rollout_want_keys_k(
                    wk_u8, K, step_i, 1, base_t, act_t if is_first else None,
                    is_first, False, deact, True, self.block_threads,
                )
                self.compute_obs_now(
                    fill_history=False, shift_history=True,
                    env_mask=env._k_running if masked else None,
                )
                self.ctx.post_tick_accum(env.tail_buf, base_t, step_i, True, deact, 128)
        else:
            tail_start = max(0, K - env.hist_frames)
            skip_inter = (not env.auto_reset) if skip_intermediate_lidar is None else bool(skip_intermediate_lidar)
            lidar_start = 0 if (env.auto_reset or not skip_inter) else tail_start
            for step_i in range(K):
                is_first = step_i == 0
                if not fast:
                    self._snapshot_v2_before_if_needed()
                self.ctx.rollout_want_keys_k(
                    wk_u8, K, step_i, 1, base_t, act_t if is_first else None,
                    is_first, False, deact, fast, self.block_threads,
                )
                if fast:
                    if refresh_tail_obs and step_i >= tail_start:
                        self.compute_obs_now(
                            fill_history=False, shift_history=True,
                            env_mask=env._k_running if masked else None,
                        )
                else:
                    if masked:
                        ina = env._k_running == 0
                        env.ended.masked_fill_(ina, 0)
                        env.dec_wall.masked_fill_(ina, 0)
                        env.dec_rescued.masked_fill_(ina, 0)
                        env.dec_nitro_grants.masked_fill_(ina, 0)
                    self._finish_full_obs_tick(
                        run_lidar=(step_i >= lidar_start),
                        copy_final_obs=(env.auto_reset or step_i == K - 1),
                        defer_auto_reset=True,
                    )
                if env.auto_reset:
                    if fast:
                        torch.ne(env.ended, 0, out=env.done_mask_i32)
                    else:
                        torch.ne(env.tail_buf[:, 1], 0.0, out=env.done_mask_i32)
                    if masked:
                        env.done_mask_i32.mul_(env._k_running)
                self.ctx.post_tick_accum(env.tail_buf, base_t, step_i, fast, deact, 128)
                if env.auto_reset:
                    env._run_reset_And_observe(env.done_mask_i32, None)

        obs_ret = env.obs_buf.clone() if copy else env.obs_buf
        fobs_ret = env.final_obs_buf.clone() if copy else env.final_obs_buf
        tail_ret = env.tail_buf.clone() if copy else env.tail_buf
        if return_accum:
            return obs_ret, fobs_ret, tail_ret, env._pack_k_accum_dict(copy=copy)
        return obs_ret, fobs_ret, tail_ret

    rollout_want_keys_graph = rollout_want_keys
    step_want_keys_k_graph = rollout_want_keys

    def rollout_macro(
        self,
        macro_cfg: torch.Tensor | np.ndarray,
        K: int,
        *,
        active: torch.Tensor | np.ndarray | None = None,
        active_mask: torch.Tensor | np.ndarray | None = None,
        start_tick: int = 0,
        seg_offset: int = 0,
        finish_line_prog: float | None = None,
        seed_wk_k: torch.Tensor | np.ndarray | None = None,
        seed_shift: torch.Tensor | np.ndarray | None = None,
        record_wk_out: torch.Tensor | bool = False,
        reset_rdown_state: bool = False,
        solver_fast: bool = True,
        deactivate_done: bool = True,
        refresh_tail_obs: bool = False,
        skip_intermediate_lidar: bool | None = None,
        use_graph: bool | None = None,
        copy: bool = False,
        return_accum: bool = False,
    ):
        """Run ``K`` consecutive reactive V19 macro + physics ticks in 1 single CUDA megakernel launch."""
        del use_graph
        env = self.vec_env
        B = self.envs
        K = int(K)
        if K <= 0:
            raise ValueError(f"K must be >= 1, got {K}")

        record_tensor = record_wk_out if isinstance(record_wk_out, torch.Tensor) else None
        if record_tensor is not None and tuple(record_tensor.shape) != (K, B, 7):
            raise ValueError(f"Expected record_wk_out of shape ({K}, {B}, 7), got {tuple(record_tensor.shape)}")
        record_wk = bool(record_wk_out) if record_tensor is None else True

        rec_buf: torch.Tensor | None = None
        need_rec_copy = False
        if record_wk:
            if (
                record_tensor is not None
                and record_tensor.device == self.device
                and record_tensor.dtype == torch.uint8
                and record_tensor.is_contiguous()
            ):
                rec_buf = record_tensor
            else:
                rec_buf = self._rec_wk_cache.get(K)
                if rec_buf is None or tuple(rec_buf.shape) != (K, B, 7):
                    with torch.inference_mode(False), torch.no_grad():
                        rec_buf = torch.zeros((K, B, 7), device=self.device, dtype=torch.uint8)
                    self._rec_wk_cache[K] = rec_buf
                else:
                    rec_buf.zero_()
                need_rec_copy = record_tensor is not None

        env._stage_macro_cfg(macro_cfg, K)
        act_t = self._prep_active_mask(active, active_mask)
        if reset_rdown_state:
            env.reset_macro_state()

        has_seed = False
        seed_buf: torch.Tensor | None = None
        if seed_wk_k is not None:
            if isinstance(seed_wk_k, torch.Tensor):
                sk = seed_wk_k.to(device=self.device, dtype=torch.int32, non_blocking=(seed_wk_k.device == self.device))
            else:
                sk = torch.as_tensor(seed_wk_k, device=self.device, dtype=torch.int32)
            if sk.ndim != 2 or sk.shape[1] != 7 or sk.shape[0] < 1:
                raise ValueError(f"Expected seed_wk_k of shape (>=1, 7), got {tuple(sk.shape)}")
            seed_buf = sk if sk.is_contiguous() else sk.contiguous()
            has_seed = True

        shift_buf: torch.Tensor | None = None
        if seed_shift is not None:
            if isinstance(seed_shift, torch.Tensor):
                ss = seed_shift.to(device=self.device, dtype=torch.int32, non_blocking=(seed_shift.device == self.device))
            else:
                ss = torch.as_tensor(seed_shift, device=self.device, dtype=torch.int32)
            if ss.ndim != 1 or ss.shape[0] != B:
                raise ValueError(f"Expected seed_shift of shape ({B},), got {tuple(ss.shape)}")
            shift_buf = ss if ss.is_contiguous() else ss.contiguous()

        fin_prog = (
            float(finish_line_prog)
            if finish_line_prog is not None
            else float(env.lap_length * float(env.env_laps))
        )
        masked = (act_t is not None) or bool(deactivate_done)
        fast = bool(solver_fast)
        deact = bool(deactivate_done)
        base_t = int(start_tick)
        base_seg = int(seg_offset)

        if fast and (not refresh_tail_obs) and (not env.auto_reset):
            # Pure 1-launch register-resident K-tick macro + physics CUDA megakernel!
            self.ctx.rollout_macro_k(
                env._k_macro_cfg, K, 0, K, base_t, base_seg,
                has_seed, fin_prog, seed_buf, shift_buf, rec_buf, record_wk,
                act_t, True, True, deact, True, self.block_threads,
            )
        elif fast and refresh_tail_obs and (not env.auto_reset):
            tail_start = max(0, K - env.hist_frames)
            if tail_start > 0:
                self.ctx.rollout_macro_k(
                    env._k_macro_cfg, K, 0, tail_start, base_t, base_seg,
                    has_seed, fin_prog, seed_buf, shift_buf, rec_buf, record_wk,
                    act_t, True, True, deact, True, self.block_threads,
                )
            for step_i in range(tail_start, K):
                is_first = step_i == 0
                self.ctx.rollout_macro_k(
                    env._k_macro_cfg, K, step_i, 1, base_t, base_seg,
                    has_seed, fin_prog, seed_buf, shift_buf, rec_buf, record_wk,
                    act_t if is_first else None, is_first, False, deact, True, self.block_threads,
                )
                self.compute_obs_now(
                    fill_history=False, shift_history=True,
                    env_mask=env._k_running if masked else None,
                )
                self.ctx.post_tick_accum(env.tail_buf, base_t, step_i, True, deact, 128)
        else:
            tail_start = max(0, K - env.hist_frames)
            skip_inter = (not env.auto_reset) if skip_intermediate_lidar is None else bool(skip_intermediate_lidar)
            lidar_start = 0 if (env.auto_reset or not skip_inter) else tail_start
            for step_i in range(K):
                is_first = step_i == 0
                if not fast:
                    self._snapshot_v2_before_if_needed()
                self.ctx.rollout_macro_k(
                    env._k_macro_cfg, K, step_i, 1, base_t, base_seg,
                    has_seed, fin_prog, seed_buf, shift_buf, rec_buf, record_wk,
                    act_t if is_first else None, is_first, False, deact, fast, self.block_threads,
                )
                if fast:
                    if refresh_tail_obs and step_i >= tail_start:
                        self.compute_obs_now(
                            fill_history=False, shift_history=True,
                            env_mask=env._k_running if masked else None,
                        )
                else:
                    if masked:
                        ina = env._k_running == 0
                        env.ended.masked_fill_(ina, 0)
                        env.dec_wall.masked_fill_(ina, 0)
                        env.dec_rescued.masked_fill_(ina, 0)
                        env.dec_nitro_grants.masked_fill_(ina, 0)
                    self._finish_full_obs_tick(
                        run_lidar=(step_i >= lidar_start),
                        copy_final_obs=(env.auto_reset or step_i == K - 1),
                        defer_auto_reset=True,
                    )
                if env.auto_reset:
                    if fast:
                        torch.ne(env.ended, 0, out=env.done_mask_i32)
                    else:
                        torch.ne(env.tail_buf[:, 1], 0.0, out=env.done_mask_i32)
                    if masked:
                        env.done_mask_i32.mul_(env._k_running)
                self.ctx.post_tick_accum(env.tail_buf, base_t, step_i, fast, deact, 128)
                if env.auto_reset:
                    env._run_reset_And_observe(env.done_mask_i32, None)

        self.last_macro_wk = rec_buf if record_wk else None
        env.last_macro_wk = self.last_macro_wk
        if need_rec_copy and record_tensor is not None and rec_buf is not None:
            record_tensor.copy_(rec_buf, non_blocking=(record_tensor.device == self.device))

        obs_ret = env.obs_buf.clone() if copy else env.obs_buf
        fobs_ret = env.final_obs_buf.clone() if copy else env.final_obs_buf
        tail_ret = env.tail_buf.clone() if copy else env.tail_buf
        if return_accum:
            return obs_ret, fobs_ret, tail_ret, env._pack_k_accum_dict(copy=copy, wk_seq=self.last_macro_wk)
        return obs_ret, fobs_ret, tail_ret

    rollout_macro_graph = rollout_macro
    rollout_macro_k_graph = rollout_macro

    def query_v22_rays_fp32(
        self,
        origins: torch.Tensor,
        dirs: torch.Tensor,
        ranges: torch.Tensor,
        out_frac: torch.Tensor,
        *,
        env_mask: torch.Tensor | None = None,
        block_threads: int = 128,
    ) -> torch.Tensor:
        """Native CUDA pure-FP32 2D Amanatides-Woo DDA 12-ray query (cell Y-cull + zero-write env_mask)."""
        self.ctx.query_v22_rays_fp32(origins, dirs, ranges, out_frac, int(block_threads), env_mask)
        return out_frac

    def step_v22_1x8ms(
        self,
        wk0: torch.Tensor | np.ndarray,
        *,
        active_mask: torch.Tensor | np.ndarray | None = None,
        heavy_wall_slam_kmh: float = 25.0,
        out_i32: torch.Tensor | None = None,
        out_f32: torch.Tensor | None = None,
        block_threads: int | None = None,
        clone_outputs: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Execute one native 8ms tick.

        ``out_i32`` and ``out_f32`` default to engine-owned shared buffers for
        zero-allocation hot-path use.  Pass ``clone_outputs=True`` when retaining
        results beyond the next fused step; explicit output tensors remain caller-owned.

        Accepts ``wk0`` of shape ``(B, 7)`` in either ``uint8`` or ``int32`` (zero-copy when already
        contiguous on the engine's CUDA device) and packs telemetry into the shared ``(B, 8)`` i32
        & ``(B, 4)`` f32 buffers (``V22_2X8MS_I32_COLS`` & ``V22_2X8MS_F32_COLS``).
        """
        B = self.envs
        if isinstance(wk0, torch.Tensor):
            if wk0.ndim != 2 or tuple(wk0.shape) != (B, 7):
                raise ValueError(f"Expected wk0 of shape ({B}, 7), got {tuple(wk0.shape)}")
            if wk0.device == self.device and wk0.dtype in (torch.uint8, torch.int32) and wk0.is_contiguous():
                wk0_t = wk0
            else:
                self._v22_wk0_u8.copy_(wk0, non_blocking=(wk0.device == self.device))
                wk0_t = self._v22_wk0_u8
        else:
            arr = np.asarray(wk0, dtype=np.uint8)
            if arr.ndim != 2 or arr.shape != (B, 7):
                raise ValueError(f"Expected wk0 of shape ({B}, 7), got {arr.shape}")
            self._v22_wk0_u8.copy_(torch.as_tensor(arr, device=self.device, dtype=torch.uint8))
            wk0_t = self._v22_wk0_u8

        act_t = self._prep_active_mask(None, active_mask)
        oi = self._v22_2x8ms_i32 if out_i32 is None else out_i32
        of = self._v22_2x8ms_f32 if out_f32 is None else out_f32
        blk = self.block_threads if block_threads is None else int(block_threads)
        self.ctx.step_v22_1x8ms(wk0_t, oi, of, act_t, float(heavy_wall_slam_kmh), blk)
        return (oi.clone(), of.clone()) if clone_outputs else (oi, of)

    def step_v22_2x8ms(
        self,
        wk0: torch.Tensor | np.ndarray,
        wk1: torch.Tensor | np.ndarray,
        *,
        active_mask: torch.Tensor | np.ndarray | None = None,
        heavy_wall_slam_kmh: float = 25.0,
        out_i32: torch.Tensor | None = None,
        out_f32: torch.Tensor | None = None,
        block_threads: int | None = None,
        clone_outputs: bool = False,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Execute two consecutive 8ms ticks.

        The default return aliases engine-owned shared telemetry buffers.  Use
        ``clone_outputs=True`` for independent tensors safe to retain externally.

        Accepts ``wk0`` and ``wk1`` of shape ``(B, 7)`` in either ``uint8`` or ``int32`` (zero-copy when
        already contiguous on the engine's CUDA device with matching dtype).
        Returns ``(out_i32, out_f32)`` with columns defined by ``V22_2X8MS_I32_COLS`` & ``V22_2X8MS_F32_COLS``.
        """
        B = self.envs

        def _stage_wk(src: torch.Tensor | np.ndarray, fallback_buf: torch.Tensor, name: str) -> torch.Tensor:
            if isinstance(src, torch.Tensor):
                if src.ndim != 2 or tuple(src.shape) != (B, 7):
                    raise ValueError(f"Expected {name} of shape ({B}, 7), got {tuple(src.shape)}")
                if src.device == self.device and src.dtype in (torch.uint8, torch.int32) and src.is_contiguous():
                    return src
                fallback_buf.copy_(src, non_blocking=(src.device == self.device))
                return fallback_buf
            arr = np.asarray(src, dtype=np.uint8)
            if arr.ndim != 2 or arr.shape != (B, 7):
                raise ValueError(f"Expected {name} of shape ({B}, 7), got {arr.shape}")
            fallback_buf.copy_(torch.as_tensor(arr, device=self.device, dtype=torch.uint8))
            return fallback_buf

        wk0_t = _stage_wk(wk0, self._v22_wk0_u8, "wk0")
        wk1_t = _stage_wk(wk1, self._v22_wk1_u8, "wk1")
        if wk0_t.dtype != wk1_t.dtype:
            self._v22_wk0_u8.copy_(wk0_t)
            self._v22_wk1_u8.copy_(wk1_t)
            wk0_t = self._v22_wk0_u8
            wk1_t = self._v22_wk1_u8

        act_t = self._prep_active_mask(None, active_mask)
        oi = self._v22_2x8ms_i32 if out_i32 is None else out_i32
        of = self._v22_2x8ms_f32 if out_f32 is None else out_f32
        blk = self.block_threads if block_threads is None else int(block_threads)
        self.ctx.step_v22_2x8ms(wk0_t, wk1_t, oi, of, act_t, float(heavy_wall_slam_kmh), blk)
        return (oi.clone(), of.clone()) if clone_outputs else (oi, of)

    def v22_fused_obs_122(
        self,
        *,
        held_3: torch.Tensor,
        prev_act_6: torch.Tensor,
        airborne_ticks: torch.Tensor,
        prev_slip: torch.Tensor,
        lut_pos: torch.Tensor,
        lut_fwd: torch.Tensor,
        sec_offset: torch.Tensor,
        lookahead: torch.Tensor,
        ray_cos: torch.Tensor,
        ray_sin: torch.Tensor,
        ray_height: torch.Tensor,
        ray_range: torch.Tensor,
        out_obs: torch.Tensor,
        env_mask: torch.Tensor | None = None,
        drift_max_gauge: float,
        inst_gauge_len: float,
        inst_min_usable: float,
        charger_dur: float,
        lap_len: float,
        total_race_len: float,
        n_bins_f: float,
        n_bins_max: int,
        n_sections: int,
        block_threads: int = 128,
    ) -> torch.Tensor:
        """Single-kernel warp-cooperative V22 122-d observation assembler (16 threads/env, zero _ray_* HBM!)."""
        self.ctx.v22_fused_obs_122(
            held_3,
            prev_act_6,
            airborne_ticks,
            prev_slip,
            lut_pos,
            lut_fwd,
            sec_offset,
            lookahead,
            ray_cos,
            ray_sin,
            ray_height,
            ray_range,
            out_obs,
            float(drift_max_gauge),
            float(inst_gauge_len),
            float(inst_min_usable),
            float(charger_dur),
            float(lap_len),
            float(total_race_len),
            float(n_bins_f),
            int(n_bins_max),
            int(n_sections),
            env_mask,
            int(block_threads),
        )
        return out_obs

    def compute_obs_now(
        self,
        *,
        fill_history: bool = True,
        shift_history: bool = False,
        env_mask: torch.Tensor | None = None,
        copy: bool = False,
    ) -> torch.Tensor:
        try:
            return self.vec_env.compute_obs_now(
                fill_history=fill_history,
                shift_history=shift_history,
                env_mask=env_mask,
                copy=copy,
            )
        except TypeError:
            return self.vec_env.compute_obs_now(fill_history=fill_history, copy=copy)

    def compute_macro_want_keys(self, *args: Any, **kwargs: Any):
        return self.vec_env.compute_macro_want_keys(*args, **kwargs)

    def read_solver_state(self) -> dict[str, torch.Tensor]:
        return self.vec_env.read_solver_state()

    def reset_macro_state(self) -> None:
        self.vec_env.reset_macro_state()

    def reset(self, *args: Any, **kwargs: Any):
        return self.vec_env.reset(*args, **kwargs)

    def capture_snapshot(self):
        return self.vec_env.capture_snapshot()

    def restore_snapshot(self, snap: Any) -> None:
        self.vec_env.restore_snapshot(snap)

    @property
    def dual_boost_auto(self) -> bool:
        return bool(self.vec_env.dual_auto)

    def close(self) -> None:
        self._wk_step_graph_full = None
        self._wk_step_graph_attempted = False
        self._pinned_refs.clear()
        self._scene_derived_cache.clear()
        orig_close = getattr(self, "_orig_vec_env_close", None)
        if orig_close is not None:
            orig_close()
        else:
            self.vec_env.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.vec_env, name)


def attach_cuda_native(
    vec_env: Any,
    *,
    block_threads: int = 64,
    cache_dir: str | os.PathLike | None = None,
    verbose: bool = False,
) -> CudaNativeEngine:
    """Bind ``CudaNativeEngine`` onto ``vec_env`` in-place and return the engine wrapper.

    Supports both ``env = CudaNativeEngine(env)`` (proxy wrapper) and ``attach_cuda_native(env)``
    (in-place method binding on an existing ``GpuVecEnv`` instance for ``--backend cuda_native``).
    """
    if isinstance(vec_env, CudaNativeEngine):
        return vec_env
    existing = getattr(vec_env, "_cuda_native_engine", None)
    if isinstance(existing, CudaNativeEngine):
        return existing
    eng = CudaNativeEngine(vec_env, block_threads=block_threads, cache_dir=cache_dir, verbose=verbose)
    vec_env._cuda_native_engine = eng
    vec_env.is_cuda_native = True
    if not hasattr(vec_env, "dual_boost_auto"):
        vec_env.dual_boost_auto = bool(vec_env.dual_auto)
    eng._orig_vec_env_close = getattr(vec_env, "close", None)
    if eng._orig_vec_env_close is not None:
        vec_env.close = eng.close
    vec_env.step_want_keys = eng.step_want_keys
    vec_env.step_ordered_events = eng.step_ordered_events
    vec_env.step_edges = eng.step_edges
    vec_env.rollout_want_keys = eng.rollout_want_keys
    vec_env.rollout_want_keys_graph = eng.rollout_want_keys_graph
    vec_env.step_want_keys_k_graph = eng.step_want_keys_k_graph
    vec_env.rollout_macro = eng.rollout_macro
    vec_env.rollout_macro_graph = eng.rollout_macro_graph
    vec_env.rollout_macro_k_graph = eng.rollout_macro_k_graph
    vec_env._cuda_native_v22_rays_fp32 = eng.query_v22_rays_fp32
    vec_env.query_v22_rays_fp32 = eng.query_v22_rays_fp32
    vec_env._cuda_native_v22_step_1x8ms = eng.step_v22_1x8ms
    vec_env.step_v22_1x8ms = eng.step_v22_1x8ms
    vec_env._cuda_native_v22_step_2x8ms = eng.step_v22_2x8ms
    vec_env.step_v22_2x8ms = eng.step_v22_2x8ms
    vec_env._cuda_native_v22_fused_obs_122 = eng.v22_fused_obs_122
    vec_env.v22_fused_obs_122 = eng.v22_fused_obs_122
    return eng
