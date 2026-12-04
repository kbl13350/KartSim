import test from 'node:test';
import assert from 'node:assert/strict';
import { fingeringDocument } from '../public/controls.js';

// The 12 logical actions of src/simulator.mjs, as a saved replay stores them (controls.definitions).
const definitions = [
  { name: '油门', steer: 0, forward: 1 }, { name: '油门 + 左', steer: -1, forward: 1 }, { name: '油门 + 右', steer: 1, forward: 1 },
  { name: '左漂移', steer: -1, forward: 1, drift: true }, { name: '右漂移', steer: 1, forward: 1, drift: true },
  { name: '氮气', steer: 0, forward: 1, boost: true }, { name: '氮气 + 左', steer: -1, forward: 1, boost: true },
  { name: '氮气 + 右', steer: 1, forward: 1, boost: true }, { name: '刹车', steer: 0, reverse: 1 },
  { name: '刹车 + 左', steer: -1, reverse: 1 }, { name: '刹车 + 右', steer: 1, reverse: 1 }, { name: '滑行', steer: 0 },
].map((a, id) => ({ id, name: a.name, forward: a.forward || 0, reverse: a.reverse || 0, steer: a.steer, drift: !!a.drift, boost: !!a.boost }));

function replay(actions, { lastMs = 64, signature = { trackId: 'village_R01', vehicleId: 373, laps: 2 } } = {}) {
  let end = 0;
  const samples = actions.map((id, index) => { const start = end; end += index === actions.length - 1 ? lastMs : 64; return [start, end, id]; });
  return { format: 'kart-ai-replay-v1', signature, result: { timeMs: end },
    controls: { format: 'kart-ai-controls-v1', source: 'simulator-decisions', complete: true, startOffset: 0.4,
      columns: ['startMs', 'endMs', 'actionId'], definitions, samples, commands: [] } };
}
const events = edges => edges.map(e => `${e.action}${e.down ? '+' : '-'}`).join(' ');

test('每次决策写成 16 ms 物理帧上的按键事件，符合指法标准', () => {
  //            油门 左漂移 右漂移 氮气 氮气 刹车+左 滑行
  const file = fingeringDocument(replay([0, 3, 4, 5, 5, 9, 11], { lastMs: 32 }), { taskId: 'task-1', replayKind: 'best' });
  assert.equal(file.format, 'kart-ai-live-trajectory-v1');
  assert.deepEqual(file.timing.tickMs, 16);
  assert.deepEqual(file.conversion.sourceConfiguration, { track: 'village_R01', kart: 373, region: '国服', speed: 7,
    resourceVersion: 'p3553', personalNitro: true, startSlot: 0 });
  assert.deepEqual(file.race.trackId, 'village_R01'); assert.equal(file.race.kart.itemId, 373); assert.equal(file.race.laps, 2);
  assert.equal(file.ticks.length, (6 * 64 + 32) / 16);
  file.ticks.forEach((tick, index) => { assert.equal(tick.tick, index); assert.equal(tick.timeMs, index * 16); assert.ok(Array.isArray(tick.edges)); });
  const at = decision => events(file.ticks[decision * 4].edges);
  assert.equal(at(0), '2+', '油门：按下前进');
  assert.equal(at(1), '0+ 4+', '左漂移：先方向后漂移');
  assert.equal(at(2), '4- 0- 1+ 4+', '按住漂移换方向：松开漂移，换方向，再按下');
  assert.equal(at(3), '1- 4- 5+ 5-', '氮气请求是同一帧内的一次按下再松开');
  assert.equal(at(4), '5+ 5-', '连续氮气请求逐次保留');
  assert.equal(at(5), '2- 3+ 0+', '刹车 + 左');
  assert.equal(at(6), '3- 0-', '滑行：全部松开');
  assert.ok(file.ticks.every((tick, index) => index % 4 === 0 || tick.edges.length === 0), '决策之间的物理帧没有事件');
  assert.match(file.race.notes.join(), /以游戏 AI 榜实跑为准/);
  assert.deepEqual(JSON.parse(JSON.stringify(file)), file);
});

test('导出的指法能被游戏的 AI 榜解析函数接受', async t => {
  // client/ is TypeScript: this runs under `npm test` (tsx is registered by src/bootstrap.mjs).
  let parser;
  try { parser = await import('../../client/src/timeattack/ai-input-file.ts'); }
  catch { return t.skip('需要 npm test 提供的 TypeScript 加载器'); }
  const file = fingeringDocument(replay([0, 3, 4, 5, 5, 9, 11, 1, 2, 6, 7, 8, 10]));
  const input = parser.parseAIInput(new TextEncoder().encode(JSON.stringify(file)));
  assert.equal(input.trackId, 'village_R01'); assert.equal(input.kartId, 373); assert.equal(input.laps, 2);
  assert.equal(input.ticks.length, file.ticks.length);
  assert.equal(input.ticks.flat().length, file.ticks.reduce((sum, tick) => sum + tick.edges.length, 0));
});

test('时间轴没有对齐物理帧、缺少比赛信息或没有完整按键的回放不导出指法', () => {
  assert.throws(() => fingeringDocument(replay([0, 1], { lastMs: 40 })), /16 毫秒/);
  assert.throws(() => fingeringDocument(replay([0], { signature: { trackId: 'village_R01', laps: 2 } })), /赛道、车型或圈数/);
  assert.throws(() => fingeringDocument(replay([0], { signature: { trackId: '../x', vehicleId: 373, laps: 2 } })), /赛道、车型或圈数/);
  const partial = replay([0, 1]); partial.controls.complete = false;
  assert.throws(() => fingeringDocument(partial), /没有完整按键/);
});
