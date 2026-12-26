// The web client's own race display of the made-up races in tools/race2d_scenes.json, one picture each on a plain ground:
// what DevDisplay.cs shows of the same races is laid beside them.
import { ActionPanel, RaceHud, loadRaceHud, loadBanners, loadMinimap, itemHudDependencies, multiplayerResultDependencies } from "@game/generated/library.js";
import { y9 as readScene, We as dyeOf } from "@game/generated/formats.js";
import { ItemHud } from "@game/ui/item-hud.ts";
import { itemSlotInput } from "@game/ui/multiplayer-race-hud.ts";
import { MultiplayerResultView } from "@game/ui/multiplayer-result-view.ts";
import { paintRandomTeamBanner } from "@game/ui/random-team-art.ts";
import { randomTeamNoticeProgress } from "@game/ui/random-team-notice.ts";
import { minimapProjection } from "@game/resources/minimap-projection.ts";
import { WebGLRenderer, NoToneMapping } from "three";
import { loadGame, loadStage, loadTrack } from "./load.js";

const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const GROUND = 0x4f6f8f;

/** The item display's state (item-hud-state.ts) out of the fields of ItemFeed; times in the file count back from now. */
function itemState(feed, now) {
  const at = ms => ms === undefined ? undefined : now - ms;
  return {
    slots: feed.slots ?? [-1, -1], capacity: feed.slots?.length ?? 2, slotRounds: feed.slotRounds, slotIcons: feed.slotIcons?.map(icon => icon ?? undefined), reorderProgress: feed.reorder,
    lock: feed.lockLeftMs ? { remainingMs: feed.lockLeftMs } : undefined, timeBomb: feed.timeBombLeftMs ? { remainingMs: feed.timeBombLeftMs } : undefined,
    changers: { slot: feed.slotChangers === -1 ? "infinite" : feed.slotChangers ?? 0, item: feed.itemChangers === -1 ? "infinite" : feed.itemChangers ?? 0, slotUsable: !!feed.slotUsable, itemUsable: !!feed.itemUsable },
    aim: feed.aim ? { phase: feed.aim, x: feed.aimAt[0], y: feed.aimAt[1], progress: feed.aimProgress } : undefined, warning: feed.warning,
    cloud: feed.cloud ? { opacity: feed.cloud, variant: feed.cloudVariant ?? 0 } : undefined,
    overlay: feed.overlay ? { kind: feed.overlay, untilMs: at(feed.overlayUntil), opacity: feed.overlayOpacity } : undefined,
    startItemFlash: at(feed.startItemFlash), abuseUntil: feed.abuseUntil === undefined ? undefined : now + feed.abuseUntil, lucci: feed.lucci ? { amount: feed.lucci, atMs: at(feed.lucciAt) } : undefined,
    tutorial: feed.tutorial, talisman: feed.talisman ? { keys: feed.talisman, done: feed.talismanDone } : undefined, infoCard: feed.infoCard === undefined ? undefined : { itemIdx: feed.infoCard },
    notices: (feed.notices ?? []).map(([good, itemIdx, text, age]) => ({ kind: good ? "good" : "bad", itemIdx, text, at: at(age) })),
    log: (feed.log ?? []).map(([attacker, victim, itemIdx, team, failed, age]) => ({ attacker, victim, itemIdx, failed, team: ["solo", "red", "blue"][team], at: at(age) })),
    scan: feed.scan?.map(([playerId, slots]) => ({ playerId, slots })),
  };
}

/** A point of the road `metres` from the start line and the way it goes there, over the closed line of the track's points. */
function along(route, metres, side) {
  const length = i => Math.hypot(route[(i + 1) % route.length][0] - route[i][0], route[(i + 1) % route.length][1] - route[i][1]);
  let total = 0, i = 0;
  for (let k = 0; k < route.length; k++) total += length(k);
  metres = (metres % total + total) % total;
  while (metres > length(i)) metres -= length(i++);
  const [a, b] = [route[i], route[(i + 1) % route.length]], step = length(i), aim = [(b[0] - a[0]) / step, (b[1] - a[1]) / step];
  return { at: [a[0] + aim[0] * metres - aim[1] * side, a[1] + aim[1] * metres + aim[0] * side], aim };
}

