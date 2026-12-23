/** The current gem BINGO board, using the release bingoGacha dialog and art. */
import { s2 } from "../generated/formats.js";
import { U1 } from "../generated/library.js";
import { translateItemName } from "../i18n/item-names";
import { resourceText, tr } from "../i18n/locale";
import { imageSeries, loadLayoutArt, type ShopArt } from "../shop/shop-assets";
import { attr, screenRect, ShopLayout, type ShopNode } from "../shop/shop-original";
import { BmlTree, element, setText, setTexture } from "../shop/shop-widgets";
import { showGameMessage, trapPopupKeys } from "../ui/game-popups";
import { BingoApi, type BingoResult, type BingoState } from "./bingo-api";
import { lotteryErrorMessage, type LotteryItem, type OwnedItemRef } from "./lottery-api";
import { findIn, isLotteryLibrary, loadStageArt, resolveStrings, type LotteryLibrary } from "./lottery-layout";
import { grantedItems, itemLine, itemsLine, stopMessage } from "./lottery-model";
import { LotteryPictures, LotteryShell,
  type LotteryScreenOptions } from "./lottery-shell";

export const BINGO_ROOTS = ["dialog/bingoGachaDialog", "dialog/bingoGachaMultisetDialog", "stage_/common"] as const;
const SELECT_ROOT = "dialog/bingoGachaMultisetDialog";
const NUMBER_IMAGES = ["nonum", "물음표", ...Array.from({ length: 50 }, (_, n) => [`White_${n + 1}`, `Red_${n + 1}`]).flat()];
const RULES = "使用活动宝石不会增加积分，所有面板共享积分。|使用积分获得最终奖励时，累计积分和BINGO面板会被重置。|完成BINGO面板获得最终奖励时，BINGO面板重置，但不影响累计积分。|当有多个BINGO面板时，可在BINGO面板重置后选择下一个进行的BINGO面板。";

export interface BingoAssets {
  window: ShopNode;
  picker: ShopNode;
  card: ShopNode;
  art: ShopArt;
}

function node(name: string, attributes: Record<string, string>, children: ShopNode[] = []): ShopNode {
  return { name, text: "", attributes: Object.entries(attributes).map(([name, value]) => ({ name, value })), children };
}

/** leftTopTex needs the real image size; those Bingo images are not in the shop's static table. */
export function prepareBingoWindow(source: ShopNode, sizes: ShopArt["sizes"]): ShopNode {
  const visit = (entry: ShopNode): ShopNode => {
    const attributes = Object.fromEntries(entry.attributes.map(row => [row.name, row.value]));
    if (attributes.windowSize === "fullscreen") {
      attributes.windowRect = "fullscreen";
      delete attributes.windowSize;
    }
    // This legacy frame is absent from the shipped DOM frame table. The same dialog's
    // original gold progress texture gives its completed lines a supported native fill.
    if (attributes.frame === "BlueGuage" && /^line\d+$/.test(attributes.name ?? "")) {
      delete attributes.frame;
      attributes.texture = "bingo_progressbar_y";
    }
    if (attributes.frame === "Section") attributes.frame = "HSection";
    const image = attributes.image ?? attributes.texture;
    if (attributes.image) attributes.texture = attributes.image;
    const size = sizes.get(attributes.autoLoadImage ? imageSeries(attributes.autoLoadImage)[0]! : image ?? "");
    if (attributes.leftTopTex) {
      const [x, y] = attributes.leftTopTex.trim().split(/\s+/);
      // Native cells have known dimensions even before a missing optional image loads.
      const fallback = /^pos\d+$/.test(attributes.name ?? "") || /^lineReward\d+$/.test(attributes.name ?? "") ? 90 : 0;
      attributes.leftTopWH = `${x ?? 0} ${y ?? 0} ${size?.width ?? fallback} ${size?.height ?? fallback}`;
      delete attributes.leftTopTex;
    }
    const seen = new Set<string>();
    const children = entry.children.filter(child => {
      if (child.name === "Play1SPanel") return false;
      // The shipped CN dialog repeats the full opaque background twice.
      const key = attr(child, "image") === "bg2@zz" ? "bg2" : undefined;
      if (key && seen.has(key)) return false;
      if (key) seen.add(key);
      return true;
    }).map(visit);
    return node(entry.name === "ColorLabel" ? "Label" : entry.name, attributes, children);
  };
  const result = visit(source);
  result.attributes = result.attributes.filter(row => row.name !== "visible");
  return result;
}

