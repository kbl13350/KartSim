"""Batch the observation lidar across environments.

The scalar ``RlEnv._observe_rays_one`` marches eleven rays per environment with
one grid query per step.  This module performs the same march with all
environments' rays in shared numpy batches; ``RayGrid.query_many`` keeps the
float32 semantics of ``query_best``.
"""

from __future__ import annotations

import numpy as np

from rl_ref import RAY_COS, RAY_RANGE, RAY_SIN, RAY_STEPS


def observe_rays_batch(refs, grid) -> None:
    envs = len(refs)
    rays = len(RAY_COS)
    infos = [ref._observe_info for ref in refs]
    p = np.array([[i["p"].x, i["p"].y, i["p"].z] for i in infos], np.float64)
    fx = np.array([i["fx"] for i in infos], np.float64)
    fz = np.array([i["fz"] for i in infos], np.float64)
    rx = np.array([i["rx"] for i in infos], np.float64)
    rz = np.array([i["rz"] for i in infos], np.float64)
    ground = np.array([i["ground"] for i in infos], np.float64)

    cos = np.asarray(RAY_COS, np.float64)
    sin = np.asarray(RAY_SIN, np.float64)
    ray_range = np.asarray(RAY_RANGE, np.float64)
    dx = fx[:, None] * cos + rx[:, None] * sin
    dz = fz[:, None] * cos + rz[:, None] * sin
    x = np.broadcast_to(p[:, None, 0], (envs, rays)).copy()
    z = np.broadcast_to(p[:, None, 2], (envs, rays)).copy()
    y = np.broadcast_to(ground[:, None], (envs, rays)).copy()
    dist = np.zeros((envs, rays), np.float64)
    hit = np.broadcast_to(ray_range, (envs, rays)).copy()
    drop = np.zeros((envs, rays), np.float64)
    active = np.ones((envs, rays), bool)

    for step in RAY_STEPS:
        act = active & (dist < ray_range)
        if not act.any():
            break
        ids = np.nonzero(act.ravel())[0]
        nx = x + dx * step
        nz = z + dz * step
        frac = grid.query_many(
            np.stack([nx.ravel()[ids], y.ravel()[ids] + 3.0, nz.ravel()[ids]], 1),
            np.broadcast_to(np.array((0.0, -7.0, 0.0)), (ids.size, 3)), False)
        floor_ok = frac <= 1

        # --- floor probe missed: look for a horizontal wall ---------------
        ia = ids[~floor_ok]
        if ia.size:
            wall = grid.query_many(
                np.stack([x.ravel()[ia], y.ravel()[ia] + 0.6, z.ravel()[ia]], 1),
                np.stack([nx.ravel()[ia] - x.ravel()[ia], np.zeros(ia.size),
                          nz.ravel()[ia] - z.ravel()[ia]], 1), True)
            wall_hit = wall <= 1
            done = ia[wall_hit]
            if done.size:
                hit.ravel()[done] = dist.ravel()[done] + step * wall[wall_hit]
                active.ravel()[done] = False
            ib = ia[~wall_hit]
            if ib.size:
                lo = np.zeros(ib.size, np.float64)
                hi = np.ones(ib.size, np.float64)
                for _ in range(3):
                    mid = (lo + hi) / 2.0
                    probe = grid.query_many(
                        np.stack([x.ravel()[ib] + dx.ravel()[ib] * step * mid,
                                  y.ravel()[ib] + 3.0,
                                  z.ravel()[ib] + dz.ravel()[ib] * step * mid], 1),
                        np.broadcast_to(np.array((0.0, -7.0, 0.0)), (ib.size, 3)),
                        False)
                    ok = probe <= 1
                    lo = np.where(ok, mid, lo)
                    hi = np.where(ok, hi, mid)
                hit.ravel()[ib] = dist.ravel()[ib] + step * lo
                drop.ravel()[ib] = 1.0
                active.ravel()[ib] = False

        # --- floor probe hit: follow the surface, check the wall ----------
        ib = ids[floor_ok]
        if ib.size:
            ny = y.ravel()[ib] + 3.0 - 7.0 * frac[floor_ok]
            wall = grid.query_many(
                np.stack([x.ravel()[ib], y.ravel()[ib] + 0.6, z.ravel()[ib]], 1),
                np.stack([nx.ravel()[ib] - x.ravel()[ib],
                          ny - y.ravel()[ib],
                          nz.ravel()[ib] - z.ravel()[ib]], 1), True)
            wall_hit = wall <= 1
            done = ib[wall_hit]
            if done.size:
                hit.ravel()[done] = dist.ravel()[done] + step * wall[wall_hit]
                active.ravel()[done] = False
            cont = ib[~wall_hit]
            if cont.size:
                x.ravel()[cont] = nx.ravel()[cont]
                z.ravel()[cont] = nz.ravel()[cont]
                y.ravel()[cont] = ny[~wall_hit]
                dist.ravel()[cont] = dist.ravel()[cont] + step

    for i, ref in enumerate(refs):
        base = infos[i]["base"]
        ref.obs[base:base + rays] = np.minimum(hit[i], ray_range) / 80.0
        ref.obs[base + rays:base + 2 * rays] = drop[i]
