// Official KartSim native WebGL racing HUD (minimap, nitro slots, lap/clock,
// rank board, native tachometer/EX gauge, and Action2D start/lap/finish banners).
// Renders directly into the WebGL backbuffer so zero-copy WebCodecs stays 100+ fps.
import { Vector2 } from 'three';
import { S } from '../race/race-format.mjs';
import { H2, $2 } from '@game/generated/formats.js';
import { eI, oI, tI, hI, dI } from '@game/generated/library.js';
import { spectatorVehicleAssetOps } from '@game/generated/vehicle.js';
import { QL, JL, eP } from '@game/generated/world.js';

const NOOP_MINIMAP = {
  setLocalMarkerTint() {},
  reset() {},
  update() {},
  render() {},
  dispose() {},
};

function bodyFromRow(row) {
  return {
    position: { x: row[S.x], y: row[S.y], z: row[S.z] },
    right: { x: row[S.rightX], y: row[S.rightY], z: row[S.rightZ] },
    up: { x: row[S.upX], y: row[S.upY], z: row[S.upZ] },
    forward: { x: row[S.forwardX], y: row[S.forwardY], z: row[S.forwardZ] },
  };
}

function buildPhysicsAdapter(row, hudRow) {
  const kmh = Math.max(0, Number(row[S.kmh]) || 0);
  const boosterState = Number(row[S.boosterState]) || 0;
  const dualMode = Number(row[S.dualMode]) || 0;
  const dualBoosterState = Number(row[S.dualBoosterState]) || 0;
  const instantActive = !!row[S.instantAccelerationActive];

  const hasHud = Array.isArray(hudRow) && hudRow.length >= 17;
  const mainRatio = hasHud ? Math.max(0, Math.min(1, Number(hudRow[0]) || 0)) : 0;
  const teamRatio = hasHud ? Math.max(0, Math.min(1, Number(hudRow[1]) || 0)) : 0;
  const teamBooster = hasHud ? Boolean(hudRow[2]) : false;
  const instantRatio = hasHud
    ? Math.max(0, Math.min(1, Number(hudRow[3]) || 0))
    : (instantActive ? 1 : 0);
  const exceedActive = hasHud ? Boolean(hudRow[4]) : instantActive;
  const exceedUsable = hasHud ? Boolean(hudRow[5]) : false;
  const exceedFull = hasHud ? Boolean(hudRow[6]) : false;
  const usableThresholdRatio = hasHud ? Math.max(0, Math.min(1, Number(hudRow[7]) || 0.5)) : 0.5;
  const slot0 = hasHud && Number.isFinite(hudRow[8]) ? Math.trunc(hudRow[8]) : -1;
  const slot1 = hasHud && Number.isFinite(hudRow[9]) ? Math.trunc(hudRow[9]) : -1;
  const slotDis0 = hasHud ? Boolean(hudRow[10]) : false;
  const slotDis1 = hasHud ? Boolean(hudRow[11]) : false;
  const incGauge = hasHud ? Math.max(0, Number(hudRow[12]) || 0) : 0;
  const chargerCount = hasHud ? Math.max(0, Math.trunc(Number(hudRow[13]) || 0)) : 0;
  const chargerCap = hasHud ? Math.max(0, Math.trunc(Number(hudRow[14]) || 0)) : 0;
  const layerThreshold = hasHud ? (Number(hudRow[15]) || 190) : 190;
  const windowStartMs = hasHud ? Math.max(0, Math.trunc(Number(hudRow[16]) || 0)) : 0;

  const body = bodyFromRow(row);
  return {
    body,
    displaySpeedKmh: () => kmh,
    driveCameraRuntime: () => ({ stateCode: boosterState }),
    dualBoosterMode: () => dualMode,
    dualBoosterState: () => dualBoosterState,
    timeAttackTachometerSpeed: () => ({ displaySpeed: kmh, layerThreshold }),
    timeAttackTachometerGauges: () => ({
      mainRatio,
      instantRatio,
      wallCompensationEventId: 0,
      instantInterpolationMs: 500,
      teamRatio,
      teamBooster,
    }),
    timeAttackTachometerExceed: () => ({
      active: exceedActive,
      usable: exceedUsable,
      usableThresholdRatio,
      full: exceedFull,
    }),
    timeAttackTachometerDriftMaxGauge: () => 4000,
    timeAttackTachometerIncGauge: () => incGauge,
    timeAttackTachometerCharger: () => ({
      count: chargerCount,
      capacity: chargerCap,
      active: false,
      durationMs: 0,
    }),
    timeAttackTachometerCollision: () => ({
      crash: false,
      charging: false,
      timerEnabled: false,
      collisionAnchorMs: 0,
      refillAnchorMs: 0,
      cooldownMs: 0,
    }),
    timeAttackTeamGaugeSettledAtMs: () => 0,
    timeAttackTachometerAnimationState: () => 0,
    timeAttackSpeedSlots: () => [slot0, slot1],
    timeAttackSpeedSlotDisabled: () => [slotDis0, slotDis1],
    timeAttackSpeedSlotWindowStartMs: () => windowStartMs,
  };
}