async function loadNode(library: LotteryLibrary, root: string, name: string): Promise<ShopNode> {
  return s2(await U1(library, [root], name, ".bml").bytes()) as ShopNode;
}

async function loadDialog(library: LotteryLibrary, root: string, bagName: string, names: string[]): Promise<ShopNode[]> {
  const bag = await loadNode(library, root, bagName);
  const strings = new Map<string, string>();
  for (const key of bag.children) {
    const name = attr(key, "n"), text = resourceText(key.children, attr);
    if (name && text) strings.set(name, text);
  }
  return await Promise.all(names.map(async name => resolveStrings(await loadNode(library, root, name), strings)));
}

export async function loadBingoAssets(library: LotteryLibrary): Promise<BingoAssets> {
  const [[window], [picker, card]] = await Promise.all([
    loadDialog(library, BINGO_ROOTS[0], "bingoGacha_stringBag", ["bingoGacha@cn"]),
    loadDialog(library, SELECT_ROOT, "bingoGachaSetSelect_stringBag", ["bingoGachaSetSelect@cn", "bingoGachaSetSelectButton@cn"]),
  ]);
  const artNodes = [window!, picker!, card!].map(entry => prepareBingoWindow(entry, new Map()));
  const art = await loadStageArt(library, BINGO_ROOTS, [...artNodes, node("TextButton", {})], NUMBER_IMAGES);
  return { window: prepareBingoWindow(window!, art.sizes), picker: prepareBingoWindow(picker!, art.sizes),
    card: prepareBingoWindow(card!, art.sizes), art };
}

const STYLES = `
.ks-bingo .ks-bml-ItemWindow{overflow:visible}
.ks-bingo-picture{position:absolute;inset:0;pointer-events:none}
.ks-bingo .ks-bingo-materials{font-size:13px;color:#e7efff;text-align:center;white-space:pre-line;line-height:1.4}
.ks-bingo .ks-bingo-cell{pointer-events:auto}
.ks-bingo .ks-bingo-cell[data-marked=true]{filter:drop-shadow(0 0 3px #ffd64e)}
.ks-bingo .ks-bingo-lines{pointer-events:none}
.ks-bingo .ks-bingo-lines>.ks-bml{opacity:.58;transform-origin:0 50%}
.ks-bingo .ks-bingo-popup{position:absolute;inset:0;pointer-events:auto;z-index:20}
.ks-bingo .ks-bingo-choice-picture{position:absolute;left:22px;top:45px;width:180px;height:155px;pointer-events:none}
.ks-bingo .ks-bingo-choice[aria-pressed=true]{filter:brightness(1.16)}
.ks-bingo .ks-bingo-progress{transform-origin:left center}
`;

export const bingoErrorMessage = lotteryErrorMessage;

/** API: rows, columns, main diagonal, reverse diagonal. Native art puts the reverse diagonal sixth. */
export function nativeLineIndex(index: number): number {
  return index < 5 ? index : index < 10 ? index + 1 : index === 10 ? 11 : 5;
}

/** UI state is always the latest server response; the browser never draws numbers or grants prizes. */
export class BingoView {
  readonly shell: LotteryShell;
  readonly tree: BmlTree;
  private readonly api: BingoApi;
  private readonly pictures: LotteryPictures;
  private readonly pictureCleanups = new Map<HTMLElement, { key: string; dispose(): void }>();
  private state?: BingoState;
  private busy = false;
  private picker?: { tree: BmlTree; dispose(): void };
  private readonly offSession: () => void;

