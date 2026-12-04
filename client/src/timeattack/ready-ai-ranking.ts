import { activeBrowserSession } from "../account/account-runtime";
import type { AccountSession } from "../account/account-session";
import { newRequestId } from "../account/rewards";
import { _7 } from "../generated/ui.js";
import { trackDisplayTitle } from "../resources/track-names";
import { translateItemName } from "../i18n/item-names";
import { AIKartPicker } from "../ui/ai-kart-picker";
import { aiKartAllowed, type AIKart } from "./ai-run-selection";
import { AIRankingWindow, aiTime } from "../ui/ai-ranking-window";
import { openMessengerMessage } from "../ui/messenger-dialogs";
import type { BmlLibrary } from "../ui/bml-kit";
import { openReadyHome, type ReadyHomeController } from "./ready-home";
import type { ReadyTrack, TrackChoice } from "./ready-flow";
import { AIFrameClock, MAX_AI_FILE_BYTES, parseAIInput, type AIInputRecording } from "./ai-input-file";
import type { AIRaceRequest } from "./ai-race";
import { deleteAIRun, downloadAIFile, listAIRuns, saveAIResult, uploadAIInput, type AIFilter, type AIRunRow } from "./ai-runs-api";
import { forgetAIResult, pendingAIResults, retainAIResult, type PendingAIResult } from "./ai-result-cache";
import { downloadReplayFile } from "./replay-file";
import { startReplaySession } from "./replay-session";

interface Prepared { file: File; input: AIInputRecording; track: ReadyTrack; kart: AIKart; requestId: string }
interface State { filter: AIFilter; trackTitle: string; window?: AIRankingWindow; prepared?: Prepared;
  choice?: { dispose(): void }; opening?: Promise<void>; message?: string; owner: string; saving: Map<string, Promise<void>> }
const states = new WeakMap<ReadyHomeController, State>();
function owner(session: AccountSession): string {
  return `${session.backendOrigin}\n${session.summary()?.account.username ?? ""}`;
}
function sessionFor(state: State): AccountSession {
  const session = activeBrowserSession();
  if (!session || owner(session) !== state.owner) throw new Error("登录账号已变化，请重新打开 AI 榜。");
  return session;
}
async function identify(controller: ReadyHomeController, bytes: Uint8Array, selected?: Pick<AIRunRow, "trackId" | "kartId">) {
  const input = { ...parseAIInput(bytes), ...selected }, library = controller.host.getLibrary();
  if (!library) throw new Error("游戏资源库尚未准备好。");
  const [tracks, garage] = await Promise.all([library.timeAttackTrackCatalog(), library.timeAttackGarageCatalog()]);
  const track = tracks.find(track => track.id.toLowerCase() === input.trackId.toLowerCase());
  const kart = (garage.karts as AIKart[]).find(kart => kart.itemId === input.kartId && !kart.systemKey);
  if (!track || !kart) throw new Error("当前游戏无法使用文件中的赛道或车型。");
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
  state.window?.setPending((await pendingAIResults(state.owner)).length);
}
async function publish(state: State, entry: PendingAIResult): Promise<void> {
  const existing = state.saving.get(entry.key); if (existing) return existing;
  const promise = (async () => {
    await saveAIResult(sessionFor(state), entry.id, entry.result, entry.replay);
    await forgetAIResult(entry.key);
    state.message = entry.result.status === "finished" ? `跑图完成：${aiTime(entry.result.elapsedMs)}，已保存到 AI 榜。`
      : entry.result.status === "unfinished" ? "指法已执行完，本次未完赛；过程录像已保存。" : "已取消本次跑图。";
    await state.window?.reload();
    state.window?.notice(state.message);
  })().finally(() => { state.saving.delete(entry.key); void refreshPending(state); });
  state.saving.set(entry.key, promise); return promise;
}
async function start(controller: ReadyHomeController, state: State, prepared: Pick<Prepared, "input" | "track" | "kart">, id: number): Promise<void> {
  sessionFor(state);
  const host = controller.host, previous = host.getSelection(), previousOptions = host.getReadyOptions();
  if (!previous || controller.disposed) throw new Error("请先完成游戏角色设置。");
  const { input, track, kart } = prepared;
  if (!aiKartAllowed(kart)) throw new Error("不能选择纸箱车，请重新选择原厂车辆。");
  const ai: AIRaceRequest = {
    id, input, cursor: 0, clock: new AIFrameClock(),
    restore() {
      host.setSelection(previous); host.setReadyOptions(previousOptions);
      controller.homeRequested = true; controller.homePage = "single";
      ai.removeVisibilityListener?.();
    },
    onReturn() {
      if (ai.error) state.message = ai.error;
      void openReadyHome(controller, "single").then(() => openReadyAIRanking(controller));
    },
    onResult(result, replay) {
      const entry: PendingAIResult = { key: `${state.owner}\n${id}`, owner: state.owner, id, result, replay };
      state.message = "正在保存跑图结果…";
      void (async () => {
        try { await retainAIResult(entry); } catch { state.message = "本地持久保存不可用，请保留此页面直到上传完成。"; }
        try { await publish(state, entry); }
        catch (error) {
          state.message = `结果尚未上传：${error instanceof Error ? error.message : String(error)} 可重试保存或下载录像。`;
          state.window?.notice(state.message); await refreshPending(state);
        }
      })();
    },
  };
  state.filter = { trackId: track.id, laps: input.laps, speed: input.speed, booster: input.booster, page: 1 };
  state.trackTitle = trackDisplayTitle(track.id); state.prepared = undefined;
  state.window?.dispose();
  try {
    await controller.startRaceFromReady({ ...previous, story: undefined, ranked: undefined, aiRace: ai,
      mapPath: track.path, trackId: track.id, vehiclePath: kart.path, vehicleItemId: kart.itemId, vehicleSystemKey: kart.systemKey },
    { ...previousOptions, speed: input.speed === 4 ? 4 : 7, settingSpeed: input.speed, version: "国服", booster: input.booster, showGhost: false });
    if (host.shell.current === "Ready") throw new Error("跑图未能开始，文件已保留，可在我的上传中重试。");
  } catch (error) {
    ai.restore(); state.message = error instanceof Error ? error.message : String(error);
    await openReadyAIRanking(controller); throw error;
  }
}

