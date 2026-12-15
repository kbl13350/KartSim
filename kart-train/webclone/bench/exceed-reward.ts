/** Rewards only useful exceed activations, measured by speed gained shortly after activation. */
export class ExceedRewardTracker {
  private active = false;
  private windowSteps = 0;
  private cooldownSteps = 0;
  private startKmh = 0;
  private peakKmh = 0;

  reset(active = false): void {
    this.active = active;
    this.windowSteps = 0;
    this.cooldownSteps = 0;
    this.startKmh = 0;
    this.peakKmh = 0;
  }

  update(active: boolean, speedBeforeKmh: number, speedAfterKmh: number,
    repeat: number, rewardPerKmh: number, tickSec = 0.016): number {
    const decisionSeconds = Math.max(tickSec, repeat * tickSec);
    if (active && !this.active && this.cooldownSteps === 0) {
      this.windowSteps = Math.max(1, Math.ceil(0.4 / decisionSeconds));
      this.cooldownSteps = Math.ceil(1 / decisionSeconds);
      this.startKmh = speedBeforeKmh;
      this.peakKmh = speedAfterKmh;
    } else if (this.windowSteps > 0) {
      this.peakKmh = Math.max(this.peakKmh, speedAfterKmh);
    }

    if (this.cooldownSteps > 0) this.cooldownSteps--;
    if (this.windowSteps > 0) this.windowSteps--;

    let reward = 0;
    if (this.windowSteps === 0 && this.peakKmh > 0) {
      const usefulGain = Math.min(80, Math.max(0, this.peakKmh - this.startKmh - 8));
      reward = rewardPerKmh * usefulGain;
      this.peakKmh = 0;
    }
    this.active = active;
    return reward;
  }
}
