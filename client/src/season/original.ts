import { PlayPanels } from "./play-panel";
import { ma } from "../generated/formats.js";
import { tr } from "../i18n/locale";
import { ItemIcons, type RewardLike } from "../menus/item-icons";
import type { BrowserAccountSession } from "../account/browser-session";
import {
  BmlCanvas,
  STAGE,
  loadBmlShared,
  releaseBmlShared,
  type BmlHooks,
  type BmlButton,
  type BmlShared,
} from "../ui/bml-canvas";
import {
  attribute as attr,
  nodeName,
  mapTree,
  loadBml,
  loadStrings,
  withAttributes,
  wrapText,
  type Node,
  type Rect,
  type BmlLibrary,
} from "../ui/bml-kit";
import { myRoomHudTextRender } from "../ui/my-room-hud";
import { popupLayer, trapPopupKeys, showGameToast, type PopupLayer } from "../ui/game-popups";

export { attr, nodeName, STAGE, type Node, type Rect, type BmlHooks };
export const common = "stage_/common";
export function named(tree: Node, name: string): Node {
  const child = find(tree, name);
  if (!child) throw Error("客户端窗口缺少控件 " + name);
  return child;
}
export function find(tree: Node, name: string): Node | undefined {
  if (nodeName(tree) === name) return tree;
  for (const child of tree.children) {
    const result = find(child, name);
    if (result) return result;
  }
}
export function btn(
  label: string,
  activate: () => void,
  disabled = false,
  selected = false,
  key?: string,
): BmlButton {
  return { activate, disabled, selected, key, label: tr(label) };
}
export function offset(rect: Rect, x: number, y: number, width = rect.width, height = rect.height): Rect {
  return { x: rect.x + x, y: rect.y + y, width, height };
}
export function inside(rect: Rect, point?: { x: number; y: number }) {
  return (
    !!point &&
    point.x >= rect.x &&
    point.y >= rect.y &&
    point.x < rect.x + rect.width &&
    point.y < rect.y + rect.height
  );
}
export function goodsText(items: readonly { name: string; count: number; days?: number }[]) {
  return items
    .map((i) => i.name + (i.days ? "（" + i.days + "天）" : "") + (i.count > 1 ? " ×" + i.count : ""))
    .join("、");
}
type WindowData = { root: Node; folder: string; strings: Map<string, string> };
const pathParts = (key: string) =>
  [key.slice(0, key.lastIndexOf("/")), key.slice(key.lastIndexOf("/") + 1)] as const;
const loaded = new WeakMap<BmlLibrary, Map<string, Promise<WindowData>>>();
/** Use the definition, local string bag and close button of the mounted client build.
 * ma follows setCloseButton, including BigCaptionDialog and folder-specific variants. */
