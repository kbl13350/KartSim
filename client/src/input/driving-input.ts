/** Action IDs used by the downloaded client and its recorded input events. */
export const DrivingAction = {
  SteerLeft: 0,
  SteerRight: 1,
  Forward: 2,
  Reverse: 3,
  Drift: 4,
  UseItemOrBooster: 5,
  ReorderItems: 6,
  SecondaryItem: 7,
  GaugeState: 8,
  DisplayMode: 9,
  Help: 10,
  Reset: 11,
  ModeImpulsePositive: 25,
  ModeImpulseNegative: 26,
} as const;

export interface DrivingInputEvent {
  action: number;
  down: boolean;
  [metadata: string]: unknown;
}

export type DrivingInputEffect =
  | { kind: "forward-down" | "forward-up" | "reverse-down" | "reverse-up" }
  | { kind: "drift-start"; direction: 1 | -1 }
  | { kind: "drift-stop"; active: boolean }
  | { kind: "use-item-or-booster" | "reorder-items" | "reset" | "instant-acceleration" }
  | { kind: "unsupported-action"; action: number; down: boolean };

export interface DrivingInputSnapshot {
  forward: number;
  reverse: number;
  steer: number;
  rawSteer: number;
  steeringInverted: boolean;
  repeatedCountersteer?: boolean;
  rawDriftHeld: boolean;
  derivedDriftHeld: boolean;
  actionMarkerWord: number;
}

export type DrivingInputReporter = (effect: DrivingInputEffect, source: DrivingInputEvent) => void;
export type DrivingInputMode = "player" | "ai-v1";

// The queue merges keyboard and touch. A polled pad is a second, independent
// holder. Keep one bit per continuous action in each half of the mask.
const padShift = 8;
const turnBits = (1 << DrivingAction.SteerLeft) | (1 << DrivingAction.SteerRight);

function withSource(mask: number, event: DrivingInputEvent): number {
  const bit = 1 << (event.action + (event.sourceKind === "gamepad" ? padShift : 0));
  return event.down ? mask | bit : mask & ~bit;
}

/** Set one bit of a mutually exclusive pair while clearing its opposite. */
export function setActionBits(word: number, onBit: number, offBit: number, enabled: boolean): number {
  return enabled ? (word & ~offBit) | onBit : (word & ~onBit) | offBit;
}

/**
 * Combines key/button edges into the snapshot consumed by the driving physics.
 * A snapshot reuses one object, matching the released client's allocation pattern.
 */
export class DrivingInputAccumulator {
  mode: DrivingInputMode = "player";
  leftHeld = false;
  rightHeld = false;
  rawDriftHeld = false;
  derivedDriftHeld = false;
  // AI v1 recordings were made with one request per Shift hold, even on a rejected start.
  private aiDriftRequested = false;
  private playerHolds = 0;
  private lastCounter = 0;
  private repeatedCountersteer = false;
  forwardSource = 0;
  reverseSource = 0;
  rawSteer = 0;
  swapForwardReverse = false;
  invertSteering = false;
  actionMarkerWord = 0;
  forwardBatchGate = false;
  forwardBatchDown = false;
  driftPressCount = 0;
  driftReleaseMarker = false;

  readonly snapshotView: DrivingInputSnapshot = {
    forward: 0,
    reverse: 0,
    steer: 0,
    rawSteer: 0,
    steeringInverted: false,
    rawDriftHeld: false,
    derivedDriftHeld: false,
    actionMarkerWord: 0,
  };

  dispatch(events: Iterable<DrivingInputEvent>, report: DrivingInputReporter = () => {},
    mode: DrivingInputMode = this.mode): number {
    if (mode !== "player") this.clearPull();
    if (mode === "player") {
      const batch: DrivingInputEvent[] = Array.isArray(events) ? events : Array.from(events);
      events = batch;
      // If the entire chord ends before the tyres see a direction, keep
      // the key edges and stops but don't start an empty drift timer.
      if (batch.length > 1 && !this.endsWithSteering(batch)) {
        const emit = report;
        report = (effect, event) => {
          if (effect.kind !== "drift-start") emit(effect, event);
        };
      }
    }
    let consumed = 0;
    for (const event of events) {
      consumed += 1;
      if (event.action === DrivingAction.Forward) {
        this.forwardBatchDown = event.down;
        if (this.forwardBatchGate) {
          if (event.down) this.forwardBatchGate = false;
          else this.forwardBatchDown = true;
          break;
        }
      }
      this.dispatchOne(event, report, mode);
    }
    return consumed;
  }

