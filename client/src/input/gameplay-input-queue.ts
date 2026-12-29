import { keyboardEventCode } from "./action-bindings";
import { DrivingAction } from "./driving-input";

export interface GameplayTransition {
  source: string;
  sourceKind: "keyboard" | "touch" | "gamepad";
  action: number;
  down: boolean;
}

// A repeat may report a modifier change without sending a new action edge.
type KeyboardRecord = { code: string; down: boolean | undefined; shiftKey?: boolean };
type TouchRecord = { action: number; down: boolean };
type InputRecord = (KeyboardRecord | TouchRecord) & { atMs?: number };
const modifierShift = "keyboard:Shift";
const physicalShift = new Set(["keyboard:ShiftLeft", "keyboard:ShiftRight"]);

export interface GameplayInputDependencies<KeyMap> {
  keyMap: KeyMap;
  resolveActions(code: string, keyMap: KeyMap): number[];
  editableTarget(target: EventTarget | null): boolean;
}

/** Keep gameplay hotkeys away from text fields and contenteditable controls. */
export function isEditableTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement
    ? target.isContentEditable ||
      target.matches("input, textarea, select, [contenteditable='true']")
    : false;
}

/** Records keyboard/touch edges until the next simulation frame drains them. */
export class GameplayInputQueue<KeyMap = unknown> {
  records: InputRecord[] = [];
  private drainThroughMs?: number;
  keyboardRecordCount = 0;
  transitions: GameplayTransition[] = [];
  releasedKeys = new Set<string>();
  keyboardActions = new Set<number>();
  private readonly driftKeys = new Set<string>();
  private lastShift?: boolean;
  private readonly chordKeys = new Map<number, Set<string>>([
    [DrivingAction.SteerLeft, new Set()],
    [DrivingAction.SteerRight, new Set()],
    [DrivingAction.Forward, new Set()],
    [DrivingAction.Reverse, new Set()],
    [DrivingAction.Drift, this.driftKeys],
  ]);
  touchActions = new Set<number>();
  cancelled = false;
  enabled = true;
  keyMap: KeyMap;
  readonly resolveActions: GameplayInputDependencies<KeyMap>["resolveActions"];
  readonly editableTarget: GameplayInputDependencies<KeyMap>["editableTarget"];

  constructor(dependencies: GameplayInputDependencies<KeyMap>) {
    this.keyMap = dependencies.keyMap;
    this.resolveActions = dependencies.resolveActions;
    this.editableTarget = dependencies.editableTarget;
    window.addEventListener("keydown", this.onKeyDown, { passive: false });
    window.addEventListener("keyup", this.onKeyUp, { passive: false });
    document.addEventListener("focusin", this.onFocusIn);
  }

  private enqueue(record: InputRecord, timeStamp?: number): void {
    // DOM timestamps share performance.now's origin. Older WebKit used epoch ms.
    if (timeStamp !== undefined && Number.isFinite(timeStamp) && timeStamp > 0) {
      const ms = timeStamp >= 1e12 ? timeStamp - performance.timeOrigin : timeStamp;
      if (ms >= 0) record.atMs = Math.trunc(ms);
    }
    this.records.push(record);
  }

  get hasTimedInput(): boolean { return this.records[0]?.atMs !== undefined; }
  get replaying(): boolean { return this.drainThroughMs !== undefined; }

  /**
   * The 1 ms loop drains before stepping. Finish the preceding milliseconds
   * under the OLD controls, then dispatch all edges at t together for tick t.
   * Keep ordinary physics slices between edges and leave the final tick to
   * the caller. Never bypass the vehicle clock's 500 ms suspension cap.
   */
  replayBefore(previousMs: number, nowMs: number, advance: (tickMs: number) => boolean): void {
    let cursor = Math.trunc(previousMs);
    const end = Math.trunc(nowMs);
    if (!cursor || end - cursor > 500 || end - cursor <= 1) return;
    try {
      while (this.records.length && cursor < end - 1) {
        const first = this.records[0]!;
        if (first.atMs === undefined) break;
        const tick = Math.min(end, Math.max(cursor + 1, first.atMs));
        if (tick > cursor + 1) {
          this.drainThroughMs = tick - 1;
          if (!advance(tick - 1) || this.records[0] !== first) break;
        }
        if (tick === end) break;
        this.drainThroughMs = tick;
        if (!advance(tick) || this.records[0] === first) break;
        cursor = tick;
      }
    } finally {
      this.drainThroughMs = undefined;
    }
  }

