// The windows that the web client draws out of the original's own descriptions (BML): every control with its place, pictures, words
// and colours, as BmlCanvas lays them out, for Easel.Tree of the native client. garage.js does the same for the garage's windows.
import { BmlCanvas, STAGE, loadBmlShared } from "@game/ui/bml-canvas.ts";
import { attribute, nodeName } from "@game/ui/bml-kit.ts";
import { myRoomHudColor, myRoomHudTextRender } from "@game/ui/my-room-hud.ts";
import { windowData } from "@game/season/original.ts";

export const post = (where, body) => fetch(`/out/${where}`, { method: "POST", body });
export const plain = map => Object.fromEntries(map ?? []);
export const spell = name => name.replace(/[^\w@-]/g, letter => `~${letter.codePointAt(0).toString(16)}`);
const pause = ms => new Promise(done => setTimeout(done, ms));

/** `wanted`: name -> { key, bag, folders, change(root), more: pictures that no control names }. Posts the pictures as picture/<prefix><name> and answers trees, frames and what is missing. */
export async function writeTrees(library, wanted, prefix, frameNames = []) {
  const shared = await loadBmlShared(library, "KartSim Exported", []), out = {}, pictures = new Map(), frames = new Map(), missing = [];
  const root = document.body.appendChild(document.createElement("div"));
  Object.assign(root.style, { position: "absolute", width: "1600px", height: "900px" });
  const numbers = text => text?.trim().split(/\s+/).map(Number);
  const colour = text => text && [text, myRoomHudColor(text)][1];
  for (const [id, { key, bag, folders = [], change, more = [] }] of Object.entries(wanted)) {
    const data = await windowData(library, key, bag), strings = new Map([...shared.strings, ...data.strings]);
    const tree = change ? await change(data.root) : data.root;
    const canvas = new BmlCanvas({ root, shared, label: id, folders: [data.folder, ...folders], paint() {} });
    const picture = name => { const image = canvas.texture(name); if (image) pictures.set(name, image); return image ? name : undefined; };
    const write = (node, parent) => {
      if (node.name === "Skip" || node.name === "StringBag") return;
      const at = canvas.layout(node, parent), frame = attribute(node, "frame") ?? (node.name === "TextButton" ? "TextButton" : undefined);
      const states = shared.frames.get(frame), inner = states && frame !== "HSection" && frame !== "VSection"
        ? { x: at.x + states[0].left.width, y: at.y + states[0].caption.height, width: at.width - states[0].left.width - states[0].right.width, height: at.height - states[0].caption.height - states[0].bottom.height } : at;
      if (states) frames.set(frame, states);
      const series = attribute(node, "autoLoadImage") ?? attribute(node, "autoLoadImageBoard"), said = attribute(node, node.name === "CaptionWindow" ? "caption" : "text");
      const text = said?.replace(/#sb\(([^)]+)\)/g, (_, name) => strings.get(name) ?? ""), render = myRoomHudTextRender(attribute(node, "textRender"));
      const one = { kind: node.name, name: nodeName(node) || undefined, at: [at.x, at.y, at.width, at.height], frame: states ? frame : undefined, hidden: attribute(node, "visible") === "false" || undefined,
        series: series ? [1, 2, 3, 4].map(state => picture(series.replace(/(@zz)?$/, `${state}$1`)) ?? null) : undefined, picture: series ? undefined : picture(attribute(node, "image") ?? attribute(node, "texture")), uv: numbers(attribute(node, "uvRect")),
        color: colour(attribute(node, "color")), text: /[\uac00-\ud7a3]/.test(text ?? "") ? undefined : text, size: render.size, stroke: render.stroke || undefined, align: attribute(node, "textAlign"), wrap: attribute(node, "autoWrap") === "true" || undefined,
        colors: ["textColor", "overTextColor", "clickedTextColor", "disabledTextColor"].map(name => colour(attribute(node, name)) ?? null), rim: colour(attribute(node, "textColor2")), font: numbers(attribute(node, "fontSize")), letters: attribute(node, "fontStr"),
        space: Number(attribute(node, "spaceOffset") ?? attribute(node, "lineGap") ?? 0) || undefined, right: attribute(node, "rightAlign") === "true" || undefined, middle: attribute(node, "centerAlign") === "true" || undefined, shift: numbers(attribute(node, "stringPos") ?? attribute(node, "captionPos")),
        margin: numbers(attribute(node, "alignMargin")), columns: Number(attribute(node, "alignSize")) || undefined, turn: node.name === "Graduation" ? Number(attribute(node, "defaultVal") ?? 0) : undefined };
      if (one.colors.every(color => !color)) delete one.colors;
      const parts = node.children.map(child => write(child, inner)).filter(Boolean);
      if (parts.length) one.parts = parts;
      return one;
    };
    // The pictures are read when they are first asked for, and the places follow from their sizes.
    const all = () => { write(tree, STAGE); more.forEach(picture); };
    all();
    for (let i = 0, last = -1; i < 60 && (last !== pictures.size || i < 6); i++) { last = pictures.size; await pause(200); all(); }
    for (const name of more) if (!pictures.has(name)) missing.push(`${id}: ${name}`);
    out[id] = write(tree, STAGE);
    out[id].strings = plain([...data.strings].filter(([, text]) => !/[\uac00-\ud7a3]/.test(text)));
  }
  for (const name of frameNames) if (shared.frames.has(name)) frames.set(name, shared.frames.get(name)); else missing.push(name);
  for (const [name, image] of pictures) await post(`picture/${prefix}${spell(name)}`, await new Promise(done => image.toBlob(done, "image/png")));
  for (const texture of new Set([...frames.values()].flat().map(frame => frame.texture).filter(Boolean))) await post(`picture/${prefix}frame-${texture}`, await library.canonicalCandidates(`gui_/monocoque/${texture}.png`)[0].bytes());
  return { trees: out, frames: plain(frames), missing, base: plain(shared.strings) };
}

/**
 * `trees`: by name { root, strings, folders }; `more`: pictures by tree that no control names; `always`: frames of the same kind. Posts the
 * pictures as w-(name) and gives { trees, frames, file }. With `apart` a picture whose name another window has for a different one is
 * called (tree).(name). A tree with `push` (m4 of formats.js) is one the web client's common window draws: its buttons' frames and the usual size of letters.
 */
export async function layTrees(library, shared, trees, more, always, apart = false) {
  const root = document.body.appendChild(document.createElement("div")), out = {}, pictures = new Map(), frames = new Map(), looks = new Map();
  Object.assign(root.style, { position: "absolute", width: "1600px", height: "900px" });
  const numbers = text => text?.trim().split(/\s+/).map(Number);
  const colour = text => text && [text, myRoomHudColor(text)][1];
  for (const [id, tree] of Object.entries(trees)) {
    const canvas = new BmlCanvas({ root, shared, label: id, folders: tree.folders, paint() {} });
    const picture = name => {
      const image = canvas.texture(name);
      if (!image) return undefined;
      if (apart && !looks.has(image)) looks.set(image, image.toDataURL());
      const own = apart && pictures.has(name) && looks.get(pictures.get(name)) !== looks.get(image) ? `${id}.${name}` : name;
      pictures.set(own, image);
      return own;
    };
    const write = (node, parent) => {
      if (node.name === "Skip" || node.name === "StringBag") return;
      let at;
      try { at = canvas.layout(node, parent); } catch { return; }  // the web client leaves out what it cannot place
      const push = node.name === "TextButton" ? tree.push?.(node) : undefined, frame = push?.frameName ?? attribute(node, "frame") ?? (node.name === "TextButton" ? "TextButton" : undefined);
      const states = shared.frames.get(frame), inner = states && frame !== "HSection" && frame !== "VSection"
        ? { x: at.x + states[0].left.width, y: at.y + states[0].caption.height, width: at.width - states[0].left.width - states[0].right.width, height: at.height - states[0].caption.height - states[0].bottom.height } : at;
      if (states) frames.set(frame, states);
      const series = attribute(node, "autoLoadImage") ?? attribute(node, "autoLoadImageBoard"), said = attribute(node, node.name === "CaptionWindow" ? "caption" : "text");
      const text = said?.replace(/#sb\(([^)]+)\)/g, (_, key) => tree.strings.get(key) ?? ""), told = attribute(node, "textRender"), render = myRoomHudTextRender(tree.push && !/\d/.test(told ?? "") ? (told ?? "") + "16" : told);
      const one = { kind: node.name, name: nodeName(node) || undefined, at: [at.x, at.y, at.width, at.height], frame: states ? frame : undefined, hidden: attribute(node, "visible") === "false" || undefined,
        series: series ? [1, 2, 3, 4].map(state => picture(series.replace(/(@zz)?$/, `${state}$1`)) ?? null) : undefined, picture: series ? undefined : picture(attribute(node, "image") ?? attribute(node, "texture")), uv: numbers(attribute(node, "uvRect")),
        color: colour(attribute(node, "color")), text: /[\uac00-\ud7a3]/.test(text ?? "") ? undefined : text, size: render.size, stroke: render.stroke || undefined, align: attribute(node, "textAlign"), wrap: attribute(node, "autoWrap") === "true" || undefined,
        colors: ["textColor", "overTextColor", "clickedTextColor", "disabledTextColor"].map((name, state) => push?.states[state].textColor ?? colour(attribute(node, name)) ?? null), rim: colour(attribute(node, "textColor2")), font: numbers(attribute(node, "fontSize")), letters: attribute(node, "fontStr"),
        space: Number(attribute(node, "spaceOffset") ?? attribute(node, "lineGap") ?? 0) || undefined, right: attribute(node, "rightAlign") === "true" || undefined, middle: attribute(node, "centerAlign") === "true" || undefined, shift: numbers(attribute(node, "stringPos") ?? attribute(node, "captionPos")),
        margin: numbers(attribute(node, "alignMargin")), columns: Number(attribute(node, "alignSize")) || undefined, closes: attribute(node, "seasonClose") ? true : undefined };
      if (one.colors.every(color => !color)) delete one.colors;
      const parts = node.children.map(child => write(child, inner)).filter(Boolean);
      if (parts.length) one.parts = parts;
      return one;
    };
    // The pictures are read when they are first asked for, and the places follow from their sizes.
    write(tree.root, STAGE);
    for (let i = 0, last = -1; i < 60 && (last !== pictures.size || i < 8); i++) { last = pictures.size; await new Promise(done => setTimeout(done, 250)); write(tree.root, STAGE); }
    out[id] = write(tree.root, STAGE);
    out[id].strings = plain([...tree.strings].filter(([key]) => !shared.strings.has(key)));
    for (const name of more[id] ?? []) for (let i = 0; i < 40 && !picture(name); i++) await new Promise(done => setTimeout(done, 100));
    canvas.dispose();
  }
  for (const name of always) if (shared.frames.has(name)) frames.set(name, shared.frames.get(name));
  for (const [name, image] of pictures) await post(`picture/w-${spell(name)}`, await new Promise(done => image.toBlob(done, "image/png")));
  const file = async (name, path) => post(`picture/w-${name}`, await library.canonicalCandidates(path)[0].bytes());
  for (const texture of new Set([...frames.values()].flat().map(frame => frame.texture).filter(Boolean))) await file(`frame-${texture}`, `gui_/monocoque/${texture}.png`);
  return { trees: out, frames, file };
}
