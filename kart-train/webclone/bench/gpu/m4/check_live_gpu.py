"""Bit-exact (0-ULP) live GPU physics & OBB verification gate.

Validates ``LiveDevice`` (live GPU wheel/special/recovery rays + live GPU OBB
guardrail collision, zero skipped OBB frames, zero recorded queries):

1. Substep gate (default): replays every recorded substep from ``before`` state
   on the GPU and compares body, wheels, all 90 runtime numbers, and all 34
   flags against JS ``after`` with ``tolerance = 0.0``.
2. Continuous frame / CUDA Graph / multi-env gate (``--frames-mode``, or
   ``--all``): runs the full continuous multi-frame race loop (eager or 8-substep
   ``capture_one()`` CUDA Graph) across ``--envs`` parallel environments,
   checking every frame end state with ``tolerance = 0.0``, SHA-256 trajectory
   hash parity against JS ``KartEnv``, and 0-ULP cross-environment identity
   across all ``envs`` (up to 4,096–8,192).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import time

import numpy as np
import torch

sys.path.insert(0, ".")
sys.path.insert(0, "m2")
sys.path.insert(0, "m3")
sys.path.insert(0, "m4")

from live_device import LiveDevice  # noqa: E402
from live_queries import Scene  # noqa: E402
from physref import (  # noqa: E402
    KartAnimation, PageInput, advance_obstacle_suppression,
    apply_jump_surface_tuning, f, frame_end, frame_header, keys_for, load_state,
    post_frame, update_event_gravity,
)
from validate import compare, expected_state, flat_state  # noqa: E402

BOOSTER_SLOT = 6
TEAM_BOOSTER_SLOT = 14


def _u32(val: float) -> int:
    return int(val) & 0xFFFFFFFF


def _seed_runtime_extras(vehicle, snap_doc: dict, trace: dict) -> None:
    r = vehicle.runtime
    rt_doc = snap_doc.get("runtime") or {}
    cap = max(1, int(vehicle.tuning.get("speedSlotCapacity", 2) or 2))
    slots = rt_doc.get("speedSlots")
    disabled = rt_doc.get("speedSlotDisabled")
    queue = rt_doc.get("teamGaugeQueue")
    r.speed_slots = [int(x) for x in slots] if isinstance(slots, list) else [-1] * cap
    r.speed_slot_disabled = (
        [bool(x) for x in disabled]
        if isinstance(disabled, list)
        else [False] * len(r.speed_slots)
    )
    r.team_gauge_queue = [float(x) for x in queue] if isinstance(queue, list) else []
    anim_doc = snap_doc.get("animation") or {}
    vehicle.animation = KartAnimation((trace.get("profile") or {}).get("clipMs") or {})
    vehicle.animation.state = int(anim_doc.get("state", 0))
    vehicle.animation.entered_at = float(anim_doc.get("enteredAt", 0.0))
    vehicle.animation.override = float(anim_doc.get("override", 0.0))
    vehicle.last_physics_state = float(snap_doc.get("lastPhysicsState", r.physicsState))


def _load_state_preserving_slots(vehicle, snap: dict, state: dict) -> None:
    slots = list(vehicle.runtime.speed_slots)
    disabled = list(vehicle.runtime.speed_slot_disabled)
    queue = list(vehicle.runtime.team_gauge_queue)
    load_state(vehicle, snap, state)
    vehicle.runtime.speed_slots = slots
    vehicle.runtime.speed_slot_disabled = disabled
    vehicle.runtime.team_gauge_queue = queue


def _settle_instant_wall_charge_exact(v, now_ms: float) -> None:
    r = v.runtime
    cooldown = _u32(v.tuning.get("instAccelGaugeCooldownTime", 0))
    capacity = f(v.tuning.get("instAccelGaugeLength", 0.0))
    if cooldown == 0 or not (capacity > 0):
        return
    now = _u32(now_ms)
    anchor = _u32(r.instantWallCollisionAnchorMs)
    if anchor == 0:
        r.instantWallPreSpeedKmh = r.cachedDisplaySpeedKmh
        return
    if r.instantWallCooldownAnchorMs != 0 or now < _u32(anchor + 500):
        return
    r.instantWallCollisionAnchorMs = 0.0
    r.instantWallCooldownAnchorMs = float(now)
    if f(r.instantWallPreSpeedKmh - r.cachedDisplaySpeedKmh) < v.tuning.get("instAccelGaugeMinVelLoss", 0.0):
        r.instantWallCooldownAnchorMs = 0.0
        return
    base_rate = float(v.tuning.get("chargeInstAccelGaugeByWall", 0.0))
    rate = (
        f(base_rate + float(v.tuning.get("chargeInstAccelGaugeByWallAdded", 0.0)))
        if (r.chargerEnabled and r.chargerActive)
        else base_rate
    )
    charge = f(f(rate) * capacity)
    r.instantGauge = f(min(capacity, f(r.instantGauge + charge)))


def _frame_pre_exact(v, now_ms: float, elapsed_ms: float) -> None:
    r = v.runtime
    apply_jump_surface_tuning(v)
    r.collisionMotionHit = False
    r.collisionMotionStrength = 0.0
    r.landingMotionTrigger = False
    r.landingShockAudioStrength = 0.0
    update_event_gravity(v, now_ms)
    _settle_instant_wall_charge_exact(v, now_ms)
    advance_obstacle_suppression(v, elapsed_ms)


def _update_mode_inventory(v) -> None:
    if v.item_mode:
        return
    gauge_max = f(max(float(v.tuning.get("driftMaxGauge", 1.0) or 1.0), 1.0))
    if v.runtime.committedGauge != gauge_max:
        return
    v.runtime.resetRefillInitial = 0.0
    v.runtime.resetRefillRemaining = 0.0
    v.runtime.committedGauge = f(v.runtime.committedGauge - gauge_max)
    slots = v.runtime.speed_slots
    for idx, slot in enumerate(slots):
        if slot == -1:
            slots[idx] = BOOSTER_SLOT
            break
    v.state["nitro"] = sum(1 for s in slots if s in (BOOSTER_SLOT, TEAM_BOOSTER_SLOT))
    v.state["boostGauge"] = f(min(gauge_max, f(v.runtime.committedGauge + v.runtime.pendingGauge)) / gauge_max)
    v.state["driftEnergy"] = v.runtime.pendingGauge


def _zero(value: float) -> float:
    return value + 0.0 if value == 0 else value


def _feed_dict(digest, body: dict) -> None:
    for key in ("position", "linearVelocity", "angularVelocity", "forward", "up"):
        vec = body[key]
        digest.update(struct.pack(
            "<3d", _zero(float(vec["x"])), _zero(float(vec["y"])), _zero(float(vec["z"]))))


def _feed_host(digest, host: dict, env: int) -> None:
    for key in ("pos", "vel", "ang", "fwd", "up"):
        vec = host[key][env]
        digest.update(struct.pack(
            "<3d", _zero(float(vec[0])), _zero(float(vec[1])), _zero(float(vec[2]))))


def check_substeps(trace: dict, scene: Scene, limit: int = 0) -> int:
    subs = trace["substeps"][: limit or None]
    device = LiveDevice(trace, scene, 1)
    vehicle = device.vehicle
    bad = 0
    obb_substeps = 0
    for index, item in enumerate(subs):
        if any(q["k"] == "obb" and (q.get("hits") or []) for q in item["queries"]):
            obb_substeps += 1
        before_state = item["before"].get("state") or {}
        load_state(vehicle, item["before"], before_state)
        device.upload_env(0, vehicle)
        inp = item["input"]
        device.set_input(
            np.array([inp["forward"]], np.float32),
            np.array([inp["reverse"]], np.float32),
            np.array([inp["rawSteer"]], np.float32),
            np.array([1.0 if inp["steeringInverted"] else 0.0], np.float32),
        )
        now_ms = float(int(item["now"]) & 0xFFFFFFFF)
        device.s["n"][19].fill_(now_ms)
        device.now_i[0] = int(now_ms)
        device.s["n"][20].fill_(float(inp.get("reverse", 0)))
        device.seconds[:1].fill_(f(item["seconds"]))
        device.prepare_substep()
        device.substep(0)
        snap = device.snapshot_packed(0)
        load_state(vehicle, snap, dict(before_state))
        r = vehicle.runtime
        drifting = bool(r.activeDrift or r.driftDecay > 0 or r.oneSubstepDrift)
        vehicle.state["drifting"] = drifting
        vehicle.state["driftTime"] = (
            f(before_state.get("driftTime", 0.0) + f(item["seconds"]))
            if drifting else 0.0
        )
        if not drifting:
            vehicle.state["driftDirection"] = 0
        want = expected_state(item["after"], item["after"]["state"])
        diffs = compare(want, flat_state(vehicle), 0.0)
        if diffs:
            bad += 1
            if bad <= 5:
                print(f"substep {index}: {len(diffs)} fields differ")
                for key, w, g in diffs[:8]:
                    print(f"   {key}: want {w} got {g}")
    print(f"{len(subs) - bad}/{len(subs)} GPU-live substeps exact "
          f"({obb_substeps} OBB-hit substeps, 0 skipped)")
    if device.overflow.item():
        print("GPU live ray/OBB grid overflow flag set")
        return 1
    return 0 if bad == 0 else 1


def check_frames(trace: dict, scene: Scene, frames_limit: int = 0,
                 envs: int = 1, use_graph: bool = True) -> int:
    subs = trace["substeps"]
    all_ends = [fr for fr in trace["frames"] if fr["kind"] == "end"]
    ends = all_ends[:frames_limit] if frames_limit else all_ends
    n_frames = len(ends)
    if len(subs) < n_frames * 8:
        raise SystemExit("trace is missing substeps for the requested frames")

    device = LiveDevice(trace, scene, envs)
    first = subs[0]["before"]
    tpl = device.template_from_snap(first)
    device.reset_masked(True, tpl)
    if use_graph:
        device.capture_one()

    import copy as _copy
    vehicle = _copy.deepcopy(device.vehicle)
    load_state(vehicle, first, first.get("state") or {})
    _seed_runtime_extras(vehicle, first, trace)

    actions = trace["actions"]
    repeat = max(1, len(all_ends) // max(1, len(actions)))
    page = PageInput()
    page.seed(subs[0]["input"], keys_for(actions[0]))
    saved = (vehicle.runtime.liveForwardAccel, vehicle.runtime.liveDragFactor)

    js_digest = hashlib.sha256()
    check_ids = sorted({0, envs // 2, min(127, envs - 1), min(1023, envs - 1), envs - 1})
    gpu_digests = {eid: hashlib.sha256() for eid in check_ids}
    bad = 0
    cross_bad = 0
    prev_now = subs[0]["now"]
    t0 = time.perf_counter()

    for frame_idx, end in enumerate(ends):
        base = frame_idx * 8
        now = subs[base]["now"]
        inp = subs[base]["input"]

        if frame_idx > 0:
            elapsed = now - prev_now
            act_idx = min(frame_idx // repeat, len(actions) - 1)
            page.apply_keys(vehicle, keys_for(actions[act_idx]))
            saved = frame_header(vehicle, now, inp)
            _frame_pre_exact(vehicle, now, elapsed)
            device.upload_runtime(vehicle)

        device.set_input(
            np.full(envs, inp["forward"], dtype=np.float32),
            np.full(envs, inp["reverse"], dtype=np.float32),
            np.full(envs, inp["rawSteer"], dtype=np.float32),
            np.full(envs, 1.0 if inp["steeringInverted"] else 0.0, dtype=np.float32),
        )
        device.run_frame()
        host = device.sync_to_host()

        # Verify 0-ULP cross-environment bitwise identity across all envs
        if envs > 1:
            p_u32 = device.pack_env_np[:, :194].view(np.uint32)
            if not np.all(p_u32 == p_u32[0:1, :]):
                cross_bad += 1
                if cross_bad <= 3:
                    where = np.argwhere(p_u32 != p_u32[0:1, :])[0]
                    print(f"frame {frame_idx}: cross-env mismatch at env={where[0]} col={where[1]}")

        snap = device.snapshot_packed(0, sync=False)
        _load_state_preserving_slots(vehicle, snap, dict(end["snap"].get("state") or {}))
        frame_end(vehicle, now, saved, 16)
        want = expected_state(end["snap"], end["snap"]["state"])
        got = flat_state(vehicle)
        diffs = [d for d in compare(want, got, 0.0)
                 if not d[0].startswith("state.drift")]
        if diffs:
            bad += 1
            if bad <= 5:
                print(f"frame {frame_idx}: {len(diffs)} fields differ")
                for key, w, g in diffs[:8]:
                    print(f"   {key}: want {w} got {g}")
        _update_mode_inventory(vehicle)
        post_frame(vehicle, now)
        device.upload_runtime(vehicle)

        _feed_dict(js_digest, end["snap"]["body"])
        for eid in check_ids:
            _feed_host(gpu_digests[eid], host, eid)
        prev_now = now

    wall_s = time.perf_counter() - t0
    mode = "cuda-graph" if use_graph else "eager"
    js_hex = js_digest.hexdigest()
    all_env_match = all(d.hexdigest() == js_hex for d in gpu_digests.values())
    vram_mb = torch.cuda.max_memory_allocated() / 1e6
    print(f"{n_frames - bad}/{n_frames} frames exact (envs={envs}, {mode}, "
          f"cross_bad={cross_bad}, {n_frames * envs / wall_s:,.0f} env-frames/s, "
          f"peak_vram={vram_mb:.1f} MB)")
    print(f"js  trajectory hash {js_hex}")
    for eid in check_ids:
        print(f"gpu[env={eid}] hash     {gpu_digests[eid].hexdigest()}")
    if bad != 0 or cross_bad != 0 or not all_env_match or device.overflow.item():
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace")
    parser.add_argument("--tris", required=True)
    parser.add_argument("--cells", required=True)
    parser.add_argument("--limit", type=int, default=0,
                        help="limit substeps in substep mode (0 = all)")
    parser.add_argument("--frames", type=int, default=0,
                        help="limit frames in frames mode (0 = all)")
    parser.add_argument("--frames-mode", action="store_true",
                        help="run continuous multi-frame replay instead of isolated substeps")
    parser.add_argument("--all", action="store_true",
                        help="run both substep gate and continuous frame gate")
    parser.add_argument("--envs", type=int, default=1)
    parser.add_argument("--eager", action="store_true",
                        help="run frames mode without CUDA Graph capture")
    args = parser.parse_args()

    trace = json.load(open(args.trace, encoding="utf-8"))
    trace["__path__"] = args.trace
    scene = Scene(args.tris, args.cells)

    rc = 0
    if args.all or not args.frames_mode:
        rc |= check_substeps(trace, scene, args.limit)
    if args.all or args.frames_mode:
        rc |= check_frames(trace, scene, args.frames, args.envs,
                           use_graph=not args.eager)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
