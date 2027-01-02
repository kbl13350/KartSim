import { activeBrowserSession } from "../account/account-runtime";
import { beginStory, fetchStory, finishStory, storyError, type StorySnapshot } from "../story/story-api";
import { findTrackChoice } from "../resources/track-duplicates";
import { gameLocale, tr } from "../i18n/locale";
import { ensureFeatureResources } from "../ui/resource-panel";
import { ksvCompression } from "../codecs/ksv-compression";
import { decodeKsvFile } from "../game/ghost/ksv-codec";
import { U1 } from "../generated/library.js";
import { b4 } from "../generated/formats.js";
import panels from "../story/story-panels.json";
import { playableStoryMission, storyScenePages, type StoryChapter,
  type StoryMission, type StoryStep } from "../story/story-data";
import { KnockoutRace } from "../story/story-knockout";
import { createStoryAiRace } from "../story/story-ai";
import { storyCourseCleared } from "../story/story-course";
import { chaseFinishCleared, type ChaseRule } from "../story/story-chase";
import { clearOpenMultiplayerSteps, clearStoryStep, isChapterCleared, isChapterOpen,
  isStepAvailable, isStepCleared, loadStoryProgress, requiredStepCount, saveStoryProgress,
  type StoryProgress } from "../story/story-progress";
import type { StoryGhostSource, StoryRaceOutcome } from "../story/story-race";
import { STORY_ROOT, StoryResources, type StoryLibrary } from "../story/story-resources";
import { storyChapterCardPaths } from "../story/story-card-art";
import type { StoryMenuChapter } from "../ui/main-menu-view";
import { decodeStoryTexture, openStoryMap, openStoryMessage, openStoryReady,
  openStoryScene, type StoryMapWindow, type StoryRiderPreview } from "../ui/story-windows";
import { loadStoryTrackCard, type StoryTrackCardLibrary } from "../ui/story-track-card";
import { ghostEquipmentFromKsv } from "./ghost-equipment";
import type { ReadySelection } from "./ready-flow";
import { closeReadyHomeWhenCovered, openReadyHome, type ReadyHomeController } from "./ready-home";
import type { ReadyOptions } from "../ui/ready-options";

/**
 * 故事模式 over the 单人游戏 page: chapter list → chapter map → step window →
 * dialogue → race → back to the map with the step cleared or not.
 */

interface CatalogEntry { itemId: number; path: string; systemKey?: string; title?: string }
interface StoryCatalog { karts: CatalogEntry[]; characters: CatalogEntry[] }
interface StoryReadyLibrary extends StoryLibrary {
  timeAttackGarageCatalog(): Promise<StoryCatalog>;
  timeAttackTrackCatalog(): Promise<Array<{ id: string; path: string }>>;
  timeAttackRandomTrackNames?(): Promise<Map<string, string>>;
}

interface StoryWindow { dispose(): void }

export interface ReadyStoryController extends ReadyHomeController {
  storyResources?: StoryResources;
  storyWindow?: StoryWindow;
  storyMap?: StoryMapWindow & { chapter: string };
  storyMessage?: StoryWindow;
  storyBusy?: boolean;
  /**
   * Bumped when story mode is left (map closed, home closed); a story open
   * still loading from before then drops its window.
   */
  storyGeneration?: number;
  storySnapshot?: StorySnapshot;
}

const KSV_Z_CEILINGS = [1500, 3000];

const generation = (controller: ReadyStoryController): number => controller.storyGeneration ?? 0;

/** Leave story mode: close its windows and cancel opens still loading. */
export function leaveStory(controller: ReadyStoryController): void {
  controller.storyGeneration = generation(controller) + 1;
  closeStory(controller);
}

/** Story windows only open while the 单人游戏 page they belong to is up. */
function stale(controller: ReadyStoryController, started: number): boolean {
  return controller.disposed || generation(controller) !== started || !controller.activeHome;
}

function storyLibrary(controller: ReadyStoryController): StoryReadyLibrary | undefined {
  const library = controller.host.getLibrary() as Partial<StoryReadyLibrary> | undefined;
  return typeof library?.canonicalCandidates === "function" ? library as StoryReadyLibrary
    : undefined;
}

