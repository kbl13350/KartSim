// Repo-native 0-ULP converter: fingering JSON -> 48-column kart-race JSON.
// Usage: node fingering-to-race.mjs <track.1s> <fingering.json> <output-race.json> [sampleTicks=2]
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { KartEnv, type DualBoost } from '../bench/kartenv';
import { loadRailRegistry } from '../bench/rail-config';
import {
  EDGE_KEY,
  EDGE_ORDER,
  driveByEdges,
  edgesBetween,
  parseTrajectory,
  physicsVersionOf,
  type ReplayEdge,
} from '../live/live-trajectory';
import {
  COLUMNS,
  FORMAT,
  INPUT_KEYS,
  InputRecorder,
  VERSION,
  keyMask,
  readRace,
  trackAssetPath,
} from '../race/race-format.mjs';

interface NormalizedFingering {
  trackId: string;
  trackName: string;
  kartId: number;
  kartName: string;
  laps: number;
  tickMs: number;
  repeat: number;
  region: string;
  speed: number;
  booster: boolean;
  startSlot: number;
  build?: string;
  dualBoost: DualBoost;
  ticks: ReplayEdge[][];
}

const ACTION_BY_KEY: Record<string, number> = Object.fromEntries(EDGE_ORDER);

function buildEdgesFromWantRows(rows: Record<string, unknown>[]): ReplayEdge[][] {
  const held: Record<string, boolean> = {
    up: false, down: false, left: false, right: false, drift: false, boost: false, exceed: false,
  };
  const out: ReplayEdge[][] = [];
  for (const row of rows) {
    const edges: ReplayEdge[] = [];
    const entries: [string, number][] = [
      ['up', Number(row.up ?? 0)],
      ['down', Number(row.down ?? 0)],
      ['left', Number(row.left ?? 0)],
      ['right', Number(row.right ?? 0)],
      ['drift', Number(row.drift ?? 0)],
      ['boost', Number(row.item ?? row.boost ?? 0)],
      ['exceed', Number(row.exceed ?? 0)],
    ];
    for (const [key, code] of entries) {
      const action = ACTION_BY_KEY[key]!;
      const wantDown = code > 0;
      if (code === 2) {
        // Explicit repeat-down edge while already held (or press if released).
        edges.push({ action, down: true });
        held[key] = true;
      } else if (code === 3) {
        if (held[key]) edges.push({ action, down: false });
        edges.push({ action, down: true });
        held[key] = true;
      } else if (wantDown !== held[key]) {
        edges.push({ action, down: wantDown });
        held[key] = wantDown;
      }
    }
    out.push(edges);
  }
  return out;
}

