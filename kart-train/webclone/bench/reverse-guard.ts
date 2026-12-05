// Reverse guard for one trainer decision.  Kept pure so the lap-change and
// rescue-grace boundary can be tested without a full race environment.
export interface ReverseGuard {
  bestDistance: number;
  rescueGrace: number;
  guardLap: number;
}

export const RESCUE_GRACE_STEPS = 3;

export function advanceReverseGuard(state: ReverseGuard, routeDistance: number, lap: number,
  rescued: number, limit: number): ReverseGuard & { reversed: boolean } {
  let bestDistance = state.bestDistance, rescueGrace = state.rescueGrace;
  const guardLap = state.guardLap;
  if (rescued) { bestDistance = routeDistance; rescueGrace = RESCUE_GRACE_STEPS; }
  // A new lap resets route.distance, which is not reversing.
  const lapChanged = lap !== guardLap;
  if (lapChanged) bestDistance = routeDistance;
  if (rescueGrace > 0) { rescueGrace--; bestDistance = routeDistance; }
  else if (!lapChanged && routeDistance > bestDistance) bestDistance = routeDistance;
  const reversed = !lapChanged && rescueGrace === 0 &&
    routeDistance < bestDistance - limit;
  return { bestDistance, rescueGrace, guardLap: lapChanged ? lap : guardLap, reversed };
}
