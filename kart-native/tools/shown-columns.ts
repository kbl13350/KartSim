// What trace-player.ts and trace-room.ts share: the columns `shown.…`, the structs the client shows and sounds (KcState,
// KcTrackState, KcSoundState) in their order, each value from where the web's pictures, gauges and sounds take it.
import { drivingWrongWay, sampleWrongWay } from "@head/ui/wrong-way-warning.ts";
import { Digest, f32, putDigest, type Rows, type WebTrack } from "./web-race";

/** What the client only gets as numbers that go up, and the numbers beside them. */
export class ShownCounts {
  effects = 0; landing = 0; collision = 0; strength = 0; crash = 0; full = 0; kept = 0; boosters = 0; teleports = 0; resets = 0;
  /** remote-vehicle-motion.ts, after every tick. */
  motions({ landingMotionTrigger, collisionMotionHit, collisionMotionStrength }: any): void {
    if (landingMotionTrigger) this.landing++;
    if (collisionMotionHit) { this.collision++; this.strength = collisionMotionStrength; }
  }
}

/** What kart-audio-runtime.ts is given in a frame. */
export interface Heard { crash: number; scrape: number; landed: boolean; landing: number; road: string | undefined; speed: number }

export interface Shown {
  vehicle: any; track: WebTrack; counts: ShownCounts; heard: Heard; warpNext: any; warpAgeMs: number; reset: { phase: number; startMs: number };
  traps: { hits: number; last: number }; animation: { state: number };
  /** The clock of the frame, and the race's as the client counts it. */
  now: number; raceMs: number; finished: boolean; finishMs: number;
  /** RaceEvent bits. */ events: number;
  racing: boolean; warpHudHidden: boolean;
}

export function putShown(rows: Rows, shown: Shown): void {
  const { vehicle, track, counts, heard, warpNext, reset, now: frame } = shown, { runtime, tuning, state, body } = vehicle, { world, hits } = track;
  const camera = vehicle.driveCameraRuntime(), drift = vehicle.driftVisualRuntime(), gauges = vehicle.timeAttackTachometerGauges(), speed = vehicle.timeAttackTachometerSpeed(), exceed = vehicle.timeAttackTachometerExceed(),
    charger = vehicle.timeAttackTachometerCharger(), collision = vehicle.timeAttackTachometerCollision(), result = vehicle.timeAttackResultCounts(), route = world.getRouteState(vehicle), slots = vehicle.timeAttackSpeedSlots();
  const put = (name: string, value: number | boolean | undefined): void => rows.put(`shown.${name}`, value ?? 0), single = (name: string, value: number | undefined): void => put(name, f32(value ?? 0));
  const point = (name: string, p: { x: number; y: number; z: number }): void => { single(`${name}.x`, p.x); single(`${name}.y`, p.y); single(`${name}.z`, p.z); };
  const now = runtime.currentUpdateMs, age = (anchor: number): number => anchor > 0 ? now - anchor : -1;
  for (const axis of ["position", "right", "up", "forward"]) point(axis, body[axis]);
  point("velocity", body.linearVelocity); point("visualScale", state.visualScale);
  state.wheelCompression.forEach((value: number, wheel: number) => single(`wheelCompression[${wheel}]`, value));
  single("steering", state.steering); single("motorcyclePresentation", state.motorcyclePresentation); single("speedKmh", speed.displaySpeed); single("forwardSpeed", state.forwardSpeed);
  single("gaugeRatio", gauges.mainRatio); single("instantGaugeRatio", gauges.instantRatio); single("boostRemainingMs", runtime.stateRemainingMs);
  point("wheelNormal", camera.averageWheelHitNormal); point("eventScaleSecondary", camera.eventScaleSecondary); single("reverseScalar", camera.effectiveReverseScalar); single("lapDistance", route.distance);
  // The boosters among them: in an item race a slot holds an item (KcItemState).
  put("boosterSlots", slots.filter((slot: number) => slot === 6 || slot === 14).length); put("slotCapacity", slots.length); put("physicsState", camera.stateCode); put("dualBoosterState", vehicle.dualBoosterState()); put("dualBoosterMode", vehicle.dualBoosterMode());
  put("motionMode", camera.motionMode); put("grounded", camera.wheelContact); put("drifting", state.drifting); put("exceedActive", camera.action8); put("mrContact", camera.mrContact); put("hwContact", camera.hwContact);
  put("motorcycleType", !!camera.motorcycleType); put("wallHit", camera.collisionMotionHit); put("lap", route.lap); put("laps", world.data.lapTarget); put("section", route.section); put("done", shown.finished); put("rescues", counts.resets);
  put("raceMs", shown.raceMs); put("finishMs", shown.finishMs);
  single("chargeSpeedKmh", speed.layerThreshold); single("wallSpeedKmh", tuning.wallCollGaugeMinVelBound); single("instantUsableRatio", exceed.usableThresholdRatio); put("wallCooldownMs", collision.cooldownMs);
  put("wallAgeMs", age(collision.collisionAnchorMs)); put("refillAgeMs", age(collision.refillAnchorMs)); put("refilling", collision.timerEnabled); put("speedGauge", vehicle.timeAttackTachometerIncGauge());
  put("chargerCount", charger.count); put("chargerCapacity", charger.capacity); put("chargerActive", charger.active); put("chargerLeftMs", charger.active ? runtime.chargerExpiryMs - now : 0); put("chargerLastsMs", charger.durationMs);
  put("crashes", result.crashCount); put("boosters", result.boosterCount); put("landingSequence", counts.landing); put("collisionSequence", counts.collision); single("collisionStrength", counts.strength);
  put("visualScaleMode", camera.visualScaleMode); single("tireTransient", camera.tireTransient); put("boosterUnlimited", vehicle.timeAttackBoosterUnlimited()); put("skidBlocked", drift.obstacleWheelHit || drift.fullPhysicsBypass); put("crashSequence", counts.crash); put("gaugeFullSequence", counts.full); put("gaugePreserveSequence", counts.kept); put("normalBoosterSequence", counts.boosters);
  const effects = vehicle.itemEffects, left = (kind: string): number => effects?.effects.get(kind) ? Math.max(1, Math.ceil(effects.remainingMs(kind))) : 0;
  put("track.warpPhase", warpNext.phase); put("track.warpAgeMs", warpNext.phase ? shown.warpAgeMs : -1); put("track.warpFairy", warpNext.phase === 6); single("track.warpFov", warpNext.phase === 6 ? warpNext.fairyFovFactorValue : 1);
  put("track.teleports", counts.teleports); put("track.events", counts.effects); put("track.lastEvent", hits.effect); put("track.lastEventAgeMs", hits.effect < 0 ? -1 : frame - hits.effectAt);
  put("track.traps", shown.traps.hits); put("track.lastTrap", shown.traps.last); put("track.trapLeftMs", left("trap")); put("track.knockbackLeftMs", left("knockback")); put("track.resetPhase", reset.phase); put("track.resetAgeMs", reset.phase === 0 ? -1 : reset.startMs ? frame - reset.startMs : 0);
  const road = new Digest(); road.text(heard.road ?? "");
  put("sound.speed", heard.speed); single("sound.crash", heard.crash); single("sound.scrape", heard.scrape); put("sound.landed", heard.landed); single("sound.landing", heard.landing); putDigest(rows, "shown.sound.road", road);
  put("sound.animationState", shown.animation.state); put("sound.events", shown.events); put("sound.backwards", !shown.racing ? -1 : drivingWrongWay(sampleWrongWay(vehicle, world, !shown.warpHudHidden)));
}