  drain(overrides?: Record<string, number[]>): { transitions: GameplayTransition[]; cancelled: boolean } {
    const through = this.drainThroughMs;
    const next = through === undefined ? -1 :
      this.records.findIndex(record => record.atMs === undefined || record.atMs > through);
    for (const record of this.records.splice(0, next < 0 ? this.records.length : next)) {
      if ("code" in record) {
        this.keyboardRecordCount--;
        const source = `keyboard:${record.code}`;
        if (record.shiftKey === false && this.driftKeys.size) {
          // An unshifted turn must not start a drift after a lost keyup.
          // Shift edges themselves only release the named side.
          for (const held of this.driftKeys) {
            if (held === modifierShift || (!physicalShift.has(source) && physicalShift.has(held)))
              this.append(held, DrivingAction.Drift, false);
          }
        }
        for (const action of overrides?.[record.code] ??
          this.resolveActions(record.code, this.keyMap)) {
          if (record.down !== undefined) this.append(source, action, record.down);
          // A steering event can carry the Shift modifier even when its own
          // keydown was lost. Never infer a side or react to a cancelled key.
          if (record.shiftKey && !this.driftKeys.size &&
              (action === DrivingAction.SteerLeft || action === DrivingAction.SteerRight) &&
              this.chordKeys.get(action)?.has(source) &&
              (overrides?.ShiftLeft ?? this.resolveActions("ShiftLeft", this.keyMap)).includes(DrivingAction.Drift) &&
              (overrides?.ShiftRight ?? this.resolveActions("ShiftRight", this.keyMap)).includes(DrivingAction.Drift)) {
            this.append(modifierShift, DrivingAction.Drift, true);
          }
        }
      } else {
        this.applyTouchAction(record.action, record.down);
      }
    }
    const transitions = this.transitions.splice(0);
    const cancelled = this.cancelled;
    this.cancelled = false;
    return { transitions, cancelled };
  }

  get isEnabled(): boolean { return this.enabled; }

  setKeyMap(keyMap: KeyMap): void { this.keyMap = keyMap; }

  setTouchAction(action: number, down: boolean, timeStamp?: number): void {
    if (this.enabled) this.enqueue({ action, down }, timeStamp);
  }

  applyTouchAction(action: number, down: boolean): void {
    if (this.touchActions.has(action) === down) return;
    if (down) this.touchActions.add(action);
    else this.touchActions.delete(action);
    if (!this.keyboardActions.has(action)) {
      this.transitions.push({ source: `touch:${action}`, sourceKind: "touch", action, down });
    }
  }

  setEnabled(enabled: boolean): void {
    if (this.enabled !== enabled) {
      this.enabled = enabled;
      if (!enabled) this.cancelAll();
    }
  }

  cancelAll(): void {
    this.cancelGameplayInput();
    this.releasedKeys.clear();
  }

  dispose(): void {
    window.removeEventListener("keydown", this.onKeyDown);
    window.removeEventListener("keyup", this.onKeyUp);
    document.removeEventListener("focusin", this.onFocusIn);
    this.enabled = false;
    this.cancelAll();
  }

  onKeyDown = (event: KeyboardEvent): void => {
    const code = keyboardEventCode(event);
    const wasReleased = this.releasedKeys.delete(code);
    if (!this.enabled || this.editableTarget(event.target)) return;
    if (this.resolveActions(code, this.keyMap).length > 0) event.preventDefault();
    if (!event.repeat || wasReleased)
      this.appendKeyboardRecord(code, true, event.shiftKey, event.timeStamp);
    else if (event.shiftKey !== this.lastShift)
      this.appendKeyboardRecord(code, undefined, event.shiftKey, event.timeStamp);
  };

  onKeyUp = (event: KeyboardEvent): void => {
    const code = keyboardEventCode(event);
    this.releasedKeys.add(code);
    if (!this.enabled || this.editableTarget(event.target)) return;
    if (this.resolveActions(code, this.keyMap).length > 0) event.preventDefault();
    this.appendKeyboardRecord(code, false, event.shiftKey, event.timeStamp);
  };

  onFocusIn = (event: FocusEvent): void => {
    if (this.editableTarget(event.target)) this.cancelGameplayInput();
  };

  cancelGameplayInput(): void {
    this.records.length = 0;
    this.keyboardRecordCount = 0;
    this.transitions.length = 0;
    this.keyboardActions.clear();
    this.lastShift = undefined;
    for (const keys of this.chordKeys.values()) keys.clear();
    this.touchActions.clear();
    this.cancelled = true;
  }

  appendKeyboardRecord(code: string, down: boolean | undefined, shiftKey?: boolean,
    timeStamp?: number): void {
    this.lastShift = shiftKey;
    if (this.keyboardRecordCount === 31) {
      this.records.splice(this.records.findIndex(record => "code" in record), 1);
    } else {
      this.keyboardRecordCount++;
    }
    this.enqueue(shiftKey === undefined ? { code, down } : { code, down, shiftKey }, timeStamp);
  }

  append(source: string, action: number, down: boolean): void {
    // Pedals, drift and steering stay down until their last physical binding is released.
    // Item keys have their own source tracking in ItemInputRouter.
    const keys = this.chordKeys.get(action);
    if (keys) {
      if (down) {
        if (keys.has(source)) {
          if (action !== DrivingAction.Drift || keys.size > 1) return;
          // Repeats were filtered. A new press from the same key lost its keyup.
          this.emitKeyboard(source, action, false);
        }
        keys.add(source);
        if (keys.size > 1) {
          keys.delete(modifierShift);
          return;
        }
      } else if (!keys.delete(source) || keys.size > 0) return;
    }
    this.emitKeyboard(source, action, down);
  }

  private emitKeyboard(source: string, action: number, down: boolean): void {
    if (down) this.keyboardActions.add(action);
    else this.keyboardActions.delete(action);
    if (this.touchActions.has(action)) return;
    this.transitions.push({ source, sourceKind: "keyboard", action, down });
  }
}
