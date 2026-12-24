/** The current gem BINGO board, using the release bingoGacha dialog and art. */
import { s2 } from "../generated/formats.js";
import { U1 } from "../generated/library.js";
import { translateItemName } from "../i18n/item-names";
import { resourceText, tr } from "../i18n/locale";
import { imageSeries, loadLayoutArt, type ShopArt } from "../shop/shop-assets";
import { attr, screenRect, ShopLayout, type ShopNode } from "../shop/shop-original";
import { BmlTree, element, setText, setTexture } from "../shop/shop-widgets";
import { PlayPanels } from "../season/play-panel";
import { BingoDialogs, boardFolder, setsFolder, lampTexture } from "./bingo-dialogs";
import { BingoApi, type BingoResult, type BingoState } from "./bingo-api";
import { lotteryErrorMessage, type LotteryItem, type OwnedItemRef } from "./lottery-api";
import {
  findIn,
  isLotteryLibrary,
  loadStageArt,
  resolveStrings,
  type LotteryLibrary,
} from "./lottery-layout";
import { itemsLine, stopMessage } from "./lottery-model";
import { LotteryPictures, LotteryShell, type LotteryScreenOptions } from "./lottery-shell";

export const BINGO_ROOTS = [boardFolder, setsFolder, "stage_/common"] as const;
const NUMBER_IMAGES = [
  "nonum",
  "물음표",
  ...Array.from({ length: 50 }, (_, n) => [`White_${n + 1}`, `Red_${n + 1}`]).flat(),
];
export interface BingoAssets {
  window: ShopNode;
  strings: Map<string, string>;
  art: ShopArt;
}

function node(name: string, attributes: Record<string, string>, children: ShopNode[] = []): ShopNode {
  return {
    name,
    text: "",
    attributes: Object.entries(attributes).map(([name, value]) => ({ name, value })),
    children,
  };
}

/** leftTopTex needs the real image size; those Bingo images are not in the shop's static table. */
export function prepareBingoWindow(source: ShopNode, sizes: ShopArt["sizes"]): ShopNode {
  const visit = (entry: ShopNode): ShopNode => {
    const attributes = Object.fromEntries(entry.attributes.map((row) => [row.name, row.value]));
    if (attributes.windowSize === "fullscreen") {
      attributes.windowRect = "fullscreen";
      delete attributes.windowSize;
    }
    const image = attributes.image ?? attributes.texture;
    if (attributes.image) attributes.texture = attributes.image;
    const size = sizes.get(
      attributes.autoLoadImage ? imageSeries(attributes.autoLoadImage)[0]! : (image ?? ""),
    );
    if (attributes.leftTopTex) {
      const [x, y] = attributes.leftTopTex.trim().split(/\s+/);
      // Native cells have known dimensions even before a missing optional image loads.
      const fallback =
        /^pos\d+$/.test(attributes.name ?? "") || /^lineReward\d+$/.test(attributes.name ?? "") ? 90 : 0;
      attributes.leftTopWH = `${x ?? 0} ${y ?? 0} ${size?.width ?? fallback} ${size?.height ?? fallback}`;
      delete attributes.leftTopTex;
    }
    const seen = new Set<string>();
    const children = entry.children
      .filter((child) => {
        // The shipped CN dialog repeats the full opaque background twice.
        const key = attr(child, "image") === "bg2@zz" ? "bg2" : undefined;
        if (key && seen.has(key)) return false;
        if (key) seen.add(key);
        return true;
      })
      .map(visit);
    return node(entry.name === "ColorLabel" ? "Label" : entry.name, attributes, children);
  };
  const result = visit(source);
  result.attributes = result.attributes.filter((row) => row.name !== "visible");
  return result;
}

async function loadNode(library: LotteryLibrary, root: string, name: string): Promise<ShopNode> {
  return s2(await U1(library, [root], name, ".bml").bytes()) as ShopNode;
}

