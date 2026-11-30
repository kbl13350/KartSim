import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, mkdirSync, readdirSync, existsSync } from 'node:fs';
import { KARTSIM, TRACK_IDS } from './config.mjs';
import { atomicJson, readJson } from './storage.mjs';
import { dataDirectory } from './user-context.mjs';

const load = file => import(pathToFileURL(path.join(KARTSIM, 'client/src', file)).href);
const [{ decodeReplayFile, replayCompression }, { encodeKsvFile }, { buildGhostKsvHeader }] = await Promise.all([
  load('timeattack/replay-file.ts'), load('game/ghost/ksv-codec.ts'), load('timeattack/ghost-ksv-export.ts'),
]);
export { decodeReplayFile };
export const REPLAY_LIMIT = 8 * 1024 * 1024;
export function replayDir(id) {
  if (!/^[a-f0-9]{24}$/.test(id)) throw new Error('无效录像编号');
  return path.join(dataDirectory(), 'replays', id);
}
export function getReplay(id) { return readJson(path.join(replayDir(id), 'dataset.json')); }
export function replayList() {
  const dir = path.join(dataDirectory(), 'replays');
  if (!existsSync(dir)) return [];
  return readdirSync(dir).filter(id => /^[a-f0-9]{24}$/.test(id)).flatMap(id => {
    try { return [readJson(path.join(dir, id, 'meta.json'))]; } catch { return []; }
  }).sort((a, b) => b.importedAt.localeCompare(a.importedAt));
}

/** KSV stores poses and visual status, never raw steering/throttle commands. */
export function decodeDataset(bytes, filename = 'replay.ksv') {
  const { recording: r, zCeiling } = decodeReplayFile(bytes);
  const hash = createHash('sha256').update(bytes).digest('hex');
  const trackId = TRACK_IDS.find(id => id.toLowerCase() === r.trackName.toLowerCase()) || r.trackName;
  const players = r.players.map((player, index) => {
    const frames = r.records[index].stamps.map(s => [s.time * 100, s.x / 10, -s.y / 10, s.z / 50 + 590,
      s.w / 10000, s.qx / 10000, s.qy / 10000, s.qz / 10000, s.status]);
    let distance = 0, maxSpeed = 0;
    for (let i = 1; i < frames.length; i++) {
      const a = frames[i - 1], b = frames[i], dt = (b[0] - a[0]) / 1000;
      const d = Math.hypot(b[1] - a[1], b[2] - a[2], b[3] - a[3]);
      if (dt > 0) { distance += d; maxSpeed = Math.max(maxSpeed, d / dt); }
    }
    return { index, name: player.playerName || `车手 ${index + 1}`, kart: player.equipment.kart,
      frameCount: frames.length, durationMs: frames.at(-1)[0], distance, maxSpeedKmh: maxSpeed * 3.6, frames };
  });
  return { format: 'kart-ai-trajectory-v1', id: hash.slice(0, 24), hash, filename: String(filename).slice(0, 200),
    importedAt: new Date().toISOString(), trackId, headerVersion: r.headerVersion, zCeiling, speed: r.speed ?? null,
    recordedBestMs: r.bestTimeMs, hasRawActions: false,
    note: '原始录像的空间轨迹与姿态。时间来自文件，成绩未验证；没有原始按键，不能当成按键监督数据。',
    columns: ['timeMs', 'x', 'z', 'y', 'w', 'qx', 'qy', 'qz', 'status'], players };
}

export function importReplay(bytes, filename) {
  const dataset = decodeDataset(bytes, filename), dir = replayDir(dataset.id);
  const metadata = { ...dataset, players: dataset.players.map(({ frames, ...p }) => p) };
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  // Retain the received file verbatim. Repacking is a separate explicit download.
  writeFileSync(path.join(dir, 'original.ksv'), bytes, { mode: 0o600 });
  atomicJson(path.join(dir, 'dataset.json'), dataset); atomicJson(path.join(dir, 'meta.json'), metadata);
  return metadata;
}

