// Shared by the browser and HTTP exports. Timestamps are simulation time from start,
// not wall time and not the seven-second countdown inserted into a KSV file.
export const KEY_LABELS = Object.freeze({ ArrowUp: '↑ 油门', ArrowDown: '↓ 刹车',
  ArrowLeft: '← 左转', ArrowRight: '→ 右转', ShiftLeft: 'Shift 漂移', ControlLeft: 'Ctrl 氮气' });

export function actionKeys(action) {
  if (!action) return [];
  return [action.forward && 'ArrowUp', action.reverse && 'ArrowDown',
    action.steer < 0 && 'ArrowLeft', action.steer > 0 && 'ArrowRight',
    action.drift && 'ShiftLeft', action.boost && 'ControlLeft'].filter(Boolean);
}

export function actionIndexAt(samples, timeMs) {
  let lo = 0, hi = samples.length;
  while (lo < hi) { const mid = (lo + hi) >>> 1; if (samples[mid][0] <= timeMs) lo = mid + 1; else hi = mid; }
  const index = lo - 1;
  return index >= 0 && timeMs < samples[index][1] ? index : -1;
}

export function controlDocument(replay, context = {}) {
  const trace = replay?.controls;
  if (trace?.format !== 'kart-ai-controls-v1' || !trace.complete || !trace.samples.length)
    throw new Error('这份回放没有完整按键记录。请点击「模型试跑」生成新的跑图结果与操作记录。');
  const commandsByTime = new Map();
  for (const c of trace.commands) {
    if (!commandsByTime.has(c.timeMs)) commandsByTime.set(c.timeMs, []);
    const { timeMs, ...command } = c;
    commandsByTime.get(timeMs).push(command);
  }
  let end = 0;
  const operations = trace.samples.map(([startMs, endMs, actionId], index) => {
    const a = trace.definitions[actionId];
    if (!a || startMs !== end || endMs <= startMs || !Number.isFinite(endMs))
      throw new Error('按键记录的时间轴不完整，无法导出。');
    end = endMs;
    return { index, startMs, endMs, durationMs: endMs - startMs, actionId,
      action: a.name, keys: actionKeys(a), forward: a.forward, reverse: a.reverse,
      steer: a.steer, drift: a.drift, boostRequested: a.boost,
      commands: commandsByTime.get(startMs) || [] };
  });
  if (end !== replay.result.timeMs) throw new Error('按键记录与回放时长不一致，无法导出。');
  return { format: 'kart-ai-actions-v1', source: trace.source, ...context,
    signature: replay.signature, run: replay.run || null, result: replay.result,
    durationMs: end, startOffset: trace.startOffset, keyMapping: KEY_LABELS,
    note: 'AI 实际模拟决策。按键为默认键位的逻辑映射；氮气表示尝试使用，不保证成功。区间为 [startMs, endMs)，零点为起跑，不含 KSV 的 7000ms 倒计时。commands 保留实际发送的驾驶指令。',
    operations };
}

export function controlsCsv(document) {
  const columns = ['index', 'startMs', 'endMs', 'durationMs', 'actionId', 'action', 'keys',
    'forward', 'reverse', 'steer', 'drift', 'boostRequested', 'commands'];
  const quote = value => `"${String(value).replaceAll('"', '""')}"`;
  return '\uFEFF' + columns.join(',') + '\r\n' + document.operations.map(row =>
    columns.map(key => quote(key === 'keys' ? row.keys.join('+') : key === 'commands' ? JSON.stringify(row.commands) : row[key])).join(',')
  ).join('\r\n') + '\r\n';
}
