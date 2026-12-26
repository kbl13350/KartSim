// The web client's own gauges in the made-up race of tools/tacho_steps.json, for tools/tacho_check.py: each kind of gauge
// with the separate booster bar and team gauge of the older ones, drawn on a plain ground.
import { cv as kartLook, chooseTachometer, kartResources, vehicleAssetOps } from "@game/generated/vehicle.js";
import { RaceHud, loadRaceHud } from "@game/generated/library.js";
import { QL as updateGauge, JL as renderGauge, eP as drainGauge, tP as GaugeKept } from "@game/generated/world.js";
import { WebGLRenderer, NoToneMapping } from "three";
import { loadGame, loadStage } from "./load.js";

const post = (name, body) => fetch(`/out/${name}`, { method: "POST", body });
const query = new URLSearchParams(location.search), file = JSON.parse(query.get("steps")), wanted = query.get("only")?.split(",");
// The clock of the marks' pulse, |sin(ms / 400)|, begins a round here.
const START = 125664;

async function gaugeOf(library, choice, stage) {
  const config = await vehicleAssetOps.loadTachometerConfig(library, choice), options = { environment: stage.environment, stageBinding: stage.binding, advanceEnvironment: false, convertClientCoordinates: false };
  const root = Object.fromEntries(config.root.attributes.map(item => [item.name, item.value]));
  switch (config.type) {
    case "Tacho1": return [vehicleAssetOps.makeTacho1(config), root];
    case "MqTacho": return [vehicleAssetOps.makeMqTacho(config), root];
    case "NineTacho": return [await vehicleAssetOps.loadNineTacho(config, library, START, options), root];
    case "XGenTacho": return [await vehicleAssetOps.loadXGenTacho(config, library, START, options), root];
    default: return [await vehicleAssetOps.loadV1Tacho(config, library, START, options), root];
  }
}

