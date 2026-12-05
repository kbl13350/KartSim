// The simulation/viewer boundary. Keep native physics and rendering out of this module.
export const FORMAT = 'kart-race';
export const VERSION = 1;
// The merged KSV start slot is a one-byte field, so 256 is the file-format
// ceiling rather than the old eight-racer game-client limit.
export const MAX_PARTICIPANTS = 256;
export const COLUMNS = Object.freeze(('x,y,z,rightX,rightY,rightZ,upX,upY,upZ,forwardX,forwardY,forwardZ,' +
  'kmh,distance,lap,wall,boost,vx,vy,vz,steering,motorcyclePresentation,wheel0,wheel1,wheel2,wheel3,' +
  'rawSteer,tireTransient,boosterState,forwardSpeed,instantAccelerationActive,landingSequence,collisionSequence,' +
  'collisionStrength,visualScaleMode,dualMode,scaleX,scaleY,scaleZ,draftCharging,draftCharge,draftBurst,' +
  'draftMultiplier,draftCount,draftCooldownMs,drifting,dualBoosterState,landingShockStrength').split(','));
export const S = Object.freeze(Object.fromEntries(COLUMNS.map((name, index) => [name, index])));
export const CONTINUOUS = new Set(COLUMNS.flatMap((_, i) => i < 14 || (i >= 17 && i <= 25) ||
  i === S.forwardSpeed || (i >= S.scaleX && i <= S.scaleZ) ? [i] : []));

/** Optional recorded driving input. Bit i of a mask is INPUT_KEYS[i]. */
export const INPUT_KEYS = Object.freeze(['up', 'down', 'left', 'right', 'drift', 'boost', 'exceed']);
export const keyMask = keys => INPUT_KEYS.reduce((mask, key, bit) => keys?.[key] ? mask | 1 << bit : mask, 0);

/** One racer's held keys as a change list: [tick, mask] holds from that physics tick until the next entry. */
export class InputRecorder {
  changes = [];
  held = 0;
  /** Call once per physics tick (or once per decision), in order, with the keys held during it. */
  hold(tick, mask) {
    if (mask === this.held) return;
    this.held = mask;
    this.changes.push([tick, mask]);
  }
}

const integer = (v, min = 0) => Number.isSafeInteger(v) && v >= min;
const positive = v => Number.isFinite(v) && v > 0;
const fail = text => { throw Error(`比赛数据无效：${text}`); };
const requireValue = (condition, text) => { if (!condition) fail(text); };

export function trackAssetPath(trackId) {
  const reverse = /_rvs$/i.test(trackId);
  return `track_/${reverse ? trackId.slice(0, -4) : trackId}/${reverse ? 'track_rvs.1s' : 'track.1s'}`;
}

/** One compatibility boundary for the original 48-column experiment files. */
export function importLegacyReplay(old) {
  requireValue(old?.track === 'village_R01' && old.replay?.sampleMs === 32 && old.tickMs === 16,
    '旧回放需要 village_R01、16 ms 物理步长和 32 ms 采样');
  requireValue(old.replay.columns === COLUMNS.join(','), '旧回放缺少完整的 48 列状态，请重新生成');
  return {
    format: FORMAT, version: VERSION,
    metadata: { track: { id: old.track, name: '城镇高速公路', asset: trackAssetPath(old.track) },
      laps: 2, tickMs: old.tickMs, ticks: old.ticks, presentationOffsetMs: 10480,
      kart: { id: old.kart ?? 0, name: '练习用卡丁车 V1', chargeBoostBySpeed: old.audio?.chargeBoostBySpeed ?? 350 },
      rules: { collisions: !!old.collisions, slipstream: { enabled: !!old.slipstream?.enabled,
        chargeMs: old.slipstream?.chargeMs ?? 2500, cooldownMs: old.slipstream?.cooldownMs ?? 3000 } } },
    participants: Array.from({ length: 8 }, (_, slot) => ({ slot, id: `ai-${slot + 1}`, name: `AI ${slot + 1}`,
      model: { source: old.driver ?? '', sha256: old.sources?.driverSha256 ?? '' } })),
    state: { columns: [...COLUMNS] },
    frames: old.replay.frames.map((cars, i) => ({ tick: Math.min(old.ticks, i * 2), cars })),
    standings: old.standings,
    events: (old.slipstream?.events ?? []).map(event => ({ type: 'slipstream-burst', slot: event.slot,
      timeMs: event.raceMs })),
    provenance: { ...old.sources, importedFrom: 'race-probe-legacy' },
    statistics: { contacts: old.contacts, wallSeconds: old.wallSeconds },
  };
}

