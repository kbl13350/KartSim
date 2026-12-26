// What a race against others shows over the picture: rank rows, team gauge, banners, the display of item races and the
// result pages, laid out by the web client's own code on its 1600 x 900 stage.
import { OverlayRenderer, loadRaceHud, loadBanners, loadMinimap, itemHudDependencies as deps, multiplayerResultDependencies as resultDeps } from "@game/generated/library.js";
import { T as attribute, l5 as place, ga as characters, y9 as readScene, s2 as parseBml, p2 as decode, We as dyeOf } from "@game/generated/formats.js";
import { loadItemHudAssets, loadAbuseText, loadInfoCardPrompt, loadItemDescriptions } from "@game/ui/item-hud-assets.ts";
import { ItemHudCloud, ITEM_HUD_OVERLAY_MODELS } from "@game/ui/item-hud-cloud.ts";
import { ItemHudSlotFlash } from "@game/ui/item-hud-flash.ts";
import { loadItemSlotDefinition, itemSlotRect } from "@game/ui/item-slot-hud.ts";
import { MultiplayerResultView, ITEM_RESULT_TITLES } from "@game/ui/multiplayer-result-view.ts";
import { ActionSceneView, loadActionScene } from "@game/story/mission-result-action.ts";
import { minimapProjection } from "@game/resources/minimap-projection.ts";
import { M7 } from "@game/generated/world.js";
import { paintRandomTeamBanner, drawKart, drawShuffleIcon, TEAM_BLUE, TEAM_RED } from "@game/ui/random-team-art.ts";
import { FONT } from "@game/ui/bml-kit.ts";
import { loadGame, loadStage, loadTrack } from "./load.js";
import { box, cover, describe, failed, page, picture, post, sizes } from "./art.js";

