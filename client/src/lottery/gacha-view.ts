import { translateItemName } from "../i18n/item-names";
import { setImageButtonLabel } from "../shop/shop-widgets";
import { tr, gameLocale } from "../i18n/locale";
/**
 * The 精品道具场 (通用扭蛋): the release GachaUseStage (stage_/gachaUse
 * stage_window@zz) as DOM. It uses a lottery item the account holds (any
 * box, gem or gear of lottery.xml) or one an original pack sells: the item
 * name and period on top, 可获得道具 on the left, the drawn items on the
 * right, the mileage (保底) box and bar when the lottery has one, and
 * 1 个使用 / N 个使用 / 兑换 at the bottom. The arrows beside the name and the
 * 选择 button switch between the lotteries (the release's 限量道具 list).
 *
 * The original 가챠바탕 Play1SPanel runs over its matching fallback still.
 * The client item table also identifies models of event-only rewards.
 */
import { imageVar, loadLayoutArt, type ShopArt } from "../shop/shop-assets";
import type { ShopNode, ShopRect } from "../shop/shop-original";
import { screenRect, shopColor, ShopLayout } from "../shop/shop-original";
import { BmlTree, createNodeElement, element, setText } from "../shop/shop-widgets";
import { lotteryErrorMessage, type DrawResult, type GachaDetail, type GachaEntry,
  type LotteryItem } from "./lottery-api";
import { findIn, GACHA_ROOTS, isLotteryLibrary, loadLotteryStage, loadStageArt, patch, prune,
  type LotteryStage } from "./lottery-layout";
import { fillString, grantedItems, itemLine, itemsLine, periodLine, stopMessage } from "./lottery-model";
import { LOTTERY_ICON_IMAGES, LOTTERY_ICON_ROOTS, LotteryPictures, LotteryShell,
  type LotteryScreenOptions } from "./lottery-shell";
import { openGachaPicker } from "./lottery-windows";

/** The most uses of one 精品道具场 request (the server's bound). */
const MAX_USES = 10;
/** Drawn items kept in the right list. */
const HISTORY = 60;
const ARROW_ROOTS = ["stage_/shuffleGacha"];
const ARROW_IMAGES = [1, 2, 3, 4].flatMap(state => [`왼쪽화살_0${state}`, `오른화살_0${state}`]);
const BACKGROUNDS = [["통합가챠BG_1920", 1920, 1080], ["통합가챠BG_1600", 1600, 900], ["통합가챠BG_1400", 1400, 1050]] as const;
/** The num sprite of the use buttons (CharPanel fontStr 0123456789, 16×28 glyphs). */
const GLYPH = { width: 16, height: 28 };
/** 选择扭蛋 under the name: a release TextButton (the monocoque blue DefaultFocusedButton). */
const SELECT_BUTTON: ShopNode = { name: "TextButton", text: "", children: [], attributes: [
  { name: "name", value: "selectGacha" }, { name: "text", value: tr("选择扭蛋") }, { name: "frame", value: "DefaultFocusedButton" },
  { name: "textRender", value: "bold16" }, { name: "windowSize", value: "136 36" },
] };

const STYLES = `
.ks-gacha-bg{position:absolute;left:50%;top:50%;width:1920px;height:1080px;transform:translate(-50%,-50%);
  background:center/cover no-repeat;pointer-events:none}
.ks-gacha-preview{position:absolute;inset:0}
.ks-gacha-preview .ks-lottery-pic{inset:0}
.ks-gacha-digits{position:absolute;display:flex;pointer-events:none}
.ks-gacha-digit{width:16px;height:28px;background:var(${imageVar("num")}) no-repeat}
.ks-gacha-list{position:absolute;overflow:auto;pointer-events:auto;scrollbar-width:thin}
.ks-gacha-summary{position:absolute;overflow:auto;pointer-events:auto;scrollbar-width:thin;color:#edf1f7;font-size:16px;line-height:1.55}
.ks-gacha-summary div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ks-gacha-summary div[data-notice]{color:#ffd84a}
.ks-gacha-arrow{position:absolute;width:30px;height:110px;border:0;background:center/contain no-repeat;pointer-events:auto;cursor:pointer}
.ks-gacha-arrow:hover{filter:brightness(1.25)}
.ks-gacha-select{pointer-events:auto}
.ks-gacha-key{position:absolute;color:#cfe3ff;font-size:16px;text-align:center;pointer-events:none;white-space:nowrap}
.ks-gacha-mileage-pic{position:absolute;left:104px;top:40px;width:100px;height:100px}
.ks-gacha-pop{animation:ks-gacha-pop .45s ease-out both}
@keyframes ks-gacha-pop{0%{transform:scale(.2) rotate(-12deg);opacity:0}70%{transform:scale(1.08)}100%{transform:none;opacity:1}}
`;

