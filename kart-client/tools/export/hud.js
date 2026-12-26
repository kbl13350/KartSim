// What the race's displays are made of: the tachometers and which kart has which, and the tracks' small maps.
import { expandTrackChoices } from "@game/resources/track-duplicates.ts";
import { cv as kartLook, loadTachometer, chooseTachometer, kartResources } from "@game/generated/vehicle.js";
import { loadMovingPanel, MovingPanel, OverlayRenderer, loadRaceHud, loadBanners } from "@game/generated/library.js";
import { ow as bindMovingPanels, dn as drawOrder, dt as withTextures, l5 as place, ga as characters, y9 as readScene } from "@game/generated/formats.js";
import { minimapProjection } from "@game/resources/minimap-projection.ts";
import { WebGLRenderer, NoToneMapping } from "three";
import { loadGame, loadStage } from "./load.js";

const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const png = ({ width, height, pixels }) => {
  const canvas = new OffscreenCanvas(width, height);
  canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(pixels), width, height), 0, 0);
  return canvas.convertToBlob({ type: "image/png" });
};

// ---- moving panels: small 3D scenes. Each is drawn 40 times a second (20 if it takes longer than a second), over black, which gives
// its light, and over greys, which give its cover: the brightest grey that its light leaves room for.
const STEP_MS = 25, LONGEST = 160, STILL = 48, GREYS = [255, 128, 64], WIDTH = 1600, HEIGHT = 1100;
let renderer;
async function film(library, stage, config, panel) {
  if (!renderer) {
    renderer = new WebGLRenderer({ canvas: new OffscreenCanvas(WIDTH, HEIGHT), antialias: true, alpha: false, preserveDrawingBuffer: true });
    renderer.toneMapping = NoToneMapping;
    renderer.setSize(WIDTH, HEIGHT, false);
  }
  const scene = await loadMovingPanel(panel, library, { environment: stage.environment, stageBinding: stage.binding, advanceEnvironment: false, convertClientCoordinates: false });
  const runtime = new MovingPanel(panel, scene, 0), overlay = new OverlayRenderer(new Map([[panel.node, runtime]]));
  const inside = new Set(), find = (node, above) => { if (node === panel.node) [...above, node].forEach(item => inside.add(item)); node.children.forEach(child => find(child, [...above, node])); };
  find(config.root, []);
  // The bottom of the picture is 200 pixels lower than the stage's, for panels that reach below it.
  const commands = bindMovingPanels(withTextures(drawOrder(config.windowTree, WIDTH, 900, { visibility: node => inside.has(node) }), config.textures), config.play1SPanels)
    .filter(command => command.kind === "play-1s-panel");
  if (commands.length !== 1) throw Error(`${panel.name}: ${commands.length} commands`);
  // The second power's film is stretched over the time that one lasts: 3 s here.
  runtime.play(panel.name === "charger_bg" ? 3000 : 0, 0, 1000);
  const frames = [], seen = [Infinity, Infinity, -1, -1], gl = renderer.getContext(), at = commands[0].worldRect;
  const [x, y, w, h] = [Math.max(0, Math.floor(at.left)), Math.max(0, Math.floor(at.top)), Math.ceil(at.right) - Math.max(0, Math.floor(at.left)), Math.min(900, Math.ceil(at.bottom)) - Math.max(0, Math.floor(at.top))];
  const read = ground => {
    renderer.setClearColor(ground, 1); renderer.clear();
    overlay.render(renderer, WIDTH, HEIGHT);
    const pixels = new Uint8Array(w * h * 4);
    gl.readPixels(x, HEIGHT - y - h, w, h, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    return pixels;
  };
  let moved = 0;
  // Should the page's colours not be written as they are given, the greys are what they became.
  const grounds = GREYS.map(grey => { const pixel = new Uint8Array(4); renderer.setClearColor(grey * 0x010101, 1); renderer.clear(); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel); return pixel[0]; });
  for (let frame = 0; frame < LONGEST && frame - moved < STILL; frame++) {
    overlay.update(commands, 1000 + frame * STEP_MS);
    const black = read(0x000000), greys = GREYS.map(grey => read(grey * 0x010101)), out = new Uint8ClampedArray(w * h * 4);
    for (let row = 0; row < h; row++) for (let i = 0; i < w; i++) {
      const from = ((h - 1 - row) * w + i) * 4, to = (row * w + i) * 4;
      out[to] = black[from]; out[to + 1] = black[from + 1]; out[to + 2] = black[from + 2];
      const dark = black[from + 1] < black[from] ? black[from + 1] < black[from + 2] ? 1 : 2 : black[from] < black[from + 2] ? 0 : 2, light = black[from + dark];
      const at = light < 2 ? 0 : light < 126 ? 1 : 2, through = greys[at][from + dark] - light;
      out[to + 3] = 255 - Math.min(255, Math.max(0, through) * 255 / grounds[at]);
    }
    const before = frames.at(-1);
    let change = !before;
    for (let i = 0; i < out.length; i += 4) {
      if (before && (Math.abs(out[i] - before[i]) > 2 || Math.abs(out[i + 1] - before[i + 1]) > 2 || Math.abs(out[i + 2] - before[i + 2]) > 2 || Math.abs(out[i + 3] - before[i + 3]) > 2)) change = true;
      if (out[i] | out[i + 1] | out[i + 2] | out[i + 3]) {
        const px = i / 4 % w, py = Math.floor(i / 4 / w);
        if (px < seen[0]) seen[0] = px; if (px > seen[2]) seen[2] = px; if (py < seen[1]) seen[1] = py; if (py > seen[3]) seen[3] = py;
      }
    }
    if (change) moved = frame;
    frames.push(out);
  }
  overlay.dispose();
  // Only what is ever drawn on, and only until it stands still.
  const [cw, ch] = seen[2] < 0 ? [1, 1] : [seen[2] - seen[0] + 1, seen[3] - seen[1] + 1], [cx, cy] = seen[2] < 0 ? [0, 0] : seen;
  const every = panel.loop || moved * STEP_MS > 1000 ? 2 : 1;
  const cut = frames.slice(0, moved + 1 + (moved % every)).filter((_, i) => i % every === 0).map(frame => {
    const out = new Uint8Array(cw * ch * 4);
    for (let row = 0; row < ch; row++) out.set(frame.subarray(((cy + row) * w + cx) * 4, ((cy + row) * w + cx + cw) * 4), row * cw * 4);
    return out;
  });
  return { at: [x + cx, y + cy, cw, ch], loop: panel.loop, playTickMs: panel.playTickMs, name: panel.name, stepMs: STEP_MS * every, frames: cut };
}

