// 卡丁城 for trace-multi.ts (kind "city"): the race of a city session with the session's own functions for its teleports and
// resets, and somebody who drives about, loses the engine, changes the kart and walks beside it. Script lines of its own:
//   m offsetX offsetZ sea   j roads (x z y tx tz each)   k kerbs   t pose   l locked   e emptyTank   h release   q change of kart
//   u x y z yaw: the walker stands there   w forward turn run seconds: his step
import { applyCityVehicleScale } from "@head/city/city-vehicle-scale.ts";
import { applyCityKerbs } from "@head/city/city-kerbs.ts";
import kerbBytes from "@head/city/city-kerbs.bin";
import { CITY_MAP } from "@head/city/city-track.ts";
import { groundHeightAt } from "@head/city/city-ground.ts";
import { OFFSET_X, OFFSET_Z, roadSamplePoints } from "@head/city/city-coordinates.ts";
import { CitySession } from "@head/city/city-session.ts";
import { CityOnFoot } from "@head/city/city-onfoot.ts";
import { retuneCityVehicle } from "@head/city/city-local-kart.ts";
import { stepFoot, type FootState } from "@head/city/city-foot-motion.ts";
import { f32, hex, random } from "./web-race";

const hexes = (...values: number[]) => values.map(hex).join(" ");

export class HeadCity {
  private readonly session: any; private readonly walking: any; private readonly random: () => number;
  private readonly roads = roadSamplePoints();
  private foot: FootState = { x: 0, y: 0, z: 0, yaw: 0 }; private step = { speed: 0, moving: false, running: false };
  private locked = false; private goal = 0; private nextJump = 0; private walk = { forward: 0, turn: 0, run: false };
  private readonly respawn = [0, 0, 0, 0];
  readonly seen = { teleports: 0, resets: 0, refused: 0, karts: 0, walls: 0, steps: 0 };

  constructor(private readonly racer: any, seed: number) {
    this.random = random(seed);
    const { local, physics } = racer, stage = { runtime: { local }, chat: { notice: () => { racer.events |= 65536; this.seen.refused++; } } };
    applyCityVehicleScale(physics);
    applyCityKerbs(local.track.surface, kerbBytes as unknown as Uint8Array);
    this.session = Object.assign(Object.create(CitySession.prototype), { stage, disposed: false, host: { options: { status() {} } },
      fuel: { fuel: { empty: false }, jump() {} }, network: { respawn: async () => {} } });
    this.walking = Object.assign(Object.create(CityOnFoot.prototype), { host: { stage: () => stage } }).world();
    const teleport = this.session.teleportLocal.bind(this.session);
    this.session.teleportLocal = (pose: any, notify = true) => { if (notify) [pose.x, pose.y, pose.z, pose.heading].forEach((value, i) => { this.respawn[i] = value; }); teleport(pose, notify); };
    const reset = this.session.resetToRoad.bind(this.session);
    this.session.resetToRoad = (road: unknown) => { const done = reset(road); if (done) { racer.resets++; racer.events |= 4096; this.seen.resets++; } return done; };
    local.requestReset = () => this.session.resetToRoad();
    local.checkAutomaticReset = () => this.session.checkReset();
    const kerbs = [...local.track.surface.obbIgnored.keys()].filter(index => local.track.surface.obbIgnored[index]);
    racer.op(`m ${hexes(OFFSET_X, OFFSET_Z, (CITY_MAP as any).world.seaLevel)}`);
    for (let at = 0; at < this.roads.length; at += 200)
      racer.op(`j ${Math.min(200, this.roads.length - at)} ${this.roads.slice(at, at + 200).map(road => hexes(road.x, road.z, road.y, road.tx, road.tz)).join(" ")}`);
    for (let at = 0; at < kerbs.length; at += 4000) racer.op(`k ${Math.min(4000, kerbs.length - at)} ${kerbs.slice(at, at + 4000).join(" ")}`);
    this.jump(this.session.localDesignPose());
  }