function resources(controller: ReadyStoryController): StoryResources | undefined {
  const library = storyLibrary(controller);
  if (!library) return undefined;
  if (controller.storyResources?.library !== library)
    controller.storyResources = new StoryResources(library);
  return controller.storyResources;
}

/** The release message box (dialog2_customMessageBox) over story mode. */
function showStoryMessage(controller: ReadyStoryController, message: string): void {
  const library = storyLibrary(controller);
  if (!library || controller.disposed) return;
  controller.storyMessage?.dispose();
  controller.storyMessage = undefined;
  const close = (): void => {
    controller.storyMessage?.dispose();
    controller.storyMessage = undefined;
  };
  void openStoryMessage({ library, root: controller.host.root, title: tr("故事模式"), message,
    onClose: close }).then(view => {
    if (controller.disposed) view.dispose();
    else controller.storyMessage = view;
  }).catch(error => controller.activeHome?.showNotice(
    `故事模式：${message}（${error instanceof Error ? error.message : String(error)}）`));
}

function report(controller: ReadyStoryController, error: unknown): void {
  const message = error instanceof Error ? error.message : String(error);
  console.error("[story]", error);
  showStoryMessage(controller, message);
}

function closeStoryWindow(controller: ReadyStoryController): void {
  controller.storyWindow?.dispose();
  controller.storyWindow = undefined;
}

export function closeStory(controller: ReadyStoryController): void {
  closeStoryWindow(controller);
  controller.storyMap?.dispose();
  controller.storyMap = undefined;
  controller.storyMessage?.dispose();
  controller.storyMessage = undefined;
}

const cardTextures = new WeakMap<object, Map<string, Promise<Array<{
  image: CanvasImageSource; width: number; height: number }> | undefined>>>();

/** A complete four-state family wins over an ambiguous single filename. */
function chapterCard(library: StoryReadyLibrary, chapter: string) {
  let cache = cardTextures.get(library);
  if (!cache) cardTextures.set(library, cache = new Map());
  const locale = gameLocale();
  const key = `${locale}:${chapter}`;
  let pending = cache.get(key);
  if (!pending) {
    pending = Promise.resolve().then(async () => {
      const paths = storyChapterCardPaths(library, chapter, locale);
      return paths.length ? Promise.all(paths.map(path =>
        decodeStoryTexture(library.canonicalCandidates(path)[0]!))) : undefined;
    }).catch(() => undefined);
    cache.set(key, pending);
  }
  return pending;
}

const subTextures = new WeakMap<object, Map<string, Promise<{
  image: CanvasImageSource; width: number; height: number } | undefined>>>();

/** select/sub/<chapter>.png, the picture on the release chapter board. */
function chapterPicture(library: StoryReadyLibrary, chapter: string) {
  let cache = subTextures.get(library);
  if (!cache) subTextures.set(library, cache = new Map());
  const key = `${gameLocale()}:${chapter}`;
  let pending = cache.get(key);
  if (!pending) {
    pending = Promise.resolve().then(() =>
      decodeStoryTexture(U1(library, [`${STORY_ROOT}/select/sub`], chapter) as never))
      .catch(() => undefined);
    cache.set(key, pending);
  }
  return pending;
}

/** Chapters with their cards, lock state and progress for the 故事模式 tab. */
export async function loadStoryMenu(controller: ReadyStoryController): Promise<StoryMenuChapter[]> {
  const story = resources(controller);
  if (!story) return [];
  const chapters = await story.loadChapters();
  const { progress } = await fetchStory(activeBrowserSession());
  const stepsByChapter = new Map<string, StoryStep[]>();
  await Promise.all(chapters.map(async chapter => {
    try {
      stepsByChapter.set(chapter.name, await story.loadSteps(chapter.name));
    } catch {
      // A chapter without step data stays listed but cannot open.
    }
  }));
  return Promise.all(chapters.map(async chapter => {
    const steps = stepsByChapter.get(chapter.name);
    // A fork's other branch is never played: count the shortest run to an ending.
    const total = steps && requiredStepCount(steps);
    const done = progress.cleared[chapter.name]?.length ?? 0;
    const library = story.library as StoryReadyLibrary;
    return {
      id: chapter.id, name: chapter.name, title: chapter.title, subTitle: chapter.subTitle, desc: chapter.desc,
      card: await chapterCard(library, chapter.name),
      sub: await chapterPicture(library, chapter.name),
      showNew: chapter.showNew,
      open: !!steps && isChapterOpen(progress, chapter, chapters, stepsByChapter),
      cleared: !!steps && isChapterCleared(progress, chapter.name, steps),
      progress: total === undefined ? tr("暂无关卡数据") : tr("已完成 {done} / {total} 关", { done: Math.min(done, total), total: total }),
    };
  }));
}

