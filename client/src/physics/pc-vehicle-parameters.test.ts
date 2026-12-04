import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { bundledVehicleSpecCatalog } from './bundled';
import { VehicleSpecCatalog } from './catalog';
import { KART_FIELDS, PART_LOCK_FIELDS } from './fields';
import { finalizePcVehicleSpeed, hasPcVehicleParameters, pcVehicleData } from './pc-vehicle-parameters';
import { applyManagedVehicleSpec } from './managed-vehicle';
import { parseVehicleDisplaySettings } from '../resources/vehicle-display-settings';
import { itemRaceVehicleSpec } from './item-race-tuning';
import { taiwanVehicleVariants } from '../resources/taiwan-vehicle-variants';

(globalThis as unknown as { document: unknown }).document = {
  createElement: () => ({ relList: { supports: () => true } }),
};
const { AS, h6 } = await import('../generated/vehicle.js');
const { e6, LI } = await import('../generated/library.js');
const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8');
const legacy = new VehicleSpecCatalog(read('./data/vehicle-physics-h10.csv'),
  read('./data/vehicle-physics-d10.csv'), JSON.parse(read('./data/vehicle-physics-overrides.json')));
const fixture = JSON.parse(read('./fixtures/pc-stock-packets.json')) as {
  provenance: { launcherSha256: string }; fields: string[];
  rows: Array<{ webId: number; nativeId: number; hashes: Record<string, string> }>;
};
const details = JSON.parse(read('../../../server-go/internal/data/economy/vehicle-details.json'));
const grades = new Map<number, number>(details.vehicles.map((v: { identity: { itemId: number; engineGrade: number } }) =>
  [v.identity.itemId, v.identity.engineGrade]));
const f32 = Math.fround;
const variants = new Map(taiwanVehicleVariants.map(row => [row.cnItemId, row.itemId]));
const twId = (id: number) => {
  const variant = variants.get(id);
  assert.ok(variant, `TW variant for ${id}`);
  return variant;
};
const value = (spec: Record<string, unknown>, field: string): number => {
  const lock = PART_LOCK_FIELDS.indexOf(field as typeof PART_LOCK_FIELDS[number]);
  return (lock >= 0 ? (spec.partsLocks as number[])[lock] : spec[field]) as number;
};

test('separate TW variants match independently interpreted PC packet vectors at all seven supported speeds', () => {
  assert.equal(fixture.provenance.launcherSha256, pcVehicleData().provenance.launcherSha256);
  assert.equal(fixture.rows.length, 1121);
  let checked = 0;
  for (const row of fixture.rows.filter(row => variants.has(row.webId))) for (const [speedText, expected] of Object.entries(row.hashes)) {
    const speed = Number(speedText);
    const lookup = AS.createVehicleTimeAttackParameters({ itemId: twId(row.webId) }, speed);
    assert.ok(hasPcVehicleParameters(lookup.spec), `${row.webId} restoration active`);
    const actual = h6(e6(lookup.spec, grades.get(row.webId), {}, speed), '国服', speed);
    const bytes = Buffer.alloc(fixture.fields.length * 4);
    fixture.fields.forEach((field, i) => bytes.writeFloatLE(value(actual, field), i * 4));
    assert.equal(createHash('sha256').update(bytes).digest('hex'), expected,
      `PC ${row.nativeId} -> web ${row.webId}, speed ${speed}`);
    checked++;
  }
  assert.equal(checked, 765 * 7);
});

test('every original vehicle keeps its CN base across all supported speeds and retro profiles', () => {
  for (const row of pcVehicleData().records) {
    for (const version of ['国服', '国服复古', '韩服复古'] as const)
      for (const speed of version === '国服' ? [0, 1, 2, 3, 4, 5, 6, 7, 8] : [0, 1, 2, 3, 4, 5]) {
        const actual = bundledVehicleSpecCatalog().lookup(row.webId, speed, version);
        assert.equal(hasPcVehicleParameters(actual.spec), false);
        assert.deepEqual(actual, legacy.lookup(row.webId, speed, version));
      }
  }
  assert.equal(bundledVehicleSpecCatalog().lookup(433, 7).spec.driftEscapeForce, 4800);
});