try {
  const game = await loadGame(), stage = await loadStage(game), { library } = game, karts = {}, choices = new Map(), roots = {}, refused = {};
  await Promise.all((await library.timeAttackGarageCatalog()).karts.map(async row => {
    let resources;
    try { resources = await kartResources(library, row.path, row.systemKey); } catch { return; }  // some have no files of their own
    const look = kartLook(resources.parameter.value), choice = chooseTachometer(look.tachometerType, look.tachometerName, row.engineGrade), key = `${choice.type}-${choice.folder.replace(/[A-Z]/g, letter => letter.toLowerCase() + "_")}`;  // xun and Xun are two gauges
    karts[row.systemKey === "practiceKart" ? 0 : row.itemId] = [key, row.engineGrade];
    choices.set(key, choice);
  }));
  const canvas = new OffscreenCanvas(1600, 900), renderer = new WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.toneMapping = NoToneMapping; renderer.autoClear = false; renderer.setSize(1600, 900, false); renderer.setClearColor(0x4f6f8f, 1);
  const [cx, cy, cw, ch] = file.crop, part = new OffscreenCanvas(cw, ch), draw = part.getContext("2d", { alpha: false });  // black behind the picture, as on the page
  for (const [key, choice] of choices) {
    if (wanted && !wanted.includes(key.normalize("NFC"))) continue;
    const [gauge, root] = await gaugeOf(library, choice, stage);
    roots[key] = root;
    gauge.enableUiSmoothing();
    const nothing = { setLocalMarkerTint() {}, reset() {}, update() {}, render() {}, dispose() {} };
    const assets = await loadRaceHud(library, choice, 0, 0), older = !["XGenTacho", "V1GenTacho", "XunGenTacho"].includes(choice.type);
    const hud = older && new RaceHud(assets, nothing);
    if (hud) { hud.enableUiSmoothing(); hud.ingameShadow.dispose(); hud.ingameShadow.render = () => {}; hud.setTimeInfoVisible(false); }
    const kept = new GaugeKept();
    kept.configure(choice.folder);
    const s = { gaugeRatio: 0, instantGaugeRatio: 0, physicsState: 0, dualBoosterState: 0, dualBoosterMode: 0, exceedActive: 0, chargerCount: 0, chargerActive: 0, speedGauge: 0, draft: 0, manual: 0, team: 0, teamGauge: 0, ...file.set };
    let now = START, step, begin, wallAt = 0, refillAt = 0, settledAt = 0, boostAt, unfoldAt, booster;
    const physics = {
      displaySpeedKmh: () => Math.fround(s.speedKmh), timeAttackTachometerSpeed: () => ({ displaySpeed: Math.fround(s.speedKmh), layerThreshold: s.chargeSpeedKmh }),
      // 1 while the kart unfolds, 2 when it has.
      timeAttackTachometerAnimationState: () => unfoldAt === undefined ? 0 : now - unfoldAt >= s.transformMs ? 2 : 1,
      timeAttackTachometerIncGauge: () => !!s.speedGauge, driveCameraRuntime: () => ({ stateCode: s.physicsState }), dualBoosterMode: () => s.dualBoosterMode, dualBoosterState: () => s.dualBoosterState,
      timeAttackTachometerGauges: () => ({ mainRatio: s.gaugeRatio, instantRatio: s.instantGaugeRatio, wallCompensationEventId: refillAt, instantInterpolationMs: 500, teamRatio: s.teamGauge, teamBooster: !!s.team }),
      timeAttackTachometerCollision: () => ({ crash: s.speedKmh >= s.wallSpeedKmh, charging: !!wallAt && !refillAt, timerEnabled: !!step.refill, collisionAnchorMs: wallAt, refillAnchorMs: refillAt, cooldownMs: s.wallCooldownMs }),
      timeAttackTachometerExceed: () => ({ active: !!s.exceedActive, usable: s.instantGaugeRatio >= s.instantUsableRatio, usableThresholdRatio: s.instantUsableRatio, full: s.instantGaugeRatio === 1 }),
      timeAttackTachometerDriftMaxGauge: () => 3000, timeAttackTachometerCharger: () => ({ count: s.chargerCount, capacity: s.chargerCapacity, active: !!s.chargerActive, durationMs: s.chargerLastsMs }),
      timeAttackTeamGaugeSettledAtMs: () => settledAt,
    };
    let shot = 0;
    for (const [number, next] of file.steps.entries()) {
      if (next.only && !next.only.includes(choice.type)) continue;
      step = next; begin = now;
      const from = { ...s, ...step.set }, before = { ...s };
      Object.assign(s, step.set);
      if (step.wall) wallAt ||= now + file.tickMs; else wallAt = 0;
      if (step.refill) refillAt ||= now + file.tickMs; else if (!step.wall) refillAt = 0;
      if (gauge.setManualBoostAlarm) gauge.setManualBoostAlarm(!!s.manual);
      while (now - begin < step.ms) {
        now += file.tickMs;
        const at = now - begin, first = at === file.tickMs;
        for (const [name, value] of Object.entries(step.to ?? {})) s[name] = from[name] + (value - from[name]) * Math.min(1, at / step.ms);
        if (first && step.boost) { boostAt = now; booster = step.boost; } else if (boostAt !== undefined && now - boostAt >= 3000) { boostAt = undefined; s.physicsState = 0; }
        if (s.speedKmh > s.chargeSpeedKmh || s.physicsState > 2 && s.physicsState < 12) unfoldAt ??= now; else unfoldAt = undefined;
        if (first && s.gaugeFullSequence > (before.gaugeFullSequence ?? 0)) { drainGauge(gauge); hud?.startBoostGaugeFull?.(); }
        if (first && step.set?.teamFull) { settledAt = now; hud?.startTeamBoostGaugeFull?.(); }
        hud?.update?.({ body: {}, ghosts: [], currentLap: 1, totalLaps: 1, elapsedMs: 0, bestMs: 0, boostRatio: s.gaugeRatio, teamBoostRatio: s.teamGauge, teamBooster: !!s.team, speedSlots: [-1, -1], speedSlotDisabled: [false, false], speedSlotWindowStartMs: 0 }, now, 1600, 900);
        let broken = false;
        try { updateGauge(gauge, physics, now, now, now, 0, kept.update(now, first && s.gaugePreserveSequence > (before.gaugePreserveSequence ?? 0)), booster, !!s.draft); }
        // Some gauges lack a part that the web client asks for in one state: there it shows nothing to compare with.
        catch (error) { broken = true; refused[`${key} ${step.name}`] = String(error); }
        booster = undefined;
        if (!step.shots.some(ms => ms > at - file.tickMs && ms <= at)) continue;
        if (broken) { shot++; continue; }
        renderer.clear();
        hud?.render?.(renderer, 1600, 900);
        renderGauge(gauge, renderer);
        // What the picture lets through is black on the page.
        draw.fillRect(0, 0, cw, ch);
        draw.drawImage(canvas, cx, cy, cw, ch, 0, 0, cw, ch);
        await post(`${key}/${String(shot++).padStart(3, "0")}-${step.name}-${step.shots.find(ms => ms > at - file.tickMs && ms <= at)}`, await part.convertToBlob());
      }
    }
    gauge.dispose(); hud?.dispose?.();
  }
  await post("done", JSON.stringify({ karts, roots, refused }));
} catch (error) { await post("error", String(error?.stack ?? error)); }
