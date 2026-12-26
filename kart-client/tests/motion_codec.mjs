// The native client's motion frames (Online/MotionCodec.cs) against the web client's TypeScript, byte for byte and field by field,
// with random frames of all ten kinds in both directions, and broken ones that both must refuse.
//
//     node tests/motion_codec.mjs [frames]        (Node 22.18 or newer; Unity's own .NET builds the C# side, once Unity has opened the project)
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const count = Number(process.argv[2] ?? 20000);
const here = resolve(dirname(fileURLToPath(import.meta.url)), "..");
let root = here;
while (!existsSync(join(root, "client/src/multiplayer/payload.ts"))) root = dirname(root);
registerHooks({ resolve: (name, context, next) => next(name.startsWith(".") && !/\.\w+$/.test(name) ? name + ".ts" : name, context) });
const web = path => import(pathToFileURL(join(root, "client/src", path)).href);
const { GameMotionDecoder, GameMotionEncoder } = await web("multiplayer/payload.ts");
const { matrixFromQuaternion } = await web("driving/orientation-math.ts");

const out = join(here, ".work/motion-codec");
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });

// ---- random frames of the web's encoder
let state = 20261224;
const random = () => {  // mulberry32
  state = (state + 0x6d2b79f5) >>> 0;
  let value = Math.imul(state ^ (state >>> 15), state | 1);
  value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
  return ((value ^ (value >>> 14)) >>> 0) / 2 ** 32;
};
const below = most => Math.floor(random() * most);
const bool = () => random() < 0.5;
const real = () => [0, -0, 1.401298464324817e-45, 3.4028234663852886e38, -3.4028234663852886e38][below(12)] ?? Math.fround((random() - 0.5) * 10 ** (below(10) - 3));
const reals = length => Array.from({ length }, real);
const pick = values => values[below(values.length)];
const whole = () => below(2 ** 32);

function sample(kind) {
  const tick = whole();
  if (kind === 1) {
    const flags = [below(256), below(256), below(256)];
    return { tick, flags, position: reals(3), quaternion: reals(4), secondaryQuaternion: flags[1] & 7 ? reals(4) : undefined,
      linearVelocity: reals(3), angularVelocity: reals(3), vector5C: reals(3), vector68: reals(3), scalar74: flags[0] & 4 ? real() : undefined,
      scalar78: flags[0] & 8 ? real() : undefined, word7C: below(65536), byte7E: below(256), word80: whole(), word84: whole(), scalar88: real(), scalar8C: real(),
      byte90: below(256), word94: whole(), byte98: below(256), word9C: whole(), byteA0: below(256) };
  }
  return { kind: "kinematic", tick, position: reals(3), quaternion: reals(4), linearVelocity: reals(3), angularVelocity: reals(3), vector5C: reals(3), vector68: reals(3),
    ...(kind >= 3 ? { presentation: { forwardSpeed: real(), rawSteer: real(), tireTransient: real(), collisionStrength: real(), boosterState: below(256), visualScaleMode: below(4),
      frontLamp: bool(), rearLamp: bool(), motorcycle: bool(), instantAccelerationActive: bool(), landingSequence: whole(), collisionSequence: whole(),
      ...(kind >= 7 ? { animation: { physicsState: below(256), dualMode: pick([0, 1, 3]), dualBoosterState: below(256), dualTeam: bool(), chargerActive: bool(),
        displaySpeedKmh: Math.abs(real()), dualReadyRemainingMs: Math.abs(real()) } } : {}) } } : {}),
    ...(kind >= 4 ? { raceProgress: { distance: random() * 1e6 - 100, lap: below(65536), ...(bool() ? { finishElapsedMs: below(2 ** 32 - 1) } : {}) } } : {}),
    ...(kind === 5 || kind >= 6 && bool() ? { resetStartedAt: (tick - below(2001)) >>> 0 } : {}),
    ...(kind >= 6 ? { collision: { active: bool(), scaleX: Math.fround(Math.abs(real()) + 1e-6), scaleY: Math.fround(Math.abs(real()) + 1e-6) } } : {}),
    ...(kind === 8 || kind === 10 ? { routing: { motionMode: pick([0, 1, 2, 3, 5, 6]), observedSlot: below(50) } } : {}),
    ...(kind >= 9 ? { visualScale: { x: real(), y: real(), z: real() } } : {}) };
}