/** A display's panels, laid out on the 1600 x 900 stage. */
function describe(tree, textures, graduations) {
  const nodes = [];
  const walk = ({ node, geometry, children }, parent, area, x, y) => {
    const at = place(geometry, area), left = x + at.left, top = y + at.top, index = nodes.length;
    const attributes = Object.fromEntries(node.attributes.map(item => [item.name, item.value]));
    const texture = textures.get(attributes.texture);
    nodes.push({ kind: node.name, parent, at: [left, top, geometry.width, geometry.height], attributes,
      characters: texture && node.name === "CharPanel" ? characters(node, texture) : undefined,
      graduation: graduations.find(item => item.node === node)?.layout });
    children.forEach(child => walk(child, index, { left: 0, top: 0, right: geometry.width, bottom: geometry.height }, left, top));
  };
  walk(tree, -1, { left: 0, top: 0, right: 1600, bottom: 900 }, 0, 0);
  return { nodes, sizes: Object.fromEntries([...textures].map(([name, item]) => [name, [item.width, item.height]])) };
}

try {
  const common = new Set();
  const game = await loadGame(), stage = await loadStage(game), { library } = game, karts = {}, bare = [], tachos = {}, maps = {}, failed = {}, picked = new Map();
  await Promise.all((await library.timeAttackGarageCatalog()).karts.map(async row => {
    if (row.itemId === 0 && row.systemKey !== "practiceKart") return;  // the older practice karts have no number of their own
    const id = row.itemId;
    try {
      const resources = await kartResources(library, row.path, row.systemKey), look = kartLook(resources.parameter.value);
      const choice = chooseTachometer(look.tachometerType, look.tachometerName, row.engineGrade), key = `${choice.type}-${choice.folder}`;
      karts[id] = key;
      picked.set(key, choice);
      // An old gauge in a kart of a new generation stands without its booster bar.
      if (row.engineGrade > 6 && !["XGenTacho", "V1GenTacho", "XunGenTacho"].includes(choice.type)) bare.push(id);
    } catch (error) { failed[`kart ${id}`] = String(error); }
  }));
  for (const [key, choice] of picked) {
    try {
      const config = await loadTachometer(library, choice);
      tachos[key] = { type: choice.type, ...describe(config.windowTree, config.textures, config.graduations) };
      const textures = new Map(config.textures);
      // The booster slots' frame, and for the older karts the N2O bar that is not part of their tachometer.
      const screen = await loadRaceHud(library, choice, 0, 0);
      textures.set("slots", screen.items.frameTexture);
      if (!["XGenTacho", "V1GenTacho", "XunGenTacho"].includes(choice.type)) {
        tachos[key].boost = describe(screen.boost.tree, screen.boost.textures, []);
        for (const [name, item] of screen.boost.textures) textures.set(name, item);
      }
      for (const [name, item] of [["item6", screen.items.boostTexture], ["item14", screen.items.teamBoostTexture]]) if (!common.has(name)) { common.add(name); await post(`banner/${name}`, await png(item)); }
      // A blinking icon changes between two pictures.
      for (const button of config.blinkButtons ?? []) if (button.states[0] && button.blink) { textures.set(`${button.name}-1`, button.states[0].texture); textures.set(`${button.name}-2`, button.blink.texture); }
      tachos[key].films = [];
      for (const panel of config.play1SPanels) {
        const { frames, ...rest } = await film(library, stage, config, panel);
        tachos[key].films.push({ ...rest, frames: frames.length });
        await post(`film/${key}/${panel.name}`, new Blob(frames));
      }
      for (const [name, item] of textures) await post(`tacho/${key}/${name}`, await png(item));
    } catch (error) { failed[`tacho ${key}`] = String(error?.stack ?? error); }
  }
  for (const row of expandTrackChoices(await library.timeAttackTrackCatalog())) {
    try {
      const file = library.get(row.path), folder = row.path.slice(0, row.path.lastIndexOf("/") + 1);
      const record = readScene(await file.bytes()).root.trackObjects.filter(item => item.kind === "ToMinimap")[0];
      const picture = library.get(`${folder}xt_minimap.png`);
      if (!record || !picture) throw Error(record ? "no picture" : "no record");
      const { centerX, centerY, scale, canvasWidth, canvasHeight } = minimapProjection(row.id, record);
      await post(`map/${row.id}`, await picture.bytes());
      maps[row.id] = { centerX, centerY, scale, canvasWidth, canvasHeight };
    } catch (error) { failed[`map ${row.id}`] = String(error); }
  }
  // The big words in the middle: 3 2 1 GO, laps, finish, new record.
  const banners = {}, found = await loadBanners(library, false);
  for (const [name, item] of [["start", found.start], ["finalLap", found.finalLap], ["finish", found.finish], ["newRecord", found.newRecord], ...[...found.laps].map(([lap, item]) => [`lap${lap}`, item])]) {
    const at = place(item.geometry, { left: 0, top: 0, right: 1600, bottom: 900 });
    banners[name] = { texture: item.textureName, size: [item.texture.width, item.texture.height], at: [at.left, at.top, item.geometry.width, item.geometry.height], uv: item.uv, timing: item.timing };
    if (!common.has(item.textureName)) { common.add(item.textureName); await post(`banner/${item.textureName}`, await png(item.texture)); }
  }
  await post("hud", JSON.stringify({ karts, bare, tachos, maps, banners, failed }, (_, value) => value instanceof Map ? Object.fromEntries(value) : value));
} catch (error) { await post("error", String(error?.stack ?? error)); }
