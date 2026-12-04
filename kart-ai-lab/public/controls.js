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

// 指法标准（仓库根目录 FINGERING_STANDARD.md）：同一份操作记录，写成每个 16 ms 物理帧的按键事件。
// 游戏的 AI 榜读的就是这一种文件。
const FINGERING_TICK_MS = 16, FINGERING_MAX_TICKS = 37500;
// 同一帧里按键变化的下发顺序（指法标准“时间轴”一节）；数字是游戏的 DrivingAction 编号。
const FINGERING_KEYS = [['forward', 2], ['reverse', 3], ['left', 0], ['right', 1], ['drift', 4]];

export function fingeringDocument(replay, context = {}) {
  const document = controlDocument(replay, context);
  const { trackId, vehicleId, laps } = replay.signature || {};
  if (typeof trackId !== 'string' || !/^[A-Za-z0-9_]{1,64}$/.test(trackId) || !Number.isInteger(vehicleId) ||
      vehicleId < 0 || vehicleId > 65535 || !Number.isInteger(laps) || laps < 1 || laps > 9)
    throw new Error('这份回放缺少赛道、车型或圈数，无法导出指法。');
  if (document.durationMs % FINGERING_TICK_MS || document.operations.some(o => o.startMs % FINGERING_TICK_MS))
    throw new Error('按键记录没有对齐 16 毫秒物理帧，无法导出指法。');
  const count = document.durationMs / FINGERING_TICK_MS;
  if (count > FINGERING_MAX_TICKS) throw new Error('这一局超过 10 分钟，超出指法标准的长度。');
  const ticks = Array.from({ length: count }, (_, tick) => ({ tick, timeMs: tick * FINGERING_TICK_MS, edges: [] }));
  let held = { forward: false, reverse: false, left: false, right: false, drift: false };
  for (const o of document.operations) {
    const edges = ticks[o.startMs / FINGERING_TICK_MS].edges;
    const next = { forward: !!o.forward, reverse: !!o.reverse, left: o.steer < 0, right: o.steer > 0, drift: !!o.drift };
    // 模拟器在按住漂移时换方向会重新起漂：先松开漂移键，换好方向键后再按下。
    if (held.drift && next.drift && (held.left !== next.left || held.right !== next.right)) {
      edges.push({ action: 4, down: false }); held = { ...held, drift: false };
    }
    for (const [key, action] of FINGERING_KEYS) if (held[key] !== next[key]) edges.push({ action, down: next[key] });
    // 每次决策的氮气请求是一次按键：同一帧内按下再松开，连续请求逐次保留。
    if (o.boostRequested) edges.push({ action: 5, down: true }, { action: 5, down: false });
    held = next;
  }
  return { format: 'kart-ai-live-trajectory-v1', source: 'kart-ai-lab', exportedAt: new Date().toISOString(),
    conversion: { sourceConfiguration: { track: trackId, kart: vehicleId, region: '国服', speed: 7,
      resourceVersion: 'p3553', personalNitro: true, startSlot: 0 },
      from: document.format, taskId: context.taskId ?? null, replayKind: context.replayKind ?? null,
      startOffset: document.startOffset, operations: document.operations.length },
    race: { trackId, kart: { itemId: vehicleId }, laps, notes: [
      '按键由 Kart AI Lab 的模拟决策换算而来：每次决策的逻辑键位写成按键事件，氮气请求写成一次按下再松开。',
      'Kart AI Lab 使用简化规则（统一碰撞尺寸、没有起步倒计时、起点可横向偏移），同样的按键在游戏里跑出的走线和成绩会不同，成绩以游戏 AI 榜实跑为准。'] },
    timing: { tickMs: FINGERING_TICK_MS, repeat: 4, decisionMs: 64, actionGranularity: 'per-physics-tick' },
    ticks };
}
