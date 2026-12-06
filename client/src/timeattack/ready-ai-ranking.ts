import { activeBrowserSession } from "../account/account-runtime";
import type { AccountSession } from "../account/account-session";
import { newRequestId } from "../account/rewards";
import { _7, ny } from "../generated/ui.js";
import { trackDisplayTitle } from "../resources/track-names";
import { translateItemName } from "../i18n/item-names";
import { AIKartPicker } from "../ui/ai-kart-picker";
import { AI_RUN_RULES, aiKartAllowed, aiRunLaps, beatsAIRun, type AIKart } from "./ai-run-selection";
import { AIKeyOverlay } from "../ui/ai-key-overlay";
import { AIRankingWindow, aiTime } from "../ui/ai-ranking-window";
import { AIRunChoiceDialog, type AIRunChoice } from "../ui/ai-run-choice";
import { RankingReadyWindow, type RankingSettings } from "../ui/ranking-ready-window";
import { openMessengerMessage } from "../ui/messenger-dialogs";
import type { BmlLibrary } from "../ui/bml-kit";
import { defaultLocalProfile } from "../ui/local-profile";
import { openReadyHome, type ReadyHomeController } from "./ready-home";
import type { ReadyTrack, TrackChoice } from "./ready-flow";
import { AIFrameClock, MAX_AI_FILE_BYTES, parseAIInput, type AIInputRecording } from "./ai-input-file";
import type { AIRaceRequest } from "./ai-race";
import { AI_RUN_DUPLICATE, AIRunError, deleteAIRun, downloadAIFile, listAIRuns, saveAIResult, uploadAIInput, type AISelection, type AIRunResult, type AIRunRow } from "./ai-runs-api";
import { forgetAIResult, pendingAIResults, retainAIResult, type PendingAIResult } from "./ai-result-cache";
import { startAIVersus } from "./ai-versus";
import { downloadReplayFile } from "./replay-file";
import type { RankingRow } from "./timeattack-api";