/**
 * Play1SPanel scenes are rendered on a separate surface behind the DOM.
 * The release sizes the name, period and use lines to their text at
 * run time; here they get room for the longest names.
 */
function prepareWindow(window: ShopNode): ShopNode {
  let node = prune(window, child => child.name === "Play1SPanel");
  node = patch(node,"itemGet",{leftTopWH:"0 600 640 30"});
  node = patch(node, "itemName", { leftTopWH: "0 0 760 60" });
  node = patch(node, "itemUsePeriod", { leftTopWH: "0 54 760 30" });
  node = patch(node, "itemUseDesc", { windowSize: "760 30" });
  node = patch(node, "itemBuyDesc", { leftTopWH: "0 4 760 40" });
  node = patch(node, "buyCont", { leftTopWH: "0 -10 760 50" });
  return node;
}

/** A string-bag ColorLabel marks the dynamic number or reward name. */
function richValue(target: HTMLElement, template: string, value: number|string) {
  setText(target,fillString(template,value));
  const match = /^(.*?)\[color:([^\]]+)\](.*?)\[\/color\](.*)$/.exec(template);
  const span = target.querySelector<HTMLElement>(".ks-text");
  if (!match || !span) return;
  const part = element("span",undefined,fillString(match[3]!,value));
  part.style.color = shopColor(match[2]!);
  span.replaceChildren(match[1]!,part,match[4]!);
}

export class GachaView {
  readonly shell: LotteryShell;
  readonly layoutWindow: ShopNode;
  private tree: BmlTree;
  private windowTimer?: number;
  private sceneFrame?: number;
  private scenePlayer?: import("../season/play-panel").PlayPanels;
  private sceneCanvas = document.createElement("canvas");
  private prizePicture = element("div", "ks-gacha-mileage-pic");
  private slotPictures = [element("div"), element("div")];
  private readonly pictures: LotteryPictures;
  private readonly cleanups = new Map<HTMLElement, () => void>();
  private readonly background = element("div", "ks-gacha-bg");
  private readonly preview = element("div", "ks-gacha-preview");
  private readonly summary = element("div", "ks-gacha-summary");
  private readonly history = element("div", "ks-gacha-list");
  private readonly key = element("div", "ks-gacha-key");
  private get got() { return this.tree.named("itemGet"); }
  private stockRevision = 0;
  private readonly prev = element("button", "ks-gacha-arrow");
  private readonly next = element("button", "ks-gacha-arrow");
  private readonly select = createNodeElement(SELECT_BUTTON);
  private readonly oneDigits = element("div", "ks-gacha-digits");
  private readonly multiDigits = element("div", "ks-gacha-digits");
  private entries: GachaEntry[] = [];
  private detail?: GachaDetail;
  private current?: number;
  private obtained = 0;
  private busy = false;

  constructor(readonly options: LotteryScreenOptions, private readonly stage: LotteryStage,
    private readonly initialItem?: number) {
    this.shell = new LotteryShell(options, tr("精品道具场"), () => this.relayout(), () => this.close());
    this.pictures = new LotteryPictures(options);
    this.layoutWindow = prepareWindow(stage.window);
    this.tree = new BmlTree(new ShopLayout(this.layoutWindow, screenRect(this.shell.screen)));
    const style = element("style");
    style.textContent = STYLES;
    this.shell.stage.prepend(style, this.tree.element);
    // Over the release's full-screen black panel, under everything else.
    const black = this.tree.element.firstElementChild;
    if (black) black.after(this.background);
    else this.tree.element.prepend(this.background);
    this.background.append(this.sceneCanvas);
    this.build();
    this.place();
  }

  private el(name: string, parent?: string): HTMLElement | undefined {
    const node = findIn(this.layoutWindow, name, parent);
    return node ? this.tree.elements.get(node) : undefined;
  }

  private rect(name: string, parent?: string): ShopRect | undefined {
    const node = findIn(this.layoutWindow, name, parent);
    return node ? this.tree.layout.rect(node) : undefined;
  }

  private relayout(): void {
    this.tree.relayout(new ShopLayout(this.layoutWindow, screenRect(this.shell.screen)));
    this.place();
    this.setBackground();
    if (this.detail) this.renderMileage(this.detail);
  }