  /** Before a tick. */
  drive(racing: boolean): void {
    const { racer, session } = this, chance = this.random;
    if (racing && racer.now >= this.nextJump) {
      this.nextJump = racer.now + 5000 + chance() * 9000;
      this.goal = Math.floor(chance() * this.roads.length);
      const road = this.roads[this.goal]!, heading = (Math.atan2(road.tx, -road.tz) * 180 / Math.PI + 360) % 360, where = chance();
      this.jump(where < 0.7 ? { x: road.x, y: road.y, z: road.z, heading }
        // Beside the road, over the sea or outside of the world, high in the air.
        : where < 0.8 ? { x: road.x + chance() * 60 - 30, y: road.y, z: road.z + chance() * 60 - 30, heading: chance() * 360 }
        : where < 0.9 ? { x: -2700 + chance() * 3000, y: 5, z: -1900 + chance() * 4500, heading: chance() * 360 } : { x: road.x, y: road.y + 40, z: road.z, heading });
    } else if (racing && chance() < 0.001) {
      const pose = session.localDesignPose();
      racer.op("q");
      const { collisionAudioStrength, steeringCollisionAudioGain } = racer.physics.runtime;
      retuneCityVehicle(racer.physics, racer.vehicle); racer.makeAnimation(); this.seen.karts++;
      // Nobody takes the sounds of collisions here; trace_multi.cpp keeps them over a change as over all else.
      Object.assign(racer.physics.runtime, { collisionAudioStrength, steeringCollisionAudioGain });
      this.jump(pose);
    }
    if (chance() < 0.002) { session.fuel.fuel.empty = !session.fuel.fuel.empty; racer.op(`e ${session.fuel.fuel.empty ? 1 : 0}`); }
    if (this.locked ? chance() < 0.01 : chance() < 0.0008) this.locked = !this.locked;
    else if (!this.locked) { if (chance() < 0.001) { racer.op("h"); racer.physics.hardCancelControls(); } this.walkOn(); return; }
    racer.op(`l ${this.locked ? 1 : 0}`); racer.physics.setRaceMotionLocked(this.locked);
    this.walkOn();
  }

  private jump(pose: any): void {
    this.racer.op(`t ${hexes(pose.x, pose.y, pose.z, pose.heading)}`);
    this.session.teleportLocal(pose, false);
    this.seen.teleports++;
    const at = this.racer.physics.body.position;
    this.foot = { x: at.x + 1, y: at.y, z: at.z + 1, yaw: this.random() * 6 };
    this.racer.op(`u ${hexes(this.foot.x, this.foot.y, this.foot.z, this.foot.yaw)}`);
  }

  private walkOn(): void {
    const chance = this.random;
    if (chance() < 0.02) this.walk = { forward: chance() < 0.8 ? 1 : chance() < 0.5 ? 0 : -1, turn: chance() < 0.6 ? 0 : chance() < 0.5 ? 1 : -1, run: chance() < 0.7 };
    const seconds = Math.min(0.1, (12 + chance() * 10) / 1000), before = this.walking.wall;
    this.walking.wall = (from: unknown, to: unknown) => { const wall = before(from, to); if (wall) this.seen.walls++; return wall; };
    const step = stepFoot(this.foot, this.walk, seconds, this.walking);
    this.walking.wall = before;
    this.foot = step.state; this.step = step; this.seen.steps += step.moving ? 1 : 0;
    this.racer.op(`w ${hexes(this.walk.forward, this.walk.turn)} ${this.walk.run ? 1 : 0} ${hex(seconds)}`);
  }

  /** The road some way on from the last jump. */
  get aim(): { x: number; z: number } {
    const at = this.racer.physics.body.position;
    for (let left = 40; left > 0; left--) {
      const road = this.roads[this.goal]!;
      if (Math.hypot(road.x + OFFSET_X - at.x, road.z - OFFSET_Z - at.z) > 12) break;
      this.goal = (this.goal + 1) % this.roads.length;
    }
    const road = this.roads[this.goal]!;
    return { x: road.x + OFFSET_X, z: road.z - OFFSET_Z };
  }

  trace(put: (name: string, value: number | boolean) => void): void {
    const at = this.session.localDesignPose(), { foot, step } = this, p = this.racer.physics.body.position;
    for (const name of ["x", "y", "z", "heading"]) put(`city.${name}`, at[name]);
    ["x", "y", "z", "heading"].forEach((name, i) => put(`city.respawn.${name}`, this.respawn[i]!));
    for (const name of ["x", "y", "z", "yaw"] as const) put(`foot.${name}`, foot[name]);
    put("foot.speed", step.speed); put("foot.moving", step.moving); put("foot.running", step.running);
    const ground = groundHeightAt(this.racer.local.track, p.x + 3, p.z - 3, f32(p.y));
    put("ground.found", ground !== undefined); put("ground.y", ground ?? 0);
  }
}
