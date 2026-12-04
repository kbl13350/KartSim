#!/usr/bin/env node
// Read-only import of the audited local PC launcher table. Run with the raw
// import hook and tsx, like the other physics exporters. --check writes nothing.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {loadResourceLibrary} from './economy-export/resource-library.mjs';
import {VehicleSpecCatalog} from '../src/physics/catalog.ts';
import {KART_FIELDS, PART_LOCK_FIELDS} from '../src/physics/fields.ts';

const project = fileURLToPath(new URL('../../', import.meta.url));
const workspace = path.dirname(project);
const audit = path.join(workspace, 'PC物理参数核查-2026-12-04');
const readJson = file => JSON.parse(fs.readFileSync(file, 'utf8'));
const native = readJson(path.join(audit, 'evidence/launcher-vehicle-table.json'));
const speeds = readJson(path.join(audit, 'evidence/launcher-speed-profiles.json'));
const catalog = readJson(path.join(workspace, '台服资源提取与对比-2026-10-28/tw-vehicle-catalog.json'));
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const launcher = fs.readFileSync(path.join(workspace, 'KartRider_TW/Launcher.exe'));
const expectedHash = 'ef8b15bf5f8be2fc0c83fdd8e4a94479972d974a322ca6648c80fbbb582c36fd';
if (sha(launcher) !== expectedHash || native.sha256 !== expectedHash || speeds.launcherSha256 !== expectedHash)
  throw new Error('PC launcher differs from the audited source; extract and review it first.');
if (native.kartCount !== 1502 || native.karts.some(k => Object.keys(k.fields).length !== 70))
  throw new Error('Incomplete native extraction.');

const rename = {
  ForwardAccelForce: 'forwardAccel', BackwardAccelForce: 'backwardAccel',
  GripBrakeForce: 'gripBrake', SlipBrakeForce: 'slipBrake', MaxSteerAngle: 'maxSteerDeg',
  DriftTriggerFactor: 'driftTrigFactor', DriftTriggerTime: 'driftTrigTime',
  StartForwardAccelForceItem: 'startForwardAccelItem', StartForwardAccelForceSpeed: 'startForwardAccelSpeed',
  BikeRearWheel: 'effectSetupSelectorByte',
};
const nameOf = key => rename[key] ?? key[0].toLowerCase() + key.slice(1);
const nativeColumns = Object.keys(native.karts[0].fields);
const fields = nativeColumns.map(nameOf);
if (fields.some(f => !KART_FIELDS.includes(f)) || new Set(fields).size !== 70)
  throw new Error('Unknown or duplicate PC field mapping.');
const dataDir = path.join(project, 'client/src/physics/data');
const legacy = new VehicleSpecCatalog(fs.readFileSync(path.join(dataDir, 'vehicle-physics-h10.csv'), 'utf8'),
  fs.readFileSync(path.join(dataDir, 'vehicle-physics-d10.csv'), 'utf8'),
  readJson(path.join(dataDir, 'vehicle-physics-overrides.json')));
