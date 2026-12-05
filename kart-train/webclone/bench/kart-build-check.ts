// The build code reaches the kart exactly as the game's garage would apply it, and the stock kart is untouched.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { bundledVehicleSpecCatalog } from "../KartSim-src/client/src/physics/bundled";
import { kartProfile } from "../KartSim-src/client/kart-profile";
import { KartEnv } from "../KartSim-src/client/kartenv";
import { applyKartBuild, decodeKartBuild, garageRecord } from "../KartSim-src/client/kart-build";

const client = process.argv[2];
if (!client) throw Error("usage: kart-build-check.mjs <client-directory>");
const f32 = Math.fround, catalog = bundledVehicleSpecCatalog();
const builds = JSON.parse(readFileSync(join(client, "kart-builds.json"), "utf8")).karts as Record<string, any>;
const pick = (test: (row: any) => boolean) => {
  const found = Object.entries(builds).find(([, row]) => test(row));
  if (!found) throw Error("no kart of that kind in kart-builds.json");
  return Number(found[0]);
};
const stock = (id: number) => {
  const profile = kartProfile(id);
  return { profile, spec: catalog.createVehicleParameters({ itemId: id, systemKey: profile.systemKey }, 7, profile.body).spec as any };
};
const tuned = (id: number, code: string, speed = 7) => {
  const { profile, spec } = stock(id);
  return applyKartBuild(spec, profile.engineGrade, code, speed, id) as any;
};
const changed = (before: any, after: any) => Object.keys(before).filter(key =>
  JSON.stringify(before[key]) !== JSON.stringify(after[key])).sort();

// The code is read segment by segment, in order.
assert.deepEqual(decodeKartBuild("e1080h900w1180b810x3paaa5c132393"), { parts: { engine: 1080, handle: 900, wheel: 1180, booster: 810 },
  exceed: 3, points: [10, 10, 10, 5], cube: [103, 203, 903] });
assert.deepEqual(decodeKartBuild("s153575"), { parts: {}, skills: [[1, 5], [3, 5], [7, 5]] });
for (const bad of ["", "h1e1", "pbbbb", "c1", "kbe1"]) assert.throws(() => decodeKartBuild(bad), /改装码无法识别/);

// X parts set the four slot parameters to the values of the garage's own formulas.
const x = pick(row => row.parts === "x" && !row.locks);
const xStock = stock(x).spec, xBuilt = tuned(x, "e1080h1080w1080b1080");
assert.equal(xBuilt.transAccelFactor, f32(f32((1080 - 800) / 25e3 + 1.645) + f32(0.2005)));
assert.equal(xBuilt.steerConstraint, f32(f32((1080 - 800) / 250 + 22.4) + f32(1.95)));
assert.equal(xBuilt.driftEscapeForce, f32(1080 * 2 + 2200 + 400));
assert.equal(xBuilt.normalBoosterTime, f32(1080 - 940 + 3000));
assert.deepEqual(changed(xStock, xBuilt), ["driftEscapeForce", "normalBoosterTime", "steerConstraint", "transAccelFactor"]);
// A V1 engine and wheel are listed 100 higher; an X value is not in the V1 list.
const v1 = pick(row => row.parts === "v1" && !row.locks);
assert.equal(tuned(v1, "e1180").transAccelFactor, f32(f32((1180 - 800) / 25e3 + 1.645) + f32(0.2005)));
assert.throws(() => tuned(v1, "e815"), /不在这代车的部件目录里/);
// A locked slot is refused by the game itself.
const locked = Object.entries(builds).find(([, row]) => row.parts === "x" && row.locks?.[0]);
if (locked) assert.throws(() => tuned(Number(locked[0]), "e1080"), /槽已锁定/);