async function chapterOf(story: StoryResources, name: string): Promise<StoryChapter> {
  const chapter = (await story.loadChapters()).find(entry => entry.name === name);
  if (!chapter) throw new Error(`找不到章节 ${name}`);
  return chapter;
}

/** Open a chapter's map over the 单人游戏 page. */
export async function openStoryChapter(controller: ReadyStoryController, name: string,
  options: { notice?: string } = {}): Promise<void> {
  const story = resources(controller);
  if (!story || controller.storyBusy || controller.disposed) return;
  controller.storyBusy = true;
  const started = generation(controller);
  try {
    await ensureFeatureResources(controller.host.root, "story").catch(() => undefined);
    const chapter = await chapterOf(story, name);
    const account = activeBrowserSession();
    const [steps, map, snapshot] = await Promise.all([story.loadSteps(name), story.loadMap(name),
      fetchStory(account,chapter.id)]);
    if (stale(controller, started) || account!==activeBrowserSession()) return;
    controller.storySnapshot = snapshot;
    // Offline practice retains the old local save. It can never unlock an
    // account reward. Signed-in riders advance these goals in multiplayer.
    if (!account) {
      const opened = clearOpenMultiplayerSteps(snapshot.progress, name, steps);
      if (opened !== snapshot.progress) saveStoryProgress(opened);
      snapshot.progress = opened;
    }
    const progress = (): StoryProgress => snapshot.progress;
    closeStory(controller);
    const window = await openStoryMap({
      library: story.library, root: controller.host.root, chapter, steps, map,
      chapterCleared: () => isChapterCleared(progress(), name, steps),
      isCleared: step => isStepCleared(progress(), name, step.id),
      isOpen: step => isStepAvailable(progress(), name, step),
      onStep: step => { void openStoryStep(controller, chapter, step); },
      onClose: () => leaveStory(controller),
      onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
    });
    if (stale(controller, started)) {
      window.dispose();
      return;
    }
    controller.storyMap = { ...window, chapter: name };
    if (options.notice) showStoryMessage(controller, options.notice);
  } catch (error) {
    report(controller, error);
  } finally {
    controller.storyBusy = false;
  }
}

async function trackTitle(library: StoryReadyLibrary, track: string): Promise<string> {
  try {
    const names = await library.timeAttackRandomTrackNames?.();
    return names?.get(track) ?? names?.get(track.toLowerCase()) ?? track;
  } catch {
    return track;
  }
}

interface StoryPanel {
  reward: string;
  goal?: number;
  category?: number;
  itemId?: number;
  currency?: string;
  emblem?: number;
}
const storyPanels: Readonly<Record<string, StoryPanel>> = panels;

function fixedEquipment(catalog: StoryCatalog, mission: StoryMission) {
  const kart = mission.fixedKartId === undefined ? undefined
    : catalog.karts.find(entry => entry.itemId === mission.fixedKartId);
  const character = mission.fixedCharId === undefined ? undefined
    : catalog.characters.find(entry => entry.itemId === mission.fixedCharId);
  return { kart, character };
}

async function loadStoryPreview(controller: ReadyStoryController, library: StoryReadyLibrary,
  mission: StoryMission, started: number): Promise<StoryRiderPreview | undefined> {
  const selection = controller.host.getSelection();
  if (!selection || stale(controller, started)) return;
  const [environment, catalog, { ny }] = await Promise.all([controller.acquireReadyToonEnvironment(library as never),
    library.timeAttackGarageCatalog(), import("../generated/ui.js")]);
  const fixed = fixedEquipment(catalog, mission);
  const kart = fixed.kart ?? (selection.vehicleItemId !== undefined && selection.vehiclePath
    ? b4(catalog.karts, selection.vehicleItemId, selection.vehiclePath, selection.vehicleSystemKey) : undefined);
  const character = fixed.character ?? catalog.characters.find(entry => entry.itemId === selection.characterItemId &&
    entry.path.toLowerCase() === selection.characterPath?.toLowerCase());
  if (!environment || !kart || !character || stale(controller, started)) return;
  return (ny as unknown as { load(...args: unknown[]): Promise<StoryRiderPreview> })
    .load(library, kart, character, environment, controller.host.toonStageBinding, controller.host.getProfile());
}

