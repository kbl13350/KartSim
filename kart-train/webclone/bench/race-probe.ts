// node race-probe.mjs <track.1s> <driver.json> <output.json> [seconds=180] [collisions=1] [slipstream=1] [catchup=1] [racers=8]
//   [faithful=0] [trackId] [virtualWalls] [trajectory.json: the faithful solo's per-tick keys, for the live page]
import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { KartEnv } from "./kartenv";
import { FaithfulSolo, RaceProbe } from "./race-probe-core";
import { Policy } from "../live/live-policy";
import { Driver } from "../live/live-driver";
import { Observer, buildLiveTrack } from "../live/live-observe";
import { solverInfo } from "upstream:kart-pair";
import { COLUMNS, FORMAT, INPUT_KEYS, InputRecorder, VERSION, keyMask, readRace, trackAssetPath } from "../race/race-format.mjs";
import { decodeAction } from "./action-space";
import { loadLineup } from "../race/race-lineup.mjs";
import { loadRailRegistry } from "./rail-config";
import { REPLAY_KEYS, edgesBetween, parseTrajectory, standardConfiguration, standardProblems, type ReplayEdge } from "../live/live-trajectory";

const [track, driverPath, output, secondsArg = "180", collisionArg = "1", draftArg = "1", catchupArg = "1",
  racersArg = "8", faithfulArg = "0", trackIdArg = "", virtualWallsArg = "", trajectoryArg = ""] = process.argv.slice(2);
if (!track || !driverPath || !output)
  throw Error("usage: race-probe.mjs <track.1s> <driver.json> <output.json> [seconds=180] [collisions=1] [slipstream=1] [catchup=1] [racers=8] [faithful=0]");
const racers = Number(racersArg);
if (!Number.isInteger(racers) || racers < 1 || racers > 8) throw Error("racers must be 1–8");
const faithful = faithfulArg === "1";
if (faithful && racers !== 1) throw Error("faithful replay supports exactly one racer");
if (trajectoryArg && !faithful) throw Error("the key trajectory is recorded from the faithful solo replay only");
const lineup = loadLineup(driverPath, racers);
const file = lineup[0].file;
const seconds = Number(secondsArg);
const baseTrackId = track.split(/[\\/]/).pop()!.replace(/-track\.1s$/i, "");
const trackId = trackIdArg || baseTrackId;
if (!/^[A-Za-z0-9_-]+$/.test(trackId) || !/^[A-Za-z0-9_-]+$/.test(baseTrackId)) throw Error("invalid track id");
const raceOf = (model: any) => ({ speed: Number(model.speed ?? 7), version: String(model.speedVersion ?? "国服"),
  booster: Number(model.booster ?? (model.mode === "组队" ? 1 : 0)) === 1 });
const raceSettings = raceOf(file);
const railConfig = await loadRailRegistry(track);
for (const entry of lineup) {
  const model = entry.file;
  if (typeof model.track !== 'string' || model.track.toLowerCase() !== trackId.toLowerCase() ||
      model.laps !== file.laps || (model.kart ?? 0) !== (file.kart ?? 0))
    throw Error(`选手 ${entry.name} 的赛道、圈数或车型不一致`);
  if (JSON.stringify(raceOf(model)) !== JSON.stringify(raceSettings)) throw Error(`选手 ${entry.name} 的模式或速度不一致`);
  // Every racer drives the one kart the track is loaded with, so a field of mixed garage builds cannot be raced.
  if ((model.build ?? "") !== (file.build ?? "")) throw Error(`选手 ${entry.name} 的车辆改装不一致`);
  if (model.tickMs !== 16 || !Number.isInteger(model.repeat) || model.repeat < 1 || model.obsDim !== 82 ||
    !Number.isInteger(file.laps) || file.laps < 1 || !Number.isFinite(seconds) || seconds <= 0 || seconds > 300 ||
    ![collisionArg, draftArg, catchupArg].every(arg => ["0", "1"].includes(arg))) throw Error("Invalid driver timing, observation format, laps or probe limits");
}

