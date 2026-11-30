import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtempSync, rmSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const dir = mkdtempSync(path.join(tmpdir(), 'kart-ai-test-'));
process.env.KART_AI_DATA = dir;
process.env.AI_API_KEY = ''; process.env.AI_BASE_URL = ''; process.env.AI_MODEL = '';
const { createLabServer } = await import('../src/server.mjs');
const { DEFAULT_CONFIG } = await import('../src/config.mjs');

test('本地 HTTP 服务、密钥、模型调用与训练生命周期端到端验证', { timeout: Number(process.env.KART_AI_TEST_TIMEOUT_MS || 30000) * 4 }, async t => {
  let app = await createLabServer();
  await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${app.server.address().port}`;
  const request = async (url, data, headers = {}) => {
    const response = await fetch(base + url, data === undefined ? { headers } : { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Kart-AI': '1', ...headers }, body: JSON.stringify(data) });
    return { status: response.status, data: await response.json() };
  };
  async function waitTask(id, predicate) {
    const deadline = Date.now() + Number(process.env.KART_AI_TEST_TIMEOUT_MS || 30000);
    while (Date.now() < deadline) {
      const { data } = await request(`/api/tasks/${id}`);
      if (data.status === 'failed') throw new Error(data.message);
      if (predicate(data)) return data;
      await delay(80);
    }
    throw new Error('等待训练任务超时');
  }
  let observed = null;
  const mock = http.createServer(async (req, res) => {
    let raw = ''; for await (const chunk of req) raw += chunk;
    observed = { path: req.url, auth: req.headers.authorization, body: JSON.parse(raw) };
    res.setHeader('Content-Type', 'application/json');
    if (observed.body.model === 'invalid-key') { res.writeHead(401); res.end(JSON.stringify({ error: req.headers.authorization })); }
    else res.end(JSON.stringify({ choices: [{ message: { content: '连接成功。建议先检查完成率。' } }], usage: { total_tokens: 12 } }));
  });
  await new Promise(resolve => mock.listen(0, '127.0.0.1', resolve));
  t.after(async () => { await app.shutdown(); await new Promise(resolve => mock.close(resolve)); rmSync(dir, { recursive: true, force: true }); });
  await t.test('密钥不回传、配置权限和跨站防护', async () => {
    const key = 'test-key-never-return-to-browser';
    const settings = await request('/api/settings', { baseUrl: `http://127.0.0.1:${mock.address().port}/v1`, model: 'test-model', apiKey: key });
    assert.equal(settings.status, 200); assert.equal(settings.data.hasKey, true);
    assert.ok(!JSON.stringify(settings.data).includes(key));
    const state = await request('/api/state'); assert.ok(!JSON.stringify(state.data).includes(key));
    assert.equal(statSync(path.join(dir, 'settings.json')).mode & 0o777, 0o600);
    assert.equal((await request('/api/settings', {}, { Origin: 'https://evil.example' })).status, 403);
    const hostStatus = await new Promise((resolve, reject) => {
      http.get(base + '/api/state', { headers: { Host: 'evil.example' } }, res => { res.resume(); resolve(res.statusCode); }).on('error', reject);
    });
    assert.equal(hostStatus, 403);
    assert.equal((await request('/api/settings', {}, { 'X-Kart-AI': '' })).status, 403);
    assert.equal((await request('/.env')).status, 404);
    assert.equal((await request('/api/settings', { baseUrl: 'http://example.com', apiKey: 'x' })).status, 400);
  });
  await t.test('兼容模型接口、错误脱敏和清除密钥', async () => {
    const result = await request('/api/settings/test', {});
    assert.equal(result.status, 200); assert.match(result.data.content, /连接成功/);
    assert.equal(observed.path, '/v1/chat/completions'); assert.equal(observed.auth, 'Bearer test-key-never-return-to-browser');
    await request('/api/settings', { model: 'invalid-key' });
    const error = await request('/api/settings/test', {});
    assert.match(error.data.error, /401/); assert.ok(!JSON.stringify(error).includes('test-key'));
    await request('/api/settings', { model: 'test-model' });
  });
  let paused, completed;
  const config = { ...DEFAULT_CONFIG, totalSteps: 100000, rolloutSteps: 64, epochs: 1,
    evaluationEvery: 50, evaluationEpisodes: 1, maxEpisodeSeconds: 10 };
  await t.test('创建、暂停、恢复、停止时保存真实检查点', async () => {
    const { data: created, status } = await request('/api/tasks', { name: 'lifecycle', config }); assert.equal(status, 201);
    await waitTask(created.id, task => task.steps >= 64);
    assert.equal((await request(`/api/tasks/${created.id}/control`, { action: 'pause' })).status, 200);
    paused = await waitTask(created.id, task => task.status === 'paused');
    const checkpoint = JSON.parse(readFileSync(path.join(dir, 'tasks', created.id, 'latest.json')));
    assert.equal(checkpoint.progress.steps, paused.steps); assert.ok(checkpoint.policy.weights.length === 8);
    const steps = paused.steps;
    assert.equal((await request(`/api/tasks/${created.id}/control`, { action: 'resume' })).status, 200,
      'paused must be immediately resumable, with the old worker already released');
    await waitTask(created.id, task => task.steps > steps);
    assert.equal((await request(`/api/tasks/${created.id}/control`, { action: 'stop' })).status, 200);
    paused = await waitTask(created.id, task => task.status === 'stopped');
    assert.ok(paused.steps > steps); assert.equal(paused.hasModel, true);
  });
  await t.test('继承模型、完整预算、失败评估与回放导出', async () => {
    const { data: created } = await request('/api/tasks', { name: 'child', parentId: paused.id,
      config: { ...config, totalSteps: 128, evaluationEvery: 1 } });
    completed = await waitTask(created.id, task => task.status === 'completed');
    assert.equal(completed.steps, 128); assert.equal(completed.evaluation.count, 1);
    assert.equal(completed.evaluation.completionRate, 0); assert.equal(completed.bestMs, null); assert.equal(completed.hasBest, false);
    assert.equal((await request(`/api/tasks/${created.id}/model?kind=best`)).status, 404);
    const model = await request(`/api/tasks/${created.id}/model`); assert.equal(model.data.format, 'kart-ai-checkpoint-v1');
    const replay = await request(`/api/tasks/${created.id}/replay`); assert.equal(replay.data.format, 'kart-ai-replay-v1');
    assert.ok(replay.data.frames.length > 10); assert.equal(replay.data.result.completed, false);
    assert.match(replay.data.artifactId, /^[a-f0-9]{64}$/);
    assert.equal((await fetch(`${base}/api/tasks/${created.id}/ksv?version=stale`)).status, 409);
    assert.equal((await fetch(`${base}/api/tasks/${created.id}/ksv?version=${replay.data.artifactId}`)).status, 200);
    const actions = await request(`/api/tasks/${created.id}/actions`);
    assert.equal(actions.status, 200); assert.equal(actions.data.format, 'kart-ai-actions-v1');
    assert.equal(actions.data.operations.length, replay.data.result.steps);
    assert.equal(actions.data.durationMs, replay.data.result.timeMs);
    const csv = await fetch(`${base}/api/tasks/${created.id}/actions?format=csv`);
    assert.equal(csv.status, 200); assert.match(csv.headers.get('content-type'), /text\/csv/);
    assert.match(csv.headers.get('content-disposition'), /-actions.csv/);
    assert.equal((await csv.text()).split('\r\n').length, actions.data.operations.length + 2);
    assert.equal((await request(`/api/tasks/${created.id}/actions?kind=best`)).status, 404);
    const exported = await fetch(`${base}/api/tasks/${created.id}/ksv`);
    assert.equal(exported.status, 200); assert.match(exported.headers.get('content-disposition'), /\.ksv/);
    const bytes = new Uint8Array(await exported.arrayBuffer());
    const upload = await fetch(`${base}/api/replays/import?name=AI-test.ksv`, { method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream', 'X-Kart-AI': '1' }, body: bytes });
    assert.equal(upload.status, 201); const metadata = await upload.json();
    assert.equal(metadata.players.length, 1); assert.equal(metadata.hasRawActions, false);
    assert.equal((await request('/api/state')).data.replays[0].id, metadata.id);
    const original = new Uint8Array(await (await fetch(`${base}/api/replays/${metadata.id}/original`)).arrayBuffer());
    assert.deepEqual(original, bytes);
    const dataset = await request(`/api/replays/${metadata.id}/dataset`);
    assert.ok(dataset.data.players[0].frames.length > 10);
    const repacked = await fetch(`${base}/api/replays/${metadata.id}/repack`); assert.equal(repacked.status, 200);
    const learning = await request('/api/tasks', { config: { ...config, totalSteps: 64,
      referenceId: metadata.id, referencePlayer: 0 } });
    assert.equal(learning.status, 201);
    const learned = await waitTask(learning.data.id, t => t.status === 'completed');
    assert.ok(learned.signature.referenceHash.startsWith(metadata.id));
    assert.ok(learned.evaluation.episodes[0].referenceSamples > 0);
    assert.equal((await request('/api/tasks', { config: { ...config, referenceId: metadata.id, referencePlayer: 7 } })).status, 400);
    assert.equal((await request('/api/tasks', { config: { ...config, trackId: 'factory_R01' } })).status, 400);
    const advice = await request(`/api/tasks/${created.id}/coach`, { question: '检查完成率' }); assert.equal(advice.status, 200);
    assert.ok(JSON.stringify(observed.body.messages).includes('evaluation'));
    assert.ok(!JSON.stringify(observed.body.messages).includes('test-key-never-return'));
    const imported = await request('/api/models/import', { checkpoint: model.data });
    assert.equal(imported.status, 201); assert.equal(imported.data.status, 'paused'); assert.equal(imported.data.bestMs, null);
    model.data.signature.rules = 'wrong';
    assert.equal((await request('/api/models/import', { checkpoint: model.data })).status, 400);
  });
  await t.test('旧记录明确拒绝按键导出；模型试跑生成新记录，权重与训练计数不变', async () => {
    const replayFile = path.join(dir, 'tasks', completed.id, 'latest-replay.json');
    const old = JSON.parse(readFileSync(replayFile)); delete old.controls;
    writeFileSync(replayFile, JSON.stringify(old));
    assert.equal((await request(`/api/tasks/${completed.id}/actions`)).status, 409);
    const modelFile = path.join(dir, 'tasks', completed.id, 'latest.json');
    const modelBytes = readFileSync(modelFile);
    assert.equal((await request(`/api/tasks/${completed.id}/evaluate`, { kind: 'best' })).status, 404);
    assert.equal((await request(`/api/tasks/${completed.id}/evaluate`, {})).status, 200);
    assert.equal((await request(`/api/tasks/${completed.id}/evaluate`, {})).status, 400, '不能并发覆盖同一任务的结果');
    const after = await waitTask(completed.id, task => task.status === 'completed' && task.lastRun);
    assert.equal(after.steps, completed.steps); assert.equal(after.iteration, completed.iteration);
    assert.equal(after.bestMs, completed.bestMs); assert.deepEqual(readFileSync(modelFile), modelBytes);
    assert.equal(after.pendingEvaluation, null);
    const actions = await request(`/api/tasks/${completed.id}/actions`);
    assert.equal(actions.status, 200); assert.equal(actions.data.run.phase, 'model-run');
    assert.equal(actions.data.run.checkpoint, 'latest');
    assert.equal(actions.data.operations.length, after.lastRun.result.steps);
    assert.equal(actions.data.operations.at(-1).endMs, after.lastRun.result.timeMs);
  });
  await t.test('重启恢复任务与模型；密钥可独立清除', async () => {
    await request('/api/settings', { clearKey: true }); assert.equal((await request('/api/settings')).data.hasKey, false);
    await app.shutdown();
    app = await createLabServer(); await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
    const restored = await (await fetch(`http://127.0.0.1:${app.server.address().port}/api/state`)).json();
    assert.equal(restored.tasks.find(t => t.id === completed.id).status, 'completed');
    assert.equal(restored.tasks.find(t => t.id === paused.id).status, 'stopped');
  });
});