async function openStoryStep(controller: ReadyStoryController, chapter: StoryChapter,
  step: StoryStep): Promise<void> {
  const story = resources(controller);
  if (!story || controller.storyBusy) return;
  controller.storyBusy = true;
  const started = generation(controller);
  try {
    const info = controller.storySnapshot?.steps[step.id];
    const progress = controller.storySnapshot?.progress ?? loadStoryProgress();
    const multi = step.mode === "multi";
    const key = `${chapter.id}.${step.id}`;
    const panel = storyPanels[key];
    const target = info?.goal ?? panel?.goal;
    const amount = controller.storySnapshot?.progress.goals?.[key] ?? 0;
    const mission: StoryMission = multi
      ? { kind: "Multi", track: "", speed: 7, laps: 0, timeLimitMs: 0 }
      : await story.loadMission(chapter.name, step);
    const library = story.library as StoryReadyLibrary;
    const track = multi ? undefined : findTrackChoice(await library.timeAttackTrackCatalog(), mission.track);
    // The release track card, as the time attack Ready view shows it.
    const cardLibrary = library as unknown as StoryTrackCardLibrary;
    const trackCard = track && typeof cardLibrary.trackMetadata === "function"
      ? await loadStoryTrackCard(cardLibrary, track).catch(error => {
        console.warn("[story] track card", error);
        return undefined;
      }) : undefined;
    if (stale(controller, started)) return;
    closeStoryWindow(controller);
    const xp = activeBrowserSession()?.summary()?.progress.exp;
    const unavailable = info?.minExp && xp !== undefined && xp < info.minExp
      ? storyError(new Error("EXP_REQUIRED"))
      : multi || track ? undefined : tr("赛道 {track} 不在本地资源中", { track: mission.track });
    const window = await openStoryReady({
      library, root: controller.host.root, chapter,
      step: { ...step, prize: info?.reward || panel?.reward || step.prize }, mission, trackCard,
      rewardEmblem: info?.emblem || panel?.emblem,
      rewardIcon: panel && !panel.emblem && !info?.emblem ? {
        category: panel.category ?? 0, itemId: panel.itemId ?? 0, currency: panel.currency,
      } : undefined,
      loadPreview: () => loadStoryPreview(controller, library, mission, started),
      goal: target ? { amount, target } : undefined,
      trackTitle: multi ? "" : trackCard?.title ?? await trackTitle(library, mission.track),
      cleared: isStepCleared(progress, chapter.name, step.id), previewPrize: !info,
      playable: multi || playableStoryMission(mission), unavailable,
      onStart: () => { void playStoryStep(controller, chapter, step, mission); },
      onClose: () => {
        closeStoryWindow(controller);
        controller.storyMap?.focus();
      },
      onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
    });
    if (stale(controller, started)) {
      window.dispose();
      return;
    }
    controller.storyWindow = window;
    // 开始 stays in its release disabled state; say why in the release message box.
    if (unavailable) showStoryMessage(controller, unavailable);
    else if (!multi && !playableStoryMission(mission))
      showStoryMessage(controller, tr("这一关的玩法网页版暂未开放，敬请期待。"));
  } catch (error) {
    report(controller, error);
  } finally {
    controller.storyBusy = false;
  }
}

