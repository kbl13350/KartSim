// What the rooms' other games show over the picture: notices before the race, the displays of the road block, the giants and the
// flag, the results of the road block; laid out by the web client's own code on its 1600 x 900 stage.
import { giantBoostHudDependencies as giantDeps, itemHudDependencies as itemDeps, roadblockResultDependencies as roadDeps, multiplayerResultDependencies as resultDeps, WindowView, resourceBeside, loadMinimap, F9 as loadBml, Aa as applyMatrices } from "@game/generated/library.js";
import { T as attribute, p2 as decode, y9 as readScene, W1 as buildScene } from "@game/generated/formats.js";
import { PerspectiveCamera } from "three";
import { GiantBoostHud } from "@game/ui/giant-boost-hud.ts";
import { giantControllerDuration, giantHudViewport } from "@game/ui/giant-boost-hud-model.ts";
import { minimapProjection } from "@game/resources/minimap-projection.ts";
import { MultiplayerResultView } from "@game/ui/multiplayer-result-view.ts";
import { RoadblockResultView } from "@game/ui/roadblock-result-view.ts";
import { RoadblockMissionNotice } from "@game/multiplayer/roadblock-mission-notice.ts";
import { configureRpSceneCamera, decorateRpResultTemplate } from "@game/multiplayer/rp-scene-helpers.ts";
import pools from "@game/multiplayer/rp.json";
import rotation from "@game/multiplayer/rotation.json";
import kartEffects from "@game/multiplayer/rp-kart-effects.json";
import { readStringBag } from "@game/ui/item-hud-assets.ts";
import { M7 } from "@game/generated/world.js";
import { loadGame, loadStage, loadTrack } from "./load.js";
import { cover, failed, film, page, picture, post, sizes } from "./art.js";

