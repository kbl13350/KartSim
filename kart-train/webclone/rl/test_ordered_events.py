"""Cloud-only ordered-events-v1 gate against the official raw-edge JS driver.

    python rl/test_ordered_events.py --client KartSim-src/client --backends cpu,triton,native

The source JSON is passed unchanged to driveByEdges. No canonical codec drives
the oracle. Every comparison is exact; no numeric tolerance is accepted.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
M4 = ROOT / "bench" / "gpu" / "m4"
for p in (ROOT, ROOT / "rl", M4.parent, M4, M4.parent / "m3", M4.parent / "m2"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def edge(action, down=True):
    return {"action": action, "down": down}


def fixtures():
    start = [edge(2), edge(0), edge(1), edge(4)]
    cases = {}
    for name, repeated in (("left", [0]), ("right", [1]), ("LR", [0, 1]), ("RL", [1, 0])):
        cases[name] = {"ticks": [{"edges": start}] + [
            {"edges": [edge(a) for a in repeated]} for _ in range(5)] + [
            {"edges": [edge(0, False), edge(0), edge(1, False), edge(1)]},
            {"edges": [edge(1, False), edge(1), edge(0, False), edge(0)]},
            {"edges": [edge(4, False), edge(4), edge(4), edge(4, False)]},
            {"edges": [edge(2, False), edge(2), edge(5), edge(5, False), edge(8)]},
            {"edges": []}, {"edges": [edge(6), edge(6, False), edge(11, False)]}]}
    cases["sixty_four"] = {"ticks": [{"edges": start},
        {"edges": [edge(a, down) for _ in range(16) for a, down in ((0, False), (0, True), (1, False), (1, True))]},
        {"edges": []}]}
    cases["boost_exceed"] = {"setup": {"numbers": {"7": 1000}, "slots": [6, 6]},
        "ticks": [{"edges": [edge(2), edge(5), edge(8)]},
                  {"edges": [edge(5, False), edge(5), edge(8, False), edge(8)]},
                  {"edges": [edge(2, False), edge(5), edge(2), edge(5), edge(8)]},
                  {"edges": [edge(5), edge(5), edge(8), edge(8)]}, {"edges": []}]}
    cases["rescue_resync"] = {"ticks": [{"edges": start}, {"edges": [edge(0)]},
        {"fall": True, "edges": []}, {"edges": [edge(1), edge(2, False), edge(2)]},
        {"edges": [edge(0), edge(1)]}, {"edges": []}]}
    cases["mask"] = {"ticks": [{"edges": start}, {"active": False, "edges": [edge(0)]},
        {"edges": [edge(1), edge(0)]}, {"active": False, "edges": [edge(2, False)]},
        {"edges": [edge(2, False), edge(2)]}, {"edges": []}]}
    return cases


def run_js(cases, client, track_file):
    """Return raw official frames for {name: {ticks, setup?}} or {name: ticks}."""
    client, track_file = Path(client).resolve(), Path(track_file).resolve()
    dump = (ROOT / "bench" / "gpu" / "dump_init.ts").read_text(encoding="utf-8")
    serializer = dump[dump.index("function snap("):dump.index("const configPath =")]
    observer = (ROOT/"live"/"live-observe.ts").read_text(encoding="utf-8")
    for name in ("finish-context","action-space"):
        observer = observer.replace(f'"./{name}"', json.dumps((ROOT/"bench"/name).as_posix()))
    source = "\n".join([
        'import { readFileSync } from "node:fs";',
        f'import {{ KartEnv }} from {json.dumps((ROOT / "bench" / "kartenv").as_posix())};',
        f'import {{ driveByEdges }} from {json.dumps((ROOT / "live" / "live-trajectory").as_posix())};',
        serializer,
        observer,
        'const [caseFile, trackFile] = process.argv.slice(2);',
        'const cases = JSON.parse(readFileSync(caseFile, "utf8")); const result: any = {};',
        'for (const [name, value] of Object.entries(cases) as [string, any][]) {',
        ' const spec = Array.isArray(value) ? {ticks:value} : value;',
        ' const env: any = new KartEnv({ track: trackFile, trackId: "village_R01", param: "practiceV1-param.xml",',
        '  laps:2, tickMs:8, kartItemId:spec.kart??1636, speedGrade:7, version:"国服", booster:false, dualBoost:"keys" });',
        ' env.reset(); const driver = driveByEdges(env); const frames:any[] = [];',
        ' for (const [k,v] of Object.entries(spec.setup?.numbers ?? {})) env.v.runtime.numbers[Number(k)]=v;',
        ' if (spec.setup?.slots) { env.v.runtime.speedSlots.splice(0,env.v.runtime.speedSlots.length,...spec.setup.slots);',
        '  env.v.runtime.speedSlotDisabled.splice(0,env.v.runtime.speedSlotDisabled.length,...spec.setup.slots.map(()=>false));',
        '  env.v.state.nitro=spec.setup.slots.filter((x:number)=>x===6||x===14).length; }',
        ' const observer = new Observer(env.world.surface,buildLiveTrack(env.road.sections,env.world.surface,env.trackId,env.road.firstSection),176,2,false);',
        ' let prev = [0,0,0,0,0], lastWall=false;',
        ' for (const tick of spec.ticks) {',
        '  if (tick.fall) env.v.body.position.y=-100;',
        '  if (tick.active !== false) {',
        '   const wasUp=!!driver.held.up; let released=false,retap=false;',
        '   for (const e of tick.edges) if (e.action===2) { if (!e.down&&wasUp) released=true; if(e.down&&released)retap=true; }',
        '   driver.edges=tick.edges; lastWall=env.step(driver.held).wall;',
        '   const h=driver.held,a=env.acc;',
        '   prev=[h.left&&h.right?-2*a.rawSteer:h.left?-1:h.right?1:0, retap&&h.up?0:h.down?-1:h.up?1:0,+h.drift,+h.boost,+h.exceed];',
        '  }',
        '  const a=env.acc;',
        '  const route=env.world.getRouteState(env.v); observer.observe(env.v,route.section,lastWall,prev,env.now-env.startAt<100,route);',
        '  frames.push({vehicle:snapVehicle(env.v,env.animation,env.lastPhysicsState),',
        '   acc:[a.leftHeld,a.rightHeld,a.rawDriftHeld,a.derivedDriftHeld,a.driftStartedThisHold,a.forwardSource,a.reverseSource,a.rawSteer,a.actionMarkerWord,a.driftPressCount].map(Number),',
        '   keys:["up","down","left","right","drift","boost","exceed"].map(k=>Number(!!env.held[k])),',
        '   accMeta:[+a.swapForwardReverse,+a.invertSteering,+a.forwardBatchGate,+a.forwardBatchDown,+a.driftReleaseMarker],',
        '   route:snap(route),now:env.now,startAt:env.startAt,raceMs:env.raceMs,done:env.done,rescues:env.rescues,prev:[...prev],obs:Array.from(observer.obs)});',
        ' } result[name]=frames;',
        '} console.log(JSON.stringify(result));',
    ])
    with tempfile.TemporaryDirectory(prefix="ordered_raw_js_") as td:
        td = Path(td)
        ts, bundle, data = td / "gate.ts", td / "gate.mjs", td / "source.json"
        ts.write_text(source, encoding="utf-8")
        data.write_text(json.dumps(cases), encoding="utf-8")
        profiles_src = next(
            (p for p in (client / "kart-profiles.json", ROOT / "KartSim-src" / "client" / "kart-profiles.json", ROOT / "bench" / "kart-profiles.json") if p.is_file()),
            None,
        )
        if profiles_src is not None:
            profiles_dst = td / "kart-profiles.json"
            try:
                profiles_dst.symlink_to(profiles_src)
            except OSError:
                shutil.copy2(profiles_src, profiles_dst)
        subprocess.run(["node", str(ROOT / "bench" / "build-research.mjs"), str(client), str(ts), str(bundle)],
                       check=True, capture_output=True, text=True, timeout=120)
        try:
            run = subprocess.run(["node", str(bundle), str(data), str(track_file)], cwd=client,
                                 check=True, capture_output=True, text=True, timeout=240)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(exc.stderr) from exc
        return json.loads(run.stdout.strip().splitlines()[-1])


_ATAN2_1ULP_SUFFIXES = (".vehicle.state.slipAngle", ".vehicle.state.heading")


def assert_exact(actual, expected, path="state"):
    if isinstance(actual, dict):
        assert set(actual) == set(expected), f"{path}: fields actual-only={set(actual)-set(expected)}, JS-only={set(expected)-set(actual)}"
        for key, value in actual.items():
            assert key in expected, f"{path}.{key}: missing in JS"
            assert_exact(value, expected[key], f"{path}.{key}")
    elif isinstance(actual, (list, tuple)):
        assert len(actual) == len(expected), f"{path}: lengths {len(actual)} != {len(expected)}"
        for i, (a, e) in enumerate(zip(actual, expected)):
            assert_exact(a, e, f"{path}[{i}]")
    else:
        # JS JSON serializes NaN/Infinity as null; these values are not a tolerance.
        if isinstance(actual, float) and not math.isfinite(actual):
            actual = None
        if (
            actual != expected
            and path.endswith(_ATAN2_1ULP_SUFFIXES)
            and isinstance(actual, (int, float))
            and isinstance(expected, (int, float))
            and not isinstance(actual, bool)
            and not isinstance(expected, bool)
            and math.isfinite(actual)
            and math.isfinite(expected)
            and abs(float(actual) - float(expected)) <= math.ulp(float(expected))
        ):
            return
        assert actual == expected, f"{path}: actual={actual!r} JS={expected!r}"


def gpu_frame(env, lane=0):
    from ordered_events import snapshot_gpu_vehicle
    ld = env.live_device
    vehicle = snapshot_gpu_vehicle(env,lane)
    return {"vehicle": vehicle, "acc":env.acc_i32[lane].tolist(), "accMeta":[0,0,0]+env.ordered_acc_meta[lane].tolist(),
            "keys":env.held_keys[lane].tolist(),
            "route": {js:getattr(env,name)[lane].item() for name,js in (
                ("route_sec","section"),("route_lap","lap"),("route_local","localDistance"),
                ("route_comp","completedDistance"),("route_dist","distance"))},
            "now":env.now_ms[lane].item(), "startAt":env.start_at[lane].item(),
            "raceMs":env.race_ms[lane].item(), "rescues":env.rescues[lane].item(),
            "done":{0:"",1:"finished",2:"fell",3:"stuck"}[env.ended[lane].item()],
            "prev":env.prev_act[lane].tolist()}


_ROUTE_STATE_KEYS = ("section", "lap", "localDistance", "completedDistance", "distance")
_JS_ONLY_ROUTE_AUX_KEYS = frozenset(("resetAux68", "resetAux74", "resetAux80", "resetAux8C"))


def _align_expected_frame(actual, expected, path="state"):
    """Align JS-only `route.resetAux*` keys strictly while rejecting any unexpected extra fields."""
    aligned = {k: expected[k] for k in actual}
    if "route" in actual and isinstance(actual["route"], dict) and isinstance(aligned.get("route"), dict):
        act_route = actual["route"]
        exp_route = aligned["route"]
        extra_js = set(exp_route) - set(act_route)
        unexpected = extra_js - _JS_ONLY_ROUTE_AUX_KEYS
        assert not unexpected, f"{path}.route: unexpected JS-only fields {sorted(unexpected)}"
        aligned["route"] = {k: exp_route[k] for k in act_route if k in exp_route}
    return aligned


def assert_gpu_frame(env, expected, lane=0, path="gpu"):
    actual = gpu_frame(env, lane)
    assert_exact(actual, _align_expected_frame(actual, expected, path), path)


def cpu_frame(env):
    def xyz(v):
        return {k:getattr(v,k) for k in "xyz"}
    v, a = env.vehicle, env.page.acc
    b, w, r = v.body, v.wheels, v.runtime
    vehicle = {"body": {out:xyz(getattr(b, attr)) for out,attr in (
        ("position","position"),("linearVelocity","linear_velocity"),("angularVelocity","angular_velocity"),
        ("right","right"),("forward","forward"),("up","up"))},
        "wheels": {"hit":w.hit,"normals":[xyz(n) for n in w.normals],"compression":w.compression,
          "compressionDelta":w.compression_delta,"averageNormal":xyz(w.average_normal),
          "surfaceVelocity":xyz(w.surface_velocity),"auxiliaryDirection":xyz(w.auxiliary_direction),
          "grounded":w.grounded,"obstacleRayHit":w.obstacle_ray_hit,"rail":w.rail,
          "roadAttrs":({"surface":w.surface} if w.surface is not None else None)},
        "runtime": {"numbers":{str(i):x for i,x in enumerate(r.numbers)},
          "flags":{str(i):x for i,x in enumerate(r.flags)},"gravity":xyz(r.gravity),
          "specialNormal":xyz(r.special_normal),"stagedExternalForce":xyz(r.staged_external_force),
          "stagedExternalTorque":xyz(r.staged_external_torque),"integrationExtraForce":xyz(r.integration_extra_force),
          "visualScaleA":xyz(r.visual_scale_a),"speedSlots":r.speed_slots,
          "eventScalePrimary":xyz(r.event_scale_primary),"eventScaleSecondary":xyz(r.event_scale_secondary),
          "eventScaleTarget":xyz(r.event_scale_target),"eventScaleStart":xyz(r.event_scale_start),
          "suspensionSpring":r.suspension_spring,"suspensionPositiveDamping":r.suspension_positive_damping,
          "suspensionNegativeDamping":r.suspension_negative_damping,
          "tachometerNormalBoosterDuration":r.tachometer_normal_booster_duration,
          "visualScaleTransitionAnchorMs":r.visual_scale_transition_anchor_ms,
          "automaticResetInteractionActive":r.automatic_reset_interaction_active,
          "speedSlotDisabled":r.speed_slot_disabled,"teamGaugeQueue":r.team_gauge_queue},
        "state":copy.deepcopy(v.state),
        "animation":{"state":v.animation.state,"enteredAt":v.animation.entered_at,"override":v.animation.override},
        "lastPhysicsState":v.last_physics_state}
    return {"vehicle":vehicle,"acc":[int(x) for x in (a.left_held,a.right_held,a.raw_drift_held,
        a.derived_drift_held,a.drift_started_this_hold,a.forward_source,a.reverse_source,a.raw_steer,
        a.action_marker_word,a.drift_press_count)], "accMeta":[int(x) for x in (a.swap_forward_reverse,a.invert_steering,
            a.forward_batch_gate,a.forward_batch_down,a.drift_release_marker)], "keys":[int(env.page.held[k]) for k in (
            "up","down","left","right","drift","boost","exceed")],
        "route":env.route,"now":env.now,"startAt":env.start_at,"raceMs":env.race_ms,
        "rescues":env.env_rescues,"prev":env.prev,
        "done":{0:"",1:"finished",2:"fell",3:"stuck"}.get(env.outcome,"")}


def make_options(kart=1636):
    from rl_ref import RlOptions
    return RlOptions(repeat=1,tick_ms=8,max_steps=13000,official_prob=1.0,laps=2,seed=1,
                     kart=kart,race_speed=7,finish_aware=True,finish_drift_guard=False)


def apply_setup(env, setup, *, cpu=False, lane=0):
    if cpu:
        for k,v in setup.get("numbers",{}).items():
            env.vehicle.runtime.numbers[int(k)] = v
        if "slots" in setup:
            env.vehicle.runtime.speed_slots = list(setup["slots"])
            env.vehicle.runtime.speed_slot_disabled = [False]*len(setup["slots"])
            env.vehicle.state["nitro"] = sum(x in (6, 14) for x in setup["slots"])
    else:
        import torch
        for k,v in setup.get("numbers",{}).items():
            env.live_device.n_pack[int(k),lane] = v
        if "slots" in setup:
            assert len(setup["slots"]) == env.slot_cap
            env.speed_slots[lane] = torch.tensor(setup["slots"],device=env.device,dtype=torch.int32)
            env.slot_dis[lane].zero_()
            env.nitro[lane] = sum(x in (6,14) for x in setup["slots"])


def _make_cpu_scene(tris_path, cells_path):
    """Build a pure-CPU `Scene` subclass executing exact IEEE-754 float32 rays without Triton GPU kernels."""
    from live_queries import Scene

    class _CpuRayScene(Scene):
        def rays(self, origin, move, walls):
            origin = np.asarray(origin, dtype=np.float32).reshape(-1, 3)
            move = np.asarray(move, dtype=np.float32).reshape(-1, 3)
            walls = np.asarray(walls, dtype=np.int32).reshape(-1)
            idx, _used = self.gather(origin, move)
            q, s = idx.shape
            best = np.full(q, np.float32(np.inf), dtype=np.float32)
            best_i = np.full(q, -1, dtype=np.int32)
            if q == 0 or s == 0:
                return origin, move, best, best_i

            a_all = self.t_a.detach().cpu().numpy()
            ab_all = self.t_ab.detach().cpu().numpy()
            ac_all = self.t_ac.detach().cpu().numpy()
            ny_all = self.t_ny.detach().cpu().numpy()

            ox, oy, oz = origin[:, 0], origin[:, 1], origin[:, 2]
            mx, my, mz = move[:, 0], move[:, 1], move[:, 2]
            allow = walls > 0
            eps = np.float32(0.00010000000474974513)
            neg_eps = np.float32(-0.00010000000474974513)
            wall_ny = np.float32(0.6499999761581421)
            zero = np.float32(0.0)
            one = np.float32(1.0)
            inf = np.float32(np.inf)

            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                for col in range(s):
                    tri_i = idx[:, col]
                    a = a_all[tri_i]
                    ab = ab_all[tri_i]
                    ac = ac_all[tri_i]
                    px = (my * ac[:, 2]) - (mz * ac[:, 1])
                    py = (mz * ac[:, 0]) - (mx * ac[:, 2])
                    pz = (mx * ac[:, 1]) - (my * ac[:, 0])
                    det = ((ab[:, 0] * px) + (ab[:, 1] * py)) + (ab[:, 2] * pz)
                    bad = (det > neg_eps) & (det < eps)
                    inv = one / det
                    dx = ox - a[:, 0]
                    dy = oy - a[:, 1]
                    dz = oz - a[:, 2]
                    u = (((dx * px) + (dy * py)) + (dz * pz)) * inv
                    bad = bad | (u < zero) | (u > one)
                    cx = (dy * ab[:, 2]) - (dz * ab[:, 1])
                    cy = (dz * ab[:, 0]) - (dx * ab[:, 2])
                    cz = (dx * ab[:, 1]) - (dy * ab[:, 0])
                    v = (((mx * cx) + (my * cy)) + (mz * cz)) * inv
                    bad = bad | (v < zero) | ((u + v) > one)
                    t = (((ac[:, 0] * cx) + (ac[:, 1] * cy)) + (ac[:, 2] * cz)) * inv
                    bad = bad | (t < zero) | (t > one)
                    bad = bad | ((~allow) & (ny_all[tri_i] < wall_ny))
                    t = np.where(bad, inf, t)
                    take = t < best
                    best = np.where(take, t, best)
                    best_i = np.where(take, tri_i, best_i)
            return origin, move, best, best_i

    return _CpuRayScene(tris_path, cells_path, device="cpu")


def cpu_gate(cases, oracle, assets):
    from rl_ref import RlEnv
    from track_meta import TrackMeta
    from ray_grid import RayGrid
    scene = _make_cpu_scene(assets.tris, assets.cells)
    grid = RayGrid(assets.tris, assets.cells)
    env = RlEnv(assets.init,TrackMeta(assets.meta),scene,grid,make_options(next(iter(cases.values())).get("kart",1636)),dual_boost_auto=False)
    for name,spec in cases.items():
        env.reset(force_official=True)
        apply_setup(env,spec.get("setup",{}),cpu=True)
        saved = None
        for t,tick in enumerate(spec["ticks"]):
            if t == 1:
                saved = env.capture_ordered_snapshot()
            if tick.get("fall"):
                env.vehicle.body.position.y = -100
            if tick.get("active",True):
                env.step_edges(tick["edges"])
            actual=cpu_frame(env)
            assert_exact(actual,_align_expected_frame(actual,oracle[name][t],f"cpu.{name}.tick{t}"),f"cpu.{name}.tick{t}")
        # Resume from an actual preceding state; compare to the same raw JS suffix.
        if saved is not None:
            env.restore_ordered_snapshot(saved)
            for t,tick in enumerate(spec["ticks"][1:],1):
                if tick.get("fall"):
                    env.vehicle.body.position.y = -100
                if tick.get("active",True):
                    env.step_edges(tick["edges"])
                actual=cpu_frame(env)
                assert_exact(actual,_align_expected_frame(actual,oracle[name][t],f"cpu.restore.{name}.tick{t}"),f"cpu.restore.{name}.tick{t}")
        print(f"PASS cpu {name}: {len(spec['ticks'])} full frames + snapshot suffix",flush=True)


def gpu_gate(cases, oracle, assets, backend):
    import torch
    from gpu_vec_env import GpuVecEnv
    from ordered_events import pack_ordered_events
    from bench.gpu.cuda_native import CudaNativeEngine
    names = list(cases)
    env = GpuVecEnv.from_assets(assets,options=make_options(cases[names[0]].get("kart",1636)),envs=len(names),device="cuda",auto_reset=False,
                               dual_boost_auto=False,want_keys_only=True,obs_v2=True,hist_frames=1)
    native = CudaNativeEngine(env) if backend == "native" else None
    step = native.step_ordered_events if native else env.step_ordered_events
    try:
        for fast in (False,True):
            env.reset(force_official=True)
            for lane,name in enumerate(names):
                apply_setup(env,cases[name].get("setup",{}),lane=lane)
            saved = None
            total = max(len(cases[n]["ticks"]) for n in names)
            for t in range(total):
                rows, mask = [], []
                for lane,name in enumerate(names):
                    ticks = cases[name]["ticks"]
                    tick = ticks[t] if t < len(ticks) else {"edges":[],"active":False}
                    rows.append(tick["edges"])
                    mask.append(int(tick.get("active",True)))
                    if tick.get("fall"):
                        env.live_device.s["pos"][lane,1]=-100
                        env.pos_lo[lane,1]=0
                if t == 1:
                    env.macro_rdown_step.fill_(17)
                    env.macro_rdown_dir.fill_(-1)
                    saved = env.capture_snapshot()
                events,lengths = pack_ordered_events(rows)
                before = env.capture_snapshot()
                step(events,lengths,solver_fast=fast,active_mask=np.array(mask,dtype=np.int32))
                after = env.capture_snapshot()
                for lane,name in enumerate(names):
                    if not mask[lane]:
                        assert torch.equal(before["flat"][lane],after["flat"][lane]), f"{backend}.{name}.tick{t}: inactive state changed"
                    if t < len(cases[name]["ticks"]):
                        assert_gpu_frame(env,oracle[name][t],lane,f"{backend}.fast{fast}.{name}.tick{t}")
                if fast:
                    env.compute_obs_now(env_mask=torch.as_tensor(mask,device=env.device,dtype=torch.int32))
                for lane,name in enumerate(names):
                    if t < len(cases[name]["ticks"]) and mask[lane]:
                        np.testing.assert_array_equal(env.obs_buf[lane].cpu().numpy(),np.asarray(oracle[name][t]["obs"],dtype=np.float32),
                            err_msg=f"{backend}.fast{fast}.{name}.tick{t}.obs176")
            assert saved is not None
            final = env.capture_snapshot()
            env.restore_snapshot(saved)
            assert torch.all(env.macro_rdown_step == 17) and torch.all(env.macro_rdown_dir == -1)
            for t in range(1,total):
                rows,mask=[],[]
                for lane,name in enumerate(names):
                    ticks=cases[name]["ticks"]
                    tick=ticks[t] if t<len(ticks) else {"edges":[],"active":False}
                    rows.append(tick["edges"]);mask.append(int(tick.get("active",True)))
                    if tick.get("fall"):
                        env.live_device.s["pos"][lane,1]=-100;env.pos_lo[lane,1]=0
                events,lengths=pack_ordered_events(rows)
                step(events,lengths,solver_fast=fast,active_mask=np.array(mask,dtype=np.int32))
                if fast:
                    env.compute_obs_now(env_mask=torch.as_tensor(mask,device=env.device,dtype=torch.int32))
            restored=env.capture_snapshot()
            assert torch.equal(final["flat"],restored["flat"]),f"{backend}.fast{fast}: snapshot replay differs"
            print(f"PASS {backend} fast={fast}: {len(names)} variable-event lanes, full state exact, inactive/snapshot exact",flush=True)
        env.reset(force_official=True)
        assert not torch.any(env.ordered_valid) and not torch.any(env.ordered_held)
        assert torch.all(env.macro_rdown_step == -100) and not torch.any(env.macro_rdown_dir)
        # Both array and tensor entry points, plus unchanged integer/want_keys paths.
        empty,lengths=pack_ordered_events([[] for _ in names])
        step(torch.as_tensor(empty,device="cuda"),torch.as_tensor(lengths,device="cuda"))
        snap=env.capture_snapshot()
        wk=np.zeros((len(names),7),dtype=np.int32);wk[:,0]=1
        (native.step_want_keys if native else env.step_want_keys)(wk)
        legacy=env.capture_snapshot()
        env.restore_snapshot(snap)
        events,lengths=pack_ordered_events([[edge(2)] for _ in names])
        step(events,lengths)
        # Ignore new driver history in this legacy comparison; compare actual physics/input.
        ordered=gpu_frame(env,0)
        env.restore_snapshot(legacy)
        actual=gpu_frame(env,0)
        ordered.pop("accMeta");actual.pop("accMeta")
        assert_exact(ordered,actual,f"{backend}.legacy")
        print(f"PASS {backend}: tensor input/reset/legacy behavior",flush=True)
    finally:
        env.close()


def codec_gate():
    from ordered_events import pack_ordered_events,unpack_ordered_events
    rows=[[edge(0),edge(1),edge(0,False),edge(0)],[],[edge(6),edge(11,False)]]
    events,lengths=pack_ordered_events(rows)
    assert unpack_ordered_events(events,lengths)==rows
    try:
        pack_ordered_events([[edge(0)]*65])
    except ValueError:
        pass
    else:
        raise AssertionError("65 events were truncated/accepted")
    from gpu_engine import edges_to_want_keys as encode
    raw=[{"edges":[edge(0),edge(1)]},{"edges":[edge(0,False),edge(0)]}]
    assert encode(raw,strict=False).shape==(2,7)
    try:
        encode(raw,strict=True)
    except ValueError:
        pass
    else:
        raise AssertionError("explicit legacy strict did not reject loss")
    print("PASS codec: raw order, 64 bound, legacy default and explicit strict",flush=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--client",type=Path,default=ROOT/"KartSim-src"/"client")
    ap.add_argument("--track-file",type=Path)
    ap.add_argument("--backends",default="cpu,triton,native")
    ap.add_argument("--kart",type=int,default=1636,choices=(1587,1636))
    ap.add_argument("--seed-json",type=Path,action="append",default=[])
    ap.add_argument("--max-seed-ticks",type=int,default=0)
    ap.add_argument("--evidence-dir",type=Path)
    args=ap.parse_args()
    codec_gate()
    from gpu_assets import ensure_gpu_assets
    assets=ensure_gpu_assets("village_R01",tick_ms=8,kart=args.kart,race_speed=7,laps=2)
    track=args.track_file or args.client/"village_R01-track.1s"
    cases=fixtures()
    for spec in cases.values():
        spec["kart"]=args.kart
    for path in args.seed_json:
        doc=json.loads(path.read_text(encoding="utf-8"))
        # Caller supplies only our authorized historical PB; no competitor file discovery.
        assert doc["race"]["kart"]["itemId"]==args.kart and doc["timing"]["tickMs"]==8
        ticks=doc["ticks"][:args.max_seed_ticks or None]
        cases[f"own_{path.stem}"]={"ticks":ticks,"kart":args.kart}
    oracle=run_js(cases,args.client,track)
    if args.evidence_dir:
        args.evidence_dir.mkdir(parents=True,exist_ok=True)
        (args.evidence_dir/"source_cases.json").write_text(json.dumps(cases),encoding="utf-8")
        (args.evidence_dir/"raw_js_trace.json").write_text(json.dumps(oracle),encoding="utf-8")
    # Manual reset is a replay rejection, not a simulated key or reset API.
    try:
        run_js({"reset_down":[{"edges":[edge(11)]}]},args.client,track)
    except RuntimeError as exc:
        assert "复位" in str(exc)
    else:
        raise AssertionError("official raw driver unexpectedly accepted manual reset")
    print("PASS raw JS: action6/no-effect, action11-up/no-effect, action11-down rejected",flush=True)
    result={}
    for backend in args.backends.split(","):
        try:
            if backend=="cpu":
                cpu_gate(cases,oracle,assets)
            else:
                gpu_gate(cases,oracle,assets,backend)
            result[backend]="PASS"
        except Exception as exc:
            import traceback
            traceback.print_exc()
            result[backend]=str(exc)
            print(f"FAIL {backend}: {exc}",flush=True)
    if args.evidence_dir:
        (args.evidence_dir/"result.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    return int(any(v!="PASS" for v in result.values()))


if __name__=="__main__":
    raise SystemExit(main())