try {
  const query = new URLSearchParams(location.search), file = JSON.parse(query.get("scenes")), wanted = query.get("only")?.split(",");
  const game = await loadGame(), stage = await loadStage(game), { library } = game;
  const font = new FontFace("P3528 Source Han Sans CN Ready", Uint8Array.from(await library.canonicalCandidates("gui_/font/SourceHanSansCN-Bold.otf")[0].bytes()).buffer);
  await font.load(); document.fonts.add(font);
  const map = await loadTrack(game, file.track), route = map.data.sections.flatMap(section => section.frames.map(frame => [frame.position.x, frame.position.z]));
  // Where everybody stands, for the client's page (Online/DevDisplay.cs).
  await post("places", JSON.stringify({ route, racers: file.racers.map(racer => along(route, file.at + racer.ahead, racer.side)) }));
  const record = readScene(await library.get(`track_/${file.track}/track.1s`).bytes()).root.trackObjects.find(item => item.kind === "ToMinimap");
  const canvas = new OffscreenCanvas(1600, 900), renderer = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.toneMapping = NoToneMapping; renderer.autoClear = false; renderer.setSize(1600, 900, false); renderer.setClearColor(GROUND, 1);
  const dyes = await Promise.all(file.racers.map(async ({ dye }) => dye ? (await dyeOf(library, dye, 70)).primary & 0xffffff : undefined));

  const teamDyes = await Promise.all((await multiplayerResultDependencies.loadTeams(library)).map(async ({ dyeId }) => (await dyeOf(library, dyeId, 70)).primary & 0xffffff)), ownDyes = dyes;

  for (const [name, scene] of Object.entries(file.scenes)) {
    const dyes = scene.team ? ownDyes.map((_, i) => teamDyes[i % 2]) : ownDyes;
    if (scene.song || wanted && !wanted.includes(name)) continue;
    const now = scene.ms ?? 65000, racers = file.racers.map((racer, i) => ({ ...racer, ...scene.change?.[i], id: `p${i + 1}`, own: i === scene.own }));
    if (scene.results) {
      const root = document.createElement("div"), layout = scene.team ? scene.items ? "item-team" : true : false;
      Object.assign(root.style, { position: "fixed", left: 0, top: 0, width: "1600px", height: "900px" });
      document.body.append(root);
      const view = await MultiplayerResultView.load(library, root, { gameplay: scene.items ? "item" : "speed", channelName: scene.items ? "itemIndiCombine" : "speedIndiCombine",
        roster: racers.map((racer, i) => ({ playerId: racer.id, name: racer.name, team: scene.team ? i % 2 + 1 : null })) }, `p${scene.own + 1}`, layout, multiplayerResultDependencies);
      view.show(file.results.map((row, i) => ({ playerId: `p${i + 1}`, rank: i + 1, ...row })), 0, { teamScores: { 1: file.teamScores[0], 2: file.teamScores[1] }, winningTeam: 1,
        rewards: Object.fromEntries(file.results.map(({ reward: [exp, lucci, coupon, koin] }, i) => [`p${i + 1}`, { exp, lucci, coupon, koin }])) });
      view.update(2000);
      const ground = new OffscreenCanvas(1600, 900), g = ground.getContext("2d");
      g.fillStyle = `#${GROUND.toString(16)}`; g.fillRect(0, 0, 1600, 900); g.drawImage(view.view.canvas, 0, 0, 1600, 900);
      await post(`web/${name}`, await ground.convertToBlob());
      view.dispose(); root.remove();
      continue;
    }
    const assets = await loadRaceHud(library, { type: "XunGenTacho", folder: "xun" }, 0, 0);
    const minimap = await loadMinimap(library, `track_/${file.track}/track.1s`, map.metadata ?? { id: file.track }, minimapProjection(file.track, record), stage.environment, stage.binding, racers.length - 1, false);
    const hud = new RaceHud(scene.items ? { ...assets, boostVisible: false, teamBoostVisible: false } : { ...assets, boostVisible: false, teamBoostVisible: true }, minimap);
    hud.enableUiSmoothing(); hud.setLocalMarkerTint(dyes[scene.own]);
    const items = scene.items && await ItemHud.load(library, itemHudDependencies, { capacity: scene.feed.slots.length, slots: assets.items });
    const banners = new ActionPanel(await loadBanners(library, true));
    const body = racer => { const { at, aim } = along(route, file.at + racer.ahead, racer.side); return { position: { x: at[0], y: 0, z: at[1] }, forward: { x: aim[0], y: 0, z: aim[1] }, up: { x: 0, y: 1, z: 0 }, right: { x: aim[1], y: 0, z: -aim[0] } }; };
    const rows = racers.map((racer, i) => ({ participantId: racer.id, slot: i, rank: i + 1, local: racer.own, color: dyes[i], finished: !!racer.finish, out: !!racer.out, disconnected: !!racer.dis,
      name: racer.ping && !racer.dis ? `${racer.name}（${racer.ping}ms）` : racer.name }));
    if (scene.deadline) banners.setFinishDeadline(now + scene.deadline);
    if (scene.banner) banners[{ winner: "showWinner", finish: "showFinish", retire: "showRetire", raceOver: "showRaceOver", lap: "showLap" }[scene.banner]](...(scene.banner === "lap" ? [2] : []), now - scene.bannerAge);
    if (scene.teamFull) hud.startTeamBoostGaugeFull();
    const from = scene.items ? now - (scene.since ?? 1000) : now - (scene.teamFull ?? 600), own = body(racers[scene.own]);
    const input = { body: own, currentLap: 2, totalLaps: 3, elapsedMs: scene.finished ?? now, bestMs: 31230, boostRatio: 0.4, teamBoostRatio: scene.teamGauge ?? 0, teamBooster: !!scene.team,
      rank: { rank: scene.own + 1, riderCount: racers.length, rows }, speedSlots: [0, 1].map(i => i < (scene.boosters ?? 0) ? 6 : -1), speedSlotDisabled: [false, false], speedSlotWindowStartMs: 0,
      ghosts: racers.flatMap((racer, i) => racer.own || racer.out ? [] : [{ ...body(racer), markerTint: dyes[i] }]) };
    for (const before of [600, 0]) hud.update(input, from - before, 1600, 900);
    if (items) for (const [state, start] of [[{ ...scene.feed, infoCard: undefined, startItemFlash: undefined, overlay: undefined, cloud: undefined, ...scene.before }, from - 500], [scene.feed, from]]) {
      for (let t = start; t <= (state === scene.feed ? now : from - 20); t = t === now ? now + 1 : Math.min(now, t + 16)) {
        items.setState(itemState(state, now)); items.update(t, hud); 
        if (t === start) await items.slots.resources.prepare(scene.feed.slots);
        if (t % 160 < 16) await new Promise(done => setTimeout(done, 1));
      }
    }
    for (let t = from; t <= now; t = t === now ? now + 1 : Math.min(now, t + 16)) {
      const state = items && itemState(scene.feed, now);
      hud.update({ ...input, ...(items ? itemSlotInput(state) : {}) }, t, 1600, 900);
    }
    if (scene.feed?.slotIcons) await new Promise(done => setTimeout(done, 300));
    if (items) hud.update({ ...input, ...itemSlotInput(itemState(scene.feed, now)) }, now, 1600, 900);
    renderer.clear();
    // After the finish the race's figures are gone (race-presenter-render.ts); two black bars come in, which this page leaves out.
    if (!scene.banner || scene.banner === "lap") { items?.renderUnder(renderer, 1600, 900); hud.render(renderer, 1600, 900); items?.renderOver(renderer, 1600, 900); }
    for (let t = now - (scene.bannerAge ?? 0); t <= now; t = t === now ? now + 1 : Math.min(now, t + 16)) 
      if (t < now) { banners.activatePending(t); banners.active?.animation.frame(t); } else banners.render(renderer, t, 1600, 900);
    // Black behind the picture, as on the page.
    const seen = new OffscreenCanvas(1600, 900);
    seen.getContext("2d", { alpha: false }).drawImage(canvas, 0, 0);
    await post(`web/${name}`, await seen.convertToBlob());
    hud.dispose(); items?.dispose(); banners.dispose();
  }
  // The notice of dealt teams, at the moments DevDisplay.cs takes.
  if (!wanted || wanted.includes("random")) for (const ms of [260, 520, 1300, 2400]) {
    const canvas = new OffscreenCanvas(1600, 900), context = canvas.getContext("2d", { alpha: false });
    context.fillStyle = `#${GROUND.toString(16)}`; context.fillRect(0, 0, 1600, 900);
    paintRandomTeamBanner(context, { x: 0, y: 330, width: 1600, height: 180 }, randomTeamNoticeProgress(ms));
    await post(`web/random-${ms}`, await canvas.convertToBlob());
  }
  await post("done", "");
} catch (error) { await post("error", String(error?.stack ?? error)); }
