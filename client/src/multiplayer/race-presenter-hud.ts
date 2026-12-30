/** Publishes rank, time gap, tachometer and the final multiplayer scene frame. */
import { feedRacePresenterItemHud, type RacePresenterItemHudHost } from "./race-presenter-items";
import type { BraveHud } from "./brave-hud";
import type { DeathmatchHud } from "./deathmatch-hud";
import type { DeathmatchRuntime } from "./deathmatch-runtime";
import type { Camera } from "three";
import { onPhone } from "../ui/phone-mark";
import { sampleWrongWay, type WrongWayPhysics, type WrongWaySample,
  type WrongWayTrack } from "../ui/wrong-way-warning";

interface RaceRankRow { participantId: unknown; [key: string]: unknown }
interface RaceRankBoard {
  rank?: number;
  rows: RaceRankRow[];
  [key: string]: unknown;
}
interface RaceProgress { distance?: number; lap?: number; [key: string]: unknown }
interface RaceResult { playerId: unknown; elapsedMs: number | null }

/** Rank progress of a racer that left before reporting any: behind everyone. */
const OUT_WITHOUT_PROGRESS: RaceProgress = Object.freeze({ distance: -Number.MAX_VALUE, lap: 0 });

export interface RacePresenterHudHost {
  braveHud?: BraveHud;
  flagHud?: import("./flag-hud").FlagHud;
  deathmatchHud?: DeathmatchHud;
  playerId: unknown;
  race: { roster: Array<{ playerId: unknown; name: string; device?: string }>; gameplay?: string };
  runtime: RacePresenterItemHudHost["runtime"] & {
    mapping?: {offsetMs:number};
    room?: {race?: {flag?: import("./rotation-rules").FlagState}};
    deathmatch?: DeathmatchRuntime;
    local: {
      flagStart?: unknown;
      resetSuspended?: boolean;
      lifecycle: { state: unknown };
      physics: WrongWayPhysics & {
        body: WrongWayPhysics["body"] & { position?: { x: number; y: number; z: number } };
        giant?: { setRank(rank: number | undefined): void };
        consumeTeamGaugeFullAnimation(): boolean;
        consumeTimeAttackTachometerGaugePreserve(): unknown;
        consumeTimeAttackTachometerNormalBooster(): unknown;
      };
      track: WrongWayTrack & { skydome?: unknown };
      raceProgress(): RaceProgress | undefined;
    };
    remotes: {
      copyWebPose?(playerId: string): { position: { x: number; y: number; z: number } } | undefined;
      rankDisconnected(playerId: unknown): boolean;
      hasDeparted(playerId: unknown): boolean;
      raceProgress(playerId: unknown): RaceProgress | undefined;
    };
    finishDeadline: number | undefined;
    finishSnapshot(): RaceResult[];
    resultSnapshot(): RaceResult[] | undefined;
    latencyMs(playerId: unknown): number | undefined;
    localDraftHudActive(): boolean;
    draftPresentationVisible(playerId: unknown): boolean;
  };
  rankRoster: {
    progress(playerId: unknown): unknown;
    out(playerId: unknown): boolean;
  };
  views: Map<unknown, unknown>;
  hud: RacePresenterItemHudHost["hud"] & {
    markerTints(): unknown;
    setFlagMarker?(f:import("./rotation-rules").FlagState, local: string):void;
    startTeamBoostGaugeFull(): void;
    update(local: unknown, nowMs: number,
      remotePoses: unknown[], board: RaceRankBoard): void;
    timeGapEnabled: boolean;
    hideTimeGap(): void;
    updateTimeGap(local: unknown, nowMs: number,
      progress: Array<{ playerId: unknown; name: string;
        progress: RaceProgress | undefined }>, playerId: unknown): void;
  };
  action2d: { setFinishDeadline(deadline: number | undefined): void };
  /** 逆向提示 (ui/wrong-way-warning.ts), when it loaded. */
  wrongWay?: { update(nowMs: number, sample: WrongWaySample): void };
  warpHudHidden: boolean;
  gaugePreserve: { update(nowMs: number, value: unknown): unknown };
  tachometer: unknown;
  audioStarted: boolean;
  assets: { draftAudio: {
    update(draftVisible: boolean, localHudActive: boolean): void;
  } };
  scene: unknown;
  camera: unknown;
}

export interface RacePresenterHudDependencies {
  rankByProgress(roster: RacePresenterHudHost["race"]["roster"],
    playerId: unknown, progress: (playerId: unknown) => unknown,
    tints: unknown, finish: RaceResult[],
    latency: (playerId: unknown) => number | undefined): RaceRankBoard | undefined;
  rankFallback(roster: RacePresenterHudHost["race"]["roster"],
    playerId: unknown, tints: unknown,
    latency: (playerId: unknown) => number | undefined): RaceRankBoard;
  rankWithResults(board: RaceRankBoard, results: RaceResult[]): RaceRankBoard;
  updateTachometer(tachometer: unknown,
    physics: RacePresenterHudHost["runtime"]["local"]["physics"],
    nowMs: number, unsignedNowMs: number, secondUnsignedNowMs: number,
    elapsed: number, gaugePreserve: unknown,
    normalBooster: unknown, draftHudActive: boolean): void;
  prepareScene(scene: unknown, camera: unknown, force?: boolean): void;
  racingState: unknown;
}

