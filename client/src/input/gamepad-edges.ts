import type { GameplayTransition } from "./gameplay-input-queue";
import { DrivingAction } from "./driving-input";

export interface GamepadActionBinding { index: number; action: number }

export interface GamepadEdgeDependencies<GamepadState, KeyMap extends Array<number>> {
  pressedControls(gamepad: GamepadState): Set<number>;
  bindings: readonly GamepadActionBinding[];
  unmappedControl: number;
}

/** Keep ordered browser events intact. A polled release precedes a new chord,
 * while a handoff to another holder of the same action must never let it go. */
export function mergeGamepadEdges<T extends { action?: unknown; down?: boolean }>(
  queued: T[], polled: T[],
): T[] {
  if (!polled.length) return queued;
  if (!queued.length) return polled;
  const before: T[] = [], after: T[] = [];
  for (const edge of polled) {
    if (typeof edge.action !== "number" || edge.action > DrivingAction.Drift) {
      after.push(edge);
      continue;
    }
    // A queued release means that key was already held, so let the pad take
    // over first. A queued press takes over before a pad release, and so on.
    const first = queued.find(key => key.action === edge.action);
    if (first ? !first.down : !edge.down) before.push(edge);
    else after.push(edge);
  }
  return [...before, ...queued, ...after];
}

/** Emits button edge transitions from the current gamepad snapshot. */
export class GamepadEdgePoller<GamepadState = unknown, KeyMap extends Array<number> = number[]> {
  previous = new Set<number>();
  // Keep one physical holder for each continuous action, independent of slot order.
  private readonly held = new Map<number, number>();
  enabled = true;

  constructor(readonly dependencies: GamepadEdgeDependencies<GamepadState, KeyMap>) {}

  setEnabled(enabled: boolean): void {
    if (this.enabled !== enabled) {
      this.enabled = enabled;
      if (!enabled) this.reset();
    }
  }

  reset(): void {
    this.previous.clear();
    this.held.clear();
  }

  poll(gamepad: GamepadState, keyMap: KeyMap): GameplayTransition[] {
    const pressed = this.enabled ? this.dependencies.pressedControls(gamepad) : new Set<number>();
    const transitions: GameplayTransition[] = [];
    let active = 0;
    for (const { index, action } of this.dependencies.bindings) {
      const control = keyMap[index];
      if (control === undefined || control === this.dependencies.unmappedControl) continue;
      const now = pressed.has(control);
      if (action <= DrivingAction.Drift) {
        if (!now) continue;
        active |= 1 << action;
        const before = this.held.has(action);
        this.held.set(action, control);
        if (before) continue;
      } else if (this.previous.has(control) === now) continue;
      transitions.push({
        source: `gamepad:${control}`, sourceKind: "gamepad", action, down: now,
      });
    }
    // A stick crossing centre releases the old direction first. The same applies
    // to releasing drift and turning in one sample: the keys never overlapped.
    for (const [action, control] of this.held) {
      if (active & (1 << action)) continue;
      this.held.delete(action);
      transitions.unshift({
        source: `gamepad:${control}`, sourceKind: "gamepad", action, down: false,
      });
    }
    this.previous = pressed;
    return transitions;
  }
}