  private build(): void {
    const button = (name: string, label: string, onClick: () => void) => {
      const target = this.el(name);
      if (target instanceof HTMLButtonElement) {
        target.setAttribute("aria-label", label);
        if (name !== "quitButton") setImageButtonLabel(target, label);
        target.addEventListener("click", onClick);
      }
      return target;
    };
    button("quitButton", tr("关闭"), () => this.close());
    button("oneUse", tr("使用1个"), () => void this.use(1));
    button("multiUse", tr("使用多个"), () => void this.use(this.multiCount()));
    button("buyButton", tr("兑换"), () => void this.openPacks());
    for (const name of ["limitedFirstItemInfo", "mileagePrizeItemInfo", "mileagePrizeItemListInfo",
      "gachaBoxItemWindow", "itemSummaryInfoVerLimitedGacha", "stopButton", "itemGet", "itemAllUse", "itemNotExist",
      "itemBonusWarning", "itemMileagePrizeConfirmed"]) {
      const target = this.el(name);
      if (target) target.hidden = true;
    }
    const defaultItem = this.el("defaultItemWindow");
    if (defaultItem) defaultItem.hidden = false;
    this.el("itemPreview1", "defaultItemWindow")?.append(this.preview);
    // The multiUse button's own number (multiCountContain) and the oneUse CharPanel show digits from the num sprite.
    for (const [name, digits] of [["oneNum", this.oneDigits], ["multiCount", this.multiDigits]] as const) {
      const panel = this.el(name);
      if (!panel) continue;
      // The CharPanel's texture is the whole digit strip: only the glyphs are drawn.
      panel.classList.remove("ks-tex");
      panel.style.removeProperty("--i0");
      panel.replaceChildren(digits);
    }
    const soldOut = this.el("soldOut","limitedFirstItemInfo");
    soldOut?.before(this.prizePicture);
    this.slotPictures.forEach((pic, i) => {
      const box = this.el("PrizeBg_"+i);
      if (!box) return;
      pic.style.inset = "3px";
      box.prepend(pic);
    });
    this.prev.type = this.next.type = "button";
    this.select.classList.add("ks-gacha-select");
    this.select.setAttribute("aria-label", tr("选择扭蛋"));
    this.prev.setAttribute("aria-label", tr("上一个扭蛋"));
    this.next.setAttribute("aria-label", tr("下一个扭蛋"));
    this.prev.style.backgroundImage = `var(${imageVar("왼쪽화살_01")})`;
    this.next.style.backgroundImage = `var(${imageVar("오른화살_01")})`;
    this.prev.addEventListener("click", () => this.step(-1));
    this.next.addEventListener("click", () => this.step(1));
    this.select.addEventListener("click", () => void this.pick());
    this.got.hidden = true;
    this.tree.element.append(this.summary, this.history, this.key, this.prev, this.next, this.select);
  }

  /** Places the elements this view adds at their original neighbours' rectangles. */
  private place(): void {
    const at = (target: HTMLElement, rect: ShopRect | undefined, dx = 0, dy = 0, width?: number, height?: number) => {
      if (!rect) return;
      target.style.left = `${rect.x + dx}px`;
      target.style.top = `${rect.y + dy}px`;
      target.style.width = `${width ?? rect.width}px`;
      target.style.height = `${height ?? rect.height}px`;
    };
    const summary = this.rect("itemSummary", "itemSummaryInfo");
    const box = this.rect("itemSummaryInfo");
    if (summary && box) at(this.summary, summary, 0, 0, box.width - 30, Math.max(60, box.y + box.height - summary.y - 40));
    const list = this.rect("listRewardItems");
    if (list) at(this.history, list);
    const name = this.rect("itemNameInfo");
    if (name) {
      at(this.prev, name, -40, -5, 30, 110);
      at(this.next, name, name.width + 10, -5, 30, 110);
      at(this.select, name, name.width / 2 - 68, name.height + 24, 136, 36);
    }
    const useful = this.rect("itemUseful");
    if (useful) at(this.key, useful, 0, -34, useful.width, 26);
  }

  private picture(host: HTMLElement, item: Pick<LotteryItem, "category" | "itemId" | "name">): void {
    this.cleanups.get(host)?.();
    this.cleanups.set(host, this.pictures.draw(host, item));
  }