  constructor(readonly options: LotteryScreenOptions, private readonly assets: BingoAssets) {
    this.api = new BingoApi(options.api.session);
    this.shell = new LotteryShell(options, tr("BINGO活动"), () => this.relayout(), () => this.close());
    this.shell.element.classList.add("ks-bingo");
    this.shell.applyArt(assets.art);
    this.pictures = new LotteryPictures(options);
    this.tree = new BmlTree(new ShopLayout(assets.window, screenRect(this.shell.screen)));
    const style = element("style");
    style.textContent = STYLES;
    this.shell.stage.append(style, this.tree.element);
    this.build();
    this.offSession = options.session.subscribe(() => {
      if (!options.session.summary()) this.close();
    });
  }

  private el(name: string, parent?: string): HTMLElement | undefined {
    const entry = findIn(this.assets.window, name, parent);
    return entry ? this.tree.elements.get(entry) : undefined;
  }

  private text(name: string, text: string, parent?: string): void {
    const target = this.el(name, parent);
    if (target) setText(target, text);
  }

  private relayout(): void {
    this.tree.relayout(new ShopLayout(this.assets.window, screenRect(this.shell.screen)));
    if (this.picker) this.picker.tree.relayout(new ShopLayout(this.picker.tree.layout.root, screenRect(this.shell.screen)));
    this.layoutLines();
    this.renderProgress();
  }

  private button(name: string, label: string, action: () => void): void {
    const target = this.el(name);
    if (!(target instanceof HTMLButtonElement)) return;
    target.setAttribute("aria-label", label);
    if (name !== "ok" && name !== "lotteryMileageInfo") setText(target, label);
    target.addEventListener("click", action);
  }

  private build(): void {
    const panel = this.assets.window.children.find(entry => attr(entry, "windowRect") === "0 0 1054 834");
    const host = panel && this.tree.elements.get(panel);
    if (host) {
      for (const [name, label, x, width, action] of [
        ["bingoDaily", tr("领取免费道具"), 50, 166, () => void this.claimDaily()],
        ["bingoPacks", tr("兑换"), 222, 110, () => void this.openPacks()],
        ["bingoRules", tr("BINGO规则"), 718, 128, () => void this.message(tr("BINGO规则"), tr(RULES))],
        ["bingoRetry", tr("重试"), 864, 122, () => void this.load()],
      ] as const) {
        const definition = node("TextButton", { name, leftTopWH: `${x} 57 ${width} 32`, text: label, textRender: "bold14" });
        const tree = new BmlTree(new ShopLayout(definition, { x: 0, y: 0, width: 1054, height: 834 }));
        tree.element.style.left = `${x}px`;
        tree.element.style.top = "57px";
        const button = tree.named(name);
        button.setAttribute("aria-label", label);
        button.addEventListener("click", action);
        host.append(tree.element);
      }
    }
    this.button("ok", tr("关闭"), () => this.close());
    this.button("BtnUseLottery", tr("单次抽取"), () => void this.draw(1));
    this.button("BtnMultiUseLottery", tr("10次抽取"), () => void this.draw(10));
    this.button("BtnChangeBingoGachaSet", tr("更换面板"), () => this.openPicker());
    this.button("lotteryMileagePrize", tr("领取奖励"), () => void this.claim());
    this.button("lotteryMileageInfo", tr("BINGO规则"), () => void this.message(tr("BINGO规则"), tr(RULES)));
    const stop = this.el("BtnStopMultiUseLottery");
    if (stop) stop.hidden = true;
    const warning = this.el("warning");
    warning?.setAttribute("role", "status");
    warning?.setAttribute("aria-live", "polite");
    this.text("warning", tr("正在读取BINGO面板…"));
    for (let i = 0; i < 25; i++) this.el(`pos${i}`)?.classList.add("ks-bingo-cell");
    this.layoutLines();
    this.updateButtons();
  }

