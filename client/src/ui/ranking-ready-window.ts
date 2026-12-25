import { translateItemName } from "../i18n/item-names";
import { tr } from "../i18n/locale";
/**
 * The 排位计时赛 window (TIMEATTACK.md), the release stage_rankingTimeAttackReady
 * layout drawn by the shared BML renderer: the track's 赛道排名 (top ten ranked
 * records, a row with a replay opens the viewer), 目前记录, the speed / booster /
 * ghost settings, 开始 (F5) with its 金币 fee, 我的物品 and 选择赛道. The 3D
 * rider preview is the Ready screen's (ui.js ny), painted into 캐릭터창.
 */
import { C8, te } from "../generated/library.js";
import { formatRecordTime, type RankingRow, type TimeAttackRanking } from "../timeattack/timeattack-api";
import { ImageCache, attribute, loadBml, loadStrings, mapTree, node, prepare, resolveStrings, withAttributes,
  type BmlLibrary, type Node, type Rect, type Texture } from "./bml-kit";
import { button, drawLabel } from "./resource-window";

export interface RankingSettings { speed: number; booster: number; showGhost: boolean }
export interface AIRankingPresentation {
  /** laps: the track's own lap count; the AI 榜 has no other (timeattack/ai-run-selection.ts). */
  kartTitle: string; laps: number; busy: boolean; message: string; pending: number;
  onRecords(mine: boolean): void;
  onRetrySave(): void;
  onDownloadPending(): void;
}

export interface RankingWindowOptions {
  library: BmlLibrary;
  root: HTMLElement;
  trackId: string;
  trackTitle: string;
  /** The track model's folder path (track_/<id>/…), for its card picture. */
  trackPath: string;
  settings: RankingSettings;
  /** Whether a local ghost record exists for the settings (我的幻影 ON needs one). */
  hasGhost(settings: RankingSettings): boolean;
  /** The rider preview painter, or none while it loads. */
  preview?: { render(context: CanvasRenderingContext2D, rect: Rect, time: number): void };
  onSettings(settings: RankingSettings): void;
  onStart(): void;
  onItems(): void;
  onTrack(): void;
  /** A click on a ranking row: the record's replay, or on the AI 榜 the run's two choices. */
  onReplay(row: RankingRow): void;
  onClose(): void;
  onHover?(): void;
  onActivate?(): void;
  /** AI uses the same native stage, with stock selection and free file-driven starts. */
  ai?: AIRankingPresentation;
  onDispose?(): void;
}

interface WindowView { readonly element: HTMLElement; show(): void; dispose(): void; render(): void }

const FOLDER = "stage_/rankingTimeAttackReady";
const ROOTS = [FOLDER, "stage_/timeAttackReady", "stage_/common"];
/** Keys the ranking stage's own string bag lacks (etc_/baseStringBag). */
const FALLBACK_STRINGS: Record<string, string> = {
  speedS7: "标准速度", speedS4: "无限", indiGame: "个人赛", teamGame: "组队赛", on: "ON", off: "OFF",
  gameSpeed: "选择速度", kartBody: "卡丁车", track: "赛道", myRecord: "目前记录", currentRecord: "目前纪录",
  option: "设置", trackSpeed: "速度", boosterMode: "加速模式", showShadow: "我的幻影", invalidShadow: "无纪录",
  trackRanking: "赛道排名", standings: "名次", recordRider: "车手", recordKart: "卡丁车", recordStat: "纪录",
  timeAttack: "排位计时赛",
};
const nodeName = (entry: Node): string => entry.attributes.find(item => item.name === "name")?.value ?? "";