  /** Loads the lottery list (claiming the daily items first) and the first lottery. */
  async load(): Promise<void> {
    try {
      let list = await this.options.api.gachaList();
      if (list.daily.available) {
        try {
          const claim = await this.options.api.claimDaily("gacha");
          this.shell.showNotice(tr("今日免费扭蛋道具已发放：{0}", { "0": claim.items.map(itemLine).join("、") }));
          list = await this.options.api.gachaList();
          void this.options.session.refresh().catch(() => undefined);
        } catch (error) {
          this.shell.showNotice(lotteryErrorMessage(error));
        }
      }
      if (this.shell.disposed) return;
      this.entries = list.lotteries;
      const first = this.entries.find(entry => entry.itemId === this.initialItem) ?? this.entries[0];
      if (!first) {
        this.shell.showNotice(tr("暂时没有可以使用的扭蛋。"), 6_000);
        return;
      }
      await this.show(first.itemId);
    } catch (error) {
      this.shell.showNotice(tr("精品道具场读取失败：{0}", { "0": lotteryErrorMessage(error) }), 6_000);
    }
  }

  private async show(itemId: number): Promise<void> {
    window.clearTimeout(this.windowTimer);
    const revision = ++this.stockRevision;
    this.current = itemId;
    try {
      const detail = await this.options.api.gacha(itemId);
      if (this.shell.disposed || this.current !== itemId || revision !== this.stockRevision) return;
      this.render(detail);
    } catch (error) {
      if (this.shell.disposed || revision !== this.stockRevision) return;
      this.shell.showNotice(lotteryErrorMessage(error));
      this.current = this.detail?.lottery.itemId;
    }
  }

  private step(delta: number): void {
    if (this.busy || this.entries.length < 2) return;
    const index = this.entries.findIndex(entry => entry.itemId === this.current);
    const next = this.entries[(index + delta + this.entries.length) % this.entries.length]!;
    void this.show(next.itemId);
  }

  /** 选择扭蛋: the release gacha cards (lottery-windows openGachaPicker), ten a page. */
  private async pick(): Promise<void> {
    if (this.busy || this.entries.length === 0 || this.shell.dialogOpen) return;
    let repaint = () => {};
    const canvas = this.pictures.canvas(() => repaint());
    const chosen = await this.shell.popup(context => openGachaPicker({
      ...context, entries: this.entries, current: this.current, picture: canvas.picture,
      subscribe: render => { repaint = render; },
    }), undefined).finally(() => canvas.dispose());
    if (chosen !== undefined && chosen !== this.current && !this.shell.disposed) await this.show(chosen);
  }

  private render(detail: GachaDetail): void {
    this.detail = detail;
    const strings = this.stage.strings;
    const lottery = detail.lottery;
    const name = this.el("itemName");
    if (name) setText(name, translateItemName(lottery.caption || lottery.name));
    const period = this.el("itemUsePeriod");
    window.clearTimeout(this.windowTimer);
    const now = detail.serverTime ?? 0;
    const windows = detail.windows ?? [];
    const next = windows.flatMap(w=>[w.from,w.until]).filter(t=>t>now).sort((a,b)=>a-b)[0];
    if (next) {
      const reload = () => {
        if (this.shell.disposed || this.current !== lottery.itemId) return;
        if (this.busy) this.windowTimer = window.setTimeout(reload, 500);
        else void this.show(lottery.itemId);
      };
      this.windowTimer=window.setTimeout(reload, Math.min(2_000_000_000,next-now+200));
    }
    const special = windows.find(w => w.limited && w.until > now);
    const date = (time:number) => new Date(time+8*3600_000).toISOString().slice(5,16).replace("T"," ");
    const schedule = special ? tr("限量 {0}–{1}", {"0":date(special.from),"1":date(special.until-1000).slice(-5)})
      : periodLine({ start:windows[0]?.from || detail.activity.start, end:windows.at(-1)?.until || detail.activity.end });
    if (period) setText(period, detail.activity.open ? schedule : [tr("活动未开放"),schedule].filter(Boolean).join(" "));
    const useful = this.el("itemUseful");
    const effectLines = lottery.effect.split("|").map(line => line.trim()).filter(Boolean);
    const sourceEffect = gameLocale() === "zh-CN" ? effectLines.find(line => line.includes("获得")) : undefined;
    if (useful) setText(useful, sourceEffect ??
      (lottery.sets > 1 ? tr("可同时获得{0}种道具", { "0": lottery.sets }) : tr("可获得构成道具中的1种")));
    this.picture(this.preview, { category: 24, itemId: lottery.itemId, name: lottery.name });
    this.preview.classList.remove("ks-gacha-pop");
    this.got.hidden = true;
    this.el("itemMileagePrizeConfirmed")!.hidden = true;
    this.el("itemNotExist")!.hidden = detail.owned > 0;
    this.renderRewards(detail);
    const keyName = detail.key && translateItemName(detail.key.name);
    const useDesc = this.el("itemUseDesc");
    if (useDesc) setText(useDesc, keyName
      ? fillString(strings.get("itemUseDesc_needOther") ?? tr("使用时消耗1个%s和%s。"), translateItemName(lottery.name), keyName)
      : fillString(strings.get("itemUseDesc") ?? tr("使用时%s消耗1个。"), translateItemName(lottery.name)));
    this.key.textContent = tr("持有 {0} {1} 个", { "0": translateItemName(lottery.name), "1": detail.owned }) +
      (detail.key ? tr("　{0} {1} 个", { "0": translateItemName(detail.key.name), "1": detail.key.owned }) : "");
    const buyDesc = this.el("itemBuyDesc");
    if (buyDesc) setText(buyDesc, detail.packs.length > 0
      ? fillString(strings.get("itemBuyDesc") ?? tr("通过兑换按钮进行%s的兑换。"), translateItemName(lottery.name)) : "");
    const buy = this.el("buyButton");
    if (buy) buy.hidden = detail.packs.length === 0;
    this.renderMileage(detail);
    this.renderButtons();
    const single = this.entries.length < 2;
    this.prev.hidden = this.next.hidden = single;
  }