/** A frame of the web as the C# fields name it. */
function fields(motion) {
  const p = motion.payload, at = p.presentation, a = at?.animation, to = {};
  const put = (name, value) => { if (value !== undefined) to[name] = value; };
  put("tick", p.tick);
  put("position", p.position); put("rotation", p.quaternion); put("linearVelocity", p.linearVelocity); put("angularVelocity", p.angularVelocity);
  if (p.kind !== "kinematic") {
    p.flags.forEach((flag, index) => put("flags" + index, flag));
    put("secondaryRotation", p.secondaryQuaternion);
    for (const name of ["vector5C", "vector68", "scalar74", "scalar78", "word7C", "byte7E", "word80", "word84", "scalar88", "scalar8C", "byte90", "word94", "byte98", "word9C", "byteA0"]) put(name, p[name]);
    return to;
  }
  put("force", p.vector5C); put("torque", p.vector68);
  put("slot", motion.slot); put("recipientMask", motion.recipientMask ?? 0); put("sequence", motion.sequence);
  put("parts", (at ? 1 : 0) | (p.raceProgress ? 2 : 0) | (p.resetStartedAt !== undefined ? 4 : 0) | (p.collision ? 8 : 0) | (a ? 16 : 0) | (p.routing ? 32 : 0) | (p.visualScale ? 64 : 0));
  if (at) {
    for (const name of ["forwardSpeed", "rawSteer", "tireTransient", "collisionStrength", "boosterState", "visualScaleMode", "frontLamp", "rearLamp", "motorcycle"]) put(name, at[name]);
    put("instantAcceleration", at.instantAccelerationActive);
    put("landingSequence", at.landingSequence | 0); put("collisionSequence", at.collisionSequence | 0);
  }
  if (p.raceProgress) { put("distance", p.raceProgress.distance); put("lap", p.raceProgress.lap); to.finishElapsedMs = p.raceProgress.finishElapsedMs ?? null; }
  put("resetStartedAt", p.resetStartedAt);
  if (p.collision) { put("collisionActive", p.collision.active); put("collisionScaleX", p.collision.scaleX); put("collisionScaleY", p.collision.scaleY); }
  if (a) for (const name of ["physicsState", "dualMode", "dualBoosterState", "dualTeam", "chargerActive", "displaySpeedKmh", "dualReadyRemainingMs"]) put(name, a[name]);
  if (p.routing) { put("motionMode", p.routing.motionMode); put("observedSlot", p.routing.observedSlot); }
  if (p.visualScale) put("visualScale", [p.visualScale.x, p.visualScale.y, p.visualScale.z]);
  return to;
}

// C# writes the shortest digits of a 32-bit real; these are not such reals.
const exact = new Set(["tick", "sequence", "distance", "finishElapsedMs", "resetStartedAt", "landingSequence", "collisionSequence", "word80", "word84", "word94", "word9C"]);
const f32 = value => Array.isArray(value) ? value.map(f32) : typeof value === "number" ? Math.fround(value) : value;
function same(wanted, found, name) {
  for (const [field, value] of Object.entries(wanted)) {
    const [a, b] = [value, found[field]].map(one => JSON.stringify(exact.has(field) ? one : f32(one)));
    if (a !== b) throw new Error(`${name}: ${field} is ${b} instead of ${a}`);
  }
  return Object.keys(wanted).length;
}
const pack = frames => Buffer.concat(frames.flatMap(frame => { const size = Buffer.alloc(4); size.writeInt32LE(frame.length); return [size, Buffer.from(frame)]; }));
function unpack(path) {
  const data = readFileSync(join(out, path)), frames = [];
  for (let at = 0; at < data.length;) { const size = data.readInt32LE(at); frames.push(data.subarray(at + 4, at + 4 + size)); at += 4 + size; }
  return frames;
}
const lines = path => readFileSync(join(out, path), "utf8").trimEnd().split("\n").map(line => JSON.parse(line));

const decoder = new GameMotionDecoder();
const frames = Array.from({ length: count }, (_, index) =>
  new GameMotionEncoder({ raceId: crypto.randomUUID(), slot: below(50) }).encode(sample(index % 10 + 1), whole(), below(256)));
// Broken: bytes changed, cut off, too long, special values.
const broken = Array.from({ length: count }, () => {
  const bytes = Uint8Array.from(pick(frames));
  if (below(10) === 0) return bytes.slice(0, below(bytes.length));
  if (below(20) === 0) { const longer = new Uint8Array(bytes.length + 1 + below(20)); longer.set(bytes); return longer; }
  const view = new DataView(bytes.buffer);
  for (let i = 0; i <= below(3); i++) {
    const at = below(bytes.length);
    if (bool()) bytes[at] = below(256);
    else if (at + 4 <= bytes.length) view.setUint32(at, pick([0, 0xffffffff, 0x7fc00000, 0x7f800000, 0xff800000, 0x80000000, 0x3f800000, 65535, 65536]), true);
  }
  return bytes;
});
const turns = Array.from({ length: 2000 }, () => {
  const raw = Array.from({ length: 4 }, () => random() * 2 - 1), length = Math.hypot(...raw), turn = raw.map(value => Math.fround(value / length));
  const [w, x, y, z] = turn, m = matrixFromQuaternion({ w, x, y, z }), point = reals(3).map(value => Math.abs(value) > 1e6 ? 1 : value);
  // webBasis() and copyWebPose() of remote-fleet.ts
  return { turn, point, forward: [-m[0].y, -m[2].y, m[1].y], up: [m[0].z, m[2].z, -m[1].z], web: [point[0], point[2], -point[1]] };
});
writeFileSync(join(out, "web.bin"), pack(frames));
writeFileSync(join(out, "broken.bin"), pack(broken));
writeFileSync(join(out, "turns.json"), JSON.stringify(turns));