  private layoutLines(): void {
    // Native rotateY is a 2D line rotation in this dialog; express it directly.
    const lines = this.el("lines");
    if (lines) {
      lines.classList.add("ks-bingo-lines");
      Object.assign(lines.style, { left: "0px", top: "0px", width: "470px", height: "470px" });
      for (let i = 0; i < 12; i++) {
        const line = this.el(`line${i}`);
        if (!line) continue;
        const x = i === 5 ? 425 : i >= 6 && i <= 10 ? 45 + (i - 6) * 95 : 45;
        const y = i < 5 ? 45 + i * 95 : 45;
        Object.assign(line.style, { left: `${x}px`, top: `${y}px`, width: i === 5 || i === 11 ? "537px" : "380px",
          height: "8px", transform: `rotate(${i === 5 ? 135 : i === 11 ? 45 : i >= 6 ? 90 : 0}deg)` });
      }
    }
  }

  async load(): Promise<void> {
    if (this.busy || this.shell.disposed) return;
    this.busy = true;
    this.updateButtons();
    try { this.render(await this.api.state()); }
    catch (error) {
      if (!this.shell.disposed) this.text("warning", tr("BINGO读取失败：{reason}", { reason: bingoErrorMessage(error) }));
    } finally { this.busy = false; this.updateButtons(); }
  }

  private picture(host: HTMLElement | undefined, item: LotteryItem | OwnedItemRef | undefined): void {
    if (!host || !item) return;
    const key = `${item.category}:${item.itemId}`;
    if (this.pictureCleanups.get(host)?.key === key) return;
    this.pictureCleanups.get(host)?.dispose();
    let picture = host.querySelector<HTMLElement>(":scope > .ks-bingo-picture");
    if (!picture) { picture = element("div", "ks-bingo-picture"); host.prepend(picture); }
    this.pictureCleanups.set(host, { key, dispose: this.pictures.draw(picture, item) });
    host.title = translateItemName(item.name);
  }

  render(state: BingoState): void {
    if (this.shell.disposed) return;
    this.state = state;
    const selected = state.sets.find(entry => entry.id === state.setId);
    this.picture(this.el("BingoItemCont"), selected?.rewards[0]);
    this.text("itemName", selected ? itemsLine(selected.rewards) : tr("请选择一个BINGO面板。"), "BingoItemCont");
    for (const cell of state.board.cells) {
      const target = this.el(`pos${cell.index}`);
      if (!target) continue;
      setTexture(target, `${cell.marked ? "Red" : "White"}_${cell.number}`);
      target.dataset.marked = String(cell.marked);
      target.setAttribute("aria-label", tr(cell.marked ? "数字 {number}，已核对" : "数字 {number}，未核对", { number: cell.number }));
      target.title = target.getAttribute("aria-label")!;
    }
    for (const line of state.board.lines) {
      const native = nativeLineIndex(line.index), name = `lineReward${native}`;
      this.picture(this.el("item", name), line.rewards[0]);
      const target = this.el(name);
      target?.setAttribute("aria-label", tr("第 {line} 条连线奖励：{items}", { line: line.index + 1, items: itemsLine(line.rewards) }));
      if (target) target.title = target.getAttribute("aria-label")!;
      const cover = this.el("cover", name), received = this.el("recved", name), stripe = this.el(`line${native}`);
      if (cover) cover.hidden = line.rewarded;
      if (received) received.hidden = !line.rewarded;
      if (stripe) stripe.hidden = !line.complete;
    }
    const last = this.el("lastNum");
    if (last) {
      setTexture(last, state.board.lastNumber === null ? "nonum" : `Red_${state.board.lastNumber}`);
      last.setAttribute("aria-label", state.board.lastNumber === null ? tr("尚未抽取数字")
        : tr("获得数字 {number}", { number: state.board.lastNumber }));
    }
    const material = this.material();
    this.picture(this.el("LotteryItemCont"), material);
    const picture = this.el("LotteryItemCont")?.querySelector<HTMLElement>(":scope > .ks-bingo-picture");
    if (picture) Object.assign(picture.style, { inset: "20px 100px 48px 100px" });
    this.text("itemCount", String(material?.owned ?? 0));
    this.text("warning", !state.activity.open ? tr("活动当前未开放")
      : tr("普通宝石 {paid} · 活动宝石 {event} · {key} {keys}", { paid: state.materials.regular.owned,
        event: state.materials.event.owned, key: translateItemName(state.materials.key.name), keys: state.materials.key.owned }));
    const count = this.el("LotteryItemCont");
    if (count) count.title = `${translateItemName(material?.name ?? "")} ×${material?.owned ?? 0}\n${translateItemName(state.materials.key.name)} ×${state.materials.key.owned}`;
    this.shell.element.setAttribute("aria-description", tr("已核对 {count}/25 个数字", { count: state.board.cells.filter(cell => cell.marked).length }));
    this.picture(this.el("LotteryMileageReward"), selected?.rewards[0]);
    this.text("lotteryMileageRewardName", selected ? itemsLine(selected.rewards) : "");
    this.text("lotteryMileageCount", String(Math.max(0, (selected?.mileagePoints ?? 0) - state.points)));
    this.text("progressText", tr("积分 {points}/{required}", { points: state.points, required: selected?.mileagePoints ?? 0 }));
    this.renderProgress();
    this.updateButtons();
  }

