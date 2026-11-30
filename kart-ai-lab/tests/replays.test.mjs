import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, existsSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const dir = mkdtempSync(path.join(os.tmpdir(), 'kart-replay-test-'));
process.env.KART_AI_DATA = dir;
const { DEFAULT_CONFIG, KARTSIM } = await import('../src/config.mjs');
const { KartEnvironment, guideAction } = await import('../src/simulator.mjs');
const { Policy } = await import('../src/policy.mjs');
const { importReplay, getReplay, repackReplay, decodeReplayFile, exportSimulationKsv, decodeDataset } = await import('../src/replays.mjs');
const { startReplaySession } = await import(pathToFileURL(path.join(KARTSIM, 'client/src/timeattack/replay-session.ts')).href);
const { ReplayConsole } = await import(pathToFileURL(path.join(KARTSIM, 'client/src/ui/replay-console.ts')).href);

test('实际物理轨迹封装原生 KSV，坐标/朝向/倒计时与网页版播放器一致', async t => {
  const env = await KartEnvironment.create({ ...DEFAULT_CONFIG, maxEpisodeSeconds: 10 });
  let obs = env.reset();
  while (!env.done) obs = env.step(guideAction(obs)).observation;
  const bytes = exportSimulationKsv(env.replay());
  const { recording } = decodeReplayFile(bytes), stamps = recording.records[0].stamps;
  assert.equal(recording.isOfficial, false); assert.equal(recording.bestTimeMs, 0, '未完赛不冒充最好成绩');
  assert.equal(recording.trackName, DEFAULT_CONFIG.trackId);
  assert.ok(stamps.at(-1).time * 100 >= env.elapsed + 7000);
  assert.deepEqual(stamps[0], { ...stamps[70], time: 0 }, '发车前保持原始起点');
  const dataset = decodeDataset(bytes), last = dataset.players[0].frames.at(-1), actual = env.poses.at(-1);
  for (let i = 1; i <= 3; i++) assert.ok(Math.abs(last[i] - actual[i]) < 0.11, `coordinate ${i}`);
  for (let i = 4; i <= 7; i++) assert.ok(Math.abs(last[i] - actual[i]) < 0.001, `quaternion ${i}`);
  let prepared;
  const host = { root: {}, shell: { current: 'Ready' }, getSelection: () => ({ trackId: 'ice_R01' }),
    getReadyOptions: () => ({ speed: 7 }), setSelection() {}, setReadyOptions() {}, getInterfaceAudio() {},
    getLibrary: () => ({ timeAttackGarageCatalog: async () => ({ karts: [{ itemId: 373, path: 'kart' }], characters: [{ itemId: 1, path: 'rider' }] }) }) };
  t.mock.method(ReplayConsole, 'open', async () => ({ dispose() {} }));
  await startReplaySession({ host, disposed: false,
    async startRaceFromReady(selection) { prepared = selection.story; host.shell.current = 'Race'; } },
  { ksv: bytes, riderName: 'AI 测试', kartName: '373', recordMs: 0,
    trackId: DEFAULT_CONFIG.trackId, trackPath: 'track', trackTitle: '高速', speed: 7, booster: 0, onReturn() {} });
  assert.equal(prepared.ghosts.length, 1);
  assert.equal(prepared.observe.clock.durationMs, stamps.at(-1).time * 100);
  assert.equal(prepared.ghosts[0].equipment.kart, 373);

  const meta = importReplay(bytes, 'test.ksv');
  assert.equal(meta.hasRawActions, false); assert.equal(meta.players[0].frames, undefined);
  assert.deepEqual(decodeReplayFile(repackReplay(meta.id)).recording, recording, '封装保持原始姿态与装备');
  const reference = await KartEnvironment.create({ ...DEFAULT_CONFIG, maxEpisodeSeconds: 10,
    referenceId: meta.id, referencePlayer: 0, epochs: 1 });
  assert.ok(reference.signature.referenceHash.startsWith(meta.id));
  const policy = new Policy(reference.config), before = (await policy.serialize()).weights, roll = [];
  obs = reference.reset();
  for (let i = 0; i < 64; i++) {
    const decision = policy.predict(obs), step = reference.step(decision.action);
    roll.push({ ...decision, ...step, observation: obs }); obs = step.observation;
  }
  assert.ok(reference.result().referenceSamples > 0);
  assert.ok(Number.isFinite(reference.result().referenceErrorMeters));
  const metrics = policy.update(roll, policy.predict(obs, true).value);
  assert.ok(Number.isFinite(metrics.loss)); assert.notDeepEqual((await policy.serialize()).weights, before);
  policy.dispose();
  await assert.rejects(KartEnvironment.create({ ...DEFAULT_CONFIG, trackId: 'ice_R01', referenceId: meta.id }), /赛道不一致/);
  await assert.rejects(KartEnvironment.create({ ...DEFAULT_CONFIG, referenceId: meta.id, referencePlayer: 7 }), /没有选择的车手/);
});

test('真实旧版双人录像的零时刻哨兵不会误判瞬移，封装后逐帧保持一致', async t => {
  const fixture = path.resolve(KARTSIM, '../台服资源提取与对比-2026-10-28/extracted/zeta_tw_scenario.rho/zeta_/tw/scenario/chapter1/1-11/village_R01.ksv');
  if (!existsSync(fixture)) { t.skip('可选原生资源未安装'); return; }
  const bytes = readFileSync(fixture), meta = importReplay(bytes, '原生双人场景验证.ksv');
  assert.equal(meta.headerVersion, 9); assert.equal(meta.players.length, 2);
  assert.deepEqual(decodeReplayFile(repackReplay(meta.id)).recording, decodeReplayFile(bytes).recording);
  const env = await KartEnvironment.create({ ...DEFAULT_CONFIG, referenceId: meta.id, referencePlayer: 1 });
  assert.ok(env.reference.length > 7000); assert.ok(getReplay(meta.id).players[1].frames.length > 1000);
  let obs = env.reset(); for (let i = 0; i < 100 && !env.done; i++) obs = env.step(guideAction(obs)).observation;
  assert.ok(env.result().referenceSamples > 0);
});

test('损坏、过大和虚假长度录像在导入前被拒绝', () => {
  assert.throws(() => decodeReplayFile(new Uint8Array(10)));
  assert.throws(() => decodeReplayFile(new Uint8Array(8 * 1024 * 1024 + 1)), /8 MB/);
  const declared = new Uint8Array(20); new DataView(declared.buffer).setUint32(0, 40 * 1024 * 1024, true);
  assert.throws(() => decodeReplayFile(declared), /32 MB/);
  assert.throws(() => exportSimulationKsv({ poses: null }), /重新运行评估/);
});
test.after(() => rmSync(dir, { recursive: true, force: true }));
