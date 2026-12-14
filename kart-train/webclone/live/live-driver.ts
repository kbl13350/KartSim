// The trained driver at the wheel: when it looks, and which keys it holds. This is the decision rhythm of
// RlEnv.step() in webclone/bench/kartrl.ts (look, then hold the same keys for `repeat` physics ticks), written so
// that whoever owns the physics loop calls it: the page (live-hook.ts) and the command-line race (live-ref.ts).
import { Policy } from "./live-policy";
import { Observer } from "./live-observe";
import { decodeAction, encodeAction, steerObservation } from "./action-space";
import { REPEAT_SCHEMA, type RepeatEdge } from "./repeat-action";
import { executeRepeatChoice } from "./repeat-policy";

export interface DriverKeys { up: boolean; down: boolean; left: boolean; right: boolean; drift: boolean; boost: boolean; exceed: boolean; upPulse?: boolean; boostPulse?: boolean; exceedPulse?: boolean }

export class Driver {
  /** Present only for an explicit ordered repeat-v2 model. */
  edges?: RepeatEdge[];
  /** Physics ticks of this race that beforeTick() has been called for. */
  ticks = 0;
  /** Model decisions made this race. */
  decisions = 0;
  /** The last decision, as the action number of RlEnv.step(). */
  action = 0;
  readonly keys: DriverKeys = { up: false, down: false, left: false, right: false, drift: false, boost: false, exceed: false };
  /** Full observation input fed to policy.act(): aliases observer.obs when histFrames===1, or newest-first stack [obs_t, obs_{t-1}, ...]. */
  readonly obs: Float32Array;
  private readonly histFrames: number;
  private hasHistory = false;
  private touched = false;
  private prev = [0, 0, 0, 0, 0];

  constructor(readonly policy: Policy, readonly observer: Observer) {
    this.histFrames = policy.histFrames;
    this.obs = this.histFrames > 1 ? new Float32Array(observer.obs.length * this.histFrames) : observer.obs;
  }

