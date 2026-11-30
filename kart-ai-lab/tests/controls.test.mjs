import test from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_CONFIG } from '../src/config.mjs';
import { KartEnvironment } from '../src/simulator.mjs';
import { createRecordedEnvironment } from '../src/recording.mjs';
import { actionIndexAt, actionKeys, controlDocument, controlsCsv } from '../public/controls.js';

test('记录每次实际决策与驾驶指令，不改变物理、观测或模型兼容性', async () => {
  const plain = await KartEnvironment.create(DEFAULT_CONFIG);
  const recorded = await createRecordedEnvironment(DEFAULT_CONFIG);
  assert.deepEqual(recorded.signature, plain.signature);
  assert.deepEqual(recorded.reset(0.3), plain.reset(0.3));
  const sequence = [0, 1, 2, 3, 4, 5, 5, 8, 11, 9, 10, 6, 7];
  for (const id of sequence) assert.deepEqual(recorded.step(id), plain.step(id));
  const replay = recorded.replay(), document = controlDocument(replay);
  assert.deepEqual(replay.frames, plain.frames); assert.deepEqual(replay.poses, plain.poses);
  assert.deepEqual(document.operations.map(o => o.actionId), sequence);
  assert.equal(document.startOffset, 0.3);
  assert.equal(document.durationMs, sequence.length * 64);
  assert.ok(document.operations.length > replay.frames.length, '两次轨迹采样间的决策不能丢失');
  assert.deepEqual(document.operations[3].keys, ['ArrowUp', 'ArrowLeft', 'ShiftLeft']);
  assert.deepEqual(document.operations[8].keys, []);
  assert.equal(document.operations[5].commands.at(-1).kind, 'use-item-or-booster');
  assert.equal(document.operations[6].commands.at(-1).kind, 'use-item-or-booster', '连续氮气尝试要逐次保留');
  assert.ok(replay.controls.commands.some(c => c.kind === 'drift-stop'));
  assert.deepEqual(JSON.parse(JSON.stringify(document)).operations, document.operations);
  assert.match(controlsCsv(document), /startMs,endMs,durationMs/);
  assert.equal(controlsCsv(document).split('\r\n').length, sequence.length + 2);
  assert.match(controlsCsv(document), /ArrowUp\+ArrowLeft\+ShiftLeft/);
  recorded.reset(); assert.equal(recorded.replay().controls.samples.length, 0);
  assert.equal(replay.controls.samples.length, sequence.length, '已保存的回放快照不能被 reset 清空');
});

test('按键时间轴遵守半开区间；结束松开，64ms 间的切换可以定位', () => {
  const samples = [[0, 64, 1], [64, 128, 2], [128, 144, 3]];
  assert.equal(actionIndexAt(samples, -1), -1);
  assert.equal(actionIndexAt(samples, 0), 0);
  assert.equal(actionIndexAt(samples, 63.9), 0);
  assert.equal(actionIndexAt(samples, 64), 1);
  assert.equal(actionIndexAt(samples, 128), 2);
  assert.equal(actionIndexAt(samples, 144), -1);
  assert.equal(actionIndexAt([], 0), -1);
  assert.deepEqual(actionKeys(null), []);
});

test('没有完整输入的旧录像、实时片段及损坏时间轴不能伪造按键导出', async () => {
  const env = await createRecordedEnvironment(DEFAULT_CONFIG); env.step(0); env.step(2);
  const replay = env.replay();
  assert.throws(() => controlDocument({ ...replay, controls: undefined }), /没有完整按键/);
  assert.throws(() => controlDocument(env.replay(false)), /没有完整按键/);
  replay.controls.samples[1] = [65, 128, 2];
  assert.throws(() => controlDocument(replay), /时间轴不完整/);
  replay.controls.samples[1] = [64, 128, 2]; replay.result.timeMs = 144;
  assert.throws(() => controlDocument(replay), /时长不一致/);
});