  private renderRewards(detail: GachaDetail): void {
    const {strings, parts} = this.stage;
    const limited = detail.limited ?? [];
    const first = limited[0];
    const ordinary = this.el("itemSummaryInfo")!;
    const special = this.el("itemSummaryInfoVerLimitedGacha")!;
    const box = this.el("limitedFirstItemInfo")!;
    ordinary.hidden = this.summary.hidden = !!first;
    special.hidden = box.hidden = !first;
    const list = this.el("itemCountList","itemSummaryInfoVerLimitedGacha")!;
    list.replaceChildren();
    list.hidden = !first;
    if (first) {
      const label = (key:string) => strings.get(key) ?? "";
      const name = this.el("firstItemName")!;
      const count = this.el("firstItemCount")!;
      const showPrize = (row:typeof first) => {
        setText(name,itemsLine(row.items));
        if (row.left) richValue(count,label("limitedCountUnit"),row.left);
        else setText(count,label("limitedCountSoldOut"));
        this.el("soldOut")!.hidden = row.left > 0;
        if(row.items[0]) this.picture(this.prizePicture,row.items[0]);
      };
      showPrize(first);
      list.style.overflow = "auto";
      list.style.pointerEvents = "auto";
      list.style.scrollbarWidth = "none";
      const card = parts.get("limitedItemCard")!;
      const layout = new ShopLayout(card);
      const add = (items:LotteryItem[],row?:typeof first) => {
        const tree = new BmlTree(layout);
        const entry = tree.element;
        entry.style.position = "relative";
        const title = tree.named("itemSummary");
        setText(title,itemsLine(items));
        const stock = tree.named("itemCount");
        setText(stock,!row ? label("unlimitedItemCount") :
          row.left ? fillString(label("limitedItemCount"),row.left) : label("limitedItemZeroCount"));
        title.style.width = stock.style.left;
        title.style.overflow = "hidden";
        if (row) {
          entry.title = itemsLine(items)+" · "+row.left+"/"+row.count+" · "+row.weight/100+"%";
          entry.style.pointerEvents = "auto";
          entry.addEventListener("pointerenter",()=>showPrize(row));
          entry.addEventListener("pointerdown",()=>showPrize(row));
        }
        list.append(entry);
      };
      for (const row of limited) add(row.items,row);
      for (const row of detail.summary) add(row.items);
      list.onpointerleave = ()=>showPrize(first);
    } else {
      list.onpointerleave = null;
      this.summary.replaceChildren(...detail.summary.map(row => {
        const line = element("div",undefined,itemsLine(row.items));
        if(row.notice) line.dataset.notice="true";
        return line;
      }));
    }
    const more = this.el("getItemDesc", first ? "itemSummaryInfoVerLimitedGacha" : "itemSummaryInfo");
    if (more) more.hidden = detail.summary.length >= detail.lottery.rewards;
    this.summary.title = tr("共 {0} 种道具", { "0":detail.lottery.rewards }) +
      (detail.lottery.sets > 1 ? tr("，每次从 {0} 个奖池各获得 1 种", { "0":detail.lottery.sets }) : "");
  }

