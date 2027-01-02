// The JS engine's side of the parity check: runs the races of bench/env-server.ts on a fixed list of actions and
// writes every tick and every decision as text, each number as the 16 hex digits of its float64 bits.
// `kart-native-env --trace` writes the same layout; tests/parity.py compares the two files and names the first
// value that differs. Bundled next to env-server.ts in the client build copy:
//   node native-trace.mjs <trace.txt> <actions.bin> <track.1s> <param.xml> <numEnvs> <seed> <mode> ...
// actions.bin holds one byte per race per decision. Keep the setup below in step with bench/env-server.ts.
import { readFileSync, writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { RlEnv, buildTrackInfo } from "./kartrl";
import { loadRailRegistry } from "./rail-config";
import { KsvReference } from "./ksv-reference";
import { WeakSpots } from "./weak-spots";

const tracePath = process.argv[2]!, actionsPath = process.argv[3]!;
const [track, param, nArg, seedArg, mode, repeatArg, maxArg, officialArg, lapsArg, gaugeArg, flyingArg, wallArg, startSectionArg, kartArg, localWallArg, localStartArg, localEndArg, equalBranchesArg, wallSpeedArg, , driftGuardArg, miniBoostRewardArg, lowSpeedExceedRewardArg, reverseStartArg, shortcutRewardArg, shortcutPenaltyArg, shortcutPracticeArg, shortcutWallsArg, raceBoosterArg, raceSpeedArg, raceVersionArg, ksvReferenceArg, ksvTimeRewardArg, ksvRouteRewardArg, virtualWallsArg, kartBuildArg, ksvStartArg, weakStartArg, noLinkArg, physicsVersionArg] = process.argv.slice(4);
const finishAware = true;
const N = Number(nArg ?? 8), repeat = Number(repeatArg ?? 2), maxSteps = Number(maxArg ?? 1000);
const evalMode = mode === "eval";
let seed = (Number(seedArg ?? 1) * 2654435761) >>> 0;
const rng = () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

const railConfig = await loadRailRegistry(track!);
const trackId = track!.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, "");
const shared = new KartEnv({ track: track!, trackId, physicsVersion: physicsVersionArg === "1" ? 1 : 2,
  param: param!, laps: evalMode || finishAware ? Number(lapsArg ?? 2) : 1_000_000,
  kartItemId: Number(kartArg ?? 0), kartBuild: kartBuildArg || undefined, shortcutWalls: shortcutWallsArg === "1" && mode !== "eval",
  booster: raceBoosterArg === "1", speedGrade: Number(raceSpeedArg ?? 7), version: raceVersionArg || "国服",
  allowRouteSurfaces: (process.env.KART_EXPERIMENTAL_ROUTE_SURFACES ?? "").split(",").filter(Boolean), railConfig,
  virtualWalls: virtualWallsArg || undefined });
const ksvReference = ksvReferenceArg ? new KsvReference(JSON.parse(readFileSync(ksvReferenceArg, "utf8"))) : undefined;
const ksvTimeReward = Number(ksvTimeRewardArg ?? 0), ksvRouteReward = Number(ksvRouteRewardArg ?? 0);
const ksvStartProb = Number(ksvStartArg || 0);
const equalBranches = equalBranchesArg === "1";
const info = buildTrackInfo(shared, equalBranches);
const weakStartProb = Number(weakStartArg || 0);
const weakSpots = evalMode ? undefined : new WeakSpots(shared.road.sections.length, info.starts, info.next, info.chord);
const envs = Array.from({ length: N }, () => new RlEnv(shared, info,
    { repeat, maxSteps, officialProb: evalMode ? 1 : Number(officialArg ?? 0.25), rng, finishAware,
     gaugeReward: Number(gaugeArg ?? 0), flyingStart: flyingArg === "1", wallPenalty: wallArg === undefined ? undefined : Number(wallArg),
     startSection: Number(startSectionArg ?? -1) >= 0 ? Number(startSectionArg) : undefined,
     localWallPenalty: Number(localWallArg ?? 0), localSectionStart: Number(localStartArg ?? -1),
      localSectionEnd: Number(localEndArg ?? -1), wallSpeedPenalty: Number(wallSpeedArg ?? 0), finishDriftGuard: driftGuardArg !== "0",
      miniBoostReward: Number(miniBoostRewardArg ?? 0), lowSpeedExceedReward: Number(lowSpeedExceedRewardArg ?? 0),
      reverseStart: reverseStartArg === "1", shortcutReward: Number(shortcutRewardArg ?? 0),
      shortcutPenalty: Number(shortcutPenaltyArg ?? 0), shortcutPractice: Number(shortcutPracticeArg ?? 0),
      ksvReference, ksvTimeReward, ksvRouteReward, ksvStartProb, weakStartProb, weakSpots, noLink: noLinkArg === "1" }));

