import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { appendTaiwanVehicleVariants, taiwanVehicleVariants } from './taiwan-vehicle-variants';
import { loadVehicleItemIds, loadVehicleEngineGrades } from './vehicle-identity';
import { taiwanVehicles } from './taiwan-vehicles';
import { createItemPassiveTable, racerPassives, animalBoosterIcon } from '../item/item-passives';
import type { GarageItemDefinition } from './timeattack-items';

const details = JSON.parse(readFileSync(new URL('../../../server-go/internal/data/economy/vehicle-details.json', import.meta.url), 'utf8'));
const originals: GarageItemDefinition[] = details.vehicles.map((row: { identity: GarageItemDefinition }) => row.identity)
  .filter((row: GarageItemDefinition) => row.identityClass !== 'taiwan-variant');

test('only materially different TW vehicles get independent IDs and a single regional suffix', () => {
  assert.equal(taiwanVehicleVariants.length, 765);
  const occupied = new Set(originals.filter(row => row.itemId).map(row => row.itemId));
  for (const row of taiwanVehicleVariants) {
    assert.ok(row.itemId >= 55000 && row.itemId <= 65535);
    assert.equal(occupied.has(row.itemId), false);
    occupied.add(row.itemId);
    assert.ok(row.differingFields.length > 0);
    assert.ok(row.title.endsWith('(台服)'));
    assert.equal(row.title.match(/台服/g)?.length, 1);
  }
  for (const row of taiwanVehicles.filter(row => row.source === 'taiwan'))
    assert.ok(row.definition.title!.endsWith('(台服)'));
});

test('appended variants preserve CN identities, paints, metadata and default model lookups', async () => {
  const appended = appendTaiwanVehicleVariants(originals);
  assert.equal(appended.length, originals.length + 765);
  for (let i = 0; i < originals.length; i++) assert.equal(appended[i], originals[i]);
  const library = (definitions: GarageItemDefinition[]) => ({ itemTableGarageDefinitions: async () => definitions }) as never;
  assert.deepEqual(await loadVehicleItemIds(library(appended)), await loadVehicleItemIds(library(originals)));
  assert.deepEqual(await loadVehicleEngineGrades(library(appended)), await loadVehicleEngineGrades(library(originals)));
  for (const variant of taiwanVehicleVariants) {
    const cn = originals.find(row => row.itemId === variant.cnItemId)!;
    const tw = appended.find(row => row.itemId === variant.itemId)!;
    assert.deepEqual(tw, { ...cn, itemId: variant.itemId, title: variant.title, identityClass: 'taiwan-variant' });
  }
  assert.throws(() => appendTaiwanVehicleVariants(appended), /冲突/);
});

test('TW item passives and inherited model booster icons resolve under their separate IDs', () => {
  const variant = taiwanVehicleVariants.find(row => Number(row.sourceItemAttributes.mine?.split(',')[0]) > 0)!;
  const xml = (id: number, attrs: Record<string, string>) => ({ name: 'itemtable', attributes: [], children: [
    { name: 'kart', children: [], attributes: Object.entries({ ...attrs, id: String(id) }).map(([name, value]) => ({ name, value })) },
  ] });
  const table = createItemPassiveTable(xml(variant.cnItemId, { mine: '1' }), undefined,
    xml(variant.itemId, variant.sourceItemAttributes));
  assert.equal(racerPassives(table, { '3': variant.cnItemId }).kart.mine, 1);
  assert.equal(racerPassives(table, { '3': variant.itemId }).kart.mine, Number(variant.sourceItemAttributes.mine!.split(',')[0]));
  assert.equal(animalBoosterIcon(new Map([[variant.cnItemId, { kartId: variant.cnItemId, iconId: 3, prob: 100 }]]), variant.itemId), 3);
});
