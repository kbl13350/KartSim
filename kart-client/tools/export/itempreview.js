// Plays the web client's own item preview (tools/item-fx-preview.html) scene by scene with a clock of its own, for DevItems.cs to
// play the same:  ?shots=<ms>,…   Posts for each scene its pictures and, as steps.json, what the scene told the presenter, which
// models stood where at each picture, how the karts were moved, and the sounds.
import { clock, frames } from "./itemclock.js";
import { f4, ie } from "@game/generated/formats.js";
import "@game/item/item-fx-preview.ts";

const STEP = 16, shots = new URLSearchParams(location.search).get("shots").split(",").map(Number);
const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const numbers = values => [...values].map(value => +value.toFixed(5));
const point = value => value ? [value.x, value.y, value.z] : [];
// What the page has no button for: two racers on one mine, a blast upon the other, also from close by; a balloon that takes a missile;
// walls and mines set along a bend; two holds on one kart, of which the first or the second ends early.
const mines = [["A", 368], ["B", 432]].map(([victimId, at]) => [at, (presenter, atMs) => presenter.hit({ useId: 0, itemId: 17, victimId, result: "hit", atMs, position: { x: 0, y: 0, z: 3 } })]);
const bend = (presenter, atMs) => [-1, 0, 1].forEach(i => {
  const wall = { itemId: 113, point: { x: 7 + 8.6 * i, y: 0, z: 34 + 5 * i }, facing: { x: -0.5, y: 0, z: 0.866 }, startMs: atMs }, mine = { useId: 24 + i, itemId: 17, userId: "A", targets: ["B", "C"], point: { x: 5 * i, y: 0, z: 12 }, startMs: atMs, etaMs: 0, count: 1, extraObject: i !== 0 };
  if (i) presenter.used({ ...wall, useId: 20 + i, userId: "A", targets: ["C"], etaMs: 0, count: 1, extraObject: true });
  else { presenter.used({ useId: 20, itemId: 113, userId: "A", targets: ["C"], startMs: atMs, etaMs: 0, count: 1 }); presenter.placed({ ...wall, useId: 20, userId: "A" }); }
  presenter.used(mine);
});
const held = first => [
  [96, (presenter, atMs) => presenter.kartEffect("B", "hold", atMs, 3000, { itemId: 104, holdUseId: 31 })],
  [496, (presenter, atMs) => presenter.kartEffect("B", "hold", atMs, 4000, { itemId: 111, holdUseId: 32 })],
  [1008, (presenter, atMs) => presenter.endKartEffect("B", "hold", { holdUseId: first ? 31 : 32, atMs: atMs + 304 })],
  [2512, (presenter, atMs) => presenter.endKartEffect("B", "hold", { holdUseId: first ? 32 : 31, atMs })],
];
const more = [
  { label: "两人同一颗地雷", steps: mines },
  { label: "两人同一颗地雷，近看", steps: mines, camera: [0.5, 3, -3.5, 0, 1, 10] },
  { label: "气球挡导弹", steps: [[96, (presenter, atMs) => presenter.hit({ useId: 0, itemId: 7, victimId: "B", result: "hit", variant: "balloon", atMs })]] },
  { label: "弯道路障和地雷", steps: [[0, bend]] },
  { label: "两次定身，先解第一次", steps: held(true) },
  { label: "两次定身，先解第二次", steps: held(false) },
];