// ---- the text layout ------------------------------------------------------------------------------------------
const cell = new Float64Array(1), bits = new BigUint64Array(cell.buffer);
const hex = (value: number | boolean): string => { cell[0] = Number(value); return bits[0]!.toString(16).padStart(16, "0"); };
const NUMBER_NAMES = ["triggerTimer", "driftGaugeElapsed", "pendingGauge", "committedGauge", "teamGaugeValue", "teamGaugeTickMs",
  "teamGaugeCharge", "instantGauge", "instantWallPreSpeedKmh", "instantWallCollisionAnchorMs", "instantWallCooldownAnchorMs",
  "resetRefillInitial", "resetRefillRemaining", "resetRefillAnchorMs", "wallCollisionPreSpeedKmh", "wallCollisionAnchorMs",
  "resultCrashAnchorMs", "resultCrashCount", "resultBoosterCount", "currentUpdateMs", "currentReverseSnapshot",
  "lastCommittedPending", "reverseAccumulator", "steeringEnvelope", "steeringAngle", "tireTransient",
  "motorcycleDriftTimestampMs", "motorcycleTransientTorque", "triggerRawSteer", "roadTransient", "driftDecay", "tireEnvelope",
  "tireEnvelopeRate", "driftLifecycleB44", "driftLifecycleB50", "physicsState", "stateRemainingMs", "dualBoosterMode",
  "dualBoosterState", "driveScale", "liveForwardAccel", "liveDragFactor", "steeringExponentialScale", "dragScale",
  "gravityDivisor", "gravityAnchorMs", "chargerBoosterUses", "chargerActivations", "chargerPendingUses", "chargerExpiryMs",
  "animationSlot", "teamSlotWindowEndMs", "localForwardSpeed", "localRightSpeed", "localUpSpeed", "bodySpeed",
  "massGravityForce", "cachedDisplaySpeedKmh", "landingShockAudioStrength", "collisionMotionStrength",
  "collisionAudioStrength", "steeringCollisionAudioGain", "roadCooldown", "motionMode", "railCaptureTimeout",
  "railCaptureDelay", "railEntryTimerA", "railEntryTimerB", "railReturnTimer", "railBadGeometryTimer", "railScalar0",
  "railScalar1", "railScalar2", "railEntryMarker", "obstacleSuppressionRemainingMs", "pressState",
  "automaticResetLowCollisionTime", "automaticResetHighCollisionTime", "automaticResetObstacleTime",
  "collisionResponseMagnitudeB6C", "eventScaleAnchorMs", "eventScaleDurationMs", "eventScaleMode", "teamGaugeSettledAtMs",
  "dualReadyRemainingMs", "speedSlotReorderedAtMs", "catchupDragScale", "catchupSteeringScale", "draftAccelerationScale",
  "chargerDurationScale"];
const FLAG_NAMES = ["activeDrift", "triggerPhase", "oneSubstepDrift", "delayedDriftRequest", "driftGaugeWindow",
  "teamGaugeFullPending", "instantAccelerationActive", "tachometerIncGauge", "tachometerGaugePreserveMarker",
  "driftTailLatch", "forwardOneShot", "dualBoosterTeam", "raceMotionLocked", "driveSteeringSuppressed",
  "fullPhysicsBypass", "interactionActive", "chargerEnabled", "chargerActive", "mrContact", "hwContact", "contactWorking",
  "contactRisingEdge", "landingMotionTrigger", "shockWaveRequest", "freeOrientationLatch", "collisionMotionHit",
  "strongLateralCollision", "railResetRequest", "obstacleSuppressionLatch", "pressProtected1C0", "automaticResetRequest",
  "visualScaleRestorePending", "speedSlotReorderedEdge", "dualActiveSpeedLocked"];
const xyz = (name: string) => [`${name}.x`, `${name}.y`, `${name}.z`];
const four = (name: string) => [0, 1, 2, 3].map(i => `${name}[${i}]`);
const TICK_NAMES = ["now", ...xyz("position"), ...xyz("linearVelocity"), ...xyz("angularVelocity"), ...xyz("right"),
  ...xyz("forward"), ...xyz("up"), ...NUMBER_NAMES, ...FLAG_NAMES, ...xyz("gravity"), ...xyz("specialNormal"),
  ...xyz("visualScaleA"), ...xyz("eventScalePrimary"), "speedSlots[0]", "speedSlots[1]", ...four("compression"),
  ...four("compressionDelta"), ...four("hit"), "grounded", ...xyz("averageNormal"), "state.boostGauge", "state.nitro",
  "state.boostTime", "state.drifting", "state.driftDirection", "state.driftTime", "state.forwardSpeed",
  "state.lateralSpeed", "state.yawRate", "state.steering", "state.slipAngle", "state.heading", "state.trackProgress",
  "route.section", "route.lap", "route.localDistance", "route.completedDistance", "route.distance", "env.done",
  "env.rescues", "animation.state", "obstacles.triangles", "obstacles.hashA", "obstacles.hashB", "obstacles.surface",
  "wheels.obstacleRayHit"];
