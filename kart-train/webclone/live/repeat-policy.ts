import { appendRepeat, ordinaryEdges, previousFromEdges, validateRepeatChoice, accelFromEdges, type RepeatEdge } from "./repeat-action";
import type { DriverKeys } from "./live-driver";

/** Preserve raw touch edges while an explicit repeat-v2 driver owns the queue. */
export function installOrderedTouchDispatch(input: any): () => void {
  if (typeof input.applyTouchAction !== "function" || !(input.touchActions instanceof Set) ||
      !(input.keyboardActions instanceof Set) || !Array.isArray(input.transitions))
    throw new Error("repeat-v2 requires the ordered touch queue interface");
  const original = input.applyTouchAction;
  const ordered = function(this: any, action: number, down: boolean): void {
    if (down) this.touchActions.add(action); else this.touchActions.delete(action);
    if (!this.keyboardActions.has(action))
      this.transitions.push({ source: `touch:${action}`, sourceKind: "touch", action, down });
  };
  input.applyTouchAction = ordered;
  return () => { if (input.applyTouchAction === ordered) input.applyTouchAction = original; };
}

/** The existing five-head live rules, used by the explicit repeat-v2 execution path. */
export function ordinaryKeysV8(choice: readonly number[], v: any, obs: ArrayLike<number>, ticks: number,
  tickMs: number, held: DriverKeys): { keys: DriverKeys; accel: number } {
  const [steer, rawAccel, drift, boost, rawExceed] = choice;
  const rt = v.runtime, ps = rt.physicsState ?? 0;
  const hasNit = (obs[12] ?? 0) >= 0.49, twoNit = (obs[12] ?? 0) >= 0.99;
  const gauge = obs[11] ?? 0, rem = obs[13] ?? 0, drifting = (obs[7] ?? 0) > 0.5;
  const slip = Math.abs(obs[10] ?? 0), b50 = rt.driftLifecycleB50 ?? 0, b44 = rt.driftLifecycleB44 ?? 0;
  const cwCancel = (ps !== 3 && ps !== 4 && ps !== 10) || rem <= 0.065 || (rem <= 0.16 && hasNit) ||
    (!drifting && slip <= 0.78 && rem <= 0.72 && (twoNit || (hasNit && gauge >= 0.45))) ||
    (rem <= 0.42 && twoNit && gauge >= 0.65) || ((obs[80] ?? 0) > 0.5 && (obs[81] ?? 1) < 0.26 && hasNit && rem <= 0.45);
  const pulse = ((obs[26] ?? 0) > 0.5 && (ps === 0 || ps === 1)) ||
    (b50 > 0 && cwCancel && (!drifting || slip <= 0.88) && !(boost === 1 && hasNit && ps === 0)) ||
    (ps === 2 && b44 <= 0.08 && b50 > 0) || (ps === 2 && b44 <= 0.14 && boost === 1 && hasNit);
  const accel = rawAccel === 2 || (rawAccel === 0 && !pulse) ? 1 : rawAccel!;
  const exceed = rawExceed === 1 && ((v.displaySpeedKmh() < 200 && slip <= 1.02) ||
    (slip <= 1.02 && [2, 3, 4, 10].includes(ps)) || ((obs[80] ?? 0) > 0.5 && (obs[81] ?? 1) < 0.18)) ? 1 : 0;
  const psAfterUp = accel === 0 && held.up ? (b50 > 0 && v.speedRaceMode?.kind !== "grip" ? 2 :
    ps >= 13 && ps <= 16 ? ps : ticks * tickMs <= 100 ? 1 : 0) : ps;
  const s0 = rt.speedSlots?.[0] ?? -1, disabled = !!rt.speedSlotDisabled?.[0];
  const slotReady = (psAfterUp === 0 || psAfterUp === 18) && !disabled && (s0 === 6 || (s0 === 14 && !!v.teamBooster));
  const dualArm = !!v.tuning?.dualBoosterEnabled && !v.dualBoostAuto && [3, 4].includes(psAfterUp) && rt.dualBoosterState === 8;
  return { accel, keys: { left: steer === 1 || steer === 3, right: steer === 2 || steer === 3, up: true, down: false,
    drift: drift === 1, boost: boost === 1, exceed: exceed === 1, upPulse: accel === 0,
    boostPulse: boost === 1 && held.boost && !v.itemMode && (slotReady || dualArm),
    exceedPulse: exceed === 1 && held.exceed && !rt.instantAccelerationActive && !rt.raceMotionLocked &&
      (v.tuning?.instAccelGaugeLength ?? 0) > 0 && (rt.instantGauge ?? 0) >= (v.tuning?.instAccelGaugeMinUsable ?? 0) } };
}

export function executeRepeatChoice(choice: readonly number[], v: any, obs: ArrayLike<number>, ticks: number,
  tickMs: number, held: DriverKeys, previous: readonly number[]): { keys: DriverKeys; edges: RepeatEdge[]; previous: number[] } {
  validateRepeatChoice(choice);
  const ordinary = ordinaryKeysV8(choice, v, obs, ticks, tickMs, held);
  const edges = appendRepeat(ordinaryEdges(held, ordinary.keys), choice[5]!);
  const keys = { ...ordinary.keys };
  for (const edge of edges) { if (edge.action === 0) keys.left = edge.down; if (edge.action === 1) keys.right = edge.down; }
  return { keys, edges, previous: previousFromEdges(previous, held, edges, accelFromEdges(held, edges)) };
}