  private endsWithSteering(events: DrivingInputEvent[]): boolean {
    let held = this.playerHolds;
    for (const event of events) {
      if (this.forwardBatchGate && event.action === DrivingAction.Forward) break;
      if (event.action === DrivingAction.SteerLeft || event.action === DrivingAction.SteerRight)
        held = withSource(held, event);
    }
    return (held & (turnBits | (turnBits << padShift))) !== 0;
  }

  cancel(): void {
    this.leftHeld = false;
    this.rightHeld = false;
    this.rawDriftHeld = false;
    this.derivedDriftHeld = false;
    this.aiDriftRequested = false;
    this.playerHolds = 0;
    this.clearPull();
    this.forwardSource = 0;
    this.reverseSource = 0;
    this.actionMarkerWord = setActionBits(this.actionMarkerWord, 1, 2, false);
    this.actionMarkerWord = setActionBits(this.actionMarkerWord, 4, 8, false);
    this.setRawSteer(0);
  }

  snapshot(): DrivingInputSnapshot {
    const view = this.snapshotView;
    view.forward = this.swapForwardReverse ? this.reverseSource : this.forwardSource;
    view.reverse = this.swapForwardReverse ? this.forwardSource : this.reverseSource;
    view.steer = this.rawSteer * (this.invertSteering ? -1 : 1);
    view.rawSteer = this.rawSteer;
    view.repeatedCountersteer = this.repeatedCountersteer || undefined;
    view.steeringInverted = this.invertSteering;
    view.rawDriftHeld = this.rawDriftHeld;
    view.derivedDriftHeld = this.derivedDriftHeld;
    view.actionMarkerWord = this.actionMarkerWord;
    return view;
  }

  setForwardReverseSwap(enabled: boolean): void {
    this.swapForwardReverse = enabled;
  }

  setSteeringInverted(enabled: boolean): void {
    this.invertSteering = enabled;
  }

  setForwardBatchGate(enabled: boolean): void {
    this.forwardBatchGate = enabled;
  }

  getForwardBatchState(): { gate: boolean; down: boolean } {
    return { gate: this.forwardBatchGate, down: this.forwardBatchDown };
  }

  getDriftEdgeMetadata(): { pressCount: number; released: boolean } {
    return { pressCount: this.driftPressCount, released: this.driftReleaseMarker };
  }

