// What a kart has besides its model: the picture of its shadow, its lamps and its exhaust pipes (web client: vehicle.js
// classes fr, s6, rv).
import { DataTexture, LinearFilter, NearestFilter } from "three";
import { J5, T, p2, s2 } from "@game/generated/formats.js";

const LAMP = 1.9837, pictures = new Map();

/** One picture of the game's shared effects. `change` turns its pixels into others. */
async function picture(file, magFilter = LinearFilter, change = pixels => pixels) {
  const { pixels, width, height } = await p2(await file.bytes()), texture = new DataTexture(change(pixels), width, height);
  Object.assign(texture, { name: file.virtualPath, flipY: false, minFilter: LinearFilter, magFilter });
  return texture;
}

async function shared(library, path, filter) {
  if (!pictures.has(path)) {
    const files = library.exactCanonicalCandidates(path);
    if (files.length !== 1) throw Error(`${files.length} files ${path}`);
    pictures.set(path, path.endsWith(".png") ? await picture(files[0], filter) : s2(await files[0].bytes()));
  }
  return pictures.get(path);
}

/** The normals of the first toon part below a node. */
function normals(node) {
  for (const { value } of node.children) {
    if (value.className === "ReToonRigid") return value.geometry.value.normals;
    const found = value.children ? normals(value) : [];
    if (found.length) return found;
  }
  return [];
}

export async function around({ library }, asset, pack, indexOf) {
  const { visual, imported } = asset, { nodes, bySource } = imported.scene, kart = J5(imported.model), lamps = [], exhausts = [];
  const file = asset.resources.find(["shadow.png"]);
  const shadow = file ? { node: indexOf.get(bySource.get(kart)), rectangle: [...kart.simpleShadow], texture: pack.texture(await picture(file, LinearFilter, pixels => {
    const out = new Uint8Array(pixels.length);
    for (let at = 0; at < out.length; at += 4) out.set([34, 34, 34, (255 - pixels[at + 1] >> 4) * 17], at);
    return out;
  })) } : { node: -1, rectangle: [] };

  const type = visual.lampFlareType || "default";
  if (type !== "none") {
    const table = await shared(library, `effect/lampFlare/${type}/lampFlare.bml`);
    for (let slot = 0; slot < 4; slot++) {
      const node = nodes.get(visual.attachments[12 + slot]);
      if (!node) continue;
      const row = table.children.find(child => child.name === `lampFlare${slot}`), name = T(row, "texture");
      const seen = normals(node.source), from = name.toLowerCase() === "back" ? [[0, 1, 0]] : seen.length ? [seen[0], seen.at(-1), seen[seen.length >> 1]] : [[0, -1, 0]];
      lamps.push({ node: indexOf.get(node.object), slot, texture: pack.texture(await shared(library, `effect/lampFlare/${type}/${name}.png`)), size: LAMP,
        blink: T(row, "isBlink") === "on", lit: T(row, "isLitUp") === "on", onMs: Number(T(row, "onTick") ?? 0), offMs: Number(T(row, "offTick") ?? 0),
        normals: [0, 1, 2].flatMap(at => [...from[at % from.length]]) });
    }
  }

  // The pipes' places are only added up, without their parents' turns, as the web client does; they belong to node 1.
  const scene = imported.renderScene.object;
  if (indexOf.get(scene) !== 1) throw Error("the kart's scene is not its first node");
  for (const name of visual.attachments.slice(0, 2)) {
    const node = nodes.get(name);
    if (!node || Object.values(node.source.transform.translation).slice(0, 3).every(value => value === 0)) continue;
    const place = [0, 0, 0];
    for (let object = node.object; object !== scene; object = object.parent) for (const axis of [0, 1, 2]) place[axis] += object.matrix.elements[12 + axis];
    exhausts.push(...place);
  }
  return { shadow, lamps, exhausts, smoke: exhausts.length ? pack.texture(await shared(library, "effect/exhaust/exhaust.png", NearestFilter)) : -1 };
}