// 1–9 代 strengthening and the cube add the game's table values, as 32-bit floats.
const classic = pick(row => row.progression === "classic" && row.cube);
const cStock = stock(classic).spec, cBuilt = tuned(classic, "paaa5c132393");
assert.equal(cBuilt.dragFactor, f32(f32(cStock.dragFactor + f32(-0.0022)) + f32(-0.0012)));
assert.equal(cBuilt.forwardAccel, f32(f32(cStock.forwardAccel + f32(3.5)) + f32(1.5)));
assert.equal(cBuilt.cornerDrawFactor, f32(cStock.cornerDrawFactor + f32(0.001)));
assert.equal(cBuilt.steerConstraint, f32(cStock.steerConstraint + f32(0.2)));
assert.equal(cBuilt.driftEscapeForce, f32(f32(cStock.driftEscapeForce + f32(210)) + f32(50)));
assert.equal(cBuilt.transAccelFactor, f32(cStock.transAccelFactor + f32(0.0014)));
assert.equal((garageRecord(decodeKartBuild("paaa5"), cStock, stock(classic).profile.engineGrade).progression as any).level, 5);
assert.equal((garageRecord(decodeKartBuild("p1100"), cStock, stock(classic).profile.engineGrade).progression as any).level, 1);
assert.throws(() => tuned(classic, "e1080"), /不能在这里换部件/);
assert.throws(() => tuned(classic, "s153575"), /只有迅车型有迅强化/);
// 无限 keeps its fixed gauge: the cube's 集气速度 is skipped at speed 4, as in the game.
assert.equal(tuned(classic, "c132383", 4).driftMaxGauge, cStock.driftMaxGauge);
assert.equal(tuned(classic, "c132383", 7).driftMaxGauge, f32(cStock.driftMaxGauge + f32(-200)));

// 迅: part levels replace the built-in part's share, skills add theirs, the exceed type swaps the preset.
const xun = pick(row => row.parts === "xun" && !row.locks);
const sStock = stock(xun).spec, sBuilt = tuned(xun, "e30s153575");
assert.ok(sBuilt.transAccelFactor > sStock.transAccelFactor);
assert.equal(sBuilt.forwardAccel, f32(sStock.forwardAccel + f32(3.5)));
assert.equal(sBuilt.dragFactor, f32(sStock.dragFactor + f32(-0.00225)));
const otherExceed = sStock.defaultExceedType === 3 ? 2 : 3;
assert.equal(tuned(xun, `x${otherExceed}`).defaultExceedType, otherExceed);
assert.throws(() => tuned(xun, "paaa5"), /没有 1–9 代的强化/);
assert.throws(() => tuned(x, "x3"), /超负荷/);

// The stock kart and the practice kart.
assert.equal(applyKartBuild(xStock, 7, undefined, 7, x), xStock);
assert.equal(applyKartBuild(xStock, 7, "", 7, x), xStock);
assert.throws(() => applyKartBuild(stock(0).spec, stock(0).profile.engineGrade, "c132393", 7, 0), /练习车不能改装/);

// The environment builds the kart from the tuned spec, and without a build it builds the same kart as before.
const map = ["village_R01", "mine_R01", "desert_I05"].find(id => existsSync(join(client, `${id}-track.1s`)));
let env = "no unpacked track here, environment not built";
if (map) {
  const make = (kartBuild?: string) => new KartEnv({ track: join(client, `${map}-track.1s`), trackId: map, param: "", laps: 1,
    kartItemId: x, kartBuild, speedGrade: 7, version: "国服" }) as any;
  const plain = make().vehicleArgs[0], built = make("e1080h1080w1080b1080c132393").vehicleArgs[0];
  assert.deepEqual(make("").vehicleArgs[0], plain);
  assert.ok(built.forwardAccel > plain.forwardAccel);
  assert.notEqual(built.normalBoosterTime, plain.normalBoosterTime);
  env = `${map}: forwardAccel ${plain.forwardAccel} -> ${built.forwardAccel}`;
}
console.log(`PASS kart builds follow the garage (X #${x}, V1 #${v1}, 1–9代 #${classic}, 迅 #${xun}; ${env})`);