// A virtual map reuses its base track; wall documents are keyed by the base id.
// The race that is written out as a 指法 file is driven under the rule of the game's AI 榜: the automatic dual
// booster is off and the environment taps the booster key for it, so the taps are in the file (KartEnv "assist").
const shared = new KartEnv({ track, trackId: baseTrackId, param: "", laps: file.laps, kartItemId: file.kart ?? 0,
  kartBuild: file.build || undefined, speedGrade: raceSettings.speed, version: raceSettings.version, booster: raceSettings.booster,
  railConfig, virtualWalls: virtualWallsArg || undefined, dualBoost: trajectoryArg ? "assist" : "auto" });

type DraftView = { presentationVisible: boolean; windowActive: boolean; chargeStart?: number;
  cooldownStart?: number; multiplier: number; count: number };
const neutralDraft: DraftView = { presentationVisible: false, windowActive: false, multiplier: 1, count: 0 };
const carColumns = (env: KartEnv, slot: number, draft: DraftView,
  landingSequence: number, collisionSequence: number) => {
  const v = env.v, b = v.body, state = v.state, runtime = v.runtime, round = (n: number) => Math.round(n * 1000) / 1000;
  const route = env.world.getRouteState(v);
  return [b.position.x, b.position.y, b.position.z, b.right.x, b.right.y, b.right.z,
    b.up.x, b.up.y, b.up.z, b.forward.x, b.forward.y, b.forward.z,
    v.displaySpeedKmh(), route.distance, route.lap, runtime.collisionMotionHit ? 1 : 0,
    env.obs(false).boosting ? 1 : 0,
    state.vx, state.vy, state.vz, state.steering, state.motorcyclePresentation,
    ...state.wheelCompression, env.acc.snapshot().rawSteer, runtime.tireTransient,
    runtime.physicsState, state.forwardSpeed, runtime.instantAccelerationActive ? 1 : 0,
    landingSequence, collisionSequence, runtime.collisionMotionStrength,
    v.driveCameraRuntime().visualScaleMode, v.dualBoosterMode(),
    state.visualScale.x, state.visualScale.y, state.visualScale.z,
    draft.presentationVisible && !draft.windowActive ? 1 : 0,
    draft.chargeStart === undefined ? 0 : Math.min(1, (env.now - draft.chargeStart) / 2500),
    draft.windowActive ? 1 : 0, draft.multiplier, draft.count,
    draft.cooldownStart === undefined ? 0 : Math.max(0, draft.cooldownStart + 3000 - env.now),
    state.drifting ? 1 : 0, v.dualBoosterState(), runtime.landingShockAudioStrength].map(round);
};

/** The keys RlEnv.step() holds for one action, as the replay's key mask. */
const actionMask = (action: number) => {
  const [steer, accel, drift, boost, exceed] = decodeAction(action);
  return keyMask({ left: steer === 1 || steer === 3, right: steer === 2 || steer === 3, up: accel === 1,
    down: accel === 2, drift: drift === 1, boost: boost === 1, exceed: exceed === 1 });
};
const inputsOf = (records: InputRecorder[]) => ({ keys: [...INPUT_KEYS],
  slots: records.map((record, slot) => ({ repeat: lineup[slot]!.file.repeat, changes: record.changes })) });

/** The row the live page records and checks per physics tick (live-hook.ts row()). */
const trajectoryRow = (env: KartEnv, action: number) => {
  const v = env.v, p = v.body.position, u = v.body.linearVelocity;
  return [p.x, p.y, p.z, u.x, u.y, u.z, v.state.boostGauge, v.state.nitro, v.runtime.physicsState, v.runtime.animationSlot, action];
};

/**
 * Record the faithful solo as a 指法标准 file (FINGERING_STANDARD.md at the repository root): every physics tick's
 * ordered key events, plus the keys held and the kart state after the tick, from the same run as the replay.
 * The events are the keyboard's: what changes between one tick's held keys and the next, in the order KartEnv
 * dispatches them (its KEY_ORDER, the page's KEYS). In front of them go the booster-key taps the environment made
 * to arm the dual booster (KartEnv "assist"): the game's AI 榜 has no automatic dual booster, the file needs them.
 */
