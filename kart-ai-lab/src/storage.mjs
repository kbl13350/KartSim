import { mkdirSync, readFileSync, writeFileSync, renameSync, readdirSync, existsSync, chmodSync } from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { dataDirectory, onlineUser } from './user-context.mjs';

export function atomicJson(file, value) {
  mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const temp = `${file}.${randomUUID()}.tmp`;
  writeFileSync(temp, JSON.stringify(value), { mode: 0o600 });
  renameSync(temp, file);
}
export function readJson(file, fallback) {
  try { return JSON.parse(readFileSync(file, 'utf8')); }
  catch (e) { if (e.code === 'ENOENT' && arguments.length > 1) return fallback; throw e; }
}
export function taskDir(id) {
  if (!/^[a-z0-9-]{1,80}$/.test(id)) throw new Error('无效任务编号');
  return path.join(dataDirectory(), 'tasks', id);
}
export function loadTasks() {
  const dir = path.join(dataDirectory(), 'tasks'); mkdirSync(dir, { recursive: true, mode: 0o700 });
  const tasks = new Map();
  for (const id of readdirSync(dir)) {
    const file = path.join(taskDir(id), 'task.json'); if (!existsSync(file)) continue;
    try {
      const task = readJson(file);
      if (['running', 'loading', 'queued', 'pausing', 'stopping', 'evaluating'].includes(task.status)) {
        task.status = 'paused'; task.message = '服务重启，已保留最近检查点，可继续训练';
        const checkpoint = readJson(path.join(taskDir(id), 'latest.json'), null);
        if (checkpoint?.progress) Object.assign(task, checkpoint.progress);
        atomicJson(file, task);
      }
      tasks.set(id, task);
    } catch (e) { console.error(`跳过无法读取的任务 ${id}: ${e.message}`); }
  }
  return tasks;
}
const settingsFile = () => path.join(dataDirectory(), 'settings.json');
export function readSettings() {
  return { baseUrl: 'https://api.deepseek.com', model: '', apiKey: '', ...readJson(settingsFile(), {}),
    ...(!onlineUser() && process.env.AI_API_KEY ? { apiKey: process.env.AI_API_KEY } : {}),
    ...(!onlineUser() && process.env.AI_BASE_URL ? { baseUrl: process.env.AI_BASE_URL } : {}),
    ...(!onlineUser() && process.env.AI_MODEL ? { model: process.env.AI_MODEL } : {}) };
}
export function publicSettings() {
  const s = readSettings(); return { baseUrl: s.baseUrl, model: s.model, hasKey: !!s.apiKey,
    keyFromEnvironment: !onlineUser() && !!process.env.AI_API_KEY };
}
export function saveSettings(input) {
  const current = readJson(settingsFile(), {});
  const baseUrl = String(input.baseUrl ?? current.baseUrl ?? 'https://api.deepseek.com').trim().replace(/\/+$/, '');
  let url; try { url = new URL(baseUrl); } catch { throw new Error('API 地址格式不正确'); }
  if (url.username || url.password || url.search || url.hash) throw new Error('API 地址不能包含用户名、密码、查询参数或锚点');
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)))
    throw new Error('API 地址必须使用 HTTPS，本机服务可使用 HTTP');
  if (onlineUser() && (url.protocol !== 'https:' || (url.port && url.port !== '443'))) throw new Error('线上模型地址必须是公网 HTTPS 的 443 端口');
  const model = String(input.model ?? current.model ?? '').trim();
  if (model.length > 200) throw new Error('模型名称过长');
  const apiKey = input.clearKey ? '' : String(input.apiKey || current.apiKey || '').trim();
  if (apiKey.length > 4096 || /[\r\n]/.test(apiKey)) throw new Error('API Key 格式无效');
  atomicJson(settingsFile(), { baseUrl, model, apiKey }); chmodSync(settingsFile(), 0o600);
  return publicSettings();
}
