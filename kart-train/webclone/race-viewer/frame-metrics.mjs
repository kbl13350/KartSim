/** Opt-in timings. Publish a bounded recent window without logging in the render loop. */
export class FrameMetrics {
  constructor(output) { this.output = output; this.samples = []; this.published = 0; }
  begin(now) {
    this.sample = { interval: this.previous === undefined ? 0 : now - this.previous };
    this.previous = now; this.started = this.marked = performance.now();
  }
  mark(name) {
    const now = performance.now(); this.sample[name] = now - this.marked; this.marked = now;
  }
  measure(name, action) {
    const start = performance.now(); action();
    this.sample[name] = (this.sample[name] ?? 0) + performance.now() - start;
  }
  end(detail) {
    this.sample.cpu = performance.now() - this.started;
    this.samples.push(this.sample);
    if (this.samples.length > 300) this.samples.shift();
    if (detail.playing && this.previous - this.published < 1000) return;
    this.published = this.previous;
    const samples = this.samples.filter(row => row.interval > 0 && row.interval < 1000);
    if (!samples.length) return;
    const metrics = {};
    for (const key of Object.keys(this.sample)) {
      const values = samples.map(row => row[key] ?? 0).sort((a, b) => a - b);
      metrics[key] = { mean: values.reduce((a, b) => a + b, 0) / values.length,
        p50: values[Math.floor(values.length * .5)], p95: values[Math.floor(values.length * .95)] };
    }
    this.output.textContent = JSON.stringify({ frames: samples.length,
      fps: 1000 / metrics.interval.mean, over50ms: samples.filter(row => row.interval > 50).length,
      ...detail, timings: metrics });
  }
}