function normalizeFingering(doc: any, baseTrackId: string): NormalizedFingering {
  if (doc?.format === 'kart-ai-live-trajectory-v1') {
    const traj = parseTrajectory(doc);
    let prevKeys: Record<string, boolean> = {};
    const ticks: ReplayEdge[][] = traj.ticks.map(item => {
      if (Array.isArray(item.edges)) return item.edges;
      const edges = edgesBetween(prevKeys, item.keys);
      prevKeys = { ...item.keys };
      return edges;
    });
    return {
      trackId: traj.track || baseTrackId,
      trackName: traj.name || doc?.race?.trackName || traj.track || baseTrackId,
      kartId: traj.kart,
      kartName: traj.kartName || doc?.race?.kart?.name || `车型 #${traj.kart}`,
      laps: traj.laps,
      tickMs: traj.tickMs,
      repeat: traj.repeat || 1,
      region: traj.region || '国服',
      speed: traj.speed ?? 7,
      booster: traj.booster === 1,
      startSlot: traj.startSlot ?? 0,
      build: traj.build,
      dualBoost: traj.dualBoostAuto ? 'auto' : 'keys',
      ticks,
    };
  }

  if (Array.isArray(doc?.ticks) && doc.ticks.length > 0) {
    const first = doc.ticks[0];
    const hasEdges = first && typeof first === 'object' && Array.isArray(first.edges);
    const ticks = hasEdges
      ? doc.ticks.map((item: any) => (Array.isArray(item?.edges) ? item.edges : []))
      : buildEdgesFromWantRows(doc.ticks);
    const trackId = String(doc.track ?? doc.race?.trackId ?? baseTrackId);
    const kartId = Number(doc.kart ?? doc.race?.kart?.itemId ?? 1636);
    const tickMs = Number(doc.timing?.tickMs ?? doc.race?.tickMs ?? 8);
    const repeat = Number(doc.timing?.actionRepeat ?? doc.timing?.repeat ?? 1);
    const laps = Number(doc.laps ?? doc.race?.laps ?? 2);
    const dualFlag = doc.race?.dualBoostAuto;
    return {
      trackId,
      trackName: String(doc.race?.trackName ?? doc.trackName ?? trackId),
      kartId,
      kartName: String(doc.race?.kart?.name ?? doc.kartName ?? `车型 #${kartId}`),
      laps: Number.isInteger(laps) && laps >= 1 ? laps : 2,
      tickMs: tickMs === 8 || tickMs === 16 ? tickMs : 16,
      repeat: Number.isInteger(repeat) && repeat >= 1 ? repeat : 1,
      region: String(doc.race?.speedVersion ?? doc.region ?? '国服'),
      speed: Number(doc.race?.speed ?? doc.speed ?? 7),
      booster: Number(doc.race?.booster ?? 0) === 1,
      startSlot: Number(doc.race?.startSlot ?? 0),
      build: typeof doc.race?.build === 'string' ? doc.race.build : undefined,
      dualBoost: typeof dualFlag === 'boolean' ? (dualFlag ? 'auto' : 'keys') : 'keys',
      ticks,
    };
  }

  throw Error('不支持的指法 JSON 格式：缺少 ticks 数组');
}

function carColumns(env: KartEnv, landingSequence: number, collisionSequence: number): number[] {
  const v = env.v;
  const b = v.body;
  const state = v.state;
  const runtime = v.runtime;
  const round = (n: number) => Math.round(n * 1000) / 1000;
  const route = env.world.getRouteState(v);
  return [
    b.position.x, b.position.y, b.position.z,
    b.right.x, b.right.y, b.right.z,
    b.up.x, b.up.y, b.up.z,
    b.forward.x, b.forward.y, b.forward.z,
    v.displaySpeedKmh(), route.distance, route.lap,
    runtime.collisionMotionHit ? 1 : 0,
    env.obs(false).boosting ? 1 : 0,
    state.vx, state.vy, state.vz,
    state.steering, state.motorcyclePresentation,
    ...state.wheelCompression,
    env.acc.snapshot().rawSteer,
    runtime.tireTransient,
    runtime.physicsState,
    state.forwardSpeed,
    runtime.instantAccelerationActive ? 1 : 0,
    landingSequence,
    collisionSequence,
    runtime.collisionMotionStrength,
    v.driveCameraRuntime().visualScaleMode,
    v.dualBoosterMode(),
    state.visualScale.x, state.visualScale.y, state.visualScale.z,
    0, 0, 0, 1, 0, 0,
    state.drifting ? 1 : 0,
    v.dualBoosterState(),
    runtime.landingShockAudioStrength,
  ].map(round);
}

