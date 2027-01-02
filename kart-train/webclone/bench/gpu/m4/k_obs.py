"""V22.0 Lightweight 122-d Triton GPU Observation Kernels & Pure-CPU Reference Assembler.

Standalone module — ZERO modifications to ``k_obs_rl.py`` (``OBS_DIM=160/176`` untouched!).

Key architectural wins over the legacy 160/176-d observation pipeline:
  1. **12 Single Slab-DDA Ray Casts** (7 horizontal wall rays at ``+0.55m`` + 5 curb rays at
     ``+0.18m``) reusing ``GpuRayGrid``'s exact ``query_rays_dda_kernel`` -> **13.75x fewer
     ray queries** than the legacy ``11 x 15 = 165`` terrain-march lidar.
  2. **O(1) Uniform-Arclength 12-Waypoint Centerline Lookahead** at fixed distances
     ``(8, 16, 26, 38, 52, 68, 86, 108, 134, 165, 200, 245) m``, yielding
     ``[local_x, local_z, heading_sin, elevation_y]`` for all 12 horizons.
  3. **Exact 4-Wheel Independent Grounded State** (`obs[106:110]`, plus `all_4_wheels_grounded`
     at `obs[116]`) directly from `LiveDevice.s["hit"]`.
  4. **Strict Finite Sanitization**: every output channel is clamped & NaN/Inf-guarded to `0.0`.
  5. **Pure-CPU / PyTorch Reference Path** (`assemble_v22_obs_cpu_ref`) matching the Triton GPU
     assembler 1-to-1 for zero-GPU unit tests and mock training.
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import torch
import triton
import triton.language as tl
from triton.language.extra import libdevice

M4_DIR = Path(__file__).resolve().parent
if str(M4_DIR) not in sys.path:
    sys.path.insert(0, str(M4_DIR))

from macro_obs_contract import (  # noqa: E402
    V22_CURB_RAY_DEG,
    V22_CURB_RAY_HEIGHT_M,
    V22_CURB_RAY_RANGE_M,
    V22_LOOKAHEAD_M,
    V22_NUM_CURB_RAYS,
    V22_NUM_WALL_RAYS,
    V22_NUM_WAYPOINTS,
    V22_OBS_DIM,
    V22_TOTAL_RAYS,
    V22_WALL_RAY_DEG,
    V22_WALL_RAY_HEIGHT_M,
    V22_WALL_RAY_RANGE_M,
)

# Precomputed 12-ray geometry tables (7 wall rays + 5 curb rays)
_ALL_RAY_DEG = V22_WALL_RAY_DEG + V22_CURB_RAY_DEG
_ALL_RAY_COS = tuple(math.cos(math.radians(d)) for d in _ALL_RAY_DEG)
_ALL_RAY_SIN = tuple(math.sin(math.radians(d)) for d in _ALL_RAY_DEG)
_ALL_RAY_RANGE = V22_WALL_RAY_RANGE_M + V22_CURB_RAY_RANGE_M
_ALL_RAY_HEIGHT = (V22_WALL_RAY_HEIGHT_M,) * V22_NUM_WALL_RAYS + (V22_CURB_RAY_HEIGHT_M,) * V22_NUM_CURB_RAYS

BOOSTER_SLOT = 6
TEAM_BOOSTER_SLOT = 14
_BOOSTER_SLOT_TL = tl.constexpr(6)
_TEAM_BOOSTER_SLOT_TL = tl.constexpr(14)

_SCHEME_A_FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"competitor[_\-]?intel", re.IGNORECASE),
    re.compile(r"omystico", re.IGNORECASE),
    re.compile(r"_top6_dataset", re.IGNORECASE),
    re.compile(r"ksv[\-_]ref[\-_]?", re.IGNORECASE),
    re.compile(r"v18_exp_shards", re.IGNORECASE),
    re.compile(r"pure[\-_]cpp20[\-_]cuda[\-_]native", re.IGNORECASE),
    re.compile(r"(?:^|[/\\_\-.])(?:id[=_\-]?)?(?:390|389|385)(?:$|[/\\_\-.])", re.IGNORECASE),
)


def _assert_scheme_a_raceline_path(path: str | Path, *, flag_name: str = "--raceline-json") -> Path:
    """Fail-closed STRICT Scheme A path guard for pure-geometry raceline files."""
    raw_str = str(path)
    p = Path(path)
    resolved_str = str(p.resolve())
    for txt in (raw_str.replace("\\", "/"), resolved_str.replace("\\", "/")):
        if any(pat.search(txt) for pat in _SCHEME_A_FORBIDDEN_PATTERNS):
            raise ValueError(f"STRICT Scheme A violation in {flag_name}: {raw_str!r}")
    return p


def _project_polyline_xz(
    query_xz: np.ndarray,
    ref_center_xz: np.ndarray,
    ref_opt_vals: np.ndarray,
    query_fwd_xz: np.ndarray | None = None,
) -> np.ndarray:
    """Project an ordered closed query line onto a closed reference polyline."""
    n_q = int(query_xz.shape[0])
    m = int(ref_center_xz.shape[0])
    if n_q == 0:
        return np.empty((0, ref_opt_vals.shape[1]), dtype=np.float64)
    if m == 0 or ref_opt_vals.shape[0] != m:
        raise ValueError("reference centerline and raceline must have the same nonzero length")
    seg_a = ref_center_xz
    seg_b = np.roll(ref_center_xz, -1, axis=0)
    seg_ab = seg_b - seg_a
    seg_len2 = np.maximum(np.sum(seg_ab * seg_ab, axis=1), 1e-12)
    opt_a = ref_opt_vals
    opt_b = np.roll(ref_opt_vals, -1, axis=0)
    ref_fwd = np.roll(ref_center_xz, -1, axis=0) - np.roll(ref_center_xz, 1, axis=0)
    ref_norm = np.linalg.norm(ref_fwd, axis=1, keepdims=True)
    ref_fwd = ref_fwd / np.maximum(ref_norm, 1e-12)
    if query_fwd_xz is None:
        query_fwd_xz = np.roll(query_xz, -1, axis=0) - np.roll(query_xz, 1, axis=0)
        query_fwd_xz /= np.maximum(np.linalg.norm(query_fwd_xz, axis=1, keepdims=True), 1e-12)

    out = np.empty((n_q, ref_opt_vals.shape[1]), dtype=np.float64)
    half_win = max(16, int(math.ceil(0.20 * m)))
    use_window = (2 * half_win + 1) < m
    all_k = np.arange(m, dtype=np.int64)
    offsets = np.arange(0, max(16, int(math.ceil(0.04 * m))) + 1, dtype=np.int64)

    def evaluate(q, cand_k, tangent, min_dot):
        aq = q[None, :] - seg_a[cand_k]
        ab_c = seg_ab[cand_k]
        t_c = np.clip((aq[:, 0] * ab_c[:, 0] + aq[:, 1] * ab_c[:, 1]) / seg_len2[cand_k], 0.0, 1.0)
        proj = seg_a[cand_k] + t_c[:, None] * ab_c
        d2 = (proj[:, 0] - q[0]) ** 2 + (proj[:, 1] - q[1]) ** 2
        align = ref_fwd[cand_k] @ tangent
        valid = align > min_dot
        choice = int(np.argmin(np.where(valid, d2, np.inf))) if np.any(valid) else -1
        return choice, d2, t_c

    c0, d20, t0 = evaluate(query_xz[0], all_k, query_fwd_xz[0], 0.0)
    if c0 < 0:
        c0 = int(np.argmin(d20))
    k_prev = int(c0)
    t_best = float(t0[c0])
    out[0] = (1.0 - t_best) * opt_a[k_prev] + t_best * opt_b[k_prev]
    for j in range(1, n_q):
        q = query_xz[j]
        cand_k = (k_prev + offsets) % m if use_window else all_k
        # Keep candidate indices absolute; the local window is sparse and must not index its own array.
        bi, d2, t_c = evaluate(q, cand_k, query_fwd_xz[j], -0.2)
        if bi < 0 or float(d2[bi]) > 625.0:
            cand_k = all_k
            bi, d2, t_c = evaluate(q, cand_k, query_fwd_xz[j], -0.2)
            if bi < 0:
                bi, d2, t_c = evaluate(q, cand_k, query_fwd_xz[j], -1.0)
        k_best = int(cand_k[bi])
        t_best = float(t_c[bi])
        out[j] = (1.0 - t_best) * opt_a[k_best] + t_best * opt_b[k_best]
        k_prev = k_best
    return out


# ---------------------------------------------------------------------------
# 1. Track Centerline Uniform 1.0m Arclength LUT (O(1) GPU & CPU Lookahead)
# ---------------------------------------------------------------------------
class V22CenterlineTable:
    """Uniform ``1.0 m`` arclength-sampled track centerline built from ``GpuTrackMeta``."""

    def __init__(
        self,
        lut_pos: torch.Tensor,
        lut_fwd: torch.Tensor,
        sec_offset: torch.Tensor,
        lap_length: float,
    ) -> None:
        self.lut_pos = lut_pos.contiguous()          # (L + 1, 3) float32
        self.lut_fwd = lut_fwd.contiguous()          # (L + 1, 3) float32
        self.sec_offset = sec_offset.contiguous()    # (S,) float32 (-1.0 if off main loop)
        self.lap_length = max(1.0, float(lap_length))
        self.n_bins = int(lut_pos.shape[0]) - 1      # >= 1
        self.device = lut_pos.device
        # CPU geometry is reused by raceline projection; copy once at table construction.
        self._lut_pos_np = self.lut_pos.detach().cpu().numpy().astype(np.float64, copy=True)
        self._lut_fwd_np = self.lut_fwd.detach().cpu().numpy().astype(np.float64, copy=True)

    @classmethod
    def from_gpu_meta(cls, gpu_meta: Any, device: torch.device | str | None = None) -> "V22CenterlineTable":
        """Walk the main loop of ``GpuTrackMeta`` once on CPU and upload a compact ``1.0m`` LUT."""
        dev = torch.device(device) if device is not None else getattr(gpu_meta, "dev", torch.device("cpu"))
        n_sec = max(1, int(getattr(gpu_meta, "n_sections", 1)))
        first_sec = int(getattr(gpu_meta, "first", 0))
        lap_len_meta = float(getattr(gpu_meta, "lap_length", 0.0) or getattr(gpu_meta, "lap_distance", 0.0) or 0.0)

        has_frames = (
            hasattr(gpu_meta, "frame_start")
            and hasattr(gpu_meta, "frame_pos")
            and hasattr(gpu_meta, "frame_fwd")
            and hasattr(gpu_meta, "next_sec")
        )
        if not has_frames:
            return cls.make_synthetic_circle(radius=max(60.0, lap_len_meta / (2.0 * math.pi) if lap_len_meta > 10.0 else 120.0), n_sections=n_sec, device=dev)

        next_sec = gpu_meta.next_sec.detach().cpu().numpy().astype(np.int32)
        f_start = gpu_meta.frame_start.detach().cpu().numpy().astype(np.int32)
        f_pos = gpu_meta.frame_pos.detach().cpu().numpy().astype(np.float64)
        f_fwd = gpu_meta.frame_fwd.detach().cpu().numpy().astype(np.float64)
        f_pref = gpu_meta.frame_prefix.detach().cpu().numpy().astype(np.float64) if hasattr(gpu_meta, "frame_prefix") else None
        sec_len_arr = gpu_meta.sec_len.detach().cpu().numpy().astype(np.float64) if hasattr(gpu_meta, "sec_len") else None

        # Trace canonical main loop starting at first_sec
        visited: set[int] = set()
        loop_secs: list[int] = []
        cur = first_sec if 0 <= first_sec < n_sec else 0
        while 0 <= cur < n_sec and cur not in visited:
            visited.add(cur)
            loop_secs.append(cur)
            nxt = int(next_sec[cur])
            if nxt == first_sec or nxt < 0 or nxt >= n_sec:
                break
            cur = nxt
        if not loop_secs:
            loop_secs = list(range(n_sec))

        sec_offset = np.full((n_sec,), -1.0, dtype=np.float64)
        pts: list[np.ndarray] = []
        fwds: list[np.ndarray] = []
        cum_s: list[float] = []
        s_acc = 0.0

        for si in loop_secs:
            sec_offset[si] = s_acc
            a = int(f_start[si])
            b = int(f_start[si + 1]) if (si + 1) < len(f_start) else a
            if b <= a or a < 0 or b > f_pos.shape[0]:
                s_len = float(sec_len_arr[si]) if (sec_len_arr is not None and si < len(sec_len_arr)) else 10.0
                s_acc += max(0.0, s_len)
                continue
            for fi in range(a, b):
                p = f_pos[fi]
                fw = f_fwd[fi]
                if not pts:
                    pts.append(p)
                    fwds.append(fw)
                    cum_s.append(0.0)
                else:
                    if f_pref is not None and fi > a:
                        ds = max(0.0, float(f_pref[fi] - f_pref[fi - 1]))
                    else:
                        ds = float(np.linalg.norm(p - pts[-1]))
                    if ds > 1e-4:
                        s_acc += ds
                        pts.append(p)
                        fwds.append(fw)
                        cum_s.append(s_acc)
            # Advance across section gap if last frame differs from next section's first frame
            if sec_len_arr is not None and si < len(sec_len_arr):
                expected = sec_offset[si] + max(0.0, float(sec_len_arr[si]))
                if expected > s_acc + 1e-3:
                    s_acc = expected

        if len(pts) < 2 or s_acc < 1.0:
            return cls.make_synthetic_circle(radius=max(60.0, lap_len_meta / (2.0 * math.pi) if lap_len_meta > 10.0 else 120.0), n_sections=n_sec, device=dev)

        # Close loop smoothly back to start
        pts_arr = np.asarray(pts, dtype=np.float64)
        fwds_arr = np.asarray(fwds, dtype=np.float64)
        s_arr = np.asarray(cum_s, dtype=np.float64)
        closing_ds = float(np.linalg.norm(pts_arr[0] - pts_arr[-1]))
        total_len = max(s_arr[-1] + max(closing_ds, 1e-3), lap_len_meta if lap_len_meta > 1.0 else 0.0)
        if closing_ds > 1e-4 or total_len > s_arr[-1] + 1e-4:
            pts_arr = np.vstack([pts_arr, pts_arr[0:1]])
            fwds_arr = np.vstack([fwds_arr, fwds_arr[0:1]])
            s_arr = np.append(s_arr, total_len)
        else:
            total_len = float(s_arr[-1])

        n_bins = max(4, int(math.ceil(total_len)))
        sample_s = np.linspace(0.0, total_len, n_bins + 1, dtype=np.float64)
        lut_pos_np = np.zeros((n_bins + 1, 3), dtype=np.float32)
        lut_fwd_np = np.zeros((n_bins + 1, 3), dtype=np.float32)
        for c in range(3):
            lut_pos_np[:, c] = np.interp(sample_s, s_arr, pts_arr[:, c]).astype(np.float32)
            lut_fwd_np[:, c] = np.interp(sample_s, s_arr, fwds_arr[:, c]).astype(np.float32)
        # Re-normalize horizontal forward vectors in LUT
        fh = np.hypot(lut_fwd_np[:, 0], lut_fwd_np[:, 2])
        safe_fh = np.where(fh > 1e-6, fh, 1.0)
        lut_fwd_np[:, 0] = np.where(fh > 1e-6, lut_fwd_np[:, 0] / safe_fh, 0.0)
        lut_fwd_np[:, 2] = np.where(fh > 1e-6, lut_fwd_np[:, 2] / safe_fh, 1.0)
        lut_pos_np[-1] = lut_pos_np[0]
        lut_fwd_np[-1] = lut_fwd_np[0]

        return cls(
            lut_pos=torch.as_tensor(lut_pos_np, device=dev, dtype=torch.float32),
            lut_fwd=torch.as_tensor(lut_fwd_np, device=dev, dtype=torch.float32),
            sec_offset=torch.as_tensor(sec_offset.astype(np.float32), device=dev, dtype=torch.float32),
            lap_length=total_len,
        )

    @classmethod
    def make_synthetic_circle(
        cls,
        *,
        radius: float = 120.0,
        n_sections: int = 8,
        device: torch.device | str = "cpu",
    ) -> "V22CenterlineTable":
        """Synthetic circular loop for pure-CPU unit tests & mock envs (zero external files)."""
        dev = torch.device(device)
        lap_len = 2.0 * math.pi * float(radius)
        n_bins = max(32, int(math.ceil(lap_len)))
        theta = np.linspace(0.0, 2.0 * math.pi, n_bins + 1, dtype=np.float64)
        lut_pos = np.zeros((n_bins + 1, 3), dtype=np.float32)
        lut_fwd = np.zeros((n_bins + 1, 3), dtype=np.float32)
        lut_pos[:, 0] = (radius * np.sin(theta)).astype(np.float32)
        lut_pos[:, 1] = (2.0 * np.sin(2.0 * theta)).astype(np.float32)  # gentle elevation wave
        lut_pos[:, 2] = (radius * (1.0 - np.cos(theta))).astype(np.float32)
        lut_fwd[:, 0] = np.cos(theta).astype(np.float32)
        lut_fwd[:, 2] = np.sin(theta).astype(np.float32)
        lut_pos[-1] = lut_pos[0]
        lut_fwd[-1] = lut_fwd[0]
        sec_offset = np.linspace(0.0, lap_len, max(1, n_sections), endpoint=False, dtype=np.float32)
        return cls(
            lut_pos=torch.as_tensor(lut_pos, device=dev, dtype=torch.float32),
            lut_fwd=torch.as_tensor(lut_fwd, device=dev, dtype=torch.float32),
            sec_offset=torch.as_tensor(sec_offset, device=dev, dtype=torch.float32),
            lap_length=lap_len,
        )

    @classmethod
    def from_raceline_json(
        cls,
        raceline_json: str | Path,
        *,
        base_centerline: "V22CenterlineTable | None" = None,
        device: torch.device | str | None = None,
    ) -> "V22CenterlineTable":
        """Load a pure-geometry Scheme-A minimum-curvature raceline (from ``build_min_curv_raceline.py``).

        Produces a drop-in ``V22CenterlineTable`` so ``V22ObsAssembler`` navigates toward ``p_opt(s)``
        across all 12 lookahead waypoints ``[8..245m]`` with ZERO lateral deviation penalty and
        ZERO changes to GPU/CPU observation kernels.
        """
        p = _assert_scheme_a_raceline_path(raceline_json, flag_name="--raceline-json")
        if not p.is_file():
            raise FileNotFoundError(f"Raceline file not found: {p}")
        dev = (
            torch.device(device)
            if device is not None
            else (base_centerline.device if base_centerline is not None else torch.device("cpu"))
        )

        geom_opt_offset_left: np.ndarray | None = None
        opt_offset_left: np.ndarray | None = None
        opt_pos_3d: np.ndarray | None = None
        opt_xz_2d: np.ndarray | None = None
        center_xz_2d: np.ndarray | None = None
        lap_len_hint = 0.0

        def _extract_npz_fields(data_obj: Any) -> None:
            nonlocal geom_opt_offset_left, opt_offset_left, opt_pos_3d, opt_xz_2d, center_xz_2d, lap_len_hint
            if "geom_opt_offset_left_m" in data_obj:
                geom_opt_offset_left = np.asarray(data_obj["geom_opt_offset_left_m"], dtype=np.float64).reshape(-1)
            elif "geom_opt_lat_m" in data_obj:
                geom_opt_offset_left = -np.asarray(data_obj["geom_opt_lat_m"], dtype=np.float64).reshape(-1)
            if "opt_offset_left_m" in data_obj:
                opt_offset_left = np.asarray(data_obj["opt_offset_left_m"], dtype=np.float64).reshape(-1)
            elif "opt_lat_m" in data_obj:
                opt_offset_left = -np.asarray(data_obj["opt_lat_m"], dtype=np.float64).reshape(-1)
            if "opt_pos" in data_obj:
                opt_pos_3d = np.asarray(data_obj["opt_pos"], dtype=np.float64)
            if "opt_xz" in data_obj:
                opt_xz_2d = np.asarray(data_obj["opt_xz"], dtype=np.float64)
            if "center_xz" in data_obj:
                center_xz_2d = np.asarray(data_obj["center_xz"], dtype=np.float64)
            if lap_len_hint <= 1.0 and "route_lap_len_m" in data_obj:
                lap_len_hint = float(np.asarray(data_obj["route_lap_len_m"]).reshape(-1)[0])

        if p.suffix.lower() == ".npz":
            with np.load(p) as data:
                _extract_npz_fields(data)
        else:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError(f"Invalid raceline JSON object: {p}")
            if doc.get("scheme_a_verified") is False or doc.get("pure_geometry_only") is False:
                raise ValueError(f"STRICT Scheme A violation: raceline JSON not pure geometry: {p}")
            if "route_lap_len_m" in doc:
                lap_len_hint = float(doc["route_lap_len_m"])
            elif "lap_length" in doc:
                lap_len_hint = float(doc["lap_length"])

            if "geom_opt_offset_left_m" in doc and isinstance(doc["geom_opt_offset_left_m"], list):
                geom_opt_offset_left = np.asarray(doc["geom_opt_offset_left_m"], dtype=np.float64).reshape(-1)
            elif "geom_opt_lat_m" in doc and isinstance(doc["geom_opt_lat_m"], list):
                geom_opt_offset_left = -np.asarray(doc["geom_opt_lat_m"], dtype=np.float64).reshape(-1)
            if "opt_offset_left_m" in doc and isinstance(doc["opt_offset_left_m"], list):
                opt_offset_left = np.asarray(doc["opt_offset_left_m"], dtype=np.float64).reshape(-1)
            elif "opt_lat_m" in doc and isinstance(doc["opt_lat_m"], list):
                opt_offset_left = -np.asarray(doc["opt_lat_m"], dtype=np.float64).reshape(-1)
            if "opt_pos" in doc and isinstance(doc["opt_pos"], list):
                opt_pos_3d = np.asarray(doc["opt_pos"], dtype=np.float64)
            if "opt_xz" in doc and isinstance(doc["opt_xz"], list):
                opt_xz_2d = np.asarray(doc["opt_xz"], dtype=np.float64)
            if "center_xz" in doc and isinstance(doc["center_xz"], list):
                center_xz_2d = np.asarray(doc["center_xz"], dtype=np.float64)

            if geom_opt_offset_left is None and opt_offset_left is None and opt_pos_3d is None and opt_xz_2d is None:
                npz_raw = doc.get("npz_path")
                if not isinstance(npz_raw, str) or not npz_raw.strip():
                    raise ValueError(f"Raceline JSON missing inline geometry and 'npz_path': {p}")
                npz_raw_str = npz_raw.strip()
                cand_npzs: list[Path] = []
                raw_p = Path(npz_raw_str)
                if raw_p.is_absolute():
                    cand_npzs.append(raw_p)
                else:
                    cand_npzs.append(p.parent / raw_p)
                # Cross-platform fallback (e.g. Windows-authored JSON copied alongside .npz onto Colab Linux)
                base_name = Path(npz_raw_str.replace("\\", "/")).name
                if base_name:
                    sib_p = p.parent / base_name
                    if sib_p not in cand_npzs:
                        cand_npzs.append(sib_p)
                stem_p = p.with_suffix(".npz")
                if stem_p not in cand_npzs:
                    cand_npzs.append(stem_p)
                npz_p: Path | None = None
                for cp in cand_npzs:
                    if cp.is_file():
                        npz_p = cp
                        break
                if npz_p is None:
                    raise FileNotFoundError(
                        f"Raceline NPZ referenced by {p} not found (tried {[str(x) for x in cand_npzs]})"
                    )
                npz_p = _assert_scheme_a_raceline_path(npz_p, flag_name="--raceline-json npz_path")
                with np.load(npz_p) as data:
                    _extract_npz_fields(data)

        def _interp_periodic_1d(vals: np.ndarray, n_out: int) -> np.ndarray:
            n_in = int(vals.shape[0])
            if n_in < 2:
                return np.full((n_out + 1,), float(vals[0]) if n_in == 1 else 0.0, dtype=np.float64)
            src_u = np.linspace(0.0, 1.0, n_in + 1, dtype=np.float64)
            src_v = np.append(vals, vals[0])
            dst_u = np.linspace(0.0, 1.0, n_out + 1, dtype=np.float64)
            out = np.interp(dst_u, src_u, src_v)
            out[-1] = out[0]
            return out

        def _compute_closed_fwd(pos_xyz: np.ndarray) -> np.ndarray:
            n_b = int(pos_xyz.shape[0]) - 1
            ring = pos_xyz[:n_b]
            nxt = np.roll(ring, -1, axis=0)
            prv = np.roll(ring, 1, axis=0)
            diff = nxt - prv
            fh = np.hypot(diff[:, 0], diff[:, 2])
            safe_fh = np.where(fh > 1e-6, fh, 1.0)
            fwd = np.zeros((n_b + 1, 3), dtype=np.float64)
            fwd[:n_b, 0] = np.where(fh > 1e-6, diff[:, 0] / safe_fh, 0.0)
            fwd[:n_b, 2] = np.where(fh > 1e-6, diff[:, 2] / safe_fh, 1.0)
            fwd[-1] = fwd[0]
            return fwd

        # Priority 1 (exact spatial projection — zero geom_s vs route_s longitudinal phase shift!):
        # When `base_centerline` + `center_xz` + (`opt_pos` or `opt_xz`) are present, project each
        # `base_pos[j, [0, 2]]` directly onto `center_xz` and interpolate the true `opt_xz`/`opt_pos`.
        if (
            base_centerline is not None
            and center_xz_2d is not None
            and center_xz_2d.ndim == 2
            and center_xz_2d.shape[1] >= 2
            and center_xz_2d.shape[0] >= 4
        ):
            m_ref = int(center_xz_2d.shape[0])
            opt_target: np.ndarray | None = None
            has_opt_y = False
            if opt_pos_3d is not None and opt_pos_3d.ndim == 2 and opt_pos_3d.shape[0] == m_ref and opt_pos_3d.shape[1] >= 3:
                opt_target = opt_pos_3d[:, :3]
                has_opt_y = True
            elif opt_xz_2d is not None and opt_xz_2d.ndim == 2 and opt_xz_2d.shape[0] == m_ref and opt_xz_2d.shape[1] >= 2:
                opt_target = opt_xz_2d[:, :2]
                has_opt_y = False
            if opt_target is not None:
                base_pos = base_centerline._lut_pos_np
                n_bins = int(base_centerline.n_bins)
                mapped = _project_polyline_xz(
                    base_pos[:n_bins, [0, 2]],
                    center_xz_2d[:, :2],
                    opt_target,
                    base_centerline._lut_fwd_np[:n_bins, [0, 2]],
                )
                lut_pos = base_pos.copy()
                if has_opt_y:
                    lut_pos[:n_bins, 0] = mapped[:, 0]
                    lut_pos[:n_bins, 1] = mapped[:, 1]
                    lut_pos[:n_bins, 2] = mapped[:, 2]
                else:
                    lut_pos[:n_bins, 0] = mapped[:, 0]
                    lut_pos[:n_bins, 2] = mapped[:, 1]
                lut_pos[-1] = lut_pos[0]
                lut_fwd = _compute_closed_fwd(lut_pos)
                return cls(
                    lut_pos=torch.as_tensor(lut_pos.astype(np.float32), device=dev, dtype=torch.float32),
                    lut_fwd=torch.as_tensor(lut_fwd.astype(np.float32), device=dev, dtype=torch.float32),
                    sec_offset=base_centerline.sec_offset.detach().to(device=dev, dtype=torch.float32).clone(),
                    lap_length=float(base_centerline.lap_length),
                )

        # Priority 2: prefer geometric-arclength offset `geom_opt_offset_left_m` over route-sampled `opt_offset_left_m`
        eff_offset_left = (
            geom_opt_offset_left
            if (geom_opt_offset_left is not None and geom_opt_offset_left.size >= 2)
            else opt_offset_left
        )
        if base_centerline is not None and eff_offset_left is not None and eff_offset_left.size >= 2:
            base_pos = base_centerline.lut_pos.detach().cpu().numpy().astype(np.float64)
            base_fwd = base_centerline.lut_fwd.detach().cpu().numpy().astype(np.float64)
            n_bins = int(base_centerline.n_bins)
            off_res = _interp_periodic_1d(eff_offset_left, n_bins)
            # Match build_min_curv_raceline.py convention: +offset_left along horizontal normal (+fz, 0, -fx)
            fh = np.hypot(base_fwd[:, 0], base_fwd[:, 2])
            safe_fh = np.where(fh > 1e-6, fh, 1.0)
            fx = np.where(fh > 1e-6, base_fwd[:, 0] / safe_fh, 0.0)
            fz = np.where(fh > 1e-6, base_fwd[:, 2] / safe_fh, 1.0)
            lut_pos = base_pos.copy()
            lut_pos[:, 0] = base_pos[:, 0] + off_res * fz
            lut_pos[:, 2] = base_pos[:, 2] + off_res * (-fx)
            lut_pos[-1] = lut_pos[0]
            lut_fwd = _compute_closed_fwd(lut_pos)
            return cls(
                lut_pos=torch.as_tensor(lut_pos.astype(np.float32), device=dev, dtype=torch.float32),
                lut_fwd=torch.as_tensor(lut_fwd.astype(np.float32), device=dev, dtype=torch.float32),
                sec_offset=base_centerline.sec_offset.detach().to(device=dev, dtype=torch.float32).clone(),
                lap_length=float(base_centerline.lap_length),
            )

        if opt_pos_3d is not None and opt_pos_3d.ndim == 2 and opt_pos_3d.shape[1] >= 3 and opt_pos_3d.shape[0] >= 4:
            raw_xyz = opt_pos_3d[:, :3]
        elif opt_xz_2d is not None and opt_xz_2d.ndim == 2 and opt_xz_2d.shape[1] >= 2 and opt_xz_2d.shape[0] >= 4:
            raw_xyz = np.zeros((opt_xz_2d.shape[0], 3), dtype=np.float64)
            raw_xyz[:, 0] = opt_xz_2d[:, 0]
            raw_xyz[:, 2] = opt_xz_2d[:, 1]
        else:
            raise ValueError(f"Raceline file {p} has neither usable opt_offset_left_m (with base_centerline) nor opt_pos/opt_xz")

        if base_centerline is not None:
            n_bins = int(base_centerline.n_bins)
            lap_len = float(base_centerline.lap_length)
            base_y = base_centerline.lut_pos.detach().cpu().numpy().astype(np.float64)[:, 1]
            sec_off = base_centerline.sec_offset.detach().to(device=dev, dtype=torch.float32).clone()
        else:
            ring_closed = np.vstack([raw_xyz, raw_xyz[0:1]])
            seg_ds = np.linalg.norm(np.diff(ring_closed, axis=0), axis=1)
            lap_len = max(1.0, lap_len_hint if lap_len_hint > 1.0 else float(seg_ds.sum()))
            n_bins = max(32, int(math.ceil(lap_len)))
            base_y = None
            sec_off = torch.as_tensor(
                np.linspace(0.0, lap_len, 8, endpoint=False, dtype=np.float32),
                device=dev,
                dtype=torch.float32,
            )

        lut_pos = np.zeros((n_bins + 1, 3), dtype=np.float64)
        for c in range(3):
            lut_pos[:, c] = _interp_periodic_1d(raw_xyz[:, c], n_bins)
        if base_y is not None and opt_pos_3d is None:
            lut_pos[:, 1] = base_y
        lut_pos[-1] = lut_pos[0]
        lut_fwd = _compute_closed_fwd(lut_pos)
        return cls(
            lut_pos=torch.as_tensor(lut_pos.astype(np.float32), device=dev, dtype=torch.float32),
            lut_fwd=torch.as_tensor(lut_fwd.astype(np.float32), device=dev, dtype=torch.float32),
            sec_offset=sec_off,
            lap_length=lap_len,
        )


# ---------------------------------------------------------------------------
# 2. Triton GPU Kernels (12-Ray Prep + Single-Pass 122-d Assembly)
# ---------------------------------------------------------------------------
@triton.jit
def _clamp_finite(x, lo, hi):
    ok = (x == x) & (tl.abs(x) < 1e20)
    clamped = tl.minimum(hi, tl.maximum(lo, x))
    return tl.where(ok, clamped, 0.0)


@triton.jit
def _sample_lut_pos_fwd(
    s_wrap,
    lap_len,
    n_bins_f,
    n_bins_max,
    lut_pos_ptr,
    lut_fwd_ptr,
    mask,
):
    """O(1) periodic linear interpolation on uniform centerline LUT."""
    u = (s_wrap / lap_len) * n_bins_f
    idx0 = tl.floor(u).to(tl.int32)
    idx0 = tl.minimum(tl.maximum(idx0, 0), n_bins_max)
    frac = tl.minimum(1.0, tl.maximum(0.0, u - idx0.to(tl.float32)))
    idx1 = idx0 + 1

    px0 = tl.load(lut_pos_ptr + idx0 * 3 + 0, mask=mask, other=0.0)
    py0 = tl.load(lut_pos_ptr + idx0 * 3 + 1, mask=mask, other=0.0)
    pz0 = tl.load(lut_pos_ptr + idx0 * 3 + 2, mask=mask, other=0.0)
    px1 = tl.load(lut_pos_ptr + idx1 * 3 + 0, mask=mask, other=0.0)
    py1 = tl.load(lut_pos_ptr + idx1 * 3 + 1, mask=mask, other=0.0)
    pz1 = tl.load(lut_pos_ptr + idx1 * 3 + 2, mask=mask, other=0.0)

    fx0 = tl.load(lut_fwd_ptr + idx0 * 3 + 0, mask=mask, other=0.0)
    fz0 = tl.load(lut_fwd_ptr + idx0 * 3 + 2, mask=mask, other=1.0)
    fx1 = tl.load(lut_fwd_ptr + idx1 * 3 + 0, mask=mask, other=0.0)
    fz1 = tl.load(lut_fwd_ptr + idx1 * 3 + 2, mask=mask, other=1.0)

    wx = px0 + (px1 - px0) * frac
    wy = py0 + (py1 - py0) * frac
    wz = pz0 + (pz1 - pz0) * frac
    tx = fx0 + (fx1 - fx0) * frac
    tz = fz0 + (fz1 - fz0) * frac
    th = tl.sqrt(tx * tx + tz * tz)
    safe_th = tl.where(th > 1e-6, th, 1.0)
    tx = tl.where(th > 1e-6, tx / safe_th, 0.0)
    tz = tl.where(th > 1e-6, tz / safe_th, 1.0)
    return wx, wy, wz, tx, tz


@triton.jit
def v22_prep_12_rays_kernel(
    pos_ptr, pos_lo_ptr, fwd_ptr, right_ptr,
    env_mask_ptr, HAS_MASK: tl.constexpr,
    ray_cos_ptr, ray_sin_ptr, ray_height_ptr,
    out_origin_ptr, out_dir_ptr,
    envs,
    BLOCK: tl.constexpr,
):
    """Build ``envs * 12`` ray ``(origin, unit_dir)`` pairs (7 wall @ 0.55m + 5 curb @ 0.18m) in 1 launch.

    When ``HAS_MASK`` is True, masked-out envs skip ALL HBM stores (zero NaN/0.0 writes!)
    and downstream ray/assembly kernels skip those envs via ``env_mask_ptr`` with zero D2H syncs.
    """
    pid = tl.program_id(0)
    offs = pid * BLOCK + tl.arange(0, BLOCK)
    total = envs * 12
    in_bounds = offs < total

    e = offs // 12
    r = offs - e * 12
    active = in_bounds
    if HAS_MASK:
        active = in_bounds & (tl.load(env_mask_ptr + e, mask=in_bounds, other=0) != 0)

    px = tl.load(pos_ptr + e * 3 + 0, mask=active, other=0.0) + tl.load(pos_lo_ptr + e * 3 + 0, mask=active, other=0.0)
    py = tl.load(pos_ptr + e * 3 + 1, mask=active, other=0.0) + tl.load(pos_lo_ptr + e * 3 + 1, mask=active, other=0.0)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=active, other=0.0) + tl.load(pos_lo_ptr + e * 3 + 2, mask=active, other=0.0)

    fx0 = tl.load(fwd_ptr + e * 3 + 0, mask=active, other=0.0)
    fz0 = tl.load(fwd_ptr + e * 3 + 2, mask=active, other=1.0)
    fh = tl.sqrt(fx0 * fx0 + fz0 * fz0)
    safe_fh = tl.where(fh > 1e-6, fh, 1.0)
    fx = tl.where(fh > 1e-6, fx0 / safe_fh, 0.0)
    fz = tl.where(fh > 1e-6, fz0 / safe_fh, 1.0)

    rx0 = tl.load(right_ptr + e * 3 + 0, mask=active, other=1.0)
    rz0 = tl.load(right_ptr + e * 3 + 2, mask=active, other=0.0)
    rh = tl.sqrt(rx0 * rx0 + rz0 * rz0)
    safe_rh = tl.where(rh > 1e-6, rh, 1.0)
    rx = tl.where(rh > 1e-6, rx0 / safe_rh, 1.0)
    rz = tl.where(rh > 1e-6, rz0 / safe_rh, 0.0)

    rc = tl.load(ray_cos_ptr + r, mask=active, other=1.0)
    rs = tl.load(ray_sin_ptr + r, mask=active, other=0.0)
    ry = tl.load(ray_height_ptr + r, mask=active, other=0.55)

    dx = fx * rc + rx * rs
    dz = fz * rc + rz * rs

    tl.store(out_origin_ptr + offs * 3 + 0, px, mask=active)
    tl.store(out_origin_ptr + offs * 3 + 1, py + ry, mask=active)
    tl.store(out_origin_ptr + offs * 3 + 2, pz, mask=active)
    tl.store(out_dir_ptr + offs * 3 + 0, dx, mask=active)
    tl.store(out_dir_ptr + offs * 3 + 1, 0.0, mask=active)
    tl.store(out_dir_ptr + offs * 3 + 2, dz, mask=active)


@triton.jit
def _v22_ray_sum(x, y, z, PHYSICS_VERSION: tl.constexpr):
    return (x + y) + z if PHYSICS_VERSION == 1 else (x + z) + y


@triton.jit
def query_v22_rays_fp32_triton(
    origin_ptr, dir_ptr, range_ptr, out_frac_ptr, count,
    tri_ax, tri_ay, tri_az,
    tri_abx, tri_aby, tri_abz,
    tri_acx, tri_acy, tri_acz,
    tri_min_y, tri_max_y,
    cell_min_y, cell_max_y,
    all_start, all_items,
    x0, y0, width, height, ntri,
    env_mask_ptr, HAS_MASK: tl.constexpr, PHYSICS_VERSION: tl.constexpr = 2,
):
    """Pure-FP32 2D Amanatides-Woo DDA ray kernel for V22 12-ray lidar (1 program = 1 ray).

    Eliminates all FP64 math and all ``tl.max`` block lockstep barriers from legacy
    ``query_rays_dda_kernel``. Performs pre-MT ``cell_min_y/max_y`` and ``tri_min_y/max_y``
    height culling, handles the 4m ``Math.trunc(u * 0.25)`` seam at 0 exactly, early-exits
    each ray independently once ``t_cur > best``, and skips ALL HBM reads/writes when
    ``HAS_MASK`` is True and ``env_mask[pid // 12] == 0``.
    """
    pid = tl.program_id(0)
    if pid < count:
        e = pid // 12
        active = True
        if HAS_MASK:
            active = tl.load(env_mask_ptr + e) != 0
        if active:
            r = pid - e * 12
            ox = tl.load(origin_ptr + pid * 3 + 0).to(tl.float32)
            oy = tl.load(origin_ptr + pid * 3 + 1).to(tl.float32)
            oz = tl.load(origin_ptr + pid * 3 + 2).to(tl.float32)
            dx = tl.load(dir_ptr + pid * 3 + 0).to(tl.float32)
            dy = tl.load(dir_ptr + pid * 3 + 1).to(tl.float32)
            dz = tl.load(dir_ptr + pid * 3 + 2).to(tl.float32)
            rr = tl.load(range_ptr + r).to(tl.float32)

            mx = dx * rr
            my = dy * rr
            mz = dz * rr

            finite = (
                (ox == ox) & (oy == oy) & (oz == oz)
                & (mx == mx) & (my == my) & (mz == mz)
                & (tl.abs(ox) < 1e20) & (tl.abs(oy) < 1e20) & (tl.abs(oz) < 1e20)
                & (rr > 0.0)
            )

            best = tl.full((), 1.0, tl.float32)
            if finite:
                end_x = ox + mx
                end_y = oy + my
                end_z = oz + mz
                ray_min_y = tl.minimum(oy, end_y) - 0.02
                ray_max_y = tl.maximum(oy, end_y) + 0.02

                # Grid coordinates match RayGrid/StaticTrackSurface: cx = trunc(x * 0.25), cy = trunc(-z * 0.25)
                gx = (ox * 0.25).to(tl.int32)
                gy = ((-oz) * 0.25).to(tl.int32)
                ex = (end_x * 0.25).to(tl.int32)
                ey = ((-end_z) * 0.25).to(tl.int32)

                inf_f = tl.full((), float("inf"), tl.float32)
                one_i = tl.full((), 1, tl.int32)
                zero_i = tl.zeros((), tl.int32)

                ux = ox
                mvx = mx
                uy = -oz
                mvy = -mz

                has_x = tl.abs(mvx) > 1e-8
                step_x = tl.where(has_x, tl.where(mvx > 0.0, one_i, -one_i), zero_i)
                inv_x = tl.where(has_x, 1.0 / tl.where(has_x, mvx, 1.0), 0.0)
                bx_i = tl.where(step_x > 0, tl.where(gx >= 0, gx + 1, gx), tl.where(gx <= 0, gx - 1, gx))
                t_max_x = tl.where(has_x, (bx_i.to(tl.float32) * 4.0 - ux) * inv_x, inf_f)

                has_y = tl.abs(mvy) > 1e-8
                step_y = tl.where(has_y, tl.where(mvy > 0.0, one_i, -one_i), zero_i)
                inv_y = tl.where(has_y, 1.0 / tl.where(has_y, mvy, 1.0), 0.0)
                by_i = tl.where(step_y > 0, tl.where(gy >= 0, gy + 1, gy), tl.where(gy <= 0, gy - 1, gy))
                t_max_y = tl.where(has_y, (by_i.to(tl.float32) * 4.0 - uy) * inv_y, inf_f)

                max_steps = tl.abs(ex - gx) + tl.abs(ey - gy) + 2
                steps = tl.zeros((), tl.int32)
                t_cur = tl.zeros((), tl.float32)

                while (steps < max_steps) & (t_cur <= 1.0) & (t_cur <= best):
                    lx = gx - x0
                    ly = gy - y0
                    in_grid = (lx >= 0) & (lx < width) & (ly >= 0) & (ly < height)
                    if in_grid:
                        cell = ly * width + lx
                        c_min = tl.load(cell_min_y + cell).to(tl.float32)
                        c_max = tl.load(cell_max_y + cell).to(tl.float32)
                        if (c_max >= ray_min_y) & (c_min <= ray_max_y):
                            j_start = tl.load(all_start + cell)
                            j_end = tl.load(all_start + cell + 1)
                            j = j_start
                            while j < j_end:
                                idx = tl.load(all_items + j)
                                if (idx >= 0) & (idx < ntri):
                                    tmin = tl.load(tri_min_y + idx).to(tl.float32)
                                    tmax = tl.load(tri_max_y + idx).to(tl.float32)
                                    if (tmax >= ray_min_y) & (tmin <= ray_max_y):
                                        ax = tl.load(tri_ax + idx).to(tl.float32)
                                        ay = tl.load(tri_ay + idx).to(tl.float32)
                                        az = tl.load(tri_az + idx).to(tl.float32)
                                        abx = tl.load(tri_abx + idx).to(tl.float32)
                                        aby = tl.load(tri_aby + idx).to(tl.float32)
                                        abz = tl.load(tri_abz + idx).to(tl.float32)
                                        acx = tl.load(tri_acx + idx).to(tl.float32)
                                        acy = tl.load(tri_acy + idx).to(tl.float32)
                                        acz = tl.load(tri_acz + idx).to(tl.float32)

                                        px = my * acz - mz * acy
                                        py = mz * acx - mx * acz
                                        pz = mx * acy - my * acx
                                        det = _v22_ray_sum(abx * px, aby * py, abz * pz, PHYSICS_VERSION)
                                        positive = det >= 1e-4 if PHYSICS_VERSION == 1 else det > 1e-4
                                        if (det <= -1e-4) | positive:
                                            inv = 1.0 / det
                                            sx = ox - ax
                                            sy = oy - ay
                                            sz = oz - az
                                            u = _v22_ray_sum(sx * px, sy * py, sz * pz, PHYSICS_VERSION) * inv
                                            if (u >= 0.0) & (u <= 1.0):
                                                cx2 = sy * abz - sz * aby
                                                cy2 = sz * abx - sx * abz
                                                cz2 = sx * aby - sy * abx
                                                v = _v22_ray_sum(mx * cx2, my * cy2, mz * cz2, PHYSICS_VERSION) * inv
                                                if (v >= 0.0) & (u + v <= 1.0):
                                                    frac = _v22_ray_sum(acx * cx2, acy * cy2, acz * cz2, PHYSICS_VERSION) * inv
                                                    if (frac >= 0.0) & (frac < best):
                                                        best = frac
                                j += 1

                    if t_max_x < t_max_y:
                        t_cur = t_max_x
                        gx = gx + step_x
                        nbx = tl.where(step_x > 0, tl.where(gx >= 0, gx + 1, gx), tl.where(gx <= 0, gx - 1, gx))
                        t_max_x = tl.where(has_x, (nbx.to(tl.float32) * 4.0 - ux) * inv_x, inf_f)
                    else:
                        t_cur = t_max_y
                        gy = gy + step_y
                        nby = tl.where(step_y > 0, tl.where(gy >= 0, gy + 1, gy), tl.where(gy <= 0, gy - 1, gy))
                        t_max_y = tl.where(has_y, (nby.to(tl.float32) * 4.0 - uy) * inv_y, inf_f)
                    steps += 1

            tl.store(out_frac_ptr + pid, best)


@triton.jit
def v22_assemble_obs_122_kernel(
    pos_ptr, pos_lo_ptr, vel_ptr, ang_ptr, right_ptr, fwd_ptr,
    hit_ptr, grounded_ptr,
    n_pack_ptr, f_pack_ptr, stride_env,
    drift_time_ptr, drift_dir_ptr, nitro_ptr,
    speed_slots_ptr, slot_dis_ptr,
    wall_flag_ptr, official_ptr, now_ms_ptr, start_at_ptr, charger_exp_ptr,
    route_sec_ptr, route_lap_ptr, route_local_ptr, route_dist_ptr,
    held_3_ptr, prev_act_6_ptr, airborne_ticks_ptr, prev_slip_ptr,
    ray_frac_ptr,
    lut_pos_ptr, lut_fwd_ptr, sec_offset_ptr, lookahead_ptr,
    env_mask_ptr, HAS_MASK: tl.constexpr,
    out_obs_ptr,
    drift_max_gauge, inst_gauge_len, inst_min_usable, charger_dur,
    lap_len, total_race_len, n_bins_f, n_bins_max, n_sections,
    SLOTS: tl.constexpr, ITEM_MODE: tl.constexpr, TEAM_BOOSTER: tl.constexpr,
    envs,
    BLOCK: tl.constexpr,
):
    """Assemble the complete locked 122-d V22 observation vector in 1 single Triton launch."""
    pid = tl.program_id(0)
    e = pid * BLOCK + tl.arange(0, BLOCK)
    in_bounds = e < envs
    m = in_bounds
    if HAS_MASK:
        m = in_bounds & (tl.load(env_mask_ptr + e, mask=in_bounds, other=0) != 0)
    base = e * 122

    # Position & basis
    px = tl.load(pos_ptr + e * 3 + 0, mask=m, other=0.0) + tl.load(pos_lo_ptr + e * 3 + 0, mask=m, other=0.0)
    py = tl.load(pos_ptr + e * 3 + 1, mask=m, other=0.0) + tl.load(pos_lo_ptr + e * 3 + 1, mask=m, other=0.0)
    pz = tl.load(pos_ptr + e * 3 + 2, mask=m, other=0.0) + tl.load(pos_lo_ptr + e * 3 + 2, mask=m, other=0.0)
    vy = tl.load(vel_ptr + e * 3 + 1, mask=m, other=0.0)
    ax = tl.load(ang_ptr + e * 3 + 0, mask=m, other=0.0)
    ay = tl.load(ang_ptr + e * 3 + 1, mask=m, other=0.0)
    az = tl.load(ang_ptr + e * 3 + 2, mask=m, other=0.0)

    fx0 = tl.load(fwd_ptr + e * 3 + 0, mask=m, other=0.0)
    fy0 = tl.load(fwd_ptr + e * 3 + 1, mask=m, other=0.0)
    fz0 = tl.load(fwd_ptr + e * 3 + 2, mask=m, other=1.0)
    fh = tl.sqrt(fx0 * fx0 + fz0 * fz0)
    safe_fh = tl.where(fh > 1e-6, fh, 1.0)
    fx = tl.where(fh > 1e-6, fx0 / safe_fh, 0.0)
    fz = tl.where(fh > 1e-6, fz0 / safe_fh, 1.0)

    rx0 = tl.load(right_ptr + e * 3 + 0, mask=m, other=1.0)
    ry0 = tl.load(right_ptr + e * 3 + 1, mask=m, other=0.0)
    rz0 = tl.load(right_ptr + e * 3 + 2, mask=m, other=0.0)
    rh = tl.sqrt(rx0 * rx0 + rz0 * rz0)
    safe_rh = tl.where(rh > 1e-6, rh, 1.0)
    rx = tl.where(rh > 1e-6, rx0 / safe_rh, 1.0)
    rz = tl.where(rh > 1e-6, rz0 / safe_rh, 0.0)

    # Physics & economy scalars
    fwd_spd = tl.load(n_pack_ptr + 52 * stride_env + e, mask=m, other=0.0)
    lat_spd = tl.load(n_pack_ptr + 53 * stride_env + e, mask=m, other=0.0)
    spd_kmh = tl.load(n_pack_ptr + 57 * stride_env + e, mask=m, other=0.0)
    steer_ang = tl.load(n_pack_ptr + 24 * stride_env + e, mask=m, other=0.0)
    grounded = tl.load(grounded_ptr + e, mask=m, other=0.0)
    wall_flag = tl.load(wall_flag_ptr + e, mask=m, other=0).to(tl.float32)

    slip = libdevice.atan2(lat_spd.to(tl.float64), (tl.abs(fwd_spd) + 1e-4).to(tl.float64)).to(tl.float32)
    prev_slip = tl.load(prev_slip_ptr + e, mask=m, other=0.0)
    slip_rate = _clamp_finite((slip - prev_slip) * 10.0, -3.0, 3.0)

    # [0:13] T0 Kinematics core (13)
    tl.store(out_obs_ptr + base + 0, _clamp_finite(fwd_spd / 60.0, -3.0, 3.0), mask=m)
    tl.store(out_obs_ptr + base + 1, _clamp_finite(lat_spd / 20.0, -3.0, 3.0), mask=m)
    tl.store(out_obs_ptr + base + 2, _clamp_finite(vy / 20.0, -3.0, 3.0), mask=m)
    tl.store(out_obs_ptr + base + 3, _clamp_finite(spd_kmh / 300.0, 0.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 4, _clamp_finite(ax / 3.0, -2.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 5, _clamp_finite(ay / 3.0, -2.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 6, _clamp_finite(az / 3.0, -2.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 7, tl.where(grounded > 0.5, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 8, tl.where(wall_flag != 0.0, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 9, _clamp_finite(fy0 * 2.0, -2.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 10, _clamp_finite(ry0 * 2.0, -2.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 11, _clamp_finite(slip, -1.5, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 12, _clamp_finite(steer_ang * 5.0, -2.0, 2.0), mask=m)

    # [13:33] T1 Boost & Drift Economy core (20)
    act_dr = tl.load(f_pack_ptr + 0 * stride_env + e, mask=m, other=0.0) != 0.0
    one_dr = tl.load(f_pack_ptr + 2 * stride_env + e, mask=m, other=0.0) != 0.0
    dr_dec = tl.load(n_pack_ptr + 30 * stride_env + e, mask=m, other=0.0)
    drifting = act_dr | (dr_dec > 0.0) | one_dr
    dr_dir = tl.load(drift_dir_ptr + e, mask=m, other=0).to(tl.float32)
    dr_time = tl.load(drift_time_ptr + e, mask=m, other=0.0).to(tl.float32)

    ps_i = tl.load(n_pack_ptr + 35 * stride_env + e, mask=m, other=0.0).to(tl.int32)
    state_rem = tl.load(n_pack_ptr + 36 * stride_env + e, mask=m, other=0.0)
    boost_rem_s = tl.where((ps_i >= 1) & (ps_i <= 11), state_rem * 1e-3, 0.0)
    anim_slot = tl.load(n_pack_ptr + 50 * stride_env + e, mask=m, other=0.0).to(tl.int32)
    transformed = (anim_slot == 2) | (anim_slot == 4) | (anim_slot == 5) | (anim_slot == 6)

    nitro = tl.load(nitro_ptr + e, mask=m, other=0).to(tl.float32)
    s0 = tl.load(speed_slots_ptr + e * SLOTS + 0, mask=m, other=-1)
    d0 = tl.load(slot_dis_ptr + e * SLOTS + 0, mask=m, other=0) != 0
    if ITEM_MODE:
        slot0_ready = d0 & (~d0)
    elif TEAM_BOOSTER:
        slot0_ready = (~d0) & ((s0 == _BOOSTER_SLOT_TL) | (s0 == _TEAM_BOOSTER_SLOT_TL))
    else:
        slot0_ready = (~d0) & (s0 == _BOOSTER_SLOT_TL)

    gcap = drift_max_gauge
    comm = tl.load(n_pack_ptr + 3 * stride_env + e, mask=m, other=0.0)
    pend = tl.load(n_pack_ptr + 2 * stride_env + e, mask=m, other=0.0)
    inst_g = tl.load(n_pack_ptr + 7 * stride_env + e, mask=m, other=0.0)
    inst_act = tl.load(f_pack_ptr + 6 * stride_env + e, mask=m, other=0.0) != 0.0
    ex_ready = (~inst_act) & (inst_gauge_len > 0.0) & (inst_g >= inst_min_usable)
    ex_charge = tl.where(inst_gauge_len > 0.0, inst_g / inst_gauge_len, 0.0)

    chg_en = tl.load(f_pack_ptr + 16 * stride_env + e, mask=m, other=0.0) != 0.0
    chg_act = chg_en & (tl.load(f_pack_ptr + 17 * stride_env + e, mask=m, other=0.0) != 0.0)
    now_ms = tl.load(now_ms_ptr + e, mask=m, other=0.0)
    start_at = tl.load(start_at_ptr + e, mask=m, other=0.0)
    chg_exp = tl.load(charger_exp_ptr + e, mask=m, other=0.0)
    now_u32_f = (now_ms.to(tl.int64) & 0xFFFFFFFF).to(tl.float64)
    chg_rem = tl.where(chg_act, tl.minimum(1.0, tl.maximum(0.0, (chg_exp - now_u32_f) / charger_dur)), 0.0).to(tl.float32)

    tl.store(out_obs_ptr + base + 13, tl.where(drifting, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 14, _clamp_finite(dr_dir, -1.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 15, _clamp_finite(dr_time / 2.0, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 16, _clamp_finite(dr_dec, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 17, tl.where(ps_i == 1, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 18, tl.where(ps_i == 2, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 19, tl.where((ps_i == 3) | (ps_i == 4), 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 20, tl.where(ps_i == 10, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 21, tl.where(transformed, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 22, _clamp_finite(boost_rem_s / 3.0, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 23, _clamp_finite(nitro / 2.0, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 24, tl.where(slot0_ready, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 25, tl.where(d0, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 26, _clamp_finite((comm + pend) / gcap, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 27, _clamp_finite(comm / gcap, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 28, _clamp_finite(pend / gcap, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 29, _clamp_finite(ex_charge, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 30, tl.where(ex_ready, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 31, tl.where(chg_act, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 32, _clamp_finite(chg_rem, 0.0, 1.0), mask=m)

    # [33:38] T3 Previous Action (5): [held_L, held_R, held_Drift, prev_Nitro, prev_Exceed]
    tl.store(out_obs_ptr + base + 33, tl.load(held_3_ptr + e * 3 + 0, mask=m, other=0).to(tl.float32), mask=m)
    tl.store(out_obs_ptr + base + 34, tl.load(held_3_ptr + e * 3 + 1, mask=m, other=0).to(tl.float32), mask=m)
    tl.store(out_obs_ptr + base + 35, tl.load(held_3_ptr + e * 3 + 2, mask=m, other=0).to(tl.float32), mask=m)
    tl.store(out_obs_ptr + base + 36, tl.load(prev_act_6_ptr + e * 6 + 3, mask=m, other=0.0), mask=m)
    tl.store(out_obs_ptr + base + 37, tl.load(prev_act_6_ptr + e * 6 + 4, mask=m, other=0.0), mask=m)

    # Centerline current arclength `s_cur` in [0, lap_len)
    r_sec = tl.load(route_sec_ptr + e, mask=m, other=0)
    r_lap = tl.load(route_lap_ptr + e, mask=m, other=0).to(tl.float32)
    r_loc = tl.load(route_local_ptr + e, mask=m, other=0.0)
    r_dist = tl.load(route_dist_ptr + e, mask=m, other=0.0)
    r_sec_cl = tl.minimum(tl.maximum(r_sec, 0), n_sections - 1)
    s_off = tl.load(sec_offset_ptr + r_sec_cl, mask=m, other=-1.0)
    s_raw = tl.where(s_off >= 0.0, s_off + r_loc, r_dist)
    s_cur = s_raw - tl.floor(s_raw / lap_len) * lap_len
    s_cur = tl.minimum(tl.maximum(s_cur, 0.0), lap_len - 1e-4)

    # Current centerline point & tangent for [38:43]
    cx0, cy0, cz0, ctx0, ctz0 = _sample_lut_pos_fwd(s_cur, lap_len, n_bins_f, n_bins_max, lut_pos_ptr, lut_fwd_ptr, m)
    lat_off = (px - cx0) * (-ctz0) + (pz - cz0) * ctx0
    hdg_cos = fx * ctx0 + fz * ctz0
    hdg_sin = rx * ctx0 + rz * ctz0
    lap_prog = s_cur / lap_len
    tot_prog = r_dist / total_race_len

    # [38:43] T0 Route Kinematics (5)
    tl.store(out_obs_ptr + base + 38, _clamp_finite(lat_off / 20.0, -3.0, 3.0), mask=m)
    tl.store(out_obs_ptr + base + 39, _clamp_finite(hdg_sin, -1.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 40, _clamp_finite(hdg_cos, -1.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 41, _clamp_finite(lap_prog, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 42, _clamp_finite(tot_prog, 0.0, 1.5), mask=m)

    # [43:79] Near 9 Lookahead Waypoints & [94:106] Far 3 Lookahead Waypoints (12 x 4 = 48)
    wp0_hsin = tl.zeros_like(px)
    wp2_hsin = tl.zeros_like(px)
    for wi in tl.static_range(12):
        d_ahead = tl.load(lookahead_ptr + wi)
        sq = s_cur + d_ahead
        sq = sq - tl.floor(sq / lap_len) * lap_len
        wx, wy, wz, wtx, wtz = _sample_lut_pos_fwd(sq, lap_len, n_bins_f, n_bins_max, lut_pos_ptr, lut_fwd_ptr, m)
        ddx = wx - px
        ddy = wy - py
        ddz = wz - pz
        loc_x = _clamp_finite((ddx * rx + ddz * rz) / 100.0, -4.0, 4.0)
        loc_z = _clamp_finite((ddx * fx + ddz * fz) / 100.0, -4.0, 4.0)
        w_hsin = _clamp_finite(rx * wtx + rz * wtz, -1.0, 1.0)
        elev_y = _clamp_finite(ddy / 30.0, -2.0, 2.0)
        if wi == 0:
            wp0_hsin = w_hsin
        if wi == 2:
            wp2_hsin = w_hsin
        w_off = (base + 43 + wi * 4) if wi < 9 else (base + 94 + (wi - 9) * 4)
        tl.store(out_obs_ptr + w_off + 0, loc_x, mask=m)
        tl.store(out_obs_ptr + w_off + 1, loc_z, mask=m)
        tl.store(out_obs_ptr + w_off + 2, w_hsin, mask=m)
        tl.store(out_obs_ptr + w_off + 3, elev_y, mask=m)

    # [79:86] Wall Lidar 7 rays & [110:115] Curb Lidar 5 rays
    min_wall = tl.full((BLOCK,), 1.0, tl.float32)
    for ri in tl.static_range(7):
        rf = tl.load(ray_frac_ptr + e * 12 + ri, mask=m, other=1.0)
        rf_ok = (rf == rf) & (rf >= 0.0) & (rf <= 1.0)
        rv = tl.where(rf_ok, rf, 1.0)
        min_wall = tl.minimum(min_wall, rv)
        tl.store(out_obs_ptr + base + 79 + ri, rv, mask=m)
    for ci in tl.static_range(5):
        cf = tl.load(ray_frac_ptr + e * 12 + 7 + ci, mask=m, other=1.0)
        cf_ok = (cf == cf) & (cf >= 0.0) & (cf <= 1.0)
        cv = tl.where(cf_ok, cf, 1.0)
        tl.store(out_obs_ptr + base + 110 + ci, cv, mask=m)

    # [86:94] T1 Extended Boost & Drift Mechanics (8)
    b44 = tl.load(n_pack_ptr + 33 * stride_env + e, mask=m, other=0.0)
    b50 = tl.load(n_pack_ptr + 34 * stride_env + e, mask=m, other=0.0)
    dual_mode = tl.load(n_pack_ptr + 37 * stride_env + e, mask=m, other=0.0)
    dual_st = tl.load(n_pack_ptr + 38 * stride_env + e, mask=m, other=0.0)
    dual_rem = tl.load(n_pack_ptr + 84 * stride_env + e, mask=m, other=0.0)
    dr_elap = tl.load(n_pack_ptr + 1 * stride_env + e, mask=m, other=0.0)
    tl.store(out_obs_ptr + base + 86, _clamp_finite(b44, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 87, _clamp_finite(b50, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 88, tl.where(b50 > 0.0, 1.0, 0.0), mask=m)
    tl.store(out_obs_ptr + base + 89, _clamp_finite(dual_mode / 4.0, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 90, _clamp_finite(dual_st / 10.0, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 91, _clamp_finite(dual_rem / 1000.0, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 92, _clamp_finite(dr_elap, 0.0, 1.5), mask=m)
    tl.store(out_obs_ptr + base + 93, tl.where(inst_act, 1.0, 0.0), mask=m)

    # [106:110] T0 4-Wheel Independent Contact (4)
    w0 = tl.where(tl.load(hit_ptr + e * 4 + 0, mask=m, other=0.0) > 0.5, 1.0, 0.0)
    w1 = tl.where(tl.load(hit_ptr + e * 4 + 1, mask=m, other=0.0) > 0.5, 1.0, 0.0)
    w2 = tl.where(tl.load(hit_ptr + e * 4 + 2, mask=m, other=0.0) > 0.5, 1.0, 0.0)
    w3 = tl.where(tl.load(hit_ptr + e * 4 + 3, mask=m, other=0.0) > 0.5, 1.0, 0.0)
    tl.store(out_obs_ptr + base + 106, w0, mask=m)
    tl.store(out_obs_ptr + base + 107, w1, mask=m)
    tl.store(out_obs_ptr + base + 108, w2, mask=m)
    tl.store(out_obs_ptr + base + 109, w3, mask=m)

    # [115:122] T1 Extended Boost/Airborne/Geometry Context (7)
    all4 = tl.where((w0 > 0.5) & (w1 > 0.5) & (w2 > 0.5) & (w3 > 0.5), 1.0, 0.0)
    prev_sb = tl.load(prev_act_6_ptr + e * 6 + 5, mask=m, other=0.0)
    air_ticks = tl.load(airborne_ticks_ptr + e, mask=m, other=0).to(tl.float32)
    off_b = tl.load(official_ptr + e, mask=m, other=0) != 0
    sb_win = tl.where(off_b & ((now_ms - start_at) < 100.0), 1.0, 0.0)
    near_curv = _clamp_finite(wp2_hsin - wp0_hsin, -2.0, 2.0)

    tl.store(out_obs_ptr + base + 115, prev_sb, mask=m)
    tl.store(out_obs_ptr + base + 116, all4, mask=m)
    tl.store(out_obs_ptr + base + 117, _clamp_finite(air_ticks / 64.0, 0.0, 2.0), mask=m)
    tl.store(out_obs_ptr + base + 118, _clamp_finite(min_wall, 0.0, 1.0), mask=m)
    tl.store(out_obs_ptr + base + 119, slip_rate, mask=m)
    tl.store(out_obs_ptr + base + 120, near_curv, mask=m)
    tl.store(out_obs_ptr + base + 121, sb_win, mask=m)

    # Update slip history in-place for next decision step
    tl.store(prev_slip_ptr + e, _clamp_finite(slip, -1.5, 1.5), mask=m)


# ---------------------------------------------------------------------------
# 3. Pure-CPU / PyTorch Reference 122-d Assembler (Zero GPU / Zero Triton)
# ---------------------------------------------------------------------------
def _clamp_finite_pt(t: torch.Tensor, lo: float, hi: float) -> torch.Tensor:
    ok = torch.isfinite(t) & (t.abs() < 1e20)
    return torch.where(ok, t.clamp(lo, hi), torch.zeros_like(t))


def _sample_lut_pt(
    s_wrap: torch.Tensor,
    cl: V22CenterlineTable,
) -> tuple[torch.Tensor, torch.Tensor]:
    """O(1) periodic linear interpolation on ``V22CenterlineTable`` in pure PyTorch."""
    u = (s_wrap / cl.lap_length) * float(cl.n_bins)
    idx0 = torch.floor(u).to(torch.long).clamp(0, cl.n_bins - 1)
    frac = (u - idx0.to(torch.float32)).clamp(0.0, 1.0).unsqueeze(-1)
    idx1 = idx0 + 1
    pos = cl.lut_pos[idx0] + (cl.lut_pos[idx1] - cl.lut_pos[idx0]) * frac
    fwd = cl.lut_fwd[idx0] + (cl.lut_fwd[idx1] - cl.lut_fwd[idx0]) * frac
    fh = torch.hypot(fwd[..., 0], fwd[..., 2])
    safe_fh = torch.where(fh > 1e-6, fh, torch.ones_like(fh))
    fwd_out = torch.zeros_like(fwd)
    fwd_out[..., 0] = torch.where(fh > 1e-6, fwd[..., 0] / safe_fh, torch.zeros_like(fh))
    fwd_out[..., 2] = torch.where(fh > 1e-6, fwd[..., 2] / safe_fh, torch.ones_like(fh))
    return pos, fwd_out


def assemble_v22_obs_cpu_ref(
    vec_env: Any,
    cl: V22CenterlineTable,
    *,
    held_3: torch.Tensor,
    prev_act_6: torch.Tensor,
    airborne_ticks: torch.Tensor,
    prev_slip: torch.Tensor,
    ray_frac_12: torch.Tensor | None = None,
    env_mask: torch.Tensor | None = None,
    out: torch.Tensor | None = None,
) -> torch.Tensor:
    """Exact pure-PyTorch reference matching ``v22_assemble_obs_122_kernel`` bit-for-bit."""
    B = int(vec_env.envs)
    dev = vec_env.device
    dst = out if out is not None else torch.zeros((B, V22_OBS_DIM), device=dev, dtype=torch.float32)
    obs = torch.zeros((B, V22_OBS_DIM), device=dev, dtype=torch.float32) if env_mask is not None else dst
    obs.zero_()

    ld = vec_env.live_device
    s = ld.s
    n_pack = ld.n_pack
    f_pack = ld.f_pack

    pos = s["pos"].to(torch.float32) + getattr(vec_env, "pos_lo", torch.zeros_like(s["pos"])).to(torch.float32)
    px, py, pz = pos[:, 0], pos[:, 1], pos[:, 2]
    vy = s["vel"][:, 1].to(torch.float32)
    ang = s["ang"].to(torch.float32)

    fwd_raw = s["forward"].to(torch.float32)
    fx0, fy0, fz0 = fwd_raw[:, 0], fwd_raw[:, 1], fwd_raw[:, 2]
    fh = torch.hypot(fx0, fz0)
    safe_fh = torch.where(fh > 1e-6, fh, torch.ones_like(fh))
    fx = torch.where(fh > 1e-6, fx0 / safe_fh, torch.zeros_like(fh))
    fz = torch.where(fh > 1e-6, fz0 / safe_fh, torch.ones_like(fh))

    right_raw = s["right"].to(torch.float32)
    rx0, ry0, rz0 = right_raw[:, 0], right_raw[:, 1], right_raw[:, 2]
    rh = torch.hypot(rx0, rz0)
    safe_rh = torch.where(rh > 1e-6, rh, torch.ones_like(rh))
    rx = torch.where(rh > 1e-6, rx0 / safe_rh, torch.ones_like(rh))
    rz = torch.where(rh > 1e-6, rz0 / safe_rh, torch.zeros_like(rh))

    fwd_spd = n_pack[52, :B].to(torch.float32)
    lat_spd = n_pack[53, :B].to(torch.float32)
    spd_kmh = n_pack[57, :B].to(torch.float32)
    steer_ang = n_pack[24, :B].to(torch.float32)
    grounded = (s["grounded"][:B] > 0.5).to(torch.float32)
    wall_flag = (vec_env.wall_flag[:B] != 0).to(torch.float32)

    slip = torch.atan2(lat_spd.to(torch.float64), (fwd_spd.abs() + 1e-4).to(torch.float64)).to(torch.float32)
    slip_cl = _clamp_finite_pt(slip, -1.5, 1.5)
    slip_rate = _clamp_finite_pt((slip - prev_slip) * 10.0, -3.0, 3.0)

    # [0:13] Kinematics core
    obs[:, 0] = _clamp_finite_pt(fwd_spd / 60.0, -3.0, 3.0)
    obs[:, 1] = _clamp_finite_pt(lat_spd / 20.0, -3.0, 3.0)
    obs[:, 2] = _clamp_finite_pt(vy / 20.0, -3.0, 3.0)
    obs[:, 3] = _clamp_finite_pt(spd_kmh / 300.0, 0.0, 2.0)
    obs[:, 4] = _clamp_finite_pt(ang[:, 0] / 3.0, -2.0, 2.0)
    obs[:, 5] = _clamp_finite_pt(ang[:, 1] / 3.0, -2.0, 2.0)
    obs[:, 6] = _clamp_finite_pt(ang[:, 2] / 3.0, -2.0, 2.0)
    obs[:, 7] = grounded
    obs[:, 8] = wall_flag
    obs[:, 9] = _clamp_finite_pt(fy0 * 2.0, -2.0, 2.0)
    obs[:, 10] = _clamp_finite_pt(ry0 * 2.0, -2.0, 2.0)
    obs[:, 11] = slip_cl
    obs[:, 12] = _clamp_finite_pt(steer_ang * 5.0, -2.0, 2.0)

    # [13:33] Boost & Drift Economy core
    act_dr = f_pack[0, :B] != 0.0
    one_dr = f_pack[2, :B] != 0.0
    dr_dec = n_pack[30, :B].to(torch.float32)
    drifting = act_dr | (dr_dec > 0.0) | one_dr
    dr_dir = vec_env.drift_dir[:B].to(torch.float32)
    dr_time = vec_env.drift_time[:B].to(torch.float32)

    ps_i = n_pack[35, :B].to(torch.int32)
    state_rem = n_pack[36, :B].to(torch.float32)
    boost_rem_s = torch.where((ps_i >= 1) & (ps_i <= 11), state_rem * 1e-3, torch.zeros_like(state_rem))
    anim_slot = n_pack[50, :B].to(torch.int32)
    transformed = (anim_slot == 2) | (anim_slot == 4) | (anim_slot == 5) | (anim_slot == 6)

    nitro = vec_env.nitro[:B].to(torch.float32)
    s0 = vec_env.speed_slots[:B, 0]
    d0 = vec_env.slot_dis[:B, 0] != 0
    if bool(getattr(vec_env, "item_mode", False)):
        slot0_ready = torch.zeros_like(d0)
    elif bool(getattr(vec_env, "team_booster", False)):
        slot0_ready = (~d0) & ((s0 == BOOSTER_SLOT) | (s0 == TEAM_BOOSTER_SLOT))
    else:
        slot0_ready = (~d0) & (s0 == BOOSTER_SLOT)

    gcap = max(float(getattr(vec_env, "drift_max_gauge", 4000.0)), 1.0)
    comm = n_pack[3, :B].to(torch.float32)
    pend = n_pack[2, :B].to(torch.float32)
    inst_g = n_pack[7, :B].to(torch.float32)
    inst_act = f_pack[6, :B] != 0.0
    ig_len = float(getattr(vec_env, "inst_gauge_len", 1000.0))
    ig_min = float(getattr(vec_env, "inst_min_usable", 300.0))
    ex_ready = (~inst_act) & (ig_len > 0.0) & (inst_g >= ig_min)
    ex_charge = inst_g / max(ig_len, 1.0) if ig_len > 0.0 else torch.zeros_like(inst_g)

    chg_en = f_pack[16, :B] != 0.0
    chg_act = chg_en & (f_pack[17, :B] != 0.0)
    now_ms = vec_env.now_ms[:B].to(torch.float64)
    start_at = vec_env.start_at[:B].to(torch.float64)
    chg_exp = vec_env.charger_exp[:B].to(torch.float64)
    chg_dur = max(float(getattr(vec_env, "charger_dur", 3000.0)), 1.0)
    now_u32_f = (now_ms.to(torch.int64) & 0xFFFFFFFF).to(torch.float64)
    chg_rem = torch.where(chg_act, ((chg_exp - now_u32_f) / chg_dur).clamp(0.0, 1.0), torch.zeros_like(now_ms)).to(torch.float32)

    obs[:, 13] = drifting.to(torch.float32)
    obs[:, 14] = _clamp_finite_pt(dr_dir, -1.0, 1.0)
    obs[:, 15] = _clamp_finite_pt(dr_time / 2.0, 0.0, 1.5)
    obs[:, 16] = _clamp_finite_pt(dr_dec, 0.0, 1.5)
    obs[:, 17] = (ps_i == 1).to(torch.float32)
    obs[:, 18] = (ps_i == 2).to(torch.float32)
    obs[:, 19] = ((ps_i == 3) | (ps_i == 4)).to(torch.float32)
    obs[:, 20] = (ps_i == 10).to(torch.float32)
    obs[:, 21] = transformed.to(torch.float32)
    obs[:, 22] = _clamp_finite_pt(boost_rem_s / 3.0, 0.0, 1.5)
    obs[:, 23] = _clamp_finite_pt(nitro / 2.0, 0.0, 1.5)
    obs[:, 24] = slot0_ready.to(torch.float32)
    obs[:, 25] = d0.to(torch.float32)
    obs[:, 26] = _clamp_finite_pt((comm + pend) / gcap, 0.0, 1.5)
    obs[:, 27] = _clamp_finite_pt(comm / gcap, 0.0, 1.5)
    obs[:, 28] = _clamp_finite_pt(pend / gcap, 0.0, 1.5)
    obs[:, 29] = _clamp_finite_pt(ex_charge, 0.0, 1.5)
    obs[:, 30] = ex_ready.to(torch.float32)
    obs[:, 31] = chg_act.to(torch.float32)
    obs[:, 32] = _clamp_finite_pt(chg_rem, 0.0, 1.0)

    # [33:38] Previous Action (5)
    obs[:, 33:36] = held_3[:B, :3].to(torch.float32)
    obs[:, 36] = prev_act_6[:B, 3].to(torch.float32)
    obs[:, 37] = prev_act_6[:B, 4].to(torch.float32)

    # Centerline current arclength `s_cur`
    r_sec = vec_env.route_sec[:B].to(torch.long).clamp(0, max(0, cl.sec_offset.shape[0] - 1))
    r_loc = vec_env.route_local[:B].to(torch.float32)
    r_dist = vec_env.route_dist[:B].to(torch.float32)
    s_off = cl.sec_offset[r_sec]
    s_raw = torch.where(s_off >= 0.0, s_off + r_loc, r_dist)
    s_cur = (s_raw - torch.floor(s_raw / cl.lap_length) * cl.lap_length).clamp(0.0, cl.lap_length - 1e-4)

    c0_pos, c0_fwd = _sample_lut_pt(s_cur, cl)
    lat_off = (px - c0_pos[:, 0]) * (-c0_fwd[:, 2]) + (pz - c0_pos[:, 2]) * c0_fwd[:, 0]
    hdg_cos = fx * c0_fwd[:, 0] + fz * c0_fwd[:, 2]
    hdg_sin = rx * c0_fwd[:, 0] + rz * c0_fwd[:, 2]
    env_laps = max(1.0, float(getattr(vec_env, "env_laps", 2)))

    # [38:43] Route Kinematics (5)
    obs[:, 38] = _clamp_finite_pt(lat_off / 20.0, -3.0, 3.0)
    obs[:, 39] = _clamp_finite_pt(hdg_sin, -1.0, 1.0)
    obs[:, 40] = _clamp_finite_pt(hdg_cos, -1.0, 1.0)
    obs[:, 41] = _clamp_finite_pt(s_cur / cl.lap_length, 0.0, 1.0)
    obs[:, 42] = _clamp_finite_pt(r_dist / max(cl.lap_length * env_laps, 1.0), 0.0, 1.5)

    # [43:79] & [94:106] 12 Lookahead Waypoints
    wp0_hsin = torch.zeros(B, device=dev, dtype=torch.float32)
    wp2_hsin = torch.zeros(B, device=dev, dtype=torch.float32)
    for wi, d_ahead in enumerate(V22_LOOKAHEAD_M):
        sq = s_cur + float(d_ahead)
        sq = sq - torch.floor(sq / cl.lap_length) * cl.lap_length
        w_pos, w_fwd = _sample_lut_pt(sq, cl)
        ddx = w_pos[:, 0] - px
        ddy = w_pos[:, 1] - py
        ddz = w_pos[:, 2] - pz
        loc_x = _clamp_finite_pt((ddx * rx + ddz * rz) / 100.0, -4.0, 4.0)
        loc_z = _clamp_finite_pt((ddx * fx + ddz * fz) / 100.0, -4.0, 4.0)
        w_hsin = _clamp_finite_pt(rx * w_fwd[:, 0] + rz * w_fwd[:, 2], -1.0, 1.0)
        elev_y = _clamp_finite_pt(ddy / 30.0, -2.0, 2.0)
        if wi == 0:
            wp0_hsin = w_hsin
        if wi == 2:
            wp2_hsin = w_hsin
        w_off = (43 + wi * 4) if wi < 9 else (94 + (wi - 9) * 4)
        obs[:, w_off + 0] = loc_x
        obs[:, w_off + 1] = loc_z
        obs[:, w_off + 2] = w_hsin
        obs[:, w_off + 3] = elev_y

    # [79:86] Wall Lidar (7) & [110:115] Curb Lidar (5)
    if ray_frac_12 is None:
        rays = torch.ones((B, V22_TOTAL_RAYS), device=dev, dtype=torch.float32)
    else:
        rf = ray_frac_12.to(device=dev, dtype=torch.float32).view(B, V22_TOTAL_RAYS)
        ok = torch.isfinite(rf) & (rf >= 0.0) & (rf <= 1.0)
        rays = torch.where(ok, rf, torch.ones_like(rf))
    obs[:, 79:86] = rays[:, :7]
    obs[:, 110:115] = rays[:, 7:12]
    min_wall = rays[:, :7].min(dim=1).values

    # [86:94] Extended Boost & Drift Mechanics (8)
    b44 = n_pack[33, :B].to(torch.float32)
    b50 = n_pack[34, :B].to(torch.float32)
    dual_mode = n_pack[37, :B].to(torch.float32)
    dual_st = n_pack[38, :B].to(torch.float32)
    dual_rem = n_pack[84, :B].to(torch.float32)
    dr_elap = n_pack[1, :B].to(torch.float32)
    obs[:, 86] = _clamp_finite_pt(b44, 0.0, 1.0)
    obs[:, 87] = _clamp_finite_pt(b50, 0.0, 1.0)
    obs[:, 88] = (b50 > 0.0).to(torch.float32)
    obs[:, 89] = _clamp_finite_pt(dual_mode / 4.0, 0.0, 1.0)
    obs[:, 90] = _clamp_finite_pt(dual_st / 10.0, 0.0, 1.0)
    obs[:, 91] = _clamp_finite_pt(dual_rem / 1000.0, 0.0, 1.0)
    obs[:, 92] = _clamp_finite_pt(dr_elap, 0.0, 1.5)
    obs[:, 93] = inst_act.to(torch.float32)

    # [106:110] 4-Wheel Independent Contact (4)
    w_hit = (s["hit"][:B, :4] > 0.5).to(torch.float32)
    obs[:, 106:110] = w_hit
    all4 = (w_hit.sum(dim=1) >= 3.5).to(torch.float32)

    # [115:122] Extended Boost/Airborne/Geometry Context (7)
    off_b = vec_env.official[:B] != 0
    sb_win = (off_b & ((now_ms - start_at) < 100.0)).to(torch.float32)
    obs[:, 115] = prev_act_6[:B, 5].to(torch.float32)
    obs[:, 116] = all4
    obs[:, 117] = _clamp_finite_pt(airborne_ticks[:B].to(torch.float32) / 64.0, 0.0, 2.0)
    obs[:, 118] = _clamp_finite_pt(min_wall, 0.0, 1.0)
    obs[:, 119] = slip_rate
    obs[:, 120] = _clamp_finite_pt(wp2_hsin - wp0_hsin, -2.0, 2.0)
    obs[:, 121] = sb_win

    if env_mask is not None:
        mb = (env_mask[:B] != 0)
        torch.where(mb.unsqueeze(1), obs, dst, out=dst)
        prev_slip[:B].copy_(torch.where(mb, slip_cl, prev_slip[:B]))
        return dst
    prev_slip[:B].copy_(slip_cl)
    return obs


# ---------------------------------------------------------------------------
# 3b. Pure-CPU FP32 2D Amanatides-Woo DDA Reference (Exact Mirror of Triton Kernel)
# ---------------------------------------------------------------------------
def _to_np_f32(x: Any) -> np.ndarray:
    if isinstance(x, torch.Tensor):
        return x.detach().cpu().numpy().astype(np.float32, copy=False)
    return np.asarray(x, dtype=np.float32)


def _to_np_i32(x: Any) -> np.ndarray:
    if isinstance(x, torch.Tensor):
        return x.detach().cpu().numpy().astype(np.int32, copy=False)
    return np.asarray(x, dtype=np.int32)


def query_v22_rays_fp32_cpu_ref(
    origins: torch.Tensor | np.ndarray,
    dirs: torch.Tensor | np.ndarray,
    ranges: torch.Tensor | np.ndarray,
    grid: Any,
    *,
    out_frac: torch.Tensor | None = None,
    return_stats: bool = False,
) -> torch.Tensor | tuple[torch.Tensor, dict[str, int]]:
    """Exact pure-CPU FP32 2D Amanatides-Woo DDA reference mirroring ``query_v22_rays_fp32_triton``.

    Supports ``origins`` / ``dirs`` of shape ``(B, 12, 3)`` or ``(Q, 3)`` and ``ranges`` of shape
    ``(12,)`` (or ``(Q,)``). Handles the 4m ``Math.trunc(u * 0.25)`` seam at 0, pre-MT
    ``cell_min_y/max_y`` and ``tri_min_y/max_y`` Y-interval culling, and per-ray early exit.
    """
    legacy = getattr(grid, "physics_version", 2) == 1

    def ray_sum(x, y, z):
        return f32(f32(x + y) + z) if legacy else f32(f32(x + z) + y)

    orig_np = _to_np_f32(origins)
    dir_np = _to_np_f32(dirs)
    rng_np = _to_np_f32(ranges).reshape(-1)
    orig_shape = orig_np.shape[:-1]
    o_flat = orig_np.reshape(-1, 3)
    d_flat = dir_np.reshape(-1, 3)
    q = int(o_flat.shape[0])

    tri_ax = _to_np_f32(grid.tri_ax)
    tri_ay = _to_np_f32(grid.tri_ay)
    tri_az = _to_np_f32(grid.tri_az)
    tri_abx = _to_np_f32(grid.tri_abx)
    tri_aby = _to_np_f32(grid.tri_aby)
    tri_abz = _to_np_f32(grid.tri_abz)
    tri_acx = _to_np_f32(grid.tri_acx)
    tri_acy = _to_np_f32(grid.tri_acy)
    tri_acz = _to_np_f32(grid.tri_acz)
    tri_min_y = _to_np_f32(grid.tri_min_y)
    tri_max_y = _to_np_f32(grid.tri_max_y)
    cell_min_y = _to_np_f32(grid.cell_min_y)
    cell_max_y = _to_np_f32(grid.cell_max_y)
    all_start = _to_np_i32(grid.start)
    all_items = _to_np_i32(grid.items)
    x0 = int(grid.x0)
    y0 = int(grid.y0)
    width = int(grid.width)
    height = int(grid.height)
    ntri = int(grid.ntri)

    out_np = np.ones((q,), dtype=np.float32)
    stats = {"cells_visited": 0, "tris_seen": 0, "tris_y_culled": 0, "mt_tests": 0}
    f32 = np.float32

    for i in range(q):
        ox = f32(o_flat[i, 0])
        oy = f32(o_flat[i, 1])
        oz = f32(o_flat[i, 2])
        dx = f32(d_flat[i, 0])
        dy = f32(d_flat[i, 1])
        dz = f32(d_flat[i, 2])
        rr = f32(rng_np[i % rng_np.size])
        mx = f32(dx * rr)
        my = f32(dy * rr)
        mz = f32(dz * rr)

        if (
            not (math.isfinite(float(ox)) and math.isfinite(float(oy)) and math.isfinite(float(oz)))
            or not (math.isfinite(float(mx)) and math.isfinite(float(my)) and math.isfinite(float(mz)))
            or abs(float(ox)) >= 1e20
            or abs(float(oy)) >= 1e20
            or abs(float(oz)) >= 1e20
            or float(rr) <= 0.0
        ):
            out_np[i] = f32(1.0)
            continue

        best = f32(1.0)
        end_x = f32(ox + mx)
        end_y = f32(oy + my)
        end_z = f32(oz + mz)
        ray_min_y = f32(min(float(oy), float(end_y)) - 0.02)
        ray_max_y = f32(max(float(oy), float(end_y)) + 0.02)

        gx = int(math.trunc(float(f32(ox * f32(0.25)))))
        gy = int(math.trunc(float(f32(f32(-oz) * f32(0.25)))))
        ex = int(math.trunc(float(f32(end_x * f32(0.25)))))
        ey = int(math.trunc(float(f32(f32(-end_z) * f32(0.25)))))

        ux = ox
        mvx = mx
        uy = f32(-oz)
        mvy = f32(-mz)

        has_x = abs(float(mvx)) > 1e-8
        step_x = (1 if float(mvx) > 0.0 else -1) if has_x else 0
        inv_x = f32(f32(1.0) / mvx) if has_x else f32(0.0)
        if has_x:
            bx_i = (gx + 1 if gx >= 0 else gx) if step_x > 0 else (gx - 1 if gx <= 0 else gx)
            t_max_x = f32(f32(f32(bx_i) * f32(4.0) - ux) * inv_x)
        else:
            t_max_x = f32(float("inf"))

        has_y = abs(float(mvy)) > 1e-8
        step_y = (1 if float(mvy) > 0.0 else -1) if has_y else 0
        inv_y = f32(f32(1.0) / mvy) if has_y else f32(0.0)
        if has_y:
            by_i = (gy + 1 if gy >= 0 else gy) if step_y > 0 else (gy - 1 if gy <= 0 else gy)
            t_max_y = f32(f32(f32(by_i) * f32(4.0) - uy) * inv_y)
        else:
            t_max_y = f32(float("inf"))

        max_steps = abs(ex - gx) + abs(ey - gy) + 2
        steps = 0
        t_cur = f32(0.0)

        while steps < max_steps and float(t_cur) <= 1.0 and float(t_cur) <= float(best):
            lx = gx - x0
            ly = gy - y0
            if 0 <= lx < width and 0 <= ly < height:
                stats["cells_visited"] += 1
                cell = ly * width + lx
                c_min = float(cell_min_y[cell])
                c_max = float(cell_max_y[cell])
                if c_max >= float(ray_min_y) and c_min <= float(ray_max_y):
                    j_start = int(all_start[cell])
                    j_end = int(all_start[cell + 1])
                    for j in range(j_start, j_end):
                        idx = int(all_items[j])
                        if idx < 0 or idx >= ntri:
                            continue
                        stats["tris_seen"] += 1
                        tmin = float(tri_min_y[idx])
                        tmax = float(tri_max_y[idx])
                        if tmax < float(ray_min_y) or tmin > float(ray_max_y):
                            stats["tris_y_culled"] += 1
                            continue
                        stats["mt_tests"] += 1
                        ax = tri_ax[idx]
                        ay = tri_ay[idx]
                        az = tri_az[idx]
                        abx = tri_abx[idx]
                        aby = tri_aby[idx]
                        abz = tri_abz[idx]
                        acx = tri_acx[idx]
                        acy = tri_acy[idx]
                        acz = tri_acz[idx]

                        px = f32(f32(my * acz) - f32(mz * acy))
                        py = f32(f32(mz * acx) - f32(mx * acz))
                        pz = f32(f32(mx * acy) - f32(my * acx))
                        det = ray_sum(f32(abx * px), f32(aby * py), f32(abz * pz))
                        if float(det) <= (-1e-4 if legacy else -f32(1e-4)) or float(det) >= 1e-4:
                            inv = f32(f32(1.0) / det)
                            sx = f32(ox - ax)
                            sy = f32(oy - ay)
                            sz = f32(oz - az)
                            u = f32(ray_sum(f32(sx * px), f32(sy * py), f32(sz * pz)) * inv)
                            if 0.0 <= float(u) <= 1.0:
                                cx2 = f32(f32(sy * abz) - f32(sz * aby))
                                cy2 = f32(f32(sz * abx) - f32(sx * abz))
                                cz2 = f32(f32(sx * aby) - f32(sy * abx))
                                v = f32(ray_sum(f32(mx * cx2), f32(my * cy2), f32(mz * cz2)) * inv)
                                if float(v) >= 0.0 and float(f32(u + v)) <= 1.0:
                                    frac = f32(ray_sum(f32(acx * cx2), f32(acy * cy2), f32(acz * cz2)) * inv)
                                    if float(frac) >= 0.0 and float(frac) < float(best):
                                        best = frac

            if float(t_max_x) < float(t_max_y):
                t_cur = t_max_x
                gx += step_x
                if has_x:
                    nbx = (gx + 1 if gx >= 0 else gx) if step_x > 0 else (gx - 1 if gx <= 0 else gx)
                    t_max_x = f32(f32(f32(nbx) * f32(4.0) - ux) * inv_x)
                else:
                    t_max_x = f32(float("inf"))
            else:
                t_cur = t_max_y
                gy += step_y
                if has_y:
                    nby = (gy + 1 if gy >= 0 else gy) if step_y > 0 else (gy - 1 if gy <= 0 else gy)
                    t_max_y = f32(f32(f32(nby) * f32(4.0) - uy) * inv_y)
                else:
                    t_max_y = f32(float("inf"))
            steps += 1

        out_np[i] = best

    res = torch.from_numpy(out_np.reshape(orig_shape))
    if out_frac is not None:
        out_frac.copy_(res.to(device=out_frac.device, dtype=out_frac.dtype))
        res_out = out_frac
    else:
        res_out = res
    if return_stats:
        return res_out, stats
    return res_out


def _resolve_native_v22_rays_fn(vec_env: Any):
    """Resolve optional native CUDA FP32 12-ray DDA hook on ``vec_env`` (or its attached engine)."""
    fn = getattr(vec_env, "_cuda_native_v22_rays_fp32", None)
    if callable(fn):
        return fn
    fn = getattr(vec_env, "query_v22_rays_fp32", None)
    if callable(fn):
        return fn
    eng = getattr(vec_env, "_cuda_native_engine", None)
    if eng is not None:
        fn = getattr(eng, "query_v22_rays_fp32", None)
        if callable(fn):
            return fn
    return None


def _resolve_native_v22_fused_obs_fn(vec_env: Any):
    """Resolve optional V22.6 single-kernel fused CUDA 122-d observation hook on ``vec_env``."""
    fn = getattr(vec_env, "_cuda_native_v22_fused_obs_122", None)
    if callable(fn):
        return fn
    fn = getattr(vec_env, "v22_fused_obs_122", None)
    if callable(fn):
        return fn
    eng = getattr(vec_env, "_cuda_native_engine", None)
    if eng is not None:
        fn = getattr(eng, "v22_fused_obs_122", None)
        if callable(fn):
            return fn
    return None


def _prep_12_rays_pt(
    vec_env: Any,
    *,
    ray_cos: torch.Tensor,
    ray_sin: torch.Tensor,
    ray_height: torch.Tensor,
    env_mask: torch.Tensor | None,
    out_origin_3d: torch.Tensor,
    out_dir_3d: torch.Tensor,
) -> None:
    """Pure-PyTorch equivalent of ``v22_prep_12_rays_kernel`` -> ``(B, 12, 3)`` origins & unit dirs."""
    B = int(vec_env.envs)
    s = vec_env.live_device.s
    pos = s["pos"][:B].to(device=out_origin_3d.device, dtype=torch.float32)
    pos_lo = getattr(vec_env, "pos_lo", None)
    if isinstance(pos_lo, torch.Tensor):
        pos = pos + pos_lo[:B].to(device=out_origin_3d.device, dtype=torch.float32)

    fwd_raw = s["forward"][:B].to(device=out_origin_3d.device, dtype=torch.float32)
    fh = torch.hypot(fwd_raw[:, 0], fwd_raw[:, 2])
    safe_fh = torch.where(fh > 1e-6, fh, torch.ones_like(fh))
    fx = torch.where(fh > 1e-6, fwd_raw[:, 0] / safe_fh, torch.zeros_like(fh))
    fz = torch.where(fh > 1e-6, fwd_raw[:, 2] / safe_fh, torch.ones_like(fh))

    right_raw = s["right"][:B].to(device=out_origin_3d.device, dtype=torch.float32)
    rh = torch.hypot(right_raw[:, 0], right_raw[:, 2])
    safe_rh = torch.where(rh > 1e-6, rh, torch.ones_like(rh))
    rx = torch.where(rh > 1e-6, right_raw[:, 0] / safe_rh, torch.ones_like(rh))
    rz = torch.where(rh > 1e-6, right_raw[:, 2] / safe_rh, torch.zeros_like(rh))

    out_origin_3d[:, :, 0] = pos[:, 0:1]
    out_origin_3d[:, :, 1] = pos[:, 1:2] + ray_height.unsqueeze(0)
    out_origin_3d[:, :, 2] = pos[:, 2:3]
    out_dir_3d[:, :, 0] = fx.unsqueeze(1) * ray_cos.unsqueeze(0) + rx.unsqueeze(1) * ray_sin.unsqueeze(0)
    out_dir_3d[:, :, 1].zero_()
    out_dir_3d[:, :, 2] = fz.unsqueeze(1) * ray_cos.unsqueeze(0) + rz.unsqueeze(1) * ray_sin.unsqueeze(0)

    if env_mask is not None:
        inactive = (env_mask[:B] == 0).view(B, 1, 1)
        out_origin_3d.masked_fill_(inactive, float("nan"))
        out_dir_3d.masked_fill_(inactive, 0.0)


# ---------------------------------------------------------------------------
# 4. Unified GPU / CPU V22 Observation Assembler
# ---------------------------------------------------------------------------
class V22ObsAssembler:
    """Zero-allocation persistent 122-d observation builder for ``GpuVecEnv`` & mocks.

    On CUDA:
      - Fast path (V22.6): when ``_cuda_native_v22_fused_obs_122`` is attached (and
        ``prefer_fused_cuda=True``), executes **1 single warp-cooperative CUDA kernel**
        (16 threads/env) that traces all 12 rays with ``cell_min_y/max_y`` pre-culling,
        samples all 12 lookahead waypoints, assembles all 122 features, and updates
        ``prev_slip`` with **ZERO** ``_ray_origin/_ray_dir/_ray_frac`` HBM round-trips
        and **ZERO** redundant FP32 grid copies in VRAM!
      - Reference / fallback path (Triton or split native rays): lazily initializes
        scratch ray buffers (and FP32 Triton grid cache only if native rays are absent)
        and runs ``v22_prep_12_rays_kernel`` -> ``query_v22_rays_fp32`` ->
        ``v22_assemble_obs_122_kernel``, with zero-write ``env_mask`` early-exit.
    On pure CPU / mock environments (``CUDA_VISIBLE_DEVICES=""``), executes
    ``assemble_v22_obs_cpu_ref`` (or attached mock hooks for unit testing).
    """

    def __init__(
        self,
        vec_env: Any,
        centerline: V22CenterlineTable | None = None,
        *,
        raceline_json: str | Path | None = None,
        obs_fp32: bool = False,
    ) -> None:
        self.vec_env = vec_env
        self.obs_fp32 = bool(obs_fp32)
        # Keep the legacy VecEnv call sites unchanged while selecting the
        # probe/lidar arithmetic precision on the shared ray grid.  The grid
        # methods combine this setting with their per-call override, so the
        # default remains the FP64 reference path.
        grid = getattr(vec_env, "gpu_grid", None)
        if grid is not None and hasattr(grid, "set_obs_fp32"):
            grid.set_obs_fp32(self.obs_fp32)
        self.envs = int(vec_env.envs)
        self.device = torch.device(vec_env.device)
        self.prefer_fused_cuda: bool = True
        self.use_gpu_kernels = (
            self.device.type == "cuda"
            and hasattr(vec_env, "gpu_grid")
            and hasattr(vec_env.gpu_grid, "tri_ax")
        )
        base_cl = (
            centerline
            if centerline is not None
            else V22CenterlineTable.from_gpu_meta(getattr(vec_env, "gpu_meta", None), device=self.device)
        )
        raceline_str = str(raceline_json).strip() if raceline_json is not None else ""
        self.raceline_json: str = raceline_str
        if raceline_str:
            self.centerline = V22CenterlineTable.from_raceline_json(
                raceline_str,
                base_centerline=base_cl,
                device=self.device,
            )
        else:
            self.centerline = base_cl

        # Persistent pre-allocated buffers (zero per-step allocations, CUDA Graph safe)
        self.obs_buf = torch.zeros((self.envs, V22_OBS_DIM), device=self.device, dtype=torch.float32)
        self.final_obs_buf = torch.zeros((self.envs, V22_OBS_DIM), device=self.device, dtype=torch.float32)
        self._ray_cos = torch.as_tensor(_ALL_RAY_COS, device=self.device, dtype=torch.float32)
        self._ray_sin = torch.as_tensor(_ALL_RAY_SIN, device=self.device, dtype=torch.float32)
        self._ray_range = torch.as_tensor(_ALL_RAY_RANGE, device=self.device, dtype=torch.float32)
        self._ray_height = torch.as_tensor(_ALL_RAY_HEIGHT, device=self.device, dtype=torch.float32)
        self._lookahead = torch.as_tensor(V22_LOOKAHEAD_M, device=self.device, dtype=torch.float32)
        self._dummy_mask = torch.ones((self.envs,), device=self.device, dtype=torch.int32)

        # Lazy scratch ray buffers & lazy 13-tensor FP32 Triton grid cache:
        # Avoid allocating redundant VRAM copies when cuda_native fused/ray kernels are attached!
        self._ray_origin: torch.Tensor | None = None
        self._ray_dir: torch.Tensor | None = None
        self._ray_frac: torch.Tensor | None = None
        self._ray_origin_3d: torch.Tensor | None = None
        self._ray_dir_3d: torch.Tensor | None = None
        self._ray_frac_2d: torch.Tensor | None = None

        self._triton_grid_ready: bool = False
        self._tri_ax_f32: torch.Tensor | None = None
        self._tri_ay_f32: torch.Tensor | None = None
        self._tri_az_f32: torch.Tensor | None = None
        self._tri_abx_f32: torch.Tensor | None = None
        self._tri_aby_f32: torch.Tensor | None = None
        self._tri_abz_f32: torch.Tensor | None = None
        self._tri_acx_f32: torch.Tensor | None = None
        self._tri_acy_f32: torch.Tensor | None = None
        self._tri_acz_f32: torch.Tensor | None = None
        self._tri_min_y_f32: torch.Tensor | None = None
        self._tri_max_y_f32: torch.Tensor | None = None
        self._cell_min_y_f32: torch.Tensor | None = None
        self._cell_max_y_f32: torch.Tensor | None = None

        has_fused = _resolve_native_v22_fused_obs_fn(vec_env) is not None
        has_native_rays = _resolve_native_v22_rays_fn(vec_env) is not None
        if self.use_gpu_kernels and not has_fused:
            self._ensure_ray_scratch_buffers()
            if not has_native_rays:
                self._ensure_triton_grid_f32()

    def _ensure_ray_scratch_buffers(self) -> None:
        """Lazily allocate persistent ``_ray_origin/_ray_dir/_ray_frac`` buffers (only for 3-kernel/CPU-ray paths)."""
        if self._ray_origin is not None:
            return
        q = self.envs * V22_TOTAL_RAYS
        self._ray_origin = torch.zeros((q, 3), device=self.device, dtype=torch.float32)
        self._ray_dir = torch.zeros((q, 3), device=self.device, dtype=torch.float32)
        self._ray_frac = torch.ones((q,), device=self.device, dtype=torch.float32)
        self._ray_origin_3d = self._ray_origin.view(self.envs, V22_TOTAL_RAYS, 3)
        self._ray_dir_3d = self._ray_dir.view(self.envs, V22_TOTAL_RAYS, 3)
        self._ray_frac_2d = self._ray_frac.view(self.envs, V22_TOTAL_RAYS)

    def _ensure_triton_grid_f32(self) -> None:
        """Lazily prepare contiguous FP32 ``GpuRayGrid`` tensors only when Triton ray fallback runs."""
        if self._triton_grid_ready:
            return
        g = self.vec_env.gpu_grid

        def _as_f32_contig(t: torch.Tensor) -> torch.Tensor:
            if t.device == self.device and t.dtype == torch.float32 and t.is_contiguous():
                return t
            return t.to(device=self.device, dtype=torch.float32).contiguous()

        self._tri_ax_f32 = _as_f32_contig(g.tri_ax)
        self._tri_ay_f32 = _as_f32_contig(g.tri_ay)
        self._tri_az_f32 = _as_f32_contig(g.tri_az)
        self._tri_abx_f32 = _as_f32_contig(g.tri_abx)
        self._tri_aby_f32 = _as_f32_contig(g.tri_aby)
        self._tri_abz_f32 = _as_f32_contig(g.tri_abz)
        self._tri_acx_f32 = _as_f32_contig(g.tri_acx)
        self._tri_acy_f32 = _as_f32_contig(g.tri_acy)
        self._tri_acz_f32 = _as_f32_contig(g.tri_acz)
        self._tri_min_y_f32 = _as_f32_contig(g.tri_min_y)
        self._tri_max_y_f32 = _as_f32_contig(g.tri_max_y)
        self._cell_min_y_f32 = _as_f32_contig(g.cell_min_y)
        self._cell_max_y_f32 = _as_f32_contig(g.cell_max_y)
        self._triton_grid_ready = True

    def _call_fused_cuda_obs(
        self,
        fused_fn: Any,
        *,
        held_3: torch.Tensor,
        prev_act_6: torch.Tensor,
        airborne_ticks: torch.Tensor,
        prev_slip: torch.Tensor,
        env_mask: torch.Tensor | None,
        dst: torch.Tensor,
    ) -> torch.Tensor:
        env = self.vec_env
        cl = self.centerline
        return fused_fn(
            held_3=held_3,
            prev_act_6=prev_act_6,
            airborne_ticks=airborne_ticks,
            prev_slip=prev_slip,
            lut_pos=cl.lut_pos,
            lut_fwd=cl.lut_fwd,
            sec_offset=cl.sec_offset,
            lookahead=self._lookahead,
            ray_cos=self._ray_cos,
            ray_sin=self._ray_sin,
            ray_height=self._ray_height,
            ray_range=self._ray_range,
            out_obs=dst,
            env_mask=env_mask,
            drift_max_gauge=max(1.0, float(getattr(env, "drift_max_gauge", 4000.0))),
            inst_gauge_len=float(getattr(env, "inst_gauge_len", 1000.0)) if float(getattr(env, "inst_gauge_len", 1000.0)) > 0.0 else -1.0,
            inst_min_usable=float(getattr(env, "inst_min_usable", 300.0)),
            charger_dur=max(1.0, float(getattr(env, "charger_dur", 3000.0))),
            lap_len=float(cl.lap_length),
            total_race_len=max(1.0, float(cl.lap_length) * max(1.0, float(getattr(env, "env_laps", 2)))),
            n_bins_f=float(cl.n_bins),
            n_bins_max=int(cl.n_bins - 1),
            n_sections=int(cl.sec_offset.shape[0]),
        )

    def compute(
        self,
        *,
        held_3: torch.Tensor,
        prev_act_6: torch.Tensor,
        airborne_ticks: torch.Tensor,
        prev_slip: torch.Tensor,
        out: torch.Tensor | None = None,
        env_mask: torch.Tensor | None = None,
        ray_frac_override: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Assemble ``(envs, 122)`` float32 V22 observation in-place into ``out`` (or ``self.obs_buf``).

        When ``env_mask`` (``(envs,)`` int32) is supplied, ONLY rows where ``env_mask != 0``
        execute ray queries and overwrite ``out`` / ``prev_slip`` (zero D2H syncs, zero HBM writes on masked rows).
        """
        dst = self.obs_buf if out is None else out
        if ray_frac_override is None and self.prefer_fused_cuda:
            fused_fn = _resolve_native_v22_fused_obs_fn(self.vec_env)
            if fused_fn is not None:
                return self._call_fused_cuda_obs(
                    fused_fn,
                    held_3=held_3,
                    prev_act_6=prev_act_6,
                    airborne_ticks=airborne_ticks,
                    prev_slip=prev_slip,
                    env_mask=env_mask,
                    dst=dst,
                )

        if not self.use_gpu_kernels or ray_frac_override is not None:
            rays_in = ray_frac_override
            if rays_in is None:
                native_fn = _resolve_native_v22_rays_fn(self.vec_env)
                if native_fn is not None:
                    self._ensure_ray_scratch_buffers()
                    assert self._ray_origin_3d is not None and self._ray_dir_3d is not None and self._ray_frac_2d is not None
                    _prep_12_rays_pt(
                        self.vec_env,
                        ray_cos=self._ray_cos,
                        ray_sin=self._ray_sin,
                        ray_height=self._ray_height,
                        env_mask=env_mask,
                        out_origin_3d=self._ray_origin_3d,
                        out_dir_3d=self._ray_dir_3d,
                    )
                    try:
                        native_fn(self._ray_origin_3d, self._ray_dir_3d, self._ray_range, self._ray_frac_2d, env_mask=env_mask)
                    except TypeError:
                        native_fn(self._ray_origin_3d, self._ray_dir_3d, self._ray_range, self._ray_frac_2d)
                    rays_in = self._ray_frac_2d
            return assemble_v22_obs_cpu_ref(
                self.vec_env,
                self.centerline,
                held_3=held_3,
                prev_act_6=prev_act_6,
                airborne_ticks=airborne_ticks,
                prev_slip=prev_slip,
                ray_frac_12=rays_in,
                env_mask=env_mask,
                out=dst,
            )

        env = self.vec_env
        B = self.envs
        ld = env.live_device
        s = ld.s
        g = env.gpu_grid
        q = B * V22_TOTAL_RAYS
        has_mask = env_mask is not None
        mask_arg = self._dummy_mask if env_mask is None else env_mask
        self._ensure_ray_scratch_buffers()
        assert self._ray_origin is not None and self._ray_dir is not None and self._ray_frac is not None
        assert self._ray_origin_3d is not None and self._ray_dir_3d is not None and self._ray_frac_2d is not None

        # 1. Prep 12 rays/env (7 wall @ 0.55m + 5 curb @ 0.18m; masked-out envs perform ZERO HBM writes!)
        v22_prep_12_rays_kernel[(triton.cdiv(q, 128),)](
            s["pos"], env.pos_lo, s["forward"], s["right"],
            mask_arg, has_mask,
            self._ray_cos, self._ray_sin, self._ray_height,
            self._ray_origin, self._ray_dir,
            B,
            BLOCK=128,
        )

        # 2. Pure-FP32 2D Amanatides-Woo DDA: prefer native CUDA hook if attached, else FP32 Triton kernel
        native_rays_fn = _resolve_native_v22_rays_fn(env)
        if native_rays_fn is not None:
            try:
                native_rays_fn(self._ray_origin_3d, self._ray_dir_3d, self._ray_range, self._ray_frac_2d, env_mask=env_mask)
            except TypeError:
                native_rays_fn(self._ray_origin_3d, self._ray_dir_3d, self._ray_range, self._ray_frac_2d)
        else:
            self._ensure_triton_grid_f32()
            query_v22_rays_fp32_triton[(q,)](
                self._ray_origin, self._ray_dir, self._ray_range, self._ray_frac, q,
                self._tri_ax_f32, self._tri_ay_f32, self._tri_az_f32,
                self._tri_abx_f32, self._tri_aby_f32, self._tri_abz_f32,
                self._tri_acx_f32, self._tri_acy_f32, self._tri_acz_f32,
                self._tri_min_y_f32, self._tri_max_y_f32,
                self._cell_min_y_f32, self._cell_max_y_f32,
                g.start, g.items,
                int(g.x0), int(g.y0), int(g.width), int(g.height), int(g.ntri),
                mask_arg, has_mask, PHYSICS_VERSION=g.physics_version,
                enable_fp_fusion=(g.physics_version == 1), num_warps=1,
            )

        # 3. Single-pass 122-d assembly
        blk = int(getattr(env, "env_block", 64))
        cl = self.centerline
        v22_assemble_obs_122_kernel[(triton.cdiv(B, blk),)](
            s["pos"], env.pos_lo, s["vel"], s["ang"], s["right"], s["forward"],
            s["hit"], s["grounded"],
            ld.n_pack, ld.f_pack, int(ld.n_pack.stride(0)),
            env.drift_time, env.drift_dir, env.nitro,
            env.speed_slots, env.slot_dis,
            env.wall_flag, env.official, env.now_ms, env.start_at, env.charger_exp,
            env.route_sec, env.route_lap, env.route_local, env.route_dist,
            held_3, prev_act_6, airborne_ticks, prev_slip,
            self._ray_frac,
            cl.lut_pos, cl.lut_fwd, cl.sec_offset, self._lookahead,
            mask_arg, has_mask,
            dst,
            max(1.0, float(env.drift_max_gauge)),
            float(env.inst_gauge_len) if float(env.inst_gauge_len) > 0.0 else -1.0,
            float(env.inst_min_usable),
            max(1.0, float(env.charger_dur)),
            float(cl.lap_length),
            max(1.0, float(cl.lap_length) * max(1.0, float(env.env_laps))),
            float(cl.n_bins),
            int(cl.n_bins - 1),
            int(cl.sec_offset.shape[0]),
            SLOTS=int(env.slot_cap),
            ITEM_MODE=bool(env.item_mode),
            TEAM_BOOSTER=bool(env.team_booster),
            envs=B,
            BLOCK=blk,
        )
        return dst
