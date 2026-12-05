import test from 'node:test';
import assert from 'node:assert/strict';
import { trackCategory, trackDisplayName, filterPickerTracks, pickerPageMetrics } from './section-picker.mjs';

test('reuse panel theme names, Chinese search and reverse labels without changing model identity', () => {
  const tracks = [
    { id: 'beach_R04', title: '滨海 风景', gameType: 'speed', path: 'native/beach/track.1s' },
    { id: 'beach_R04_rvs', title: '滨海 风景 反向', gameType: 'speed', reverse: true },
    { id: 'ice_I01', title: '冰河 地图', gameType: 'item' },
    { id: 'tw_facelift_village_R01', title: '城镇', gameType: 'speed' },
  ];
  assert.equal(trackCategory(tracks[0]), '滨海大道');
  assert.equal(trackCategory(tracks[3]), '城镇');
  assert.equal(trackDisplayName(tracks[1]), '[反]滨海 风景');
  assert.equal(trackDisplayName({ id: 'xyy_i01', title: 'xyy_i01' }), '喜羊羊 青青草原');
  assert.equal(trackDisplayName({ ...tracks[1], title: '[反]滨海 风景' }), '[反]滨海 风景');
  assert.deepEqual(filterPickerTracks(tracks, { query: ' BEACH_r04 ' }), tracks.slice(0, 2));
  assert.deepEqual(filterPickerTracks(tracks, { query: '冰河', speed: false }), [tracks[2]]);
  assert.deepEqual(filterPickerTracks(tracks, { category: '滨海大道', item: false }), tracks.slice(0, 2));
  assert.deepEqual(filterPickerTracks(tracks, { item: false, speed: false }), []);
  assert.equal(tracks[0].path, 'native/beach/track.1s');
});

test('page layout stays bounded for desktop, mobile, empty results and resize', () => {
  const wide = pickerPageMetrics({ width: 1440, height: 620, count: 921, page: 0 });
  assert.equal(wide.perPage, 12);
  assert.equal(wide.pages, 77);
  const mobile = pickerPageMetrics({ width: 390, height: 420, count: 100, page: 99 });
  assert.equal(mobile.perPage, 4);
  assert.equal(mobile.page, 24);
  const empty = pickerPageMetrics({ width: 1100, height: 500, count: 0, page: 30 });
  assert.equal(empty.page, 0); assert.equal(empty.pages, 1);
  const short = pickerPageMetrics({ width: 1100, height: 110, count: 10 });
  assert.ok(short.imageHeight + 43 + 24 <= short.pageHeight);
});
