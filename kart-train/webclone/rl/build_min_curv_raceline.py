#!/usr/bin/env python3
"""TUMFTM-style 100% Pure-Geometry Minimum-Curvature + Shortest-Arc Closed-Loop Raceline Builder.

Strictly Scheme A:
  - Reads ONLY static track geometry (`meta.json` section centerline frames + `tris.json` wall
    triangles) from the local GPU track asset cache.
  - ZERO replay inputs, ZERO competitor data, ZERO GPU/CUDA execution (100% pure NumPy CPU).

Coordinate & Sign Convention (matches KartSim `k_obs_rl.py` / `kart_megakernel.cu`):
  - Track unit forward tangent `f = (fx, fz)` along the closed loop.
  - KartSim horizontal unit `+right` (physical LEFT!) normal `r = (fz, -fx)`.
  - If optimal racing line position is `p_opt = c + alpha * r`:
      * `alpha > 0` (`opt_offset_left_m > 0`): kart is LEFT (`+right`) of centerline (inside a LEFT turn).
      * `alpha < 0` (`opt_offset_left_m < 0`): kart is RIGHT (`-right`) of centerline (inside a RIGHT turn).
      * `opt_lat_m = -alpha` matches KartSim engine `g0_lat * 100.0 = (center - pos) . right_kart`:
          - `opt_lat_m < 0` (`in [-safe_left_m, 0]`): kart hugs LEFT (`+right`) inside wall.
          - `opt_lat_m > 0` (`in [0, +safe_right_m]`): kart hugs RIGHT (`-right`) inside wall.
          - Strict hard box bounds: `opt_offset_left_m in [-safe_right_m, +safe_left_m]`
            <=> `opt_lat_m in [-safe_left_m, +safe_right_m]`.

Runtime Helpers (PyTorch & NumPy compatible, zero D2H syncs):
  - `load_min_curv_raceline(path)`
  - `lookup_raceline_frame_idx(route_dist_m, lap_len_m, n_frames)`
  - `compute_raceline_align_bonus(frame_idx, lat_m, dp, opt_lat_m, coef=0.015)`
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np


WEBCLONE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CACHE_ROOT = WEBCLONE_DIR.parent / ".cache" / "gpu-assets"
DEFAULT_REPORTS_DIR = WEBCLONE_DIR / "local" / "reports"


def find_track_asset_dir(track_id: str, cache_root: Path | str | None = None) -> Path:
    """Locate the cached pure-geometry track asset directory containing `meta.json` & `tris.json`."""
    root = Path(cache_root) if cache_root is not None else DEFAULT_CACHE_ROOT
    if not root.is_dir():
        raise FileNotFoundError(f"Track asset cache root not found: {root}")
    cands: list[Path] = []
    prefix = f"{track_id}_"
    for p in sorted(root.iterdir()):
        if not p.is_dir():
            continue
        if p.name == track_id or p.name.startswith(prefix):
            if (p / "meta.json").is_file() and (p / "tris.json").is_file():
                cands.append(p)
    if not cands:
        raise FileNotFoundError(f"No cached meta.json + tris.json found for track={track_id!r} under {root}")
    # Prefer k1636 / t8ms cache dir if multiple exist (track geometry is identical across karts)
    cands.sort(key=lambda d: (("k1636" in d.name), ("t8ms" in d.name), d.name), reverse=True)
    return cands[0]


def extract_closed_centerline(meta: dict[str, Any], ds_target_m: float = 5.0) -> dict[str, Any]:
    """Walk the closed section loop from `meta.json` and resample uniformly along arc-length."""
    secs = meta["sections"]
    first_sec = int(meta.get("firstSection", 0))
    visited: list[int] = []
    seen: set[int] = set()
    cur = first_sec
    while cur not in seen:
        seen.add(cur)
        visited.append(cur)
        outs = secs[cur].get("outgoing", [])
        if not outs:
            break
        nxt = outs[0]["section"] if isinstance(outs[0], dict) else int(outs[0])
        cur = int(nxt)

    raw_pts: list[np.ndarray] = []
    raw_secs: list[int] = []
    raw_route_s: list[float] = []
    route_acc = 0.0
    for si in visited:
        sec_obj = secs[si]
        sec_len = float(sec_obj.get("length", 0.0))
        frames = sec_obj.get("frames", [])
        if not frames:
            route_acc += sec_len
            continue
        f_pts = np.array([fr["position"] for fr in frames], dtype=np.float64)
        if len(f_pts) > 1:
            local_seg = np.linalg.norm(np.diff(f_pts, axis=0), axis=1)
            local_s = np.concatenate([[0.0], np.cumsum(local_seg)])
            if local_s[-1] > 1e-6:
                local_s = local_s * (sec_len / local_s[-1])
        else:
            local_s = np.array([0.0], dtype=np.float64)

        for fi in range(len(f_pts)):
            p = f_pts[fi]
            if raw_pts and float(np.linalg.norm(p - raw_pts[-1])) < 1e-3:
                continue
            raw_pts.append(p)
            raw_secs.append(si)
            raw_route_s.append(route_acc + float(local_s[fi]))
        route_acc += sec_len

    route_lap_len = float(route_acc)
    if len(raw_pts) >= 2 and float(np.linalg.norm(raw_pts[0] - raw_pts[-1])) < 1e-3:
        raw_pts.pop()
        raw_secs.pop()
        raw_route_s.pop()

    pts = np.asarray(raw_pts, dtype=np.float64)
    secs_arr = np.asarray(raw_secs, dtype=np.int32)
    route_s_arr = np.asarray(raw_route_s, dtype=np.float64)

    diffs = np.roll(pts, -1, axis=0) - pts
    seg_lens = np.linalg.norm(diffs, axis=1)
    cum_s = np.concatenate([[0.0], np.cumsum(seg_lens)])
    geom_lap_len = float(cum_s[-1])

    ds_req = max(1.0, float(ds_target_m))
    n_nodes = max(32, int(round(geom_lap_len / ds_req)))
    ds = geom_lap_len / float(n_nodes)
    s_grid = np.linspace(0.0, geom_lap_len, n_nodes, endpoint=False)

    pts_wrap = np.vstack([pts, pts[0:1]])
    rs_wrap = np.concatenate([route_s_arr, [route_lap_len]])

    cx = np.interp(s_grid, cum_s, pts_wrap[:, 0])
    cy = np.interp(s_grid, cum_s, pts_wrap[:, 1])
    cz = np.interp(s_grid, cum_s, pts_wrap[:, 2])
    route_s_grid = np.interp(s_grid, cum_s, rs_wrap) % max(1e-6, route_lap_len)
    sec_grid = secs_arr[np.clip(np.searchsorted(cum_s[:-1], s_grid, side="right") - 1, 0, len(secs_arr) - 1)]

    # Smooth cyclic horizontal tangent f = (fx, fz) and KartSim +right (LEFT!) normal r = (fz, -fx)
    dx = np.roll(cx, -1) - np.roll(cx, 1)
    dz = np.roll(cz, -1) - np.roll(cz, 1)
    dh = np.hypot(dx, dz) + 1e-12
    fx = dx / dh
    fz = dz / dh
    rx = fz
    rz = -fx

    return {
        "n_nodes": n_nodes,
        "ds_m": ds,
        "geom_lap_len_m": geom_lap_len,
        "route_lap_len_m": route_lap_len,
        "n_sections": len(secs),
        "visited_sections": np.asarray(visited, dtype=np.int32),
        "s_m": s_grid,
        "route_s_m": route_s_grid,
        "sec_id": sec_grid,
        "cx": cx,
        "cy": cy,
        "cz": cz,
        "fx": fx,
        "fz": fz,
        "rx": rx,
        "rz": rz,
    }


def measure_wall_half_widths(
    center: dict[str, Any],
    triangles: np.ndarray,
    *,
    margin_m: float = 2.2,
    default_open_hw_m: float = 13.5,
    max_hw_cap_m: float = 22.0,
) -> dict[str, np.ndarray]:
    """Measure exact left (`+right`) and right (`-right`) wall half-widths via 2D ray-edge intersection.

    Uses every vertical/sloped wall triangle (`|n_y| < 0.5`) whose height overlaps `[cy - 2.0, cy + 4.5]`.
    Applies a conservative 3-node (`+/-1` node) rolling minimum before deducting `margin_m` so the
    optimized line never clips inner wall corners or bridge edges.
    """
    arr = np.asarray(triangles, dtype=np.float64)
    v0 = arr[:, 0:3]
    v1 = arr[:, 3:6]
    v2 = arr[:, 6:9]
    nv = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(nv, axis=1, keepdims=True)
    valid_tri = ln[:, 0] > 1e-9
    nu = np.zeros_like(nv)
    nu[valid_tri] = nv[valid_tri] / ln[valid_tri]
    wall_mask = valid_tri & (np.abs(nu[:, 1]) < 0.5)

    wv0, wv1, wv2 = v0[wall_mask], v1[wall_mask], v2[wall_mask]
    # All 3 edges of every wall triangle
    ea = np.concatenate([wv0, wv1, wv2], axis=0)
    eb = np.concatenate([wv1, wv2, wv0], axis=0)
    ex = eb[:, 0] - ea[:, 0]
    ez = eb[:, 2] - ea[:, 2]
    horiz_ok = np.hypot(ex, ez) > 1e-4
    ea = ea[horiz_ok]
    eb = eb[horiz_ok]
    ex = ex[horiz_ok]
    ez = ez[horiz_ok]
    ax = ea[:, 0]
    az = ea[:, 2]
    ey_lo = np.minimum(ea[:, 1], eb[:, 1])
    ey_hi = np.maximum(ea[:, 1], eb[:, 1])

    cx = center["cx"]
    cy = center["cy"]
    cz = center["cz"]
    rx = center["rx"]
    rz = center["rz"]
    n_nodes = int(center["n_nodes"])

    hw_l = np.full(n_nodes, float(default_open_hw_m), dtype=np.float64)
    hw_r = np.full(n_nodes, float(default_open_hw_m), dtype=np.float64)

    # Exact 2D ray-segment intersection: c + t * r = a + u * (b - a), u in [0, 1]
    for i in range(n_nodes):
        y_ok = (ey_hi >= cy[i] - 1.5) & (ey_lo <= cy[i] + 4.5)
        if not np.any(y_ok):
            continue
        ax_i = ax[y_ok]
        az_i = az[y_ok]
        ex_i = ex[y_ok]
        ez_i = ez[y_ok]

        rxi = rx[i]
        rzi = rz[i]
        denom = rxi * ez_i - rzi * ex_i
        nz = np.abs(denom) > 1e-9
        if not np.any(nz):
            continue
        qx = ax_i[nz] - cx[i]
        qz = az_i[nz] - cz[i]
        den = denom[nz]
        u = (qx * rzi - qz * rxi) / den
        hit = (u >= -1e-4) & (u <= 1.0 + 1e-4)
        if not np.any(hit):
            continue
        t = (qx[hit] * ez_i[nz][hit] - qz[hit] * ex_i[nz][hit]) / den[hit]
        pos_t = t[t > 1.5]
        neg_t = -t[t < -1.5]
        if len(pos_t) > 0:
            hw_l[i] = min(float(max_hw_cap_m), float(np.min(pos_t)))
        if len(neg_t) > 0:
            hw_r[i] = min(float(max_hw_cap_m), float(np.min(neg_t)))

    # Conservative 3-node rolling min (10m longitudinal footprint) to guard corner apexes & narrow gates
    hw_l_cons = np.minimum(hw_l, np.minimum(np.roll(hw_l, 1), np.roll(hw_l, -1)))
    hw_r_cons = np.minimum(hw_r, np.minimum(np.roll(hw_r, 1), np.roll(hw_r, -1)))

    m_val = max(0.0, float(margin_m))
    safe_l = np.maximum(0.0, hw_l_cons - m_val)
    safe_r = np.maximum(0.0, hw_r_cons - m_val)
    return {
        "half_w_left_m": hw_l,
        "half_w_right_m": hw_r,
        "half_w_left_cons_m": hw_l_cons,
        "half_w_right_cons_m": hw_r_cons,
        "safe_left_m": safe_l,
        "safe_right_m": safe_r,
    }


def compute_closed_polyline_curvature(px: np.ndarray, pz: np.ndarray) -> tuple[np.ndarray, float]:
    """Compute signed 2D curvature kappa[i] (1/m; >0 for LEFT/+right curve) and total 2D arc length."""
    dx_f = np.roll(px, -1) - px
    dz_f = np.roll(pz, -1) - pz
    seg = np.hypot(dx_f, dz_f)
    arc_len = float(np.sum(seg))

    # Central 2D curvature via previous/next chord vectors: kappa = 2 * cross(d_prev, d_next) / (|d1|*|d2|*|d1+d2|)
    dx_p = px - np.roll(px, 1)
    dz_p = pz - np.roll(pz, 1)
    l1 = np.hypot(dx_p, dz_p) + 1e-12
    l2 = seg + 1e-12
    l3 = np.hypot(dx_p + dx_f, dz_p + dz_f) + 1e-12
    # In KartSim basis (fwd=(0,1), +right/LEFT=(1,0)): a LEFT turn rotates (0,1)->(1,0),
    # so d_prev=(0,1), d_next=(1,0) -> dz_p*dx_f - dx_p*dz_f = +1 > 0!
    cross_left = dz_p * dx_f - dx_p * dz_f
    kappa = (2.0 * cross_left) / (l1 * l2 * l3)
    return kappa, arc_len


def solve_min_curv_raceline(
    center: dict[str, Any],
    safe_left_m: np.ndarray,
    safe_right_m: np.ndarray,
    *,
    w_curv: float = 220.0,
    w_len: float = 1.0,
    w_reg: float = 0.08,
    max_iters: int = 6000,
    tol: float = 1e-7,
) -> dict[str, Any]:
    """Solve TUMFTM-style closed-loop minimum-curvature + shortest-arc optimization in pure NumPy.

    Optimizes lateral offset `alpha[i] in [-safe_right_m[i], +safe_left_m[i]]` along `+right` (LEFT)
    using FISTA (Nesterov Accelerated Projected Gradient Descent with adaptive gradient restart).
    """
    cx = center["cx"]
    cz = center["cz"]
    rx = center["rx"]
    rz = center["rz"]
    ds = float(center["ds_m"])
    n_nodes = int(center["n_nodes"])

    lo = -np.asarray(safe_right_m, dtype=np.float64)
    hi = np.asarray(safe_left_m, dtype=np.float64)
    lo = np.minimum(lo, hi)

    eps2 = 1e-6
    curv_scale = 2.0 * float(w_curv) / (ds ** 3)
    reg_scale = 2.0 * float(w_reg) / ds
    len_w = float(w_len)

    # Exact global Lipschitz upper bound on grad J(alpha)
    lip = (32.0 * float(w_curv) / (ds ** 3)) + (4.0 * len_w / ds) + (8.0 * float(w_reg) / ds)
    step = 0.95 / max(lip, 1e-9)

    def _grad(a: np.ndarray) -> np.ndarray:
        px = cx + a * rx
        pz = cz + a * rz

        # 1) Curvature second-difference energy: sum ||p_{i+1} - 2 p_i + p_{i-1}||^2 / ds^3
        qx = np.roll(px, -1) - 2.0 * px + np.roll(px, 1)
        qz = np.roll(pz, -1) - 2.0 * pz + np.roll(pz, 1)
        g_cx = curv_scale * (np.roll(qx, 1) - 2.0 * qx + np.roll(qx, -1))
        g_cz = curv_scale * (np.roll(qz, 1) - 2.0 * qz + np.roll(qz, -1))

        # 2) Shortest-arc smooth length: sum sqrt(||p_{i+1} - p_i||^2 + eps2)
        dpx = np.roll(px, -1) - px
        dpz = np.roll(pz, -1) - pz
        inv_l = 1.0 / np.sqrt(dpx * dpx + dpz * dpz + eps2)
        ux = dpx * inv_l
        uz = dpz * inv_l
        g_lx = len_w * (np.roll(ux, 1) - ux)
        g_lz = len_w * (np.roll(uz, 1) - uz)

        # 3) First-difference lateral smoothness
        g_reg = reg_scale * (2.0 * a - np.roll(a, 1) - np.roll(a, -1))
        return (g_cx + g_lx) * rx + (g_cz + g_lz) * rz + g_reg

    def _obj(a: np.ndarray) -> float:
        px = cx + a * rx
        pz = cz + a * rz
        qx = np.roll(px, -1) - 2.0 * px + np.roll(px, 1)
        qz = np.roll(pz, -1) - 2.0 * pz + np.roll(pz, 1)
        j_c = (float(w_curv) / (ds ** 3)) * float(np.sum(qx * qx + qz * qz))
        dpx = np.roll(px, -1) - px
        dpz = np.roll(pz, -1) - pz
        j_l = len_w * float(np.sum(np.sqrt(dpx * dpx + dpz * dpz + eps2)))
        da = np.roll(a, -1) - a
        j_r = (float(w_reg) / ds) * float(np.sum(da * da))
        return j_c + j_l + j_r

    alpha = np.zeros(n_nodes, dtype=np.float64)
    y = alpha.copy()
    t_fista = 1.0
    obj_init = _obj(alpha)
    iters_run = 0

    for it in range(int(max_iters)):
        iters_run = it + 1
        g = _grad(y)
        alpha_next = np.clip(y - step * g, lo, hi)
        diff = alpha_next - alpha
        max_delta = float(np.max(np.abs(diff)))

        # Adaptive FISTA restart whenever momentum opposes negative gradient
        if float(np.dot(y - alpha_next, diff)) > 0.0:
            t_fista = 1.0
            y = alpha_next.copy()
        else:
            t_next = 0.5 * (1.0 + math.sqrt(1.0 + 4.0 * t_fista * t_fista))
            y = alpha_next + ((t_fista - 1.0) / t_next) * diff
            t_fista = t_next

        alpha = alpha_next
        if it >= 50 and max_delta < tol:
            break

    # Final hard projection guarantee
    alpha = np.clip(alpha, lo, hi)
    obj_final = _obj(alpha)

    opt_x = cx + alpha * rx
    opt_z = cz + alpha * rz

    # Compute 2D & 3D arc lengths and signed curvatures
    center_curv, center_arc_2d = compute_closed_polyline_curvature(cx, cz)
    opt_curv, opt_arc_2d = compute_closed_polyline_curvature(opt_x, opt_z)

    cy = center["cy"]
    dy = np.roll(cy, -1) - cy
    center_arc_3d = float(np.sum(np.sqrt((np.roll(cx, -1) - cx) ** 2 + dy * dy + (np.roll(cz, -1) - cz) ** 2)))
    opt_arc_3d = float(np.sum(np.sqrt((np.roll(opt_x, -1) - opt_x) ** 2 + dy * dy + (np.roll(opt_z, -1) - opt_z) ** 2)))

    center_curv_energy = float(np.sum(center_curv * center_curv) * ds)
    opt_curv_energy = float(np.sum(opt_curv * opt_curv) * ds)

    # Engine `g0_lat * 100.0 = (center - pos) . right_kart == -alpha`!
    opt_lat_m = -alpha
    return {
        "opt_offset_left_m": alpha,       # + = LEFT (+right) of centerline; in [-safe_right_m, +safe_left_m]
        "opt_lat_m": opt_lat_m,           # exact engine g0_lat * 100.0 sign: - = LEFT inner wall, + = RIGHT inner wall
        "opt_x": opt_x,
        "opt_z": opt_z,
        "curv": opt_curv,
        "center_curv": center_curv,
        "center_arc_len_2d_m": center_arc_2d,
        "opt_arc_len_2d_m": opt_arc_2d,
        "arc_saved_2d_m": center_arc_2d - opt_arc_2d,
        "center_arc_len_3d_m": center_arc_3d,
        "opt_arc_len_3d_m": opt_arc_3d,
        "arc_saved_m": center_arc_3d - opt_arc_3d,
        "center_curv_energy": center_curv_energy,
        "opt_curv_energy": opt_curv_energy,
        "curv_energy_reduction_pct": 100.0 * (1.0 - opt_curv_energy / max(center_curv_energy, 1e-12)),
        "obj_init": obj_init,
        "obj_final": obj_final,
        "iters_run": iters_run,
    }


def build_and_save_raceline(
    track_id: str = "village_R01",
    *,
    asset_dir: Path | str | None = None,
    out_npz: Path | str | None = None,
    out_json: Path | str | None = None,
    ds_target_m: float = 5.0,
    margin_m: float = 2.2,
    w_curv: float = 220.0,
    w_len: float = 1.0,
    w_reg: float = 0.08,
    max_iters: int = 6000,
) -> dict[str, Any]:
    """End-to-end pure-geometry raceline build + `.npz` & `.json` export."""
    t0 = time.perf_counter()
    ad = Path(asset_dir) if asset_dir is not None else find_track_asset_dir(track_id)
    meta = json.loads((ad / "meta.json").read_text(encoding="utf-8"))
    tris_doc = json.loads((ad / "tris.json").read_text(encoding="utf-8"))
    triangles = np.asarray(tris_doc["triangles"], dtype=np.float64)

    center = extract_closed_centerline(meta, ds_target_m=ds_target_m)
    walls = measure_wall_half_widths(center, triangles, margin_m=margin_m)
    sol = solve_min_curv_raceline(
        center,
        walls["safe_left_m"],
        walls["safe_right_m"],
        w_curv=w_curv,
        w_len=w_len,
        w_reg=w_reg,
        max_iters=max_iters,
    )

    # Also build per-section lookup (len=n_sections) for fast `rl_sec` indexing
    n_secs = int(center["n_sections"])
    sec_id = center["sec_id"]
    sec_opt_lat = np.zeros(n_secs, dtype=np.float32)
    sec_safe_l = np.zeros(n_secs, dtype=np.float32)
    sec_safe_r = np.zeros(n_secs, dtype=np.float32)
    for si in range(n_secs):
        m = sec_id == si
        if np.any(m):
            sec_opt_lat[si] = float(np.mean(sol["opt_lat_m"][m]))
            sec_safe_l[si] = float(np.min(walls["safe_left_m"][m]))
            sec_safe_r[si] = float(np.min(walls["safe_right_m"][m]))

    # Map uniform `route_s_m` grid (`N` points over `[0, route_lap_len_m)`) so `route_dist % route_lap_len_m`
    # maps in O(1) directly to the exact geometric `opt_lat_m` without drift across section gaps!
    n_nodes = int(center["n_nodes"])
    route_lap_len = float(center["route_lap_len_m"])
    route_u_grid = np.linspace(0.0, route_lap_len, n_nodes, endpoint=False)
    rs_src = center["route_s_m"]
    # Sort strictly monotonically for interp (handle wrap seam cleanly)
    order = np.argsort(rs_src, kind="stable")
    rs_sorted = np.concatenate([rs_src[order], [route_lap_len]])
    lat_sorted = np.concatenate([sol["opt_lat_m"][order], [sol["opt_lat_m"][order[0]]]])
    off_sorted = np.concatenate([sol["opt_offset_left_m"][order], [sol["opt_offset_left_m"][order[0]]]])
    sl_sorted = np.concatenate([walls["safe_left_m"][order], [walls["safe_left_m"][order[0]]]])
    sr_sorted = np.concatenate([walls["safe_right_m"][order], [walls["safe_right_m"][order[0]]]])
    curv_sorted = np.concatenate([sol["curv"][order], [sol["curv"][order[0]]]])

    opt_lat_route = np.interp(route_u_grid, rs_sorted, lat_sorted)
    opt_off_route = np.interp(route_u_grid, rs_sorted, off_sorted)
    safe_l_route = np.interp(route_u_grid, rs_sorted, sl_sorted)
    safe_r_route = np.interp(route_u_grid, rs_sorted, sr_sorted)
    curv_route = np.interp(route_u_grid, rs_sorted, curv_sorted)
    # Re-enforce exact safety envelope after interpolation
    opt_off_route = np.clip(opt_off_route, -safe_r_route, safe_l_route)
    opt_lat_route = -opt_off_route

    npz_path = Path(out_npz) if out_npz is not None else (DEFAULT_REPORTS_DIR / f"{track_id}_min_curv_raceline.npz")
    json_path = Path(out_json) if out_json is not None else (DEFAULT_REPORTS_DIR / f"{track_id}_min_curv_raceline.json")
    npz_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    np.savez_compressed(
        npz_path,
        track_id=np.array(str(track_id)),
        sign_convention=np.array("g0_lat_x100=(center-pos).right_kart; neg=LEFT(+right)_wall, pos=RIGHT(-right)_wall"),
        scheme_a_verified=np.array(True),
        n_frames=np.int32(n_nodes),
        ds_m=np.float32(center["ds_m"]),
        geom_lap_len_m=np.float32(center["geom_lap_len_m"]),
        route_lap_len_m=np.float32(route_lap_len),
        margin_m=np.float32(margin_m),
        arc_saved_m=np.float32(sol["arc_saved_m"]),
        arc_saved_2d_m=np.float32(sol["arc_saved_2d_m"]),
        center_arc_len_m=np.float32(sol["center_arc_len_3d_m"]),
        opt_arc_len_m=np.float32(sol["opt_arc_len_3d_m"]),
        curv_energy_reduction_pct=np.float32(sol["curv_energy_reduction_pct"]),
        # Route-progress uniform lookup arrays (indexed by `int((route_dist % route_lap_len_m) / route_lap_len_m * n_frames)`)
        opt_lat_m=opt_lat_route.astype(np.float32),
        opt_offset_left_m=opt_off_route.astype(np.float32),
        safe_left_m=safe_l_route.astype(np.float32),
        safe_right_m=safe_r_route.astype(np.float32),
        curv=curv_route.astype(np.float32),
        # Native geometric-arc-length arrays (for full geometric verification / visualization)
        geom_s_m=center["s_m"].astype(np.float32),
        geom_route_s_m=center["route_s_m"].astype(np.float32),
        geom_sec_id=center["sec_id"].astype(np.int32),
        geom_opt_lat_m=sol["opt_lat_m"].astype(np.float32),
        geom_opt_offset_left_m=sol["opt_offset_left_m"].astype(np.float32),
        geom_safe_left_m=walls["safe_left_m"].astype(np.float32),
        geom_safe_right_m=walls["safe_right_m"].astype(np.float32),
        geom_half_w_left_m=walls["half_w_left_m"].astype(np.float32),
        geom_half_w_right_m=walls["half_w_right_m"].astype(np.float32),
        geom_curv=sol["curv"].astype(np.float32),
        geom_center_curv=sol["center_curv"].astype(np.float32),
        center_xz=np.stack([center["cx"], center["cz"]], axis=-1).astype(np.float32),
        opt_xz=np.stack([sol["opt_x"], sol["opt_z"]], axis=-1).astype(np.float32),
        norm_rxz=np.stack([center["rx"], center["rz"]], axis=-1).astype(np.float32),
        # Per-section summary arrays (`0..n_sections-1`)
        sec_opt_lat_m=sec_opt_lat,
        sec_safe_left_m=sec_safe_l,
        sec_safe_right_m=sec_safe_r,
    )

    # Compute corner diagnostics for summary JSON (pure geometry, top sharpest bends)
    abs_cc = np.abs(sol["center_curv"])
    sharp_mask = abs_cc > 0.008
    # Check inner-wall alignment on sharp turns:
    # Left turn (`center_curv > 0`) should have `opt_offset_left_m > 0` (`opt_lat_m < 0`).
    # Right turn (`center_curv < 0`) should have `opt_offset_left_m < 0` (`opt_lat_m > 0`).
    if np.any(sharp_mask):
        apex_sign_match_pct = float(
            100.0 * np.mean((sol["center_curv"][sharp_mask] * sol["opt_offset_left_m"][sharp_mask]) > 0.0)
        )
    else:
        apex_sign_match_pct = 100.0

    # Strict wall clearance check across all frames
    left_clearance = walls["half_w_left_cons_m"] - sol["opt_offset_left_m"]
    right_clearance = walls["half_w_right_cons_m"] + sol["opt_offset_left_m"]
    min_wall_clearance_m = float(min(np.min(left_clearance), np.min(right_clearance)))
    bounds_violations = int(
        np.sum((sol["opt_offset_left_m"] > walls["safe_left_m"] + 1e-6) | (sol["opt_offset_left_m"] < -walls["safe_right_m"] - 1e-6))
    )

    # Per-key-section check (sec 27-28 narrow tunnel, sec 40-43 C3, sec 44-48 C6, sec 51-58 C5)
    key_sections: dict[str, dict[str, float]] = {}
    for label, s_lo, s_hi in [
        ("narrow_sec27_28", 27, 28),
        ("corner_sec40_43", 40, 43),
        ("corner_sec44_48", 44, 48),
        ("corner_sec51_58", 51, 58),
    ]:
        m = (sec_id >= s_lo) & (sec_id <= s_hi)
        if np.any(m):
            key_sections[label] = {
                "n_nodes": int(np.sum(m)),
                "min_hw_left_m": round(float(np.min(walls["half_w_left_cons_m"][m])), 2),
                "min_hw_right_m": round(float(np.min(walls["half_w_right_cons_m"][m])), 2),
                "min_clearance_m": round(float(min(np.min(left_clearance[m]), np.min(right_clearance[m]))), 2),
                "mean_opt_lat_m": round(float(np.mean(sol["opt_lat_m"][m])), 2),
                "max_abs_opt_lat_m": round(float(np.max(np.abs(sol["opt_lat_m"][m]))), 2),
                "mean_center_curv": round(float(np.mean(sol["center_curv"][m])), 5),
            }

    elapsed_s = time.perf_counter() - t0
    summary = {
        "schema": "v210_min_curv_raceline_v1",
        "scheme_a_verified": True,
        "pure_geometry_only": True,
        "track_id": str(track_id),
        "asset_dir": str(ad),
        "npz_path": str(npz_path),
        "sign_convention": "opt_lat_m == g0_lat * 100.0 == (center - pos) dot right_kart (neg=LEFT/+right inner wall, pos=RIGHT/-right inner wall)",
        "n_frames": n_nodes,
        "n_sections": n_secs,
        "ds_m": round(float(center["ds_m"]), 3),
        "margin_m": round(float(margin_m), 3),
        "route_lap_len_m": round(route_lap_len, 2),
        "center_arc_len_3d_m": round(float(sol["center_arc_len_3d_m"]), 2),
        "opt_arc_len_3d_m": round(float(sol["opt_arc_len_3d_m"]), 2),
        "arc_saved_m": round(float(sol["arc_saved_m"]), 2),
        "arc_saved_2d_m": round(float(sol["arc_saved_2d_m"]), 2),
        "center_curv_energy": round(float(sol["center_curv_energy"]), 5),
        "opt_curv_energy": round(float(sol["opt_curv_energy"]), 5),
        "curv_energy_reduction_pct": round(float(sol["curv_energy_reduction_pct"]), 2),
        "min_wall_clearance_m": round(min_wall_clearance_m, 3),
        "bounds_violations": bounds_violations,
        "sharp_turn_inner_apex_match_pct": round(apex_sign_match_pct, 2),
        "opt_lat_min_m": round(float(np.min(sol["opt_lat_m"])), 2),
        "opt_lat_max_m": round(float(np.max(sol["opt_lat_m"])), 2),
        "opt_lat_rms_m": round(float(np.sqrt(np.mean(sol["opt_lat_m"] ** 2))), 2),
        "iters_run": int(sol["iters_run"]),
        "build_wall_s": round(elapsed_s, 3),
        "key_sections": key_sections,
    }
    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return summary


# ---------------------------------------------------------------------------
# Lightweight Zero-Overhead RL Runtime Lookup & Alignment Bonus Helpers
# ---------------------------------------------------------------------------
def load_min_curv_raceline(path: str | Path, *, device: Any = None) -> dict[str, Any]:
    """Load precomputed `*_min_curv_raceline.npz` into NumPy arrays (or Torch tensors if `device` given)."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Min-curv raceline file not found: {p}")
    with np.load(p, allow_pickle=False) as z:
        out: dict[str, Any] = {
            "track_id": str(z["track_id"].item()) if "track_id" in z else "",
            "n_frames": int(z["n_frames"].item()) if "n_frames" in z else int(z["opt_lat_m"].shape[0]),
            "route_lap_len_m": float(z["route_lap_len_m"].item()) if "route_lap_len_m" in z else float(z["geom_lap_len_m"].item()),
            "geom_lap_len_m": float(z["geom_lap_len_m"].item()) if "geom_lap_len_m" in z else 0.0,
            "margin_m": float(z["margin_m"].item()) if "margin_m" in z else 2.2,
            "arc_saved_m": float(z["arc_saved_m"].item()) if "arc_saved_m" in z else 0.0,
            "opt_lat_m": np.asarray(z["opt_lat_m"], dtype=np.float32),
            "safe_left_m": np.asarray(z["safe_left_m"], dtype=np.float32),
            "safe_right_m": np.asarray(z["safe_right_m"], dtype=np.float32),
            "curv": np.asarray(z["curv"], dtype=np.float32),
            "sec_opt_lat_m": np.asarray(z["sec_opt_lat_m"], dtype=np.float32) if "sec_opt_lat_m" in z else None,
        }
    if device is not None:
        import torch  # noqa: PLC0415

        for k in ("opt_lat_m", "safe_left_m", "safe_right_m", "curv", "sec_opt_lat_m"):
            if out[k] is not None:
                out[k] = torch.as_tensor(out[k], dtype=torch.float32, device=device)
    return out


