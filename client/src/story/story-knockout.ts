import type { StoryKnockout } from "./story-data";
import { storyRaceOf } from "./story-race";

interface RacerProgress { lap: number; distance: number }
interface Challenger { eliminated?: boolean; view: { root: { visible: boolean } } }
interface KnockoutStage {
  ui?: { gameplayUi?: { resetRankBoard(): void } };
  host: {
    paused: boolean;
    getTrack(): { getRouteState(owner: unknown): RacerProgress };
    getPhysics(): unknown;
    session: { selection?: unknown; ghosts: Challenger[]; lifecycle: {
      phase: number; startAtMs: number; finishAtMs: number;
      forceFinish(rawNowMs: number, result: { failed: boolean }): unknown[];
    } };
    handleTimeAttackActions(actions: unknown[], rawNowMs: number): void;
  };
}

/**
 * A lap starts at the timing line, so lap 2 means one completed lap.
 * At each crossing eliminate the last remaining racer once all others
 * have passed. A rank challenge keeps the full field to the finish.
 */
export class KnockoutRace {
  private nextLine = 2;
  private lost = false;
  readonly eliminated = new Set<number>();

  constructor(readonly rule: StoryKnockout, readonly laps: number) {}

  reset(): void {
    this.nextLine = 2;
    this.lost = false;
    this.eliminated.clear();
  }

  get failed(): boolean { return this.lost; }

  update(player: RacerProgress, ghosts: RacerProgress[]): void {
    if (this.lost) return;
    const active = ghosts.map((progress, index) => ({ progress, index }))
      .filter(racer => !this.eliminated.has(racer.index));
    if (this.rule.type === "rank") {
      this.lost = active.some(({ progress }) => progress.lap > this.laps &&
        (player.lap <= this.laps || progress.distance >= player.distance));
      return;
    }
    while (this.nextLine <= this.laps + 1 && active.length) {
      const field = [...active, { progress: player, index: -1 }];
      const behind = field.filter(racer => racer.progress.lap < this.nextLine);
      if (behind.length > 1) break;
      // Multiple crossings in the same frame are ordered by route distance.
      const last = behind[0] ?? field.reduce((a, b) => a.progress.distance < b.progress.distance ? a : b);
      if (last.index === -1) {
        this.lost = true;
        return;
      }
      this.eliminated.add(last.index);
      active.splice(active.indexOf(last), 1);
      this.nextLine++;
    }
  }
}

export function updateStoryKnockout(stage: KnockoutStage, rawNowMs: number): void {
  const { host } = stage;
  const { ghosts, lifecycle, selection } = host.session;
  const race = storyRaceOf(selection)?.knockout;
  if (!race || host.paused || lifecycle.finishAtMs) return;
  const eliminatedBefore = race.eliminated.size;
  if (lifecycle.phase !== 2 || !lifecycle.startAtMs) {
    race.reset();
  } else {
    const track = host.getTrack();
    race.update(track.getRouteState(host.getPhysics()), ghosts.map(ghost => track.getRouteState(ghost)));
  }
  ghosts.forEach((ghost, index) => {
    ghost.eliminated = race.eliminated.has(index);
    ghost.view.root.visible = !ghost.eliminated;
  });
  // The board freezes its seats on first draw. Only an elimination or retry
  // changes that roster, without resetting the minimap, timers or gauges.
  if (race.eliminated.size !== eliminatedBefore) stage.ui?.gameplayUi?.resetRankBoard();
  if (race.failed) {
    const actions = lifecycle.forceFinish(rawNowMs, { failed: true });
    if (actions.length) host.handleTimeAttackActions(actions, rawNowMs);
  }
}
