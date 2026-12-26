// What the exporters of 2D pages share: pictures sent once by name, covers of the screen, pages laid out by the web client's own code.
import { T as attribute, l5 as place, ga as characters, V0 as rectangle, E9 as innerRectangle, C9 as paintFrame } from "@game/generated/formats.js";
import { WebGLRenderer, NoToneMapping, Matrix4, Vector4 } from "three";

export const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
export const png = ({ width, height, pixels }) => {
  const canvas = new OffscreenCanvas(width, height);
  canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(pixels), width, height), 0, 0);
  return canvas.convertToBlob({ type: "image/png" });
};
export const box = at => at && [at.left, at.top, at.right - at.left, at.bottom - at.top];
export const failed = {}, sizes = {};
export async function picture(name, image) {
  if (sizes[name]) return;
  sizes[name] = [image.width, image.height];
  await post(`picture/${name}`, await png(image));
}

// ---- covers of the screen: every piece's corners on the stage, its picture's place and strength, each 40 ms of the play
export async function cover(name, roots, draw, durationMs, odd) {
  const renderer = new WebGLRenderer({ canvas: new OffscreenCanvas(1600, 900), antialias: true }), STEP = 40;
  renderer.toneMapping = NoToneMapping; renderer.autoClear = false; renderer.setSize(1600, 900, false);
  const pieces = new Map(), frames = [], pictures = [], view = new Vector4(), matrix = new Matrix4(), corner = new Vector4();
  let now;
  for (const root of roots) root.traverse(mesh => {
    if (!mesh.isMesh) return;
    if (mesh.material.defines?.BAKED_NODES !== undefined || mesh.geometry.morphAttributes.position?.length) throw Error(`${name}: ${mesh.name} moves in its own way`);
    mesh.onBeforeRender = (_, scene, camera) => {
      const { uniforms: u, blendDst } = mesh.material, { position, uv } = mesh.geometry.attributes;
      if (!pieces.has(mesh)) {
        // Several pieces share their corners; each draws a part of them.
        const { drawRange: { start, count }, groups, index } = mesh.geometry;
        if (groups.length > 1) throw Error(`${name}: ${mesh.name} has ${groups.length} groups`);
        const drawn = Array.from(index.array.slice(start, start + count)), used = [...new Set(drawn)];
        pieces.set(mesh, { count: used.length, used, add: blendDst === 201, deep: mesh.material.depthWrite, index: drawn.map(corner => used.indexOf(corner)), moves: u.uvControllerEnabled.value !== 0 });
      }
      const { used, count } = pieces.get(mesh);
      let depth = 0;
      // A test that only what is not there at all fails changes nothing in what is blended.
      const plain = u.textureOperation.value === 1 && !(u.alphaTestEnabled.value && u.alphaReference.value) && u.lightFactor.value === 1;
      if (!plain && !odd) throw Error(`${name}: ${mesh.name} is coloured in its own way`);
      const { primaryColor } = mesh.geometry.attributes, tints = u.textureOperation.value === 4 && primaryColor ? [...new Set(used.map(i => [primaryColor.getX(i), primaryColor.getY(i), primaryColor.getZ(i), primaryColor.getW(i)].join()))] : [];
      if (!plain) odd[mesh.name] = { operation: u.textureOperation.value, test: u.alphaTestEnabled.value && [u.alphaFunction.value, u.alphaReference.value], light: u.lightFactor.value, now: u.currentAlpha.value, colour: u.materialColor.value.toArray(), tints: tints.slice(0, 12) };
      const shown = u.textureOperation.value === 4 ? tints.reduce((sum, tint) => sum + Number(tint.split(",")[3]), 0) / (tints.length || 1) : u.textureAlpha.value;
      renderer.getCurrentViewport(view);
      matrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse).multiply(mesh.matrixWorld);
      const at = new Float32Array(count * 2), places = new Float32Array(count * 2), offset = u.uvOffsetScale.value, turn = u.uvRotation.value;
      for (let i = 0; i < count; i++) {
        corner.fromBufferAttribute(position, used[i]).setW(1).applyMatrix4(matrix);
        depth += corner.z / corner.w / count;
        at[i * 2] = view.x + (corner.x / corner.w + 1) / 2 * view.z;
        at[i * 2 + 1] = 900 - view.y - view.w + (1 - corner.y / corner.w) / 2 * view.w;
        const x = uv.getX(used[i]) - 0.5 - offset.x, y = uv.getY(used[i]) - 0.5 - offset.y;
        places.set(u.uvControllerEnabled.value ? [0.5 + Math.cos(turn) * offset.z * x - Math.sin(turn) * offset.w * y, 0.5 - Math.sin(turn) * offset.z * x - Math.cos(turn) * offset.w * y] : [uv.getX(used[i]), uv.getY(used[i])], i * 2);
      }
      const map = u.textureEnabled.value ? u.baseMap.value : null;
      if (map && !pictures.includes(map)) pictures.push(map);
      now.set(mesh, { at, places, depth, picture: map ? pictures.indexOf(map) : 255, cover: Math.round(255 * Math.min(1, shown * u.materialColor.value.w)) });
    };
  });
  for (let ms = 0; ms <= durationMs; ms += STEP) { now = new Map(); draw(renderer, ms); frames.push(now); }
  // A frame: strength and picture of every piece, the pieces in the order they are drawn, how near each is, all corners, the picture's places where they move.
  const order = [...pieces.keys()], parts = [];
  // The corners in whole parts of a pixel, as fine as 16 bits let them be.
  const seen = (mesh, piece) => piece && (piece.cover > 0 || pieces.get(mesh).deep);
  let far = 0, fine = 8;
  for (const frame of frames) for (const [mesh, piece] of frame) if (seen(mesh, piece)) for (const place of piece.at) far = Math.max(far, Math.abs(place));
  while (far * fine > 32767) fine /= 2;
  if (fine < 1) throw Error(`${name}: a corner ${far} pixels away`);
  for (const frame of frames) {
    const drawn = [...frame.keys()].map(mesh => order.indexOf(mesh));
    parts.push(Uint8Array.from(order.flatMap(mesh => { const piece = frame.get(mesh); return piece ? [piece.cover, piece.picture] : [0, 255]; })), Uint8Array.from(order, (_, i) => drawn[i] ?? 255));
    const depths = [...new Set([...frame.values()].map(piece => piece.depth))].sort((a, b) => b - a);
    parts.push(Uint8Array.from(order, mesh => frame.has(mesh) ? depths.indexOf(frame.get(mesh).depth) + 1 : 0));
    for (const mesh of order) { const piece = frame.get(mesh); parts.push(seen(mesh, piece) ? Int16Array.from(piece.at, place => Math.round(place * fine)) : new Int16Array(pieces.get(mesh).count * 2)); }
    for (const mesh of order) if (pieces.get(mesh).moves) parts.push(frame.get(mesh)?.places ?? new Float32Array(pieces.get(mesh).count * 2));
  }
  await post(`cover/${name}`, new Blob(parts));
  for (const [i, map] of pictures.entries()) await picture(`cover/${name}-${i}`, { width: map.image.width, height: map.image.height, pixels: map.image.data });
  const some = mesh => frames.find(frame => frame.has(mesh)).get(mesh);
  renderer.dispose();
  return { name, stepMs: STEP, fine, frames: frames.length, durationMs, pictures: pictures.length,
    pieces: order.map(mesh => { const { count, add, deep, index, moves } = pieces.get(mesh); return { count, add, deep, index, moves, uv: moves ? undefined : Array.from(some(mesh).places, v => +v.toFixed(5)) }; }) };
}