function nativeHudRow(env: KartEnv): number[] {
  const v: any = env.v;
  const round = (n: number) => Math.round((Number(n) || 0) * 10000) / 10000;
  const gauges = v.timeAttackTachometerGauges?.() ?? { mainRatio: 0, teamRatio: 0, teamBooster: false, instantRatio: 0 };
  const exceed = v.timeAttackTachometerExceed?.() ?? { active: false, usable: false, full: false, usableThresholdRatio: 0 };
  const slots = v.timeAttackSpeedSlots?.() ?? [-1, -1];
  const disabled = v.timeAttackSpeedSlotDisabled?.() ?? [false, false];
  const speed = v.timeAttackTachometerSpeed?.() ?? { layerThreshold: 190 };
  const charger = v.timeAttackTachometerCharger?.() ?? { count: 0, capacity: 0 };
  const incGauge = v.timeAttackTachometerIncGauge?.() ?? 0;
  const windowStartMs = Number(v.timeAttackSpeedSlotWindowStartMs?.() ?? 0) || 0;
  return [
    round(gauges.mainRatio),
    round(gauges.teamRatio),
    gauges.teamBooster ? 1 : 0,
    round(gauges.instantRatio),
    exceed.active ? 1 : 0,
    exceed.usable ? 1 : 0,
    exceed.full ? 1 : 0,
    round(exceed.usableThresholdRatio),
    Number.isFinite(slots[0]) ? Math.trunc(slots[0]) : -1,
    Number.isFinite(slots[1]) ? Math.trunc(slots[1]) : -1,
    disabled[0] ? 1 : 0,
    disabled[1] ? 1 : 0,
    round(incGauge),
    Number(charger.count) || 0,
    Number(charger.capacity) || 0,
    round(speed.layerThreshold ?? 190),
    Math.trunc(windowStartMs),
  ];
}

const KNOWN_KART_NAMES: Record<number, string> = {
  0: '练习用卡丁车 V1',
  1587: '疾影 迅',
  1636: '光明骑士 迅',
};

const KNOWN_TRACK_NAMES: Record<string, string> = {
  village_R01: '城镇高速公路',
  mine_R05: '矿山支配者',
};

function isGenericKartName(name: string | undefined): boolean {
  return !name || /^车型\s*#?\d+$/.test(name.trim());
}

function lookupCatalogNames(trackPath: string, kartId: number, trackId: string): { kartName?: string; trackName?: string } {
  const result: { kartName?: string; trackName?: string } = {};
  if (KNOWN_KART_NAMES[kartId]) result.kartName = KNOWN_KART_NAMES[kartId];
  if (KNOWN_TRACK_NAMES[trackId]) result.trackName = KNOWN_TRACK_NAMES[trackId];

  // Try locating kart-train/webclone/api catalogs near the repo or trackPath.
  const apiCandidates = [
    path.resolve(path.dirname(process.argv[1] || '.'), '../../webclone/api'),
    path.resolve(path.dirname(trackPath), '../../../../webclone/api'),
    path.resolve(path.dirname(trackPath), '../../api'),
  ];
  for (const apiDir of apiCandidates) {
    if (!result.kartName) {
      const shopPath = path.join(apiDir, 'api_shop_catalog.json');
      if (existsSync(shopPath)) {
        try {
          const shop = JSON.parse(readFileSync(shopPath, 'utf8'));
          const list = Array.isArray(shop) ? shop : Array.isArray(shop?.items) ? shop.items : Object.values(shop ?? {}).flat();
          for (const item of list) {
            if (item && Number(item.itemId ?? item.id) === kartId && typeof item.name === 'string' && item.name.trim()) {
              result.kartName = item.name.trim();
              break;
            }
          }
        } catch { /* fallback cleanly */ }
      }
    }
    if (!result.trackName) {
      for (const file of ['api_tracks.json', 'tracks.json']) {
        const tracksPath = path.join(apiDir, file);
        if (!existsSync(tracksPath)) continue;
        try {
          const tracks = JSON.parse(readFileSync(tracksPath, 'utf8'));
          const list = Array.isArray(tracks) ? tracks : Array.isArray(tracks?.tracks) ? tracks.tracks : [];
          for (const item of list) {
            if (item && (item.id === trackId || item.trackId === trackId) && typeof item.name === 'string' && item.name.trim()) {
              result.trackName = item.name.trim();
              break;
            }
          }
        } catch { /* fallback cleanly */ }
      }
    }
    if (result.kartName && result.trackName) break;
  }
  return result;
}