function recordTrajectory(solo: FaithfulSolo) {
  const env: any = solo.env, start = trajectoryRow(env, 0);
  const ticks: { tick: number; timeMs: number; action: number; keys: Record<string, boolean>; edges: ReplayEdge[]; state: number[] }[] = [];
  let held: Record<string, boolean> = {};
  const step = env.step.bind(env);
  env.step = (keys: any) => {
    if (env.done) return step(keys);
    const result = step(keys);
    const now = Object.fromEntries(REPLAY_KEYS.map(key => [key, !!keys[key]]));
    const tap: ReplayEdge[] = (env.lastTap ?? []).map((edge: ReplayEdge) => ({ action: edge.action, down: edge.down }));
    ticks.push({ tick: ticks.length, timeMs: ticks.length * env.tickMs, action: solo.action,
      keys: now, edges: [...tap, ...edgesBetween(held, now)], state: trajectoryRow(env, solo.action) });
    held = now;
    return result;
  };
  return (outcome: string) => {
    const finished = outcome === "finished", repeat = file.repeat, tickMs = env.tickMs;
    // The page's race clock reads 0 on the tick of the start instant, the trainer's one tick: one tick less here.
    const raceMs = Math.max(0, (finished ? solo.raceMs : ticks.length * tickMs) - tickMs);
    const notes = ["按键由训练模型在本地物理环境逐拍跑出，车辆状态为同一场模拟的实际状态"];
    if (!finished) notes.push(`这一场没有跑完（${outcome}），记录到停止为止`);
    // A reset replaces the kart's input queue and the training environment presses the held keys again by itself;
    // the events stay the keyboard's. Replaying them in another runtime depends on that runtime's own reset.
    if (env.rescues > 0) notes.push(`途中发生过 ${env.rescues} 次自动复位：按键事件仍是键盘上的按下/松开，换到别的环境重放时结果取决于那边的复位规则`);
    // A virtual map is the base track plus training-only air walls. The game has the base track only, so that is
    // the file's track; the walls the run was driven with are named beside it.
    if (trackId !== baseTrackId) notes.push(`在带空气墙的训练图 ${trackId} 上跑出：游戏里没有这些墙，这一场要是蹭到过空气墙，换到游戏里走线会不同`);
    // The garage build (改装) the model was trained with travels as race.build. The game's AI 榜 drives stock karts only.
    if (file.build) notes.push(`用改装后的车辆跑出（改装码 ${file.build}）：游戏的 AI 榜只用原厂车，上榜后走线和成绩会不同`);
    // 禁止 Link: the model was trained and is driven with the Link guard, so these keys hold no Link start.
    if (file.noLink) notes.push("按“禁止 Link”跑出：没有一次起漂是在前一次漂移的小喷还没触发、前进键一直按着的时候开始的");
    // Trained with the automatic dual booster, exported under the AI 榜's rule: the taps that arm it are key events.
    notes.push(`按游戏 AI 榜的规则（关闭自动双喷）跑出：双喷由指法里的氮气键点按触发，其中 ${env.taps} 次是导出时替模型补上的`);
    const tuning = Object.fromEntries(Object.entries(env.v.tuning)
      .filter(([, value]) => typeof value === "boolean" || typeof value === "number" && Number.isFinite(value)));
    const profile = shared.profile;
    const trajectory = { format: "kart-ai-live-trajectory-v1", physicsVersion: env.physicsVersion, source: "training-model", exportedAt: new Date().toISOString(),
      // The race these keys were made for, as the game's AI 榜 reads it. The trainer starts in the middle of the grid (slot 0).
      conversion: { sourceConfiguration: standardConfiguration({ trackId: baseTrackId, kart: file.kart ?? 0,
        region: raceSettings.version, speed: raceSettings.speed, booster: raceSettings.booster, startSlot: 0 }) },
      model: { job: file.source ?? null, trainingSeconds: file.seconds ?? null, driverSha256: lineup[0].sha256,
        stateProvenance: "local-physics-simulation", measuredRaceMs: finished ? raceMs : null, finished },
      environment: { tuning, rules: { shape: { ...profile.box }, clipMs: profile.clipMs, visual: {
        autoChargeLowSpeed: profile.visual.autoChargeLowSpeed, transformTime: profile.visual.transformTime,
        isTransformAutoCharge: profile.visual.isTransformAutoCharge } } },
      race: { trackId: baseTrackId, ...(trackId !== baseTrackId ? { trainingMap: trackId } : {}), trackName: file.name || trackId, kart: { itemId: file.kart ?? 0, name: file.kartName || `车型 ${file.kart ?? 0}` },
        flyingPet: { equipped: false, itemId: null }, laps: file.laps, tickMs, repeat,
        mode: file.mode ?? "个人", speedVersion: file.speedVersion ?? "国服", speedTier: file.speedTier ?? "标准",
        ...(file.build ? { build: file.build } : {}),
        ...(file.noLink ? { noLink: true } : {}),
        speed: raceSettings.speed, booster: raceSettings.booster ? 1 : 0, dualBoostAuto: false, dualBoostTaps: env.taps,
        raceMs, ticks: ticks.length, state: outcome, notes },
      timing: { tickMs, tickHz: 1000 / tickMs, repeat, decisionMs: tickMs * repeat, decisionHz: 1000 / (tickMs * repeat),
        actionGranularity: "per-physics-tick" },
      keys: { order: [...REPLAY_KEYS], labels: { up: "前进", down: "刹车/后退", left: "左转", right: "右转", drift: "漂移", boost: "加速器", exceed: "超越" } },
      start, ticks };
    parseTrajectory(trajectory); // never hand out a file the live page would refuse,
    const problems = standardProblems(trajectory); // nor one that is not a standard file
    if (problems.length) throw Error(`导出的指法不符合指法标准：${problems.join("；")}`);
    return trajectory;
  };
}