export function windowData(library: BmlLibrary, key: string, bag?: string) {
  const cache = loaded.get(library) ?? new Map<string, Promise<WindowData>>();
  loaded.set(library, cache);
  const id = key + "|" + (bag ?? "");
  let promise = cache.get(id);
  if (!promise) {
    promise = (async () => {
      const [folder, file] = pathParts(key);
      const name = folder.split("/").at(-1)!;
      const candidates = bag
        ? [bag]
        : [
            name + "_stringBag",
            file.split("@")[0] + "_stringBag",
            "stage_stringBag",
            "dialog_stringBag",
            "stringBag",
          ];
      const localized = candidates.find((x) => library.canonicalCandidates(folder + "/" + x + ".bml").length);
      const [raw, strings] = await Promise.all([
        loadBml(library, folder, file),
        localized ? loadStrings(library, folder, localized) : new Map<string, string>(),
      ]);
      const captions: Node[] = [];
      const root = mapTree(raw, (entry) => {
        const changes: Record<string, string | undefined> = {};
        if (entry.name === "TextButton") {
          const focus =
            /^#sb\((ok|yes)\)$/i.test(attr(entry, "text") ?? "") || /^ok(Button)?$/i.test(nodeName(entry));
          if (focus || !attr(entry, "frame"))
            changes.frame = focus ? "DefaultFocusedButton" : "DefaultStaticButton";
          if (!attr(entry, "textColor")) changes.textColor = focus ? "white" : "black";
        }
        if (attr(entry, "leftTopWH") === "fullscreen") {
          changes.leftTopWH = undefined;
          changes.windowRect = "fullscreen";
        }
        if (attr(entry, "windowSize") === "fullwidth fullheight") {
          changes.windowSize = undefined;
          changes.windowRect = "fullscreen";
        }
        const client = attr(entry, "clientRect");
        if (client && !attr(entry, "frame")) {
          changes.windowRect = client;
          changes.clientRect = undefined;
        }
        // The client assigns natural image size to implicit ImageBoards.
        if (
          entry.name === "ImageBoard" &&
          attr(entry, "image") &&
          !entry.attributes.some((a) =>
            /^(?:clientSize|clientRect|leftTopTex|windowRect|windowSize|leftTopWH)$/.test(a.name),
          )
        ) {
          changes.leftTopTex = "0 0";
        }
        const series = attr(entry, "autoLoadNoDisable") ?? attr(entry, "autoImage");
        if (series) changes.autoLoadImage = series;
        const fixed = Object.keys(changes).length ? withAttributes(entry, changes) : entry;
        return fixed;
      });
      const visit = (node: Node) => {
        if (attr(node, "setCloseButton")) captions.push(node);
        node.children.forEach(visit);
      };
      visit(root);
      for (const caption of captions) {
        const close = (await ma(library, caption, folder)) as Node | undefined;
        if (close) caption.children.push(withAttributes(close, { seasonClose: "true" }));
      }
      return { root, strings, folder };
    })();
    cache.set(id, promise);
    promise.catch(() => cache.delete(id));
  }
  return promise;
}
export type Windows = Record<string, string | [string, string]>;
type OriginalOptions = {
  root: HTMLElement;
  library: BmlLibrary;
  session?: BrowserAccountSession;
  embedded?: boolean;
  title: string;
  windows: Windows;
  folders?: string[];
  bags?: [string, string][];
  paint: (ui: Original) => void;
  cancel: () => void;
  play?: () => void;
  key?: (e: KeyboardEvent) => void;
  wheel?: (step: number, point: { x: number; y: number }) => void;
};
let fonts = 0;
export class Original {
  readonly c: BmlCanvas;
  private readonly panels: PlayPanels;
  readonly icons: ItemIcons;
  private readonly layer?: PopupLayer;
  private readonly unlock: () => void;
  private base: Map<string, string>;
  private tip?: string;
  private pending = 0;
  private constructor(
    readonly options: OriginalOptions,
    readonly data: Record<string, WindowData>,
    shared: BmlShared,
  ) {
    const { root, library, session } = options;
    this.panels = new PlayPanels(library, () => this.queue());
    this.base = shared.strings;
    if (!options.embedded) this.layer = popupLayer(root, { zIndex: 9900 });
    this.c = new BmlCanvas({
      root: this.layer?.element ?? root,
      shared,
      label: options.title,
      folders: [...(options.folders ?? []), common],
      paint: () => {
        this.panels.begin();
        this.tip = undefined;
        options.paint(this);
        if (this.tip) this.drawTip(this.tip);
      },
      onWheel: (e, point) => options.wheel?.(Math.sign(e.deltaY), point),
    });
    this.c.canvas.addEventListener("pointermove", () => this.queue());
    this.c.canvas.addEventListener("pointerleave", () => {
      this.c.pointer = undefined;
      this.queue();
    });
    this.icons = new ItemIcons(library, session, () => this.queue());
    if (options.embedded) {
      this.c.element.dataset.uiLayer = "stage";
      this.c.element.setAttribute("role", "region");
      this.c.element.removeAttribute("aria-modal");
      this.unlock = () => {};
    } else {
      this.unlock = trapPopupKeys(this.c.element, { cancel: options.cancel, key: options.key });
      this.c.focus();
    }
  }
  static async load(options: OriginalOptions) {
    const data: Record<string, WindowData> = {};
    await Promise.all(
      Object.entries(options.windows).map(async ([id, key]) => {
        data[id] = await (typeof key === "string"
          ? windowData(options.library, key)
          : windowData(options.library, ...key));
      }),
    );
    const shared = await loadBmlShared(options.library, "KartSim Original " + ++fonts, options.bags ?? []);
    for (const [key, d] of Object.entries(data))
      data[key] = { ...d, strings: new Map([...shared.strings, ...d.strings]) };
    return new Original(options, data, shared);
  }
  async add(id: string, key: string, bag?: string) {
    const data = await windowData(this.options.library, key, bag);
    this.data[id] = { ...data, strings: new Map([...this.base, ...data.strings]) };
  }
  get ctx() {
    return this.c.context;
  }
  get pointer() {
    return this.c.pointer;
  }
  render() {
    this.c.render();
  }
  queue() {
    if (!this.pending && !this.c.isDisposed)
      this.pending = requestAnimationFrame(() => {
        this.pending = 0;
        this.render();
      });
  }
  dispose() {
    cancelAnimationFrame(this.pending);
    this.unlock();
    this.panels.dispose();
    this.icons.dispose();
    this.c.dispose();
    this.layer?.dispose();
    releaseBmlShared(this.c.shared);
  }
  toast(message: string) {
    showGameToast(message, 2900, this.options);
  }
  root(id: string) {
    return this.data[id]!.root;
  }
  string(id: string, key: string) {
    return tr(this.data[id]!.strings.get(key) ?? "");
  }
  image(texture: string, r: Rect, source?: string) {
    const draw = () => {
      const image = this.c.texture(texture);
      if (image) this.c.drawImage(image, r);
    };
    if (source) this.c.inFolder(this.data[source]?.folder ?? source, draw);
    else draw();
  }
  draw(id: string, hooks: BmlHooks = {}, parent = STAGE, subtree?: Node, prefix = id) {
    const { root, folder, strings } = this.data[id]!;
    const prev = this.c.shared.strings;
    this.c.shared.strings = strings;
    try {
      this.c.inFolder(folder, () =>
        this.c.drawTree(subtree ?? root, parent, {
          ...hooks,
          button: (n, name) => {
            const close = !!attr(n, "seasonClose");
            const b = close ? btn("关闭", this.options.cancel) : hooks.button?.(n, name);
            if (!b) return;
            return {
              ...b,
              key: prefix + "." + (close ? "captionClose" : (b.key ?? name)),
              activate: () => {
                this.options.play?.();
                b.activate();
              },
            };
          },
          draw: (n, name, rect) => {
            if (hooks.draw?.(n, name, rect)) return true;
            if (n.name === "Play1SPanel") {
              this.panels.show(this.ctx, folder, n, rect);
              return true;
            }
            if (n.name === "CharPanel") {
              const text = hooks.label?.(n, name);
              if (text) this.digits(n, text, rect);
              return true;
            }
            if (n.name === "Label" && attr(n, "autoWrap") === "true" && rect.height > 30) {
              const raw = attr(n, "text") ?? "";
              const given = hooks.label?.(n, name);
              if (given === null) return;
              const text = given ?? raw.replace(/#sb\(([^)]+)\)/g, (_, k) => this.string(id, k));
              if (text && !text.includes("[color:")) {
                this.label(n, text, rect, true);
                return true;
              }
            }
          },
        }),
      );
    } finally {
      this.c.shared.strings = prev;
    }
  }
  label(n: Node, text: string, rect: Rect, wrap = false) {
    if (!text) return;
    const { size } = myRoomHudTextRender(attr(n, "textRender"));
    if (wrap) {
      this.ctx.save();
      this.ctx.font = `${size}px "${this.c.shared.fontFamily}"`;
      text = wrapText(this.ctx, text, rect.width).join("|");
      this.ctx.restore();
    }
    this.c.drawLabel(n, text, rect);
  }
  digits(n: Node, text: string, r: Rect) {
    const sprite = this.c.texture(attr(n, "texture"));
    if (!sprite) return;
    const [w, h] = (attr(n, "fontSize") ?? "").split(/\s+/).map(Number) as [number, number];
    const [x, y] = (attr(n, "fontPos") ?? "0 0").split(/\s+/).map(Number) as [number, number];
    const chars = attr(n, "fontStr") ?? "0123456789";
    if (!w || !h) return;
    const step = w + Number(attr(n, "spaceOffset") ?? 0),
      width = step * (text.length - 1) + w;
    let left =
      r.x +
      (attr(n, "rightAlign") === "true"
        ? r.width - width
        : attr(n, "centerAlign") === "true"
          ? (r.width - width) / 2
          : 0);
    const columns = Math.max(1, Math.floor((sprite.width - x) / w));
    for (const ch of text) {
      const index = chars.indexOf(ch);
      if (index >= 0)
        this.ctx.drawImage(
          sprite,
          x + (index % columns) * w,
          y + Math.floor(index / columns) * h,
          w,
          h,
          left,
          r.y,
          w,
          h,
        );
      left += step;
    }
  }
  scroll(
    r: Rect,
    value: number,
    max: number,
    rows: number,
    change: (value: number) => void,
    style = "Default",
  ) {
    if (max <= 0) return;
    this.c.drawFrame(style + "VerticalScrollArea", 0, r);
    const height = Math.max(16, Math.floor((r.height * rows) / (rows + max)));
    const thumb = offset(r, 0, Math.floor((value * (r.height - height)) / max), r.width, height);
    this.c.drawFrame(style + "VerticalScrollButton", this.c.state("scroll"), thumb);
    this.c.addButton("scroll", r, "滚动", () => {
      if (this.pointer)
        change(
          Math.max(
            0,
            Math.min(max, Math.round(((this.pointer.y - r.y - height / 2) * max) / (r.height - height))),
          ),
        );
    });
  }
  clip(r: Rect, draw: () => void) {
    const c = this.ctx;
    c.save();
    c.beginPath();
    c.rect(r.x, r.y, r.width, r.height);
    c.clip();
    try {
      draw();
    } finally {
      c.restore();
    }
  }
  item(
    item: (RewardLike & { name: string; count: number; days?: number }) | undefined,
    r: Rect,
    title?: string,
  ) {
    if (!item) return;
    const icon = this.icons.icon(item);
    if (icon) this.c.drawFitted(icon.image, r, 1.8);
    this.tooltip(r, title ?? goodsText([item]));
  }
  tooltip(r: Rect, text: string) {
    if (inside(r, this.pointer) && text) this.tip = text;
  }
  modal() {
    this.c.modal();
    this.tip = undefined;
  }
  private drawTip(text: string) {
    if (!this.pointer) return;
    const ctx = this.ctx;
    ctx.save();
    ctx.font = `14px "${this.c.shared.fontFamily}"`;
    const lines = wrapText(ctx, text, 340);
    const width = Math.ceil(Math.max(...lines.map((x) => ctx.measureText(x).width))) + 24;
    const height = 18 + lines.length * 20;
    const r = {
      x: Math.min(1595 - width, this.pointer.x + 14),
      y: Math.min(895 - height, this.pointer.y + 16),
      width,
      height,
    };
    this.c.drawFrame("DefaultTooltip", 0, r);
    this.c.drawRich(
      lines.join("|"),
      { ...r, x: r.x + 12, width: width - 24 },
      { size: 14, color: "white", align: "left", verticalAlign: "center" },
    );
    ctx.restore();
  }
}
