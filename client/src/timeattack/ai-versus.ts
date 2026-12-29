/**
 * 与 AI 对战: the player drives an ordinary solo race on the run's track with the AI run as the
 * Ghost, the way 我的幻影 shows the player's own best run. It rides on the story race request
 * (like the OB replay in replay-session.ts, without `observe`): the builder takes the Ghost from
 * here, and the result touches neither the time attack records nor the AI 榜.
 */
import { tr } from "../i18n/locale";
import type { StoryMission } from "../story/story-data";
import type { StoryRaceOutcome } from "../story/story-race";
import type { ReadyOptions, ReadySelection } from "./ready-flow";
import type { ReadyHomeController } from "./ready-home";
import { storyGhostSources } from "./ready-story";
import { findAIKart, type AIKart } from "./ai-run-selection";

export interface AIVersusRequest {
  trackId: string;
  trackPath: string;
  /** The AI run's recording (.ksv) and what it was driven with. */
  ksv: Uint8Array;
  riderName: string;
  laps: number;
  speed: number;
  booster: number;
  onReturn(outcome: StoryRaceOutcome): void;
}

/** Decode the recording and start the race; resolves once the race is running. */
export async function startAIVersus(controller: ReadyHomeController, request: AIVersusRequest): Promise<void> {
  const host = controller.host;
  const library = host.getLibrary();
  if (!library) throw new Error("游戏资源库尚未准备好。");
  const previous = host.getSelection();
  if (!previous || controller.disposed) throw new Error("请先在计时赛选好车辆和人物。");
  const previousOptions = host.getReadyOptions();
  const catalog = await library.timeAttackGarageCatalog();
  const mission = { kind: "Shadow", track: request.trackId, laps: request.laps, timeLimitMs: 0, speed: request.speed,
    rival: undefined } as unknown as StoryMission;
  const source = storyGhostSources(request.ksv, request.trackId, mission, catalog as never).sources[0];
  if (!source) throw new Error("AI 的录像里没有车手。");
  if (source.equipment.kart === 0) {
    // KSV has no system key. Only AI runs give zero an unambiguous meaning.
    const practice = findAIKart(catalog.karts as AIKart[], 0);
    if (!practice) throw new Error(tr("缺少练习用卡丁车。"));
    source.equipment.systemKey = practice.systemKey;
    source.equipment.kartPath = practice.path;
  }
  source.equipment.playerName = request.riderName;
  const restore = (): void => {
    host.setSelection(previous);
    host.setReadyOptions(previousOptions);
    controller.homeRequested = true;
    controller.homePage = "single";
  };
  // The player's own kart and rider; the track, laps, speed and mode of the AI run.
  const selection: ReadySelection = {
    ...previous, mapPath: request.trackPath, trackId: request.trackId, ranked: undefined, aiRace: undefined,
    // No `judge`: the finish line shows 完成 as a time attack does (a judged loss would read 未完成);
    // who won is told back on the AI 榜.
    story: { ghosts: [source], laps: request.laps, restore,
      onReturn: (outcome: StoryRaceOutcome) => request.onReturn(outcome) },
  };
  const options: ReadyOptions = { ...previousOptions, speed: request.speed === 4 ? 4 : 7, settingSpeed: request.speed,
    version: "国服", booster: request.booster, showGhost: true };
  await controller.startRaceFromReady(selection, options);
  if (controller.disposed) return;
  if (host.shell.current === "Ready") {
    restore();
    throw new Error("对战未能开始，请重试。");
  }
}