async function chooseTrack(controller: ReadyHomeController, state: State, selected?: string): Promise<ReadyTrack | undefined> {
  const library = controller.host.getLibrary(); if (!library) return;
  const tracks = await library.timeAttackTrackCatalog();
  return new Promise((resolve, reject) => {
    let view: { dispose(): void } | undefined;
    const close = (track?: ReadyTrack) => {
      view?.dispose(); state.choice = undefined;
      if (state.window) state.window.selectionDialog = undefined;
      resolve(track);
    };
    void (_7 as unknown as { load(options: Record<string, unknown>): Promise<{ show(): void; dispose(): void }> }).load({
      library, root: controller.host.root, tracks, selectedTrackId: selected ?? tracks[0]?.id,
      randomGroups: [], randomTrackNames: new Map(), favoriteTrackIds: new Set(), getFavoriteCount: () => 0,
      onFavoriteChange: () => {}, onCancel: () => close(), onInteraction: () => controller.host.getAudioContext()?.resume(),
      onError: reject, onNotice: () => {},
      onConfirm: (choice: TrackChoice) => close(choice.kind === "track" ? choice.track : undefined),
    }).then(next => {
      view = next;
      if (!state.window || state.window.closed) { close(); return; }
      state.choice = { dispose: () => close() }; state.window.selectionDialog = next; next.show();
    }).catch(reject);
  });
}
async function chooseKart(controller: ReadyHomeController, state: State, selected: number): Promise<AIKart | undefined> {
  const library = controller.host.getLibrary(); if (!library) return;
  const garage = await library.timeAttackGarageCatalog();
  return new Promise((resolve, reject) => {
    void AIKartPicker.open(library as unknown as BmlLibrary, controller.host.root, garage.karts as AIKart[], selected, kart => {
      state.choice = undefined;
      if (state.window) state.window.selectionDialog = undefined;
      resolve(kart);
    }).then(picker => {
      if (!state.window || state.window.closed) picker.dispose();
      else { state.choice = picker; state.window.selectionDialog = picker; }
    }).catch(reject);
  });
}
function preview(state: State): void {
  const p = state.prepared; if (!p) return;
  state.window?.setPreview(`${trackDisplayTitle(p.track.id)} · ${translateItemName(p.kart.title)}（原厂） · ${p.input.laps} 圈 · ${aiTime(p.input.durationMs)}`);
}
async function pickTrack(controller: ReadyHomeController, state: State): Promise<void> {
  const track = await chooseTrack(controller, state, state.filter.trackId); if (!track) return;
  state.filter.trackId = track.id; state.filter.page = 1; state.trackTitle = trackDisplayTitle(track.id);
  if (state.window) state.window.options.trackTitle = state.trackTitle;
  await state.window?.reload();
}