  private renderProgress(): void {
    const selected = this.state?.sets.find(entry => entry.id === this.state?.setId), bar = this.el("progressBar");
    if (bar && selected) {
      bar.classList.add("ks-bingo-progress");
      bar.style.transform = `scaleX(${Math.min(1, this.state!.points / Math.max(1, selected.mileagePoints))})`;
    }
  }

  private material(): OwnedItemRef | undefined {
    return this.state && (this.state.materials.event.owned > 0 ? this.state.materials.event : this.state.materials.regular);
  }

  private updateButtons(): void {
    if (this.shell.disposed) return;
    const state = this.state, locked = this.busy || this.shell.dialogOpen || !!this.picker;
    const drawable = !!state?.activity.open && !state.board.complete && !state.canClaimMileage &&
      (this.material()?.owned ?? 0) > 0 && state.materials.key.owned > 0;
    const enabled: Record<string, boolean> = {
      BtnUseLottery: drawable, BtnMultiUseLottery: drawable,
      BtnChangeBingoGachaSet: !!state?.activity.open && state.canSelect,
      lotteryMileagePrize: !!state?.activity.open && (state.board.complete || state.canClaimMileage),
      bingoDaily: !!state?.daily.available && state.activity.open,
      bingoPacks: !!state?.packs.length && state.activity.open,
      bingoRetry: true,
    };
    for (const [name, allowed] of Object.entries(enabled)) {
      const target = this.shell.stage.querySelector<HTMLElement>(`[data-name="${name}"]`);
      if (target instanceof HTMLButtonElement) target.disabled = locked || !allowed;
    }
    const retry = this.shell.stage.querySelector<HTMLElement>('[data-name="bingoRetry"]');
    if (retry) retry.hidden = !!state;
    const daily = this.shell.stage.querySelector<HTMLElement>('[data-name="bingoDaily"]');
    if (daily) setText(daily, tr(state?.daily.claimed ? "今日已领取" : "领取免费道具"));
  }

  private async message(title: string, message: string): Promise<void> {
    await this.shell.popup(context => showGameMessage(title, message, context), false);
  }

  private async recover(error: unknown): Promise<void> {
    if (this.shell.disposed) return;
    // A timed-out response can still have committed a draw. Reload before allowing another request.
    try { this.render(await this.api.state()); }
    catch {
      if (!this.shell.disposed) {
        this.state = undefined;
        this.text("warning", tr("BINGO读取失败：{reason}", { reason: bingoErrorMessage(error) }));
      }
    }
    if (!this.shell.disposed) {
      void this.options.session.refresh().catch(() => undefined);
      this.shell.showNotice(bingoErrorMessage(error));
    }
  }

  private async apply(result: BingoResult): Promise<void> {
    if (this.shell.disposed) return;
    this.render(result.bingo);
    void this.options.session.refresh().catch(() => undefined);
    const items = grantedItems(result);
    const last = result.draws.at(-1)?.bingo?.number;
    const lines = [last === undefined ? "" : tr("获得数字 {number}", { number: last }),
      items.length ? tr("获得：{items}", { items: items.map(itemLine).join("\n") }) : "", stopMessage(result) ?? ""].filter(Boolean);
    if (lines.length) await this.message(tr("BINGO活动"), lines.join("\n"));
  }