// ---- the C# side
const version = readFileSync(join(here, "Unity/ProjectSettings/ProjectVersion.txt"), "utf8").match(/m_EditorVersion: (\S+)/)[1];
const scripting = `/Applications/Unity/Hub/Editor/${version}/Unity.app/Contents/Resources/Scripting`, sdk = join(scripting, "DotNetSdk"), dotnet = join(sdk, "dotnet");
const packs = join(sdk, "packs/Microsoft.NETCore.App.Ref"), ref = join(packs, readdirSync(packs)[0], "ref/net8.0"), scripts = join(here, "Unity/Assets/Scripts");
const managed = join(scripting, "Managed/UnityEngine"), engine = readdirSync(managed).filter(name => /^UnityEngine\.\w+Module\.dll$/.test(name)).map(name => join(managed, name));
const cache = join(here, "Unity/Library/PackageCache"), json = join(cache, readdirSync(cache).find(name => name.startsWith("com.unity.nuget.newtonsoft-json")), "Runtime/Newtonsoft.Json.dll");
execFileSync(dotnet, [join(sdk, "sdk", readdirSync(join(sdk, "sdk"))[0], "Roslyn/bincore/csc.dll"), "-nologo", "-langversion:latest", "-warn:0", "-out:" + join(out, "check.dll"),
  ...readdirSync(ref).filter(name => name.endsWith(".dll")).map(name => "-r:" + join(ref, name)), ...engine.map(name => "-r:" + name), "-r:" + json,
  ...["MotionCodecCheck", "StandIns"].map(name => join(here, "tests", name + ".cs")), ...["KartPhysics", "TrackState", ...["MotionCodec", "Contract", "RacePhysics", "RacePhysicsModes",
    "RemoteFleetMotion", "RemoteFleet", "MultiRaceRules"].map(name => "Online/" + name)].map(name => join(scripts, name + ".cs"))], { stdio: "inherit" });
for (const name of [...engine, json]) cpSync(name, join(out, name.split("/").at(-1)));
writeFileSync(join(out, "check.runtimeconfig.json"), JSON.stringify({ runtimeOptions: { tfm: "net8.0", framework: { name: "Microsoft.NETCore.App", version: "8.0.0" } } }));
execFileSync(dotnet, [join(out, "check.dll"), out, String(count)], { stdio: "inherit" });

// ---- web → Unity → web
const again = unpack("web-again.bin"), read = lines("web-fields.jsonl");
let compared = 0;
frames.forEach((frame, index) => {
  const name = `frame ${index} of kind ${frame[0]}`;
  if (!read[index]) throw new Error(`${name} was refused`);
  if (!Buffer.from(frame).equals(again[index])) throw new Error(`${name} came back changed`);
  compared += same(fields(decoder.decode(frame)), read[index], name);
});
console.log(`web → Unity: ${frames.length} frames read, ${compared} fields the same, written again byte for byte`);

// ---- Unity → web
const written = unpack("unity.bin"), meant = lines("unity-fields.jsonl");
compared = 0;
written.forEach((frame, index) => {
  const motion = decoder.decode(frame), name = `frame ${index} of kind ${frame[0]}`;
  if (!motion) throw new Error(`the web refuses ${name}`);
  const raceId = frame[3].toString(16).padStart(2, "0") + crypto.randomUUID().slice(2);
  if (!frame.equals(Buffer.from(new GameMotionEncoder({ raceId, slot: motion.slot }).encode(motion.payload, motion.sequence, motion.recipientMask)))) throw new Error(`${name} is written differently by the web`);
  compared += same(fields(motion), meant[index], name);
});
console.log(`Unity → web: ${written.length} frames read, ${compared} fields the same, written again byte for byte`);

// ---- both refuse the same
const judged = lines("broken-fields.jsonl");
let refused = 0;
broken.forEach((frame, index) => {
  const motion = decoder.decode(frame);
  if (!motion !== !judged[index]) throw new Error(`broken frame ${index}: the web ${motion ? "takes" : "refuses"} it, Unity does not\n${Buffer.from(frame).toString("hex")}`);
  if (motion) same(fields(motion), judged[index], `broken frame ${index}`); else refused++;
});
console.log(`broken: ${broken.length} frames, ${refused} refused, by both the same`);