  private renderMileage(detail: GachaDetail): void {
    const mileage = detail.mileage;
    const box = this.el("mileagePrizeItemInfo");
    const bar = this.el("mileagePrizeItemListInfo");
    if (box) box.hidden = !mileage || mileage.prizes.length === 2;
    const pair = this.el("prizeCountCont_2");
    if (pair) pair.hidden = mileage?.prizes.length !== 2;
    if (mileage?.prizes.length === 2) {
      mileage.prizes.forEach((prize,i) => {
        const count = this.el("PrizeCount","PrizeBg_"+i)!;
        setText(count,String(prize.points));
        const pic = this.slotPictures[i]!;
        if (prize.items[0]) this.picture(pic,prize.items[0]);
        const slot = this.el("PrizeBg_"+i)!;
        slot.style.pointerEvents = "auto";
        slot.title = itemsLine(prize.items);
        this.el("PrizeCheckBg_"+i)!.hidden = mileage.points < prize.points;
      });
    }
    if (bar) bar.hidden = !mileage || mileage.prizes.length !== 2;
    if (!mileage?.prizes.length) return;
    const strings = this.stage.strings;
    const next = mileage.prizes.find(prize => prize.points > mileage.points) ?? mileage.prizes.at(-1)!;
    const last = mileage.prizes.at(-1)!;
    const prizeName = this.el("prizeItemName");
    if (prizeName) setText(prizeName, itemsLine(next.items));
    const info = this.el("prizeInfo", "mileagePrizeItemInfo");
    if (info) {
      if (mileage.event) setText(info,tr("[活动]道具不累计保底次数"));
      else richValue(info,strings.get("prizeInfoString") ?? tr("%d次以内必得"),next.points-mileage.points);
    }
    if (box && !box.hidden) {
      let pic = box.querySelector<HTMLElement>(":scope > .ks-gacha-mileage-pic");
      if (!pic) {
        pic = element("div", "ks-gacha-mileage-pic");
        box.append(pic);
      }
      if (next.items[0]) this.picture(pic, next.items[0]);
    }
    const barInfo = this.el("prizeInfo", "mileagePrizeItemListInfo");
    if (barInfo) {
      if (mileage.event) setText(barInfo,tr("[活动]道具不累计保底次数"));
      else richValue(barInfo,strings.get("prizeInfoStringNew") ?? tr("剩余%d次"),next.points-mileage.points);
    }
    const fill = this.el("mileageBar");
    if (fill) {
      fill.hidden = false;
      fill.style.width = `${Math.round(356 * Math.min(1, mileage.points / last.points))}px`;
    }
  }

  private multiCount(): number {
    const detail = this.detail;
    if (!detail) return 1;
    const limit = detail.key ? Math.min(detail.owned, detail.key.owned) : detail.owned;
    return Math.max(1, Math.min(MAX_USES, limit));
  }

  private digits(host: HTMLElement, value: number): void {
    host.replaceChildren(...String(value).split("").map(digit => {
      const glyph = element("div", "ks-gacha-digit");
      glyph.style.backgroundPosition = `-${Number(digit) * GLYPH.width}px 0`;
      return glyph;
    }));
  }

  private renderButtons(): void {
    const detail = this.detail;
    const open = !!detail?.activity.open;
    this.digits(this.oneDigits, 1);
    const one = this.el("oneNum");
    if (one) {
      one.style.width = `${GLYPH.width}px`;
      one.style.height = `${GLYPH.height}px`;
      one.style.top = "19px";
    }
    const count = this.multiCount();
    this.digits(this.multiDigits, count);
    // The multiUse button: number, 个, 使用 side by side in its middle (the release lays them out at run time).
    const parts = [this.el("multiCount"), this.el("multiCountPanel"), this.el("multiDefaultPanel")];
    const widths = [String(count).length * GLYPH.width, 26, 50];
    const total = widths.reduce((sum, width) => sum + width, 0) + 8;
    let x = Math.round((258 - total) / 2);
    parts.forEach((part, index) => {
      if (!part) return;
      part.style.left = `${x}px`;
      part.style.top = "19px";
      part.style.width = `${widths[index]}px`;
      part.style.height = "28px";
      x += widths[index]! + 4;
    });
    for (const [name, amount] of [["oneUse", 1], ["multiUse", count]] as const) {
      const target = this.el(name);
      if (target) setImageButtonLabel(target, tr("使用%d个").replace("%d", String(amount)));
    }
    for (const name of ["oneUse", "multiUse"]) {
      const target = this.el(name);
      if (target instanceof HTMLButtonElement) {
        target.disabled = this.busy;
        target.setAttribute("aria-disabled", String(!open));
      }
    }
  }