  dispatchOne(event: DrivingInputEvent, report: DrivingInputReporter, mode: DrivingInputMode = this.mode): void {
    if (mode === "player" && event.action >= 0 && event.action <= DrivingAction.Drift) {
      const before = this.playerHolds;
      this.playerHolds = withSource(before, event);
      const bit = 1 << event.action;
      const sources = bit | (bit << padShift);
      if (Boolean(before & sources) === Boolean(this.playerHolds & sources)) return;
    }
    switch (event.action) {
      case DrivingAction.SteerLeft:
        if (event.down) {
          if (this.leftHeld && mode === "player") return;
          this.setRawSteer(1);
          this.leftHeld = true;
        } else {
          this.leftHeld = false;
          this.setRawSteer(this.rightHeld ? -1 : 0);
        }
        this.updateDriftChord(event.down, report, event, mode);
        return;
      case DrivingAction.SteerRight:
        if (event.down) {
          if (this.rightHeld && mode === "player") return;
          this.setRawSteer(-1);
          this.rightHeld = true;
        } else {
          this.rightHeld = false;
          this.setRawSteer(this.leftHeld ? 1 : 0);
        }
        this.updateDriftChord(event.down, report, event, mode);
        return;
      case DrivingAction.Forward:
        this.forwardSource = event.down ? 1 : 0;
        if (!event.down) this.clearPull();
        this.actionMarkerWord = setActionBits(this.actionMarkerWord, 1, 2, event.down);
        report({ kind: event.down ? "forward-down" : "forward-up" }, event);
        return;
      case DrivingAction.Reverse:
        this.reverseSource = event.down ? 1 : 0;
        if (event.down) this.clearPull();
        this.actionMarkerWord = setActionBits(this.actionMarkerWord, 4, 8, event.down);
        report({ kind: event.down ? "reverse-down" : "reverse-up" }, event);
        return;
      case DrivingAction.Drift:
        if (event.down && this.rawDriftHeld && mode === "player") return;
        this.rawDriftHeld = event.down;
        if (event.down) {
          this.driftPressCount = (this.driftPressCount + 1) & 0xffff;
          this.driftReleaseMarker = false;
        } else {
          this.driftReleaseMarker = true;
          this.aiDriftRequested = false;
        }
        this.updateDriftChord(event.down, report, event, mode);
        return;
      case DrivingAction.UseItemOrBooster:
        if (event.down) report({ kind: "use-item-or-booster" }, event);
        return;
      case DrivingAction.ReorderItems:
        if (event.down) report({ kind: "reorder-items" }, event);
        return;
      case DrivingAction.Reset:
        if (event.down) {
          this.clearPull();
          report({ kind: "reset" }, event);
        }
        return;
      case DrivingAction.GaugeState:
        if (event.down) report({ kind: "instant-acceleration" }, event);
        return;
      default:
        report({ kind: "unsupported-action", action: event.action, down: event.down }, event);
    }
  }

  private clearPull(): void {
    this.lastCounter = 0;
    this.repeatedCountersteer = false;
  }

  updateDriftChord(pressed: boolean, report: DrivingInputReporter, source: DrivingInputEvent,
    mode: DrivingInputMode): void {
    // Only the second (or later) same-side counter on one uninterrupted
    // throttle + Shift hold. Keep the original key states and CN command order.
    this.repeatedCountersteer = false;
    // AutoForwardAssist adds the touch throttle after snapshot(). The tyre
    // stage checks the effective pedals before applying any correction.
    if (mode !== "player" || !this.rawDriftHeld || this.reverseSource ||
        (!this.forwardSource && source.sourceKind !== "touch")) {
      this.clearPull();
    } else if (pressed && this.leftHeld && this.rightHeld) {
      this.repeatedCountersteer = this.lastCounter === this.rawSteer;
      this.lastCounter = this.rawSteer;
    } else if (pressed && this.rawSteer === this.lastCounter) {
      this.lastCounter = 0;
    }
    if (pressed) {
      // Both CN input handlers retry on a fresh steering press under Shift.
      // The vehicle alone decides whether the previous drift has decayed.
      if (!this.rawDriftHeld || this.rawSteer === 0) return;
      if (mode === "ai-v1") {
        if (this.aiDriftRequested) return;
        this.aiDriftRequested = true;
      }
      this.derivedDriftHeld = true;
      report({ kind: "drift-start", direction: this.rawSteer > 0 ? 1 : -1 }, source);
      return;
    }
    this.derivedDriftHeld = this.rawDriftHeld;
    report({ kind: "drift-stop", active: this.rawDriftHeld }, source);
  }

  setRawSteer(direction: number): void {
    this.rawSteer = direction;
    if (direction > 0) {
      this.actionMarkerWord = setActionBits(this.actionMarkerWord, 16, 32, true);
      this.actionMarkerWord = setActionBits(this.actionMarkerWord, 64, 128, false);
    } else if (direction < 0) {
      this.actionMarkerWord = setActionBits(this.actionMarkerWord, 64, 128, true);
      this.actionMarkerWord = setActionBits(this.actionMarkerWord, 16, 32, false);
    } else {
      this.actionMarkerWord = setActionBits(this.actionMarkerWord, 16, 32, false);
      this.actionMarkerWord = setActionBits(this.actionMarkerWord, 64, 128, false);
    }
  }
}

// Compatibility names for the generated modules while callers are migrated.
export { DrivingAction as l2, DrivingInputAccumulator as sG, setActionBits as Nt };