const effects = Object.fromEntries(Object.entries(kartEffects).filter(([kart]) => +kart > 0));
const out = { failed, sizes, pages: {}, covers: [], films: [] };
const attempt = async (name, work) => { try { await work(); } catch (error) { failed[name] = String(error?.stack ?? error); } };
const { cloneNode: clone } = roadDeps;
const each = function* (node) { yield node; for (const child of node.children) yield* each(child); };
const named = (root, name) => [...each(root)].find(node => attribute(node, "name") === name);
try {
  const game = await loadGame(), { library } = game, root = document.createElement("div");
  await loadStage({ library });
  Object.assign(root.style, { position: "fixed", left: 0, top: 0, width: "1600px", height: "900px" });
  document.body.append(root);
  // Lets the view load, and takes its panels.
  const taken = async (name, folder, load) => {
    let made;
    const loadView = async options => { made = options; return WindowView.load(options); };
    const screen = await load(loadView), view = screen.view ?? screen;
    out.pages[name] = await page(view, made.definition, folder);
    screen.dispose();
  };
  const race = { startAt: 0, roadblock: { limitMs: 180000, runnerId: "p1", noRunnerManualReset: true }, roster: Array.from({ length: 8 }, (_, i) => ({ playerId: `p${i + 1}`, name: `${i}`, team: null, slot: i })) };
  await attempt("roadblock", async () => {
    for (const [name, id] of [["runner", "p1"], ["blocker", "p2"]]) {
      await taken(`mission-${name}`, "road", async loadView => RoadblockMissionNotice.load(library, root, race, id, { loadDefinition: loadBml, attribute, clone, loadView, nowMs: () => 0, requestFrame: () => 0, cancelFrame: () => {} }));
      await taken(`road-${name}`, "road", loadView => RoadblockResultView.loadHud(library, root, race, id, { ...roadDeps, loadView }));
    }
    await taken("road-results", "road", loadView => RoadblockResultView.loadResult(library, root, race, { ...roadDeps, loadView }));
  });
  await attempt("rp", async () => {
    const definition = decorateRpResultTemplate(await loadBml(library, "dialog/bokbulbok", "bokbulbok"), "赛车", "飞宠", { attribute, clone });
    await taken("rp", "rp", loadView => loadView({ library, root, definition, roots: ["dialog/bokbulbok"], label: "RP", state: () => ({}), modal: true }));
    for (const panel of [...each(definition)].filter(node => node.name === "Play1SPanel")) {
      const name = attribute(panel, "scene"), index = [...each(definition)].indexOf(panel), at = out.pages.rp[index].at, camera = new PerspectiveCamera();
      camera.matrixAutoUpdate = camera.matrixWorldAutoUpdate = false;
      const path = `dialog/bokbulbok/${name}.1s`, label = name.startsWith("복불복") ? "box" : "sparkle";
      const scene = await buildScene(readScene(await library.get(path).bytes()), library, path, reference => resourceBeside(library, path, reference), { convertClientCoordinates: false });
      configureRpSceneCamera(camera, panel, at[2], at[3], { attribute, applyMatrices });
      scene.stopControllers(1);
      scene.playControllers(1000, 0);
      out.films.push(await film(`rp-${label}`, at, (renderer, ms) => { scene.update(1000 + ms, camera, at[2], at[3]); renderer.render(scene.object, camera); }, label === "box" ? 2500 : 3500));
    }
  });
  await attempt("words", async () => {
    const bag = readStringBag(await itemDeps.findResource(library, ["etc_"], "baseStringBag", ".xml").text());
    const text = name => bag.get(name) ?? (() => { throw Error(`no text ${name}`); })();
    out.words = { roadBlockNoReset: text("roadBlockNoResetMsg") };
    // The start card's names of the games that have their own.
    const load = async game => { const card = await M7.load({ library, root: document.body, trackDirectory: "village_R01", trackId: "village_R01", trackTitle: "", difficulty: 1, game }), { gameLabels } = card; card.dispose(); return gameLabels; };
    out.cards = { brave: (await load({ modeKey: "DeadRacingTeam", speed: 99 })).gameSpeed };
    for (const { gameplay, key } of rotation.modes) out.cards[gameplay] = (await load({ modeKey: key, speed: 99 })).gameSpeed;
  });
  await attempt("rp words", async () => {
    // What the notice says of everything that can be drawn; the four karts of RP竞速 are the service's (modes.go).
    const catalog = await library.timeAttackGarageCatalog(), karts = {}, pets = {}, things = {};
    for (const id of [387, 390, 378, 361, ...Object.keys(effects)]) karts[id] = catalog.karts.find(item => item.itemId === Number(id))?.title;
    for (const mode of ["rpSpeed", "rpItem"]) for (const { category, id, title } of pools[mode].pool) {
      if (category === 3) karts[id] = catalog.karts.find(item => item.itemId === id)?.title ?? title;
      else if (category === 52) pets[id] = catalog.equipment.find(item => item.kind === "flyingPet" && item.itemId === id)?.title ?? title;
      else (things[category] ??= {})[id] = title;
    }
    out.rp = { karts, pets, things, effects };
  });
  await attempt("giant", async () => {
    const hud = await GiantBoostHud.load(library, giantDeps, (...parts) => new GiantBoostHud(...parts, giantDeps)), { scale, left, top } = giantHudViewport(1600, 900);
    out.giant = { zeroMs: hud.state.duration, steps: [] };
    for (const panel of hud.panels) {
      const { left: x, top: y, right, bottom } = panel.framebufferRect, name = attribute(panel.node, "name") ?? "", file = attribute(panel.node, "texture").replace(/@\w+$/, "");
      await picture(`giant/${file}`, panel.texture);
      out.giant.steps.push({ name, picture: `giant/${file}`, at: [left + x * scale, top + y * scale, (right - x) * scale, (bottom - y) * scale] });
    }
    for (const [index, name, durationMs] of [[0, "giant-zero", hud.state.duration], [1, "giant-full", giantControllerDuration(hud.models[1].parsed)], [2, "giant-idle", 0], [4, "giant-boost", hud.boostDuration]]) await attempt(name, async () => {
      const model = hud.models[index];
      if (index === 0 || index === 4) model.scene.playControllers(1000, 0);
      out.covers.push(await cover(name, [model.scene.object], (renderer, ms) => { model.scene.update(1000 + ms); hud.drawModel(renderer, model, 1600, 900); }, Math.max(0, durationMs - 1)));
    });
    // The charge: a second long in 2 % steps of the gauge, not of time.
    out.covers.push(await cover("giant-charge", [hud.models[3].scene.object], (renderer, ms) => {
      const { scale } = hud.chargeNode, model = hud.models[3];
      model.scene.setNodeScale(hud.chargeNode, [Math.fround(scale[0] * Math.fround(2 * ms / 2000)), scale[1], scale[2]]);
      model.scene.update(1000); hud.drawModel(renderer, model, 1600, 900);
    }, 2000));
  });
  await attempt("flag", async () => {
    for (const [name, folder] of [["flag-team", "stage_/flagTeamGame"], ["flag-solo", "stage_/flagIndiGame"]]) {
      const golden = await loadBml(library, folder, "mq_window@zz").catch(() => null);
      const definition = { name: "Container", text: "", attributes: [{ name: "windowRect", value: "fullscreen" }], children: [await loadBml(library, folder, "scoreUi"), await loadBml(library, folder, "timeUi"), ...(golden && named(golden, "goldenflag") ? [golden] : [])] };
      await taken(name, "flag", loadView => loadView({ library, root, definition, roots: [folder, "stage_/speedIndiGame", "stage_/common/flag", "stage_/common"], label: name, state: () => ({}) }));
    }
  });
  await attempt("flag mark", async () => {
    // The runner's and the carrier's flag on the small map, lying about its kart like the arrows.
    const stage = await loadStage(game), map = await loadTrack(game, "village_R01");
    const record = readScene(await library.get("track_/village_R01/track.1s").bytes()).root.trackObjects.find(item => item.kind === "ToMinimap");
    const small = await loadMinimap(library, "track_/village_R01/track.1s", map.metadata ?? { id: "village_R01" }, minimapProjection("village_R01", record), stage.environment, stage.binding, 1, true);
    const node = small.flagNodes[0], meshes = [];
    node.updateWorldMatrix(true, true);
    const inverse = node.matrixWorld.clone().invert(), point = node.position.clone();
    node.traverse(mesh => { if (mesh.isMesh) meshes.push(mesh); });
    out.mark = [];
    for (const [i, mesh] of meshes.entries()) {
      const local = inverse.clone().multiply(mesh.matrixWorld), position = mesh.geometry.getAttribute("position"), uv = mesh.geometry.getAttribute("uv"), points = [], image = [mesh.material].flat()[0].uniforms.baseMap.value.image;
      for (let n = 0; n < position.count; n++) { point.fromBufferAttribute(position, n).applyMatrix4(local); points.push([point.x, point.y, point.z, uv.getX(n), uv.getY(n)]); }
      await picture(`mark-flag${i || ""}`, { width: image.width, height: image.height, pixels: image.data });
      out.mark.push({ points, faces: [...mesh.geometry.index.array], picture: `mark-flag${i || ""}` });
    }
  });
  await attempt("giant warning", async () => picture("giant/shadow", await decode(await library.canonicalCandidates("effect/giantShadow/giantShadow.png")[0].bytes())));
  await attempt("results", async () => {
    // The duo games' sheets by how many teams race, and that of 组队夺旗赛. A player's own colour is only in the ground of the own row: `own` has it for every team.
    out.own = [];
    for (const [name, gameplay, layout, teams] of [["speedDuo", "speedDuo", true, 4], ["itemDuo", "itemDuo", "item-team", 4], ["flagTeam", "flagTeam", "item-team", 2]]) {
      const load = async local => {
        let made;
        const view = await MultiplayerResultView.load(library, root, { gameplay, channelName: "RotationMode", roster: Array.from({ length: 8 }, (_, i) => ({ playerId: `p${i + 1}`, name: "", team: i % teams + 1 })) }, `p${local}`, layout,
          { ...resultDeps, loadView: async options => { made = options; return resultDeps.loadView(options); } });
        const nodes = await page(view.view, made.definition, "duo");
        view.dispose();
        return nodes;
      };
      const nodes = out.pages[`result-${name}`] = await load(1);
      if (name === "speedDuo") for (let team = 1; team < 5; team++) out.own.push((await load(team)).find((node, i, all) => node.picture && all[node.parent]?.name === "row0/colorBg").picture);
      if (name === "flagTeam") out.ownFlag = [1, 2].map(async team => (await load(team)).find((node, i, all) => node.picture && all[node.parent]?.name === "row0/colorBg").picture);
    }
    out.ownFlag = await Promise.all(out.ownFlag);
  });
  await attempt("rooms", async () => {
    // The seats of 挡人模式 and of the duo games (lobby-room-template.ts: _2 at rest, _1 under the mouse), the team buttons and cards.
    const take = async (name, folder, file) => {
      const found = [`${file}@cn`, file].flatMap(one => library.canonicalCandidates(`${folder}/${one}.png`))[0];
      if (!found) throw Error(`no picture ${folder}/${file}`);
      await picture(`room/${name}`, await decode(await found.bytes()));
    };
    for (const color of ["red", "yellow", "green", "blue"]) {
      for (const [state, file] of [["", "2"], ["-over", "1"], ["-cover", "Cover"]]) await take(`${color}${state}`, "stage_/mqReady", `ridercard_${color}_roadBlock_${file}`);
      for (const [state, file] of [["up", 1], ["over", 2], ["down", 3], ["off", 4]]) await take(`pick-${color}-${state}`, "dialog2_/changeTeam", `popup_selectTeamColor_${color}_${file}`);
    }
    for (const [state, file] of [["up", 1], ["over", 2], ["down", 3], ["off", 4]]) await take(`duo-${state}`, "stage_/mqReady", `btn_teamChange_duo_${file}`);
    // 勇者组队竞速赛 has a card of its own for its track (lobby-room-track.ts).
    const course = library.canonicalCandidates("track_/village_R07/xt_trackCard.png");
    if (course.length !== 1) throw Error(`${course.length} cards of the brave track`);
    await picture("room/brave-track", await decode(await course[0].bytes()));
    const card = await loadBml(library, "stage_/mqReady", "riderCard@zz"), tag = name => clone(card.children.find(child => attribute(child, "name") === name), { visible: "true", align: name === "runnerHandicap" ? "hcenter" : "right" });
    const definition = { name: "Container", text: "", attributes: [{ name: "windowRect", value: "0 0 251 313" }], children: ["runnerTag", "blockerTag", "runnerHandicap"].map(tag) };
    await taken("room-road", "room", loadView => loadView({ library, root, definition, roots: ["stage_/mqReady"], label: "seat", state: () => ({}) }));
  });
  await attempt("deathmatch", async () => {
    for (const [name, file] of [["blue", "블루숫자_01"], ["red", "레드숫자_01"], ["respawn", "deathMatch_img_respawn1_1@cn"]]) await picture(`death/${name}`, await decode(await library.canonicalCandidates(`stage_/mqDeathMatchTeamGame/${file}.png`)[0].bytes()));
  });
  await post("arena2d", JSON.stringify(out));
} catch (error) { await post("error", String(error?.stack ?? error)); }