/** TrackCard uses left/top/right/bottom bounds, just like BML windowRect. */
export function rankingTrackCard(entry: Node): Node {
  return node("Container", { name: "trackCard", windowRect: "fullscreen" }, [
    node("Panel", { name: "trackPicture", windowRect: attribute(entry, "trackRect") ?? "12 12 360 214" }),
    node("Label", { name: "trackName", windowRect: attribute(entry, "trackNameRect") ?? "50 185 320 207",
      textRender: attribute(entry, "trackNameTextRender") ?? "outline16",
      textColor: attribute(entry, "trackNameTextColor") ?? "white", textAlign: "left|vcenter" }),
  ]);
}

export class RankingReadyWindow {
  selectionDialog?: { dispose(): void };
  private view?: WindowView;
  private ranking?: TimeAttackRanking;
  private loading = true;
  private error?: string;
  private disposed = false;
  private readonly images: ImageCache;
  private trackCard?: Texture;
  private animation = 0;
  private definition?: Node;
  private startKeyDown = false;

  private constructor(private readonly options: RankingWindowOptions, private readonly strings: Map<string, string>) {
    this.images = new ImageCache(options.library, () => this.view?.render());
  }

  static async open(options: RankingWindowOptions): Promise<RankingReadyWindow> {
    const strings = new Map(Object.entries(FALLBACK_STRINGS).map(([key, value]) => [key, tr(value)]));
    for (const [key, value] of await loadStrings(options.library, FOLDER, "stage_stringBag")) strings.set(key, value);
    const window = new RankingReadyWindow(options, strings);
    try { await window.build(); }
    catch (error) { window.dispose(); throw error; }
    return window;
  }

  get settings(): RankingSettings { return this.options.settings; }
  get closed(): boolean { return this.disposed; }

  updateAI(changes: Partial<AIRankingPresentation>): void {
    if (this.options.ai) Object.assign(this.options.ai, changes);
    this.view?.render();
  }

  /** The table and 目前记录 from the data service; call again after a run. */
  setRanking(ranking: TimeAttackRanking | undefined, error?: string): void {
    this.ranking = ranking;
    this.error = error;
    this.loading = false;
    this.view?.render();
  }

  setLoading(): void {
    this.loading = true;
    this.error = undefined;
    if (this.options.ai) this.ranking = undefined;
    this.view?.render();
  }

  setPreview(preview: RankingWindowOptions["preview"]): void {
    this.options.preview = preview;
    this.view?.render();
  }