export async function openReadyAIRanking(controller: ReadyHomeController): Promise<void> {
  const session = activeBrowserSession(), library = controller.host.getLibrary();
  if (!session || !library || controller.disposed) return;
  let state = states.get(controller);
  if (!state || state.owner !== owner(session)) {
    state?.window?.dispose();
    const trackId = controller.host.getSelection()?.trackId;
    state = { filter: { trackId, page: 1 }, trackTitle: trackId ? trackDisplayTitle(trackId) : "全部地图", owner: owner(session), saving: new Map() };
    states.set(controller, state);
  }
  const s = state;
  if (s.window || s.opening) return s.opening;
  s.opening = (async () => {
    const window = await AIRankingWindow.open({ library: library as unknown as BmlLibrary, root: controller.host.root,
      filter: s.filter, trackTitle: s.trackTitle, load: filter => listAIRuns(sessionFor(s), filter),
      onClose: () => { s.choice?.dispose(); s.choice = undefined; s.window = undefined; controller.aiRankingWindow = undefined; },
      onUpload: async () => {
        const file = await chooseFile(controller.host.root); if (!file) return;
        if (file.size > MAX_AI_FILE_BYTES) throw new Error("指法 JSON 不能超过 8 MB。");
        s.prepared = undefined; window.setPreview("");
        const identified = await identify(controller, new Uint8Array(await file.arrayBuffer()));
        const track = await chooseTrack(controller, s, identified.track.id); if (!track || window.closed) return;
        const kart = await chooseKart(controller, s, identified.kart.itemId); if (!kart || window.closed) return;
        s.prepared = { file, track, kart, input: { ...identified.input, trackId: track.id, kartId: kart.itemId }, requestId: newRequestId() };
        preview(s);
      },
      onChangeUploadTrack: async () => {
        const p = s.prepared; if (!p) return;
        const track = await chooseTrack(controller, s, p.track.id); if (!track || window.closed) return;
        p.track = track; p.input = { ...p.input, trackId: track.id }; p.requestId = newRequestId(); preview(s);
      },
      onChangeUploadKart: async () => {
        const p = s.prepared; if (!p) return;
        const kart = await chooseKart(controller, s, p.kart.itemId); if (!kart || window.closed) return;
        p.kart = kart; p.input = { ...p.input, kartId: kart.itemId }; p.requestId = newRequestId(); preview(s);
      },
      onConfirmUpload: async () => {
        const prepared = s.prepared; if (!prepared) return;
        const row = await uploadAIInput(sessionFor(s), prepared.file, prepared.file.name, prepared.requestId,
          { trackId: prepared.track.id, kartId: prepared.kart.itemId });
        await start(controller, s, prepared, row.id);
      },
      onTrack: () => pickTrack(controller, s),
      onAction: async (action, row) => {
        if (action === "delete") {
          const yes = await openMessengerMessage(library as never, controller.host.root, "AI 榜", `删除“${row.filename}”及其录像？`, { yes: "删除", no: "取消" });
          if (!yes) return;
          await deleteAIRun(sessionFor(s), row.id); await forgetAIResult(`${s.owner}\n${row.id}`);
          await window.reload(); await refreshPending(s); return;
        }
        const kind = action === "source" || action === "run" ? "source" : "replay";
        const bytes = await downloadAIFile(sessionFor(s), row.id, kind);
        if (action === "source" || action === "replay") { downloadReplayFile(bytes, action === "source" ? row.filename : `AI-${row.id}-${row.status}.ksv`); return; }
        if (action === "run") {
          if ((await pendingAIResults(s.owner)).some(entry => entry.id === row.id)) throw new Error("这份指法已有待保存结果，请先重试保存。");
          await start(controller, s, await identify(controller, bytes, { trackId: row.trackId, kartId: row.kartId }), row.id); return;
        }
        const track = (await library.timeAttackTrackCatalog()).find(track => track.id.toLowerCase() === row.trackId.toLowerCase());
        if (!track) throw new Error("缺少录像对应赛道。");
        window.dispose();
        try { await startReplaySession(controller, { ksv: bytes, trackId: row.trackId, trackPath: track.path,
          trackTitle: trackDisplayTitle(row.trackId), riderName: row.nickname, kartName: row.kartName,
          recordMs: row.elapsedMs, speed: row.speed, booster: row.booster, onReturn: () => { void openReadyAIRanking(controller); } }); }
        catch (error) { await openReadyAIRanking(controller); throw error; }
      },
      onRetrySave: async () => {
        for (const entry of await pendingAIResults(s.owner)) await publish(s, entry);
      },
      onDownloadPending: async () => {
        for (const entry of await pendingAIResults(s.owner)) if (entry.replay) downloadReplayFile(entry.replay, `AI-${entry.id}-${entry.result.status}.ksv`);
      },
    });
    if (controller.disposed || window.closed) { window.dispose(); return; }
    s.window = window; controller.aiRankingWindow = window;
    await refreshPending(s);
    if (s.message) window.notice(s.message);
  })().finally(() => { s.opening = undefined; });
  return s.opening;
}