const DONE = { "": 0, finished: 1, fell: 2, stuck: 3 } as const;

/** Every animator's current triangles as a count and two 32-bit hashes of their float64 bits (ObstacleManager::digest). */
const digestCell = new Float64Array(1), digestWords = new Uint32Array(digestCell.buffer);
function obstacleDigest(env: any): [number, number, number] {
  let a = 2166136261, b = 0x9e3779b9, count = 0;
  const mix = (value: number) => {
    let lo: number, hi: number;
    if (value !== value) { lo = 0; hi = 0x7ff80000; }
    else { digestCell[0] = value; lo = digestWords[0]!; hi = digestWords[1]!; }
    a = Math.imul(a ^ lo, 16777619); a = Math.imul(a ^ hi, 16777619);
    b = Math.imul(b ^ hi, 2246822519); b = Math.imul(b ^ lo, 3266489917);
  };
  for (const triangle of env.obstacles?.snapshot() ?? []) {
    for (const point of [triangle.a, triangle.b, triangle.c, triangle.normal, triangle.motion]) { mix(point.x); mix(point.y); mix(point.z); }
    mix(triangle.velFactor);
    count += 1;
  }
  return [count, a >>> 0, b >>> 0];
}

const lines: string[] = [`F ${TICK_NAMES.join(" ")}`];
const vec = (v: any) => [v.x, v.y, v.z];
function tick(index: number, rl: RlEnv): void {
  const env: any = rl.env, v = env.v, runtime = v.runtime, st = v.state, route = env.world.getRouteState(v);
  const values: (number | boolean)[] = [env.now, ...vec(v.body.position), ...vec(v.body.linearVelocity),
    ...vec(v.body.angularVelocity), ...vec(v.body.right), ...vec(v.body.forward), ...vec(v.body.up),
    ...Array.from(runtime.numbers as Float64Array), ...Array.from(runtime.flags as Uint8Array, flag => flag !== 0),
    ...vec(runtime.gravity), ...vec(runtime.specialNormal), ...vec(runtime.visualScaleA), ...vec(runtime.eventScalePrimary),
    runtime.speedSlots[0] ?? -9, runtime.speedSlots[1] ?? -9, ...v.wheels.compression, ...v.wheels.compressionDelta,
    ...v.wheels.hit, v.wheels.grounded, ...vec(v.wheels.averageNormal), st.boostGauge, st.nitro, st.boostTime, st.drifting,
    st.driftDirection, st.driftTime, st.forwardSpeed, st.lateralSpeed, st.yawRate, st.steering, st.slipAngle, st.heading,
    st.trackProgress, route.section, route.lap, route.localDistance, route.completedDistance, route.distance,
    DONE[env.done as keyof typeof DONE], env.rescues, env.animation.state,
    ...obstacleDigest(env), env.world.obstacleSurface?.triangles.length ?? 0, v.wheels.obstacleRayHit];
  if (values.length !== TICK_NAMES.length) throw new Error(`tick layout: ${values.length} values for ${TICK_NAMES.length} names`);
  lines.push(`K ${index} ${values.map(hex).join(" ")}`);
}
const observation = (rl: RlEnv) => Array.from(rl.obs, hex).join(" ");

envs.forEach((rl, index) => {
  const env: any = rl.env, step = env.step.bind(env);
  env.step = (keys: unknown) => { const result = step(keys); tick(index, rl); return result; };
});
const actions = readFileSync(actionsPath);
writeFileSync(tracePath, "");
envs.forEach((e, i) => { e.reset(); lines.push(`R ${i} ${observation(e)}`); });
for (let row = 0; (row + 1) * N <= actions.length; row++) {
  envs.forEach((e, i) => {
    const [reward, done] = e.step(actions[row * N + i]! % 96);
    lines.push(`D ${i} ${[reward, done, e.outcome, e.progress, e.steps, e.raceMs, e.lastAction, e.link.links, e.link.blocked].map(hex).join(" ")} ${observation(e)}`);
    if (done) { e.reset(); lines.push(`R ${i} ${observation(e)}`); }
  });
  if (lines.length > 20000) { writeFileSync(tracePath, lines.join("\n") + "\n", { flag: "a" }); lines.length = 0; }
}
writeFileSync(tracePath, lines.join("\n") + (lines.length ? "\n" : ""), { flag: "a" });