  private async build(): Promise<void> {
    const { library } = this.options;
    const raw = await loadBml(library, FOLDER, "mq_window@zz");
    let definition = mapTree(resolveStrings(raw, this.strings), entry => {
      const name = nodeName(entry);
      if (this.options.ai) {
        if (name === "shadowBtnPanel") return node("Container", { name, leftTopWH: "893 175 134 26" }, [
          node("TextButton", { name: "aiLaps", windowSize: "134 26", textRender: "bold14" }),
        ]);
        if (name === "내아이템") return node("TextButton", { name, windowSize: "248 66", adjust: "1060 80", textRender: "bold20" });
        if (name === "charBg") return { ...entry, children: [...entry.children,
          node("Label", { name: "aiKart", leftTopWH: "24 16 760 28", textRender: "bold20", textColor: "white" }),
          node("Label", { leftTopWH: "24 50 760 24", text: "原厂车辆 · 禁止改装及纸箱车 · 点击开始上传指法", textRender: "bold14", textColor: "255 220 231 242" }),
          node("Label", { name: "aiStatus", leftTopWH: "24 432 780 30", textRender: "bold14", textColor: "white" }),
          ...["aiAll", "aiMine", "aiRetry", "aiDownload"].map((name, i) => node("TextButton", {
            name, leftTopWH: `${24 + i * 172} 472 160 30`, textRender: "bold14",
          })),
        ] };
        // The unnamed native labels come from the same string bag as the stage.
        if (entry.name === "Label" && attribute(entry, "text") === this.strings.get("showShadow"))
          return withAttributes(entry, { text: "比赛圈数" });
        if (entry.name === "Label" && attribute(entry, "text") === this.strings.get("recordRider"))
          return withAttributes(entry, { text: "上传者" });
        if (entry.name === "Label" && attribute(entry, "text") === this.strings.get("myRecord"))
          return withAttributes(entry, { text: "目前记录 / 当前配置" });
      }
      if (entry.name === "TrackCard") return rankingTrackCard(entry);
      if (entry.name === "CaptionWindow") return withAttributes(entry, { caption: this.options.ai ? "AI 榜" : this.strings.get("timeAttack") });
      return undefined;
    });
    if (definition.name === "CaptionWindow") definition = await C8(library, definition, FOLDER) as Node;
    else {
      definition = { ...definition, children: await Promise.all(definition.children.map(async child =>
        child.name === "CaptionWindow" ? await C8(library, child, FOLDER) as Node : child)) };
    }
    definition = prepare(library, definition, ROOTS);
    this.definition = definition;
    const card = this.options.trackPath.replace(/[^/\\]*$/, "") + "xt_trackCard.png";
    this.trackCard = this.images.path(card);
    if (this.disposed) return;
    this.view = await te.load({
      library, root: this.options.root, definition, roots: ROOTS, smoothImages: true, modal: true,
      label: this.options.ai ? "AI 榜" : this.strings.get("timeAttack") ?? tr("排位计时赛"),
      onCancel: () => this.options.onClose(),
      onConfirm: () => this.options.onStart(),
      state: (entry: Node) => this.state(entry),
    }) as WindowView;
    this.view.show();
    if (this.options.ai) {
      window.addEventListener("keydown", this.onAIKey, true);
      window.addEventListener("keyup", this.onAIKey, true);
    }
    const tick = (time: number): void => {
      if (this.disposed) return;
      if (this.options.preview) this.view?.render();
      this.animation = requestAnimationFrame(tick);
      void time;
    };
    this.animation = requestAnimationFrame(tick);
  }

  /** Which named panel (gameSpeedBtnPanel …) a button belongs to. */
  private panelOf(entry: Node, names: string[]): string | undefined {
    const definition = this.definition;
    if (!definition) return undefined;
    const under = (parent: Node, panel: string): boolean =>
      nodeName(parent) === panel ? contains(parent, entry) : parent.children.some(child => under(child, panel));
    return names.find(name => under(definition, name));
  }

