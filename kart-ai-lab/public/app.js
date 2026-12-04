import { actionKeys, actionIndexAt, controlDocument, controlsCsv, fingeringDocument, KEY_LABELS } from './controls.js';
const APP_BASE = location.pathname.startsWith('/ai-lab/') ? '/ai-lab' : '';
const apiPath = url => APP_BASE + url;
document.getElementById('login-refresh').addEventListener('click', () => location.reload());
const $ = id => document.getElementById(id);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
let state, selectedTrack = 'village_R01', selectedTask = null, trackFilter = 'all', taskFilter = 'all';
let replay = null, replayFrame = 0, playing = false, liveMode = false, replayClock = 0, lastAnimation = 0;
let toastTimer, livePending = false;
let replayTaskId = null, replayKind = 'latest', replayRequest = 0, controlsPage = 0, activeControl = -2;
const CONTROLS_PAGE_SIZE = 100;
const running = t => ['queued', 'loading', 'running', 'evaluating', 'pausing', 'stopping'].includes(t.status);
const labels = { queued: '排队中', loading: '加载中', running: '训练中', evaluating: '评估中', pausing: '保存中', stopping: '保存中', paused: '已暂停', stopped: '已停止', completed: '已完成', failed: '发生错误' };
const count = n => Number(n || 0).toLocaleString('zh-CN');
const time = ms => ms == null ? '—' : `${Math.floor(ms / 60000)}:${String(Math.floor(ms % 60000 / 1000)).padStart(2, '0')}.${String(Math.floor(ms % 1000 / 10)).padStart(2, '0')}`;
const percentage = n => n == null ? '—' : `${(n * 100).toFixed(0)}%`;
const currentTask = () => state?.tasks.find(t => t.id === selectedTask);
const currentTrack = () => state?.resources.tracks.find(t => t.id === selectedTrack);