interface Prepared { file: File; input: AIInputRecording; track: ReadyTrack; kart: AIKart; requestId: string }
interface State {
  track: ReadyTrack; kart: AIKart; laps: number; settings: RankingSettings;
  window?: RankingReadyWindow; records?: AIRankingWindow; prepared?: Prepared;
  preview?: { dispose(): void }; choice?: { dispose(): void }; opening?: Promise<void>;
  busy: boolean; generation: number; message: string; owner: string; saving: Map<string, Promise<void>>;
  /** The 对战 result box over the window; closing the window closes it. */
  popup?: AbortController;
  rows: Map<RankingRow, AIRunRow>;
}
const states = new WeakMap<ReadyHomeController, State>();
const openings = new WeakMap<ReadyHomeController, Promise<void>>();
function owner(session: AccountSession): string {
  return `${session.backendOrigin}\n${session.summary()?.account.username ?? ""}`;
}
function sessionFor(state: State): AccountSession {
  const session = activeBrowserSession();
  if (!session || owner(session) !== state.owner) throw new Error("登录账号已变化，请重新打开 AI 榜。");
  return session;
}
function config(state: State): AISelection {
  return { trackId: state.track.id, kartId: state.kart.itemId, laps: state.laps,
    speed: state.settings.speed, booster: state.settings.booster };
}
function notice(state: State, message: string): void {
  state.message = message; state.window?.updateAI({ message }); state.records?.notice(message);
}
async function identify(controller: ReadyHomeController, bytes: Uint8Array, selected: AISelection) {
  const input = { ...parseAIInput(bytes), ...selected }, library = controller.host.getLibrary();
  if (!library) throw new Error("游戏资源库尚未准备好。");
  const [tracks, garage] = await Promise.all([library.timeAttackTrackCatalog(), library.timeAttackGarageCatalog()]);
  const track = tracks.find(track => track.id.toLowerCase() === input.trackId.toLowerCase());
  const kart = (garage.karts as AIKart[]).find(kart => kart.itemId === input.kartId && aiKartAllowed(kart));
  if (!track || !kart) throw new Error("当前游戏无法使用所选赛道或原厂车辆。");
  return { input, track, kart };
}
function chooseFile(root: HTMLElement): Promise<File | undefined> {
  return new Promise(resolve => {
    const input = document.createElement("input"); input.type = "file"; input.accept = ".json,application/json"; input.hidden = true;
    const done = (file?: File) => { input.remove(); resolve(file); };
    input.onchange = () => done(input.files?.[0]); input.oncancel = () => done();
    root.append(input); input.click();
  });
}
async function refreshPending(state: State): Promise<void> {
  const count = (await pendingAIResults(state.owner)).length;
  state.window?.updateAI({ pending: count }); state.records?.setPending(count);
}
async function loadRanking(state: State): Promise<void> {
  const window = state.window; if (!window) return;
  const generation = ++state.generation;
  const filter = { trackId: state.track.id, laps: state.laps, speed: state.settings.speed, booster: state.settings.booster, status: "finished" as const, page: 1 };
  window.setLoading();
  try {
    const [all, mine] = await Promise.all([listAIRuns(sessionFor(state), filter), listAIRuns(sessionFor(state), { ...filter, mine: true })]);
    if (state.window !== window || generation !== state.generation) return;
    state.rows.clear();
    const rows = all.rows.map(run => {
      const row: RankingRow = { rank: run.rank, accountId: run.accountId, nickname: run.nickname, kartName: run.kartName,
        bestMs: run.elapsedMs, updatedAt: run.createdAt, hasReplay: run.hasReplay, self: run.self };
      state.rows.set(row, run); return row;
    });
    const best = mine.rows[0];
    window.setRanking({ ...filter, rows, fee: 0, myRank: best?.rank ?? 0,
      ...(best ? { ranked: { bestMs: best.elapsedMs, kart: { itemId: best.kartId, name: best.kartName },
        crashCount: 0, boosterCount: 0, updatedAt: best.createdAt } } : {}) });
  } catch (error) {
    if (state.window === window && generation === state.generation) window.setRanking(undefined, String(error instanceof Error ? error.message : error));
  }
}
async function publish(state: State, entry: PendingAIResult): Promise<void> {
  const existing = state.saving.get(entry.key); if (existing) return existing;
  const promise = (async () => {
    await saveAIResult(sessionFor(state), entry.id, entry.result, entry.replay);
    await forgetAIResult(entry.key);
    await Promise.all([loadRanking(state), state.records?.reload()]);
    notice(state, entry.result.status === "finished" ? `跑图完成：${aiTime(entry.result.elapsedMs)}，已保存到 AI 榜。`
      : entry.result.status === "unfinished" ? "指法已执行完，本次未完赛；过程录像已保存到我的上传。" : "已取消本次跑图。");
  })().finally(() => { state.saving.delete(entry.key); void refreshPending(state); });
  state.saving.set(entry.key, promise); return promise;
}
async function execute(state: State, action: () => Promise<void>): Promise<void> {
  if (state.busy || state.choice || state.records) return;
  state.busy = true; state.window?.updateAI({ busy: true });
  try { await action(); }
  catch (error) { notice(state, error instanceof Error ? error.message : String(error)); }
  finally { state.busy = false; state.window?.updateAI({ busy: false }); }
}
function close(controller: ReadyHomeController, state: State): void {
  state.popup?.abort(); state.popup = undefined;
  state.choice?.dispose(); state.choice = undefined;
  state.records?.dispose(); state.records = undefined;
  state.preview?.dispose(); state.preview = undefined;
  const window = state.window; state.window = undefined; state.generation++;
  if (controller.aiRankingWindow === window) controller.aiRankingWindow = undefined;
  window?.dispose();
}
/** 查看跑法: the race advances this clock once per frame, and the key display follows it. */
class ViewClock extends AIFrameClock {
  constructor(private readonly onFrame: () => void) { super(); }
  override advance(...frame: Parameters<AIFrameClock["advance"]>): void { super.advance(...frame); this.onFrame(); }
}
/** `view`: 查看跑法. The run's 指法 drives the race with its keys on screen; nothing is saved or uploaded. */
async function start(controller: ReadyHomeController, state: State, prepared: Pick<Prepared, "input" | "track" | "kart">, id: number,
  view?: AIRunRow): Promise<void> {
  sessionFor(state);
  const host = controller.host, previous = host.getSelection(), previousOptions = host.getReadyOptions();
  if (!previous || controller.disposed) throw new Error("请先完成游戏角色设置。");
  const { input, track, kart } = prepared;
  if (!aiKartAllowed(kart)) throw new Error("不能选择纸箱车，请重新选择原厂车辆。");
  let keys: AIKeyOverlay | undefined;
  const ai: AIRaceRequest = {
    id, input, cursor: 0, clock: view ? new ViewClock(() => keys?.update()) : new AIFrameClock(),
    restore() {
      keys?.dispose(); keys = undefined;
      host.setSelection(previous); host.setReadyOptions(previousOptions);
      controller.homeRequested = true; controller.homePage = "single";
      ai.removeVisibilityListener?.();
    },
    onReturn() {
      if (view) notice(state, viewed(view, ai.result));
      else if (ai.error) notice(state, ai.error);
      void openReadyHome(controller, "single").then(() => openReadyAIRanking(controller));
    },
    onResult(result, replay) {
      if (view) return;
      const entry: PendingAIResult = { key: `${state.owner}\n${id}`, owner: state.owner, id, result, replay };
      notice(state, "正在保存跑图结果…");
      void (async () => {
        try { await retainAIResult(entry); } catch { notice(state, "本地持久保存不可用，请保留此页面直到上传完成。"); }
        try { await publish(state, entry); }
        catch (error) {
          notice(state, `结果尚未上传：${error instanceof Error ? error.message : String(error)} 可重试保存或下载录像。`);
          await refreshPending(state);
        }
      })();
    },
  };
  // Watching leaves the player's own track, kart and chosen file as they are.
  if (!view) {
    state.track = track; state.kart = kart; state.laps = input.laps;
    state.settings = { speed: input.speed, booster: input.booster, showGhost: false }; state.prepared = undefined;
  }
  close(controller, state);
  try {
    await controller.startRaceFromReady({ ...previous, story: undefined, ranked: undefined, aiRace: ai,
      mapPath: track.path, trackId: track.id, vehiclePath: kart.path, vehicleItemId: kart.itemId, vehicleSystemKey: kart.systemKey },
    { ...previousOptions, speed: input.speed === 4 ? 4 : 7, settingSpeed: input.speed, version: "国服", booster: input.booster, showGhost: false });
    if (host.shell.current === "Ready") throw new Error(view ? "跑法未能开始播放，请重试。" : "跑图未能开始，文件已保留，可在我的上传中重试。");
    if (view && !ai.result) keys = AIKeyOverlay.open(host.root, ai, `AI 指法 · ${view.nickname}`);
  } catch (error) {
    ai.restore(); notice(state, error instanceof Error ? error.message : String(error));
    await openReadyAIRanking(controller); throw error;
  }
}
async function chooseTrack(controller: ReadyHomeController, state: State, selected: string): Promise<ReadyTrack | undefined> {
  const library = controller.host.getLibrary(); if (!library) return;
  const tracks = await library.timeAttackTrackCatalog();
  const window = state.window;
  return new Promise((resolve, reject) => {
    let view: { dispose(): void } | undefined;
    const done = (track?: ReadyTrack) => {
      view?.dispose(); state.choice = undefined;
      if (window) window.selectionDialog = undefined;
      if (state.records) state.records.selectionDialog = undefined;
      resolve(track);
    };
    void (_7 as unknown as { load(options: Record<string, unknown>): Promise<{ show(): void; dispose(): void }> }).load({
      library, root: controller.host.root, tracks, selectedTrackId: selected,
      randomGroups: [], randomTrackNames: new Map(), favoriteTrackIds: new Set(), getFavoriteCount: () => 0,
      onFavoriteChange: () => {}, onCancel: () => done(), onInteraction: () => controller.host.getAudioContext()?.resume(),
      onError: (error: unknown) => { done(); notice(state, String(error)); }, onNotice: () => {},
      onConfirm: (choice: TrackChoice) => done(choice.kind === "track" ? choice.track : undefined),
    }).then(next => {
      view = next;
      if (!window || window.closed) { done(); return; }
      state.choice = { dispose: () => done() }; window.selectionDialog = next;
      if (state.records) state.records.selectionDialog = next;
      next.show();
    }).catch(reject);
  });
}
async function chooseKart(controller: ReadyHomeController, state: State): Promise<AIKart | undefined> {
  const library = controller.host.getLibrary(); if (!library) return;
  const selection = controller.host.getSelection(); if (!selection?.characterItemId) return;
  const [garage, environment] = await Promise.all([library.timeAttackGarageCatalog(), controller.acquireReadyToonEnvironment(library)]);
  const window = state.window; if (!environment || !window || window.closed) return;
  return new Promise((resolve, reject) => {
    void AIKartPicker.open({ library, root: controller.host.root, catalog: garage as never, environment,
      stageBinding: controller.host.toonStageBinding, selectedKartItemId: state.kart.itemId,
      selectedCharacterItemId: selection.characterItemId!,
      onHover: () => controller.host.getInterfaceAudio()?.playHover(),
      onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
      onInteraction: () => { void controller.host.getAudioContext()?.resume(); },
    }, kart => {
      state.choice = undefined; if (window) window.selectionDialog = undefined; resolve(kart);
    }).then(picker => {
      if (!window || window.closed) picker.dispose();
      else { state.choice = picker; window.selectionDialog = picker; }
    }).catch(reject);
  });
}
async function trackLaps(controller: ReadyHomeController, trackId: string): Promise<number> {
  const library = controller.host.getLibrary() as unknown as { trackMetadata(id: string): Promise<{ laps?: number } | undefined> };
  return aiRunLaps((await library.trackMetadata(trackId))?.laps);
}
/** 标准速度 and 个人赛, whatever the player's own time attack is set to. */
function ruleSettings(): RankingSettings {
  return { speed: AI_RUN_RULES.speed, booster: AI_RUN_RULES.booster, showGhost: false };
}
async function loadPreview(controller: ReadyHomeController, state: State): Promise<void> {
  const window = state.window, kart = state.kart, library = controller.host.getLibrary(), selection = controller.host.getSelection();
  if (!window || !library || !selection) return;
  state.preview?.dispose(); state.preview = undefined; window.setPreview(undefined);
  try {
    const [environment, catalog] = await Promise.all([controller.acquireReadyToonEnvironment(library), library.timeAttackGarageCatalog()]);
    const character = catalog.characters.find(entry => entry.itemId === selection.characterItemId && entry.path === selection.characterPath);
    if (!environment || !character || state.window !== window || state.kart !== kart) return;
    const profile = defaultLocalProfile();
    profile.equipment.itemIds[1] = character.itemId; profile.equipment.itemIds[3] = kart.itemId;
    const preview = await (ny as unknown as { load(...args: unknown[]): Promise<{ dispose(): void; render(context: CanvasRenderingContext2D, rect: unknown, time: number): void }> })
      .load(library, kart, character, environment, controller.host.toonStageBinding, profile);
    if (state.window !== window || state.kart !== kart) { preview.dispose(); return; }
    state.preview = preview; window.setPreview(preview);
  } catch (error) { controller.host.hud.showDebugText(`AI 原厂车辆预览：${String(error)}`, "error"); }
}
function selectionOf(row: AIRunRow): AISelection {
  return { trackId: row.trackId, kartId: row.kartId, laps: row.laps, speed: row.speed, booster: row.booster };
}
/** What to tell the player back on the AI 榜 after 查看跑法. */
function viewed(row: AIRunRow, result: AIRunResult | undefined): string {
  if (!result || result.status === "cancelled") return "";
  if (result.status !== "finished") return `${row.nickname} 的指法已执行完，这次重跑没有完赛。`;
  return row.status === "finished" && row.elapsedMs !== result.elapsedMs
    ? `${row.nickname} 的跑法播放完毕：这次重跑 ${aiTime(result.elapsedMs)}，榜上成绩 ${aiTime(row.elapsedMs)}。`
    : `${row.nickname} 的跑法播放完毕：${aiTime(result.elapsedMs)}。`;
}
/** 查看跑法: the uploaded 指法 drives the run's own track and stock kart in the ordinary race. */
async function viewRun(controller: ReadyHomeController, state: State, row: AIRunRow): Promise<void> {
  const bytes = await downloadAIFile(sessionFor(state), row.id, "source");
  await start(controller, state, await identify(controller, bytes, selectionOf(row)), row.id, row);
}
/** Who won 与 AI 对战, with both times: the verdict, the two times, the gap. */
function versusResult(row: AIRunRow, outcome: { finished: boolean; elapsedMs: number }): string[] {
  const ai = `${row.nickname} 的 AI ${aiTime(row.elapsedMs)}`;
  if (!outcome.finished) return ["没有完成比赛。", `${ai}。`];
  const won = beatsAIRun(outcome.elapsedMs, row.elapsedMs);
  const gap = (Math.abs(outcome.elapsedMs - row.elapsedMs) / 1000).toFixed(3);
  return [won ? "你赢了！" : "AI 赢了。", `你 ${aiTime(outcome.elapsedMs)}，${ai}。`,
    outcome.elapsedMs === row.elapsedMs ? "用时相同。" : `${won ? "快" : "慢"} ${gap} 秒。`];
}
/** 与 AI 对战: the run's recording is the Ghost of the player's own race (ai-versus.ts). */
async function versusRun(controller: ReadyHomeController, state: State, row: AIRunRow): Promise<void> {
  const library = controller.host.getLibrary(); if (!library) return;
  if (row.status !== "finished" || !row.hasReplay) throw new Error("这份指法没有完赛录像，不能对战。");
  const bytes = await downloadAIFile(sessionFor(state), row.id, "replay");
  const track = (await library.timeAttackTrackCatalog()).find(track => track.id.toLowerCase() === row.trackId.toLowerCase());
  if (!track) throw new Error("缺少录像对应赛道。");
  close(controller, state);
  try {
    await startAIVersus(controller, { ksv: bytes, trackId: track.id, trackPath: track.path, riderName: row.nickname,
      laps: row.laps, speed: row.speed, booster: row.booster,
      onReturn: outcome => {
        const result = versusResult(row, outcome);
        notice(state, result.join(""));
        void openReadyHome(controller, "single").then(() => openReadyAIRanking(controller)).then(() => {
          // A finished race is answered in a box, as a 排位计时赛 run is.
          if (!outcome.finished || !state.window || state.window.closed) return;
          const popup = new AbortController(); state.popup?.abort(); state.popup = popup;
          // "|" breaks the box's lines.
          void openMessengerMessage(library as never, controller.host.root, "与 AI 对战", result.join("|"), {}, popup.signal)
            .catch(() => {}).finally(() => { if (state.popup === popup) state.popup = undefined; });
        });
      } });
  } catch (error) { await openReadyAIRanking(controller); throw error; }
}
/** A click on a ranking row: 查看跑法 or 与 AI 对战. */
function chooseRunAction(controller: ReadyHomeController, state: State, row: AIRunRow): Promise<AIRunChoice | undefined> {
  const library = controller.host.getLibrary(), window = state.window;
  if (!library || !window || window.closed) return Promise.resolve(undefined);
  return new Promise((resolve, reject) => {
    let dialog: AIRunChoiceDialog | undefined, settled = false;
    const settle = (choice?: AIRunChoice) => {
      if (settled) return;
      settled = true; state.choice = undefined; window.selectionDialog = undefined; resolve(choice);
    };
    // Taken at once, so a second click while the dialog loads opens nothing.
    const owner = { dispose: () => { settle(); dialog?.dispose(); } };
    state.choice = owner; window.selectionDialog = owner;
    void AIRunChoiceDialog.open({ library: library as unknown as BmlLibrary, root: controller.host.root,
      summary: `第 ${row.rank} 名 · ${row.nickname} · ${translateItemName(row.kartName)} · ${aiTime(row.elapsedMs)}`,
      versus: row.status === "finished" && row.hasReplay, onChoose: settle,
    }).then(opened => {
      dialog = opened;
      if (settled || window.closed) opened.dispose();
    }).catch(error => {
      if (settled) return;
      settled = true; state.choice = undefined; window.selectionDialog = undefined; reject(error);
    });
  });
}
async function recordAction(controller: ReadyHomeController, state: State, action: "view" | "versus" | "source" | "replay" | "run" | "delete", row: AIRunRow): Promise<void> {
  const library = controller.host.getLibrary(); if (!library) return;
  if (action === "delete") {
    const yes = await openMessengerMessage(library as never, controller.host.root, "AI 榜", `删除“${row.filename}”及其录像？`, { yes: "删除", no: "取消" });
    if (!yes) return;
    await deleteAIRun(sessionFor(state), row.id); await forgetAIResult(`${state.owner}\n${row.id}`);
    await Promise.all([state.records?.reload(), loadRanking(state), refreshPending(state)]); return;
  }
  if (action === "view") { await viewRun(controller, state, row); return; }
  if (action === "versus") { await versusRun(controller, state, row); return; }
  const bytes = await downloadAIFile(sessionFor(state), row.id, action === "replay" ? "replay" : "source");
  if (action === "source" || action === "replay") { downloadReplayFile(bytes, action === "source" ? row.filename : `AI-${row.id}-${row.status}.ksv`); return; }
  if ((await pendingAIResults(state.owner)).some(entry => entry.id === row.id)) throw new Error("这份指法已有待保存结果，请先重试保存。");
  await start(controller, state, await identify(controller, bytes, selectionOf(row)), row.id);
}
async function retry(state: State): Promise<void> { for (const entry of await pendingAIResults(state.owner)) await publish(state, entry); }
async function downloadPending(state: State): Promise<void> {
  for (const entry of await pendingAIResults(state.owner)) if (entry.replay) downloadReplayFile(entry.replay, `AI-${entry.id}-${entry.result.status}.ksv`);
}
/** The dialog stays outside `execute`, which treats an open dialog as busy; the chosen action runs inside it. */
async function openRun(controller: ReadyHomeController, state: State, row: AIRunRow): Promise<void> {
  if (state.busy || state.choice || state.records) return;
  try {
    const choice = await chooseRunAction(controller, state, row);
    if (choice) await execute(state, () => recordAction(controller, state, choice, row));
  } catch (error) { notice(state, error instanceof Error ? error.message : String(error)); }
}
async function openRecords(controller: ReadyHomeController, state: State, mine: boolean): Promise<void> {
  const library = controller.host.getLibrary(), parent = state.window; if (!library || !parent) return;
  const filter = mine ? { mine: true, page: 1 } : { trackId: state.track.id, laps: state.laps,
    speed: state.settings.speed, booster: state.settings.booster, mine: false, page: 1 };
  const window = await AIRankingWindow.open({ library: library as unknown as BmlLibrary, root: controller.host.root,
    filter, trackTitle: trackDisplayTitle(state.track.id), load: filter => listAIRuns(sessionFor(state), filter),
    onClose: () => { state.choice?.dispose(); state.choice = undefined; state.records = undefined; parent.selectionDialog = undefined; },
    onTrack: async () => {
      const track = await chooseTrack(controller, state, window.options.filter.trackId ?? state.track.id); if (!track) return;
      window.options.filter.trackId = track.id; window.options.filter.page = 1; window.options.trackTitle = trackDisplayTitle(track.id);
      // The list of one track is the list of its own lap count (我的上传 lists every upload and has no such filter).
      if (!mine) window.options.filter.laps = await trackLaps(controller, track.id);
      await window.reload();
    },
    onAction: (action, row) => recordAction(controller, state, action, row),
    onRetrySave: () => retry(state), onDownloadPending: () => downloadPending(state),
  });
  if (parent.closed || window.closed) { window.dispose(); return; }
  state.records = window;
  // Keep ownership explicit so closing Ready also disposes all nested dialogs.
  parent.selectionDialog = window;
  await refreshPending(state);
}
export function openReadyAIRanking(controller: ReadyHomeController): Promise<void> {
  const existing = openings.get(controller); if (existing) return existing;
  const promise = buildReadyAIRanking(controller).finally(() => { openings.delete(controller); });
  openings.set(controller, promise); return promise;
}
async function buildReadyAIRanking(controller: ReadyHomeController): Promise<void> {
  const session = activeBrowserSession(), library = controller.host.getLibrary();
  if (!session || !library || controller.disposed) return;
  let state = states.get(controller);
  if (state?.owner === owner(session) && (state.window || state.opening)) return state.opening;
  if (!state || state.owner !== owner(session)) {
    if (state) close(controller, state);
    const [tracks, garage] = await Promise.all([library.timeAttackTrackCatalog(), library.timeAttackGarageCatalog()]);
    const selection = controller.host.getSelection();
    const track = tracks.find(track => track.id === selection?.trackId) ?? tracks[0];
    const karts = (garage.karts as AIKart[]).filter(aiKartAllowed);
    const kart = karts.find(kart => kart.itemId === selection?.vehicleItemId) ?? karts.find(kart => kart.itemId === 1587) ?? karts[0];
    if (!track || !kart) return;
    state = { track, kart, laps: await trackLaps(controller, track.id), settings: ruleSettings(),
      owner: owner(session), saving: new Map(), rows: new Map(), busy: false, generation: 0, message: "" };
    states.set(controller, state);
  } else {
    // Back from a run: an earlier upload may have been driven with another speed, mode or lap count.
    state.settings = ruleSettings(); state.laps = await trackLaps(controller, state.track.id);
  }
  const s = state;
  s.opening = (async () => {
    const window = await RankingReadyWindow.open({ library: library as unknown as BmlLibrary, root: controller.host.root,
      trackId: s.track.id, trackTitle: trackDisplayTitle(s.track.id), trackPath: s.track.path, settings: s.settings, hasGhost: () => false,
      onClose: () => close(controller, s), onDispose: () => close(controller, s),
      // Speed and mode are not the player's to choose here (AI_RUN_RULES); the window offers no other.
      onSettings: () => { s.settings = ruleSettings(); },
      onTrack: () => { void execute(s, async () => {
        const track = await chooseTrack(controller, s, s.track.id); if (!track || window.closed) return;
        s.track = track; s.laps = await trackLaps(controller, track.id); s.prepared = undefined;
        close(controller, s); await openReadyAIRanking(controller);
      }); },
      onItems: () => { void execute(s, async () => {
        const kart = await chooseKart(controller, s); if (!kart || window.closed) return;
        s.kart = kart; s.prepared = undefined; window.updateAI({ kartTitle: translateItemName(kart.title) }); await loadPreview(controller, s);
      }); },
      onStart: () => { void execute(s, async () => {
        if (!s.prepared) {
          const file = await chooseFile(controller.host.root); if (!file || window.closed) return;
          if (file.size > MAX_AI_FILE_BYTES) throw new Error("指法 JSON 不能超过 8 MB。");
          s.prepared = { file, ...await identify(controller, new Uint8Array(await file.arrayBuffer()), config(s)), requestId: newRequestId() };
        }
        if (window.closed) return;
        const prepared = s.prepared;
        notice(s, "正在上传指法，上传完成后自动开始跑图…");
        const row = await uploadAIInput(sessionFor(s), prepared.file, prepared.file.name, prepared.requestId, config(s)).catch(error => {
          // A 指法 the AI 榜 already has is not sent again: the next 开始 asks for another file.
          if (error instanceof AIRunError && error.code === AI_RUN_DUPLICATE && s.prepared === prepared) s.prepared = undefined;
          throw error;
        });
        if (window.closed) return;
        await start(controller, s, prepared, row.id);
      }); },
      onReplay: row => { const run = s.rows.get(row); if (run) void openRun(controller, s, run); },
      ai: { kartTitle: translateItemName(s.kart.title), laps: s.laps, busy: s.busy, pending: 0, message: s.message,
        onRecords: mine => { void execute(s, () => openRecords(controller, s, mine)); },
        onRetrySave: () => { void execute(s, () => retry(s)); }, onDownloadPending: () => { void execute(s, () => downloadPending(s)); } },
      onHover: () => controller.host.getInterfaceAudio()?.playHover(), onActivate: () => controller.host.getInterfaceAudio()?.playClick(),
    });
    if (controller.disposed || !controller.activeHome || window.closed) { window.dispose(); return; }
    s.window = window; controller.aiRankingWindow = window;
    void Promise.all([refreshPending(s), loadRanking(s), loadPreview(controller, s)]);
  })().finally(() => { s.opening = undefined; });
  return s.opening;
}
