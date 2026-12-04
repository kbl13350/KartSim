import { ImageCache, node, nodeName, type BmlLibrary, type Node, type NodeState, type WindowView, type Rect } from "./bml-kit";
import { button, drawLabel, drawRow, loadWindow, ROOTS } from "./resource-window";
import type { AIFilter, AIRunPage, AIRunRow } from "../timeattack/ai-runs-api";

export function aiTime(ms: number): string {
  return `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}.${String(ms % 1000).padStart(3, "0")}`;
}
const statuses = { pending: "待生成", finished: "已完赛", unfinished: "未完成", cancelled: "已取消" };
const columnX = [12, 68, 236, 468, 640, 760, 900];
const columnWidths = [44, 154, 220, 160, 110, 126, 134];
export interface AIRankingOptions {
  library: BmlLibrary; root: HTMLElement;
  filter: AIFilter; trackTitle: string;
  load(filter: AIFilter): Promise<AIRunPage>;
  onUpload(): Promise<void>;
  onConfirmUpload(): Promise<void>;
  onChangeUploadTrack(): Promise<void>;
  onChangeUploadKart(): Promise<void>;
  onTrack(): Promise<void>;
  onAction(action: "watch" | "source" | "replay" | "run" | "delete", row: AIRunRow): Promise<void>;
  onRetrySave(): Promise<void>;
  onDownloadPending(): Promise<void>;
  onClose(): void;
}
export function aiRankingDefinition(): Node {
  const control = (name: string, x: number, y: number, width: number, textButton = true) =>
    node(textButton ? "TextButton" : "Label", { name, windowSize: `${width} 30`, adjust: `${x} ${y}`, textRender: "bold14",
      ...(!textButton ? { textColor: "42 55 80", textAlign: "left|vcenter" } : {}) });
  return node("Panel", { windowRect: "fullscreen", color: "130 0 0 0", alphaBlend: "true" }, [
    node("CaptionWindow", { name: "aiDialog", windowRect: "0 0 1120 700", frame: "CaptionDialog", caption: "AI 榜",
      captionPos: "0 1", align: "center", setCloseButton: "closeButton", textRender: "bold" }, [
      control("all", 0, 6, 110), control("mine", 116, 6, 110), control("upload", 244, 6, 140), control("refresh", 392, 6, 84),
      control("track", 0, 46, 290), control("clearTrack", 298, 46, 94), control("laps", 404, 46, 124),
      control("speed", 538, 46, 148), control("mode", 696, 46, 152),
      node("Label", { name: "header", windowSize: "1064 30", adjust: "0 88" }),
      ...Array.from({ length: 10 }, (_, i) => node("ImageButton", { name: `aiRow${i}`, windowSize: "1064 32",
        adjust: `0 ${120 + i * 33}`, alphaBlend: "true" })),
      control("detail", 0, 454, 1064, false),
      control("watch", 0, 492, 120), control("source", 128, 492, 120), control("replay", 256, 492, 120),
      control("run", 384, 492, 120), control("delete", 512, 492, 94), control("confirmUpload", 640, 492, 182),
      control("retrySave", 640, 6, 132), control("pendingDownload", 780, 6, 160),
      control("prev", 840, 492, 70), control("page", 912, 492, 80, false), control("next", 994, 492, 70),
      control("uploadTrack", 0, 536, 160), control("uploadKart", 172, 536, 160),
      control("status", 0, 574, 1064, false), control("close", 950, 616, 114),
      control("rule", 0, 616, 920, false),
    ]),
  ]);
}

