import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import { buildReleaseVehicleData } from "./release-data-builder";
import { d10 as runtimeD10, h10 as runtimeH10, hn as runtimeHn } from "../generated/data.js";

const local = (name: string) => readFileSync(new URL(`./data/${name}`, import.meta.url), "utf8");
const extracted = (name: string) => readFileSync(
  new URL(`../../../recovered/embedded-data/${name}`, import.meta.url), "utf8",
);
const referenceFiles = ["vehicle-physics-h10.csv", "vehicle-physics-d10.csv", "vehicle-physics-overrides.mjs"];
const missingReferences = referenceFiles.filter(name => !existsSync(
  new URL(`../../../recovered/embedded-data/${name}`, import.meta.url),
));
// Private release captures are not included in public checkouts. Keep their
// comparisons available when installed, without making them a build dependency.
const releaseComparison = { skip: missingReferences.length > 0
  ? `Private recovered/embedded-data fixtures unavailable: ${missingReferences.join(", ")}` : false };
const referenceUrl = new URL("../../../recovered/embedded-data/vehicle-physics-overrides.mjs", import.meta.url);
const originalMap = missingReferences.length === 0
  ? (await import(referenceUrl.href) as { vehiclePhysicsOverrides: Map<string, Record<string, number>> }).vehiclePhysicsOverrides
  : undefined;

function referenceAliases(map: Map<string, object>): Record<string, string> {
  const firstKey = new Map<object, string>();
  const aliases: Record<string, string> = {};
  for (const [key, value] of map) {
    const target = firstKey.get(value);
    if (target === undefined) firstKey.set(value, key);
    else aliases[key] = target;
  }
  return aliases;
}

// Only the independently verified differences documented in physics/README.md
// are allowed. Check the original values and the corrected values, including
// exact float encodings, and keep the private capture itself immutable.
function expectedD10(): string {
  const changes = [
    [16, "0.7154901623725891", "0.6639999747276306"],
    [22, "24.760000228881836", "25.1560001373291"],
    [28, "4318", "4766"],
    [33, "3080", "3044"],
    [38, "1.4035999774932861", "1.8570599555969238"],
  ] as const;
  const speeds: string[] = [];
  const result = extracted("vehicle-physics-d10.csv").replace(/^1604,[47],[^\r\n]*/gm, line => {
    const values = line.split(",");
    speeds.push(values[1]!);
    for (const [index, before, after] of changes) {
      assert.equal(values[index], before);
      values[index] = after;
    }
    return values.join(",");
  });
  assert.deepEqual(speeds, ["4", "7"]);
  return result;
}

function expectedOverrides() {
  assert.ok(originalMap);
  const result = structuredClone(originalMap);
  for (const speed of [4, 7]) {
    const rider = result.get("1466:" + speed)!;
    const artemis = result.get("1486:" + speed)!;
    assert.equal(originalMap.get("1466:" + speed)?.transAccelFactor, 1.8624000549316406);
    assert.equal(originalMap.get("1466:" + speed)?.boostAccelFactor, 1.5399999618530273);
    assert.equal(originalMap.get("1486:" + speed)?.instAccelGaugeMinUsable, 200);
    delete rider.transAccelFactor;
    delete rider.boostAccelFactor;
    delete artemis.instAccelGaugeMinUsable;
  }
  return result;
}

test("editable CSV matches the captured release with the verified 1604 default parts", releaseComparison, () => {
  assert.equal(local("vehicle-physics-h10.csv"), extracted("vehicle-physics-h10.csv"));
  assert.equal(local("vehicle-physics-d10.csv"), expectedD10());
});

test("editable JSON reconstructs every original Map key, value and alias", releaseComparison, () => {
  assert.ok(originalMap);
  const aliasesJson = local("vehicle-physics-aliases.json");
  const data = buildReleaseVehicleData(
    local("vehicle-physics-h10.csv"),
    local("vehicle-physics-d10.csv"),
    local("vehicle-physics-overrides.json"),
    aliasesJson,
  );

  assert.equal(data.h10, extracted("vehicle-physics-h10.csv"));
  assert.equal(data.d10, expectedD10());
  assert.equal(data.hn.size, originalMap.size);
  assert.deepEqual([...data.hn.keys()], [...originalMap.keys()], "Map iteration order");
  for (const [key, expected] of expectedOverrides()) {
    const actual = data.hn.get(key);
    assert.ok(actual, `missing ${key}`);
    assert.deepEqual(Object.keys(actual), Object.keys(expected), `${key} field order`);
    assert.deepEqual(actual, expected, `${key} fields`);
    for (const field of Object.keys(expected)) {
      assert.ok(Object.is(actual[field], expected[field]), `${key}.${field} exact number`);
    }
  }
  const aliases = JSON.parse(aliasesJson) as Record<string, string>;
  assert.deepEqual(aliases, referenceAliases(originalMap));
  assert.deepEqual(referenceAliases(data.hn), referenceAliases(originalMap));
});

test("generated data module exposes the readable files with release semantics", releaseComparison, () => {
  assert.ok(originalMap);
  assert.equal(runtimeH10, extracted("vehicle-physics-h10.csv"));
  assert.equal(runtimeD10, expectedD10());
  assert.deepEqual([...runtimeHn.keys()], [...originalMap.keys()]);
  assert.deepEqual(runtimeHn, expectedOverrides());
  assert.deepEqual(referenceAliases(runtimeHn), referenceAliases(originalMap));
});

test("generated data includes every public vehicle override and preserves declared aliases", () => {
  const overrides = JSON.parse(local("vehicle-physics-overrides.json")) as Record<string, Record<string, number>>;
  const aliases = JSON.parse(local("vehicle-physics-aliases.json")) as Record<string, string>;
  assert.equal(runtimeH10, local("vehicle-physics-h10.csv"));
  assert.equal(runtimeD10, local("vehicle-physics-d10.csv"));
  assert.deepEqual([...runtimeHn.keys()], Object.keys(overrides));
  for (const [key, expected] of Object.entries(overrides)) assert.deepEqual(runtimeHn.get(key), expected, key);
  assert.deepEqual(referenceAliases(runtimeHn), aliases);
  for (const [alias, target] of Object.entries(aliases)) assert.equal(runtimeHn.get(alias), runtimeHn.get(target));
});

test("alias metadata rejects a missing or divergent target", () => {
  const csv = "example\n";
  const json = JSON.stringify({ "1466:4": { speed: 1 }, "1466:7": { speed: 2 } });
  assert.throws(
    () => buildReleaseVehicleData(csv, csv, json, '{"1466:7":"1466:4"}'),
    /differs/,
  );
  assert.throws(
    () => buildReleaseVehicleData(csv, csv, json, '{"1466:7":"missing"}'),
    /missing vehicle override alias/,
  );
});