async function api(url, data) {
  const response = await fetch(apiPath(url), data === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Kart-AI': '1' }, body: JSON.stringify(data) });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `请求失败 ${response.status}`);
  return result;
}
function toast(message, error = false) {
  clearTimeout(toastTimer); $('toast').textContent = message; $('toast').classList.toggle('error', error); $('toast').hidden = false;
  toastTimer = setTimeout(() => $('toast').hidden = true, error ? 7000 : 3500);
}
async function busy(button, fn, label = '处理中…') {
  const original = button.textContent; button.disabled = true; button.textContent = label;
  try { return await fn(); } catch (e) { toast(e.message, true); }
  finally { button.disabled = false; button.textContent = original; }
}
function setConnection(connected) {
  $('connection-dot').classList.toggle('online', connected);
  $('connection-text').textContent = connected ? (state?.online ? `${state.user.name} · 在线` : '本地服务在线') : '连接中断 · 重连中';
}
function mapSvg(track, color = '#d5f778') {
  if (!track?.route?.length) return '<svg viewBox="0 0 100 70"><path d="M20 48 L35 25 L70 22 L82 40 L65 55 L20 48" fill="none" stroke="#53636e" stroke-width="3" stroke-dasharray="4 5"/><text x="50" y="43" fill="#697f89" text-anchor="middle" font-size="20">?</text></svg>';
  const route = track.route, xs = route.map(p => p[0]), ys = route.map(p => p[1]);
  const minX = Math.min(...xs), minY = Math.min(...ys), dx = Math.max(...xs) - minX || 1, dy = Math.max(...ys) - minY || 1;
  const scale = Math.min(86 / dx, 57 / dy), ox = (100 - dx * scale) / 2, oy = (70 - dy * scale) / 2;
  const pts = route.map(p => `${((p[0] - minX) * scale + ox).toFixed(1)},${((p[1] - minY) * scale + oy).toFixed(1)}`).join(' ');
  const start = route[0];
  return `<svg viewBox="0 0 100 70" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="#32443d" stroke-width="6" stroke-linejoin="round"/><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.8" stroke-linejoin="round"/><circle cx="${(start[0] - minX) * scale + ox}" cy="${(start[1] - minY) * scale + oy}" r="3" fill="${color}" stroke="#172322" stroke-width="1.2"/></svg>`;
}
function renderTracks() {
  const search = $('track-search').value.trim().toLowerCase();
  const tracks = state.resources.tracks.filter(t => (!search || `${t.id} ${t.name}`.toLowerCase().includes(search)) &&
    (trackFilter !== 'ready' || t.available) && (trackFilter !== 'trained' || state.tasks.some(job => job.config.trackId === t.id)));
  $('track-list').innerHTML = tracks.length ? tracks.map(t => `<button class="track-card ${t.id === selectedTrack ? 'active' : ''} ${t.available ? '' : 'unavailable'}" data-track="${t.id}" title="${escape(t.reason || t.note)}"><span class="track-thumb">${mapSvg(t, t.id === selectedTrack ? '#d5f778' : '#859c96')}</span><span class="track-copy"><strong>${escape(t.name)}</strong><small>${t.id}</small><span class="track-status">${t.available ? '● 可训练 · 静态检查通过' : '○ 暂不支持'}</span></span></button>`).join('') : '<div class="loading">没有符合条件的地图</div>';
  $('track-count').textContent = `${state.resources.tracks.filter(t => t.available).length} / ${state.resources.tracks.length} 可用`;
  $('worker-info').textContent = `${state.tasks.filter(running).length} 个任务 · ${state.capacity} 个训练槽位`;
}
function renderTrack() {
  const t = currentTrack(); if (!t) return;
  $('track-title').textContent = t.name; $('hero-map').innerHTML = mapSvg(t);
  $('track-meta').textContent = `${t.id} · 速度档 7 · ${t.sections || '—'} 段路线`;
  $('track-admission').textContent = t.available ? '✓ 静态几何、闭环路线与起点检查通过' : `暂不可训练：${t.reason}`;
  $('track-length').textContent = t.length ? count(Math.round(t.length)) : '—';
  $('start-button').disabled = !t.available;
  $('start-button').title = t.reason || '';
}
function renderParents() {
  const old = $('parent').value;
  const [referenceId = '', player = '0'] = $('reference').value.split(':');
  const matches = state.tasks.filter(t => t.hasModel && (!t.signature || t.signature.sourceHash === state.resources.sourceHash) && t.config.trackId === selectedTrack && t.config.vehicleId === Number($('vehicle').value) && t.config.laps === Number($('laps').value) && (t.config.referenceId || '') === referenceId && (t.config.referencePlayer || 0) === Number(player));
  $('parent').innerHTML = '<option value="">全新模型 · 路线引导</option>' + matches.map(t => `<option value="${t.id}:latest">${escape(t.name)} · 最近模型</option>${t.hasBest ? `<option value="${t.id}:best">${escape(t.name)} · 最佳模型</option>` : ''}`).join('');
  if ([...$('parent').options].some(o => o.value === old)) $('parent').value = old;
}
function renderMetrics() {
  const task = currentTask(), compatible = state.tasks.filter(t => t.config.trackId === selectedTrack && t.config.vehicleId === Number($('vehicle').value) && t.config.laps === Number($('laps').value) && t.signature?.sourceHash === state.resources.sourceHash);
  const times = compatible.map(t => t.bestMs).filter(x => x != null);
  $('metric-best').innerHTML = times.length ? time(Math.min(...times)) : '—<em>尚无完赛记录</em>';
  $('metric-rate').textContent = percentage(task?.evaluation?.completionRate);
  $('metric-samples').textContent = task?.evaluation ? `${task.evaluation.completed} / ${task.evaluation.count} 局完成` : '等待整场评估';
  $('metric-median').textContent = time(task?.evaluation?.medianMs);
  $('metric-steps').textContent = count(task?.steps);
  $('metric-episodes').textContent = `${count(task?.episodes)} 个训练回合`;
}
function renderChart() {
  const task = currentTask(), history = task?.history || [];
  $('active-task-label').textContent = task?.name || '等待新任务';
  $('chart-status').textContent = task ? `${labels[task.status]} · ${task.message || ''}${task.lastResult ? ` · 最近推进 ${percentage(task.lastResult.progress)}` : ''}` : '选择地图，开始你的第一个实验';
  $('chart-loss').textContent = history.length ? `LOSS ${Number(history.at(-1).loss).toFixed(3)} · ${Math.round(task.stepsPerSecond || 0)} 步/秒` : 'PPO · 28 维观测 / 12 个动作';
  const timed = history.some(h => h.bestMs != null);
  document.querySelector('.chart-panel .panel-header p').textContent = timed ? '完整评估用时与累计最佳，越低越好。' : '当前展示实际平均每步奖励；完赛后切换为用时曲线。';
  document.querySelector('.legend').innerHTML = timed ? '<span><i class="lime"></i>最佳</span><span><i class="blue"></i>评估中位数</span>' : '<span><i class="lime"></i>平均每步奖励</span>';
  const W = 700, H = 285, left = 58, right = 24, top = 25, bottom = 35;
  const values = history.flatMap(h => timed ? [h.bestMs, h.medianMs].filter(x => x != null) : [h.reward]);
  let min = values.length ? Math.min(...values) : 0, max = values.length ? Math.max(...values) : 1;
  const pad = (max - min || Math.max(Math.abs(max) * 0.1, 0.05)) * 0.2; min -= pad; max += pad;
  const maxStep = Math.max(1, ...history.map(h => h.steps));
  const x = step => left + (W - left - right) * step / maxStep, y = v => H - bottom - (v - min) / (max - min) * (H - bottom - top);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="实际训练进度曲线">`;
  for (let i = 0; i <= 4; i++) {
    const value = min + (max - min) * i / 4;
    svg += `<line x1="${left}" x2="${W - right}" y1="${y(value)}" y2="${y(value)}" stroke="#28363d" stroke-dasharray="3 5"/><text x="${left - 12}" y="${y(value) + 3}" text-anchor="end" fill="#6a818e" font-size="9" font-family="monospace">${history.length ? timed ? time(value) : value.toFixed(2) : ''}</text>`;
  }
  if (history.length) {
    for (let i = 0; i <= 4; i++) { const step = maxStep * i / 4; svg += `<text x="${x(step)}" y="${H - 10}" text-anchor="middle" fill="#6a818e" font-size="9" font-family="monospace">${count(Math.round(step))}</text>`; }
    for (const [key, color] of timed ? [['medianMs', '#62b6ff'], ['bestMs', '#d5f778']] : [['reward', '#d5f778']]) {
      const points = history.filter(h => h[key] != null);
      svg += `<polyline fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" points="${points.map(h => `${x(h.steps)},${y(h[key])}`).join(' ')}"/>`;
      for (const h of points) svg += `<circle cx="${x(h.steps)}" cy="${y(h[key])}" r="3" fill="${color}"><title>${count(h.steps)} 步：${timed ? time(h[key]) : h[key].toFixed(4)}</title></circle>`;
    }
  }
  svg += '</svg>';
  if (!history.length) svg += '<div class="chart-empty"><span class="empty-icon">⌁</span><strong>第一条曲线，始于第一次试跑</strong><p>启动训练后，这里将展示模型每轮更新的真实数据。</p></div>';
  $('chart').innerHTML = svg;
}
function renderTasks() {
  const all = state.tasks.filter(t => t.config.trackId === selectedTrack), tasks = all.filter(t => taskFilter === 'all' || (taskFilter === 'running' ? running(t) : !running(t)));
  $('task-count').textContent = all.length; $('tasks-empty').hidden = tasks.length > 0;
  if (!tasks.length) $('tasks-empty').querySelector('strong').textContent = all.length ? '此筛选下暂无任务' : '还没有训练任务';
  $('tasks-body').innerHTML = tasks.map(t => `<tr data-task="${t.id}" class="${t.id === selectedTask ? 'selected' : ''}"><td><strong>${escape(t.name)}</strong><small>车型 ${t.config.vehicleId} · ${t.config.laps} 圈 · seed ${t.config.seed}</small></td><td><span class="badge ${t.status === 'failed' ? 'failed' : t.status === 'evaluating' ? 'evaluating' : running(t) ? '' : 'muted'}" title="${escape(t.message)}">${labels[t.status] || escape(t.status)}</span>${t.status === 'failed' ? `<small title="${escape(t.message)}">${escape(t.message.slice(0, 25))}</small>` : ''}</td><td>${count(t.steps)} <span style="color:#647d87">/ ${count(t.config.totalSteps)}</span><div class="progress"><i style="width:${Math.min(100, t.steps / t.config.totalSteps * 100)}%"></i></div></td><td class="best-value">${time(t.bestMs)}<small>${t.bestMs == null ? '等待完整完赛' : '网页版模拟成绩'}</small></td><td>${percentage(t.evaluation?.completionRate)}<small>${t.evaluation ? `平均碰撞 ${t.evaluation.collisions.toFixed(1)} 次` : '尚未评估'}</small></td><td><div class="task-actions">${running(t) ? `<button class="button small" data-action="pause" ${['pausing', 'stopping'].includes(t.status) ? 'disabled' : ''}>暂停</button><button class="button small danger" data-action="stop" ${['pausing', 'stopping'].includes(t.status) ? 'disabled' : ''}>停止</button>` : '<button class="button small" data-action="resume">接着练</button>'}<button class="button small" data-action="replay" ${!t.hasReplay ? 'disabled' : ''}>查看结果</button><button class="button small" data-action="model" ${!t.hasModel ? 'disabled' : ''}>导出</button></div></td></tr>`).join('');
}
function renderModels() {
  const tasks = state.tasks.filter(t => t.hasModel);
  $('model-count').textContent = tasks.length;
  $('models-list').innerHTML = tasks.length ? tasks.map(t => `<section class="panel model-card"><span class="model-tag">${t.hasBest ? 'BEST + LATEST' : 'LATEST CHECKPOINT'}</span><h3>${escape(t.name)}</h3><p>${t.id}</p><dl><dt>赛道 / 车型</dt><dd>${t.config.trackId} / ${t.config.vehicleId}</dd><dt>训练步数</dt><dd>${count(t.steps)}</dd><dt>最佳完整比赛</dt><dd class="best-value">${time(t.bestMs)}</dd><dt>来源</dt><dd>${t.parentId ? escape(t.parentId) : '独立实验 / 导入'}</dd><dt>规则版本</dt><dd>${escape(t.signature?.rules || '待续训校验')}</dd></dl><div class="actions"><button class="button small" data-export="${t.id}" data-kind="latest">最近模型 ↓</button>${t.hasBest ? `<button class="button small" data-export="${t.id}" data-kind="best">最佳模型 ↓</button>` : ''}<button class="button small" data-open-task="${t.id}">查看任务 ↗</button><a class="button small" href="${APP_BASE}/api/tasks/${t.id}/log">回合日志 ↓</a></div></section>`).join('') : '<section class="panel empty-small"><span>◇</span><strong>模型库还是空的</strong><p>完成第一轮训练后，检查点会自动出现在这里。</p></section>';
}
function renderSettings() {
  const s = state.settings; $('key-dot').classList.toggle('ready', s.hasKey);
  $('coach-state').textContent = s.hasKey ? s.model || '请配置模型' : '自带 API Key';
}
function render() {
  renderTracks(); renderTrack(); renderReferences(); renderParents(); renderMetrics(); renderChart(); renderTasks(); renderModels(); renderSettings(); renderReplays();
  const task = currentTask();
  $('evaluate-model').disabled = !task?.hasModel || running(task);
  $('replay-kind').options[1].disabled = !task?.hasBestReplay;
}