export class AIRankingWindow {
  /** The map or stock-kart dialog currently owned by the upload flow. */
  selectionDialog?: { dispose(): void };
  private view?: WindowView;
  private readonly images: ImageCache;
  private data?: AIRunPage;
  private selected?: number;
  private busy = false;
  private disposed = false;
  get closed(): boolean { return this.disposed; }
  private message = "";
  private preview = "";
  private pending = 0;
  private loading = 0;
  private constructor(readonly options: AIRankingOptions) {
    this.images = new ImageCache(options.library, () => this.render());
  }
  static async open(options: AIRankingOptions): Promise<AIRankingWindow> {
    const window = new AIRankingWindow(options);
    window.view = await loadWindow(options.library, options.root, aiRankingDefinition(), "AI 榜",
      () => window.dispose(), entry => window.state(entry));
    window.view.show(); await window.reload(); return window;
  }
  dispose(): void {
    if (this.disposed) return;
    this.disposed = true; this.loading++; this.view?.dispose(); this.options.onClose();
  }
  render(): void { if (!this.disposed) this.view?.render(); }
  notice(text: string): void { this.message = text; this.render(); }
  setPreview(text: string): void { this.preview = text; this.message = text
    ? "已选择地图和原厂车辆。点击上传并跑图开始；指法和生成录像将公开。" : "请选择地图，然后选择原厂车辆。"; this.render(); }
  setPending(count: number): void { this.pending = count; this.render(); }
  async reload(): Promise<void> {
    const generation = ++this.loading;
    this.notice("正在读取 AI 榜…");
    try {
      const data = await this.options.load({ ...this.options.filter });
      if (generation !== this.loading || this.disposed) return;
      this.data = data;
      if (!data.rows.some(row => row.id === this.selected)) this.selected = data.rows[0]?.id;
      this.notice(data.total ? `共 ${data.total} 份指法；每个赛道和比赛设置分别排名。` : "暂无指法记录，上传一份开始跑图。");
    } catch (error) { if (generation === this.loading) this.notice(String(error instanceof Error ? error.message : error)); }
  }
  private async execute(action: () => Promise<void>): Promise<void> {
    if (this.busy) return;
    this.busy = true; this.render();
    try { await action(); }
    catch (error) { this.notice(error instanceof Error ? error.message : String(error)); }
    finally { this.busy = false; this.render(); }
  }
  private filter(patch: AIFilter): void {
    Object.assign(this.options.filter, { page: 1 }, patch); void this.reload();
  }
  private state(entry: Node): NodeState {
    const name = nodeName(entry), index = /^aiRow(\d+)$/.exec(name);
    if (index) {
      const row = this.data?.rows[Number(index[1])];
      if (!row) return { visible: false };
      return { label: `${row.nickname} ${row.trackName} ${statuses[row.status]}`, action: () => {
        this.selected = row.id; this.preview = ""; this.render();
      }, paint: (context: CanvasRenderingContext2D, rect: Rect) => {
        const image = this.images.named(ROOTS, `btn_진행중_${row.id === this.selected ? 5 : 1}`);
        if (image) drawRow(context, image, rect);
        const values = [row.rank ? String(row.rank) : "—", `${row.nickname}${row.self ? "（我）" : ""}`, row.trackName,
          row.kartName, `${row.laps} 圈 · ${row.speed} 档`, row.status === "finished" ? aiTime(row.elapsedMs) : "—", statuses[row.status]];
        values.forEach((text, i) => drawLabel(context, text, rect.x + columnX[i]!, rect.y + rect.height / 2,
          { width: columnWidths[i], size: 13, color: row.status === "finished" ? "#233d66" : "#606976" }));
      } };
    }
    const filter = this.options.filter, row = this.data?.rows.find(row => row.id === this.selected);
    const action = (name: "watch" | "source" | "replay" | "run" | "delete", text: string, enabled: boolean) =>
      button(text, row ? () => { void this.execute(() => this.options.onAction(name, row)); } : undefined, this.busy || !enabled);
    switch (name) {
      case "all": return button(filter.mine ? "全部记录" : "● 全部记录", () => this.filter({ mine: false }));
      case "mine": return button(filter.mine ? "● 我的上传" : "我的上传", () => this.filter({ mine: true }));
      case "upload": return button("上传指法", () => { void this.execute(this.options.onUpload); }, this.busy);
      case "refresh": return button("刷新", () => { void this.reload(); }, this.busy);
      case "track": return button(filter.trackId ? this.options.trackTitle : "全部地图", () => { void this.execute(this.options.onTrack); }, this.busy);
      case "clearTrack": return button("全部地图", () => this.filter({ trackId: undefined }));
      case "laps": return button(filter.laps ? `${filter.laps} 圈` : "全部圈数", () => this.filter({ laps: ((filter.laps ?? 0) + 1) % 10 || undefined }));
      case "speed": return button(filter.speed === undefined ? "全部速度" : `速度 ${filter.speed}`, () => this.filter({ speed: filter.speed === 9 ? undefined : (filter.speed ?? -1) + 1 }));
      case "mode": return button(filter.booster === undefined ? "全部模式" : filter.booster ? "组队模式" : "个人模式",
        () => this.filter({ booster: filter.booster === 1 ? undefined : filter.booster === 0 ? 1 : 0 }));
      case "header": return { paint: (context: CanvasRenderingContext2D, rect: Rect) => ["排名", "上传者", "地图", "车型", "比赛设置", "最终成绩", "状态"].forEach((t,i) =>
        drawLabel(context,t,rect.x+columnX[i]!,rect.y+15,{size:14,bold:true,color:"#27456e"})) };
      case "detail": return { text: this.preview || (row ? `上传：${new Date(row.createdAt).toLocaleString()}   ${row.filename}   ${row.runtimeVersion || "待跑图"}` : "选择记录查看、下载或管理。") };
      case "watch": return action("watch", "观看录像", !!row?.hasReplay);
      case "source": return action("source", "下载指法", !!row);
      case "replay": return action("replay", "下载 KSV", !!row?.hasReplay);
      case "run": return action("run", "重新跑图", !!row?.self && row.status === "pending");
      case "delete": return action("delete", "删除", !!row?.self);
      case "confirmUpload": return { ...button("上传并跑图", () => { void this.execute(this.options.onConfirmUpload); }, this.busy), visible: !!this.preview };
      case "uploadTrack": return { ...button("更换地图", () => { void this.execute(this.options.onChangeUploadTrack); }, this.busy), visible: !!this.preview };
      case "uploadKart": return { ...button("更换车辆", () => { void this.execute(this.options.onChangeUploadKart); }, this.busy), visible: !!this.preview };
      case "retrySave": return { ...button(`重试保存（${this.pending}）`, () => { void this.execute(this.options.onRetrySave); }, this.busy), visible: this.pending > 0 };
      case "pendingDownload": return { ...button("下载待保存录像", () => { void this.execute(this.options.onDownloadPending); }, this.busy), visible: this.pending > 0 };
      case "prev": return button("上一页", () => this.filter({ page: (filter.page ?? 1) - 1 }), (filter.page ?? 1) <= 1);
      case "next": return button("下一页", () => this.filter({ page: (filter.page ?? 1) + 1 }), !this.data || this.data.page * this.data.pageSize >= this.data.total);
      case "page": return { text: `${filter.page ?? 1}/${Math.max(1,Math.ceil((this.data?.total ?? 0)/(this.data?.pageSize ?? 10)))}` };
      case "status": return { text: this.message };
      case "rule": return { text: "原厂车辆 · 禁止改装及纸箱车 · 未完成记录不参与排名" };
      case "close": return button("关闭", () => this.dispose());
      case "closeButton": return { label: "关闭", action: () => this.dispose() };
      default: return {};
    }
  }
}