export function finishRacePresenterFrame(host: RacePresenterHudHost,
  nowMs: number, remotePoses: unknown[],
  dependencies: RacePresenterHudDependencies): void {
  const { runtime, race, playerId, hud } = host;
  const { local, remotes } = runtime;
  const { physics, track } = local;
  if (host.deathmatchHud && runtime.deathmatch)
    host.deathmatchHud.update(nowMs, runtime.deathmatch.hudState(nowMs));
  const latency = (id: unknown) => remotes.rankDisconnected(id)
    ? undefined : runtime.latencyMs(id);
  const tints = hud.markerTints();
  // Not in the release: a racer out of the race before it reported any
  // progress (it never loaded, or left while the race was starting) would
  // keep the progress board from ever forming, so it ranks last there. It
  // stays on the board: the release board throws when its racers or slots
  // change during a race, which stopped the race for everyone still in it.
  // 50人乱斗: one racer of 50 who has not reported yet (a slow or lost
  // connection) ranks last instead of keeping the board in roster order.
  const brawl = host.race.gameplay === "brawl";
  const progress = (id: unknown) => host.rankRoster.progress(id) ??
    (brawl || remotes.hasDeparted(id) ? OUT_WITHOUT_PROGRESS : undefined);
  const progressBoard = dependencies.rankByProgress(race.roster, playerId,
    progress, tints, runtime.finishSnapshot(), latency);
  physics.giant?.setRank(progressBoard === undefined
    ? undefined : progressBoard.rank! - 1);

  let board = progressBoard ?? dependencies.rankFallback(race.roster,
    playerId, hud.markerTints(), id => remotes.rankDisconnected(id)
      ? undefined : runtime.latencyMs(id));
  const flag = runtime.room?.race?.flag;
  if (host.flagHud && flag) {
    const serverTime=nowMs+(runtime.mapping?.offsetMs ?? 0);
    const self=String(playerId);
    const remaining=Math.max(0,Math.min(flag.overtime?60000:180000,(runtime.finishDeadline ?? nowMs+180000)-nowMs));
    host.flagHud.update(flag,{now:nowMs,serverTime,self,remaining,team:host.flagHud.team,camera:host.camera as Camera,
      pose: id=>id===self && physics.body.position ? {position:physics.body.position,forward:physics.body.forward}
        : remotes.hasDeparted(id)?undefined:remotes.copyWebPose?.(id)});
    hud.setFlagMarker?.(flag,self);
    board=host.flagHud.rank(board, flag, serverTime);
  }
  const results = runtime.resultSnapshot();
  if (results) board = dependencies.rankWithResults(board, results);
  // Not in the release: racers at a phone, whose names get its sign.
  const phones = new Set<unknown>(race.roster.filter(onPhone).map(racer => racer.playerId));
  const phone = (id: unknown) => phones.has(id) ? { phone: true } : {};
  board = {
    ...board,
    rows: board.rows.map(row => ({
      ...row,
      ...phone(row.participantId),
      out: host.rankRoster.out(row.participantId),
      disconnected: remotes.rankDisconnected(row.participantId),
    })),
  };
  host.action2d.setFinishDeadline(!runtime.deathmatch && !local.flagStart && local.lifecycle.state === dependencies.racingState
    ? runtime.finishDeadline : undefined);
  host.wrongWay?.update(nowMs, sampleWrongWay(physics, track,
    local.lifecycle.state === dependencies.racingState && !host.warpHudHidden));
  if (host.braveHud && physics.body.position) {
    const finished = runtime.finishSnapshot();
    host.braveHud.update(nowMs, {
      active: local.lifecycle.state === dependencies.racingState && !host.warpHudHidden &&
        !local.resetSuspended && !results,
      camera: host.camera as Camera,
      position: physics.body.position,
      pose: id => remotes.hasDeparted(id) ? undefined : remotes.copyWebPose?.(id),
      finished: id => finished.some(result => result.playerId === id),
    });
  }
  if (physics.consumeTeamGaugeFullAnimation()) hud.startTeamBoostGaugeFull();
  feedRacePresenterItemHud(host, nowMs);
  hud.update(local, nowMs, remotePoses, board);
  if (hud.timeGapEnabled && (host.warpHudHidden || runtime.deathmatch || local.flagStart)) hud.hideTimeGap();
  if (hud.timeGapEnabled && !host.warpHudHidden && !runtime.deathmatch && !local.flagStart) {
    const finishes = runtime.finishSnapshot();
    hud.updateTimeGap(local, nowMs,
      race.roster.filter(racer => host.views.has(racer.playerId)).map(racer => {
        const progress = racer.playerId === playerId
          ? local.raceProgress() : remotes.raceProgress(racer.playerId);
        const finish = finishes.find(result => result.playerId === racer.playerId);
        return {
          playerId: racer.playerId,
          name: racer.name,
          ...phone(racer.playerId),
          progress: finish ? {
            distance: progress?.distance ?? 0,
            lap: progress?.lap ?? 0,
            finishElapsedMs: finish.elapsedMs,
          } : progress,
        };
      }), playerId);
  }

  const unsignedNowMs = Math.trunc(nowMs) >>> 0;
  const preservedGauge = host.gaugePreserve.update(nowMs,
    physics.consumeTimeAttackTachometerGaugePreserve());
  dependencies.updateTachometer(host.tachometer, physics, nowMs,
    unsignedNowMs, unsignedNowMs, 0, preservedGauge,
    physics.consumeTimeAttackTachometerNormalBooster(),
    runtime.localDraftHudActive());
  if (host.audioStarted) {
    host.assets.draftAudio.update(runtime.draftPresentationVisible(playerId),
      runtime.localDraftHudActive());
  }
  dependencies.prepareScene(host.scene, host.camera, false);
  if (track.skydome) dependencies.prepareScene(track.skydome, host.camera);
}