async function main() {
  const [trackPath, fingeringPath, outputPath, sampleArg = ''] = process.argv.slice(2);
  if (!trackPath || !fingeringPath || !outputPath) {
    throw Error('usage: fingering-to-race.mjs <track.1s> <fingering.json> <output-race.json> [sampleTicks]');
  }

  const baseTrackId = trackPath.split(/[\\/]/).pop()!.replace(/-track\.1s$/i, '');
  const rawDoc = JSON.parse(readFileSync(fingeringPath, 'utf8'));
  const fingering = normalizeFingering(rawDoc, baseTrackId);
  const railConfig = await loadRailRegistry(trackPath);

  const env: any = new KartEnv({
    track: trackPath,
    trackId: baseTrackId,
    param: '',
    laps: fingering.laps,
    kartItemId: fingering.kartId,
    kartBuild: fingering.build,
    speedGrade: fingering.speed,
    version: fingering.region,
    booster: fingering.booster,
    startSlot: fingering.startSlot,
    tickMs: fingering.tickMs,
    physicsVersion: physicsVersionOf(rawDoc),
    railConfig,
    dualBoost: fingering.dualBoost,
  });

  // CRITICAL 0-ULP order: reset() MUST run before driveByEdges(env) so reset does not wipe the edge hook.
  env.reset();
  const drive = driveByEdges(env);

  const sampleTicks = Math.max(1, Number(sampleArg) || (fingering.tickMs === 8 ? 2 : 1));
  const frames: { tick: number; cars: number[][]; nativeHud?: number[][] }[] = [];
  const collisionEvents: { type: 'collision'; kind: 'wall'; slot: number; timeMs: number; strength: number }[] = [];
  const keyRecorder = new InputRecorder();
  const heldState: Record<string, boolean> = {
    up: false, down: false, left: false, right: false, drift: false, boost: false, exceed: false,
  };

  let landingSequence = 0;
  let collisionSequence = 0;
  let totalTicks = 0;
  let finished = false;
  let doneReason = '';
  let raceMs: number | null = null;

  const pushFrame = (tick: number) => {
    const last = frames[frames.length - 1];
    if (last && last.tick === tick) return;
    frames.push({
      tick,
      cars: [carColumns(env, landingSequence, collisionSequence)],
      nativeHud: [nativeHudRow(env)],
    });
  };

  pushFrame(0);
  const startedMs = performance.now();

  for (let tick = 0; tick < fingering.ticks.length; tick++) {
    const edges = fingering.ticks[tick] ?? [];
    const pulseState: Record<string, boolean> = {};
    for (const edge of edges) {
      const keyName = EDGE_KEY[edge.action];
      if (keyName) {
        heldState[keyName] = Boolean(edge.down);
        if (edge.down) pulseState[keyName] = true;
      }
    }
    keyRecorder.hold(tick, keyMask(heldState) | keyMask(pulseState));
    drive.edges = edges;
    env.step(drive.held);
    totalTicks = tick + 1;

    if (env.v.runtime.landingMotionTrigger) landingSequence++;
    if (env.v.runtime.collisionMotionHit) collisionSequence++;
    const strength = env.v.consumeCollisionAudioStrength();
    if (strength > 0) {
      collisionEvents.push({
        type: 'collision',
        kind: 'wall',
        slot: 0,
        timeMs: totalTicks * fingering.tickMs,
        strength,
      });
    }

    if (totalTicks % sampleTicks === 0) pushFrame(totalTicks);

    if (env.done) {
      doneReason = typeof env.done === 'string' ? env.done : '';
      const obs = env.obs(false);
      if (doneReason === 'finished' || obs.finished === true || env.outcome === 1) {
        finished = true;
        raceMs = Number.isFinite(env.raceMs) && env.raceMs > 0
          ? env.raceMs
          : totalTicks * fingering.tickMs;
      }
      break;
    }
  }

  pushFrame(totalTicks);
  if (frames.length < 2) {
    throw Error('指法步数不足，无法生成有效回放');
  }

  const route = env.world.getRouteState(env.v);
  const finalLap = Math.max(1, Math.min(fingering.laps, Number(route.lap) || 1));
  const outcome = finished ? 'finished' : (doneReason === 'fell' || doneReason === 'stuck' ? doneReason : 'timeout');
  const clampedRaceMs = finished && raceMs !== null ? Math.min(raceMs, totalTicks * fingering.tickMs) : null;
  const lapTimesMs = Array.isArray(env.lapTimes)
    ? env.lapTimes.filter((v: unknown) => typeof v === 'number' && Number.isFinite(v) && v > 0)
    : [];
  const catalogNames = lookupCatalogNames(trackPath, fingering.kartId, fingering.trackId);
  const resolvedKartName = !isGenericKartName(fingering.kartName)
    ? fingering.kartName
    : (typeof env.profile?.name === 'string' && env.profile.name.trim()
      ? env.profile.name.trim()
      : (catalogNames.kartName ?? `车型 #${fingering.kartId}`));
  const resolvedTrackName = fingering.trackName && fingering.trackName !== fingering.trackId
    ? fingering.trackName
    : (catalogNames.trackName ?? fingering.trackId);

  const racePayload = readRace({
    format: FORMAT,
    version: VERSION,
    metadata: {
      track: {
        id: fingering.trackId,
        name: resolvedTrackName,
        asset: trackAssetPath(fingering.trackId),
      },
      laps: fingering.laps,
      tickMs: fingering.tickMs,
      ticks: totalTicks,
      presentationOffsetMs: 10480,
      audio: { collisionEvents: true },
      kart: {
        id: fingering.kartId,
        name: resolvedKartName,
        chargeBoostBySpeed: env.v.tuning.chargeBoostBySpeed,
      },
      rules: {
        collisions: false,
        collisionBalance: 'neutral',
        slipstream: {
          enabled: false,
          chargeMs: 2500,
          cooldownMs: 3000,
          durationMs: env.v.tuning.draftTick,
          accelerationMultiplier: env.v.tuning.draftMulAccelFactor,
        },
        catchup: false,
        chargerCatchup: false,
      },
      replay: {
        source: 'fingering-replay',
        partial: !finished,
        progressM: route.distance,
        lap: finalLap,
        ...(lapTimesMs.length ? { lapTimes: lapTimesMs } : {}),
      },
    },
    participants: [{
      slot: 0,
      id: 'ai-1',
      name: 'AI 实机',
      kart: { id: fingering.kartId, name: resolvedKartName },
    }],
    state: { columns: [...COLUMNS] },
    frames,
    inputs: {
      keys: [...INPUT_KEYS],
      slots: [{ repeat: fingering.repeat, changes: keyRecorder.changes }],
    },
    events: collisionEvents.sort((a, b) => a.timeMs - b.timeMs),
    standings: [{
      rank: 1,
      slot: 0,
      outcome,
      raceMs: clampedRaceMs,
      distance: route.distance,
      lap: finalLap,
    }],
    provenance: {
      converter: 'fingering-to-race',
      trackSha256: createHash('sha256').update(readFileSync(trackPath)).digest('hex'),
    },
    statistics: {
      contacts: collisionEvents.length,
      wallSeconds: (performance.now() - startedMs) / 1000,
    },
  });

  writeFileSync(outputPath, JSON.stringify(racePayload) + '\n', 'utf8');
  console.log(JSON.stringify({
    ok: true,
    trackId: fingering.trackId,
    trackName: resolvedTrackName,
    kartId: fingering.kartId,
    kartName: resolvedKartName,
    tickMs: fingering.tickMs,
    ticks: totalTicks,
    frames: frames.length,
    finished,
    raceMs: clampedRaceMs,
    lapTimes: lapTimesMs,
    distance: route.distance,
    lap: finalLap,
    wallEvents: collisionEvents.length,
    keyChanges: keyRecorder.changes.length,
  }));
}

main().catch(error => {
  console.error(error?.stack || String(error));
  process.exit(1);
});