function renderReferences() {
  const old = $('reference').value;
  const rows = (state.replays || []).filter(r => r.trackId === selectedTrack);
  $('reference').innerHTML = '<option value="">不用录像 · 默认赛道路线</option>' + rows.flatMap(r => r.players.map(p =>
    `<option value="${r.id}:${p.index}">${escape(p.name)} · ${escape(r.filename)}</option>`)).join('');
  if ([...$('reference').options].some(o => o.value === old)) $('reference').value = old;
}

function renderReplays() {
  const rows = state.replays || [];
  $('replays-list').innerHTML = rows.length ? rows.map(r => {
    const supported = state.resources.tracks.some(t => t.id === r.trackId && t.available);
    return `<section class="panel model-card"><span class="model-tag">KSV v${r.headerVersion} · ${r.players.length} 位车手</span><h3>${escape(r.filename)}</h3><p>${escape(r.trackId)} · 文件标记成绩 ${time(r.recordedBestMs > 0 ? r.recordedBestMs : null)}</p>${r.players.map(p => `<div class="replay-person"><div><strong>${escape(p.name)}</strong><small>车型 ${p.kart} · ${count(p.frameCount)} 帧 · ${time(p.durationMs)} · ${(p.distance / 1000).toFixed(2)} km</small></div><button class="button small" data-learn="${r.id}" data-player="${p.index}" ${supported ? '' : 'disabled'}>${supported ? '学习这位车手 ↗' : '地图暂不支持训练'}</button></div>`).join('')}<div class="actions"><a class="button small" href="${APP_BASE}/api/replays/${r.id}/dataset">轨迹数据 JSON ↓</a><a class="button small" href="${APP_BASE}/api/replays/${r.id}/original">原始 .ksv ↓</a><a class="button small" href="${APP_BASE}/api/replays/${r.id}/repack">重新封装 .ksv ↓</a></div></section>`;
  }).join('') : '<section class="panel empty-small"><span>↝</span><strong>导入第一份玩家录像</strong><p>支持网页版导出的 .ksv，也可导入原生 v8 / v9 / v11 / v12 录像。</p></section>';
}
function updateTask(task) {
  const index = state.tasks.findIndex(t => t.id === task.id);
  const previous = state.tasks[index];
  if (index < 0) state.tasks.unshift(task); else state.tasks[index] = task;
  if (!selectedTask && task.config.trackId === selectedTrack) selectedTask = task.id;
  render();
  if (selectedTask === task.id && previous && running(previous) && !running(task) && task.hasReplay) {
    loadReplay(task, 'latest', { autoplay: task.status === 'completed', scroll: false }).catch(e => toast(e.message, true));
  }
}
function clearReplay() {
  replayRequest++; replay = null; replayTaskId = null; liveMode = false; playing = false;
  replayClock = 0; replayFrame = 0; controlsPage = 0; activeControl = -2;
  $('replay-label').textContent = '实际轨迹'; $('live-toggle').textContent = '看实时训练';
  $('play-pause').textContent = '▶'; renderReplayDetails();
}
function chooseTrack(id) {
  selectedTrack = id; selectedTask = state.tasks.find(t => t.config.trackId === id)?.id || null;
  clearReplay();
  render(); drawReplay();
}
function chooseTask(id) {
  const task = state.tasks.find(t => t.id === id); if (!task) return;
  const changed = selectedTask !== id;
  if (selectedTrack !== task.config.trackId) chooseTrack(task.config.trackId);
  if (changed) { clearReplay(); drawReplay(); }
  selectedTask = id; $('vehicle').value = task.config.vehicleId; $('laps').value = task.config.laps;
  render();
  if (changed && task.hasReplay) loadReplay(task, 'latest', { autoplay: false, scroll: false }).catch(e => toast(e.message, true));
}
function showPage(page) {
  for (const key of ['dashboard', 'models', 'guide', 'replays']) $(`${key}-page`).hidden = key !== page;
  document.querySelectorAll('[data-page]').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  if (page === 'dashboard') requestAnimationFrame(drawReplay);
}
function download(task, kind = 'latest', action = 'model') {
  const a = document.createElement('a'); a.href = `${APP_BASE}/api/tasks/${task.id}/${action}?kind=${kind}&download=1`; a.download = ''; a.click();
}
async function loadReplay(task, kind = 'latest', { autoplay = true, scroll = true } = {}) {
  const request = ++replayRequest;
  const data = await api(`/api/tasks/${task.id}/replay?kind=${kind}`);
  if (request !== replayRequest || selectedTask !== task.id) return;
  replay = data; replayTaskId = task.id; replayKind = kind; replayFrame = 0; replayClock = 0;
  controlsPage = 0; activeControl = -2; $('follow-controls').checked = true;
  playing = autoplay; liveMode = false; $('live-toggle').textContent = '看实时训练';
  $('replay-kind').value = kind;
  $('replay-label').textContent = `${kind === 'best' ? '最佳完赛' : '最近一次'} · ${replay.result.completed ? time(replay.result.timeMs) : reasonLabel(replay.result.reason)}`;
  $('play-pause').textContent = playing ? 'Ⅱ' : '▶';
  renderReplayDetails(); seekReplay(autoplay ? 0 : replay.result.timeMs);
  if (scroll) document.querySelector('.replay-panel').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function reasonLabel(reason) { return { finished: '完整完赛', 'off-track': '偏离赛道', stuck: '停止推进', timeout: '达到时限', 'invalid-state': '状态异常' }[reason] || '未完成'; }
function renderReplayDetails() {
  const result = replay?.result, trace = replay?.controls;
  $('run-summary').hidden = !result;
  $('run-outcome').textContent = result?.completed ? '完整完赛' : liveMode ? '试跑中' : reasonLabel(result?.reason);
  $('run-outcome').classList.toggle('complete', !!result?.completed);
  $('run-time').textContent = time(result?.timeMs);
  $('run-progress').textContent = percentage(result?.progress);
  $('run-collisions').textContent = result ? `${result.collisions} 次` : '—';
  const task = state?.tasks.find(t => t.id === replayTaskId);
  const phases = { training: '训练采样', evaluation: '整场评估', 'model-run': '模型试跑' };
  $('replay-task-name').textContent = task ? `${task.name} · ${phases[replay?.run?.phase] || (liveMode ? '训练现场' : '历史回放')}${replay?.run ? ` · ${count(replay.run.trainingSteps)} 训练步` : ''}` : '训练完成后，在这里直接查看试跑结果。';
  const available = !!trace?.complete && !!trace.samples.length && !liveMode;
  $('actions-json').disabled = !available; $('actions-csv').disabled = !available; $('actions-fingering').disabled = !available;
  $('replay-download').disabled = !replayTaskId || liveMode || !replay?.poses?.length;
  $('controls-note').textContent = trace ? (liveMode ? '实时片段；打开任务结果可导出完整记录。' : '完整记录每次实际决策。默认键位映射；Ctrl 表示尝试用氮气，不保证成功。') : replay ? '这份历史录像只有抽样动作，无法还原完整按键。点击「模型试跑」生成完整记录。' : '尚未载入按键记录。';
  $('controls-count').textContent = `${count(trace?.samples.length)} 条${liveMode ? ' · 实时片段' : ''}`;
  renderControlsTable(); updateControls();
}
function renderControlsTable() {
  const trace = replay?.controls, samples = trace?.samples || [], pages = Math.ceil(samples.length / CONTROLS_PAGE_SIZE);
  controlsPage = Math.max(0, Math.min(controlsPage, pages - 1));
  $('controls-empty').hidden = samples.length > 0;
  $('controls-page').textContent = `${pages ? controlsPage + 1 : 0} / ${pages}`;
  $('controls-prev').disabled = controlsPage === 0;
  $('controls-next').disabled = controlsPage >= pages - 1;
  const offset = controlsPage * CONTROLS_PAGE_SIZE;
  $('controls-body').innerHTML = samples.slice(offset, offset + CONTROLS_PAGE_SIZE).map(([start, end, id], i) => {
    const action = trace.definitions[id], keys = actionKeys(action);
    return `<tr data-control-index="${i + offset}"><td>${time(start)}<small>${start} ms</small></td><td>${end - start} ms</td><td><strong>${escape(action.name)}</strong><small>${escape(keys.map(k => KEY_LABELS[k]).join(' + ') || '全部松开')}</small></td><td><button class="button small" data-control-seek="${start}" aria-label="定位到 ${start} 毫秒">定位</button></td></tr>`;
  }).join('');
  activeControl = -2;
}
function updateControls() {
  const trace = replay?.controls;
  const index = trace ? actionIndexAt(trace.samples, replayClock) : -1;
  const action = index >= 0 ? trace.definitions[trace.samples[index][2]] : null;
  const keys = actionKeys(action);
  document.querySelectorAll('[data-key]').forEach(key => {
    const active = keys.includes(key.dataset.key);
    key.classList.toggle('pressed', active); key.setAttribute('aria-label', `${KEY_LABELS[key.dataset.key]}：${active ? '按下' : '松开'}`);
  });
  $('playback-time').textContent = `${time(replayClock)} / ${time(replay?.result.timeMs || 0)}`;
  const f = replay?.frames?.[replayFrame];
  $('replay-action').textContent = `${trace ? action?.name || '按键已松开' : f ? `${replay.actions?.[f[5]] || '—'}（抽样）` : '—'}${f ? ` · 碰撞 ${f[8]}` : ''}`;
  if (index === activeControl) return;
  if (index >= 0 && $('follow-controls').checked && Math.floor(index / CONTROLS_PAGE_SIZE) !== controlsPage) {
    controlsPage = Math.floor(index / CONTROLS_PAGE_SIZE); renderControlsTable();
  }
  $('controls-body').querySelector('.current')?.classList.remove('current');
  const row = $('controls-body').querySelector(`[data-control-index="${index}"]`);
  if (row) {
    row.classList.add('current');
    const wrap = $('control-table-wrap');
    if ($('follow-controls').checked) {
      const y = row.getBoundingClientRect().top - wrap.getBoundingClientRect().top;
      if (y < 42 || y + row.offsetHeight > wrap.clientHeight) wrap.scrollTop += y - 60;
    }
  }
  activeControl = index;
}
function seekReplay(ms) {
  if (!replay?.frames?.length) return;
  replayClock = Math.max(0, Math.min(ms, replay.result.timeMs));
  let lo = 0, hi = replay.frames.length;
  while (lo < hi) { const mid = (lo + hi) >>> 1; if (replay.frames[mid][0] <= replayClock) lo = mid + 1; else hi = mid; }
  replayFrame = Math.max(0, lo - 1); drawReplay();
}
function exportControls(csv) {
  try {
    if (liveMode || !replayTaskId) throw new Error('请先打开任务结果，再导出按键。');
    const document = controlDocument(replay, { taskId: replayTaskId, replayKind, artifactId: replay.artifactId });
    const blob = new Blob([csv ? controlsCsv(document) : JSON.stringify(document, null, 2)], { type: csv ? 'text/csv;charset=utf-8' : 'application/json' });
    const link = window.document.createElement('a'), url = URL.createObjectURL(blob);
    link.href = url; link.download = `AI-${replayTaskId}-${replayKind}-actions.${csv ? 'csv' : 'json'}`;
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 10000);
    toast(`已导出当前回放的 ${count(document.operations.length)} 条操作记录`);
  } catch (e) { toast(e.message, true); }
}
function exportFingering() {
  try {
    if (liveMode || !replayTaskId) throw new Error('请先打开任务结果，再导出指法。');
    const document = fingeringDocument(replay, { taskId: replayTaskId, replayKind });
    const blob = new Blob([JSON.stringify(document)], { type: 'application/json' });
    const link = window.document.createElement('a'), url = URL.createObjectURL(blob);
    link.href = url; link.download = `AI-${replayTaskId}-${replayKind}-fingering.json`;
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 10000);
    toast(`已导出指法：${count(document.ticks.length)} 帧，可上传游戏 AI 榜；成绩以游戏实跑为准`);
  } catch (e) { toast(e.message, true); }
}
function drawReplay() {
  const canvas = $('replay-canvas'), rect = canvas.getBoundingClientRect(); if (!rect.width) return;
  const dpr = Math.min(devicePixelRatio || 1, 2), w = rect.width, h = rect.height;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
  const ctx = canvas.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  const route = replay?.route || currentTrack()?.route;
  const hasFrames = !!replay?.frames?.length;
  $('replay-empty').hidden = hasFrames; $('telemetry').hidden = !hasFrames;
  if (!route?.length) return;
  const xs = route.map(p => p[0]), zs = route.map(p => p[1]);
  const minX = Math.min(...xs), minZ = Math.min(...zs), dx = Math.max(...xs) - minX || 1, dz = Math.max(...zs) - minZ || 1;
  const scale = Math.min((w - 80) / dx, (h - 70) / dz), ox = (w - dx * scale) / 2, oz = (h - 25 - dz * scale) / 2;
  const point = (x, z) => [(x - minX) * scale + ox, (z - minZ) * scale + oz];
  function pathLine(points, color, width) { if (!points.length) return; ctx.beginPath(); points.forEach(([x, z], i) => { const [a, b] = point(x, z); i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); }); ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.stroke(); }
  pathLine(route, '#314149', 11); pathLine(route, '#1b292f', 8); pathLine(route, '#4b625c', 1);
  const [sx, sz] = point(...route[0]); ctx.fillStyle = '#d5f778'; ctx.fillRect(sx - 3, sz - 3, 6, 6);
  if (!hasFrames) { updateControls(); return; }
  replayFrame = Math.max(0, Math.min(replayFrame, replay.frames.length - 1));
  const frames = replay.frames.slice(0, replayFrame + 1), f = frames.at(-1);
  pathLine(frames.map(f => [f[1], f[2]]), '#d5f77899', 2);
  const [cx, cz] = point(f[1], f[2]);
  ctx.beginPath(); ctx.arc(cx, cz, 10, 0, Math.PI * 2); ctx.fillStyle = '#d5f77825'; ctx.fill();
  ctx.beginPath(); ctx.arc(cx, cz, 4, 0, Math.PI * 2); ctx.fillStyle = '#d5f778'; ctx.fill(); ctx.strokeStyle = '#122016'; ctx.lineWidth = 1; ctx.stroke();
  $('replay-speed').innerHTML = `${Math.round(f[4])} <small>km/h</small>`;
  $('replay-time').textContent = time(replayClock);
  $('replay-seek').value = replay.result.timeMs ? replayClock / replay.result.timeMs * 1000 : 0;
  updateControls();
}
function animate(now) {
  if (playing && replay?.frames?.length && !liveMode) {
    seekReplay(replayClock + Math.min(now - (lastAnimation || now), 200) * Number($('playback-speed').value));
    if (replayClock >= replay.result.timeMs) { playing = false; $('play-pause').textContent = '▶'; }
  }
  lastAnimation = now; requestAnimationFrame(animate);
}