  async draw(count: 1 | 10): Promise<void> {
    if (this.busy || this.picker || this.shell.dialogOpen || this.shell.disposed || !this.state?.activity.open ||
      this.state.board.complete || this.state.canClaimMileage) return;
    const material = this.material(), key = this.state.materials.key;
    if (!material || !material.owned || !key.owned) return;
    this.busy = true;
    this.updateButtons();
    try {
      if (count === 10) {
        const uses = Math.min(10, material.owned, key.owned);
        if (!await this.shell.confirm(tr("10次抽取"), tr("本次最多抽取 {count} 次，消耗最多 {count} 个「{gem}」和 {count} 个「{key}」。完成面板或达到积分上限时立即停止。", {
          count: uses, gem: translateItemName(material.name), key: translateItemName(key.name),
        }))) return;
      }
      if (this.shell.disposed) return;
      await this.apply(await this.api.draw(material.itemId, count));
    } catch (error) { await this.recover(error); }
    finally { this.busy = false; this.updateButtons(); }
  }

  async claim(): Promise<void> {
    if (this.busy || this.picker || this.shell.dialogOpen || this.shell.disposed || !this.state?.activity.open ||
      (!this.state.board.complete && !this.state.canClaimMileage)) return;
    this.busy = true;
    this.updateButtons();
    try { await this.apply(await this.api.claim(this.state.board.complete ? "board" : "mileage")); }
    catch (error) { await this.recover(error); }
    finally { this.busy = false; this.updateButtons(); }
  }

  private async claimDaily(): Promise<void> {
    if (this.busy || this.shell.disposed || !this.state?.daily.available) return;
    this.busy = true;
    this.updateButtons();
    try {
      const result = await this.options.api.claimDaily("bingo");
      const state = await this.api.state();
      if (this.shell.disposed) return;
      this.render(state);
      void this.options.session.refresh().catch(() => undefined);
      this.shell.showNotice(tr("已领取免费道具：{items}", { items: itemsLine(result.items) }));
    } catch (error) { await this.recover(error); }
    finally { this.busy = false; this.updateButtons(); }
  }

  private async openPacks(): Promise<void> {
    if (this.busy || this.picker || this.shell.disposed || !this.state?.packs.length) return;
    await this.shell.packs(this.state.packs, this.pictures, () => { void this.load(); });
  }