/** Panels placed on the stage (or inside `area`), as in hud.js. */
export async function describe(tree, textures, prefix, area = { left: 0, top: 0, right: 1600, bottom: 900 }) {
  const nodes = [];
  for (const [name, item] of textures) await picture(`${prefix}${name}`, item);
  const walk = ({ node, geometry, children }, parent, within, x, y) => {
    const at = place(geometry, within), left = x + at.left, top = y + at.top, index = nodes.length;
    const attributes = Object.fromEntries(node.attributes.map(item => [item.name, item.value])), texture = textures.get(attributes.texture);
    nodes.push({ kind: node.name, name: attributes.name ?? "", parent, at: [left, top, geometry.width, geometry.height], picture: texture && `${prefix}${attributes.texture}`,
      hidden: attributes.visible === "false", uv: attributes.uvRect, characters: texture && node.name === "CharPanel" ? characters(node, texture) : undefined });
    children.forEach(child => walk(child, index, { left: 0, top: 0, right: geometry.width, bottom: geometry.height }, left, top));
  };
  walk(tree, -1, area, 0, 0);
  return nodes;
}

/** The pixels of a drawn picture. */
export function pixels({ image, width, height }) {
  const c = new OffscreenCanvas(width, height), g = c.getContext("2d");
  g.drawImage(image, 0, 0);
  return { width, height, pixels: g.getImageData(0, 0, width, height).data };
}

