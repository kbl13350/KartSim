#!/usr/bin/env node
// node --import ./src/physics/node-raw-test-hook.mjs --import tsx tools/import-taiwan-vehicle-variants.mjs [--check]
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadResourceLibrary } from './economy-export/resource-library.mjs';
import { VehicleSpecCatalog } from '../src/physics/catalog.ts';
import { PART_LOCK_FIELDS } from '../src/physics/fields.ts';

const root = fileURLToPath(new URL('../../', import.meta.url));
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const dataDir = path.join(root, 'client/src/physics/data');
const pc = read(path.join(dataDir, 'pc-tw-launcher.json'));
const native = read(path.join(root, '../台服资源提取与对比-2026-10-28/tw-vehicle-catalog.json'));
const nativeById = new Map(native.primary.map(row => [row.itemId, row]));
const cn = new VehicleSpecCatalog(fs.readFileSync(path.join(dataDir, 'vehicle-physics-h10.csv'), 'utf8'),
  fs.readFileSync(path.join(dataDir, 'vehicle-physics-d10.csv'), 'utf8'),
  read(path.join(dataDir, 'vehicle-physics-overrides.json')), false);
const { library } = await loadResourceLibrary(root);
const karts = (await library.timeAttackGarageCatalog()).karts.filter(row => row.identityClass !== 'taiwan-variant');
const byId = new Map(karts.map(row => [row.itemId, row]));
const occupied = new Set(karts.map(row => row.itemId));
const bytes = Buffer.alloc(4);
const orderedFloat = value => {
  bytes.writeFloatLE(value);
  const bits = bytes.readUInt32LE();
  return bits & 0x80000000 ? 0x80000000 - (bits & 0x7fffffff) : 0x80000000 + bits;
};
const sameFloat = (a, b) => a === b || Math.abs(orderedFloat(a) - orderedFloat(b)) <= 2;
const variants = [];
for (const record of pc.records) {
  const original = byId.get(record.webId);
  if (!original || original.internalId.toLowerCase() !== record.model.toLowerCase() ||
      (original.textureKey ?? '1').toLowerCase() !== record.texture.toLowerCase())
    throw new Error(`CN identity changed for ${record.webId}`);
  const spec = cn.lookup(record.webId, 7).spec;
  const differingFields = pc.fields.filter((field, index) => {
    const lock = PART_LOCK_FIELDS.indexOf(field);
    return !sameFloat(record.values[index], lock >= 0 ? spec.partsLocks[lock] : spec[field]);
  });
  if (!differingFields.length) continue;
  const itemId = 55000 + Math.min(...record.nativeIds);
  if (itemId > 65535 || occupied.has(itemId)) throw new Error(`TW variant ID collision: ${itemId}`);
  occupied.add(itemId);
  const source = nativeById.get(record.nativeIds[0]);
  if (!source || source.internalId.toLowerCase() !== record.model.toLowerCase() ||
      source.textureKey.toLowerCase() !== record.texture.toLowerCase())
    throw new Error(`TW identity changed for ${record.webId}`);
  variants.push({ itemId, cnItemId: record.webId, title: `${original.title}(台服)`,
    internalId: original.internalId, textureKey: original.textureKey ?? '1', differingFields,
    sourceItemAttributes: source.attributes });
}
const document = { version: 1, source: pc.provenance.label, launcherSha256: pc.provenance.launcherSha256,
  idPolicy: '55000 + lowest audited TW native ID; original CN identities and existing TW import IDs remain unchanged.',
  comparison: '70 audited stock fields at standard speed; differences within 2 float32 ULPs are ignored.',
  scope: 'Local TW LAON configuration. Reuses matched CN model, paint and assembly metadata; not current official server data.',
  variants };
const target = path.join(root, 'client/src/resources/taiwan-vehicle-variants.json');
const text = JSON.stringify(document, null, 2) + '\n';
if (process.argv.includes('--check')) {
  if (fs.readFileSync(target, 'utf8') !== text) throw new Error('TW variant catalog is stale.');
} else fs.writeFileSync(target, text);
console.log(JSON.stringify({ variants: variants.length, unchanged: pc.records.length - variants.length,
  firstId: variants[0]?.itemId, lastId: variants.at(-1)?.itemId }));
