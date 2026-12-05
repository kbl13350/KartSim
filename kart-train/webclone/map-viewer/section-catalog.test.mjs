import test from 'node:test';
import assert from 'node:assert/strict';
import { createViewerCatalog, resolveViewerTrack } from './section-catalog.mjs';

test('use exact native model paths for aliases and reverse maps without a whitelist', () => {
  const choices = [
    { id: 'unknown_R900', path: 'regional/folder/track.1s', title: '本地地图' },
    { id: 'unknown_R900_rvs', path: 'regional/folder/track_rvs.1s', reverse: true },
    { id: 'alias_R01', path: 'regional/folder/track.1s' },
  ];
  const catalog = createViewerCatalog(choices, () => true);
  assert.equal(catalog.tracks.length, 3);
  assert.equal(resolveViewerTrack(catalog, 'UNKNOWN_R900').path, 'regional/folder/track.1s');
  assert.equal(resolveViewerTrack(catalog, 'unknown_R900_rvs').path, 'regional/folder/track_rvs.1s');
  assert.deepEqual(catalog.issues, []);
  assert.throws(() => resolveViewerTrack(catalog, 'missing_R01'), /CATALOG_TRACK_NOT_FOUND/);
});

test('skip ambiguous IDs and missing assets, rather than selecting an arbitrary model', () => {
  const catalog = createViewerCatalog([
    { id: 'conflict_R01', path: 'a/track.1s' }, { id: 'CONFLICT_R01', path: 'b/track.1s' },
    { id: 'lost_R01', path: 'missing/track.1s' }, { id: '../bad', path: 'a/track.1s' },
    { id: 'safe_R01', path: 'safe/track.1s' }, { id: 'safe_R01', path: 'safe/track.1s' },
  ], path => !path.startsWith('missing/'));
  assert.deepEqual(catalog.tracks.map(t => t.id), ['safe_R01']);
  assert.ok(catalog.issues.some(i => i.code === 'CATALOG_ID_CONFLICT'));
  assert.ok(catalog.issues.some(i => i.code === 'CATALOG_ASSET_INVALID'));
});
