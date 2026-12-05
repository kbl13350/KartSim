import test from 'node:test';
import assert from 'node:assert/strict';
import { processSections } from './section-work.mjs';

test('slow solvers and a suspended page still process every section', async () => {
  let time = 0, yields = 0;
  const visited = [], progress = [], sections = Array.from({ length: 45 }, (_, i) => i);
  await processSections(sections, section => { visited.push(section); time += 6000; }, {
    now: () => time, onProgress: (done, total) => progress.push([done, total]),
    yieldControl: async () => { yields++; time += 60000; },
  });
  assert.deepEqual(visited, sections);
  assert.equal(yields, sections.length);
  assert.deepEqual(progress.at(-1), [45, 45]);
});

test('cheap sections yield at a bounded batch size', async () => {
  const seen = [], yielded = [];
  await processSections([0, 1, 2, 3, 4, 5], value => seen.push(value), {
    now: () => 0, maxBatch: 2, yieldControl: async () => { yielded.push(seen.length); },
  });
  assert.deepEqual(yielded, [2, 4, 6]);
});

test('cancellation after yielding stops before the next section', async () => {
  let cancelled = false;
  const seen = [];
  await assert.rejects(processSections([0, 1, 2], value => seen.push(value), {
    maxBatch: 1, assertActive: () => { if (cancelled) throw new Error('cancelled'); },
    yieldControl: async () => { cancelled = true; },
  }), /cancelled/);
  assert.deepEqual(seen, [0]);
});

test('solver failures propagate without processing further sections', async () => {
  const seen = [];
  await assert.rejects(processSections([0, 1, 2], value => {
    seen.push(value); if (value === 1) throw new Error('solver failed');
  }), /solver failed/);
  assert.deepEqual(seen, [0, 1]);
});