  private async openPacks(): Promise<void> {
    const detail = this.detail;
    if (!detail || this.busy) return;
    const bought = await this.shell.packs(detail.packs, this.pictures, () => { /* reloaded below */ });
    if (bought && this.current !== undefined) await this.refreshList(this.current);
  }

  private async refreshList(itemId: number): Promise<void> {
    try {
      this.entries = (await this.options.api.gachaList()).lotteries;
    } catch { /* Keep the old list. */ }
    await this.show(itemId);
  }

  private async use(count: number): Promise<void> {
    const detail = this.detail;
    if (!detail || this.current !== detail.lottery.itemId || this.busy || this.shell.dialogOpen) return;
    if (!detail.activity.open) {
      this.shell.showNotice(lotteryErrorMessage("LOTTERY_CLOSED"));
      return;
    }
    const missing = detail.owned < 1 ? translateItemName(detail.lottery.name) : detail.key && detail.key.owned < 1 ? translateItemName(detail.key.name) : undefined;
    if (missing) {
      const message = tr("{0}持有数量不足，无法使用。", { "0": missing }) + (detail.packs.length > 0 ? tr("\n要打开兑换吗？") : "");
      if (detail.packs.length > 0 && await this.shell.confirm(tr("提示"), message, tr("兑换"))) await this.openPacks();
      else if (detail.packs.length === 0) this.shell.showNotice(message);
      return;
    }
    this.stockRevision++;
    this.busy = true;
    this.renderButtons();
    try {
      const result = await this.options.api.gachaDraw(detail.lottery.itemId, count);
      if (this.shell.disposed) return;
      this.showResult(result);
      void this.options.session.refresh().catch(() => undefined);
      const stopped = stopMessage(result);
      if (stopped) this.shell.showNotice(stopped);
      this.entries = (await this.options.api.gachaList().catch(() => undefined))?.lotteries ?? this.entries;
      const fresh = await this.options.api.gacha(detail.lottery.itemId);
      if (!this.shell.disposed && this.current === fresh.lottery.itemId) {
        this.busy = false;
        this.render(fresh);
        this.showLast(result);
      }
    } catch (error) {
      this.shell.showNotice(lotteryErrorMessage(error));
    } finally {
      this.busy = false;
      this.renderButtons();
    }
  }

  private rewardCard(item:LotteryItem, notice = false, bonus = false): HTMLElement {
    const card = new BmlTree(new ShopLayout(this.stage.parts.get("rewardStockCard")!));
    card.element.style.position = "relative";
    card.element.style.margin = "1px 2px";
    card.named("rewardStockBg").hidden = !notice && !bonus;
    const label = card.named("rewardStockLabel");
    const text = bonus ? tr("保底 {0}",{ "0": itemLine(item) }) :
      fillString(this.stage.strings.get("getItem") ?? tr("获得%s！"),itemLine(item));
    setText(label,text);
    card.element.title=text;
    return card.element;
  }

  /** Adds the drawn items to the right list and announces premium wins and prizes. */
  private showResult(result: DrawResult): void {
    const rows: HTMLElement[] = [];
    for (const draw of result.draws) {
      for (const item of draw.items) {
        rows.push(this.rewardCard(item, draw.notice));
        this.obtained++;
      }
    }
    for (const prize of result.prizes) {
      for (const item of prize.items) {
        rows.push(this.rewardCard(item, true, true));
        this.obtained++;
      }
    }
    this.history.prepend(...rows.reverse());
    while (this.history.childElementCount > HISTORY) this.history.lastElementChild?.remove();
    const count = this.el("getItemCount");
    if (count) setText(count, fillString(this.stage.strings.get("getItemCount") ?? tr("已获得%d个道具"), this.obtained));
    if (result.draws.some(draw => draw.notice))
      this.shell.showNotice(tr("恭喜你！获得了精品道具：{0}", { "0": itemsLine(result.draws.filter(draw => draw.notice).flatMap(draw => draw.items)) }));
    if (result.prizes.length > 0)
      this.shell.showNotice(tr("保底奖励：{0}", { "0": itemsLine(result.prizes.flatMap(prize => prize.items)) }));
  }

