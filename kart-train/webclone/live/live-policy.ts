// The trained driver without torch: the arithmetic of Policy.act(deterministic=True) in webclone/rl/train.py on
// the numbers export_policy.py wrote. The AI page (live-driver.ts) and the command-line reference race
// (live-ref.ts) both use this file, so they press the same keys for the same observation.
import { encodeAction } from "./action-space";

export interface PolicyFile {
  format: number; track: string; name: string; laps: number; seconds: number; source: string;
  /** physics ticks per decision, and the length of one tick, as in training */
  repeat: number; tickMs: number;
  obsDim: number; heads: number[];
  /** base64 of little-endian 32-bit floats */
  mean: string; scale: string;
  layers: { rows: number; cols: number; w: string; b: string }[];
  /** 禁止 Link: the model was trained with the Link guard (bench/no-link.ts), and is driven with it. */
  noLink?: boolean;
}

function floats(text: string): Float32Array {
  const binary = atob(text), bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Float32Array(bytes.buffer);
}

export class Policy {
  /** Per head: steer (0 none, 1 left, 2 right, 3 both), accel (0 none, 1 forward, 2 back), drift, booster, exceed. */
  readonly choice: number[];
  private readonly mean: Float32Array;
  private readonly scale: Float32Array;
  private readonly input: Float32Array;
  private readonly layers: { rows: number; cols: number; w: Float32Array; b: Float32Array; out: Float32Array }[];

  constructor(readonly file: PolicyFile) {
    if (file.format !== 1) throw new Error(`driver file format ${file.format} is not known to this page`);
    if (file.heads.length !== 5 || ![3, 4].includes(file.heads[0]!) || file.heads.slice(1).join() !== "3,2,2,2")
      throw new Error(`unsupported driver action heads ${file.heads}`);
    this.mean = floats(file.mean); this.scale = floats(file.scale);
    this.input = new Float32Array(file.obsDim);
    this.layers = file.layers.map(layer => ({ rows: layer.rows, cols: layer.cols, w: floats(layer.w), b: floats(layer.b),
      out: new Float32Array(layer.rows) }));
    this.choice = file.heads.map(() => 0);
    const outputs = this.layers[this.layers.length - 1]!.rows;
    if (this.mean.length !== file.obsDim || this.scale.length !== file.obsDim || this.layers[0]!.cols !== file.obsDim ||
        outputs !== file.heads.reduce((sum, size) => sum + size, 0) ||
        this.layers.some(layer => layer.w.length !== layer.rows * layer.cols || layer.b.length !== layer.rows))
      throw new Error("driver file is damaged: its sizes do not fit together");
  }

  /** Original action IDs 0..71, plus the both-direction chords 72..95. */
  act(obs: Float32Array): number {
    const x = this.input, f = Math.fround;
    for (let i = 0; i < x.length; i++) x[i] = Math.max(-8, Math.min(8, f(f(obs[i]! - this.mean[i]!) / this.scale[i]!)));
    let from = x;
    for (let index = 0; index < this.layers.length; index++) {
      const { rows, cols, w, b, out } = this.layers[index]!, last = index === this.layers.length - 1;
      for (let r = 0, k = 0; r < rows; r++) {
        let sum = b[r]!;
        for (let c = 0; c < cols; c++, k++) sum += w[k]! * from[c]!;
        out[r] = last ? sum : Math.tanh(sum);
      }
      from = out;
    }
    let offset = 0;
    for (let head = 0; head < this.choice.length; head++) {
      const size = this.file.heads[head]!;
      let best = 0;
      for (let k = 1; k < size; k++) if (from[offset + k]! > from[offset + best]!) best = k;
      this.choice[head] = best; offset += size;
    }
    return encodeAction(this.choice);
  }
}