  private state(entry: Node): Record<string, unknown> {
    const name = nodeName(entry);
    const { settings } = this.options;
    const ai = this.options.ai;
    if (ai) switch (name) {
      case "aiKart": return { text: `${ai.kartTitle}（原厂）` };
      case "aiStatus": return { text: ai.message || "选择赛道和车辆后开始。完赛成绩自动入榜，点击排名可查看跑法或与 AI 对战。" };
      case "aiAll": return button("全部记录", () => ai.onRecords(false), ai.busy);
      case "aiMine": return button("我的上传", () => ai.onRecords(true), ai.busy);
      case "aiRetry": return { ...button(`重试保存（${ai.pending}）`, ai.onRetrySave, ai.busy), visible: ai.pending > 0 };
      case "aiDownload": return { ...button("下载待保存录像", ai.onDownloadPending, ai.busy), visible: ai.pending > 0 };
      // The track's own lap count, shown and not chosen.
      case "aiLaps": return button(`${ai.laps} 圈（赛道默认）`, () => {}, true);
      case "shadowdesc": return { visible: false };
      case "소모루찌": return { text: "免费" };
      case "시작": return { label: "开始 (F5)", disabled: ai.busy, action: this.options.onStart };
      case "내아이템": return button("选择车辆（原厂）", this.options.onItems, ai.busy);
      case "트랙": return { label: "选择赛道", disabled: ai.busy, action: this.options.onTrack };
      case "replayKart": return { text: ai.kartTitle };
      case "replayTrack": return { text: `${this.options.trackTitle} · ${ai.laps} 圈` };
      case "고스트사용": return { paint: this.icon("timeAttack_main_iconMode7") };
    }
    const row = /^(순위|이름|카트|기록)_(\d+)$/.exec(name);
    if (row) return this.rowState(row[1]!, Number(row[2]));
    const line = /^line(\d+)$/.exec(name);
    if (line) {
      const index = Number(line[1]) - 1;
      const entryRow = this.ranking?.rows[index];
      // AI 榜: every row opens 查看跑法 / 与 AI 对战 (the 指法 is always there; 对战 asks for the recording itself).
      if (ai) return entryRow ? { action: () => this.options.onReplay(entryRow), label: `查看 ${entryRow.nickname} 的跑法或与其对战`,
        hoverRegion: `row-${index}` } : {};
      return entryRow?.hasReplay ? { action: () => this.options.onReplay(entryRow), label: tr("观看 {name} 的录像", { name: entryRow.nickname }),
        hoverRegion: `row-${index}` } : {};
    }
    switch (name) {
      case "onBtn":
      case "offBtn": {
        const panel = this.panelOf(entry, ["gameSpeedBtnPanel", "teamBoosterBtnPanel", "shadowBtnPanel"]);
        if (panel === "gameSpeedBtnPanel") {
          const speed = name === "onBtn" ? 7 : 4;
          // AI 榜: 标准速度 only. The other choice stays on the page, switched off.
          if (ai) return { disabled: settings.speed !== speed, checked: settings.speed === speed,
            label: speed === 7 ? tr("标准速度") : tr("无限") };
          return { checked: settings.speed === speed, label: speed === 7 ? tr("标准速度") : tr("无限"),
            action: settings.speed === speed ? undefined : () => this.change({ speed }) };
        }
        if (panel === "teamBoosterBtnPanel") {
          const booster = name === "onBtn" ? 1 : 0;
          // AI 榜: 个人赛 only.
          if (ai) return { disabled: settings.booster !== booster, checked: settings.booster === booster,
            label: booster ? tr("组队赛") : tr("个人赛") };
          return { checked: settings.booster === booster, label: booster ? tr("组队赛") : tr("个人赛"),
            action: settings.booster === booster ? undefined : () => this.change({ booster }) };
        }
        if (panel === "shadowBtnPanel") {
          const show = name === "onBtn";
          const hasGhost = this.options.hasGhost(settings);
          return { visible: hasGhost, checked: settings.showGhost === show, label: show ? tr("我的幻影 ON") : tr("我的幻影 OFF"),
            action: settings.showGhost === show ? undefined : () => this.change({ showGhost: show }) };
        }
        return {};
      }
      case "shadowdesc": return { visible: !this.options.hasGhost(settings) };
      case "시작": return { label: tr("开始 (F5)"), action: () => this.options.onStart() };
      case "소모루찌": return { text: tr("{fee} 金币", { fee: this.ranking?.fee ?? 500 }) };
      case "내아이템": return { label: tr("我的物品"), action: () => this.options.onItems() };
      case "트랙": return { label: tr("选择赛道"), action: () => this.options.onTrack() };
      case "exit": return { label: tr("关闭"), action: () => this.options.onClose() };
      case "currentRecord": return { text: formatRecordTime(this.ranking?.ranked?.bestMs) };
      case "replayGameSpeed":
        return { text: `${settings.speed === 7 ? tr("标准速度") : tr("无限")} / ${settings.booster ? tr("组队赛") : tr("个人赛")}` };
      case "replayKart": return { text: this.ranking?.ranked?.kart.name ?? "" };
      case "replayTrack": return { text: this.options.trackTitle };
      case "게임스피드": return { paint: this.icon(`timeAttack_main_iconMode${settings.speed === 7 ? 7 : 4}`) };
      case "부스터모드": return { paint: this.icon(`timeAttack_main_iconBooster${settings.booster}`) };
      case "고스트사용": return { paint: this.icon(`timeAttack_main_iconGhost${settings.showGhost ? 1 : 2}`) };
      case "lucciRect": return { visible: false };
      case "trackName": return { text: this.options.trackTitle };
      case "trackPicture": return { paint: (context: CanvasRenderingContext2D, rect: Rect) => {
        const card = this.trackCard ?? this.images.path(this.options.trackPath.replace(/[^/\\]*$/, "") + "xt_trackCard.png");
        if (card) context.drawImage(card.image, rect.x, rect.y, rect.width, rect.height);
      } };
      case "캐릭터창": return { paint: (context: CanvasRenderingContext2D, rect: Rect) => {
        this.options.preview?.render(context, rect, performance.now());
      } };
      case "holder": return { paint: (context: CanvasRenderingContext2D, rect: Rect) => {
        if (this.loading || this.error || (this.ranking && this.ranking.rows.length === 0)) {
          context.save();
          context.font = "bold 16px 'KartSim Main Menu', sans-serif";
          context.fillStyle = "rgba(220,231,242,1)";
          context.textAlign = "center";
          context.textBaseline = "top";
          context.fillText(this.loading ? tr("正在读取赛道排名…") : this.error ?? (ai ? "该赛道和配置还没有 AI 完赛纪录。" : tr("该赛道还没有排位纪录。")),
            rect.x + rect.width / 2, rect.y + 24);
          context.restore();
        }
      } };
    }
    return {};
  }

