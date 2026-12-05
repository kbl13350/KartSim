import assert from 'node:assert/strict';
import { INPUT_KEYS, InputRecorder, keyMask } from '../race/race-format.mjs';
import { KEY_LANES, buildKeyTrack, changeText, comboText, firstSegmentAfter, holdAfter, holdAt } from './key-track.mjs';

const mask = (...keys) => keyMask(Object.fromEntries(keys.map(key => [key, true])));
const close = (actual, expected, message) => assert.ok(Math.abs(actual - expected) < 1e-9, message ?? `${actual} ≈ ${expected}`);

assert.deepEqual(KEY_LANES.map(lane => lane.key).sort(), [...INPUT_KEYS].sort(), 'every recorded key has a lane');
assert.equal(mask('up'), 1);
assert.equal(mask('up', 'left', 'drift'), 1 | 4 | 16);
assert.equal(keyMask({ up: true, down: false, exceed: true }), 1 | 64);
assert.equal(keyMask(undefined), 0);

{
  // The recorder only stores changes, so a held combination costs one entry.
  const recorder = new InputRecorder();
  [0, 0, 5, 5, 5, 4, 0, 0].forEach((held, tick) => recorder.hold(tick, held));
  assert.deepEqual(recorder.changes, [[2, 5], [5, 4], [6, 0]]);
}

const race = changes => ({ metadata: { tickMs: 100, ticks: 20 },
  inputs: { keys: [...INPUT_KEYS], slots: [{ repeat: 2, changes }, null] } });

{
  const track = buildKeyTrack(race([
    [0, mask('up')], [4, mask('up', 'left', 'drift')], [8, mask('up')], [8, mask('up', 'right')],
    [10, mask('up', 'right')], [12, 0], [15, mask('boost')], [20, 0],
  ]), 0);
  assert.equal(track.available, true);
  assert.equal(track.repeat, 2);
  assert.equal(track.duration, 2);
  assert.deepEqual(track.starts, [0, 4, 8, 12, 15], 'same-tick and repeated entries collapse into one hold');
  assert.equal(track.changes, 4);
  assert.deepEqual(track.lanes.up, [{ start: 0, end: 1.2 }], 'a key held across several holds is one interval');
  assert.deepEqual(track.lanes.left, [{ start: 0.4, end: 0.8 }]);
  assert.deepEqual(track.lanes.right, [{ start: 0.8, end: 1.2 }]);
  assert.deepEqual(track.lanes.boost, [{ start: 1.5, end: 2 }], 'the last hold runs to the end of the recording');
  assert.deepEqual(track.lanes.down, []);
  assert.equal(track.stats.up.presses, 1);
  close(track.stats.up.seconds, 1.2);
  assert.equal(track.stats.exceed.presses, 0);

  assert.deepEqual(holdAt(track, -1), { mask: 0, index: -1, start: 0, end: 0 }, 'nothing is held during the countdown');
  assert.equal(holdAt(track, 0).mask, mask('up'));
  assert.equal(holdAt(track, 0.39).mask, mask('up'));
  assert.equal(holdAt(track, 0.4).mask, mask('up', 'left', 'drift'), 'a hold starts exactly on its tick');
  assert.deepEqual(holdAt(track, 0.95), { mask: mask('up', 'right'), index: 2, start: 0.8, end: 1.2 });
  assert.equal(holdAt(track, 1.3).mask, 0);
  assert.equal(holdAt(track, 1.99).mask, mask('boost'));
  assert.equal(holdAt(track, 2).mask, 0, 'the race is over at the end of the recording');
  assert.equal(holdAt(track, 9).index, 4);

  assert.deepEqual(holdAfter(track, -1), { mask: mask('up'), index: 0, start: 0 });
  assert.deepEqual(holdAfter(track, 2), { mask: 0, index: 3, start: 1.2 });
  assert.equal(holdAfter(track, 4), undefined);

  assert.equal(firstSegmentAfter(track.lanes.up, 0.5), 0);
  assert.equal(firstSegmentAfter(track.lanes.up, 1.2), 1, 'an interval that just ended is skipped');
  assert.equal(firstSegmentAfter([], 0), 0);
}

{
  // 16 ms ticks: floating-point seconds must not slip a hold to the neighbouring tick.
  const real = { metadata: { tickMs: 16, ticks: 1000 },
    inputs: { keys: [...INPUT_KEYS], slots: [{ changes: [[1, 1], [125, 5], [375, 1]] }] } };
  const track = buildKeyTrack(real, 0);
  assert.equal(holdAt(track, 0.016).mask, 1);
  assert.equal(holdAt(track, 0.015).mask, 0);
  assert.equal(holdAt(track, 2).mask, 5);
  assert.equal(holdAt(track, 1.999).mask, 1);
  assert.equal(holdAt(track, 6).mask, 1);
  assert.equal(track.repeat, undefined);
}

{
  // Recordings without input (KSV imports, older replays) and unrecorded racers are reported, not guessed.
  for (const track of [buildKeyTrack(race([[0, 1]]), 1), buildKeyTrack({ metadata: { tickMs: 16, ticks: 50 } }, 0)]) {
    assert.equal(track.available, false);
    assert.equal(holdAt(track, 0.2).mask, 0);
    assert.equal(holdAfter(track, -1), undefined);
    assert.deepEqual(track.lanes.up, []);
  }
}

assert.equal(comboText(mask('up', 'left', 'drift')), '前进 + 左转 + 漂移');
assert.equal(comboText(mask('down', 'boost', 'exceed')), '刹车 + 加速器 + 超越');
assert.equal(comboText(0), '不按键');
assert.equal(changeText(mask('up', 'left'), mask('up', 'right', 'drift')), '按 → Shift · 松 ←');
assert.equal(changeText(mask('up'), 0), '松 ↑');
assert.equal(changeText(0, mask('boost')), '按 Ctrl');
assert.equal(changeText(5, 5), '按键不变');
console.log('PASS key track');
