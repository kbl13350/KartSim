// The web's side of tests/kart_sounds/run.py: races of the newest web client's own time attack with all its real sound owners
// (kart-audio-runtime.ts, countdown, wrong-way-warning.ts, track-surround-audio.ts, rain-audio-cue.ts) on an AudioContext
// that only writes down what would be heard. Runs beside kart-native/tools, over SoloRun of trace-solo.ts.
//   node web.mjs <site folder> <folder with kart-profiles.json> <jobs.json> <out folder>
// Writes <name>.keys, what DevSounds.cs replays, and <name>.web: "tick x y z speed|file loop gain rate pan;…" of every tick.
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { Matrix4, Vector3 } from "three";
import { DrivingAction as A } from "@head/input/driving-input.ts";
import { AIFrameClock } from "@head/timeattack/ai-input-file.ts";
import { WrongWayWarning } from "@head/ui/wrong-way-warning.ts";
import { openLibrary } from "./head-track";
import { openWebTrack, type WebTrack } from "./web-race";
import { SoloRun } from "./trace-solo";

const V: any = await import("@head/generated/vehicle.js"), L: any = await import("@head/generated/library.js");
const TICK = 16, FIRST = 10000, LOUDSPEAKER = 44100, FORWARD = 1, DRIFT = 16;
Object.assign((globalThis as any).document, { addEventListener() {}, removeEventListener() {} });

interface Job { name: string; track: string; kart: number; ticks: number; seed: number; mode: "player" | "recorded"; fx?: number; masks?: string; wild?: boolean; play?: boolean }

// ---- an AudioContext without a loudspeaker

/** All names of a content: some files are the same. */
const names = new Map<string, Set<string>>();
const print = (bytes: Uint8Array): string => { let a = 2166136261; for (const value of bytes) a = Math.imul(a ^ value, 16777619); return `${bytes.length} ${a}`; };
class Param { value: number; constructor(value: number) { this.value = value; } setValueAtTime(value: number): void { this.value = Math.fround(value); } }
class Node { next?: Node; constructor(readonly ear: Ear) {} connect(to: Node): Node { return this.next = to; } disconnect(): void { this.next = undefined; } }
class Gain extends Node { gain = new Param(1); }
class Panner extends Node { pan = new Param(0); }
class Source extends Node {
  buffer: any; loop = false; loopEnd = 0; playbackRate = new Param(1); onended: (() => void) | null = null; end = Infinity; private readonly told: (() => void)[] = [];
  addEventListener(_: string, listener: () => void): void { this.told.push(listener); }
  start(): void { this.end = this.loop ? Infinity : this.ear.currentTime * 1000 + this.buffer.length * 1000 / this.buffer.sampleRate; this.ear.playing.add(this); }
  stop(): void { this.ear.playing.delete(this); }
  finish(): void { this.ear.playing.delete(this); this.onended?.(); for (const listener of this.told) listener(); }
  get heard(): string {
    let gain = 1, pan = "-", node = this.next;
    for (; node && node !== this.ear.destination; node = node.next) if (node instanceof Gain) gain *= node.gain.value; else if (node instanceof Panner) pan = node.pan.value.toFixed(6);
    return `${[...this.buffer.name].join("/")}:${Math.round(this.buffer.duration * 1000)} ${Number(this.loop)} ${(node ? gain : 0).toFixed(6)} ${this.playbackRate.value.toFixed(6)} ${pan}`;
  }
}
class Ear {
  currentTime = 0; state = "running"; sampleRate = LOUDSPEAKER; readonly destination = new Node(this); readonly playing = new Set<Source>();
  createGain(): Gain { return new Gain(this); }
  createStereoPanner(): Panner { return new Panner(this); }
  createBufferSource(): Source { return new Source(this); }
  resume(): Promise<void> { return Promise.resolve(); }
  async decodeAudioData(data: ArrayBuffer): Promise<any> {
    const bytes = new Uint8Array(data), view = new DataView(data), name = names.get(print(bytes)), word = String.fromCharCode(...bytes.subarray(0, 4));
    if (!name) throw new Error("a sound of no known file");
    let length = 0, sampleRate = 0, numberOfChannels = 0;
    if (word === "OggS") {
      const head = Buffer.from(bytes.subarray(0, 200)).indexOf("\x01vorbis", 0, "latin1"); numberOfChannels = bytes[head + 11]!; sampleRate = view.getUint32(head + 12, true);
      length = view.getUint32(Buffer.from(data).lastIndexOf("OggS") + 6, true);
    } else if (word === "fLaC") {
      const at = Buffer.from(data).indexOf("fLaC") + 8 + 10; sampleRate = bytes[at]! << 12 | bytes[at + 1]! << 4 | bytes[at + 2]! >> 4;
      numberOfChannels = (bytes[at + 2]! >> 1 & 7) + 1; length = (bytes[at + 3]! & 15) * 2 ** 32 + view.getUint32(at + 4);
    } else if (word === "RIFF") {
      for (let at = 12, frame = 1; at + 8 <= bytes.length;) {
        const chunk = String.fromCharCode(...bytes.subarray(at, at + 4)), size = view.getUint32(at + 4, true);
        if (chunk === "fmt ") { numberOfChannels = view.getUint16(at + 10, true); sampleRate = view.getUint32(at + 12, true); frame = view.getUint16(at + 20, true); }
        if (chunk === "data") length = Math.min(size, bytes.length - at - 8) / frame;
        at += 8 + size + size % 2;
      }
    } else throw new Error(`${[...name]}: ${word}?`);
    length = Math.round(length * LOUDSPEAKER / sampleRate);
    return { name, length, sampleRate: LOUDSPEAKER, numberOfChannels, duration: length / LOUDSPEAKER };
  }
  /** Only the motor's: the web unpacks it with a decoder of its own, for a loop without a gap. */
  createBuffer(numberOfChannels: number, length: number, sampleRate: number): any {
    const channels = Array.from({ length: numberOfChannels }, () => new Float32Array(length));
    return { name: ["motor"], length, sampleRate, numberOfChannels, duration: length / sampleRate, getChannelData: (channel: number) => channels[channel] };
  }
  /** What is over by now; a browser tells it before the next picture. */
  move(now: number): void { this.currentTime = now / 1000; for (const source of [...this.playing]) if (source.end <= now) source.finish(); }
}