if (faithful) {
  const policy = new Policy(file);
  const solo = new FaithfulSolo(shared, file.repeat, file.finishDriftGuard === true,
    file.finishAware !== false, file.equalBranches === true, file.noLink === true);
  const frames: { tick: number; cars: number[][] }[] = [];
  const collisionEvents: { type: "collision"; kind: "wall"; slot: number; timeMs: number; strength: number }[] = [];
  let landingSequence = 0, collisionSequence = 0;
  const started = performance.now();
  const record = () => {
    const last = frames[frames.length - 1];
    if (last?.tick === solo.ticks) return;
    frames.push({ tick: solo.ticks, cars: [carColumns(solo.env, 0, neutralDraft, landingSequence, collisionSequence)] });
  };
  record();
  const maxTicks = Math.ceil(seconds * 1000 / shared.tickMs);
  const keyRecord = new InputRecorder();
  const trajectory = trajectoryArg ? recordTrajectory(solo) : undefined;
  while (solo.ticks < maxTicks && !solo.done) {
    const decisionTick = solo.ticks;
    solo.step(policy.act(solo.rl.obs));
    // One decision holds the same keys for every physics tick it advanced.
    keyRecord.hold(decisionTick, actionMask(solo.action));
    if (solo.env.v.runtime.landingMotionTrigger) landingSequence++;
    if (solo.env.v.runtime.collisionMotionHit) collisionSequence++;
    const strength = solo.env.v.consumeCollisionAudioStrength();
    if (strength > 0) collisionEvents.push({ type: "collision", kind: "wall", slot: 0,
      timeMs: solo.ticks * shared.tickMs, strength });
    record();
  }
  record();
  const route = solo.env.world.getRouteState(solo.env.v);
  const outcome = solo.outcome === 1 ? "finished" : solo.outcome === 2 ? "fell"
    : solo.outcome === 5 || solo.outcome === 0 ? "timeout" : "stuck";
  const result = readRace({ format: FORMAT, version: VERSION,
    metadata: { track: { id: trackId, name: file.name || trackId, asset: trackAssetPath(trackId) },
      laps: file.laps, tickMs: shared.tickMs, ticks: solo.ticks, presentationOffsetMs: 10480,
      audio: { collisionEvents: true },
      kart: { id: file.kart ?? 0, name: file.kartName || `车型 ${file.kart ?? 0}`,
        chargeBoostBySpeed: solo.env.v.tuning.chargeBoostBySpeed },
      rules: { collisions: false, collisionBalance: "neutral",
        slipstream: { enabled: false, chargeMs: 2500, cooldownMs: 3000,
          durationMs: solo.env.v.tuning.draftTick, accelerationMultiplier: solo.env.v.tuning.draftMulAccelFactor },
        catchup: false, chargerCatchup: false } },
    participants: lineup.map(({ slot, id, name, driverPath, sha256, file }) => ({ slot, id, name,
      model: { source: driverPath, sha256, trainingRun: file.source } })),
    state: { columns: [...COLUMNS] }, frames, inputs: inputsOf([keyRecord]),
    events: collisionEvents.sort((a, b) => a.timeMs - b.timeMs),
    standings: [{ rank: 1, slot: 0, outcome, raceMs: outcome === "finished" ? solo.raceMs : null,
      distance: route.distance, lap: solo.env.obs(false).lap }],
    provenance: { ...solverInfo, trackSha256: createHash("sha256").update(readFileSync(track)).digest("hex") },
    statistics: { contacts: collisionEvents.length, wallSeconds: (performance.now() - started) / 1000,
      trace: [], slipstreamCounts: [0], catchup: { affectedTicks: [0], minDrag: [1], maxGap: [0] } },
    experimental: true, opponentObservations: false, training: false });
  writeFileSync(output, JSON.stringify(result) + "\n");
  if (trajectory) writeFileSync(trajectoryArg, JSON.stringify(trajectory(outcome)));
  console.log(JSON.stringify({ ...result, frames: undefined, events: undefined, inputs: undefined,
    statistics: { ...result.statistics, trace: undefined, collisionAudioEvents: collisionEvents.length,
      keyChanges: keyRecord.changes.length } }));
  process.exit(0);
}

