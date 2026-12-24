import { te } from "../generated/library.js";
import { clipToStage, loadBml, mapTree, node, nodeName, paintText, prepare, withAttributes, type BmlLibrary,
  type Node, type NodeState, type WindowView } from "../ui/bml-kit";
import type { MenusApi, MiniNotice } from "./menus-api";
import { gameLocale, tr } from "../i18n/locale";

/**
 * 迷你提示窗 (dialog2_noticer noticer@zz): the bubble over the taskbar's
 * noticer button with the admin notices and the rider's reminders (奖励箱
 * items, completed quests), one page at a time. It opens by itself when
 * the reminders change and from the button; it never blocks the page
 * under it (its window is clipped to the bubble).
 */

const FOLDER = "dialog2_/noticer";
const ROOTS = [FOLDER, "stage_/common"];
/** Over the noticer button (tray leftTopTex 168 10 on the 834-high taskbar row). */
const BUBBLE = { x: 56, y: 674, width: 266, height: 148 };
const POLL_MS = 60_000;

/** Only service-generated reminders are localized; authored announcements stay intact. */
export function localizeMiniNotice(notice: MiniNotice): MiniNotice {
  if (gameLocale() === "zh-CN" || notice.kind === "notice") return notice;
  if (notice.kind === "rewardBox") {
    const count = /^奖励箱中有(\d+)个道具。\|/.exec(notice.message)?.[1];
    if (count) return { ...notice, title: tr("奖励箱"), message: tr(
      "奖励箱中有{count}个道具。|保管的道具在保管时间结束后将自动删除，请在到期前领取道具。", { count }) };
  }
  if (notice.kind === "giftBox") {
    const count = /^有(\d+)份礼物/.exec(notice.message)?.[1];
    if (count) return { ...notice, title: tr("礼物箱"), message: tr("有{count}份礼物等待接收。|点击查看礼物箱。", { count }) };
  }
  if (notice.kind === "quest") {
    const count = /^还有(\d+)个任务可以进行，\|点击任务按钮查看详情。$/.exec(notice.message)?.[1];
    if (count) return { ...notice, title: tr(notice.title), message: tr(
      "还有{count}个任务可以进行，|点击任务按钮查看详情。", { count }) };
    const suffix = "|任务已完成。请在奖励箱中确认奖励~！";
    if (notice.message.endsWith(suffix)) return { ...notice, title: tr(notice.title),
      message: notice.message.slice(0, -suffix.length).split("、").map(text => tr(text)).join(", ") +
        "|" + tr("任务已完成。请在奖励箱中确认奖励~！") };
  }
  return notice;
}

/** Kept outside the server list so it never triggers a reminder popup. */
export function clientUpdateNotice(): MiniNotice {
  return { kind: "update", title: tr("耀竹城更新"),
    message: tr("新增 9 辆迅赛车、7 张地图|单人游戏 → 故事模式|《未知的尖端城市》共 20 关") };
}

// One message per original 迷你提示窗 page, using the existing arrows.
// Only authored and account notices take part in automatic pop-ups.
const updates: ReadonlyArray<() => MiniNotice> = [
  () => ({ kind: "update", title: tr("竞速与道具赛更新"),
    message: tr("多人游戏新增个人等级赛|竞速和道具均可参加|单人游戏可挑战竞争排位赛") }),
  () => ({ kind: "update", title: tr("跑跑通行证与活动"),
    message: tr("大厅查看通行证和签到任务|繁荣兑换所和合成已开放|限时活动请查看开放时间") }),
  () => ({ kind: "update", title: tr("故事模式更新"),
    message: tr("登录后同步 53 章故事进度|首次通关可领取奖励|多人目标按比赛结算累计") }),
  clientUpdateNotice,
];

export function clientUpdatePages(): MiniNotice[] {
  return updates.map(page => page());
}

export interface NoticerOptions {
  library: BmlLibrary;
  root: HTMLElement;
  api: MenusApi;
  onRewardBox?(): void;
  onGiftBox?(): void;
  onQuests?(): void;
  onActivate?(): void;
}

export class Noticer {
  private view?: WindowView;
  private loading?: Promise<WindowView | undefined>;
  private notices: MiniNotice[] = [];
  private page = 0;
  private shown = false;
  private suspended = false;
  private disposed = false;
  private seen = "";
  private timer?: ReturnType<typeof setInterval>;

  constructor(readonly options: NoticerOptions) {
    this.timer = setInterval(() => { if (!this.suspended) void this.refresh(true); }, POLL_MS);
    void this.refresh(true);
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    if (this.timer !== undefined) clearInterval(this.timer);
    this.view?.dispose();
  }

