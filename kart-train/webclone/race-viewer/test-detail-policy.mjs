import assert from 'node:assert/strict';
import { FULL_DETAIL_KARTS, GAME_RENDER_PIXELS, kartDetail, renderPixelRatio } from './detail-policy.mjs';

// Up to the game's grid of eight, no kart is thinned out, whether watched, far away or outside the view.
assert.equal(FULL_DETAIL_KARTS, 8);
const far = { watched: false, visible: false, distance: 900, frame: 3, slot: 5 };
for (let racers = 1; racers <= 8; racers++)
  assert.equal(kartDetail(racers, far), undefined, `${racers} racers: every kart in full`);
// A larger merged field keeps the game's own multiplayer savings.
assert.equal(kartDetail(9, far), far);
assert.equal(kartDetail(40, far), far);

// As sharp as the game: the display's own ratio while the picture fits the game's pixel budget.
assert.equal(renderPixelRatio(2, 800, 600), 2, 'a panel-sized replay on a high-density display');
assert.equal(renderPixelRatio(1, 800, 600), 1, 'an ordinary display stays at 1');
assert.equal(renderPixelRatio(3, 640, 360), 3);
assert.ok(800 * 600 * 2 * 2 <= GAME_RENDER_PIXELS);
// A large window: the game would scale down to its budget; the viewer keeps the 1.5 it always had.
assert.equal(renderPixelRatio(2, 1728, 1117), 1.5);
assert.equal(renderPixelRatio(1.25, 1728, 1117), 1.25, 'never above the display');
// In between it follows the game's budget exactly.
const between = renderPixelRatio(2, 1100, 700);
assert.ok(between > 1.5 && between < 2 && Math.abs(1100 * 700 * between * between - GAME_RENDER_PIXELS) < 1);
assert.equal(renderPixelRatio(undefined, 0, 0), 1, 'a viewport not laid out yet');
console.log('PASS up to eight karts are all drawn in full, and the viewer is as sharp as the game');