const race = new RaceProbe(shared, collisionArg === "1", draftArg === "1", catchupArg === "1", lineup.length);
for (const { file } of lineup) {
  if (file.rules) {
    const v = race.envs[0].v;
    for (const [key, value] of Object.entries(file.rules.shape ?? {}))
      if (v.collisionShape[key] !== value) throw Error(`Driver collision shape differs: ${key}`);
    if (JSON.stringify(file.rules.clipMs) !== JSON.stringify(shared.profile.clipMs))
      throw Error("Driver animation clips differ from the installed kart profile");
    for (const [key, value] of Object.entries(file.rules.visual ?? {}))
      if ((shared.profile.visual as any)[key] !== value) throw Error(`Driver visual rules differ: ${key}`);
  }
  if (file.tuning) for (const [key, value] of Object.entries(file.tuning)) {
    const current = race.envs[0].v.tuning[key];
    // Same tolerance as the live page: wheelPosition is stored as float32 by the renderer.
    const same = typeof value !== "number" ? current === value
      : typeof current === "number" && (key === "wheelPosition" ? Math.fround(current) === Math.fround(value)
        : Math.abs(current - value) <= 1e-9 * Math.max(1, Math.abs(value)));
    if (!same) throw Error(`Driver tuning differs: ${key}`);
  }
}
const liveTrack = buildLiveTrack(shared.road.sections, shared.world.surface, baseTrackId, shared.road.firstSection);
const drivers = lineup.map(({ file }) => new Driver(new Policy(file),
  new Observer(shared.world.surface, liveTrack, 82, file.laps, file.finishDriftGuard === true)));
const trace: unknown[] = [];
const frames: { tick: number; cars: number[][]; catchup?: { gap: number; drag: number; steering: number }[] }[] = [];
const collisionEvents: { type: "collision"; kind: "wall" | "kart"; slot: number; timeMs: number; strength: number }[] = [];
const landingSequences = Array(lineup.length).fill(0), collisionSequences = Array(lineup.length).fill(0);
const keyRecords = lineup.map(() => new InputRecorder());
const compactFrame = () => frames.push({ tick: race.ticks,
  ...(race.catchupEnabled ? { catchup: race.catchup.states.map(state => ({ ...state })) } : {}),
  cars: race.envs.map((env, slot) => carColumns(env, slot,
    { ...race.draft.states[slot]!, multiplier: race.draft.multipliers[slot]!, count: race.draft.counts[slot]! },
    landingSequences[slot]!, collisionSequences[slot]!)) });
const start = performance.now();
const sample = () => trace.push({ tick: race.ticks, contacts: race.contacts,
  cars: race.envs.map((env, slot) => ({ slot, ...env.obs(!!env.v.runtime.collisionMotionHit) })) });
