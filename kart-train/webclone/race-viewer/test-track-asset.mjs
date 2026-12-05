import assert from 'node:assert/strict';
import { conventionalTrackAsset, replayTrackBase, resolveTrackAsset } from './track-asset.mjs';

assert.equal(replayTrackBase('desert_R01_rvs-vw-shortcut'), 'desert_R01_rvs');
assert.deepEqual(conventionalTrackAsset('desert_R01'), {
  trackId: 'desert_R01', reverse: false, path: 'track_/desert_R01/track.1s',
});
assert.deepEqual(conventionalTrackAsset('desert_R01_rvs'), {
  trackId: 'desert_R01_rvs', reverse: true, path: 'track_/desert_R01/track_rvs.1s',
});
assert.deepEqual(conventionalTrackAsset('desert_R01_rvs-vw-test'), {
  trackId: 'desert_R01_rvs', reverse: true, path: 'track_/desert_R01/track_rvs.1s',
});

const catalog = {
  async timeAttackTrackCatalog() {
    return [
      { id: 'desert_R01_rvs', reverse: true, path: 'track_/tw_desert_R01/track_rvs.1s' },
      { id: 'village_R01', reverse: false, path: 'track_/village_R01/track.1s' },
    ];
  },
};
assert.deepEqual(await resolveTrackAsset(catalog, 'desert_R01_rvs-vw-test'), {
  trackId: 'desert_R01_rvs', reverse: true, path: 'track_/tw_desert_R01/track_rvs.1s',
});
assert.deepEqual(await resolveTrackAsset({
  async timeAttackTrackCatalog() { throw new Error('catalog unavailable'); },
}, 'desert_R01_rvs'), {
  trackId: 'desert_R01_rvs', reverse: true, path: 'track_/desert_R01/track_rvs.1s',
});

console.log('PASS replay track asset: reverse folders, virtual maps, catalog overrides and fallback');
