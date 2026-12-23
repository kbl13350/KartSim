// Deterministic 48kHz stereo OfflineAudioContext renderer for KartSim replays.
// Reuses native kart engine/drift/boost/EX/crash/landing/slipstream/countdown SFX and
// official track theme BGM (.ogg) from the game archive library.
import { S } from '../race/race-format.mjs';
import { Q6, Q9, he } from '@game/generated/library.js';
import { spectatorAudioLoadOps, w4 } from '@game/generated/vehicle.js';
import { KartAudioRuntime, loadKartAudio, motorLevel } from '@game/vehicle/kart-audio-runtime.ts';
import { SlipstreamAudio, loadSlipstreamAudio } from '@game/vehicle/slipstream-effects.ts';
import { loadRaceBgmPlaylist } from '@game/timeattack/race-bgm-resources.ts';
import { encodeWavPcm16, retryWithBackoff } from './broadcast-hud-logic.mjs';

const SAMPLE_RATE = 48000;
const STEP_HZ = 60;
const SFX_GAIN = 0.36;
const BGM_GAIN = 0.48;
const COUNTDOWN_GAIN = 0.55;

export { encodeWavPcm16 };

function bufferRms(audioBuffer) {
  if (!audioBuffer || !(audioBuffer.length > 0)) return 0;
  const chCount = Math.max(1, audioBuffer.numberOfChannels);
  const stride = Math.max(1, Math.floor(audioBuffer.length / 120000));
  let sumSq = 0;
  let samples = 0;
  for (let c = 0; c < chCount; c++) {
    const data = audioBuffer.getChannelData(c);
    for (let i = 0; i < data.length; i += stride) {
      const v = data[i];
      sumSq += v * v;
      samples++;
    }
  }
  return samples > 0 ? Math.sqrt(sumSq / samples) : 0;
}

function channelPairRms(ch0, ch1, startIdx = 0, endIdx = ch0.length) {
  const from = Math.max(0, Math.min(ch0.length, startIdx));
  const to = Math.max(from, Math.min(ch0.length, endIdx));
  const len = to - from;
  if (len <= 0) return 0;
  const stride = Math.max(1, Math.floor(len / 120000));
  let sumSq = 0;
  let samples = 0;
  for (let i = from; i < to; i += stride) {
    const a = ch0[i];
    const b = ch1[i];
    sumSq += a * a + b * b;
    samples += 2;
  }
  return samples > 0 ? Math.sqrt(sumSq / samples) : 0;
}

function rmsToDb(rms) {
  return Number((20 * Math.log10(Math.max(1e-6, rms))).toFixed(2));
}

function scheduleBufferAt(ctx, dest, buffer, whenSec, gainValue = 1.0) {
  if (!buffer || !Number.isFinite(whenSec) || whenSec < 0) return false;
  const src = ctx.createBufferSource();
  src.buffer = buffer;
  if (gainValue !== 1.0) {
    const g = ctx.createGain();
    g.gain.value = gainValue;
    src.connect(g).connect(dest);
  } else {
    src.connect(dest);
  }
  src.start(whenSec);
  return true;
}

/**
 * Deterministically render 48kHz stereo SFX + countdown/lap chimes + track theme BGM
 * for [startS, startS + spanSec].
 * Returns { wavBytes, durationSec, sampleRate, bgmLoaded, bgmTrack, bgmError, bgmAttempts,
 *           bgmRmsDb, sfxRmsDb, mixRmsDb, counts }.
 */
