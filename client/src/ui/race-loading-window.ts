import { m9, T, V0, x1 } from "../generated/formats.js";
import { tr } from "../i18n/locale";
import type { BmlLibrary, Node, Rect } from "./bml-kit";
import { decodeMenuArt, MAIN_MENU_FONT_FAMILY } from "./main-menu-view";
import { myRoomHudColor, myRoomHudTextRender, readMyRoomStringBag } from "./my-room-hud";
import { loadingArt } from "./season-art";

const folder = "zeta_/cn/loading/";
const stage = { x: 0, y: 0, width: 1600, height: 900 };
const attribute = (node: Node, name: string) => T(node, name) as string | undefined;
type Texture = Awaited<ReturnType<typeof decodeMenuArt>>;
type Layout = { root: Node; strings: Map<string, string>; logo: Texture };
const layouts = new WeakMap<BmlLibrary, Promise<Layout>>();

/** The full-screen loading definition and its string bag ship as XML in DataPack4. */
async function layout(library: BmlLibrary): Promise<Layout> {
  const cached = layouts.get(library);
  if (cached) return cached;
  const xml = async (file: string) =>
    x1(await library.canonicalCandidates(folder + file + ".xml")[0]!.bytes()).root as Node;
  const next = Promise.all([
    xml("loading_window"),
    xml("loading_stringBag"),
    decodeMenuArt(library.canonicalCandidates(folder + "logo.png")[0]!),
  ]).then(([root, bag, logo]) => ({ root, strings: readMyRoomStringBag(bag), logo }));
  layouts.set(library, next);
  next.catch(() => layouts.delete(library));
  return next;
}

export function paintLoadingWindow(context: CanvasRenderingContext2D, ui: Layout, progress?: string): void {
  context.save();
  try {
    context.scale(context.canvas.width / stage.width, context.canvas.height / stage.height);
    for (const child of ui.root.children) {
      if (attribute(child, "visible") === "false") continue;
      if (attribute(child, "texture") === "logo") {
        const r = V0(child, stage, undefined, ui.logo) as Rect;
        context.drawImage(ui.logo.image, r.x, r.y, r.width, r.height);
      }
      if (child.name !== "Label") continue;
      const key = /^#sb\(([^)]+)\)$/.exec(attribute(child, "text") ?? "")?.[1];
      const text = progress ?? tr((key && ui.strings.get(key)) || "游戏即将开始，稍等一下哦~。");
      const rect = V0(child, stage) as Rect;
      const render = myRoomHudTextRender(attribute(child, "textRender"));
      m9(context, text, rect, {
        ...render,
        family: MAIN_MENU_FONT_FAMILY,
        kind: "label",
        color: myRoomHudColor(attribute(child, "textColor")),
        strokeColor: myRoomHudColor(attribute(child, "textColor2"), "black"),
        align: attribute(child, "textAlign") === "right" ? "right" : "left",
        verticalAlign: "top",
      });
    }
  } finally {
    context.restore();
  }
}

export async function raceWindow(library: BmlLibrary) {
  if (!library.canonicalCandidates(folder + "loading_window.xml").length) return;
  const ui = await layout(library);
  return (ctx: CanvasRenderingContext2D, progress?: string) => paintLoadingWindow(ctx, ui, progress);
}

/** A single-player race can finish loading before its art. Never change the
 * live DOM until the caller has checked the current loading generation. */
export async function singleRaceWindow(library: BmlLibrary, root: HTMLElement) {
  const name = loadingArt(Date.now(), root.clientWidth || stage.width);
  const file = library.canonicalCandidates(folder + name + ".png")[0];
  if (!file) return;
  const [paint, image] = await Promise.all([raceWindow(library), decodeMenuArt(file)]);
  if (!paint) return;
  const canvas = root.ownerDocument.createElement("canvas");
  canvas.className = "multiplayer-loading-board";
  canvas.setAttribute("aria-hidden", "true");
  canvas.width = image.width;
  canvas.height = image.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.drawImage(image.image, 0, 0);
  paint(ctx);
  return canvas;
}
