import { tr } from "../i18n/locale";
/** Ends live multiplayer presentation and opens the race result scene. */
import { showAccountToast, type OverlayDocument } from "../account/account-dialogs";
import { activeBrowserSession, refreshAccountAfterRace } from "../account/account-runtime";
import { fetchRaceLevelUps, type RaceLevelUpSession } from "../account/race-level-ups";
import { formatRaceReward, parseRaceRewards } from "../account/rewards";
import { restoreRacerDetail } from "./race-presenter-participants";

/**
 * 挡人模式 has no result rows to carry the reward, so the local player's
 * `race.rewards` entry is announced instead (ECONOMY.md 2.1).
 */
export function announceRoadblockReward(rewards: unknown, playerId: unknown,
  show: (message: string) => void = message => {
    if (typeof document !== "undefined" && activeBrowserSession())
      showAccountToast(document as unknown as OverlayDocument, message, 6_000);
  }): void {
  const reward = parseRaceRewards(rewards).get(String(playerId));
  if (reward) show(tr("本局奖励 {value}", { value: String(formatRaceReward(reward)) }));
}

/**
 * 升级: the racers whose race exp reached a new level join the award stand
 * with the level-up effect, once the data service has settled the race.
 */
export function revealRaceLevelUps(award: { showLevelUps?(playerIds: readonly string[]): void },
  raceId: unknown, session: RaceLevelUpSession | undefined = activeBrowserSession(),
  fetch: typeof fetchRaceLevelUps = fetchRaceLevelUps): void {
  if (typeof raceId !== "string" || !session || !award.showLevelUps) return;
  void fetch(session, raceId).then(levelUps => {
    if (levelUps.length) award.showLevelUps!(levelUps.map(levelUp => levelUp.playerId));
  });
}

interface ResultRow { playerId: unknown; [key: string]: unknown }
interface RaceSnapshot {
  flag?: { gameType:number };
  deathmatch?: { outcome?: { winningTeam: number } };
  raceId?: unknown;
  roadblock?: { runnerId: unknown };
  roadblockOutcome?: { runnerWon: boolean };
  roster: unknown;
  winningTeam?: unknown;
  rewards?: unknown;
}
interface ResultVehicle {
  imported: {
    object: unknown;
    animation?: { reset(nowMs: number): void };
    model: unknown;
    scene: unknown;
    renderScene?: { setOutlinesSkipped?(skip: boolean): void };
  };
  visual: unknown;
  effects: { setState(boost: number, drift: number, active: boolean,
    collision: boolean, nowMs: number): void };
  lampFlares: { resetInputVisibility(): void };
  audio: { stopRace(): void };
}
interface ResultParticipant {
  playerId: unknown;
  vehicle: ResultVehicle;
  draftEffect?: { reset(nowMs: number): void };
}
interface ResultView {
  root?: unknown;
  resetAnimation(): void;
  setModel(object: unknown, visual: unknown, animation: unknown,
    model: unknown, scene: unknown): void;
}
interface ResultScene {
  root: unknown;
  effectRoot: unknown;
  show(nowMs: number, local: unknown, ...args: unknown[]): void;
  showLevelUps?(playerIds: readonly string[]): void;
}

export interface RacePresenterResultsHost {
  flagHud?: { hide(): void };
  deathmatchResultAt?: number;
  playerId: unknown;
  cameraShake: { leave(force: boolean): void };
  cameraWave: { leave(): void };
  scene: { add(...objects: unknown[]): void };
  runtime: {
    local: unknown;
    resultSnapshot(): ResultRow[] | undefined;
    raceSnapshot(): RaceSnapshot;
  };
  assets: {
    mode?: string;
    participants: ResultParticipant[];
    draftAudio: { reset(): void };
  };
  views: Map<unknown, ResultView>;
  linkedPresentations: Map<unknown, { setMode(mode: number): void }>;
  roadblockHud?: { hide(): void };
  roadblockResult?: ResultScene;
  award?: ResultScene;
  resultView?: {
    show(results: ResultRow[], nowMs: number, snapshot: RaceSnapshot): void;
  };
  bgm?: {
    playResult(won: boolean): void;
    playMultiplayerPodium(): void;
  };
  roadblockFlag?: { dispose(): void };
  flyingPet?: { dispose(): void };
  trackEventEffects?: { dispose(): void };
  trackEventAudio?: { dispose(): void };
  trackDummyAudio?: { dispose(): void };
  warpCameraFrozen: boolean;
  warpHudHidden: boolean;
  resultVisible: boolean;
  clearGiant(): void;
  releaseShadowPresentations(): void;
}

export interface RacePresenterResultsDependencies {
  vehicleParts(vehicle: ResultVehicle): Array<{ removeFromParent(): void }>;
  winningPlayers(mode: string, roster: unknown, results: ResultRow[],
    winningTeam: unknown): unknown[];
  createVehicleView(scene: RacePresenterResultsHost["scene"]): ResultView;
}