  private rowState(column: string, index: number): Record<string, unknown> {
    const entryRow = this.ranking?.rows[index - 1];
    if (!entryRow) return { text: "" };
    const text = column === "순위" ? String(entryRow.rank) : column === "이름" ? entryRow.nickname
      : column === "카트" ? translateItemName(entryRow.kartName) : formatRecordTime(entryRow.bestMs);
    if (this.options.ai) return { text: "", paint: (context: CanvasRenderingContext2D, rect: Rect) => {
      drawLabel(context, text, column === "이름" || column === "카트" ? rect.x : rect.x + rect.width / 2,
        rect.y + rect.height / 2, { size: 14, bold: true, color: entryRow.self ? "#ffe248" : "white",
          align: column === "이름" || column === "카트" ? "left" : "center", width: column === "카트" ? 150 : rect.width - 4 });
    } };
    return { text, ...(entryRow.self ? { textColor: "255 255 226 72" } : {}) };
  }

  private icon(name: string) {
    return (context: CanvasRenderingContext2D, rect: Rect) => {
      const texture = this.images.named(ROOTS, name);
      if (texture) context.drawImage(texture.image, rect.x, rect.y, rect.width, rect.height);
    };
  }

  private change(changes: Partial<RankingSettings>): void {
    this.options.onActivate?.();
    this.options.settings = { ...this.options.settings, ...changes };
    if (changes.speed !== undefined || changes.booster !== undefined) this.setLoading();
    this.options.onSettings(this.options.settings);
    this.view?.render();
  }

  render(): void { this.view?.render(); }

  private readonly onAIKey = (event: KeyboardEvent): void => {
    if (event.key !== "F5" || this.disposed || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault(); event.stopImmediatePropagation();
    // Open the native chooser after releasing the function key; a held F5
    // can otherwise immediately cancel the platform's file dialog.
    if (event.type === "keydown") this.startKeyDown = true;
    else if (this.startKeyDown) { this.startKeyDown = false; this.options.onStart(); }
  };

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    cancelAnimationFrame(this.animation);
    window.removeEventListener("keydown", this.onAIKey, true);
    window.removeEventListener("keyup", this.onAIKey, true);
    this.view?.dispose();
    this.view = undefined;
    this.options.onDispose?.();
  }
}

function contains(parent: Node, target: Node): boolean {
  return parent === target || parent.children.some(child => contains(child, target));
}
