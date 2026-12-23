import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { vehiclePhysicsParameters } from "../driving/physics-parameters";
import { createBodyParamSpec } from "./body-param";
import { bundledVehicleSpecCatalog } from "./bundled";
import { applyDefaultExceed } from "./default-exceed";
import { itemRaceVehicleSpec } from "./item-race-tuning";
import { speedBaseline } from "./speed-baseline";

const karts = [
  // ID, default exceed type, standard drift gauge, booster duration after default parts
  [1639, 1, 4000, 2800], [1640, 11, 3800, 3115], [1641, 1, 4000, 2823],
  [1642, 1, 4000, 2800], [1643, 2, 3780, 3038], [1644, 4, 3800, 3052],
  [1645, 1, 4000, 2800], [1646, 1, 4000, 2800], [1647, 3, 3790, 3042],
] as const;

test("new XUN karts use the same garage and race parameters at every speed", async () => {
  (globalThis as unknown as { document: unknown }).document ??= {
    createElement: () => ({ relList: { supports: () => true }, style: {}, getContext: () => null }),
  };
  const { AS, JI, h6 } = await import("../generated/vehicle.js");
  const { e6 } = await import("../generated/library.js");
  const catalog = bundledVehicleSpecCatalog();
  for (const [id, exceed, gauge, duration] of karts) {
    const { spec } = catalog.lookup(id, 7);
    assert.equal(spec.defaultExceedType, exceed);
    assert.equal(spec.driftMaxGauge, gauge);
    assert.equal(spec.normalBoosterTime, duration);
    assert.equal(spec.partsLocks[4], Number(id === 1640 || id === 1641));
    assert.equal(spec.vehicleFunctionChargerBranchValue, spec.chargerSystemBoosterUseCount);
    assert.equal(spec.itemSlotCapacity, exceed === 1 ? 3 : 2);
    assert.equal(spec.boostAccelFactorOnlyItem, 1.5);
    for (const version of ["国服", "国服复古", "韩服复古"] as const) {
      for (let speed = 0; speed <= (version === "国服" ? 8 : 5); speed++) {
        const result = JI({ itemId: id }, speed, undefined, version);
        assert.deepEqual(result, AS.createLocalTimeAttackParameters(id, speed, version));
        assert.deepEqual(result, catalog.lookup(id, speed, version));
        const tuned = h6(e6(result.spec, 9, {}, speed), version, speed);
        const baseline = speedBaseline(version, speed);
        assert.equal(tuned.forwardAccel, baseline.forwardAccel + 154);
        assert.equal(tuned.driftMaxGauge, baseline.driftMaxGauge === 1
          ? 1 : gauge + baseline.driftMaxGauge - 4300);
        assert.equal(tuned.normalBoosterTime, speed === 6 ? 2_000_000 : duration);
        assert.ok(Object.values(tuned).flat().every(Number.isFinite), `${id}:${version}:${speed}`);
      }
    }
  }
  assert.throws(() => catalog.lookup(1640, 9), /SpeedType/);
  assert.throws(() => catalog.lookup(999_999, 7), /no vehicle/);
});

const root = fileURLToPath(new URL("../../../", import.meta.url));
test("XUN factory appearance, physics and item racing use the packaged CN kart resources", {
  skip: !existsSync(`${root}mirror/p3553/kart_xun.rho`) && "no kart_xun.rho in this checkout",
}, async t => {
  const { loadResourceLibrary, uniqueBytes } = await import("../../tools/economy-export/resource-library.mjs");
  const { library, formats } = await loadResourceLibrary(root);
  const { el, u10, Tr, u5 } = await import("../generated/library.js");
  const { cv, wk } = await import("../generated/vehicle.js");
  const environment = await formats.rn.load(library);
  const binding = new formats.ha();
  t.after(() => { environment.dispose(); binding.dispose(); });
  const table = formats.x1(await uniqueBytes(library, "zeta_/cn/engine/exceedTypeChange.xml")).root;
  const types = table.children.find((node: { name: string }) => node.name === "exceedTypeList");
  const garage = await library.timeAttackGarageCatalog();
  for (const [id, exceed] of karts) {
    const kart = garage.karts.find((entry: { itemId: number }) => entry.itemId === id);
    assert.equal(kart?.engineGrade, 9, String(id));
    const resources = await formats.t3(library, kart.path, kart.systemKey);
    const body = resources.parameter.value;
    const type = types.children.find((entry: unknown) => Number(formats.j0(entry, "id")) === exceed);
    assert.ok(type, `missing exceed type ${exceed}`);
    const paint = await formats.We(library, kart.orgColorId);
    const texture = await formats.vw(library, resources, kart.textureKey, kart.fixedPlateId,
      paint.primary, paint.high, { itemId: 0, initial: "" });
    assert.deepEqual([texture.width, texture.height], [512, 512], kart.path);
    const wheels = formats.yw(resources, library);
    const visual = await wk(library, cv(body));
    const imported = await new Tr().importVehicleRender(await resources.find(["model.1s"]).bytes(),
      kart.title, texture, await Promise.all(wheels.map((wheel: { bytes(): Promise<Uint8Array> } | undefined) =>
        wheel?.bytes())), visual.isWheelOutline, environment, binding);
    const bounds = formats.J5(imported.model).rootBounds;
    imported.renderScene.dispose();
    u5(imported.object);
    const remote = u10({ dynamics: { attributes: [] } }, body, bounds);
    for (const speed of [4, 7]) {
      const expected = applyDefaultExceed(createBodyParamSpec(body, speed));
      expected.vehicleFunctionChargerBranchValue = expected.chargerSystemBoosterUseCount;
      const { spec } = bundledVehicleSpecCatalog().lookup(id, speed);
      const actual = itemRaceVehicleSpec(spec, { kind: "item" }, body, 0);
      assert.deepEqual(actual, expected, `${kart.path}:${speed}`);
      const local = el(bounds, actual.footprintExtent0, actual.footprintExtent1);
      assert.deepEqual(remote, { mass: actual.mass, halfWidth: local.rawX, halfLength: local.rawY });
      assert.equal(actual.instAccelGaugeMinUsable,
        actual.instAccelGaugeLength * Number(formats.j0(type, "accelGaugeMinUsable")) / 100);
      assert.equal(actual.chargerSystemBoosterUseCount, Number(formats.j0(type, "chargerSystemboosterUseCount")));
      assert.equal(actual.chargeInstAccelGaugeByWall, Math.fround(Number(formats.j0(type, "chargeInstAccelGaugeByWall"))));
      const physics = vehiclePhysicsParameters(actual,
        { autoChargeLowSpeed: Number(formats.j0(body.body, "autoChargeLowSpeed")),
          driftGaugeReset: true, wheelPosition: 0.85 }, kart.engineGrade);
      assert.equal(physics.boostAccelFactorOnlyItem, Math.fround(exceed === 1 ? 1.7 : 1.5));
    }
  }
});