  /** A new race: the next beforeTick() is for the first physics tick after the start was released. */
  reset(): void {
    this.ticks = 0; this.decisions = 0; this.action = 0; this.touched = false; this.prev = [0, 0, 0, 0, 0];
    this.hasHistory = false;
    this.edges = this.policy.file.actionSchema === REPEAT_SCHEMA ? [] : undefined;
    if (this.histFrames > 1) this.obs.fill(0);
    this.policy.reset();
    const keys = this.keys;
    keys.up = keys.down = keys.left = keys.right = keys.drift = keys.boost = keys.exceed = false;
    keys.upPulse = keys.boostPulse = keys.exceedPulse = false;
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
      if (this.histFrames > 1) {
        const d = this.observer.obs.length;
        if (!this.hasHistory) {
          for (let h = 0; h < this.histFrames; h++) this.obs.set(this.observer.obs, h * d);
          this.hasHistory = true;
        } else {
          this.obs.copyWithin(d, 0, d * (this.histFrames - 1));
          this.obs.set(this.observer.obs, 0);
        }
      }
      this.action = this.policy.act(this.obs);
      if (this.observer.shouldGuardDrift(v, route)) {
        const decoded = decodeAction(this.action);
        decoded[2] = 0;
        this.action = encodeAction(decoded);
      }
      if (this.policy.file.actionSchema === REPEAT_SCHEMA) {
        const choice = [...decodeAction(this.action), this.policy.repeatChoice];
        const result = executeRepeatChoice(choice, v, this.observer.obs, this.ticks, tickMs, this.keys, this.prev);
        Object.assign(this.keys, result.keys);
        this.edges = result.edges;
        this.prev = result.previous;
        this.ticks++;
        return this.keys;
      }
      const [steer, rawAccel, drift, boost, rawExceed] = decodeAction(this.action);
      const rtPre = v?.runtime ?? {};
      const psPre = rtPre.physicsState ?? 0;
      const obsArr = this.observer.obs;
      const hasNitroPre = (obsArr[12] ?? 0) >= 0.49;
      const hasTwoNitro = (obsArr[12] ?? 0) >= 0.99;
      const gaugePre = obsArr[11] ?? 0;
      const remNorm = obsArr[13] ?? 0;
      const driftingPre = (obsArr[7] ?? 0) > 0.5;
      const absSlip = Math.abs(obsArr[10] ?? 0);
      const spdKmh = typeof v?.displaySpeedKmh === "function" ? v.displaySpeedKmh() : 0;
      const obsStartWin = (obsArr[26] ?? 0) > 0.5;
      const canStartRetap = obsStartWin && (psPre === 0 || psPre === 1);
      const canCwCancel =
        (psPre !== 3 && psPre !== 4 && psPre !== 10) ||
        remNorm <= 0.065 ||
        (remNorm <= 0.16 && hasNitroPre) ||
        (!driftingPre && absSlip <= 0.78 && remNorm <= 0.72 && (hasTwoNitro || (hasNitroPre && gaugePre >= 0.45))) ||
        (remNorm <= 0.42 && hasTwoNitro && gaugePre >= 0.65) ||
        ((obsArr[80] ?? 0) > 0.5 && (obsArr[81] ?? 1) < 0.26 && hasNitroPre && remNorm <= 0.45);
      const straightEnoughForMini = !driftingPre || absSlip <= 0.88;
      const notBlockingNitro = !(boost === 1 && hasNitroPre && psPre === 0);
      const b50Pre = rtPre.driftLifecycleB50 ?? 0;
      const canRLink = psPre === 2 && (rtPre.driftLifecycleB44 ?? 0) <= 0.08 && b50Pre > 0;
      const canWcTail = psPre === 2 && (rtPre.driftLifecycleB44 ?? 0) <= 0.14 && boost === 1 && hasNitroPre;
      const canPulse =
        canStartRetap ||
        (b50Pre > 0 && canCwCancel && straightEnoughForMini && notBlockingNitro) ||
        canRLink ||
        canWcTail;
      const accel = (rawAccel === 2 || (rawAccel === 0 && !canPulse)) ? 1 : rawAccel;
      const canExceed =
        (spdKmh < 200.0 && absSlip <= 1.02) ||
        (absSlip <= 1.02 && (psPre === 2 || psPre === 3 || psPre === 4 || psPre === 10)) ||
        (obsArr[80]! > 0.5 && obsArr[81]! < 0.18);
      const exceed = rawExceed === 1 && canExceed ? 1 : 0;
      const keys = this.keys;
      const prevUpHeld = keys.up, prevBoostHeld = keys.boost, prevExceedHeld = keys.exceed;
      const inStartWinNow = this.ticks * tickMs <= 100;
      const psAfterUp = (accel === 0 && prevUpHeld)
        ? (b50Pre > 0 && !(v.speedRaceMode?.kind === "grip")
            ? 2
            : ((psPre >= 13 && psPre <= 16) ? psPre : (inStartWinNow ? 1 : 0)))
        : psPre;
      const s0 = rtPre.speedSlots?.[0] ?? -1;
      const d0 = !!rtPre.speedSlotDisabled?.[0];
      const isTeam = s0 === 14 && !!v.teamBooster;
      const slotReadyBs = (psAfterUp === 0 || psAfterUp === 18) && !d0 && (s0 === 6 || isTeam);
      const dualArmBs = !!v.tuning?.dualBoosterEnabled && !v.dualBoostAuto &&
        (psAfterUp === 3 || psAfterUp === 4) && rtPre.dualBoosterState === 8;
      keys.left = steer === 1 || steer === 3; keys.right = steer === 2 || steer === 3;
      keys.up = true; keys.down = false; keys.upPulse = accel === 0;
      keys.boostPulse = boost === 1 && prevBoostHeld && !v.itemMode && (slotReadyBs || dualArmBs);
      keys.exceedPulse = exceed === 1 && prevExceedHeld && !rtPre.instantAccelerationActive &&
        !rtPre.raceMotionLocked && (v.tuning?.instAccelGaugeLength ?? 0) > 0 &&
        (rtPre.instantGauge ?? 0) >= (v.tuning?.instAccelGaugeMinUsable ?? 0);
      keys.drift = drift === 1; keys.boost = boost === 1; keys.exceed = exceed === 1;
      this.prev = [steerObservation(steer, this.prev[0]!), accel === 1 ? 1 : 0, drift, boost, exceed];
    } else {
      this.keys.upPulse = false;
      this.keys.boostPulse = false;
      this.keys.exceedPulse = false;
    }
    this.ticks++;
    return this.keys;
  }

  /** Call after every physics tick of the race, before anything else can clear the kart's wall-contact mark. */
  afterTick(v: any): void {
    if (v.runtime.collisionMotionHit) this.touched = true;
  }
}