export async function loadBingoAssets(library: LotteryLibrary): Promise<BingoAssets> {
  const [raw, bag] = await Promise.all([
    loadNode(library, boardFolder, "bingoGacha@cn"),
    loadNode(library, boardFolder, "bingoGacha_stringBag"),
  ]);
  const strings = new Map<string, string>();
  for (const key of bag.children) {
    const name = attr(key, "n"),
      text = resourceText(key.children, attr);
    if (name && text) strings.set(name, text);
  }
  const window = resolveStrings(raw, strings);
  const art = await loadStageArt(
    library,
    BINGO_ROOTS,
    [prepareBingoWindow(window, new Map())],
    [...NUMBER_IMAGES, "조명_02", "조명_03"],
  );
  return { window: prepareBingoWindow(window, art.sizes), strings, art };
}

const STYLES = `
.ks-lottery.ks-bingo{background:transparent}
.ks-bingo .ks-bml-ItemWindow{overflow:visible}
.ks-bingo-picture{position:absolute;inset:0;pointer-events:none}
.ks-bingo [data-name=LotteryItemCont]{pointer-events:auto;cursor:pointer}
.ks-bingo [data-name=lines]>.ks-bml{transform-origin:0 0}
.ks-bingo [data-name=progressBar]{transform-origin:left center}
.ks-bingo .ks-bingo-effect{position:absolute;pointer-events:none}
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
  readonly dialogs: BingoDialogs;
  private running = false;
  private firstLoad = true;
  private warnedRound?: string;
  private lights?: number;
  private panels?: PlayPanels;
  private effectFrame = 0;
  private cancelDelay?: () => void;
  private readonly offSession: () => void;

  constructor(
    readonly options: LotteryScreenOptions,
    private readonly assets: BingoAssets,
  ) {
    this.api = new BingoApi(options.api.session);
    this.shell = new LotteryShell(
      options,
      tr("BINGO活动"),
      () => this.relayout(),
      () => this.close(),
    );
    this.dialogs = new BingoDialogs(this.shell);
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
    this.layoutLines();
    this.renderProgress();
  }

  private button(name: string, label: string, action: () => void): void {
    const target = this.el(name);
    if (!(target instanceof HTMLButtonElement)) return;
    target.setAttribute("aria-label", label);
    target.addEventListener("click", action);
  }

  private build(): void {
    this.button("ok", tr("关闭"), () => this.close());
    this.button("BtnUseLottery", tr("单次抽取"), () => void (this.state ? this.draw(1) : this.load()));
    this.button("BtnMultiUseLottery", tr("连续抽取"), () => void this.draw(10));
    this.button("BtnStopMultiUseLottery", tr("停止连抽"), () => this.stop());
    this.button("BtnChangeBingoGachaSet", tr("更换面板"), () => void this.openPicker());
    this.button("lotteryMileagePrize", tr("领取奖励"), () => void this.claim());
    this.button("lotteryMileageInfo", tr("BINGO规则"), () => {
      if (this.state && !this.busy && !this.shell.dialogOpen)
        void this.dialogs.show({ kind: "info", state: this.state });
    });
    const shop = this.el("LotteryItemCont");
    if (shop) {
      shop.tabIndex = 0;
      shop.setAttribute("role", "button");
      shop.setAttribute("aria-label", tr("兑换"));
      shop.addEventListener("click", () => void this.openPacks());
      shop.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          void this.openPacks();
        }
      });
    }
    const warning = this.el("warning");
    warning?.setAttribute("role", "status");
    warning?.setAttribute("aria-live", "polite");
    this.text("warning", tr("正在读取BINGO面板…"));
    const lamps = findIn(this.assets.window, "lamps")?.children.map((n) => this.tree.elements.get(n));
    if (lamps?.length)
      this.lights = window.setInterval(
        () =>
          lamps.forEach((el, i) => {
            if (el) setTexture(el, lampTexture(i));
          }),
        165,
      );
    this.layoutLines();
    this.updateButtons();
  }

  private layoutLines(): void {
    // BML rotateY angles are counter-clockwise about each frame's top-left corner.
    for (const node of findIn(this.assets.window, "lines")?.children ?? []) {
      const stripe = this.tree.elements.get(node);
      if (stripe) stripe.style.transform = `rotate(${(360 - Number(attr(node, "rotateY") ?? 0)) % 360}deg)`;
    }
  }

  async load(): Promise<void> {
    if (this.busy || this.shell.disposed) return;
    this.busy = true;
    this.updateButtons();
    try {
      let state = await this.api.state();
      if (this.shell.disposed) return;
      this.render(state);
      if (state.activity.open && state.daily.available) {
        const result = await this.options.api.claimDaily("bingo");
        if (this.shell.disposed) return;
        state = await this.api.state();
        if (this.shell.disposed) return;
        this.render(state);
        void this.options.session.refresh().catch(() => undefined);
        this.shell.showNotice(tr("已领取免费道具：{items}", { items: itemsLine(result.items) }));
      }
      if (
        this.firstLoad &&
        state.activity.open &&
        state.board.round === 1 &&
        state.board.lastNumber === null
      ) {
        this.firstLoad = false;
        await this.dialogs.show({ kind: "start" });
      }
    } catch (error) {
      if (this.state) await this.recover(error);
      else if (!this.shell.disposed)
        this.text("warning", tr("BINGO读取失败：{reason}", { reason: bingoErrorMessage(error) }));
    } finally {
      this.busy = false;
      this.updateButtons();
    }
  }

  private picture(host: HTMLElement | undefined, item: LotteryItem | OwnedItemRef | undefined): void {
    if (!host || !item) return;
    const key = `${item.category}:${item.itemId}`;
    if (this.pictureCleanups.get(host)?.key === key) return;
    this.pictureCleanups.get(host)?.dispose();
    let picture = host.querySelector<HTMLElement>(":scope > .ks-bingo-picture");
    if (!picture) {
      picture = element("div", "ks-bingo-picture");
      host.prepend(picture);
    }
    this.pictureCleanups.set(host, { key, dispose: this.pictures.draw(picture, item) });
    host.title = translateItemName(item.name);
  }

  render(state: BingoState): void {
    if (this.shell.disposed) return;
    this.state = state;
    const selected = state.sets.find((entry) => entry.id === state.setId);
    this.picture(this.el("BingoItemCont"), selected?.rewards[0]);
    this.text(
      "itemName",
      selected ? itemsLine(selected.rewards) : tr("请选择一个BINGO面板。"),
      "BingoItemCont",
    );
    for (const cell of state.board.cells) {
      const target = this.el(`pos${cell.index}`);
      if (!target) continue;
      setTexture(target, `${cell.marked ? "Red" : "White"}_${cell.number}`);
      target.dataset.marked = String(cell.marked);
      target.setAttribute(
        "aria-label",
        tr(cell.marked ? "数字 {number}，已核对" : "数字 {number}，未核对", { number: cell.number }),
      );
      target.title = target.getAttribute("aria-label")!;
    }
    for (const line of state.board.lines) {
      const native = nativeLineIndex(line.index),
        name = `lineReward${native}`;
      this.picture(this.el("item", name), line.rewards[0]);
      const target = this.el(name);
      target?.setAttribute(
        "aria-label",
        tr("第 {line} 条连线奖励：{items}", { line: line.index + 1, items: itemsLine(line.rewards) }),
      );
      if (target) target.title = target.getAttribute("aria-label")!;
      const cover = this.el("cover", name),
        received = this.el("recved", name),
        stripe = this.el(`line${native}`);
      if (cover) cover.hidden = line.rewarded;
      if (received) received.hidden = !line.rewarded;
      if (stripe) stripe.hidden = !line.complete;
    }
    const last = this.el("lastNum");
    if (last) {
      setTexture(last, state.board.lastNumber === null ? "nonum" : `Red_${state.board.lastNumber}`);
      last.setAttribute(
        "aria-label",
        state.board.lastNumber === null
          ? tr("尚未抽取数字")
          : tr("获得数字 {number}", { number: state.board.lastNumber }),
      );
    }
    const material = this.material();
    this.picture(this.el("LotteryItemCont"), material);
    const picture = this.el("LotteryItemCont")?.querySelector<HTMLElement>(":scope > .ks-bingo-picture");
    if (picture) Object.assign(picture.style, { inset: "20px 100px 48px 100px" });
    this.text("itemCount", String(material?.owned ?? 0));
    this.text(
      "warning",
      !state.activity.open ? tr("活动当前未开放") : (this.assets.strings.get("bingoWarning") ?? ""),
    );
    const count = this.el("LotteryItemCont");
    if (count)
      count.title =
        tr("普通宝石 {paid} · 活动宝石 {event} · {key} {keys}", {
          paid: state.materials.regular.owned,
          event: state.materials.event.owned,
          key: translateItemName(state.materials.key.name),
          keys: state.materials.key.owned,
        }) +
        "\n" +
        tr("兑换");
    this.shell.element.setAttribute(
      "aria-description",
      tr("已核对 {count}/25 个数字", { count: state.board.cells.filter((cell) => cell.marked).length }),
    );
    this.picture(this.el("LotteryMileageReward"), selected?.rewards[0]);
    this.text("lotteryMileageRewardName", selected ? itemsLine(selected.rewards) : "");
    this.text("lotteryMileageCount", String(Math.max(0, (selected?.mileagePoints ?? 0) - state.points)));
    this.text(
      "progressText",
      (this.assets.strings.get("mileageProgressBarStr") ?? "%d/%d")
        .replace("%d", String(state.points))
        .replace("%d", String(selected?.mileagePoints ?? 0)),
    );
    this.renderProgress();
    this.updateButtons();
  }

  private renderProgress(): void {
    const selected = this.state?.sets.find((entry) => entry.id === this.state?.setId),
      bar = this.el("progressBar");
    if (bar && selected) {
      bar.style.transform = `scaleX(${Math.min(1, this.state!.points / Math.max(1, selected.mileagePoints))})`;
    }
  }

  private material(): OwnedItemRef | undefined {
    return (
      this.state &&
      (this.state.materials.event.owned > 0 ? this.state.materials.event : this.state.materials.regular)
    );
  }

  private updateButtons(): void {
    if (this.shell.disposed) return;
    const state = this.state,
      locked = this.busy || this.shell.dialogOpen;
    const drawable =
      !!state?.activity.open &&
      !state.board.complete &&
      !state.canClaimMileage &&
      (((this.material()?.owned ?? 0) > 0 && state.materials.key.owned > 0) || state.packs.length > 0);
    const enabled: Record<string, boolean> = {
      BtnUseLottery: !state || drawable,
      BtnMultiUseLottery: drawable,
      BtnChangeBingoGachaSet: !!state?.activity.open && state.canSelect,
      lotteryMileagePrize: !!state?.activity.open && (state.board.complete || state.canClaimMileage),
      lotteryMileageInfo: !!state,
    };
    for (const [name, allowed] of Object.entries(enabled)) {
      const target = this.el(name);
      if (target instanceof HTMLButtonElement) target.disabled = locked || !allowed;
    }
    const retry = !state && !this.busy;
    this.text(
      "BtnUseLottery",
      retry ? tr("重试") : (this.assets.strings.get("useOneLottery") ?? tr("单次抽取")),
    );
    this.el("BtnUseLottery")?.setAttribute("aria-label", tr(retry ? "重试" : "单次抽取"));
    const stop = this.el("BtnStopMultiUseLottery"),
      multi = this.el("BtnMultiUseLottery");
    if (stop) stop.hidden = !this.running;
    if (multi) multi.hidden = this.running;
  }

  private async recover(error: unknown): Promise<void> {
    if (this.shell.disposed) return;
    // A timed-out response can still have committed a draw. Reload before allowing another request.
    try {
      this.render(await this.api.state());
    } catch {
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

  private stop(): void {
    this.running = false;
    this.cancelDelay?.();
    this.updateButtons();
  }

  private async playNumber(result: BingoResult) {
    const draw = result.draws[0]?.bingo;
    if (!draw || this.shell.disposed) return;
    const lib = this.shell.library();
    if (!lib) return;
    const cell = result.bingo.board.cells.find((x) => x.number === draw.number);
    const effects: Array<{ node: ShopNode; canvas: HTMLCanvasElement; ctx: CanvasRenderingContext2D }> = [];
    const add = (host: HTMLElement | undefined, id: string) => {
      const node = findIn(this.assets.window, id);
      if (!node || !host) return;
      const [, , width, height] = attr(node, "leftTopWH")!.split(" ").map(Number);
      const canvas = element("canvas", "ks-bingo-effect");
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      canvas.width = width!;
      canvas.height = height!;
      canvas.style.left = `calc(50% - ${canvas.width / 2}px)`;
      canvas.style.top = `calc(50% - ${canvas.height / 2}px)`;
      host.append(canvas);
      effects.push({ node, canvas, ctx });
    };
    add(this.el("lastNum"), "circleCheckSmall");
    if (cell && !draw.duplicate) add(this.el("pos" + cell.index), "circleCheck");
    if (!effects.length) return;
    const queue = () => {
      if (!this.shell.disposed && !this.effectFrame && effects.length)
        this.effectFrame = requestAnimationFrame(paint);
    };
    const paint = () => {
      this.effectFrame = 0;
      if (this.shell.disposed) return;
      const p = (this.panels ??= new PlayPanels(lib, () => this.redrawEffect?.()));
      p.begin();
      for (const { node, canvas, ctx } of effects) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        p.show(ctx, boardFolder, node, { x: 0, y: 0, width: canvas.width, height: canvas.height });
      }
    };
    this.redrawEffect = queue;
    paint();
    try {
      await new Promise<void>((resolve) => {
        const timer = window.setTimeout(resolve, 750);
        this.cancelDelay = () => {
          window.clearTimeout(timer);
          resolve();
        };
      });
    } finally {
      this.cancelDelay = undefined;
      this.redrawEffect = undefined;
      if (this.effectFrame) cancelAnimationFrame(this.effectFrame);
      this.effectFrame = 0;
      for (const e of effects) e.canvas.remove();
      this.panels?.begin();
      this.panels?.begin();
    }
  }
  private redrawEffect?: () => void;

  private async apply(result: BingoResult, mode?: "board" | "mileage"): Promise<void> {
    if (this.shell.disposed) return;
    const selected = this.state?.sets.find((s) => s.id === this.state?.setId);
    this.render(result.bingo);
    void this.options.session.refresh().catch(() => undefined);
    await this.playNumber(result);
    if (this.shell.disposed) return;
    const items = result.draws.flatMap((d) => d.items);
    if (items.length) this.shell.showNotice(tr("获得：{items}", { items: itemsLine(items) }));
    const lines = result.draws.flatMap((d) => d.bingo?.lines ?? []);
    for (const [i, prize] of result.prizes.entries()) {
      if (!prize.items.length || this.shell.disposed) continue;
      const line = result.bingo.board.lines.find((l) => l.index === lines[i]);
      const expected = mode ? selected?.rewards : line?.rewards;
      const replaced =
        expected &&
        !expected.some((item) =>
          prize.items.some(
            (received) => received.category === item.category && received.itemId === item.itemId,
          ),
        );
      const message = mode
        ? replaced
          ? "bingoCompleteReplaceRewardText"
          : "bingoCompleteRewardText"
        : replaced
          ? "replaceRewardText"
          : "rewardText";
      await this.dialogs.show({
        kind: mode === "mileage" ? "mileage" : "reward",
        items: prize.items,
        message,
      });
    }
    const stopped = stopMessage(result);
    if (stopped) this.shell.showNotice(stopped);
  }

  async draw(count: 1 | 10): Promise<void> {
    const state = this.state;
    if (
      this.busy ||
      this.shell.dialogOpen ||
      this.shell.disposed ||
      !state?.activity.open ||
      state.board.complete ||
      state.canClaimMileage
    )
      return;
    const material = this.material(),
      key = state.materials.key;
    if (!material?.owned || !key.owned) {
      await this.openPacks();
      return;
    }
    const round = `${state.eventId}:${state.setId}:${state.board.round}`;
    this.busy = true;
    this.updateButtons();
    let change = false;
    try {
      if (state.canSelect && this.warnedRound !== round) {
        const answer = await this.dialogs.show({ kind: "warning" });
        if (answer !== "ok") {
          change = answer === "change";
          return;
        }
        this.warnedRound = round;
      }
      if (this.shell.disposed) return;
      const uses = Math.min(count, material.owned, key.owned);
      if (count === 10) {
        if (
          !(await this.shell.confirm(
            tr("连续抽取"),
            tr(
              "本次最多抽取 {count} 次，消耗最多 {count} 个「{gem}」和 {count} 个「{key}」。完成面板或达到积分上限时立即停止。",
              {
                count: uses,
                gem: translateItemName(material.name),
                key: translateItemName(key.name),
              },
            ),
          ))
        )
          return;
        this.running = true;
        this.updateButtons();
      } else if (material === state.materials.regular && state.materials.event.owned === 0) {
        const answer = await this.dialogs.show({
          kind: "alert",
          missing: translateItemName(state.materials.event.name),
          next: translateItemName(material.name),
        });
        if (answer !== "ok") return;
      }
      // Submit one use at a time so Stop never spends the remaining budget. An
      // in-flight request may already be committed and must finish normally.
      for (let i = 0; i < uses && !this.shell.disposed && (count === 1 || this.running); i++) {
        const result = await this.api.draw(material.itemId, 1);
        await this.apply(result);
        const after = result.bingo;
        if (
          result.stopped ||
          !result.draws.length ||
          after.board.complete ||
          after.canClaimMileage ||
          !after.activity.open ||
          !after.materials.key.owned ||
          this.material()?.itemId !== material.itemId ||
          !this.material()?.owned ||
          after.board.round !== state.board.round ||
          after.setId !== state.setId
        )
          break;
      }
    } catch (error) {
      await this.recover(error);
    } finally {
      this.busy = false;
      this.stop();
      if (change) await this.openPicker();
    }
  }

  async claim(): Promise<void> {
    if (
      this.busy ||
      this.shell.dialogOpen ||
      this.shell.disposed ||
      !this.state?.activity.open ||
      (!this.state.board.complete && !this.state.canClaimMileage)
    )
      return;
    this.busy = true;
    this.updateButtons();
    const mode = this.state.board.complete ? "board" : "mileage";
    try {
      await this.apply(await this.api.claim(mode), mode);
    } catch (error) {
      await this.recover(error);
    } finally {
      this.busy = false;
      this.updateButtons();
    }
  }

  private async openPacks(): Promise<void> {
    if (
      this.busy ||
      this.shell.dialogOpen ||
      this.shell.disposed ||
      !this.state?.activity.open ||
      !this.state.packs.length
    )
      return;
    await this.shell.packs(this.state.packs, this.pictures, () => {
      void this.load();
    });
  }

  async openPicker(): Promise<void> {
    if (
      this.busy ||
      this.shell.dialogOpen ||
      this.shell.disposed ||
      !this.state?.activity.open ||
      !this.state.canSelect
    )
      return;
    const choice = await this.dialogs.show({ kind: "choose", state: this.state });
    if (typeof choice === "number") await this.select(choice);
  }

  async select(setId: number): Promise<void> {
    if (
      this.busy ||
      this.shell.dialogOpen ||
      this.shell.disposed ||
      !this.state?.activity.open ||
      !this.state.canSelect
    )
      return;
    const selected = this.state.sets.find((set) => set.id === setId);
    if (!selected) return;
    this.busy = true;
    this.updateButtons();
    try {
      if ((await this.dialogs.show({ kind: "select", set: selected })) !== "ok" || this.shell.disposed)
        return;
      const next = (await this.api.select(setId)).bingo;
      this.warnedRound = `${next.eventId}:${next.setId}:${next.board.round}`;
      this.render(next);
    } catch (error) {
      await this.recover(error);
    } finally {
      this.busy = false;
      this.updateButtons();
    }
  }

  close(): void {
    if (this.shell.disposed) return;
    this.dispose();
    this.options.onClose();
  }

  dispose(): void {
    if (this.shell.disposed) return;
    this.running = false;
    this.cancelDelay?.();
    if (this.lights !== undefined) window.clearInterval(this.lights);
    if (this.effectFrame) cancelAnimationFrame(this.effectFrame);
    this.panels?.dispose();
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
  void loadLayoutArt(
    options.library,
    ["stage_/mqShop", "stage_/mainMenu", "stage_/common"],
    ["common_icon_koin", "common_icon_cash", "limitedGacha_01"],
  )
    .then((art) => {
      if (!view.shell.disposed) view.shell.applyArt(art);
    })
    .catch(() => undefined);
  void view.load();
  return { close: () => view.dispose() };
}
