// The trained driver at the wheel: when it looks, and which keys it holds. This is the decision rhythm of
// RlEnv.step() in webclone/bench/kartrl.ts (look, then hold the same keys for `repeat` physics ticks), written so
// that whoever owns the physics loop calls it: the page (live-hook.ts) and the command-line race (live-ref.ts).
import { Policy } from "./live-policy";
import { Observer } from "./live-observe";
import { decodeAction, encodeAction, steerObservation } from "./action-space";
import { LinkGuard } from "./no-link";

export interface DriverKeys { up: boolean; down: boolean; left: boolean; right: boolean; drift: boolean; boost: boolean; exceed: boolean }

export class Driver {
  /** Physics ticks of this race that beforeTick() has been called for. */
  ticks = 0;
  /** Model decisions made this race. */
  decisions = 0;
  /** The last decision, as the action number of RlEnv.step(). */
  action = 0;
  readonly keys: DriverKeys = { up: false, down: false, left: false, right: false, drift: false, boost: false, exceed: false };
  private touched = false;
  private prev = [0, 0, 0, 0, 0];
  /** The drift keys as bench/no-link.ts sees them, exactly as the training environment keeps them (kartrl.ts). */
  readonly link = new LinkGuard();

  constructor(readonly policy: Policy, readonly observer: Observer) {}

  /** A new race: the next beforeTick() is for the first physics tick after the start was released. */
  reset(): void {
    this.ticks = 0; this.decisions = 0; this.action = 0; this.touched = false; this.prev = [0, 0, 0, 0, 0];
    this.link.reset();
    const keys = this.keys;
    keys.up = keys.down = keys.left = keys.right = keys.drift = keys.boost = keys.exceed = false;
  }

  /**
   * Call before every physics tick of the race, with the kart as the tick before left it and the route section
   * it is in. Returns the keys to hold during the coming tick (the same object every time).
   */
  beforeTick(v: any, section: number, route?: { section: number; lap: number; localDistance: number }): DriverKeys {
    const { repeat, tickMs } = this.policy.file;
    if (this.ticks % repeat === 0) {
      this.decisions++;
      this.observer.observe(v, section, this.touched, this.prev, this.ticks * tickMs < 100, route);
      this.touched = false;
      this.action = this.policy.act(this.observer.obs);
      if (this.observer.shouldGuardDrift(v, route)) {
        const decoded = decodeAction(this.action);
        decoded[2] = 0;
        this.action = encodeAction(decoded);
      }
      const [steer, accel, wantDrift, boost, exceed] = decodeAction(this.action);
      const keys = this.keys;
      keys.left = steer === 1 || steer === 3; keys.right = steer === 2 || steer === 3; keys.up = accel === 1; keys.down = accel === 2;
      keys.drift = wantDrift === 1; keys.boost = boost === 1; keys.exceed = exceed === 1;
      // 禁止 Link: a driver trained with the guard is driven with it; the drift key of a Link start stays up.
      keys.drift = this.link.next(keys, v.runtime.driftLifecycleB50 > 0, this.policy.file.noLink === true).drift;
      const drift = keys.drift ? 1 : 0;
      if (drift !== wantDrift) this.action = encodeAction([steer, accel, drift, boost, exceed]);
      this.prev = [steerObservation(steer, this.prev[0]!), accel === 1 ? 1 : accel === 2 ? -1 : 0, drift, boost, exceed];
    }
    this.ticks++;
    return this.keys;
  }

  /** Call after every physics tick of the race, before anything else can clear the kart's wall-contact mark. */
  afterTick(v: any): void {
    if (v.runtime.collisionMotionHit) this.touched = true;
  }
}