function named(library: any): void {
  const find = library.exactCanonicalCandidates.bind(library);
  library.exactCanonicalCandidates = (file: string) => find(file).map((asset: any) => /^sound_/.test(file) ? new Proxy(asset, { get: (of, key) => key !== "bytes" ? of[key] : async () => {
    const bytes = await of.bytes(), key = print(bytes); if (!names.has(key)) names.set(key, new Set()); names.get(key)!.add(path.basename(file).replace(/\.\w+$/, "").replaceAll(" ", "_")); return bytes; } }) : asset);
}

// ---- the race

class SoundRun extends SoloRun {
  readonly ear = new Ear(); readonly lines: string[] = []; readonly played: string[] = [];
  private readonly trail: { x: number; y: number; z: number }[] = []; private turnUntil = 0; private readonly ai: any; private readonly masks: number[];
  constructor(track: WebTrack, private readonly own: Job, karts: string) {
    super(track, { ...own, slot: 0, booster: false } as any, karts);
    this.masks = own.masks ? readFileSync(own.masks, "utf8").trim().split(/\s+/).map(Number) : [];
    const { host } = this;
    host.updateActiveRaceCamera = () => this.look();
    if (own.mode === "recorded") {
      const clock = new AIFrameClock(), reset = clock.reset.bind(clock), ticks: any[] = []; ticks.length = 1e6;
      clock.reset = () => reset(FIRST - TICK, TICK);
      this.ai = { id: 1, cursor: 0, clock, restore() {}, onReturn() {}, onResult() {}, input: { trackId: own.track, kartId: own.kart, laps: 1, speed: 7, booster: 0, startSlot: 0, durationMs: 600_000, tickMs: TICK, ticks } };
      host.session.selection = { aiRace: this.ai };
      this.vehicle.setDualBoostAuto(false, this.parts.itemId);
    }
  }

  async hear(library: any): Promise<void> {
    const { ear, host, track, parts } = this, { profile } = parts, map = track.map, context = ear as any;
    L.Qc(context, { bgmEnabled: true, fxEnabled: true, enableRoadSound: true, bgmVolume: this.own.fx ?? 1, fxVolume: this.own.fx ?? 1 });
    host.audio = { context, countdownAudio: await L.Q6.load(library, context), kartAudio: await V.pv.load(library, profile.body.EngineSound, profile.engineGrade, Number(profile.body.chargeBoostBySpeed ?? 0), context, track.id) };
    const beep = library.exactCanonicalCandidates("sound_/fx/etc/wrongway.flac")[0];
    host.session.wrongWay = new (WrongWayWarning as any)({ durationMs: 1000, model: { scene: { reset() {}, dispose() {} } } }, await ear.decodeAudioData(Uint8Array.from(await beep.bytes()).buffer), new Map(), context);
    if (map.dummySounds.length) host.session.trackDummyAudio = await V.m7.load(library, map.dummySounds, context);
    if (map.eventProjections.some((event: any) => event.sound)) host.session.trackEventAudio = await V.v7.load(library, map.eventProjections, map.renderScene.clientWorldElements, context);
    if (map.data.weather?.rainEnabled) { host.session.rain = { setEnabled() {}, update() {}, reset() {} }; host.session.rainAudio = await V.y7.load(library, context); }
    // Without a file for it the web gives up the race when the kart's gauge is used; here it goes on in silence, as ours does.
    const audio = host.audio.kartAudio, exceed = audio.setExceedActive.bind(audio);
    audio.setExceedActive = (active: boolean) => { try { exceed(active); } catch (error) { this.silent = (error as Error).message; } };
  }
  silent = "";

  /** Behind the kart, both sides put it there. */
  private look(): void {
    const { body } = this.vehicle, camera = this.host.camera, at = new Vector3(body.position.x, body.position.y, body.position.z), way = new Vector3(body.forward.x, body.forward.y, body.forward.z);
    camera.position.copy(at); camera.quaternion.setFromRotationMatrix(new Matrix4().lookAt(at, at.clone().add(way), new Vector3(0, 1, 0)));
  }

