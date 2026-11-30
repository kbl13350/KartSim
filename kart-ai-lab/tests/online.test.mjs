import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import https from 'node:https';
import { EventEmitter } from 'node:events';
import { Readable } from 'node:stream';
import { mkdtempSync, rmSync, readdirSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const dir = mkdtempSync(path.join(tmpdir(), 'kart-online-test-'));
process.env.KART_AI_DATA = dir; process.env.KART_AI_WORKERS = '1';
process.env.AI_API_KEY = 'server-environment-key-must-not-be-shared';
const { createLabServer } = await import('../src/server.mjs');
const { publicIPv4, requestPublicModel } = await import('../src/public-model-request.mjs');

test('线上登录、账号隔离、全局训练队列、录像导出和会话撤销', { timeout: Number(process.env.KART_AI_TEST_TIMEOUT_MS || 30000) * 4 }, async t => {
  const valid = new Set(['a'.repeat(43), 'b'.repeat(43)]);
  const auth = http.createServer((req, res) => {
    const token = (req.headers.authorization || '').slice(7);
    res.setHeader('Content-Type', 'application/json');
    if (!valid.has(token)) { res.writeHead(401); res.end('{}'); }
    else res.end(JSON.stringify({ account: { username: token[0], nickname: '车手' + token[0] } }));
  });
  await new Promise(resolve => auth.listen(0, '127.0.0.1', resolve));
  const app = await createLabServer({ publicOrigin: 'https://lab.example.test', authOrigin: `http://127.0.0.1:${auth.address().port}` });
  await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
  t.after(async () => { await app.shutdown(); await new Promise(resolve => auth.close(resolve)); rmSync(dir, { recursive: true, force: true }); });
  const base = `http://127.0.0.1:${app.server.address().port}`;
  const request = (route, cookie = '', data, extra = {}) => new Promise((resolve, reject) => {
    const req = http.request(base + route, { method: data === undefined ? 'GET' : 'POST', headers: {
      Host: 'lab.example.test', Cookie: cookie, ...(data === undefined ? {} : { 'X-Kart-AI': '1', 'Content-Type': 'application/json' }), ...extra,
    } }, res => {
      const chunks = []; res.on('data', c => chunks.push(c)); res.on('end', () => {
        const bytes = Buffer.concat(chunks); let value;
        try { value = JSON.parse(bytes); } catch { value = bytes; }
        resolve({ status: res.statusCode, headers: res.headers, data: value });
      });
    });
    req.on('error', reject); req.end(data === undefined ? undefined : JSON.stringify(data));
  });
  assert.equal((await request('/api/state')).status, 401);
  assert.equal((await request('/api/settings', '', {})).status, 401);
  assert.equal((await request('/api/state', '', undefined, { Host: 'evil.test' })).status, 403);
  assert.equal((await request('/api/session', '', {}, { Authorization: 'Bearer invalid' })).status, 401);
  const loginA = await request('/api/session', '', {}, { Authorization: `Bearer ${'a'.repeat(43)}` });
  const loginB = await request('/api/session', '', {}, { Authorization: `Bearer ${'b'.repeat(43)}` });
  assert.equal(loginA.status, 200); assert.equal(loginB.status, 200);
  const a = loginA.headers['set-cookie'][0].split(';')[0], b = loginB.headers['set-cookie'][0].split(';')[0];
  assert.match(loginA.headers['set-cookie'][0], /HttpOnly; Secure; SameSite=Strict/);
  assert.equal((await request('/api/settings', a)).data.hasKey, false);
  assert.equal((await request('/api/settings', a, { apiKey: 'user-a-key', model: 'private-model', baseUrl: 'https://api.example.test/v1' })).status, 200);
  assert.equal((await request('/api/settings', b)).data.hasKey, false);
  assert.ok(!JSON.stringify((await request('/api/state', a)).data).includes('user-a-key'));
  assert.equal((await request('/api/settings', a, {}, { Origin: 'https://evil.test' })).status, 403);
  assert.equal((await request('/api/settings', a, { baseUrl: 'http://127.0.0.1:8787' })).status, 400);
  // Even HTTPS to a loopback address must be refused before a connection is made.
  await request('/api/settings', a, { baseUrl: 'https://127.0.0.1' });
  assert.equal((await request('/api/settings/test', a, {})).status, 400);

  let events = '';
  const stream = http.get(base + '/api/events', { headers: { Host: 'lab.example.test', Cookie: b } }, res => {
    res.on('data', chunk => { events += chunk.toString(); });
  });
  t.after(() => stream.destroy());

  const config = { totalSteps: 100000, rolloutSteps: 64, epochs: 1, maxEpisodeSeconds: 10, evaluationEvery: 50, evaluationEpisodes: 1 };
  const first = (await request('/api/tasks', a, { name: 'A 的任务', config })).data;
  const second = (await request('/api/tasks', b, { name: 'B 的任务', config: { ...config, totalSteps: 64 } })).data;
  assert.equal(second.status, 'queued');
  assert.equal((await request(`/api/tasks/${first.id}`, b)).status, 404);
  assert.equal((await request(`/api/tasks/${first.id}/control`, b, { action: 'stop' })).status, 404);
  assert.deepEqual((await request('/api/state', b)).data.tasks.map(t => t.id), [second.id]);
  async function waitTask(id, cookie, predicate) {
    for (let i = 0; i < Number(process.env.KART_AI_TEST_TIMEOUT_MS || 30000) / 100; i++) {
      const { data } = await request(`/api/tasks/${id}`, cookie);
      if (data.status === 'failed') throw new Error(data.message);
      if (predicate(data)) return data;
      await delay(100);
    }
    throw new Error('等待训练超时');
  }
  await waitTask(first.id, a, t => t.steps >= 64);
  await request(`/api/tasks/${first.id}/control`, a, { action: 'pause' });
  await waitTask(second.id, b, t => t.status === 'completed');
  await delay(100);
  assert.ok(events.includes(second.id));
  assert.ok(!events.includes(first.id), 'B must not receive A’s live task events');
  stream.destroy();
  assert.equal((await request(`/api/tasks/${second.id}/ksv`, b)).status, 200);
  assert.equal((await request(`/api/tasks/${second.id}/ksv`, a)).status, 404);
  assert.equal((await request(`/api/tasks/${second.id}/actions`, b)).status, 200);
  assert.equal((await request(`/api/tasks/${second.id}/actions`, a)).status, 404);
  assert.equal((await request(`/api/tasks/${second.id}/evaluate`, a, {})).status, 404);
  assert.equal((await request(`/api/tasks/${second.id}/actions`)).status, 401);
  const userDirs = readdirSync(path.join(dir, 'users')); assert.equal(userDirs.length, 2);
  assert.ok(userDirs.some(id => { try { return readFileSync(path.join(dir, 'users', id, 'settings.json'), 'utf8').includes('user-a-key'); } catch { return false; } }));
  valid.delete('a'.repeat(43));
  assert.equal((await request('/api/state', a)).status, 401);
  assert.equal((await request('/api/state', b)).status, 200);
});

test('模型网络限制排除本机、内网和云元数据地址', () => {
  for (const ip of ['127.0.0.1', '10.0.0.1', '169.254.169.254', '100.100.100.200', '192.168.1.1', '172.16.0.1', '224.0.0.1', '::1']) assert.equal(publicIPv4(ip), false, ip);
  assert.equal(publicIPv4('1.1.1.1'), true);
});

test('模型接口返回空响应时不导致服务进程崩溃', async t => {
  t.mock.method(https, 'request', (_url, options, receive) => {
    assert.equal(options.agent, false);
    const req = new EventEmitter();
    req.end = () => {
      const res = Readable.from([]); res.statusCode = 204;
      receive(res); res.on('end', () => req.emit('close'));
    };
    req.destroy = error => req.emit('error', error);
    return req;
  });
  // An IP literal requires no DNS or network request; HTTPS itself is mocked.
  const result = await requestPublicModel('https://1.1.1.1/chat/completions', {}, '{}');
  assert.equal(result.status, 204); assert.equal(await result.text(), '');
});