async function loadTachometerRenderer(library, visual, engineGrade, environment, stageBinding) {
  const ops = spectatorVehicleAssetOps;
  const selection = ops.tachometerSelection(visual.tachometerType, visual.tachometerName, engineGrade);
  // Strictly follow official web client defaults: classicHud = false, xmasHud = false.
  const classicHud = ops.useClassicHud(false, engineGrade, selection, ops.resourceVersion('p3553'));
  if (classicHud) {
    return {
      selection,
      classicHud,
      renderer: await ops.loadClassicTachometer(),
    };
  }
  const config = await ops.loadTachometerConfig(library, selection);
  if (config.type === 'Tacho1') {
    return { selection, classicHud, renderer: ops.makeTacho1(config) };
  }
  if (config.type === 'MqTacho') {
    return { selection, classicHud, renderer: ops.makeMqTacho(config) };
  }
  const options = {
    environment,
    stageBinding,
    advanceEnvironment: false,
    convertClientCoordinates: false,
  };
  if (config.type === 'NineTacho') {
    return { selection, classicHud, renderer: await ops.loadNineTacho(config, library, 0, options) };
  }
  if (config.type === 'V1GenTacho' || config.type === 'XunGenTacho') {
    return { selection, classicHud, renderer: await ops.loadV1Tacho(config, library, 0, options) };
  }
  if (config.type === 'XGenTacho') {
    return { selection, classicHud, renderer: await ops.loadXGenTacho(config, library, 0, options) };
  }
  throw new Error(`Unsupported native tachometer type: ${config.type}`);
}

export class NativeRaceHud {
  constructor({ gameplayUi, tachometer, action2D }) {
    this.gameplayUi = gameplayUi;
    this.tachometer = tachometer;
    this.action2D = action2D;
    this.disposed = false;
    this._size = new Vector2();
    this.lastTickMs = undefined;
    this.prevBoosterState = 0;
    this.lastLap = 1;
    this.startedBanner = false;
    this.finishedBanner = false;
  }

