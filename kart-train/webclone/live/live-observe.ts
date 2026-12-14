// What the trained driver sees. This is RlEnv.observe() and the gate part of buildTrackInfo() of
// webclone/bench/kartrl.ts, copied so that it needs only the kart, the road surface and the route sections and
// can run inside the page. The training code is not touched; live-ref.ts runs both side by side and fails unless
// every number is identical. If the observation in kartrl.ts ever changes, change this file the same way.

import { applyFinishDriftDistanceGuard, buildFinishContext, finishContext, FINISH_OBS_DIM, OBS_V2_DIM } from "./finish-context";
import { decodeAction, encodeAction } from "./action-space";
interface Vec { x: number; y: number; z: number }
interface Gate { c: Vec; n: Vec }

/** Per route section: the gate that leaves it and the section that follows. */
export interface LiveTrack { gateOut: Gate[]; next: number[]; jumpHint?: number[]; finish?: ReturnType<typeof buildFinishContext> }

const N_GATES = 5;
const RAY_DEG = [-90, -60, -40, -25, -12, 0, 12, 25, 40, 60, 90];
const RAY_COS = RAY_DEG.map(d => Math.cos(d * Math.PI / 180));
const RAY_SIN = RAY_DEG.map(d => Math.sin(d * Math.PI / 180));
const RAY_RANGE = RAY_DEG.map(d => Math.abs(d) >= 60 ? 30 : 80);
const RAY_STEPS = [2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 8, 8, 8, 8, 8];
const CAR_DIM = 33;
export const OBS_DIM = CAR_DIM + N_GATES * 5 + RAY_DEG.length * 2;
const FALL_PROBE_M = 30;

function floorY(surface: any, x: number, yTop: number, z: number, depth: number): number {
  const f = surface.queryBest({ x, y: yTop, z }, { x: 0, y: -depth, z: 0 }, false);
  return f <= 1 ? yTop - depth * f : NaN;
}

/** sections: the route sections of the loaded track (TrackWorld.data.sections); surface: its static road surface. */
export function buildLiveTrack(sections: any[], surface: any, trackId = "", firstSection = 0): LiveTrack {
  const gate = (g: any): Gate => {
    const pts: Vec[] = [...g.triangles[0], ...g.triangles[1]];
    const xs = pts.map(p => p.x), ys = pts.map(p => p.y), zs = pts.map(p => p.z);
    const x = (Math.min(...xs) + Math.max(...xs)) / 2, z = (Math.min(...zs) + Math.max(...zs)) / 2;
    const low = Math.min(...ys);
    const road = floorY(surface, x, low + 12, z, 30);
    const len = Math.hypot(g.normal.x, g.normal.y, g.normal.z) || 1;
    return { c: { x, y: Number.isNaN(road) ? low : road, z }, n: { x: g.normal.x / len, y: g.normal.y / len, z: g.normal.z / len } };
  };
  // Branch terminal sections have no outgoing edge; fall back to the incoming gate / self.
  const track: LiveTrack = {
    gateOut: sections.map(s => gate((s.outgoing[0] ?? s.incoming[0]).gate)),
    next: sections.map((s, i) => (s.outgoing[0]?.section ?? i) as number),
    finish: buildFinishContext(sections, firstSection),
  };
  if (trackId.toLowerCase() === "northeu_r02")
    track.jumpHint = sections.map((_, i) => i === 34 ? 0.5 : i === 35 ? 1 : 0);
  return track;
}

export class Observer {
  readonly obs: Float32Array;
  private readonly a: Vec = { x: 0, y: 0, z: 0 }; private readonly b: Vec = { x: 0, y: 0, z: 0 };
  private readonly down7: Vec = { x: 0, y: -7, z: 0 }; private readonly downFall: Vec = { x: 0, y: -FALL_PROBE_M, z: 0 };

  constructor(private readonly surface: any, private readonly track: LiveTrack,
    obsDim = FINISH_OBS_DIM, private readonly laps = 1, private readonly finishDriftGuard = false) {
    if (obsDim !== OBS_V2_DIM && obsDim !== FINISH_OBS_DIM && obsDim !== 82)
      throw new Error(`Driver observation size ${obsDim} is obsolete; expected ${OBS_V2_DIM}, ${FINISH_OBS_DIM} or 82`);
    this.obs = new Float32Array(obsDim);
  }

  shouldGuardDrift(v: any, route?: { lap: number }): boolean {
    if (!this.finishDriftGuard || route?.lap !== this.laps) return false;
    const probe = encodeAction([0, 0, 1, 0, 0]);
    return applyFinishDriftDistanceGuard(probe, this.obs, true,
      v.displaySpeedKmh(), v.tuning.normalBoosterTime, decodeAction, encodeAction) !== probe;
  }