  get open(): boolean {
    return this.shown;
  }

  /** Open on the update page from the taskbar. Automatic reminders still open on the first server page. */
  async toggle(): Promise<void> {
    if (this.shown) {
      this.hide();
      return;
    }
    await this.refresh(false);
    this.page = this.notices.length;
    await this.show();
  }

  /** Hidden with the taskbar (races). */
  setSuspended(suspended: boolean): void {
    this.suspended = suspended;
    if (suspended) this.hide();
  }

  /**
   * Re-read the notices; with `auto` the bubble opens when they differ
   * from the ones the rider last saw.
   */
  async refresh(auto: boolean): Promise<void> {
    if (this.disposed) return;
    let result;
    try {
      result = await this.options.api.notices();
    } catch {
      return;
    }
    if (this.disposed) return;
    const updateIndex = this.page - this.notices.length;
    this.notices = result.notices;
    this.page = updateIndex >= 0 ? this.notices.length + updateIndex
      : Math.min(this.page, Math.max(0, this.notices.length - 1));
    const key = JSON.stringify(this.notices);
    if (auto && key !== this.seen && this.notices.length && !this.suspended) {
      this.page = 0;
      await this.show();
    } else {
      this.view?.render();
    }
  }

  hide(): void {
    this.shown = false;
    if (this.view) this.view.element.hidden = true;
  }

  private async show(): Promise<void> {
    if (this.disposed || this.suspended) return;
    this.seen = JSON.stringify(this.notices);
    const view = this.view ?? await (this.loading ??= this.load());
    if (!view || this.disposed || this.suspended) return;
    this.shown = true;
    view.element.hidden = false;
    if (!view.element.isConnected) view.show();
    else view.render();
  }

  private async load(): Promise<WindowView | undefined> {
    const { library } = this.options;
    const raw = await loadBml(library, FOLDER, "noticer@zz");
    const bubble = mapTree({ ...raw, name: "Window" }, entry => entry === raw ? undefined
      : nodeName(entry) === "noticer" ? withAttributes(entry, { name: "noticerClose" }) : undefined);
    const definition = node("Container", { windowRect: "fullscreen" }, [withAttributes({ ...bubble, name: "Window" }, {
      windowSize: undefined, adjust: undefined, align: undefined,
      leftTopWH: `${BUBBLE.x} ${BUBBLE.y} ${BUBBLE.width} ${BUBBLE.height}` })]);
    const prepared = prepare(library, definition, ROOTS);
    const view = await te.load({
      library, root: this.options.root, definition: prepared, roots: ROOTS, smoothImages: true, modal: false,
      label: tr("迷你提示窗"), onCancel: () => this.hide(), state: (entry: Node) => this.state(entry),
    }) as WindowView;
    if (this.disposed) {
      view.dispose();
      return undefined;
    }
    // Above the lobby pages and the taskbar (z 2), like the messenger window.
    view.element.dataset.uiLayer = "dialog";
    // The page counter sits 22 above the bubble and the arrow 6 under it.
    clipToStage(view.element, [{ x: BUBBLE.x - 4, y: BUBBLE.y - 26, width: BUBBLE.width + 12, height: BUBBLE.height + 36 }]);
    this.view = view;
    return view;
  }

  private state(entry: Node): NodeState {
    const rawNotice = this.notices[this.page];
    const notice = rawNotice ? localizeMiniNotice(rawNotice) : updates[this.page - this.notices.length]!();
    switch (nodeName(entry)) {
      case "noticerClose": return { label: tr("关闭"), action: () => this.hide() };
      case "noticePageInfo": return { text: `${this.page + 1}/${this.notices.length + updates.length}` };
      case "scrollLeft": return { label: tr("上一条"), action: () => this.turn(-1) };
      case "scrollRight": return { label: tr("下一条"), action: () => this.turn(1) };
      case "noticeTitle": return paintText(notice.title, { size: 14, bold: true, align: "center", middle: true,
        color: "rgb(84,100,129)" });
      case "noticeMsg": {
        const open = notice.kind === "rewardBox" ? this.options.onRewardBox
          : notice.kind === "giftBox" ? this.options.onGiftBox
          : notice.kind === "quest" ? this.options.onQuests : undefined;
        const text = paintText(notice.message, { size: 14, align: "center", middle: true,
          color: "rgb(84,100,129)", lineGap: 5 });
        return open ? { ...text, label: notice.title, action: () => { this.hide(); open(); } } : text;
      }
    }
    return {};
  }

  private turn(step: number): void {
    const pages = this.notices.length + updates.length;
    this.page = (this.page + step + pages) % pages;
    this.options.onActivate?.();
    this.view?.render();
  }
}