  static async load({ library, map, nativeCar, participantCount = 1 }) {
    const visual = nativeCar?.asset?.visual;
    if (!visual) throw new Error('NativeRaceHud missing kart visual metadata');
    const engineGrade = Number(nativeCar?.audioConfig?.generation) || 12;
    const tachoBundle = await loadTachometerRenderer(
      library,
      visual,
      engineGrade,
      map.environment,
      map.stageBinding,
    );
    const definition = await eI(library, tachoBundle.selection, 0, engineGrade, false);
    const ghostCount = Math.max(0, participantCount - 1);
    let minimap = NOOP_MINIMAP;
    if (map.minimap && map.minimap.scale > 0 && map.minimap.canvasWidth > 0 && map.minimap.canvasHeight > 0) {
      try {
        minimap = await oI(
          library,
          map.path,
          map.metadata,
          map.minimap,
          map.environment,
          map.stageBinding,
          ghostCount,
        );
      } catch (err) {
        console.warn('[native-hud] minimap load skipped:', err?.message || err);
      }
    }
    const gameplayUi = new tI(definition, minimap);
    if (tachoBundle.classicHud) {
      try {
        await gameplayUi.loadClassicBoost(library, false);
      } catch (err) {
        console.warn('[native-hud] classic boost load skipped:', err?.message || err);
      }
    }
    gameplayUi.enableUiSmoothing?.();
    tachoBundle.renderer?.enableUiSmoothing?.();

    let action2D = null;
    try {
      action2D = new dI(await hI(library, false));
      action2D.enableUiSmoothing?.();
    } catch (err) {
      console.warn('[native-hud] action2D load skipped:', err?.message || err);
    }

    return new NativeRaceHud({
      gameplayUi,
      tachometer: tachoBundle.renderer,
      action2D,
    });
  }

  reset() {
    if (this.disposed) return;
    this.lastTickMs = undefined;
    this.prevBoosterState = 0;
    this.lastLap = 1;
    this.startedBanner = false;
    this.finishedBanner = false;
    this.gameplayUi?.reset?.();
    this.action2D?.reset?.();
  }

