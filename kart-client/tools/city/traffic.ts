// Cars on the lanes of 卡丁城 as the web client shows them, for tools/city/traffic.py:
//   node traffic.mjs <built site> <node's time now> <script> <result>
// Script: "p <frame of the node in hex>" and "t <node's time>". Result, for every t: the lights, then id x y z forward (3) speed steering brakes of every car.
import { writeFileSync } from "node:fs";
import { openLibrary } from "@native/head-track";
import { openWebTrack, random } from "@native/web-race";
import raw from "@head/city/traffic-network.json";
import { parseTrafficNetwork, signalAspect } from "@head/city/city-traffic-network.ts";
import { CityTraffic } from "@head/city/city-traffic.ts";
import { CAR_BRAKE, CAR_HORN, decodeTrafficPacket, encodeTrafficPacket } from "@head/city/city-traffic-protocol.ts";

const [site, begin, script, result] = process.argv.slice(2) as [string, string, string, string];
const network = parseTrafficNetwork(raw as any), chance = random(20261225), T0 = +begin;
const { world } = await openWebTrack(await openLibrary(site), "kartcity", "speed-individual");
let tick = T0;
const traffic: any = new CityTraffic({ track: world, network, serverNow: () => tick } as any);

interface Car { id: number; path: number; s: number; v: number; flags: number; model: number; lateral: number }
const anywhere = (car: Partial<Car>) => { const path = Math.floor(chance() * network.paths.length); return Object.assign(car, { path, s: chance() * network.paths[path]!.length }) as Car; };
const cars = Array.from({ length: 150 }, (_, id) => anywhere({ id: id + 1, v: chance() * 17, flags: 0, model: Math.floor(chance() * 256), lateral: 0 }));
const heads = network.junctions.flatMap(junction => junction.control === "signal" && junction.signal
  ? (junction.lamps ?? []).filter(lamp => junction.approaches[lamp.approach]).map(lamp => [junction.signal!, junction.approaches[lamp.approach]!.group] as const) : []);

const lines: string[] = [], out: string[] = [];
for (let step = 0; step < 400; step++) {
  for (const car of cars) {
    car.v = Math.max(0, Math.min(20, car.v + (chance() - 0.5) * 2)); car.s += car.v * 0.1;
    car.lateral = Math.max(-1.5, Math.min(1.5, car.lateral + (chance() - 0.5) * 0.1));
    car.flags = (chance() < 0.2 ? CAR_BRAKE : 0) | (chance() < 0.01 ? CAR_HORN : 0);
    for (let path = network.paths[car.path]!; car.s > path.length; path = network.paths[car.path]!) {
      if (!path.next.length) { anywhere(car); break; }
      car.s -= path.length; car.path = path.next[Math.floor(chance() * path.next.length)]!;
    }
    if (chance() < 0.001) anywhere(car);
  }
  // Some frames get lost.
  if (step % 17 !== 5) {
    const bytes = encodeTrafficPacket({ tick: (T0 + step * 100) % 2 ** 32, network: network.wireId, cars: cars.filter(() => chance() < 0.97) });
    lines.push(`p ${Buffer.from(bytes).toString("hex")}`);
    tick = T0 + step * 100 + 60; traffic.receive(decodeTrafficPacket(bytes)!);
  }
  tick = T0 + step * 100 + 60 + Math.floor(chance() * 400) / 4;
  // Now and then nothing comes for long.
  if (step % 50 === 49) tick += chance() * 1500;
  lines.push(`t ${tick}`);
  traffic.frameNumber++;
  out.push(`lights ${heads.map(([plan, group]) => signalAspect(plan, group, tick)).join("")}`);
  for (const car of [...traffic.cars.values()].sort((a: any, b: any) => a.id - b.id)) {
    const { position: p, forward: f } = traffic.poseOf(car);
    out.push([car.id, p.x, p.y, p.z, f.x, f.y, f.z, car.speed, car.steer, car.brake ? 1 : 0].join(" "));
  }
}
writeFileSync(script, lines.join("\n") + "\n"); writeFileSync(result, out.join("\n") + "\n");