def lookup_raceline_frame_idx(route_dist_m: Any, lap_len_m: float, n_frames: int) -> Any:
    """Map continuous `route_dist_m` (NumPy or Torch) to cyclic `frame_idx in [0, n_frames - 1]`."""
    n = max(1, int(n_frames))
    ll_f32 = float(np.float32(max(1e-6, float(lap_len_m))))
    if type(route_dist_m).__module__.startswith("torch"):
        import torch  # noqa: PLC0415

        r_t = route_dist_m.to(torch.float32)
        frac = torch.remainder(r_t, ll_f32) / ll_f32
        return torch.remainder((frac * float(n)).to(torch.long), n)
    arr = np.asarray(route_dist_m, dtype=np.float32)
    ll_np = np.float32(ll_f32)
    frac = np.mod(arr, ll_np) / ll_np
    return np.mod((frac * np.float32(n)).astype(np.int64), n)


def compute_raceline_align_bonus(
    frame_idx: Any,
    lat_m: Any,
    dp: Any,
    opt_lat_m: Any,
    coef: float = 0.015,
    band_m: float = 5.0,
) -> Any:
    """Zero-cheat gentle alignment bonus when `dp > 0` and kart tracks `opt_lat_m` within `band_m`.

    Formula: `coef * max(dp, 0) * max(0, 1 - |lat_m - opt_lat_m[frame_idx % N]| / band_m)`.
    Supports BOTH PyTorch tensors (staying 100% on-device with zero D2H sync) AND NumPy arrays!
    """
    c = float(coef)
    b = max(1e-6, float(band_m))
    is_torch = (
        type(lat_m).__module__.startswith("torch")
        or type(dp).__module__.startswith("torch")
        or type(opt_lat_m).__module__.startswith("torch")
    )
    if is_torch:
        import torch  # noqa: PLC0415

        lat_t = lat_m if type(lat_m).__module__.startswith("torch") else torch.as_tensor(lat_m, dtype=torch.float32)
        dev = lat_t.device
        dp_t = dp.to(device=dev, dtype=lat_t.dtype) if type(dp).__module__.startswith("torch") else torch.as_tensor(dp, dtype=lat_t.dtype, device=dev)
        if c <= 0.0:
            return torch.zeros_like(lat_t)
        opt_t = opt_lat_m.to(device=dev, dtype=lat_t.dtype) if type(opt_lat_m).__module__.startswith("torch") else torch.as_tensor(opt_lat_m, dtype=lat_t.dtype, device=dev)
        n = int(opt_t.shape[0])
        if n <= 0:
            return torch.zeros_like(lat_t)
        idx_t = frame_idx.to(device=dev, dtype=torch.long) if type(frame_idx).__module__.startswith("torch") else torch.as_tensor(frame_idx, dtype=torch.long, device=dev)
        idx_t = torch.remainder(idx_t, n)
        tgt = opt_t.index_select(0, idx_t.reshape(-1)).reshape(idx_t.shape)
        align = (1.0 - (lat_t - tgt).abs() / b).clamp_min(0.0)
        return (c * dp_t.clamp_min(0.0) * align).to(lat_t.dtype)

    lat_a = np.asarray(lat_m, dtype=np.float32)
    dp_a = np.asarray(dp, dtype=np.float32)
    if c <= 0.0:
        return np.zeros_like(lat_a, dtype=np.float32)
    opt_a = np.asarray(opt_lat_m, dtype=np.float32)
    n = int(opt_a.shape[0])
    if n <= 0:
        return np.zeros_like(lat_a, dtype=np.float32)
    idx_a = np.mod(np.asarray(frame_idx, dtype=np.int64), n)
    tgt = opt_a[idx_a]
    align = np.maximum(0.0, 1.0 - np.abs(lat_a - tgt) / b)
    return (c * np.maximum(0.0, dp_a) * align).astype(np.float32)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build 100% pure-geometry TUMFTM min-curvature closed-loop raceline.")
    p.add_argument("--track", type=str, default="village_R01")
    p.add_argument("--asset-dir", type=str, default="")
    p.add_argument("--out-npz", type=str, default="")
    p.add_argument("--out-json", type=str, default="")
    p.add_argument("--ds-m", type=float, default=5.0)
    p.add_argument("--margin-m", type=float, default=2.2)
    p.add_argument("--w-curv", type=float, default=220.0)
    p.add_argument("--w-len", type=float, default=1.0)
    p.add_argument("--w-reg", type=float, default=0.08)
    p.add_argument("--max-iters", type=int, default=6000)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    summary = build_and_save_raceline(
        track_id=args.track,
        asset_dir=args.asset_dir or None,
        out_npz=args.out_npz or None,
        out_json=args.out_json or None,
        ds_target_m=args.ds_m,
        margin_m=args.margin_m,
        w_curv=args.w_curv,
        w_len=args.w_len,
        w_reg=args.w_reg,
        max_iters=args.max_iters,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