  /** The last drawn item in the middle with 获得…！ */
  private showLast(result: DrawResult): void {
    const items = grantedItems(result);
    const last = items.at(-1);
    if (!last) return;
    this.picture(this.preview, last);
    this.preview.classList.remove("ks-gacha-pop");
    void this.preview.offsetWidth;
    this.preview.classList.add("ks-gacha-pop");
    const template = this.stage.strings.get("getItem") ?? tr("获得%s！");
    setText(this.got,fillString(template, result.draws.length > 1
      ? itemLine(last) : itemsLine(result.draws[0]?.items ?? [last])));
    this.el("itemNotExist")!.hidden = true;
    this.got.hidden = false;
    if(result.prizes.length) {
      const prize=this.el("itemMileagePrizeConfirmed")!;
      prize.hidden=false;
      const names=itemsLine(result.prizes.flatMap(p=>p.items));
      richValue(prize,this.stage.strings.get("prizeConfirmed") ?? tr("必得%s"),names);
    }
  }

  close(): void {
    if (this.shell.disposed) return;
    this.dispose();
    this.options.onClose();
  }

  dispose(): void {
    window.clearTimeout(this.windowTimer);
    if (this.sceneFrame) cancelAnimationFrame(this.sceneFrame);
    this.scenePlayer?.dispose();
    for (const cleanup of this.cleanups.values()) cleanup();
    this.cleanups.clear();
    this.shell.dispose();
  }

  /** Picks the 2D still nearest the screen's aspect. */
  backgroundImage(): string {
    const aspect = this.shell.screen.width / this.shell.screen.height;
    const [name] = [...BACKGROUNDS].sort((a, b) => Math.abs(a[1] / a[2] - aspect) - Math.abs(b[1] / b[2] - aspect))[0]!;
    return name;
  }

  setBackground(): void {
    const name = this.backgroundImage();
    const [,width,height] = BACKGROUNDS.find(row=>row[0]===name)!;
    const node = findIn(this.stage.window,"bg"+width);
    const library = this.shell.library();
    if (this.background.dataset.bg === name) return;
    this.background.dataset.bg = name;
    this.background.style.backgroundImage = `var(${imageVar(name)})`;
    this.background.style.width = width+"px";
    this.background.style.height = height+"px";
    const canvas = this.sceneCanvas;
    canvas.width = width;
    canvas.height = height;
    if (this.sceneFrame) cancelAnimationFrame(this.sceneFrame);
    this.scenePlayer?.dispose();
    this.sceneFrame = undefined;
    const ctx = canvas.getContext("2d");
    if (!library || !node || !ctx) return;
    void import("../season/play-panel").then(({PlayPanels})=>{
      if (this.shell.disposed || this.background.dataset.bg !== name) return;
      const queue = () => {
        if (!this.sceneFrame && !this.shell.disposed)
          this.sceneFrame = requestAnimationFrame(()=>{
            this.sceneFrame = undefined;
            if (this.shell.disposed || this.scenePlayer !== player) return;
            ctx.clearRect(0,0,width,height);
            player.begin();
            player.show(ctx,GACHA_ROOTS[0],node,{x:0,y:0,width,height});
          });
      };
      const player = this.scenePlayer = new PlayPanels(library,queue);
      queue();
    });
  }
}

/** Opens the 精品道具场 over root, on itemId when given. */
export async function openGacha(options: LotteryScreenOptions, itemId?: number): Promise<{ close(): void }> {
  const library = options.library;
  if (!isLotteryLibrary(library)) throw new Error("精品道具场缺少原版资源库。");
  const stage = await loadLotteryStage(library, GACHA_ROOTS, "stage_window@zz", ["limitedItemCard","rewardStockCard"]);
  const view = new GachaView(options, stage, itemId);
  view.shell.mount();
  view.setBackground();
  const apply = (pending: Promise<ShopArt>) => void pending
    .then(art => { if (!view.shell.disposed) view.shell.applyArt(art); }).catch(() => undefined);
  apply(loadStageArt(library, GACHA_ROOTS, [view.layoutWindow, SELECT_BUTTON, ...stage.parts.values()],
    [...BACKGROUNDS.map(([name]) => name), "num", "labelbox_2"]));
  apply(loadLayoutArt(library, LOTTERY_ICON_ROOTS, LOTTERY_ICON_IMAGES));
  apply(loadLayoutArt(library, ARROW_ROOTS, ARROW_IMAGES));
  void view.load();
  return { close: () => view.dispose() };
}