export async function renderOfflineRaceAudio({
  library,
  audioConfig,
  chargeBoostBySpeed,
  raceSource,
  slot = 0,
  startS = -3.2,
  spanSec = 10.0,
  trackMeta = null,
}) {
  const safeSpan = Math.max(0.1, Number(spanSec) || 1.0);
  const totalFrames = Math.max(1, Math.ceil(safeSpan * SAMPLE_RATE));
  const offlineCtx = new OfflineAudioContext(2, totalFrames, SAMPLE_RATE);
  // Prevent KartAudioRuntime.start() from prematurely calling offlineCtx.resume()
  // before startRendering() or mid-suspend; our scheduler owns nativeResume().
  const nativeResume = offlineCtx.resume.bind(offlineCtx);
  offlineCtx.resume = () => Promise.resolve();

  // Gentle master soft-limiter prevents hard clipping without ducking BGM under engine roar.
  const masterLimiter = offlineCtx.createDynamicsCompressor();
  masterLimiter.threshold.value = -1.5;
  masterLimiter.knee.value = 4;
  masterLimiter.ratio.value = 4;
  masterLimiter.attack.value = 0.005;
  masterLimiter.release.value = 0.12;
  masterLimiter.connect(offlineCtx.destination);

  // Dedicated SFX compressor keeps kart engine/nitro/drift punchy without crushing BGM.
  const sfxLimiter = offlineCtx.createDynamicsCompressor();
  sfxLimiter.threshold.value = -8;
  sfxLimiter.knee.value = 6;
  sfxLimiter.ratio.value = 8;
  sfxLimiter.attack.value = 0.003;
  sfxLimiter.release.value = 0.08;
  sfxLimiter.connect(masterLimiter);

  const sfxBus = offlineCtx.createGain();
  sfxBus.gain.value = SFX_GAIN;
  sfxBus.connect(sfxLimiter);

  const countdownBus = offlineCtx.createGain();
  countdownBus.gain.value = COUNTDOWN_GAIN;
  countdownBus.connect(masterLimiter);

  const bgmBus = offlineCtx.createGain();
  bgmBus.gain.value = BGM_GAIN;
  bgmBus.connect(masterLimiter);

  const route = (_ctx, source, _group, gain) => {
    if (gain) source.connect(gain).connect(sfxBus);
    else source.connect(sfxBus);
  };
  const ops = { route, setGain: he, setLoop: w4, roadSoundEnabled: () => false };
  const trackId = audioConfig.trackId ?? '';
  const presentationOffsetMs = audioConfig.presentationOffsetMs ?? 10480;

  const [kart, draft, countdownAudio] = await Promise.all([
    loadKartAudio(
      library,
      audioConfig.engineName,
      audioConfig.generation,
      chargeBoostBySpeed,
      offlineCtx,
      trackId,
      spectatorAudioLoadOps,
      (...args) => new KartAudioRuntime(...args, ops),
    ),
    loadSlipstreamAudio(
      library,
      offlineCtx,
      Q9,
      (ctx, charging, burst) => new SlipstreamAudio(ctx, charging, burst, {
        loop: w4,
        connect: (c, source) => route(c, source),
      }),
    ),
    Q6.load(library, offlineCtx, false).catch(() => null),
  ]);

  // Schedule official 3-2-1-GO countdown beeps aligned to elapsed = -3, -2, -1, 0s.
  let countdownSounds = 0;
  if (countdownAudio) {
    for (const beatSec of [-3.0, -2.0, -1.0]) {
      const at = beatSec - startS;
      if (at >= 0 && at < safeSpan - 0.05) {
        if (scheduleBufferAt(offlineCtx, countdownBus, countdownAudio.numberBuffer, at)) {
          countdownSounds++;
        }
      }
    }
    const goAt = 0.0 - startS;
    if (goAt >= 0 && goAt < safeSpan - 0.05) {
      if (scheduleBufferAt(offlineCtx, countdownBus, countdownAudio.goBuffer, goAt)) {
        countdownSounds++;
      }
    }
  }

  // Load official track theme BGM (.ogg) with up to 3 exponential-backoff retries;
  // degrade to SFX-only and report bgmError if all attempts fail.
  let bgmLoaded = false;
  let bgmTrack = '';
  let bgmError = null;
  let bgmAttempts = 0;
  let bgmEffectiveGain = BGM_GAIN;
  let bgmRawRms = 0;
  let bgmActiveRatio = 0;

  const bgmResult = await retryWithBackoff(
    async () => {
      const playlist = await loadRaceBgmPlaylist(
        library,
        trackMeta ?? { id: trackId },
        offlineCtx,
        Q9,
      );
      if (!playlist?.buffers?.[0]) {
        throw new Error(`Empty BGM playlist for ${trackId}`);
      }
      return playlist;
    },
    { maxRetries: 3, baseDelayMs: 250 },
  );
  bgmAttempts = bgmResult.attempts;
  if (bgmResult.ok) {
    const playlist = bgmResult.value;
    const bgmBuffer = playlist.buffers[0];
    bgmRawRms = bufferRms(bgmBuffer);
    const rawDb = rmsToDb(bgmRawRms);
    // Keep BGM clearly audible even on quieter mastered .ogg tracks (target ~-17 dBFS post-gain).
    const boostFactor = rawDb < -14 ? Math.pow(10, Math.min(8, -14 - rawDb) / 20) : 1;
    bgmEffectiveGain = Math.min(0.85, Math.max(BGM_GAIN, BGM_GAIN * boostFactor));

    const bgmStartAt = Math.max(0, -startS);
    if (bgmStartAt < safeSpan && bgmRawRms > 1e-5) {
      const bgmSource = offlineCtx.createBufferSource();
      bgmSource.buffer = bgmBuffer;
      bgmSource.loop = true;
      bgmSource.connect(bgmBus);

      const activeSpan = safeSpan - bgmStartAt;
      bgmActiveRatio = Math.max(0, Math.min(1, activeSpan / safeSpan));
      const fadeInEnd = Math.min(safeSpan, bgmStartAt + 0.3);
      if (bgmStartAt > 0.001) {
        bgmBus.gain.setValueAtTime(0.0001, 0);
        bgmBus.gain.setValueAtTime(0.0001, bgmStartAt);
      } else {
        bgmBus.gain.setValueAtTime(0.0001, 0);
      }
      bgmBus.gain.linearRampToValueAtTime(bgmEffectiveGain, fadeInEnd);
      if (activeSpan > 1.8) {
        const fadeOutStart = Math.max(fadeInEnd, safeSpan - 1.2);
        bgmBus.gain.setValueAtTime(bgmEffectiveGain, fadeOutStart);
        bgmBus.gain.linearRampToValueAtTime(0.0001, safeSpan);
      }
      bgmSource.start(bgmStartAt);
      bgmLoaded = true;
      bgmTrack = playlist.names?.[0] ?? trackId;
    } else if (bgmRawRms <= 1e-5) {
      bgmError = `Decoded BGM buffer silent (rms=${bgmRawRms})`;
    } else {
      bgmError = `BGM start (${bgmStartAt.toFixed(2)}s) >= span (${safeSpan.toFixed(2)}s)`;
    }
  } else {
    bgmError = bgmResult.error;
    console.warn(
      `[offline-audio] track BGM unavailable for ${trackId} after ${bgmAttempts} attempts, continuing with SFX only:`,
      bgmError,
    );
  }

  const raceDuration = raceSource.durationSeconds;
  const totalLaps = Math.max(1, Number(raceSource.race?.metadata?.laps) || 1);
  const counts = { collisions: 0, landings: 0, bursts: 0, countdowns: countdownSounds, laps: 0 };
  let running = false;
  let previous;
  let lastLap = 1;
  let sampleScratch = [];

  const stepAudioAt = audioTime => {
    const raceSeconds = startS + audioTime;
    const ended = raceSource.finished(slot, raceSeconds) || raceSeconds >= raceDuration;
    if (raceSeconds < 0 || ended) {
      if (running) {
        kart.stopRace();
        draft.reset();
        running = false;
      }
      return;
    }

    sampleScratch = raceSource.sample(raceSeconds, sampleScratch);
    const row = sampleScratch[slot];
    if (!row) return;

    const now = presentationOffsetMs + raceSeconds * 1000;
    if (!running) {
      kart.start();
      running = true;
    }
    const speed = Math.hypot(row[S.vx], row[S.vy], row[S.vz]);
    kart.update(now, speed);
    kart.setState(row[S.boosterState], row[S.dualBoosterState]);
    kart.setDriftActive(!!row[S.drifting]);
    kart.setExceedActive(!!row[S.instantAccelerationActive]);

    const curLap = Math.max(1, Math.min(totalLaps, Math.round(Number(row[S.lap]) || 1)));
    if (previous && curLap > lastLap && countdownAudio) {
      const buf = curLap >= totalLaps ? countdownAudio.finalLapBuffer : countdownAudio.lapBuffer;
      if (scheduleBufferAt(offlineCtx, countdownBus, buf, offlineCtx.currentTime)) {
        counts.laps++;
      }
    }
    lastLap = curLap;

    if (previous) {
      const events = raceSource.collisionsBetween(slot, previous.seconds, raceSeconds);
      const collision = events === undefined
        ? (row[S.collisionSequence] > previous.collision
          ? { kind: 'legacy', strength: row[S.collisionStrength] }
          : undefined)
        : events.reduce((best, ev) => (!best || ev.strength > best.strength ? ev : best), undefined);
      if (collision) {
        const before = kart.collisionSource;
        kart.playCollision(collision.strength, now);
        if (kart.collisionSource && kart.collisionSource !== before) {
          counts.collisions++;
        }
      }
      if (row[S.landingSequence] > previous.landing) {
        kart.playLandingShock(true, row[S.landingShockStrength]);
        counts.landings++;
      }
    }

    const burst = !!row[S.draftBurst] && !(previous?.burst);
    if (burst) counts.bursts++;
    draft.update(!!row[S.draftCharging], burst);

    if (kart.source) {
      const { pitch } = motorLevel(speed);
      kart.source.playbackRate.setValueAtTime(pitch, offlineCtx.currentTime);
    }

    previous = {
      collision: row[S.collisionSequence],
      landing: row[S.landingSequence],
      burst: !!row[S.draftBurst],
      seconds: raceSeconds,
    };
  };

  // Drive OfflineAudioContext sequentially at 60Hz via suspend/resume.
  let stepIndex = 1;
  const scheduleNext = () => {
    const sampleT = stepIndex / STEP_HZ;
    if (sampleT >= safeSpan - 0.005) return;
    stepIndex++;
    offlineCtx.suspend(sampleT).then(() => {
      stepAudioAt(sampleT);
      scheduleNext();
      return nativeResume();
    }).catch(() => {});
  };

  stepAudioAt(0);
  scheduleNext();
  const rendered = await offlineCtx.startRendering();

  const ch0 = rendered.getChannelData(0);
  const ch1 = rendered.numberOfChannels > 1 ? rendered.getChannelData(1) : ch0;
  const mixRms = channelPairRms(ch0, ch1);
  const bgmPostRms = bgmLoaded ? bgmRawRms * bgmEffectiveGain * Math.sqrt(bgmActiveRatio) : 0;
  const sfxEstRms = Math.sqrt(Math.max(0, mixRms * mixRms - bgmPostRms * bgmPostRms));
  const wavBytes = encodeWavPcm16([ch0, ch1], SAMPLE_RATE);

  return {
    wavBytes,
    durationSec: rendered.duration,
    sampleRate: SAMPLE_RATE,
    bgmLoaded,
    bgmTrack,
    bgmError,
    bgmAttempts,
    bgmRmsDb: bgmLoaded ? rmsToDb(bgmPostRms) : null,
    sfxRmsDb: rmsToDb(sfxEstRms),
    mixRmsDb: rmsToDb(mixRms),
    counts,
  };
}
