import { getReplay } from './replays.mjs';

/** Spatial trajectory guidance and reward; no invented labels for the unknown original keys. */
export class ReferencePath {
  constructor(config, start) {
    const dataset = getReplay(config.referenceId);
    if (dataset.trackId.toLowerCase() !== config.trackId.toLowerCase()) throw new Error('学习录像和训练赛道不一致');
    const player = dataset.players[config.referencePlayer];
    if (!player) throw new Error('录像中没有选择的车手');
    this.hash = `${dataset.hash}:${config.referencePlayer}`;
    this.name = player.name; this.points = []; this.length = 0;
    // Legacy KSV begins with an origin sentinel followed by the true start at time zero.
    // Last pose wins at duplicate timestamps, matching playback's effective start.
    const frames = [...new Map(player.frames.map(f => [f[0], f])).values()];
    for (const f of frames) {
      const p = { time: f[0], x: f[1], z: f[2], y: f[3], distance: this.length, speed: 0 };
      const prev = this.points.at(-1);
      if (prev) {
        const distance = Math.hypot(p.x - prev.x, p.z - prev.z, p.y - prev.y);
        if (distance < 0.5) continue; // Discard stationary countdown and duplicate frames.
        const dt = (p.time - prev.time) / 1000;
        if (dt <= 0 || distance > 100 || distance / dt > 180) throw new Error('录像有跳跃或异常速度，不能作为连续路线学习');
        p.speed = Math.min(150, distance / dt); this.length += distance; p.distance = this.length;
      }
      this.points.push(p);
    }
    if (this.length < 100 || this.points.length < 20) throw new Error('有效移动轨迹太短，至少需要 100 米');
    if (Math.hypot(this.points[0].x - start.x, this.points[0].z - start.z, this.points[0].y - start.y) > 80)
      throw new Error('录像起点与训练起点相距超过 80 米，不能直接学习这段录像');
    this.reset();
  }
  reset() { this.cursor = 0; this.current = null; }
  locate(position) {
    let best = null;
    // Keep chronological locality: crossing roads or a later lap must not jump the reference clock.
    for (let i = Math.max(0, this.cursor - 12); i < Math.min(this.points.length - 1, this.cursor + 80); i++) {
      const a = this.points[i], b = this.points[i + 1], dx = b.x - a.x, dz = b.z - a.z, dy = b.y - a.y;
      const t = Math.max(0, Math.min(1, ((position.x - a.x) * dx + (position.z - a.z) * dz + (position.y - a.y) * dy) / (dx * dx + dz * dz + dy * dy || 1)));
      const deviation = Math.hypot(position.x - a.x - dx * t, position.z - a.z - dz * t, position.y - a.y - dy * t);
      if (!best || deviation < best.deviation) best = { index: i, deviation, distance: a.distance + (b.distance - a.distance) * t, speed: b.speed };
    }
    this.cursor = best.index; this.current = best;
    return best;
  }
  ahead(meters) {
    if (!this.current || this.current.deviation > 50) return null;
    const distance = this.current.distance + meters;
    if (distance >= this.length) return null;
    for (let i = this.cursor; i < this.points.length - 1; i++) {
      const a = this.points[i], b = this.points[i + 1];
      if (b.distance >= distance) {
        const t = (distance - a.distance) / (b.distance - a.distance);
        return { x: a.x + (b.x - a.x) * t, z: a.z + (b.z - a.z) * t };
      }
    }
    return null;
  }
}