/** Validate once on ingestion, never in the animation loop. Unknown versions fail closed. */
export function readRace(input) {
  const race = input?.format === undefined ? importLegacyReplay(input) : input;
  requireValue(race.format === FORMAT && race.version === VERSION, '不支持的格式或版本');
  const meta = race.metadata;
  const expectedAsset = trackAssetPath(meta?.track?.id ?? '');
  const legacyReverseAsset = `track_/${meta?.track?.id ?? ''}/track.1s`;
  requireValue(meta && /^[a-z0-9_-]+$/i.test(meta.track?.id ?? '') &&
    (meta.track.asset === expectedAsset || meta.track.asset === legacyReverseAsset) &&
    typeof meta.track.name === 'string', '赛道信息');
  requireValue(integer(meta.laps, 1) && positive(meta.tickMs) && integer(meta.ticks, 1) &&
    Number.isFinite(meta.presentationOffsetMs), '圈数或时钟');
  requireValue(integer(meta.kart?.id) && typeof meta.kart.name === 'string' &&
    Number.isFinite(meta.kart.chargeBoostBySpeed), '车型信息');
  requireValue(meta.audio === undefined || typeof meta.audio?.collisionEvents === 'boolean', '声音事件能力');
  requireValue(typeof meta.rules?.collisions === 'boolean' && typeof meta.rules.slipstream?.enabled === 'boolean' &&
    positive(meta.rules.slipstream.chargeMs) && positive(meta.rules.slipstream.cooldownMs), '比赛规则');
  requireValue(meta.rules.catchup === undefined || typeof meta.rules.catchup === 'boolean', '落后补偿开关');
  const roster = race.participants;
  requireValue(Array.isArray(roster) && roster.length >= 1 && roster.length <= MAX_PARTICIPANTS,
    `支持 1–${MAX_PARTICIPANTS} 个选手`);
  const ids = new Set();
  roster.forEach((racer, slot) => {
    requireValue(racer.slot === slot && typeof racer.id === 'string' && racer.id.length > 0 && !ids.has(racer.id) &&
      typeof racer.name === 'string' && racer.name.trim().length > 0 && racer.name.length <= 64, '选手 ID、名字或顺序');
    ids.add(racer.id);
  });
  requireValue(Array.isArray(race.state?.columns) && race.state.columns.length === COLUMNS.length &&
    race.state.columns.every((column, i) => column === COLUMNS[i]), '状态列定义');
  requireValue(Array.isArray(race.frames) && race.frames.length >= 2, '缺少比赛帧');
  let last = -1;
  for (const frame of race.frames) {
    requireValue(integer(frame.tick) && frame.tick > last && frame.tick <= meta.ticks, '帧时间必须严格递增');
    last = frame.tick;
    requireValue(Array.isArray(frame.cars) && frame.cars.length === roster.length && frame.cars.every(row =>
      Array.isArray(row) && row.length === COLUMNS.length && row.every(Number.isFinite)), '帧选手数量或状态值');
    requireValue(frame.catchup === undefined || (meta.rules.catchup === true && Array.isArray(frame.catchup) &&
      frame.catchup.length === roster.length && frame.catchup.every(state => state &&
        Number.isFinite(state.gap) && state.gap >= 0 && Number.isFinite(state.drag) &&
        state.drag >= Math.fround(.85) && state.drag <= 1 && Number.isFinite(state.steering) &&
        state.steering >= Math.fround(.95) && state.steering <= 1)), '帧落后补偿状态');
  }
  requireValue(race.frames[0].tick === 0 && last === meta.ticks, '帧必须覆盖比赛起点和终点');
  // Recordings made before key capture, and KSV imports, simply have no `inputs`.
  if (race.inputs !== undefined) {
    const inputs = race.inputs;
    requireValue(Array.isArray(inputs?.keys) && inputs.keys.length === INPUT_KEYS.length &&
      inputs.keys.every((key, i) => key === INPUT_KEYS[i]) && Array.isArray(inputs.slots) &&
      inputs.slots.length === roster.length, '按键记录定义');
    for (const record of inputs.slots) {
      if (record === null) continue; // This racer's keys were not recorded.
      requireValue(record && (record.repeat === undefined || integer(record.repeat, 1)) &&
        Array.isArray(record.changes), '按键记录');
      let tick = -1;
      for (const change of record.changes) {
        requireValue(Array.isArray(change) && change.length === 2 && integer(change[0]) && change[0] > tick &&
          change[0] <= meta.ticks && integer(change[1]) && change[1] < 1 << INPUT_KEYS.length, '按键记录的时间或键位');
        tick = change[0];
      }
    }
  }
  const slots = new Set();
  requireValue(Array.isArray(race.standings) && race.standings.length === roster.length, '缺少选手结果');
  const outcomes = ['finished', 'fell', 'stuck', 'timeout'];
  race.standings.forEach((row, i) => {
    requireValue(integer(row.slot) && row.slot < roster.length && !slots.has(row.slot) && row.rank === i + 1 &&
      outcomes.includes(row.outcome) && (row.outcome === 'finished' ? Number.isFinite(row.raceMs) && row.raceMs >= 0 &&
        row.raceMs <= meta.ticks * meta.tickMs : row.raceMs === null), '结果顺序或完赛时间');
    slots.add(row.slot);
  });
  requireValue(Array.isArray(race.events) && race.events.every(event =>
    (event.type === 'slipstream-burst' || (event.type === 'collision' &&
      ['wall', 'kart'].includes(event.kind) && positive(event.strength))) &&
    integer(event.slot) && event.slot < roster.length && Number.isFinite(event.timeMs) &&
    event.timeMs >= 0 && event.timeMs <= meta.ticks * meta.tickMs), '事件');
  return race;
}