$('track-search').addEventListener('input', () => state && renderTracks());
$('track-list').addEventListener('click', e => { const b = e.target.closest('[data-track]'); if (b) chooseTrack(b.dataset.track); });
document.querySelectorAll('[data-track-filter]').forEach(b => b.addEventListener('click', () => { trackFilter = b.dataset.trackFilter; document.querySelectorAll('[data-track-filter]').forEach(n => n.classList.toggle('active', n === b)); renderTracks(); }));
document.querySelectorAll('[data-task-filter]').forEach(b => b.addEventListener('click', () => { taskFilter = b.dataset.taskFilter; document.querySelectorAll('[data-task-filter]').forEach(n => n.classList.toggle('active', n === b)); renderTasks(); }));
document.querySelectorAll('[data-page]').forEach(b => b.addEventListener('click', () => showPage(b.dataset.page)));
for (const id of ['vehicle', 'laps']) $(id).addEventListener('change', () => { renderParents(); renderMetrics(); });
$('train-form').addEventListener('submit', e => {
  e.preventDefault(); if (!state || !currentTrack().available) return;
  busy($('start-button'), async () => {
    const [parentId, parentCheckpoint] = $('parent').value.split(':');
    const [referenceId = '', referencePlayer = '0'] = $('reference').value.split(':');
    const task = await api('/api/tasks', { name: $('task-name').value, parentId, parentCheckpoint,
      config: { trackId: selectedTrack, vehicleId: Number($('vehicle').value), laps: Number($('laps').value), totalSteps: Number($('budget').value), seed: Number($('seed').value), learningRate: Number($('learning-rate').value), evaluationEpisodes: Number($('eval-episodes').value), guidance: Number($('guidance').value), referenceId, referencePlayer: Number(referencePlayer) } });
    updateTask(task); chooseTask(task.id); liveMode = true; $('live-toggle').textContent = '● 实时中'; toast('训练已加入队列');
  }, '创建任务…');
});
$('tasks-body').addEventListener('click', async e => {
  const row = e.target.closest('[data-task]'); if (!row) return;
  chooseTask(row.dataset.task); const button = e.target.closest('[data-action]'); if (!button) return;
  const task = currentTask(), action = button.dataset.action;
  if (action === 'model') return download(task, task.hasBest ? 'best' : 'latest');
  await busy(button, async () => { if (action === 'replay') await loadReplay(task); else updateTask(await api(`/api/tasks/${task.id}/control`, { action })); });
});
$('models-list').addEventListener('click', e => {
  const exp = e.target.closest('[data-export]'), open = e.target.closest('[data-open-task]');
  if (exp) download(state.tasks.find(t => t.id === exp.dataset.export), exp.dataset.kind);
  if (open) { chooseTask(open.dataset.openTask); showPage('dashboard'); }
});
$('import-model').addEventListener('click', () => $('model-file').click());
$('model-file').addEventListener('change', async () => {
  const file = $('model-file').files[0]; if (!file) return;
  await busy($('import-model'), async () => { if (file.size > 4 * 1024 * 1024) throw new Error('模型文件不能超过 4 MB');
    let checkpoint; try { checkpoint = JSON.parse(await file.text()); } catch { throw new Error('不是有效的 JSON 模型文件'); }
    updateTask(await api('/api/models/import', { name: file.name.replace(/\.json$/i, ''), checkpoint })); toast('模型已导入，已验证规则兼容性');
  }); $('model-file').value = '';
});
$('live-toggle').addEventListener('click', () => {
  if (!currentTask()) return toast('请先选择或创建一个训练任务');
  if (!liveMode && !running(currentTask())) return loadReplay(currentTask(), 'latest').catch(e => toast(e.message, true));
  replayRequest++;
  liveMode = !liveMode; playing = false; $('play-pause').textContent = '▶';
  $('live-toggle').textContent = liveMode ? '实时中' : '看实时训练';
  if (liveMode) $('replay-label').textContent = '实时训练 · 最近轨迹';
  renderReplayDetails();
});
$('play-pause').addEventListener('click', () => {
  if (!replay?.frames?.length) return toast('请先打开任务回放');
  if (liveMode) return loadReplay(currentTask(), 'latest').catch(e => toast(e.message, true));
  if (replayClock >= replay.result.timeMs) seekReplay(0);
  playing = !playing; $('play-pause').textContent = playing ? 'Ⅱ' : '▶';
});
$('replay-seek').addEventListener('input', () => {
  if (!replay?.frames?.length) return;
  playing = false; $('play-pause').textContent = '▶';
  if (liveMode) return toast('实时训练只显示现场片段；点击「查看结果」后可拖动完整时间轴');
  seekReplay(Number($('replay-seek').value) / 1000 * replay.result.timeMs);
});
$('replay-download').addEventListener('click', () => busy($('replay-download'), async () => {
  if (!replayTaskId || !replay?.artifactId || liveMode) throw new Error('请重新打开任务结果再导出录像');
  const id = replayTaskId, kind = replayKind, version = replay.artifactId;
  const response = await fetch(apiPath(`/api/tasks/${id}/ksv?kind=${kind}&version=${version}`));
  if (!response.ok) throw new Error((await response.json()).error);
  const url = URL.createObjectURL(await response.blob()), link = document.createElement('a');
  link.href = url; link.download = `AI-${id}-${kind}.ksv`; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}));
