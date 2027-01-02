// The JS engine's side of the moving-obstacle check: animates a track's obstacles for a long time without a
// kart, with a probe point travelling along the route in the kart's place, and writes for every tick what the
// obstacles and the collision surface answer, each number as the 16 hex digits of its float64 bits.
// `kart-native-env --obstacles` writes the same layout from the scene file; tests/run-parity.py compares the two.
// A driving comparison only sees an obstacle for the few seconds a random driver survives next to it; this one
// covers minutes of every obstacle's animation (loops, back-and-forth cycles, the distance throttle, resets).
// Bundled next to env-server.ts in the client build copy:
//   node native-obstacles.mjs <out.txt> <ticks> <track.1s> <param.xml> <numEnvs> <seed> <mode> ...
// Keep the setup below in step with tools/dump-scene.ts and the loop in step with src/server.cpp traceObstacles.
import { writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { buildObstacleManager } from "./obstacle-scene";
import { loadRailRegistry } from "./rail-config";

const out = process.argv[2]!, ticks = Number(process.argv[3]), args = process.argv.slice(4);
const track = args[0]!, param = args[1], mode = args[4], lapsArg = args[8], kartArg = args[13],
  shortcutWallsArg = args[27], raceBoosterArg = args[28], raceSpeedArg = args[29], raceVersionArg = args[30],
  virtualWallsArg = args[34], kartBuildArg = args[35];
const railConfig = await loadRailRegistry(track);
const trackId = track.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, "");
const shared = new KartEnv({ track, trackId, physicsVersion: args[39] === "1" ? 1 : 2, param: param!, laps: Number(lapsArg ?? 2),
  kartItemId: Number(kartArg ?? 0), kartBuild: kartBuildArg || undefined, shortcutWalls: shortcutWallsArg === "1" && mode !== "eval",
  booster: raceBoosterArg === "1", speedGrade: Number(raceSpeedArg ?? 7), version: raceVersionArg || "国服",
  allowRouteSurfaces: (process.env.KART_EXPERIMENTAL_ROUTE_SURFACES ?? "").split(",").filter(Boolean), railConfig,
  virtualWalls: virtualWallsArg || undefined });

const f32 = Math.fround;
const world: any = shared.world;
const manager = buildObstacleManager(shared.obstacleObjects);
const frames: any[] = world.sections.flatMap((section: any) => section.frames);
if (!frames.length) throw new Error("the route has no frames");

const cell = new Float64Array(1), words = new Uint32Array(cell.buffer), bits = new BigUint64Array(cell.buffer);
const hex = (value: number | boolean): string => { cell[0] = Number(value); return bits[0]!.toString(16).padStart(16, "0"); };
/** Two 32-bit hashes over the float64 bits of a list of numbers (kart-native src/obstacles.h Digest). */
class Digest {
  a = 2166136261; b = 0x9e3779b9;
  mix(value: number): void {
    let lo: number, hi: number;
    if (value !== value) { lo = 0; hi = 0x7ff80000; }
    else { cell[0] = value; lo = words[0]!; hi = words[1]!; }
    this.a = Math.imul(this.a ^ lo, 16777619); this.a = Math.imul(this.a ^ hi, 16777619);
    this.b = Math.imul(this.b ^ hi, 2246822519); this.b = Math.imul(this.b ^ lo, 3266489917);
  }
  vec(v: any): void { this.mix(v.x); this.mix(v.y); this.mix(v.z); }
}
const PRESS: Record<string, number> = { "hard-stop": 1, directional: 2 };

const lines: string[] = [];
let now = 10_000;
manager.reset(10_032);
for (let k = 0; k < ticks; k++) {
  now += 16;
  // A re-anchored scene, as a rescue does it in the middle of a race.
  if (k > 0 && k % 7001 === 0) manager.reset(now + 16);
  const frame = frames[Math.floor(k / 6) % frames.length];
  const p = { x: frame.position.x, y: f32(frame.position.y + 0.5), z: frame.position.z };
  const values: (number | boolean)[] = [now];
  manager.run(world, now, () => {
    // What a kart's frame asks the surface the last tick committed.
    const down = world.rayQuery({ x: p.x, y: f32(p.y + 10), z: p.z }, { x: 0, y: -100, z: 0 }, false);
    values.push(down ? down.fraction : -1, down?.obstacleSource === true, down ? down.point.y : 0,
      down ? down.normal.y : 0, down ? down.surfaceVelocity.x : 0, down ? down.surfaceVelocity.y : 0, down ? down.surfaceVelocity.z : 0);
    const ahead = world.rayQuery({ x: p.x, y: f32(p.y + 1), z: p.z },
      { x: f32(frame.forward.x * 30), y: 0, z: f32(frame.forward.z * 30) }, true);
    values.push(ahead ? ahead.fraction : -1, ahead?.obstacleSource === true);
    const overlaps = world.queryObstacleObb({ center: { x: p.x, y: f32(p.y + 0.5), z: p.z },
      axes: [{ x: 1, y: 0, z: 0 }, { x: 0, y: 0, z: 1 }, { x: 0, y: 1, z: 0 }], halfExtents: [3, 3, 2] });
    const boxDigest = new Digest();
    for (const overlap of overlaps) {
      boxDigest.vec(overlap.normal); boxDigest.vec(overlap.motion); boxDigest.mix(overlap.velFactor);
      boxDigest.mix(PRESS[overlap.pressMode as string] ?? 0);
    }
    values.push(overlaps.length, boxDigest.a >>> 0, boxDigest.b >>> 0);
    world.updateObstacles(now, p);
    world.registerObstaclePair(p);
    world.commitObstacleSnapshot();
  });
  const digest = new Digest();
  const triangles = manager.snapshot();
  for (const triangle of triangles) {
    digest.vec(triangle.a); digest.vec(triangle.b); digest.vec(triangle.c); digest.vec(triangle.normal); digest.vec(triangle.motion);
    digest.mix(triangle.velFactor);
  }
  values.push(triangles.length, digest.a >>> 0, digest.b >>> 0, world.obstacleSurface?.triangles.length ?? 0);
  lines.push(`O ${k} ${values.map(hex).join(" ")}`);
}
writeFileSync(out, lines.join("\n") + "\n");
console.log(`RESULT obstacles=${manager.count} ticks=${ticks}`);