/** The dialogue first, when the step has one, then the race. */
async function playStoryStep(controller: ReadyStoryController, chapter: StoryChapter,
  step: StoryStep, mission: StoryMission): Promise<void> {
  const story = resources(controller);
  if (!story || controller.storyBusy) return;
  controller.storyBusy = true;
  const started = generation(controller);
  try {
    closeStoryWindow(controller);
    let pages: ReturnType<typeof storyScenePages> = [];
    if (step.visualScene) {
      try {
        pages = storyScenePages(await story.loadScene(chapter.name, step.visualScene));
      } catch {
        pages = [];
      }
    }
    if (stale(controller, started)) return;
    if (pages.length) {
      const emotions = await story.loadEmotions().catch(() => new Map());
      if (stale(controller, started)) return;
      // SceneStage replaces the map in the release; keep it, hidden, for errors.
      controller.storyMap?.hide();
      const window = await openStoryScene({
        library: story.library, root: controller.host.root, chapter, pages, emotions,
        onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
        onDone: () => {
          closeStoryWindow(controller);
          void startStoryRace(controller, chapter, step, mission, started);
        },
      });
      if (stale(controller, started)) {
        window.dispose();
        controller.storyMap?.show();
        return;
      }
      controller.storyWindow = window;
    } else {
      void startStoryRace(controller, chapter, step, mission, started);
    }
  } catch (error) {
    report(controller, error);
  } finally {
    controller.storyBusy = false;
  }
}

/** Decode the rival's .ksv into ghost sources, dressed as the release rival. */
export function storyGhostSources(bytes: Uint8Array, track: string, mission: StoryMission,
  catalog: StoryCatalog): { sources: StoryGhostSource[]; timeMs: number } {
  const ceilings = track.toLowerCase() === "transformer_r02"
    ? [...KSV_Z_CEILINGS].reverse() : KSV_Z_CEILINGS;
  let recording: ReturnType<typeof decodeKsvFile> | undefined;
  let failure: unknown;
  for (const ceiling of ceilings) {
    try {
      recording = decodeKsvFile(bytes, ceiling, ksvCompression);
      break;
    } catch (error) {
      failure = error;
    }
  }
  if (!recording) throw failure instanceof Error ? failure : new Error(tr("对手录像无法读取。"));
  const raw = recording as unknown as {
    bestTimeMs?: number;
    players: Array<{ equipment: Record<string, unknown>; playerName?: string }>;
    records: unknown[];
  };
  // A few older races (chapter4, step 2) list a reserve actor without a
  // recorded kart. Only start riders with real playback data.
  if (mission.knockout && (!raw.records.length || raw.records.length > mission.knockout.rivals.length ||
    raw.players.length !== raw.records.length)) throw new Error(tr("对手录像无法读取。"));
  const sources = raw.players.slice(0, raw.records.length).map((player, index) => {
    const rival = mission.knockout?.rivals[index] ?? (index === 0 ? mission.rival : undefined);
    const equipment = ghostEquipmentFromKsv(player.equipment as never,
      rival?.name || player.playerName || "") as unknown as StoryGhostSource["equipment"];
    if (rival?.kartId !== undefined && catalog.karts.some(entry => entry.itemId === rival.kartId))
      equipment.kart = rival.kartId;
    if (rival?.characterId !== undefined && catalog.characters.some(entry => entry.itemId === rival.characterId))
      equipment.character = rival.characterId;
    if (rival?.paint !== undefined) equipment.kartPaint = rival.paint;
    if (rival?.dye !== undefined) equipment.characterColor = rival.dye;
    // Keep the recorded grid positions. The player takes the first free slot.
    if (!Number.isInteger(equipment.startSlot)) equipment.startSlot = index;
    const offset = mission.chase?.startOffsetMs ?? mission.knockout?.startOffsetMs;
    // Some story files put a world-origin placeholder before the actual
    // grid pose at the same timestamp. Visiting it can cross a route gate
    // backwards (world_R04), putting the pursuer first before it moves.
    const record = recording.records[index]!;
    const [first, grid] = record.stamps;
    if (mission.chase && first?.time === 0 && grid?.time === 0 &&
      first.x === 0 && first.y === 0 && first.z === -29500) record.stamps.shift();
    return { equipment, record, timeBase: "countdown",
      ...(offset ? { timeOffsetMs: offset } : {}) };
  });
  return { sources, timeMs: raw.bestTimeMs ?? 0 };
}

