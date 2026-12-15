// Route distances are hints in metres, not changes to the simulator or reward.
/** Base observations plus four charger-system inputs. */
export const OLD_OBS_DIM = 76;
export const OLD_FINISH_OBS_DIM = 78;
export const LEGACY_OBS_DIM = 80;
export const V9_FINISH_OBS_DIM = 82;
export const FINISH_OBS_DIM = 160;
export const OBS_V2_DIM = 176;

export function applyFinishDriftDistanceGuard(action: number, observation: ArrayLike<number>, finishAware: boolean,
  speedKmh: number, boosterMs: number, decode: (action: number) => number[], encode: (action: number[]) => number): number {
  const finishIndex = observation.length === OLD_FINISH_OBS_DIM ? 76 : 80;
  if (!finishAware || observation[finishIndex] !== 1) return action;
  const remaining = Math.max(0, Number(observation[finishIndex + 1]) * 1000);
  const range = Math.max(0, speedKmh) / 3.6 * Math.max(0, boosterMs) / 1000;
  if (remaining > range * 0.9) return action;
  const decoded = decode(action);
  if (decoded[2] === 0) return action;
  decoded[2] = 0;
  return encode(decoded);
}


export function buildFinishContext(sections: any[], first: number) {
  const distances = (finalLap: boolean) => {
    const d = sections.map(() => Infinity);
    // Shortest legal route to the lap boundary. Branches may merge; dead ends stay unknown.
    for (let pass = 0; pass < sections.length; pass++) {
      let changed = false;
      sections.forEach((s, i) => {
        for (const edge of s.outgoing) {
          const boundary = edge.section === first || (finalLap && edge.gate.final);
          const candidate = s.length + (boundary ? 0 : d[edge.section]);
          if (candidate < d[i]) { d[i] = candidate; changed = true; }
        }
      });
      if (!changed) break;
    }
    return d;
  };
  return { regular: distances(false), final: distances(true), first };
}

export function finishContext(context: ReturnType<typeof buildFinishContext>,
  route: { section: number; lap: number; localDistance: number }, laps: number): [number, number] {
  if (route.lap > laps) return [0, 0];
  const last = route.lap === laps;
  const current = (last ? context.final : context.regular)[route.section] - route.localDistance;
  const remaining = last ? current : current + Math.max(0, laps - route.lap - 1) *
    context.regular[context.first] + context.final[context.first];
  return [last ? 1 : 0, Number.isFinite(remaining) ? Math.max(0, remaining) :
    Math.max(0, context.regular[context.first] || 0) * Math.max(1, laps - route.lap + 1)];
}