function resetResultParticipant(participant: ResultParticipant,
  view: ResultView | undefined, nowMs: number,
  dependencies: RacePresenterResultsDependencies): void {
  restoreRacerDetail(participant, view);
  participant.draftEffect?.reset(nowMs);
  for (const part of dependencies.vehicleParts(participant.vehicle)) {
    part.removeFromParent();
  }
  const vehicle = participant.vehicle;
  vehicle.effects.setState(0, 0, false, false, nowMs);
  vehicle.lampFlares.resetInputVisibility();
  vehicle.imported.animation?.reset(nowMs);
  vehicle.audio.stopRace();
}

export function showRacePresenterResults(host: RacePresenterResultsHost,
  nowMs: number, dependencies: RacePresenterResultsDependencies): void {
  host.flagHud?.hide();
  host.clearGiant();
  host.roadblockFlag?.dispose();
  host.roadblockFlag = undefined;
  host.releaseShadowPresentations();
  host.flyingPet?.dispose();
  host.flyingPet = undefined;
  host.cameraShake.leave(true);
  host.cameraWave.leave();
  host.warpCameraFrozen = false;
  host.warpHudHidden = false;
  host.trackEventEffects?.dispose();
  host.trackEventEffects = undefined;
  host.trackEventAudio?.dispose();
  host.trackEventAudio = undefined;
  host.trackDummyAudio?.dispose();
  host.trackDummyAudio = undefined;

  const results = host.runtime.resultSnapshot();
  if (!results || !host.resultView) {
    throw new Error(tr("本局结果展示资源未就绪。"));
  }
  const snapshot = host.runtime.raceSnapshot();
  if (snapshot.deathmatch) {
    // A team score table remains over the arena; racing podiums require finish times.
    host.deathmatchResultAt = nowMs;
    host.resultVisible = true;
    host.assets.draftAudio.reset();
    const localTeam = (snapshot.roster as Array<{ playerId: unknown; team: number }>)
      .find(player => player.playerId === host.playerId)?.team;
    host.bgm?.playResult(snapshot.deathmatch.outcome?.winningTeam === localTeam);
    refreshAccountAfterRace();
    return;
  }
  if (snapshot.roadblock) {
    host.roadblockHud?.hide();
    if (!host.roadblockResult) {
      throw new Error(tr("挡人专属结算场景未就绪。"));
    }
    for (const participant of host.assets.participants) {
      resetResultParticipant(participant, host.views.get(participant.playerId),
        nowMs, dependencies);
    }
    host.roadblockResult.show(nowMs, host.runtime.local,
      host.assets, host.views, snapshot);
    host.scene.add(host.roadblockResult.root, host.roadblockResult.effectRoot);
    host.assets.draftAudio.reset();
    host.resultView.show(results, nowMs, snapshot);
    host.resultVisible = true;
    host.bgm?.playResult(snapshot.roadblockOutcome?.runnerWon ===
      (snapshot.roadblock.runnerId === host.playerId));
    announceRoadblockReward(snapshot.rewards, host.playerId);
    refreshAccountAfterRace();
    return;
  }

  if (snapshot.flag?.gameType === 7 && !snapshot.winningTeam) {
    // The overtime limit can expire tied. The winner podium has a permanent
    // victory sign, so keep the arena behind the normal team result sheet.
    host.resultView.show(results, nowMs, snapshot);
    host.resultVisible = true;
    host.assets.draftAudio.reset();
    refreshAccountAfterRace();
    return;
  }
  if (!host.award) throw new Error(tr("本局颁奖资源未就绪。"));
  const winners = dependencies.winningPlayers(host.assets.mode ?? "individual",
    snapshot.roster, results, snapshot.winningTeam);
  for (const result of results) {
    if (!winners.includes(result.playerId) || host.views.has(result.playerId)) {
      continue;
    }
    const participant = host.assets.participants.find(candidate =>
      candidate.playerId === result.playerId)!;
    const view = dependencies.createVehicleView(host.scene);
    const vehicle = participant.vehicle;
    view.setModel(vehicle.imported.object, vehicle.visual,
      vehicle.imported.animation, vehicle.imported.model,
      vehicle.imported.scene);
    host.views.set(result.playerId, view);
  }
  for (const [playerId, linked] of host.linkedPresentations) {
    host.views.get(playerId)?.resetAnimation();
    linked.setMode(1);
  }
  host.award.show(nowMs, host.runtime.local, results, host.views, snapshot);
  revealRaceLevelUps(host.award, snapshot.raceId);
  for (const participant of host.assets.participants) {
    resetResultParticipant(participant, host.views.get(participant.playerId),
      nowMs, dependencies);
  }
  host.assets.draftAudio.reset();
  host.scene.add(host.award.root, host.award.effectRoot);
  host.resultView.show(results, nowMs, snapshot);
  host.resultVisible = true;
  host.bgm?.playMultiplayerPodium();
  // race.rewards are credited by the data service; catch the wallet and level up.
  refreshAccountAfterRace();
}