/** Clear rule of a finished race. */
export function storyStepResult(mission: StoryMission, outcome: StoryRaceOutcome,
  rivalTimeMs: number): { cleared: boolean; message: string } {
  if (outcome.cleared === true && mission.chase) return { cleared: true, message: tr("任务成功！") };
  if (outcome.cleared === false || !outcome.finished)
    return { cleared: false, message: tr("任务失败：没有完成比赛") };
  if (mission.chase && (mission.kind === "Tracing" || mission.kind === "Escape") &&
    !chaseFinishCleared({ ...mission.chase, kind: mission.kind, rivalTimeMs }, outcome.elapsedMs))
    return { cleared: false, message: tr("任务失败：没有赢过{rival}", { rival: mission.rival?.name ?? tr("对手") }) };
  const raceClock = outcome.elapsedMs + (mission.knockout?.startOffsetMs ?? 0);
  if ((mission.kind === "Shadow" || mission.knockout?.type === "rank") &&
    rivalTimeMs > 0 && raceClock >= rivalTimeMs)
    return { cleared: false, message: tr("任务失败：没有赢过{rival}", { rival: mission.rival?.name ?? tr("对手") }) };
  if (mission.course ? !storyCourseCleared(mission.course, outcome.elapsedMs, mission.timeLimitMs)
    : mission.timeLimitMs > 0 && outcome.elapsedMs > mission.timeLimitMs)
    return { cleared: false, message: tr("任务失败：没有在规定时间内完成") };
  return { cleared: true, message: tr("任务成功！") };
}

async function startStoryRace(controller: ReadyStoryController, chapter: StoryChapter,
  step: StoryStep, mission: StoryMission, started: number): Promise<void> {
  const story = resources(controller);
  if (!story || stale(controller, started)) return;
  if (step.mode === "multi") {
    closeStory(controller);
    try {
      const opening = controller.openMultiplayer("speedIndiCombine", "ordinary");
      closeReadyHomeWhenCovered(controller);
      await opening;
    } catch (error) {
      if (!stale(controller, started)) report(controller, error);
    }
    return;
  }
  if (!playableStoryMission(mission)) return;
  try {
    const library = story.library as StoryReadyLibrary;
    const host = controller.host;
    const previous = host.getSelection();
    if (!previous) throw new Error(tr("请先在计时赛选好车辆和人物。"));
    const previousOptions = host.getReadyOptions();
    const [catalog, tracks] = await Promise.all([library.timeAttackGarageCatalog(),
      library.timeAttackTrackCatalog()]);
    const track = findTrackChoice(tracks, mission.track);
    if (!track) throw new Error(tr("赛道 {track} 不在本地资源中", { track: mission.track }));
    const { kart, character } = fixedEquipment(catalog, mission);
    let ghosts: StoryGhostSource[] = [];
    let rivalTimeMs = 0;
    if (mission.rival) {
      const decoded = storyGhostSources(
        await story.loadGhost(chapter.name, step, mission.rival.ksv), track.id, mission, catalog);
      // The rival is a story character racing the player, not a see-through Ghost.
      ghosts = decoded.sources.map(source => ({ ...source, solid: true }));
      rivalTimeMs = decoded.timeMs;
    }
    const chase: ChaseRule | undefined = mission.chase && (mission.kind === "Tracing" || mission.kind === "Escape")
      ? { ...mission.chase, kind: mission.kind, rivalTimeMs } : undefined;
    const knockout = mission.knockout && new KnockoutRace(mission.knockout, mission.laps);
    const ai = mission.ai && await createStoryAiRace(library, mission.ai, track.id, mission.laps);
    if (ai) ghosts = ai.racers.map(r => r.ghost);
    const cleared = (outcome: StoryRaceOutcome): boolean =>
      !knockout?.failed && (!ai || (outcome.finished && ai.won(outcome.elapsedMs))) &&
      storyStepResult(mission, outcome, rivalTimeMs).cleared;
    if (stale(controller, started)) return;
    const account = activeBrowserSession();
    const run = account && await beginStory(account,chapter.id,step.id,track.id);
    if (stale(controller, started) || account!==activeBrowserSession()) return;
    let settlement: Promise<{notice?:string;failed?:boolean}> | undefined;
    const settle = (elapsedMs:number,laps:number) => {
      if (settlement || !account || !run) return;
      settlement=finishStory(account,{key:run.key,track:run.track,laps,elapsedMs:Math.round(elapsedMs)})
        .then(result=>({notice:result.first&&result.reward?"首次通关奖励  "+result.reward:undefined}),
          e=>({notice:storyError(e),failed:true}));
    };
    const restore = (): void => {
      host.setSelection(previous);
      host.setReadyOptions(previousOptions);
      // Ready is rebuilt next; have the 单人游戏 page cover it straight away.
      controller.homeRequested = true;
      controller.homePage = "single";
    };
    const selection: ReadySelection = {
      ...previous,
      mapPath: track.path, trackId: track.id,
      ...(kart ? { vehiclePath: kart.path, vehicleItemId: kart.itemId,
        vehicleSystemKey: kart.systemKey } : {}),
      ...(character ? { characterPath: character.path, characterItemId: character.itemId } : {}),
      story: {
        ghosts, laps: mission.laps, restore, chase, knockout, course: mission.course,
        timeLimitMs: mission.timeLimitMs,
        ...(ai ? { license: ai.spec } : {}),
        judge: (elapsedMs: number) => cleared({ finished: true, elapsedMs }),
        onClear: settle,
        onReturn: (outcome: StoryRaceOutcome) => {
          const success = cleared(outcome);
          if (success && !account)
            saveStoryProgress(clearStoryStep(loadStoryProgress(), chapter.name, step.id));
          if (success && !settlement) settle(outcome.elapsedMs, mission.chase && outcome.cleared ? 0 : mission.laps);
          void (async () => {
            const result = await settlement;
            if (account !== activeBrowserSession()) return;
            if (result?.notice && step.extraScene && !result.failed) {
              const { showGameToast } = await import("../ui/game-popups");
              showGameToast(result.notice);
            }
            await returnToStory(controller, chapter.name, result?.failed || !step.extraScene ? result?.notice : undefined,
              success && !result?.failed ? step.extraScene : undefined);
          })().catch(error=>report(controller,error));
        },
      },
    };
    // The step's own BaseParam gameSpeed (国服 0 S1, 1 S2, 2 S3, 7 标准).
    const options: ReadyOptions = { ...previousOptions, speed: mission.speed,
      settingSpeed: mission.speed, version: "国服", booster: 0, showGhost: true };
    closeStory(controller);
    await controller.startRaceFromReady(selection, options);
    // A start that never reached the race leaves the player's choices alone
    // and goes back to the map.
    if (!controller.disposed && host.shell.current === "Ready") {
      host.setSelection(previous);
      host.setReadyOptions(previousOptions);
      if (controller.activeHome)
        await openStoryChapter(controller, chapter.name, { notice: tr("比赛未能开始，请重试。") });
    }
  } catch (error) {
    report(controller, error);
  }
}

