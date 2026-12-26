// The JS engine's side of the reset clearance check: where a staged reset puts a kart (world/reset-clearance.ts) at every
// checkpoint of a track, at several times of its moving obstacles, and also from poses beside the checkpoints, which stand in
// walls far more often than a real checkpoint does. `trace-multi --clearance` writes the same numbers; tests/multi/clearance.py
// compares them.   node trace-clearance.mjs <out.bin> <track.1s> <kart>
import { writeFileSync } from "node:fs";
import { KartEnv } from "./kartenv";
import { buildObstacleManager } from "./obstacle-scene";
import { loadRailRegistry } from "./rail-config";
import { clearResetPose } from "./src/world/reset-clearance.ts";

const [out, track, kart] = process.argv.slice(2);
const railConfig = await loadRailRegistry(track!);
const env: any = new KartEnv({ track: track!, trackId: track!.replace(/^.*[\\/]/, "").replace(/-track\.1s$/i, ""), param: "", laps: 1,
  kartItemId: Number(kart), booster: false, speedGrade: 7, version: "国服", railConfig });
const f32 = Math.fround, world: any = env.world, manager = buildObstacleManager(env.obstacleObjects);
const shape = env.vehicleArgs[1], vehicle = { collisionShape: { ...shape } };
const values: number[] = [];
let now = 10_000, moved = 0, tried = 0;
manager.reset(10_032);
for (let round = 0; round < 3; round++) for (const section of world.sections) {
  now += 1008 + 16 * round;
  const first = section.frames[0];
  if (!first) continue;
  const p = { x: first.position.x, y: f32(first.position.y + 0.5), z: first.position.z };
  manager.run(world, now, () => { world.updateObstacles(now, p); world.registerObstaclePair(p); world.commitObstacleSnapshot(); });
  const right = { x: first.up.y * first.forward.z - first.up.z * first.forward.y, y: first.up.z * first.forward.x - first.up.x * first.forward.z,
    z: first.up.x * first.forward.y - first.up.y * first.forward.x };
  for (const aside of [0, 2, -2, 4, -4, 6, -6, 9, -9]) {
    const pose = { position: { x: f32(f32(first.position.x + f32(first.forward.x * f32(0.10000000149011612))) + f32(right.x * aside)),
      y: f32(f32(first.position.y + f32(first.forward.y * f32(0.10000000149011612))) + f32(right.y * aside)),
      z: f32(f32(first.position.z + f32(first.forward.z * f32(0.10000000149011612))) + f32(right.z * aside)) },
      forward: { ...first.forward }, up: { ...first.up }, surface: section.surface };
    const clear = clearResetPose(world, vehicle, section, pose);
    tried++; if (clear !== pose) moved++;
    for (const v of [clear.position, clear.forward, clear.up]) values.push(v.x, v.y, v.z);
  }
}
writeFileSync(out!, Buffer.from(new Float64Array(values).buffer));
console.log(`RESULT ${JSON.stringify({ sections: world.sections.length, obstacles: manager.count, poses: tried, moved })}`);
