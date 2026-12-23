import { activeBrowserSession } from "../account/account-runtime";
import { ItemIdx } from "../item/item-catalog";
import { findTrackChoice } from "../resources/track-duplicates";
import { createStoryAiRace, type StoryAi } from "../story/story-ai";
import type { StoryLibrary } from "../story/story-resources";
import type { StoryRaceRequest } from "../story/story-race";
import { openReadyHome, type ReadyHomeController } from "../timeattack/ready-home";
import { showGameToast } from "../ui/game-popups";
import {
  isOpen,
  seasonError,
  type BattlePlan,
  type BattleRider,
  type BattleRun,
  type Campaign,
  type SeasonApi,
} from "./api";

export const playerTeam: BattleRider[] = [
  { name: "宝宝", character: 1, kart: 1644, dye: 1, color: 1 },
  { name: "皮蛋", character: 2, kart: 1645, dye: 1, color: 1 },
  { name: "黑妞", character: 3, kart: 1644, dye: 1, color: 1 },
];
// Local mappings onto the existing item controller's attack and defence effects.
const volleys: Record<string, number> = {
  santa: ItemIdx.waterFly,
  abyss: ItemIdx.waterFly,
  pirate: ItemIdx.rocket,
  hammer: ItemIdx.rocket,
  castle: ItemIdx.rocket,
  dynamite: ItemIdx.rocket,
  eagle: ItemIdx.ufo,
  witchUnion: ItemIdx.ufo,
};
const items = [
  ItemIdx.shield,
  ItemIdx.angel,
  ItemIdx.waterFly,
  ItemIdx.ufo,
  ItemIdx.booster,
  ItemIdx.waterBomb,
  ItemIdx.rocket,
];

export function campaignGrid(c: Campaign, run: BattleRun): StoryAi {
  const team = c.teams.find((t) => t.id === run.team);
  if (!team || !isOpen(team, run.start)) throw Error("战队暂未开放");
  const level = c.levels[team.level]?.[run.level],
    factor = c.factors[run.difficulty];
  if (!level || !factor || team.riders.length !== 4) throw Error("无法读取挑战赛等级");
  const riders: StoryAi[] = [...team.riders, ...playerTeam].map((r, i) => {
    const ally = i >= 4;
    const specials = i === 0 ? team.specials.map((s) => volleys[s] ?? ItemIdx.waterFly) : [];
    return {
      character: r.character,
      kart: r.kart,
      playerName: (ally ? "蓝 · " : "红 · ") + r.name,
      characterColor: r.dye,
      kartPaint: r.color,
      uniform: r.uniform,
      balloon: r.balloon,
      headBand: r.headBand,
      goggle: r.goggle,
      handGearL: r.handGearL,
      speed: (((ally ? 0.96 : factor / 100) * level.speedCm) / 100) * (1 - (i % 4) * 0.012),
      accel: 32,
      startTick: 0,
      level: run.difficulty,
      mode: "item",
      items,
      battle: { ...level, team: ally ? 1 : 2, specialStart: c.specialStart, specials },
    };
  });
  return { ...riders[0]!, opponents: riders.slice(1) };
}

export async function launchCampaign(
  controller: ReadyHomeController,
  api: SeasonApi,
  c: Campaign,
  plan: BattlePlan,
  signal: AbortSignal,
  leave: () => void,
) {
  const { host } = controller;
  const library = host.getLibrary();
  const previous = host.getSelection();
  const options = host.getReadyOptions();
  if (!previous || !library) throw Error("请先选择车辆和人物");
  const course = c.courses.find((t) => t.id === plan.track);
  const track = findTrackChoice(await library.timeAttackTrackCatalog(), plan.track);
  if (!course || !track) throw Error("当前资源不包含该赛道");
  if (signal.aborted || controller.disposed || activeBrowserSession() !== api.session) return;
  const { battle: run } = await api.submit({ action: "campaignStart", battle: plan });
  if (!run?.key || run.track !== track.id || run.team !== plan.team || run.difficulty !== plan.difficulty)
    throw Error("无法开始挑战赛");
  const ai = await createStoryAiRace(
    library as unknown as StoryLibrary,
    campaignGrid(c, run),
    track.id,
    course.laps,
  );
  if (signal.aborted || controller.disposed || activeBrowserSession() !== api.session) return;
  let receipt: Promise<string> | undefined;
  let returned = false;
  const restore = () => {
    host.setSelection(previous);
    host.setReadyOptions(options);
    controller.homeRequested = true;
    controller.homePage = "home";
  };
  const story: StoryRaceRequest = {
    ghosts: ai.racers.map((r) => r.ghost),
    laps: course.laps,
    license: ai.spec,
    restore,
    judge: (ms) => ai.won(ms),
    onFinish(ms, laps) {
      if (receipt || activeBrowserSession() !== api.session) return;
      const input = {
        action: "campaignEnd",
        key: run.key,
        battle: { ...plan, laps, elapsedMs: Math.round(ms), times: ai.finishTimes(ms) },
      };
      receipt = api
        .submit(input)
        .catch(() => api.submit(input))
        .then((result) => result.message, seasonError);
    },
    onReturn() {
      if (returned) return;
      returned = true;
      void (async () => {
        const notice = await receipt;
        if (controller.disposed || activeBrowserSession() !== api.session) return;
        await openReadyHome(controller, "home");
        if (notice) showGameToast(notice);
      })().catch(() => showGameToast("请重新打开活动中心查看结算"));
    },
  };
  leave();
  await controller.startRaceFromReady(
    { ...previous, trackId: track.id, mapPath: track.path, story },
    { ...options, speed: 1, settingSpeed: 1, version: "国服", booster: 0, showGhost: true },
  );
  if (!controller.disposed && host.shell.current === "Ready") {
    restore();
    showGameToast("挑战赛未能开始，请重试");
  }
}