  updateAndRender({
    renderer,
    elapsed,
    presentationMs,
    raceStartMs = 10480,
    finishSeconds = null,
    row,
    nativeHudRow,
    lap,
    totalLaps,
    bestLapMs,
    rankInfo,
    ghostRows = [],
    finished = false,
    skipDraw = false,
  }) {
    if (this.disposed || !renderer || !row) return;
    const tickMs = Math.max(0, Math.trunc(Number(presentationMs) || 0)) >>> 0;
    const clampedRaceSec = finished && Number.isFinite(finishSeconds) && finishSeconds > 0
      ? finishSeconds
      : Math.max(0, Number(elapsed) || 0);
    const elapsedMs = Math.max(0, Math.trunc(clampedRaceSec * 1000));
    const safeTotalLaps = Math.max(1, Math.trunc(Number(totalLaps) || 1));
    const safeLap = Math.max(1, Math.min(safeTotalLaps, Math.trunc(Number(lap) || 1)));

    const discontinuity = this.lastTickMs === undefined || tickMs < this.lastTickMs;
    if (discontinuity) {
      this.gameplayUi?.reset?.();
      this.action2D?.reset?.();
      this.prevBoosterState = 0;
      this.lastLap = safeLap;
      this.startedBanner = elapsed > 1.2;
      this.finishedBanner = false;
    }

    const physics = buildPhysicsAdapter(row, nativeHudRow);
    const boosterState = Number(row[S.boosterState]) || 0;
    const wasNitro = this.prevBoosterState === 3 || this.prevBoosterState === 4;
    const isNitro = boosterState === 3 || boosterState === 4;
    if (!discontinuity && isNitro && !wasNitro) {
      try {
        eP(this.tachometer);
      } catch { /* non-V1/XGen tachometer */ }
    }
    this.prevBoosterState = boosterState;

    if (this.action2D) {
      // Official start@zz countdown (X00): 0..1s='3', 1..2s='2', 2..3s='1', 3..4s='GO!'.
      // Anchor startTick to raceStartMs - 3000 so 'GO!' lands at elapsed === 0.000s.
      const countdownStartMs = Math.max(1, Math.trunc((Number(raceStartMs) || 10480) - 3000)) >>> 0;
      if (!this.startedBanner && elapsed < 1.1) {
        this.action2D.scheduleStart(countdownStartMs);
        if (tickMs >= countdownStartMs) {
          this.action2D.activatePending?.(countdownStartMs);
          if (tickMs > countdownStartMs + 250) {
            this.action2D.active?.animation?.frame?.(countdownStartMs + 250);
          }
        }
        this.startedBanner = true;
      }
      if (!discontinuity && !finished && safeLap > this.lastLap && safeLap > 1) {
        if (safeLap >= safeTotalLaps) {
          this.action2D.showFinalLap(tickMs);
        } else {
          try {
            this.action2D.showLap(safeLap, tickMs);
          } catch { /* ignore unsupported lap banner */ }
        }
      }
      if (!this.finishedBanner && finished) {
        const finishAnchorMs = Number.isFinite(finishSeconds) && finishSeconds > 0
          ? (Math.max(1, Math.trunc((Number(raceStartMs) || 10480) + finishSeconds * 1000)) >>> 0)
          : tickMs;
        this.action2D.showFinish(finishAnchorMs);
        if (tickMs >= finishAnchorMs) {
          this.action2D.activatePending?.(finishAnchorMs);
          if (tickMs > finishAnchorMs + 250) {
            this.action2D.active?.animation?.frame?.(finishAnchorMs + 250);
          }
        }
        this.finishedBanner = true;
      }
    }
    this.lastLap = safeLap;
    this.lastTickMs = tickMs;

    const gauges = physics.timeAttackTachometerGauges();
    const ghosts = ghostRows.map(bodyFromRow);
    const hudInput = {
      body: physics.body,
      currentLap: safeLap,
      totalLaps: safeTotalLaps,
      elapsedMs,
      bestMs: Number.isFinite(bestLapMs) && bestLapMs > 0 ? Math.trunc(bestLapMs) : undefined,
      speedSlots: physics.timeAttackSpeedSlots(),
      speedSlotDisabled: physics.timeAttackSpeedSlotDisabled(),
      speedSlotWindowStartMs: physics.timeAttackSpeedSlotWindowStartMs(),
      boostRatio: gauges.mainRatio,
      teamBoostRatio: gauges.teamRatio,
      teamBooster: gauges.teamBooster,
      ...(rankInfo ? { rank: rankInfo } : {}),
      ghosts,
    };

    this.gameplayUi.update(hudInput, tickMs, H2, $2);
    const draftOn = Boolean(row[S.draftCharging]) && !finished;
    QL(this.tachometer, physics, tickMs, tickMs, tickMs, 0, false, undefined, draftOn);

    if (skipDraw) return;

    // Official HUD shaders and Play1S panels issue setViewport in 1600x900 design space.
    // Remap numeric setViewport(x, y, w, h) into the actual logical renderer size while
    // passing Vector4 restores straight through untouched.
    renderer.getSize(this._size);
    const rw = this._size.x;
    const rh = this._size.y;
    if (!(rw > 0) || !(rh > 0)) return;
    const scale = Math.min(rw / H2, rh / $2);
    const ox = (rw - H2 * scale) * 0.5;
    const oy = (rh - $2 * scale) * 0.5;
    const origSetViewport = renderer.setViewport;
    const prevAutoClear = renderer.autoClear;

    renderer.setViewport = function mappedSetViewport(x, y, w, h) {
      if (typeof x === 'object' && x !== null) {
        return origSetViewport.call(this, x);
      }
      return origSetViewport.call(this, ox + x * scale, oy + y * scale, w * scale, h * scale);
    };

    try {
      renderer.autoClear = false;
      renderer.clearDepth();
      this.gameplayUi.render(renderer, H2, $2);
      renderer.clearDepth();
      JL(this.tachometer, renderer);
      if (this.action2D) {
        renderer.clearDepth();
        this.action2D.render(renderer, tickMs, H2, $2);
      }
    } finally {
      renderer.setViewport = origSetViewport;
      renderer.setViewport(0, 0, rw, rh);
      renderer.autoClear = prevAutoClear;
    }
  }

  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    this.gameplayUi?.dispose?.();
    this.tachometer?.dispose?.();
    this.action2D?.dispose?.();
  }
}