test('regional IDs, collision/gauge fields, and unsupported fields retain their own provenance', () => {
  const current = bundledVehicleSpecCatalog().lookup(twId(1466), 7);
  assert.equal(current.source, 'local-pc-tw-launcher:1456');
  assert.equal(current.spec.driftMaxGauge, 3820);
  assert.equal(current.spec.transAccelFactor, f32(1.8579));
  assert.equal(current.spec.boostAccelFactor, f32(1.534));
  assert.equal(current.spec.antiCollideBalance, f32(0.94));
  const old = legacy.lookup(1466, 7).spec;
  for (const field of KART_FIELDS.filter(f => !pcVehicleData().fields.includes(f)))
    assert.equal(value(current.spec, field), value(old, field), `unextracted ${field}`);
  assert.equal(JSON.stringify(current.spec).includes('localPc'), false);
  const changed = bundledVehicleSpecCatalog().lookup(twId(433), 7).spec;
  assert.equal(changed.driftEscapeForce, 3600);
  assert.equal(changed.antiCollideBalance, 1);
  assert.equal(changed.driftGaguePreservePercent, 0);
});

test('conflicting aliases and unsupported speed versions retain the original web profile', () => {
  assert.deepEqual(pcVehicleData().conflicts.map(r => r.webId), [592, 777]);
  for (const id of [592, 777]) {
    const actual = bundledVehicleSpecCatalog().lookup(id, 7);
    assert.equal(hasPcVehicleParameters(actual.spec), false);
    assert.deepEqual(actual, legacy.lookup(id, 7));
  }
  for (const [version, speed] of [['国服', 5], ['国服', 8], ['国服复古', 4], ['韩服复古', 3]] as const) {
    const actual = bundledVehicleSpecCatalog().lookup(twId(1466), speed, version);
    assert.deepEqual(actual, legacy.lookup(1466, speed, version));
    assert.equal(finalizePcVehicleSpeed(actual.spec, version, speed), undefined);
  }
});

test('native speed delta runs once and retains explicit administrator changes', () => {
  const base = bundledVehicleSpecCatalog().lookup(twId(1466), 0);
  const settings = parseVehicleDisplaySettings({ disabledVehicleIds: [], version: 'test', updatedAt: 0,
    vehicleOverrides: { [`catalog:3:${twId(1466)}`]: { metadata: {}, profiles: { '7': { driftEscapeForce: 6000, antiCollideBalance: 0.75 } } } } });
  const modified = applyManagedVehicleSpec(base, { itemId: twId(1466) }, 0, '国服', settings);
  const final = h6(e6(modified.spec, grades.get(1466), {}, 0), '国服', 0);
  assert.equal(final.driftEscapeForce, 5750);
  assert.equal(final.antiCollideBalance, 0.75);
  assert.equal(final.startForwardAccelItem, f32(base.spec.startForwardAccelItem - 200));
  assert.equal(final.startForwardAccelSpeed, f32(base.spec.startForwardAccelSpeed - 360));
  assert.equal(h6(final, '国服', 0), final);
  assert.throws(() => h6(final, '国服', 1), /重复切换/);
});

test('flying-pet assembly adds to native start forces instead of recalculating them from CN XML', () => {
  const base = bundledVehicleSpecCatalog().lookup(twId(1466), 0).spec;
  const pet = { stats: { dragFactor: 0, forwardAccel: 0, driftEscapeForce: 0,
    cornerDrawFactor: 0, normalBoosterTime: 0, itemBoosterTime: 0, teamBoosterTime: 0,
    startForwardAccelItem: 125, startForwardAccelSpeed: 250 } };
  const body = { body: { attributes: [{ name: 'StartForwardAccelFactorSpeed', value: '2.1' }] } };
  const final = LI(base, grades.get(1466), {}, 0, body, pet,
    (s: typeof base) => h6(s, '国服', 0));
  assert.equal(final.startForwardAccelItem, f32(f32(base.startForwardAccelItem - 200) + 125));
  assert.equal(final.startForwardAccelSpeed, f32(f32(base.startForwardAccelSpeed - 360) + 250));
  assert.equal(final.driftMaxGauge, 3490);
});

test('item-race resource overlays preserve PC fields while retaining pet bonuses', () => {
  const pc = bundledVehicleSpecCatalog().lookup(twId(433), 7).spec;
  const item = itemRaceVehicleSpec(pc, { kind: 'item' }, { BoosterAccelFactorItem: '1.8' }, 5);
  assert.equal(item.boostAccelFactorOnlyItem, pc.boostAccelFactorOnlyItem);
  assert.equal(item.itemBoosterTime, f32(pc.itemBoosterTime + 250));
  const unported = legacy.lookup(433, 7).spec;
  assert.equal(itemRaceVehicleSpec(unported, { kind: 'item' }, { BoosterAccelFactorItem: '1.8' }, 0)
    .boostAccelFactorOnlyItem, f32(1.8));
});
