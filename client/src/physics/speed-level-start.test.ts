import assert from "node:assert/strict";
import test from "node:test";
import { speedLevelForwardDelta, speedLevelStartForces } from "./body-param";
import { bundledVehicleSpecCatalog } from "./bundled";

// The generated race code looks at the document while it loads.
(globalThis as unknown as { document: unknown }).document ??= {
  createElement: () => ({ relList: { supports: () => true } }),
};
const { h6 } = await import("../generated/vehicle.js");

const f32 = Math.fround;
const spec = { startForwardAccelItem: 2240, startForwardAccelSpeed: f32(3636.8), forwardAccel: 2240 };

test("the start boost moves with a CN speed level by the kart file's start factors", () => {
  assert.equal(speedLevelForwardDelta("国服", 0), -200);
  assert.equal(speedLevelForwardDelta("国服", 2), 750);
  const body = { StartForwardAccelFactorSpeed: "1.7" };
  const s1 = speedLevelStartForces(spec, body, "国服", 0);
  assert.equal(s1.startForwardAccelSpeed, f32(f32(3636.8) + f32(1.7 * -200)));
  assert.equal(s1.startForwardAccelItem, 2040, "no item factor: the plain forward force, which moves by the same amount");
  const s3 = speedLevelStartForces(spec, { body: { attributes: [
    { name: "StartForwardAccelFactorSpeed", value: "1.8" }, { name: "StartForwardAccelFactorItem", value: "1.9" },
  ] } }, "国服", 2);
  assert.equal(s3.startForwardAccelSpeed, f32(f32(3636.8) + f32(1.8 * 750)));
  assert.equal(s3.startForwardAccelItem, f32(2240 + f32(1.9 * 750)));
  assert.equal(s1.forwardAccel, spec.forwardAccel, "only the two start forces change");
});

test("levels without their own forward force, other versions and a missing kart file change nothing", () => {
  const body = { StartForwardAccelFactorSpeed: "1.7" };
  for (const speed of [7, 4, 8]) assert.equal(speedLevelStartForces(spec, body, "国服", speed), spec, String(speed));
  assert.equal(speedLevelStartForces(spec, undefined, "国服", 0), spec);
  assert.equal(speedLevelStartForces(spec, body, "国服复古", 2), spec);
  assert.throws(() => speedLevelStartForces(spec, { StartForwardAccelFactorSpeed: "fast" }, "国服", 0), /not finite/);
});

test("the race's speed step applies it only when it is given the kart file", () => {
  // Kart 849 at S1: official recordings show the start force 9 % under the standard-speed value.
  const standard = bundledVehicleSpecCatalog().lookup(849, 7).spec;
  const plain = h6(standard, "国服", 0);
  assert.equal(plain.startForwardAccelSpeed, standard.startForwardAccelSpeed);
  const level = h6(standard, "国服", 0, { StartForwardAccelFactorSpeed: "1.7" });
  assert.equal(level.startForwardAccelSpeed, f32(standard.startForwardAccelSpeed + f32(1.7 * -200)));
  assert.equal(level.forwardAccel, plain.forwardAccel);
  assert.equal(h6(standard, "国服", 7, { StartForwardAccelFactorSpeed: "1.7" }).startForwardAccelSpeed,
    standard.startForwardAccelSpeed);
});
