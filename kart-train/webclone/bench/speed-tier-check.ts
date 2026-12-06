import assert from "node:assert/strict";
import { join } from "node:path";
import { bundledVehicleSpecCatalog } from "../KartSim-src/client/src/physics/bundled";
import { vehiclePhysicsParameters } from "../KartSim-src/client/src/driving/physics-parameters";
import { defaultCnSpeedType, speedBaseline } from "../KartSim-src/client/src/physics/speed-baseline";
import { kartProfile } from "../KartSim-src/client/kart-profile";
import { KartEnv, speedTypeSpec } from "../KartSim-src/client/kartenv";

const f32 = Math.fround;
const catalog = bundledVehicleSpecCatalog();

function physics(speed: number) {
  const profile = kartProfile(1636);
  const spec = catalog.createVehicleParameters({ itemId: 1636, systemKey: profile.systemKey }, speed,
    profile.body, "国服");
  return {
    spec: spec.spec,
    adjusted: speedTypeSpec(spec.spec as any, "国服", speed),
    values: vehiclePhysicsParameters(speedTypeSpec(spec.spec as any, "国服", speed) as any,
      profile.visual, profile.engineGrade),
  };
}

const standard = physics(7), s3 = physics(2);

// The catalog stays on the CN standard row; without the delta S3 would be identical.
assert.equal((standard.spec as any).forwardAccel, (s3.spec as any).forwardAccel);
assert.notEqual((s3.adjusted as any).forwardAccel, (standard.adjusted as any).forwardAccel);

// The delta is exactly the SpeedType table difference, applied as float32.
const s3tier: any = speedBaseline("国服", 2), cn: any = defaultCnSpeedType;
for (const name of ["forwardAccel", "dragFactor", "steerConstraint", "driftMaxGauge"]) {
  assert.equal((s3.adjusted as any)[name], f32(f32((standard.spec as any)[name]) + (s3tier[name] - cn[name])));
}
assert.ok(standard.values.forwardAccel < s3.values.forwardAccel);
assert.ok(standard.values.steerConstraint < s3.values.steerConstraint);

// Speed 7 applies no arithmetic at all.
assert.deepEqual(standard.adjusted, standard.spec);

// The two special rows of the release: infinite keeps its gauge, true infinite keeps its boosters.
const infinite = speedTypeSpec({ ...(standard.spec as any) }, "国服", 4);
assert.equal((infinite as any).driftMaxGauge, 1);
const trueInfinite = speedTypeSpec({ ...(standard.spec as any) }, "国服", 6);
assert.equal((trueInfinite as any).normalBoosterTime, 2_000_000);
assert.equal((trueInfinite as any).teamBoosterTime, 2_000_000);

// The environment must build the same car the page builds for the same tier.
const client = process.argv[2];
if (!client) throw Error("usage: speed-tier-check.mjs <client-directory>");
const track = join(client, "mine_R01-track.1s");
const build = (speed: number) => new KartEnv({ track, trackId: "mine_R01", param: "", laps: 1,
  kartItemId: 1636, speedGrade: speed, version: "国服" });
const standardEnv = build(7) as any, s3Env = build(2) as any;
assert.equal(standardEnv.vehicleArgs[0].forwardAccel, standard.values.forwardAccel);
assert.equal(s3Env.vehicleArgs[0].forwardAccel, s3.values.forwardAccel);
assert.ok(s3Env.vehicleArgs[0].forwardAccel > standardEnv.vehicleArgs[0].forwardAccel);

// The start boost follows the level too: the kart file's start factor times the level's forward-force difference.
const startFactor = Number(kartProfile(1636).body.StartForwardAccelFactorSpeed) || 1;
assert.equal(s3Env.vehicleArgs[0].startForwardAccelSpeed,
  f32(standardEnv.vehicleArgs[0].startForwardAccelSpeed + f32(startFactor * (s3tier.forwardAccel - cn.forwardAccel))));
assert.ok(s3Env.vehicleArgs[0].startForwardAccelSpeed > standardEnv.vehicleArgs[0].startForwardAccelSpeed);

console.log(`PASS S3 physics differs from standard (forwardAccel ${standard.values.forwardAccel} -> ${s3.values.forwardAccel})`);
