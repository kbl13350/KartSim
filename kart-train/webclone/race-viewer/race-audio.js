import { S } from '../race/race-format.mjs';
import { Q9, he } from '@game/generated/library.js';
import { spectatorAudioLoadOps, w4 } from '@game/generated/vehicle.js';
import { KartAudioRuntime, loadKartAudio, motorLevel } from '@game/vehicle/kart-audio-runtime.ts';
import { SlipstreamAudio, loadSlipstreamAudio } from '@game/vehicle/slipstream-effects.ts';

/** One audio owner for the watched kart; no audio instances belong to the other seven cars. */
export class RaceAudio {
  constructor(library, config, chargeBoostBySpeed, onChange, raceSource) {
    Object.assign(this, { library, config, chargeBoostBySpeed, onChange, raceSource });
    this.trackId = config.trackId ?? '';
    this.presentationOffsetMs = config.presentationOffsetMs ?? 10480;
    this.volume = .4;
    this.enabled = false;
    this.owner = undefined;
    this.running = false;
    this.counts = { collisions: 0, landings: 0, bursts: 0 };
  }

  async enable() {
    this.enabled = true;
    this.error = undefined;
    try {
      if (!this.context) {
        this.context = new AudioContext();
        this.master = this.context.createGain();
        this.master.gain.value = this.volume;
        this.analyser = this.context.createAnalyser();
        this.analyser.fftSize = 256;
        this.wave = new Float32Array(this.analyser.fftSize);
        this.master.connect(this.analyser).connect(this.context.destination);
      }
      // A fresh embed may not have a gesture yet. Load the graph anyway and let the next
      // gesture resume the context instead of leaving the sound button stuck on "loading".
      await Promise.race([this.context.resume().catch(() => {}),
        new Promise(resolve => setTimeout(resolve, 250))]);
      if (!this.loading && !this.kart) {
        const route = (context, source, _group, gain) => {
          if (gain) source.connect(gain).connect(this.master);
          else source.connect(this.master);
        };
        const ops = { route, setGain: he, setLoop: w4, roadSoundEnabled: () => false };
        this.loading = Promise.all([
          loadKartAudio(this.library, this.config.engineName, this.config.generation,
            this.chargeBoostBySpeed, this.context, this.trackId, spectatorAudioLoadOps,
            (...args) => new KartAudioRuntime(...args, ops)),
          loadSlipstreamAudio(this.library, this.context, Q9,
            (context, charging, burst) => new SlipstreamAudio(context, charging, burst,
              { loop: w4, connect: (ctx, source) => route(ctx, source) })),
        ]).then(([kart, draft]) => {
          if (!draft.chargingBuffer || !draft.draftBuffer) throw Error('缺少原版尾流音效资源');
          this.kart = kart; this.draft = draft;
        }).finally(() => { this.loading = undefined; });
      }
      this.onChange();
      await this.loading;
    } catch (error) {
      this.error = error.message;
      this.enabled = false;
      this.reset();
      console.error('比赛音效载入失败', error);
    }
    this.onChange();
  }

  disable() { this.enabled = false; this.reset(); this.onChange(); }

  setVolume(value) {
    this.volume = Math.max(0, Math.min(1, value));
    if (this.master) this.master.gain.setValueAtTime(this.volume, this.context.currentTime);
    this.onChange();
  }

  reset() {
    this.kart?.stopRace();
    this.draft?.reset();
    if (this.kart) this.kart.lastCollisionMs = undefined;
    this.owner = undefined; this.running = false; this.previous = undefined;
    this.previousMs = undefined;
    this.lastCollision = undefined;
  }

  update(slot, row, raceSeconds, playing, ended, rate = 1) {
    if (!this.enabled || !this.kart || !this.draft || !playing || ended ||
        raceSeconds < 0 || document.hidden || this.context.state !== 'running') {
      if (this.running) this.reset();
      return;
    }
    const now = this.presentationOffsetMs + raceSeconds * 1000;
    if (slot !== this.owner || (this.previousMs !== undefined && now < this.previousMs)) {
      this.reset(); this.owner = slot;
    }
    const previous = this.previous;
    if (!this.running) { this.kart.start(); this.running = true; }
    this.kart.update(now, Math.hypot(row[S.vx], row[S.vy], row[S.vz]));
    this.kart.setState(row[S.boosterState], row[S.dualBoosterState]);
    this.kart.setDriftActive(!!row[S.drifting]);
    this.kart.setExceedActive(!!row[S.instantAccelerationActive]);
    if (previous) {
      const events = this.raceSource?.collisionsBetween(slot,
        previous.seconds, raceSeconds);
      const collision = events === undefined
        ? row[S.collisionSequence] > previous.collision
          ? { kind: 'legacy', strength: row[S.collisionStrength] } : undefined
        : events.reduce((best, event) => !best || event.strength > best.strength ? event : best, undefined);
      if (collision) {
        const before = this.kart.collisionSource;
        this.kart.playCollision(collision.strength, now);
        // Count sources actually started, not attempts rejected by the native 2 s cooldown.
        if (this.kart.collisionSource && this.kart.collisionSource !== before) {
          this.counts.collisions++;
          this.lastCollision = { ...collision, raceSeconds };
        }
      }
    }
    if (previous && row[S.landingSequence] > previous.landing) {
      this.kart.playLandingShock(true, row[S.landingShockStrength]); this.counts.landings++;
    }
    // Feed the burst edge once, so a short cue cannot restart repeatedly inside a 2 s window.
    const burst = !!row[S.draftBurst] && !(previous?.burst);
    if (burst) this.counts.bursts++;
    this.draft.update(!!row[S.draftCharging], burst);
    // Replay speed also applies to currently playing samples, including the native motor pitch.
    for (const source of [this.kart.stateSource, this.kart.dualSource, this.kart.driftSource,
      this.kart.exceedSource, this.kart.collisionSource, this.kart.landingShockSource,
      this.draft.charging, this.draft.draft])
      if (source) source.playbackRate.setValueAtTime(rate, this.context.currentTime);
    if (this.kart.source) {
      // Native update changes this value every 64 ms; compute its unchanged native speed curve.
      const { pitch } = motorLevel(Math.hypot(row[S.vx], row[S.vy], row[S.vz]));
      this.kart.source.playbackRate.setValueAtTime(pitch * rate, this.context.currentTime);
    }
    this.previous = { collision: row[S.collisionSequence], landing: row[S.landingSequence],
      burst: !!row[S.draftBurst], seconds: raceSeconds };
    this.previousMs = now;
  }

  snapshot() {
    let rms = 0;
    if (this.analyser) {
      this.analyser.getFloatTimeDomainData(this.wave);
      rms = Math.sqrt(this.wave.reduce((sum, value) => sum + value * value, 0) / this.wave.length);
    }
    return { enabled: this.enabled, ready: !!this.kart, loading: !!this.loading,
      context: this.context?.state, owner: this.owner, activeVehicles: this.running ? 1 : 0,
      volume: this.volume, rms, ...this.counts, collisionPlaying: !!this.kart?.collisionSource,
      collisionKind: this.lastCollision?.kind, collisionStrength: this.lastCollision?.strength,
      collisionTime: this.lastCollision?.raceSeconds, error: this.error };
  }
}
