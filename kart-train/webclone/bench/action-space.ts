// Shared by training and the page driver. Keep the original 0..71 IDs intact;
// append the 24 left+right chords so old policies and recorded actions still work.
export const N_ACTIONS = 96;

export function encodeAction(choice: readonly number[]): number {
  const steer = choice[0]!, accel = choice[1]!, drift = choice[2]!, boost = choice[3]!, exceed = choice[4]!;
  return steer === 3
    ? 72 + accel + 3 * drift + 6 * boost + 12 * exceed
    : steer + 3 * accel + 9 * drift + 18 * boost + 36 * exceed;
}

export function decodeAction(action: number): [number, number, number, number, number] {
  if (!Number.isInteger(action) || action < 0 || action >= N_ACTIONS) throw new Error(`Invalid driving action ${action}`);
  if (action >= 72) {
    const chord = action - 72;
    return [3, chord % 3, Math.floor(chord / 3) % 2, Math.floor(chord / 6) % 2, Math.floor(chord / 12) % 2];
  }
  return [action % 3, Math.floor(action / 3) % 3, Math.floor(action / 9) % 2,
    Math.floor(action / 18) % 2, Math.floor(action / 36) % 2];
}

/** The previous input observation: -1 left, +1 right; ±2 both held with that side pressed last.
 * Key edges are dispatched left then right. Entering both from right presses left last;
 * entering from none/left presses right last. Holding both preserves the last-pressed side.
 */
export function steerObservation(steer: number, previous: number): number {
  if (steer !== 3) return steer === 1 ? -1 : steer === 2 ? 1 : 0;
  return previous === 1 ? -2 : Math.abs(previous) === 2 ? previous : 2;
}