  /**
   * Fills this.obs from the kart as the last physics tick left it.
   * v: the driving simulation; section: the route section it is in; wall: it touched a wall during the ticks of the
   * previous decision; prev: steer (-1 left, 1 right, ±2 both with that side pressed last), accel (1 forward, -1 back), drift,
   * booster, exceed; official: less than 100 ms of race have been driven.
   * Returns the floor-probe fraction under the car (more than 1 = nothing below).
   */
  observe(v: any, section: number, wall: boolean, prev: number[], official: boolean,
    route?: { section: number; lap: number; localDistance: number }): number {
    const o = this.obs, st = v.state, body = v.body, p: Vec = body.position;
    let fx = body.forward.x, fz = body.forward.z, h = Math.hypot(fx, fz) || 1; fx /= h; fz /= h;
    let rx = body.right.x, rz = body.right.z; h = Math.hypot(rx, rz) || 1; rx /= h; rz /= h;
    this.a.x = p.x; this.a.y = p.y + 1; this.a.z = p.z;
    const below = this.surface.queryBest(this.a, this.downFall, false);
    const ground = below <= 1 ? p.y + 1 - FALL_PROBE_M * below : p.y;
    let i = 0;
    o[i++] = st.forwardSpeed / 60; o[i++] = st.lateralSpeed / 20; o[i++] = body.linearVelocity.y / 20;
    o[i++] = Math.max(-2, Math.min(2, st.yawRate / 3)); o[i++] = body.forward.y * 2; o[i++] = body.right.y * 2;
    o[i++] = st.steering * 5; o[i++] = st.drifting ? 1 : 0; o[i++] = st.driftDirection;
    o[i++] = Math.min(st.driftTime, 2) / 2; o[i++] = Math.max(-1.5, Math.min(1.5, st.slipAngle));
    o[i++] = Math.min(st.boostGauge, 1.5); o[i++] = st.nitro / 2; o[i++] = Math.min(st.boostTime, 3) / 3;
    const phase = v.runtime.physicsState, exceedCapacity = v.tuning.instAccelGaugeLength;
    o[i++] = phase === 1 ? 1 : 0; o[i++] = wall ? 1 : 0;
    o[i++] = phase === 2 ? 1 : 0; o[i++] = phase === 3 || phase === 4 ? 1 : 0; o[i++] = phase === 10 ? 1 : 0;
    o[i++] = [2, 4, 5, 6].includes(v.runtime.animationSlot) ? 1 : 0;
    o[i++] = exceedCapacity > 0 ? v.runtime.instantGauge / exceedCapacity : 0;
    o[i++] = v.runtime.instantAccelerationActive ? 1 : 0;
    const chargerCapacity = v.tuning.chargerSystemBoosterUseCount >>> 0;
    const chargerEnabled = !!v.runtime.chargerEnabled && chargerCapacity > 0;
    o[i++] = chargerEnabled ? 1 : 0;
    o[i++] = chargerEnabled ? Math.min(1, (v.runtime.chargerPendingUses >>> 0) / chargerCapacity) : 0;
    o[i++] = chargerEnabled && v.runtime.chargerActive ? 1 : 0;
    const chargerDuration = Math.max(1, Number(v.tuning.chargerSystemUseTime) || 0);
    const chargerRemaining = chargerEnabled && v.runtime.chargerActive
      ? Math.max(0, Math.min(1, (Number(v.runtime.chargerExpiryMs) - Number(v.runtime.currentUpdateMs)) / chargerDuration)) : 0;
    o[i++] = chargerRemaining;
    o[i++] = official ? 1 : 0;
    o[i++] = prev[0]!; o[i++] = prev[1]!; o[i++] = prev[2]!; o[i++] = prev[3]!;
    o[i++] = prev[4]!;
    const airborne = Math.min(1, Math.max(0, (p.y - ground) / 5));
    o[i++] = this.track.jumpHint
      ? Math.max(airborne, this.track.jumpHint[section] ?? 0) : airborne;
    let sGate = section;
    let nx0 = 0, nz0 = 1, x2 = p.x, y2 = p.y, z2 = p.z, nx3 = 0, nz3 = 1;
    for (let g = 0; g < N_GATES; g++, sGate = this.track.next[sGate]!) {
      const gate = this.track.gateOut[sGate]!, dx = gate.c.x - p.x, dz = gate.c.z - p.z;
      if (g === 0) { nx0 = gate.n.x; nz0 = gate.n.z; }
      else if (g === 2) { x2 = gate.c.x; y2 = gate.c.y; z2 = gate.c.z; }
      else if (g === 3) { nx3 = gate.n.x; nz3 = gate.n.z; }
      o[i++] = Math.max(-4, Math.min(4, (dx * fx + dz * fz) / 100));
      o[i++] = Math.max(-4, Math.min(4, (dx * rx + dz * rz) / 100));
      o[i++] = Math.max(-2, Math.min(2, (gate.c.y - p.y) / 30));
      o[i++] = gate.n.x * fx + gate.n.z * fz; o[i++] = gate.n.x * rx + gate.n.z * rz;
    }
    const rays = RAY_DEG.length, a = this.a, b = this.b, surface = this.surface;
    for (let k = 0; k < rays; k++) {
      const dx = fx * RAY_COS[k]! + rx * RAY_SIN[k]!, dz = fz * RAY_COS[k]! + rz * RAY_SIN[k]!, range = RAY_RANGE[k]!;
      let x = p.x, z = p.z, y = ground, dist = 0, hit = range, drop = 0;
      for (const step of RAY_STEPS) {
        if (dist >= range) break;
        const nx = x + dx * step, nz = z + dz * step;
        a.x = nx; a.y = y + 3; a.z = nz;
        const f = surface.queryBest(a, this.down7, false);
        if (!(f <= 1)) {
          // Road ends inside this step: a wall in between counts as a wall, otherwise locate the edge.
          a.x = x; a.y = y + 0.6; a.z = z; b.x = nx - x; b.y = 0; b.z = nz - z;
          const w = surface.queryBest(a, b, true);
          if (w <= 1) { hit = dist + step * w; break; }
          let lo = 0, hiEdge = 1;
          for (let r = 0; r < 3; r++) {
            const mid = (lo + hiEdge) / 2;
            a.x = x + dx * step * mid; a.y = y + 3; a.z = z + dz * step * mid;
            if (surface.queryBest(a, this.down7, false) <= 1) lo = mid; else hiEdge = mid;
          }
          hit = dist + step * lo; drop = 1; break;
        }
        const ny = y + 3 - 7 * f;
        a.x = x; a.y = y + 0.6; a.z = z; b.x = nx - x; b.y = ny - y; b.z = nz - z;
        const w = surface.queryBest(a, b, true);
        if (w <= 1) { hit = dist + step * w; break; }
        x = nx; z = nz; y = ny; dist += step;
      }
      o[i + k] = Math.min(hit, range) / 80; o[i + rays + k] = drop;
    }
    if (!route || !this.track.finish) throw new Error("Finish observations require the current route state");
    const fin = this.track.finish;
    const [last, metres] = finishContext(fin, route, this.laps);
    o[80] = last; o[81] = metres / 1000;
    if (o.length >= 160) {
      let x5 = x2, y5 = y2, z5 = z2, nx6 = nx3, nz6 = nz3, x9 = x2, y9 = y2, z9 = z2, nx9 = nx3, nz9 = nz3;
      for (let gi = 0; gi < 5; gi++, sGate = this.track.next[sGate]!) {
        const gate = this.track.gateOut[sGate]!, dx = gate.c.x - p.x, dz = gate.c.z - p.z;
        if (gi === 0) { x5 = gate.c.x; y5 = gate.c.y; z5 = gate.c.z; }
        else if (gi === 1) { nx6 = gate.n.x; nz6 = gate.n.z; }
        else if (gi === 4) { x9 = gate.c.x; y9 = gate.c.y; z9 = gate.c.z; nx9 = gate.n.x; nz9 = gate.n.z; }
        const off = 82 + gi * 5;
        o[off] = Math.max(-4, Math.min(4, (dx * fx + dz * fz) / 100));
        o[off + 1] = Math.max(-4, Math.min(4, (dx * rx + dz * rz) / 100));
        o[off + 2] = Math.max(-2.5, Math.min(2.5, (gate.c.y - p.y) / 40));
        o[off + 3] = gate.n.x * fx + gate.n.z * fz;
        o[off + 4] = gate.n.x * rx + gate.n.z * rz;
      }
      const FAR_HOPS = [2, 3, 4, 5, 6, 8];
      let x19 = x9, y19 = y9, z19 = z9, nx19 = nx9, nz19 = nz9;
      for (let fi = 0; fi < 6; fi++) {
        for (let hIdx = 0; hIdx < FAR_HOPS[fi]!; hIdx++) sGate = this.track.next[sGate]!;
        const gate = this.track.gateOut[sGate]!, dx = gate.c.x - p.x, dz = gate.c.z - p.z;
        if (fi === 2) { x19 = gate.c.x; y19 = gate.c.y; z19 = gate.c.z; nx19 = gate.n.x; nz19 = gate.n.z; }
        const off = 107 + fi * 5;
        o[off] = Math.max(-3, Math.min(3, (dx * fx + dz * fz) / 350));
        o[off + 1] = Math.max(-3, Math.min(3, (dx * rx + dz * rz) / 350));
        o[off + 2] = Math.max(-2.5, Math.min(2.5, (gate.c.y - p.y) / 60));
        o[off + 3] = gate.n.x * fx + gate.n.z * fz;
        o[off + 4] = gate.n.x * rx + gate.n.z * rz;
      }
      const regFirst = fin.regular[fin.first]!;
      const regCur = fin.regular[route.section]! - route.localDistance;
      const gpsOk = Number.isFinite(regFirst) && regFirst > 1 && Number.isFinite(regCur) &&
        Math.abs(regFirst) < 1e20 && Math.abs(regCur) < 1e20;
      const lapFrac = gpsOk ? (1 - Math.max(0, Math.min(regFirst, regCur)) / regFirst) : 0;
      const theta = 6.283185307179586 * lapFrac;
      const HARMONICS = [1, 2, 4, 8, 12, 16];
      for (let hi = 0; hi < 6; hi++) {
        const ang = HARMONICS[hi]! * theta;
        o[137 + hi * 2] = Math.sin(ang);
        o[138 + hi * 2] = Math.cos(ang);
      }
      const grade = (xa: number, ya: number, za: number, xb: number, yb: number, zb: number, minD: number) =>
        Math.max(-1, Math.min(1, (yb - ya) / Math.max(minD, Math.hypot(xb - xa, zb - za)))) * 3;
      const turn = (nxa: number, nza: number, nxb: number, nzb: number) =>
        Math.atan2(nxb * nza - nzb * nxa, nxb * nxa + nzb * nza + 1e-12) / 3.141592653589793;
      o[149] = grade(p.x, p.y, p.z, x2, y2, z2, 10);
      o[150] = grade(x2, y2, z2, x5, y5, z5, 10);
      o[151] = grade(x5, y5, z5, x9, y9, z9, 10);
      o[152] = grade(x9, y9, z9, x19, y19, z19, 20);
      const t03 = turn(nx0, nz0, nx3, nz3), t36 = turn(nx3, nz3, nx6, nz6),
        t69 = turn(nx6, nz6, nx9, nz9), t919 = turn(nx9, nz9, nx19, nz19);
      o[153] = t03; o[154] = t36; o[155] = t69; o[156] = t919;
      o[157] = lapFrac;
      o[158] = Math.min(3, st.nitro + Math.min(Math.max(st.boostGauge, 0), 1)) / 3;
      o[159] = Math.min(2, Math.abs(t03) + Math.abs(t36) + Math.abs(t69)) / 2;
    }
    if (o.length >= OBS_V2_DIM) {
      const rt = v.runtime;
      const b44 = Number(rt.driftLifecycleB44) || 0;
      const b50 = Number(rt.driftLifecycleB50) || 0;
      const dualSt = Number(rt.dualBoosterState) || 0;
      const dualRem = Number(rt.dualReadyRemainingMs) || 0;
      const s0 = rt.speedSlots?.[0] ?? -1;
      const d0 = !!rt.speedSlotDisabled?.[0];
      const slot0Ready = !v.itemMode && !d0 && (s0 === 6 || (s0 === 14 && !!v.teamBooster));
      const drElap = Number(rt.driftGaugeElapsed) || 0;
      const gcapV2 = Math.max(Number(v.tuning.driftMaxGauge) || 0, 1);
      const pendV2 = Number(rt.pendingGauge) || 0;
      const drDec = Number(rt.driftDecay) || 0;
      const actDr = !!rt.activeDrift;
      const exReady = !rt.instantAccelerationActive && exceedCapacity > 0 &&
        (Number(rt.instantGauge) || 0) >= (Number(v.tuning.instAccelGaugeMinUsable) || 0);
      const spdKmhV2 = Number(rt.cachedDisplaySpeedKmh) || 0;
      o[160] = Math.min(1, Math.max(0, b44));
      o[161] = Math.min(1, Math.max(0, b50));
      o[162] = b50 > 0 ? 1 : 0;
      o[163] = Math.min(1, Math.max(0, dualSt / 10));
      o[164] = dualSt === 8 ? 1 : 0;
      o[165] = dualSt === 6 ? 1 : 0;
      o[166] = Math.min(1, Math.max(0, dualRem / 1000));
      o[167] = d0 ? 1 : 0;
      o[168] = slot0Ready ? 1 : 0;
      o[169] = Math.min(1, Math.max(0, (Number(rt.stateRemainingMs) || 0) / 500));
      o[170] = Math.min(1, Math.max(0, drElap));
      o[171] = Math.min(1, Math.max(0, pendV2 / gcapV2));
      o[172] = Math.min(1, Math.max(0, drDec));
      o[173] = actDr ? 1 : 0;
      o[174] = exReady ? 1 : 0;
      o[175] = Math.min(1.5, Math.max(0, spdKmhV2 / 300));
    }
    return below;
  }
}