const {library, manifest} = await loadResourceLibrary(project);
const web = (await library.timeAttackGarageCatalog()).karts.filter(k => k.identityClass !== 'taiwan-variant');
const nativeById = new Map(native.karts.map(k => [k.itemId, k]));
const secondary = new Map(catalog.secondary.map(k => [k.itemId, k]));
const identity = k => `${k.internalId.toLowerCase()}:${String(k.textureKey).toLowerCase()}`;
const groups = new Map(), skipped = [];
for (const kart of catalog.primary) {
  const record = nativeById.get(kart.itemId);
  if (!record) { skipped.push({nativeId: kart.itemId, reason: 'no-native-spec'}); continue; }
  const other = secondary.get(kart.itemId);
  if (other && identity(other) !== identity(kart)) {
    skipped.push({nativeId: kart.itemId, reason: 'pc-catalog-identity-conflict'}); continue;
  }
  const candidates = web.filter(k => identity(k) === identity(kart));
  if (candidates.length !== 1 || !candidates[0].itemId) {
    skipped.push({nativeId: kart.itemId, reason: 'no-unique-web-identity', webIds: candidates.map(k => k.itemId)}); continue;
  }
  const target = candidates[0];
  try { legacy.lookup(target.itemId, 7); }
  catch { skipped.push({nativeId: kart.itemId, webId: target.itemId, reason: 'incomplete-web-spec'}); continue; }
  const row = {webId: target.itemId, nativeIds: [kart.itemId], model: kart.internalId,
    texture: String(kart.textureKey), values: nativeColumns.map(f => record.fields[f])};
  if (row.values.some(v => !Number.isFinite(v))) throw new Error(`Nonfinite PC row ${kart.itemId}`);
  groups.set(target.itemId, [...(groups.get(target.itemId) ?? []), row]);
}
const records = [], conflicts = [];
for (const [webId, rows] of groups) {
  if (!rows.every(row => row.values.every((v, i) => v === rows[0].values[i]))) {
    conflicts.push({webId, model: rows[0].model, nativeIds: rows.flatMap(r => r.nativeIds), reason: 'same-model-conflicting-native-specs'});
    continue;
  }
  records.push({...rows[0], nativeIds: rows.flatMap(r => r.nativeIds)});
}
records.sort((a, b) => a.webId - b.webId);
let changed = 0;
for (const record of records) {
  const old = legacy.lookup(record.webId, 7).spec;
  if (fields.some((f, i) => record.values[i] !== (PART_LOCK_FIELDS.includes(f) ? old.partsLocks[PART_LOCK_FIELDS.indexOf(f)] : old[f]))) changed++;
}
const speedProfiles = Object.fromEntries(Object.entries(speeds.profiles).map(([speed, values]) => [speed, {
  additions: Object.fromEntries(Object.entries(values).filter(([k]) => !k.startsWith('AddSpec_')).map(([k, v]) => [nameOf(k), v])),
  partOffsets: Object.fromEntries(Object.entries(values).filter(([k]) => k.startsWith('AddSpec_')).map(([k, v]) => [nameOf(k.slice(8)), v])),
}]));
const header = {
  schemaVersion: 1,
  provenance: {label: 'local-pc-tw-launcher', date: '2026-12-04', launcherSha256: expectedHash,
    clientFileVersion: '1.3570.0.0', nativeRecords: 1502,
    scope: 'Local LAON base specs, not current official server data. Gravity, suspension and collision kernels separately verified against KartRider.exe 1.3570.0.0.',
    identity: 'Unique model+paint; identical native aliases coalesced, conflicting aliases excluded.',
    webResourceRevision: manifest.revision},
  stats: {restoredVehicles: records.length, changedStandardVehiclesIncludingRounding: changed, skippedNativeIdentities: skipped.length, conflictingWebIdentities: conflicts.length},
  fields, speedProfiles,
  special: {infiniteGauge: speeds.special.S4_DriftMaxGauge, infiniteBoosterTime: speeds.special.S6_BoosterTime},
  conflicts,
};
// One compact row per car keeps numeric changes visible in a diff.
const content = JSON.stringify(header, null, 2).slice(0, -2) + ',\n  "records": [\n' +
  records.map(row => '    ' + JSON.stringify(row)).join(',\n') + '\n  ]\n}\n';
const target = path.join(dataDir, 'pc-tw-launcher.json');
JSON.parse(content);
if (process.argv.includes('--check')) {
  if (fs.readFileSync(target, 'utf8') !== content) throw new Error('PC vehicle data is stale.');
} else fs.writeFileSync(target, content);
if (!process.argv.includes('--check'))
  fs.writeFileSync(path.join(audit, 'evidence/pc-import-coverage.json'), JSON.stringify({stats: header.stats, conflicts, skipped}, null, 2) + '\n');
console.log(JSON.stringify({...header.stats, bytes: content.length, conflicts}));
