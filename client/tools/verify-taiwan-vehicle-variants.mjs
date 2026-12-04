#!/usr/bin/env node
// Verify real mounted resources and both server exports, without a browser or recovered/.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { loadResourceLibrary } from './economy-export/resource-library.mjs';
import { taiwanVehicleVariants } from '../src/resources/taiwan-vehicle-variants.ts';
import { timeAttackKartItem } from '../src/resources/timeattack-items.ts';
import { loadItemPassiveTable } from '../src/item/item-passives.ts';
import { bundledVehicleSpecCatalog } from '../src/physics/bundled.ts';
import { hasPcVehicleParameters } from '../src/physics/pc-vehicle-parameters.ts';

const root = fileURLToPath(new URL('../../', import.meta.url));
const { library } = await loadResourceLibrary(root);
const garage = await library.timeAttackGarageCatalog();
const byId = new Map(garage.karts.filter(row => row.itemId).map(row => [row.itemId, row]));
const shop = JSON.parse(fs.readFileSync(new URL('../../server-go/internal/data/economy/catalog.json', import.meta.url)));
const server = new Map(shop.items.filter(row => row.category === 3).map(row => [row.itemId, row]));
const directory = JSON.parse(fs.readFileSync(new URL('../../server-go/internal/data/economy/vehicle-directory.json', import.meta.url)));
const details = JSON.parse(fs.readFileSync(new URL('../../server-go/internal/data/economy/vehicle-details.json', import.meta.url)));
const itemMode = JSON.parse(fs.readFileSync(new URL('../../server-go/internal/game/itemmode/itemmode.json', import.meta.url)));
const passives = await loadItemPassiveTable(library);
assert.equal(garage.karts.length, 2416);
assert.equal(directory.vehicles.length, garage.karts.length);
assert.equal(details.vehicles.length, garage.karts.length);
assert.equal(server.size, garage.karts.filter(row => row.itemId).length);
const physics = bundledVehicleSpecCatalog();
for (const variant of taiwanVehicleVariants) {
  const cn = byId.get(variant.cnItemId), tw = byId.get(variant.itemId);
  assert.ok(cn && tw, `${variant.itemId} mounted`);
  assert.equal(tw.path, cn.path);
  assert.equal(tw.textureKey, cn.textureKey);
  assert.equal(tw.title, `${cn.title}(台服)`);
  assert.equal(server.get(tw.itemId)?.name, tw.title);
  const identity = await timeAttackKartItem(library, tw.itemId, tw.path);
  assert.equal(identity.itemId, tw.itemId);
  assert.equal(identity.internalId, cn.internalId);
  assert.equal(hasPcVehicleParameters(physics.lookup(cn.itemId, 7).spec), false);
  assert.equal(hasPcVehicleParameters(physics.lookup(tw.itemId, 7).spec), true);
  const clientPassives = Object.fromEntries(Object.entries(passives.attributes('kart', tw.itemId) ?? {})
    .map(([name, raw]) => [name, Math.max(0, Number(raw.split(',')[0]))]));
  for (const [name, chance] of Object.entries(itemMode.passives.kart[String(tw.itemId)] ?? {}))
    assert.equal(clientPassives[name], chance, `${tw.itemId} passive ${name}`);
  for (const [name, chance] of Object.entries(clientPassives))
    if (name !== 'trans' && chance > 0)
      assert.equal(itemMode.passives.kart[String(tw.itemId)]?.[name], chance, `${tw.itemId} server passive ${name}`);
  const slots = physics.lookup(tw.itemId, 7).spec.itemSlotCapacity;
  assert.equal(itemMode.threeSlotKarts.includes(tw.itemId), slots === 3, `${tw.itemId} item slots`);
}
const titles = await library.vehicleTitles();
assert.equal(titles.get('mantis2').title, '影刺 HT+');
assert.equal(await library.vehicleItemId(byId.get(433).path), 433);
console.log(JSON.stringify({ variants: taiwanVehicleVariants.length, garageVehicles: garage.karts.length,
  verified: ['mounted-model-and-paint', 'race-equipment-identity', 'CN-defaults', 'TW-physics',
    'shop', 'admin-directory', 'admin-details', 'item-passives', 'item-slots', 'CN-model-default'] }));