try {
  while (!frames.length) {
    const said = document.getElementById("status").textContent;
    if (said.startsWith("失败")) throw Error(said);
    await new Promise(done => setTimeout(done, 200));
  }
  const { presenter, renderer, camera } = window.itemFxPreview, canvas = document.getElementById("view"), draw = renderer.render.bind(renderer);
  let start = 0, picture = false, scene;
  // Drawn as in a race, which sorts by the original's rules; the page alone leaves that to three.
  for (const own of window.itemFxPreview.scene.children) if (own !== presenter.models.root) own.traverse(part => { if (part.isMesh || part.isLine) ie(part, 0, false); });
  const race = { render: draw, setTransparentSort: sort => renderer.setTransparentSort(sort), get renderBufferDirect() { return renderer.renderBufferDirect; }, set renderBufferDirect(value) { renderer.renderBufferDirect = value; } };
  renderer.render = (scene, camera) => { if (picture) f4(race, scene, camera); };
  const said = (call, fields) => scene.steps.push({ at: clock.now - start, call, useId: 0, item: 0, count: 0, shot: -1, user: "", victim: "", by: "", variant: "", kind: "", target: "",
    targets: [], point: [], facing: [], blocked: false, visibleToMe: false, tail: true, extra: false, hold: 0, startMs: 0, etaMs: 0, durationMs: 0, ...fields });
  const wrap = (name, tell) => { const own = presenter[name].bind(presenter); presenter[name] = (...args) => { said(name, tell(...args)); return own(...args); }; };
  wrap("used", use => ({ useId: use.useId, item: use.itemId, user: use.userId, targets: [...use.targets], startMs: use.startMs - start, etaMs: use.etaMs, count: use.count ?? 1, point: point(use.point), facing: point(use.facing), extra: !!use.extraObject }));
  wrap("placed", one => ({ useId: one.useId, item: one.itemId, user: one.userId, point: point(one.point), facing: point(one.facing), startMs: one.startMs - start }));
  wrap("hit", hit => ({ useId: hit.useId, item: hit.itemId, victim: hit.victimId, user: hit.userId ?? "", blocked: hit.result === "blocked", by: hit.by ?? "", variant: hit.variant ?? "",
    shot: hit.shot ?? -1, startMs: hit.atMs - start, point: point(hit.position) }));
  wrap("removed", useId => ({ useId }));
  wrap("kartEffect", (victim, kind, startMs, durationMs, options = {}) => ({ victim, kind, startMs: startMs - start, durationMs, target: options.target ?? "", visibleToMe: !!options.visibleToMe, item: options.itemId ?? 0, hold: options.holdUseId ?? 0 }));
  wrap("endKartEffect", (victim, kind, options = {}) => ({ victim, kind, tail: options.tail !== false, hold: options.holdUseId ?? 0, startMs: (options.atMs ?? clock.now) - start }));
  const { audio } = presenter, play = audio.play.bind(audio);
  audio.play = (path, volume, pan, loop) => { scene.sounds.push({ at: clock.now - start, path, volume: +volume.toFixed(4), pan: +pan.toFixed(4) }); return play(path, volume, pan, loop); };

  for (const [object, name, from] of [[camera.position, "set", 0], [camera, "lookAt", 3]]) {
    const own = object[name].bind(object);
    object[name] = (...values) => own(...(scene?.camera?.slice(from, from + 3) ?? values));
  }

  const buttons = [...document.querySelectorAll("#controls button")], clear = buttons.at(-1), scenes = [];
  const pages = buttons.slice(0, -3).map(button => ({ label: button.textContent, steps: [], start: () => button.click() }));
  for (const [index, { label, steps, camera, start: begin }] of [...pages, ...more].entries()) {
    clear.click();
    clock.now += 1000;
    start = clock.now;
    scenes.push(scene = { name: `${String(index).padStart(2, "0")} ${label}`, camera, steps: [], sounds: [], shots: [] });
    begin?.();
    const left = [...steps];
    for (let at = 0, idle = 0; at <= shots.at(-1) && idle < 60; at += STEP) {
      clock.now = start + at;
      picture = shots.includes(at);
      while (left[0]?.[0] <= at) left.shift()[1](presenter, clock.now);
      frames.splice(0).forEach(frame => frame(clock.now));
      const small = picture && new OffscreenCanvas(800, 450);
      if (picture) small.getContext("2d", { alpha: false }).drawImage(canvas, 0, 0, 800, 450);  // before any wait: the browser clears the canvas then
      // A second copy of a model is made beside the frames, which takes no time on this clock.
      while ([...presenter.models.pools.values()].some(pool => pool.building)) await new Promise(done => setTimeout(done, 5));
      idle = presenter.visuals.length || /[1-9]\d* 步待播/.test(document.getElementById("status").textContent) || left.length ? 0 : idle + 1;
      if (!picture) continue;
      scene.shots.push({ at, seen: presenter.visuals.filter(visual => visual.instance?.mount.visible).map(visual => ({ model: visual.pool.model.key, ms: clock.now - visual.anchorMs, mount: numbers(visual.instance.mount.matrix.elements) })),
        karts: ["A", "B", "C"].map(id => ({ id, opacity: presenter.kartPresentation(id, clock.now)?.opacity ?? 1, balloon: presenter.kartPresentation(id, clock.now)?.balloonVisible ?? true, motion: numbers(presenter.kartMotion(id, clock.now)?.elements ?? []) })) });
      await post(`picture/${String(index).padStart(2, "0")}-${String(at).padStart(4, "0")}`, await small.convertToBlob({ type: "image/png" }));
    }
  }
  await post("steps", JSON.stringify({ shots, scenes }));
} catch (error) { await post("error", String(error?.stack ?? error)); }