  private openPicker(): void {
    if (this.busy || this.picker || this.shell.dialogOpen || this.shell.disposed || !this.state?.canSelect) return;
    // 224px cards + 8px gaps, two 26px gutters and the CaptionDialog's two 18px sides.
    const sets = this.state.sets, width = Math.max(725, sets.length * 232 + 80);
    const card = (set: BingoState["sets"][number], index: number): ShopNode => {
      const prefix = `choice${set.id}`;
      const copy = (entry: ShopNode): ShopNode => {
        const attributes = Object.fromEntries(entry.attributes.map(row => [row.name, row.value]));
        if (attributes.name) attributes.name = `${prefix}:${attributes.name}`;
        return node(entry === this.assets.card ? "ImageButton" : entry.name, attributes, entry.children.map(copy));
      };
      const result = copy(this.assets.card);
      result.attributes = result.attributes.filter(row => !["windowRect", "windowSize", "leftTopWH", "align", "adjust", "name"].includes(row.name));
      result.attributes.push({ name: "name", value: prefix }, { name: "leftTopWH", value: `${26 + index * 232} 60 224 244` });
      return result;
    };
    const adjust = (entry: ShopNode): ShopNode => {
      const attributes = Object.fromEntries(entry.attributes.map(row => [row.name, row.value]));
      const name = attributes.name;
      if (entry.name === "CaptionWindow") attributes.leftTopWH = `0 0 ${width} 570`;
      if (name === "bg") attributes.leftTopWH = `0 50 ${width - 44} 264`;
      if (name === "line") attributes.leftTopWH = `0 373 ${width - 36} 1`;
      if (entry.name === "Label" && attributes.leftTopWH === "0 370 610 62") {
        attributes.name = "bingoPickerRules";
        attributes.leftTopWH = `0 390 ${width - 88} 62`;
      }
      if (entry.name === "GridSelectorDivLoad") return node("Container", { leftTopWH: `0 0 ${width - 36} 320` }, sets.map(card));
      const children = entry.children.map(adjust);
      if (entry.name === "CaptionWindow") children.push(node("TextButton", { name: "bingoPickerClose", text: tr("取消"),
        leftTopWH: "0 468 130 36", align: "hcenter" }));
      return node(entry.name, attributes, children);
    };
    const definition = adjust(this.assets.picker);
    const tree = new BmlTree(new ShopLayout(definition, screenRect(this.shell.screen)));
    tree.element.classList.add("ks-bingo-popup");
    tree.element.setAttribute("role", "dialog");
    tree.element.setAttribute("aria-label", tr("选择BINGO面板"));
    tree.element.tabIndex = -1;
    const cleanups: Array<() => void> = [];
    const close = () => {
      if (this.picker?.tree !== tree) return;
      this.picker = undefined;
      releaseKeys();
      for (const cleanup of cleanups) cleanup();
      tree.element.remove();
      if (!this.shell.disposed) this.shell.element.focus({ preventScroll: true });
      this.updateButtons();
    };
    const releaseKeys = trapPopupKeys(tree.element, { cancel: close });
    this.picker = { tree, dispose: close };
    for (const set of sets) {
      const prefix = `choice${set.id}`, button = tree.named(prefix);
      const title = itemsLine(set.rewards);
      button.classList.add("ks-bingo-choice");
      button.setAttribute("aria-label", title);
      button.setAttribute("aria-pressed", String(set.id === this.state.setId));
      setText(tree.named(`${prefix}:lastRewardStockName`), title);
      setText(tree.named(`${prefix}:needMileage`), tr("所需积分 {points}", { points: set.mileagePoints }));
      const picture = element("div", "ks-bingo-choice-picture");
      const item = tree.named(`${prefix}:itemPanel`);
      item.append(picture);
      if (set.rewards[0]) cleanups.push(this.pictures.draw(picture, set.rewards[0]));
      button.addEventListener("click", () => { close(); void this.select(set.id); });
    }
    setText(tree.named("myMileage"), String(this.state.points));
    tree.named("bingoPickerClose").addEventListener("click", close);
    this.shell.stage.append(tree.element);
    tree.element.focus({ preventScroll: true });
    this.updateButtons();
  }

  async select(setId: number): Promise<void> {
    if (this.busy || this.shell.disposed || !this.state?.canSelect) return;
    const selected = this.state.sets.find(set => set.id === setId);
    if (!selected) return;
    this.busy = true;
    this.updateButtons();
    try {
      if (!await this.shell.confirm(tr("选择BINGO面板"), tr("确定选择「{item}」BINGO面板吗？", { item: itemsLine(selected.rewards) }))) return;
      if (this.shell.disposed) return;
      this.render((await this.api.select(setId)).bingo);
    } catch (error) { await this.recover(error); }
    finally { this.busy = false; this.updateButtons(); }
  }

  close(): void {
    if (this.shell.disposed) return;
    this.dispose();
    this.options.onClose();
  }

  dispose(): void {
    if (this.shell.disposed) return;
    this.picker?.dispose();
    this.offSession();
    for (const entry of this.pictureCleanups.values()) entry.dispose();
    this.pictureCleanups.clear();
    this.shell.dispose();
  }
}

export async function openBingo(options: LotteryScreenOptions): Promise<{ close(): void }> {
  if (!isLotteryLibrary(options.library)) throw new Error(tr("BINGO缺少原版资源库。"));
  const assets = await loadBingoAssets(options.library);
  const view = new BingoView(options, assets);
  view.shell.mount();
  void loadLayoutArt(options.library, ["stage_/mqShop", "stage_/mainMenu", "stage_/common"],
    ["common_icon_koin", "common_icon_cash", "limitedGacha_01"])
    .then(art => { if (!view.shell.disposed) view.shell.applyArt(art); }).catch(() => undefined);
  void view.load();
  return { close: () => view.dispose() };
}