$('actions-json').addEventListener('click', () => exportControls(false));
$('actions-csv').addEventListener('click', () => exportControls(true));
$('actions-fingering').addEventListener('click', exportFingering);
$('replay-kind').addEventListener('change', () => { if (currentTask()?.hasReplay) loadReplay(currentTask(), $('replay-kind').value).catch(e => toast(e.message, true)); });
$('evaluate-model').addEventListener('click', () => busy($('evaluate-model'), async () => {
  const task = currentTask(); if (!task) return;
  updateTask(await api(`/api/tasks/${task.id}/evaluate`, { kind: $('replay-kind').value }));
  clearReplay(); liveMode = true; $('live-toggle').textContent = '实时中';
  toast('开始模型试跑，完成后自动显示结果与完整操作记录');
}));
$('controls-body').addEventListener('click', e => {
  const button = e.target.closest('[data-control-seek]'); if (!button) return;
  if (liveMode) return toast('请打开任务结果后定位完整操作');
  playing = false; $('play-pause').textContent = '▶'; seekReplay(Number(button.dataset.controlSeek));
});
for (const [id, delta] of [['controls-prev', -1], ['controls-next', 1]]) $(id).addEventListener('click', () => {
  $('follow-controls').checked = false; controlsPage += delta; renderControlsTable(); updateControls(); $('control-table-wrap').scrollTop = 0;
});
$('follow-controls').addEventListener('change', () => { activeControl = -2; updateControls(); });
$('reference').addEventListener('change', renderParents);
$('import-replay').addEventListener('click', () => $('replay-file').click());
$('replay-file').addEventListener('change', async () => {
  const file = $('replay-file').files[0]; if (!file) return;
  await busy($('import-replay'), async () => {
    if (file.size > 8 * 1024 * 1024) throw new Error('录像不能超过 8 MB');
    const response = await fetch(apiPath(`/api/replays/import?name=${encodeURIComponent(file.name)}`), {
      method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Kart-AI': '1' }, body: file });
    const data = await response.json(); if (!response.ok) throw new Error(data.error);
    state.replays = [data, ...(state.replays || []).filter(r => r.id !== data.id)];
    renderReferences(); renderReplays(); toast(`已提取 ${data.players.length} 位车手的真实轨迹`);
  }, '读取原生录像…'); $('replay-file').value = '';
});
$('replays-list').addEventListener('click', e => {
  const button = e.target.closest('[data-learn]'); if (!button) return;
  const r = state.replays.find(r => r.id === button.dataset.learn), player = r.players[Number(button.dataset.player)];
  chooseTrack(r.trackId); $('reference').value = `${r.id}:${player.index}`;
  if (state.resources.vehicles.some(v => v.id === player.kart)) $('vehicle').value = player.kart;
  $('task-name').value = `学习 ${player.name} 的跑法`; renderParents(); showPage('dashboard');
  $('train-form').scrollIntoView({ behavior: 'smooth', block: 'center' }); toast('已选好参考车手，请设置圈数和预算后开始训练');
});
setInterval(async () => {
  if (!liveMode || !currentTask() || livePending) return;
  livePending = true; const id = selectedTask;
  try { const data = await api(`/api/tasks/${id}/live`); if (data && id === selectedTask && liveMode) { replay = { ...data, route: currentTrack().route }; replayTaskId = id; replayFrame = replay.frames.length - 1; replayClock = replay.frames.at(-1)?.[0] || 0; renderReplayDetails(); drawReplay(); } }
  catch { /* Connection state is reported by the SSE channel. */ } finally { livePending = false; }
}, 1000);
new ResizeObserver(drawReplay).observe($('replay-canvas'));
requestAnimationFrame(animate);

function openSettings() {
  if (!state) return;
  const s = state.settings; $('api-url').value = s.baseUrl; $('api-model').value = s.model; $('api-key').value = '';
  $('api-key').placeholder = s.hasKey ? '已保存，留空保持不变' : '输入你的 API Key';
  $('key-status').textContent = s.keyFromEnvironment ? '使用环境变量中的 Key' : s.hasKey ? '✓ 已保存' : '未配置';
  $('clear-key').checked = false; $('clear-key').disabled = s.keyFromEnvironment;
  $('settings-message').textContent = ''; $('settings-dialog').showModal();
}
$('settings-open').addEventListener('click', openSettings);
$('settings-close').addEventListener('click', () => $('settings-dialog').close());
document.querySelectorAll('[data-provider]').forEach(b => b.addEventListener('click', () => {
  $('api-url').value = { deepseek: 'https://api.deepseek.com', openai: 'https://api.openai.com/v1', custom: '' }[b.dataset.provider];
  $('api-model').value = ''; $('api-model').focus();
}));
$('settings-form').addEventListener('submit', e => {
  e.preventDefault(); busy($('save-settings'), async () => {
    state.settings = await api('/api/settings', { baseUrl: $('api-url').value, model: $('api-model').value, apiKey: $('api-key').value, clearKey: $('clear-key').checked });
    $('api-key').value = ''; $('clear-key').checked = false; $('api-key').placeholder = state.settings.hasKey ? '已保存，留空保持不变' : '输入你的 API Key';
    $('key-status').textContent = state.settings.hasKey ? '✓ 已保存' : '未配置'; $('settings-message').classList.remove('error');
    $('settings-message').textContent = '设置已保存。可以测试连接。'; renderSettings();
  }, '保存中…');
});
$('test-api').addEventListener('click', () => busy($('test-api'), async () => {
  $('settings-message').textContent = '正在请求已保存的模型…'; $('settings-message').classList.remove('error');
  try { const result = await api('/api/settings/test', {}); $('settings-message').textContent = `✓ ${result.content}`; }
  catch (e) { $('settings-message').textContent = e.message; $('settings-message').classList.add('error'); throw e; }
}, '连接中…'));
$('coach-form').addEventListener('submit', e => {
  e.preventDefault(); const task = currentTask();
  if (!task) return toast('请先选择一个训练任务');
  if (!state.settings.hasKey) { openSettings(); return; }
  busy($('coach-submit'), async () => {
    $('coach-output').textContent = `正在分析「${task.name}」的训练统计…`;
    try { const result = await api(`/api/tasks/${task.id}/coach`, { question: $('coach-question').value }); $('coach-output').textContent = result.content; }
    catch (e) { $('coach-output').textContent = e.message; throw e; }
  }, '分析中…');
});

try {
  const health = await api('/api/health');
  if (health.online) {
    let token;
    try { token = localStorage.getItem('kartsim.multiplayer.session:' + location.origin); } catch {}
    if (token) {
      const response = await fetch(apiPath('/api/session'), { method: 'POST',
        headers: { 'X-Kart-AI': '1', Authorization: `Bearer ${token}` } });
      if (!response.ok) throw new Error((await response.json()).error);
    }
  }
  state = await api('/api/state');
  if (state.online) {
    $('environment-label').textContent = '自主驾驶 · 在线训练实验室';
    $('node-label').textContent = '云端训练节点';
    $('version-label').textContent = 'ONLINE / 01';
    $('storage-label').textContent = '独立训练环境 · 账号数据隔离';
    $('privacy-note').textContent = '配置只属于当前游戏账号。API Key 保存在服务器受限目录，不返回浏览器。线上支持公网 HTTPS 模型接口。';
    $('game-link').hidden = false;
  }
  $('vehicle').innerHTML = state.resources.vehicles.map(v => `<option value="${v.id}">${escape(v.name)}</option>`).join('');
  selectedTask = state.tasks.find(t => t.config.trackId === selectedTrack)?.id || null;
  render(); drawReplay(); setConnection(true);
  if (currentTask()?.hasReplay) loadReplay(currentTask(), 'latest', { autoplay: false, scroll: false }).catch(e => toast(e.message, true));
  const events = new EventSource(apiPath('/api/events'));
  events.onopen = async () => { setConnection(true); try { const fresh = await api('/api/state'); state.tasks = fresh.tasks; state.settings = fresh.settings; state.replays = fresh.replays; render(); } catch {} };
  events.onerror = () => setConnection(false);
  events.onmessage = e => { const event = JSON.parse(e.data); if (event.type === 'task') updateTask(event.task); };
} catch (e) { $('global-error').hidden = false; $('global-error').textContent = `无法加载训练台：${e.message}。${APP_BASE ? '登录游戏后，请返回此页刷新。' : '请确认本机服务正在运行。'}`; setConnection(false); if (APP_BASE) {
  $('game-link').hidden = false; $('login-panel').hidden = false; $('dashboard-page').hidden = true;
  $('environment-label').textContent = '自主驾驶 · 在线训练实验室';
  $('settings-open').disabled = true; document.querySelectorAll('.nav-item').forEach(button => button.disabled = true);
} }