const out = { failed, sizes };
const attempt = async (name, work) => { try { await work(); } catch (error) { failed[name] = String(error?.stack ?? error); } };
try {
  const query = new URLSearchParams(location.search);
  const game = await loadGame(), stage = await loadStage(game), { library } = game;

  await attempt("board", async () => {
    const screen = await loadRaceHud(library, { type: "V1GenTacho", folder: "v1" }, 0, 0), { rank } = screen;
    await picture("shadow", screen.shadow.texture);
    const board = place(rank.boardGeometry, { left: 0, top: 0, right: 1600, bottom: 900 });
    const list = place(rank.rows.listGeometry, { left: 0, top: 0, right: board.right - board.left, bottom: board.bottom - board.top });
    const { rows } = rank, inside = height => ({ left: 0, top: 0, right: rows.rowWidth, bottom: height });
    out.board = { nodes: await describe(rank.tree, rank.textures, "board/"), rows: [board.left + list.left, board.top + list.top], rowWidth: rows.rowWidth,
      ownHeight: rows.local.height, otherHeight: rows.other.height, name: box(rows.nameRect),
      own: await describe(rows.local.tree, rows.local.textures, "board/", inside(rows.local.height)),
      other: await describe(rows.other.tree, rows.other.textures, "board/", inside(rows.other.height)) };
  });
  await attempt("team gauge", async () => {
    out.teamGauge = {};
    for (const [kind, folder] of [["base", "none"], ["nine", "nine"], ["transformer", "디셉티콘"]]) {
      const { teamBoost } = await loadRaceHud(library, { type: "NineTacho", folder }, 0, 0);
      out.teamGauge[kind] = await describe(teamBoost.tree, teamBoost.textures, `team-${kind}/`);
    }
  });
  await attempt("banners", async () => {
    const found = await loadBanners(library, true);
    out.banners = {};
    for (const name of ["winner", "retire", "raceOver", "finish"]) {
      const item = found[name], at = place(item.geometry, { left: 0, top: 0, right: 1600, bottom: 900 });
      await picture(`banner/${item.textureName}`, item.texture);
      out.banners[name] = { texture: item.textureName, at: box(at), uv: item.uv, timing: item.timing };
    }
    const count = found.finishCount;
    await picture("banner/finish-count", count.texture);
    out.finishCount = { at: box(place(count.geometry, { left: 0, top: 0, right: 1600, bottom: 900 })), glyphs: count.glyphs.map(({ u0, v0, u1, v1 }) => [u0, v0, u1, v1]) };
  });
  await attempt("marks", async () => {
    // The arrows on the small map: the own one and the others', white, to be painted in the racer's colour.
    const map = await loadTrack(game, "village_R01");
    const record = readScene(await library.get("track_/village_R01/track.1s").bytes()).root.trackObjects.find(item => item.kind === "ToMinimap");
    const small = await loadMinimap(library, "track_/village_R01/track.1s", map.metadata ?? { id: "village_R01" }, minimapProjection("village_R01", record), stage.environment, stage.binding, 1, false);
    out.marks = {};
    for (const [name, node] of [["own", small.spotNode], ["other", small.ghostNodes[0]]]) {
      const meshes = [];
      node.updateWorldMatrix(true, true);
      const inverse = node.matrixWorld.clone().invert();
      const todo = [];
      node.traverse(mesh => { if (mesh.isMesh) todo.push(mesh); });
      for (const mesh of todo) {
        const local = inverse.clone().multiply(mesh.matrixWorld), position = mesh.geometry.getAttribute("position"), uv = mesh.geometry.getAttribute("uv"), points = [];
        const point = mesh.position.clone();
        for (let i = 0; i < position.count; i++) { point.fromBufferAttribute(position, i).applyMatrix4(local); points.push([point.x, point.y, point.z, uv?.getX(i) ?? 0, uv?.getY(i) ?? 0]); }
        const material = [mesh.material].flat()[0], texture = material.uniforms?.baseMap?.value ?? material.map, image = texture?.image;
        const label = `mark-${name}-${meshes.length}`;
        if (image) {
          const pixels = image.data ?? (() => { const c = new OffscreenCanvas(image.width, image.height), g = c.getContext("2d"); g.drawImage(image, 0, 0); return g.getImageData(0, 0, image.width, image.height).data; })();
          await picture(label, { width: image.width, height: image.height, pixels });
        }
        meshes.push({ points, faces: mesh.geometry.index ? [...mesh.geometry.index.array] : null, picture: image ? label : null, flip: texture?.flipY, name: mesh.name });
      }
      out.marks[name] = meshes;
    }
  });
  const slots = await loadItemSlotDefinition(library, "normal", { attribute, numbers: deps.numbers, parseBml, decodeTexture: decode,
    findResource: (from, path, container) => from.canonicalCandidates(path).find(entry => entry.sourceName.toLowerCase() === container.toLowerCase()) ?? (() => { throw Error(path); })() });
  await attempt("items", async () => {
    const assets = await loadItemHudAssets(library, deps), names = new Map([...assets.textures].map(([name, image]) => [image, name]));
    for (const [name, image] of assets.textures) await picture(`item/${name}`, image);
    const { textures, ...rest } = assets;
    out.item = JSON.parse(JSON.stringify(rest, (key, value) => {
      if (!value || typeof value !== "object") return value;
      if (value.pixels || names.has(value)) return `item/${names.get(value)}`;
      if (Array.isArray(value.attributes) && Array.isArray(value.children)) { const name = attribute(value, "texture"); return name && assets.textures.has(name) ? `item/${name}` : null; }
      return "right" in value && "bottom" in value ? box(value) : value;
    }));
    out.item.abuseText = await loadAbuseText(library, deps);
    out.item.prompt = await loadInfoCardPrompt(library, deps);
    out.item.descriptions = Object.fromEntries(await loadItemDescriptions(library, deps));
    const resources = slots.resources;
    await resources.prepare([]);
    if (resources.freeze) await picture("item/freeze_slot", resources.freeze);
    if (resources.timer) { await picture("item/slot-timer", resources.timer.texture); out.item.timer = { cell: [resources.timer.glyphWidth, resources.timer.glyphHeight], cells: resources.timer.glyphs }; }
    out.item.small = { rect: box(slots.small.rect), uv: box(slots.small.uvPixels), adjust: slots.small.adjust };
    // Pictures by number: in the slot, small beside a rank row, in notices; the special boosters' animals.
    for (const [folder, pattern, kind] of [["item/slot", /^item(\d+)\.png$/i, "icon"], ["item/slot", /^item_s(\d+)\.png$/i, "small"], ["item/slot", /^animal(\d+)\.png$/i, "animal"],
      ["item/itemStateNotice", /^item(\d+|_none)\.png$/i, "notice"], ["item/lucci", /^plus(\d+)@(?:cn|zz)\.png$/i, "lucci"]]) {
      for (const file of library.files.filter(entry => (entry.canonicalPath ?? entry.virtualPath).toLowerCase().startsWith(`${folder.toLowerCase()}/`))) {
        const match = pattern.exec(file.name ?? "");
        if (match) await attempt(`${kind} ${file.name}`, async () => picture(`${kind}/${match[1]}`, await decode(await file.bytes())));
      }
    }
  });
  await attempt("covers", async () => {
    out.covers = [];
    const cloud = await ItemHudCloud.load(library, { ...deps.cloud, warn: message => { failed[message] = "warning"; } });
    // Each cover is let play through: a hold later on is one of its frames.
    for (const [name, index] of [["cloud0", 0], ["cloud1", 1], ["cloud2", 2], ...cloud.overlays]) await attempt(`cover ${name}`, async () => {
      cloud.sceneTime = (_, tick) => tick;
      const { holdMs, fadeInMs } = cloud.entries[index], want = index < 3 ? [{ opacity: 1, variant: index }] : [undefined, { kind: name, untilMs: 1e9, opacity: 1 }];
      cloud.reset();
      out.covers.push({ ...await cover(name, cloud.runtimes.get(cloud.bindings[index].node).scene.rootObjects, (renderer, ms) => {
        cloud.update(want[0], 1000 + ms, want[1]); cloud.render(renderer, 1600, 900); }, cloud.durations[index] - 1), holdMs, fadeInMs });
    });
    const flash = await ItemHudSlotFlash.load(library, deps.cloud, itemSlotRect(slots, 0, 2));
    out.covers.push(await cover("flash", flash.runtime.scene.rootObjects, (renderer, ms) => { flash.update(1000, 1000 + ms); flash.render(renderer, 1600, 900); }, flash.durationMs - 1));
  });
  await attempt("wrongway", async () => {
    const clip = await loadActionScene(library, "stage_/common/action/wrongway.1s", new Map()), view = new ActionSceneView();
    clip.model.scene.reset(1000);
    out.covers.push(await cover("wrongway", [clip.model.scene.object], (renderer, ms) => view.draw(renderer, clip, 1000 + ms), clip.durationMs - 1));
  });
  await attempt("results", async () => {
    // Every page with eight rows; the picture of the example goes along to compare with.
    const root = document.createElement("div");
    Object.assign(root.style, { position: "fixed", left: 0, top: 0, width: "1600px", height: "900px" });
    document.body.append(root);
    out.results = {};
    const example = JSON.parse(query.get("example") ?? "null");
    for (const [name, layout, gameplay, own] of [["solo", false, "speed", "p1"], ["team1", true, "speed", "p1"], ["team2", true, "speed", "p2"], ["item", false, "item", "p1"], ["itemTeam1", "item-team", "item", "p1"], ["itemTeam2", "item-team", "item", "p2"]]) {
      let made;
      const race = { gameplay, channelName: gameplay === "item" ? "itemIndiCombine" : "speedIndiCombine",
        roster: Array.from({ length: 8 }, (_, i) => ({ playerId: `p${i + 1}`, name: example?.names[i] ?? `车手${i + 1}`, team: layout ? i % 2 + 1 : null })) };
      const view = await MultiplayerResultView.load(library, root, race, own, layout, { ...resultDeps, loadView: async options => { made = options; return resultDeps.loadView(options); } });
      out.results[name] = await page(view.view, made.definition, "result");
      if (example) {
        const results = example.results.map((row, i) => ({ playerId: `p${i + 1}`, ...row }));
        view.show(results, 0, { teamScores: example.teamScores, winningTeam: 1, rewards: Object.fromEntries(results.map((row, i) => [row.playerId, example.rewards[i]])) });
        for (const [at, label] of [[251, "a"], [2000, "b"]]) {
          view.update(at);
          await post(`sample/result-${name}-${label}`, await new Promise(done => view.view.canvas.toBlob(done)));
        }
      }
      view.dispose();
    }
    for (const title of ITEM_RESULT_TITLES) if (title.icon) for (const frame of [1, 2]) await attempt(`title ${title.key}`, async () =>
      picture(`title/${title.key}-${frame}`, await decode(await deps.findResource(library, ["stage_/mqGameFinal/title_icons"], `${title.korean}_${frame}`).bytes())));
    out.titles = ITEM_RESULT_TITLES.map(({ key, chinese, icon }) => ({ key, chinese, icon }));
  });
  await attempt("dyes", async () => {
    // The colour a driver's paint gives to rank rows and map arrows (character item 70).
    out.dyes = {};
  out.teams = (await resultDeps.loadTeams(library)).map(team => team.dyeId);
    for (let id = 1; id < 200; id++) try { out.dyes[id] = (await dyeOf(library, id, 70)).primary & 0xffffff; } catch { /* no such paint */ }
  });
  await attempt("card", async () => {
    // Which track and which kind of race it is, shown while the lights count.
    out.card = { modes: {}, speeds: [], teams: [] };
    const load = (trackId, game) => M7.load({ library, root: document.body, trackDirectory: "village_R01", trackId, trackTitle: trackId, difficulty: 1, game });
    for (const id of ["village_R01", "village_R01_rvs"]) {
      const card = await load(id, { modeKey: "SpeedIndi", speed: 0 });
      if (!card) throw Error("the game does not show it");
      const { frame, label, reverseStamp, layout, difficulty } = card.assets;
      for (const [name, image] of [["frame", frame], ["strips", label], ["reverse", reverseStamp], ["difficulty", difficulty.text], ["bars", difficulty.glyphs]]) if (image) {
        const c = new OffscreenCanvas(image.width, image.height), g = c.getContext("2d");
        g.drawImage(image.image, 0, 0);
        await picture(`card/${name}`, { width: image.width, height: image.height, pixels: g.getImageData(0, 0, image.width, image.height).data });
      }
      Object.assign(out.card, { layout, difficulty: difficulty.layout });
      card.dispose();
    }
    const words = async game => { const card = await load("village_R01", game), { gameLabels } = card; card.dispose(); return gameLabels; };
    for (const [key, game] of Object.entries({ single: { modeKey: "TimeAttack", modeSuffixKey: "indiGame" }, singleTeam: { modeKey: "TimeAttack", modeSuffixKey: "teamGame" },
      speed: { modeKey: "SpeedIndi" }, speedTeam: { modeKey: "SpeedTeam" }, item: { modeKey: "ItemIndi" }, itemTeam: { modeKey: "ItemTeam" } })) out.card.modes[key] = (await words({ ...game, speed: 99 })).gameSpeed;
    for (let speed = 0; speed < 12; speed++) { const { gameSpeed, gameInfo } = await words({ modeKey: "SpeedIndi", speed }); out.card.speeds.push(gameInfo ? gameSpeed : ""); }
    for (const team of [1, 2]) out.card.teams.push((await words({ modeKey: "SpeedTeam", speed: 0, team })).teamName);
  });
  await attempt("random", async () => {
    // The pieces of the notice that the teams were dealt by chance, twice as large but for its ground.
    const drawn = async (name, width, height, scale, paint) => {
      const c = new OffscreenCanvas(width * scale, height * scale), g = c.getContext("2d");
      g.scale(scale, scale); paint(g);
      const image = g.getImageData(0, 0, c.width, c.height);
      await picture(`random/${name}`, { width: c.width, height: c.height, pixels: image.data });
    };
    // At this moment nothing stands on the ground yet; it covers fully in the end.
    await drawn("band", 1600, 180, 1, g => { paintRandomTeamBanner(g, { x: 0, y: 0, width: 1600, height: 180 }, 0.06); const all = g.getImageData(0, 0, 1600, 180); for (let i = 3; i < all.data.length; i += 4) all.data[i] = 255; g.putImageData(all, 0, 0); });
    await drawn("blue", 150, 100, 2, g => drawKart(g, 75, 92, 1.05, TEAM_BLUE, true));
    await drawn("red", 150, 100, 2, g => drawKart(g, 75, 92, 1.05, TEAM_RED, false));
    await drawn("dust", 40, 40, 2, g => { g.fillStyle = "white"; g.beginPath(); g.arc(20, 20, 18, 0, Math.PI * 2); g.fill(); });
    await drawn("title", 400, 160, 2, g => {
      g.translate(200, 80);
      drawShuffleIcon(g, -32, -72, 64, "white", 8);
      Object.assign(g, { font: `bold italic 40px ${FONT}`, textAlign: "center", textBaseline: "middle", lineWidth: 7, lineJoin: "round", strokeStyle: "rgba(0, 0, 0, 0.72)", fillStyle: "white" });
      g.strokeText("队伍随机分配!", 0, 36); g.fillText("队伍随机分配!", 0, 36);
    });
  });
  await attempt("advance", async () => {
    // How far the names' letters reach, from the blank to the tilde: Unity takes whole pixels only.
    const font = new FontFace("Names", Uint8Array.from(await library.canonicalCandidates("gui_/font/SourceHanSansCN-Bold.otf")[0].bytes()).buffer);
    await font.load(); document.fonts.add(font);
    const g = document.createElement("canvas").getContext("2d");
    g.font = "1000px Names";
    out.advance = Array.from({ length: 95 }, (_, i) => g.measureText(String.fromCharCode(32 + i)).width / 1000);
  });
  await attempt("chat", async () => { await picture("chat", await decode(await deps.findResource(library, ["stage_/common"], "ingame_chat_Bg").bytes())); });
  await post("race2d", JSON.stringify(out, (_, value) => value instanceof Map ? Object.fromEntries(value) : value));
} catch (error) { await post("error", String(error?.stack ?? error)); }