export function repackReplay(id) {
  const { recording, zCeiling } = decodeReplayFile(readFileSync(path.join(replayDir(id), 'original.ksv')));
  return encodeKsvFile(recording, zCeiling, replayCompression);
}

// Wire conversion follows KartSim's xD/By: XY * 10, altitude (Y - 590) * 50, quaternion * 10000.
export function encodePose(pose, timeMs, zCeiling = 1500) {
  const f = Math.fround, quant = value => Math.trunc(f(value));
  const bounded = (value, min, max) => Math.max(min, Math.min(max, f(value)));
  const [_, x, z, y, w, qx, qy, qz, status] = pose;
  if ([x, y, z, w, qx, qy, qz, timeMs].some(v => !Number.isFinite(v))) throw new Error('录像姿态不是有限数值');
  if (Math.abs(x) > 3000 || Math.abs(z) > 3000 || y < -10 || (zCeiling <= 1500 && y >= 1245.36))
    throw new Error('实际轨迹超出原生 KSV 坐标范围，无法无损封装');
  return { time: Math.trunc(timeMs / 100), x: quant(bounded(x, -3000, 3000) * 10),
    y: quant(bounded(-z, -3000, 3000) * 10), z: quant(f(bounded(y, -10, zCeiling) - 590) * 50),
    w: quant(f(w) * 10000), qx: quant(f(qx) * 10000), qy: quant(f(qy) * 10000), qz: quant(f(qz) * 10000), status: status & 65535 };
}

/** Encode only actual simulated poses. Add the viewer's seven-second countdown. */
export function exportSimulationKsv(replay) {
  if (!replay.poses?.length) throw new Error('这份旧录像没有保存姿态，请重新运行评估');
  const poses = replay.poses, stamps = [], ceiling = replay.signature.trackId.toLowerCase() === 'transformer_r02' ? 3000 : 1500;
  let cursor = 0;
  for (let t = 0; t <= Math.ceil((poses.at(-1)[0] + 7000) / 100) * 100; t += 100) {
    const elapsed = Math.max(0, t - 7000);
    while (cursor + 1 < poses.length && poses[cursor + 1][0] <= elapsed) cursor++;
    const a = poses[cursor], b = poses[Math.min(cursor + 1, poses.length - 1)];
    const fraction = Math.min(1, (elapsed - a[0]) / (b[0] - a[0] || 1));
    const pose = a.map((value, i) => i > 0 && i < 8 ? value + (b[i] - value) * fraction : value);
    // Match quaternion hemisphere before normalized linear interpolation.
    const dot = a.slice(4, 8).reduce((sum, value, i) => sum + value * b[i + 4], 0);
    for (let i = 4; i < 8; i++) pose[i] = a[i] + ((dot < 0 ? -b[i] : b[i]) - a[i]) * fraction;
    const norm = Math.hypot(...pose.slice(4, 8)) || 1;
    for (let i = 4; i < 8; i++) pose[i] /= norm;
    stamps.push(encodePose(pose, t, ceiling));
  }
  const header = buildGhostKsvHeader({ frames: [], metadata: { trackId: replay.signature.trackId, speed: 7,
    summary: { elapsedMs: replay.result.completed ? replay.result.timeMs : 0 },
    equipment: { playerName: replay.result.completed ? 'AI 模拟训练' : 'AI 模拟训练（未完赛）',
      character: 1, kart: replay.signature.vehicleId, plate: 0, goggle: 0, balloon: 0, headBand: 0, handGearL: 0,
      plateText: '', startSlot: 0 } } }, { stamps });
  header.recordTitle = 'Kart AI Lab · 本地模拟';
  header.description = `AI simulation; rules=${replay.signature.rules}; completed=${replay.result.completed}; laps=${replay.signature.laps}`;
  return encodeKsvFile(header, ceiling, replayCompression);
}