/** The panels of a page (a loadView's result and the definition it was given) on the stage; its pictures go to `folder`. */
export async function page(view, definition, folder, area = { x: 0, y: 0, width: 1600, height: 900 }) {
  const nodes = [], sending = [], { textures, frames, images } = view;
  const walk = (node, parent, area) => {
    const label = attribute(node, "name") ?? "";
    if (label.includes("titleIcon/")) return;
    const frame = frames.get(attribute(node, "frame") ?? "")?.[0];
    const sprites = textures.get(node), at = rectangle(node, area, frame, sprites?.[0]), index = nodes.length, get = key => attribute(node, key);
    const row = { kind: node.name, name: label, parent, at: [at.x, at.y, at.width, at.height], hidden: get("visible") === "false", characters: node.name === "CharPanel" && sprites ? characters(node, sprites[0]) : undefined, uv: get("uvRect"),
      align: get("textAlign"), color: get("textColor"), color2: get("textColor2"), render: get("textRender"), text: get("text") && view.text(get("text")), fill: get("color") };
    nodes.push(row);
    if (sprites) {
      // A tinted picture belongs to its panel, a plain one to its name.
      const tinted = get("textureOp") === "modulate" && get("color"), of = tinted ? `${get("texture") ?? get("image")}-${get("color").replaceAll(" ", "_")}` : get("texture") ?? get("image");
      row.picture = `${folder}/${of}`;
      if (!sizes[row.picture]) sending.push(picture(row.picture, pixels(sprites[0])));
    }
    if (frame?.texture) {
      const c = new OffscreenCanvas(Math.ceil(at.width), Math.ceil(at.height)), g = c.getContext("2d");
      paintFrame(g, frame, images.get(frame.texture).image, { x: 0, y: 0, width: at.width, height: at.height });
      row.picture = `${folder}/frame-${get("frame")}-${c.width}x${c.height}`;
      sending.push(picture(row.picture, { width: c.width, height: c.height, pixels: g.getImageData(0, 0, c.width, c.height).data }));
    }
    node.children.forEach(child => walk(child, index, frame ? innerRectangle(frame, at) : at));
  };
  walk(definition, -1, area);
  await Promise.all(sending);
  return nodes;
}

/**
 * A scene that covers cannot follow, as one picture of its frames each `step` ms: `draw(renderer, ms)` paints it on a ground of
 * nothing, `at` is its place on the stage; only what is ever seen of it is kept.
 */
export async function film(name, at, draw, durationMs, step = 50, most = 4096) {
  const [, , width, height] = at, renderer = new WebGLRenderer({ canvas: new OffscreenCanvas(width, height), alpha: true, antialias: true, preserveDrawingBuffer: true }), gl = renderer.getContext();
  renderer.toneMapping = NoToneMapping; renderer.setClearColor(0, 0); renderer.setSize(width, height, false);
  const frames = [];
  let left = width, top = height, right = 0, bottom = 0;
  for (let ms = 0; ms <= durationMs; ms += step) {
    renderer.clear(true, true, true);
    draw(renderer, ms);
    const from = new Uint8Array(width * height * 4), to = new Uint8ClampedArray(from.length);
    gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, from);
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
      const i = ((height - 1 - y) * width + x) * 4, o = (y * width + x) * 4;
      // Light that is only added covers as much as it shines.
      const cover = Math.max(from[i], from[i + 1], from[i + 2], from[i + 3]);
      if (!cover) continue;
      for (let c = 0; c < 3; c++) to[o + c] = from[i + c] * 255 / cover;
      to[o + 3] = cover;
      if (cover > 4) { left = Math.min(left, x); right = Math.max(right, x + 1); top = Math.min(top, y); bottom = Math.max(bottom, y + 1); }
    }
    frames.push(new ImageData(to, width, height));
  }
  renderer.dispose();
  const wide = right - left, high = bottom - top;
  let scale = 1, columns = 1, cell;
  for (;; scale *= 0.95) {
    cell = [Math.floor(wide * scale), Math.floor(high * scale)]; columns = Math.floor(most / (cell[0] + 2));
    if (columns && Math.ceil(frames.length / columns) * (cell[1] + 2) <= most * 0.75) break;
  }
  const sheet = new OffscreenCanvas(columns * (cell[0] + 2), Math.ceil(frames.length / columns) * (cell[1] + 2)), g = sheet.getContext("2d"), one = new OffscreenCanvas(width, height), h = one.getContext("2d");
  g.imageSmoothingQuality = "high";
  frames.forEach((frame, i) => { h.putImageData(frame, 0, 0); g.drawImage(one, left, top, wide, high, i % columns * (cell[0] + 2) + 1, Math.floor(i / columns) * (cell[1] + 2) + 1, ...cell); });
  await picture(`film/${name}`, { width: sheet.width, height: sheet.height, pixels: g.getImageData(0, 0, sheet.width, sheet.height).data });
  return { name, picture: `film/${name}`, at: [at[0] + left, at[1] + top, wide, high], stepMs: step, frames: frames.length, columns, cell };
}