/** After the race: the 单人游戏 page on 故事模式, then the chapter map. */
async function returnToStory(controller: ReadyStoryController, chapter: string,
  notice: string | undefined, ending?: string): Promise<void> {
  // restore() already asked for home while Ready was rebuilt.
  await openReadyHome(controller, "single");
  // Home may still be opening from the Ready rebuild.
  for (let frame = 0; !controller.activeHome && controller.homeOpening && frame < 120; frame++)
    await new Promise(resolve => requestAnimationFrame(resolve));
  controller.activeHome?.setPage("single");
  controller.activeHome?.selectCategory("cat_scenario");
  await openStoryChapter(controller, chapter, { notice });
  if (ending) await playStoryEnding(controller, chapter, ending);
}

/** extraScene: the epilogue after a chapter's final step, over the map. */
async function playStoryEnding(controller: ReadyStoryController, name: string,
  scene: string): Promise<void> {
  const story = resources(controller);
  if (!story || !controller.storyMap) return;
  const started = generation(controller);
  try {
    const [chapter, commands, emotions] = await Promise.all([chapterOf(story, name),
      story.loadScene(name, scene), story.loadEmotions().catch(() => new Map())]);
    const pages = storyScenePages(commands);
    if (!pages.length || stale(controller, started)) return;
    controller.storyMap?.hide();
    const window = await openStoryScene({
      library: story.library, root: controller.host.root, chapter, pages, emotions,
      onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
      onDone: () => {
        closeStoryWindow(controller);
        controller.storyMap?.show();
      },
    });
    if (stale(controller, started)) {
      window.dispose();
      return;
    }
    controller.storyWindow = window;
  } catch (error) {
    controller.storyMap?.show();
    report(controller, error);
  }
}