sample();
compactFrame();
while (race.ticks < Math.ceil(seconds / 0.016) && race.envs.some(env => !env.done)) {
  // Every driver observes the preceding shared tick before any physics is advanced.
  const keys = race.envs.map((env, i) => {
    const route = env.world.getRouteState(env.v);
    return env.done ? {} : drivers[i].beforeTick(env.v, route.section, route);
  });
  // The driver reuses one keys object, so take the mask before the next tick changes it.
  keys.forEach((held, slot) => keyRecords[slot]!.hold(race.ticks, keyMask(held)));
  race.step(keys);
  race.envs.forEach((env, slot) => {
    if (env.v.runtime.landingMotionTrigger) landingSequences[slot]++;
    if (env.v.runtime.collisionMotionHit) collisionSequences[slot]++;
    // Consume the native audio accumulator every physics tick. Motion strength resets before
    // the next tick and cannot carry a one-tick impact through the 32 ms visual snapshots.
    const strength = env.v.consumeCollisionAudioStrength();
    if (strength > 0) collisionEvents.push({ type: "collision", kind: "wall", slot,
      timeMs: race.ticks * shared.tickMs, strength });
  });
  // Native pair responses drive collision motion but do not set the wall-audio accumulator.
  for (const { slot, strength } of race.kartImpacts)
    collisionEvents.push({ type: "collision", kind: "kart", slot,
      timeMs: race.ticks * shared.tickMs, strength });
  race.envs.forEach((env, i) => drivers[i].afterTick(env.v));
  if (race.ticks % 2 === 0) compactFrame();
  if (race.ticks % 60 === 0) sample();
}
sample();
if (race.ticks % 2) compactFrame();
const standings = race.envs.map((env, slot) => ({ slot,
  outcome: env.done || "timeout", raceMs: env.done === "finished" ? env.raceMs : null,
  distance: env.world.getRouteState(env.v).distance, lap: env.obs(false).lap,
})).sort((a, b) => a.raceMs !== null && b.raceMs !== null ? a.raceMs - b.raceMs || a.slot - b.slot
  : a.raceMs !== null ? -1 : b.raceMs !== null ? 1 : b.distance - a.distance || a.slot - b.slot);
const result = readRace({ format: FORMAT, version: VERSION,
  metadata: { track: { id: trackId, name: file.name || trackId, asset: trackAssetPath(trackId) },
    laps: file.laps, tickMs: shared.tickMs, ticks: race.ticks, presentationOffsetMs: 10480,
    audio: { collisionEvents: true },
    kart: { id: file.kart ?? 0, name: file.kartName || `车型 ${file.kart ?? 0}`,
      chargeBoostBySpeed: race.envs[0].v.tuning.chargeBoostBySpeed },
    rules: { collisions: race.collisions, collisionBalance: "neutral",
      slipstream: { enabled: race.slipstream, chargeMs: 2500, cooldownMs: 3000,
        durationMs: race.envs[0].v.tuning.draftTick, accelerationMultiplier: race.envs[0].v.tuning.draftMulAccelFactor },
      catchup: race.catchupEnabled, chargerCatchup: false } },
  participants: lineup.map(({ slot, id, name, driverPath, sha256, file }) => ({ slot, id, name,
    model: { source: driverPath, sha256, trainingRun: file.source } })),
  state: { columns: [...COLUMNS] }, frames, inputs: inputsOf(keyRecords),
  events: [...race.draft.events.map(event => ({ type: "slipstream-burst", slot: event.slot, timeMs: event.raceMs })),
    ...collisionEvents].sort((a, b) => a.timeMs - b.timeMs || a.slot - b.slot),
  standings: standings.map((row, i) => ({ rank: i + 1, ...row })),
  provenance: { ...solverInfo, trackSha256: createHash("sha256").update(readFileSync(track)).digest("hex") },
  statistics: { contacts: race.contacts, wallSeconds: (performance.now() - start) / 1000, trace,
    slipstreamCounts: race.draft.counts.slice(0, lineup.length),
    catchup: { affectedTicks: race.catchup.affectedTicks.slice(0, lineup.length),
      minDrag: race.catchup.minDrag.slice(0, lineup.length), maxGap: race.catchup.maxGap.slice(0, lineup.length) } },
  experimental: true, opponentObservations: false, training: false });
writeFileSync(output, JSON.stringify(result) + "\n");
console.log(JSON.stringify({ ...result, frames: undefined, events: undefined, inputs: undefined,
  statistics: { ...result.statistics, trace: undefined,
    collisionAudioEvents: collisionEvents.length, slipstreamEvents: race.draft.events.length,
    keyChanges: keyRecords.map(record => record.changes.length) } }));