  private frame(elapsed: number): void {
    const { host, ear } = this, life = host.session.lifecycle, { state, body } = this.vehicle;
    ear.move(this.now + elapsed);
    this.step(elapsed);
    const tick = life.startAtMs ? (this.now - life.startAtMs) / TICK : NaN;
    if (tick >= 0) this.trail.push({ ...body.position });
    if (life.startAtMs) this.lines.push(`${tick} ${body.position.x} ${body.position.y} ${body.position.z} ${Math.hypot(state.vx, state.vy, state.vz)}|${[...ear.playing].map(source => source.heard).sort().join(";")}`);
  }
  protected override row(): void {}

  override play(): void {
    const { host, stage, own } = this, life = host.session.lifecycle;
    this.now = FIRST - TICK;
    this.played.push(`${own.track} ${own.kart} ${own.mode} ${own.fx ?? 1}`);
    this.restart();
    if (this.ai) stage.update({ nowMs: this.now });
    host.audio.kartAudio.start();
    while (life.phase < 2) { this.frame(life.startAtMs ? Math.min(TICK, life.startAtMs - this.now) : TICK); this.played.push(`C ${life.startAtMs - this.now} ${this.own.play && this.now - life.startAtMs >= -1200 ? DRIFT | ((this as any).keys.has(A.Forward) ? FORWARD : 0) : 0}`); }
    for (let tick = 1; tick < own.ticks && !(life.phase >= 3 && this.now - life.finishAtMs > 4000); tick++) this.frame(TICK);
  }

  protected override drive(): void {
    const { rng, host, vehicle, ai } = this, life = host.session.lifecycle, race = this.now - life.startAtMs;
    this.edges = [];
    if (life.phase < 2) {
      if (this.own.play && life.startAtMs) { const self = this as any; self.press(A.Drift, race >= -1200); self.press(A.Forward, race >= -900 && race < -200); }
      return;
    }
    if (this.masks.length) {
      const now = this.masks[race / TICK - 1] ?? 0, before = this.masks[race / TICK - 2] ?? 0;
      [A.Forward, A.Reverse, A.SteerLeft, A.SteerRight, A.Drift, A.UseItemOrBooster, A.GaugeState, A.ReorderItems].forEach((action, bit) => { if ((now ^ before) >> bit & 1) this.edges.push({ action, down: !!(now >> bit & 1) }); });
    } else {
      // Now and then back along its own way.
      if (this.own.wild !== false && race > 6000 && race > this.turnUntil + 9000 && rng() < 0.004) this.turnUntil = race + 5000 + rng() * 3000;
      if (race < this.turnUntil) this.back(); else this.steer(race);
      if (race > 1500 && rng() < 0.0008) this.edges.push({ action: A.Reset, down: true }, { action: A.Reset, down: false });
    }
    this.edges.forEach(edge => Object.assign(edge, { sourceKind: "keyboard" }));
    this.played.push(`K${this.edges.map(edge => ` ${edge.action} ${Number(edge.down)}`).join("")}`);
    if (ai) ai.input.ticks[ai.cursor] = this.edges;
  }
  private back(): void {
    const { body } = this.vehicle, goal = this.trail[Math.max(0, this.trail.length - 120)]!, dx = goal.x - body.position.x, dz = goal.z - body.position.z;
    const angle = Math.atan2(-(dx * body.right.x + dz * body.right.z), dx * body.forward.x + dz * body.forward.z), self = this as any;
    self.press(A.Reverse, false); self.press(A.Forward, true); self.press(A.Drift, false);
    self.press(A.SteerLeft, angle < -0.06); self.press(A.SteerRight, angle > 0.06);
    if (Math.abs(angle) < 0.3) this.trail.push(goal);
  }
}

const [site, karts, jobsPath, out] = process.argv.slice(2);
const load = globalThis.fetch;
globalThis.fetch = (async (file: any, ...more: any[]) => String(file).startsWith("/assets/") ? new Response(readFileSync(path.join(site!, String(file))), { headers: { "content-type": "application/wasm" } }) : load(file, ...more)) as any;
const library = await openLibrary(site!); named(library);
let failed = 0;
for (const job of JSON.parse(readFileSync(jobsPath!, "utf8")) as Job[]) {
  const begun = performance.now();
  try {
    const run = new SoundRun(await openWebTrack(library, job.track, "time-attack", true), job, karts!);
    await run.hear(library); run.play();
    writeFileSync(path.join(out!, `${job.name}.keys`), run.played.join("\n") + "\n");
    writeFileSync(path.join(out!, `${job.name}.web`), run.lines.join("\n") + "\n");
    console.log(`${job.name}: ${run.lines.length} frames, ${Math.round(performance.now() - begun)} ms, finish ${(run as any).host.session.lifecycle.finishElapsedMs} ${run.silent}`);
  } catch (error) { failed++; console.log(`FAILED ${job.name}: ${String((error as Error)?.stack ?? error).slice(0, 300)}`); }
}
process.exit(failed ? 1 : 0);
