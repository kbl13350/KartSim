// The trained driver without torch: the arithmetic of Policy.act(deterministic=True) in webclone/rl/train.py on
// the numbers export_policy.py wrote. The AI page (live-driver.ts) and the command-line reference race
// (live-ref.ts) both use this file, so they press the same keys for the same observation.
// Supports:
//  - format: 1     (legacy sequential tanh MLP)
//  - format: "v17" (Pre-LN SiLU ResMLP + joint/factorized heads + histFrames)
//  - format: "v18" (Causal 1D-Conv temporal encoder + Pre-LN SiLU ResMLP + K-step Action Chunking + Temporal Ensembling)
import { encodeAction } from "./action-space";
import { REPEAT_SCHEMA, validateRepeatMetadata } from "./repeat-action";

export interface LinearSpec { rows: number; cols: number; w: string; b: string }
export interface ResProjSpec extends LinearSpec { lnW: string; lnB: string }
export interface ResBlockSpec { lnW: string; lnB: string; fc1: LinearSpec; fc2: LinearSpec }
export interface LayerNormSpec { w: string; b: string }
export interface CausalConvSpec { outCh: number; inCh: number; kernel: number; w: string; b: string; lnW: string; lnB: string }

export interface PolicyFile {
  actionSchema?: string;
  eventSchema?: string;
  repeatOrder?: number[][];
  ordinaryMode?: string;
  format: number | "v17" | "v18"; track: string; name: string; laps: number; seconds: number; source: string;
  /** physics ticks per decision, and the length of one tick, as in training */
  repeat: number; tickMs: number;
  /** Per-frame observation size (82, 160, or 176). Total network input is obsDim * (histFrames ?? 1). */
  obsDim: number;
  histFrames?: number;
  arch?: "mlp" | "resmlp" | "v18_chunk4";
  hidden?: number;
  convDim?: number;
  chunkSteps?: number;
  ensembleDecay?: number;
  actionMode?: "factorized" | "joint";
  lnEps?: number;
  heads: number[];
  /** base64 of little-endian 32-bit floats */
  mean: string; scale: string;
  /** Legacy format: 1 sequential tanh MLP layers */
  layers?: LinearSpec[];
  /** V18 format: "v18" 2-layer causal 1D-Conv temporal encoder */
  tconv?: { conv1: CausalConvSpec; conv2: CausalConvSpec };
  /** V17 / V18 Pre-LN ResMLP weights */
  inProj?: ResProjSpec;
  blocks?: ResBlockSpec[];
  outNorm?: LayerNormSpec;
  head?: LinearSpec;
}

interface LinearLayer { rows: number; cols: number; w: Float32Array; b: Float32Array; out: Float32Array }
interface ResBlock { lnW: Float32Array; lnB: Float32Array; fc1: LinearLayer; fc2: LinearLayer }
interface CausalConvLayer { outCh: number; inCh: number; kernel: number; w: Float32Array; b: Float32Array; lnW: Float32Array; lnB: Float32Array }

function floats(text: string): Float32Array {
  const binary = atob(text), bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return new Float32Array(bytes.buffer);
}

function loadLinear(spec: LinearSpec): LinearLayer {
  const w = floats(spec.w), b = floats(spec.b);
  if (w.length !== spec.rows * spec.cols || b.length !== spec.rows)
    throw new Error("driver file is damaged: linear layer dimensions do not match");
  return { rows: spec.rows, cols: spec.cols, w, b, out: new Float32Array(spec.rows) };
}

function loadCausalConv(spec: CausalConvSpec): CausalConvLayer {
  const w = floats(spec.w), b = floats(spec.b), lnW = floats(spec.lnW), lnB = floats(spec.lnB);
  if (w.length !== spec.outCh * spec.inCh * spec.kernel || b.length !== spec.outCh ||
      lnW.length !== spec.outCh || lnB.length !== spec.outCh)
    throw new Error("v18 driver file is damaged: causal conv dimensions do not match");
  return { outCh: spec.outCh, inCh: spec.inCh, kernel: spec.kernel, w, b, lnW, lnB };
}

function linearInto(src: Float32Array, dst: Float32Array, layer: LinearLayer): void {
  const { rows, cols, w, b } = layer;
  for (let r = 0, k = 0; r < rows; r++) {
    let sum = b[r]!;
    for (let c = 0; c < cols; c++, k++) sum += w[k]! * src[c]!;
    dst[r] = sum;
  }
}

function layerNormInto(src: Float32Array, dst: Float32Array, w: Float32Array, b: Float32Array, eps: number): void {
  const n = src.length;
  let mean = 0;
  for (let i = 0; i < n; i++) mean += src[i]!;
  mean /= n;
  let varSum = 0;
  for (let i = 0; i < n; i++) { const d = src[i]! - mean; varSum += d * d; }
  const invStd = 1 / Math.sqrt(varSum / n + eps);
  for (let i = 0; i < n; i++) dst[i] = (src[i]! - mean) * invStd * w[i]! + b[i]!;
}

function siluInplace(a: Float32Array): void {
  for (let i = 0; i < a.length; i++) {
    const v = a[i]!;
    a[i] = v / (1 + Math.exp(-v));
  }
}

/** Causal 1D-Conv at a single output timestep `tau` (left-padded by `kernel - 1` zeros) -> LayerNorm -> SiLU. */
function causalConvStep(
  seq: Float32Array, steps: number, tau: number, conv: CausalConvLayer,
  rawBuf: Float32Array, outBuf: Float32Array, outOffset: number, eps: number,
): void {
  const { outCh, inCh, kernel, w, b, lnW, lnB } = conv;
  const strideOc = inCh * kernel;
  for (let oc = 0; oc < outCh; oc++) {
    let sum = b[oc]!;
    const baseOc = oc * strideOc;
    for (let j = 0; j < kernel; j++) {
      const srcT = tau - (kernel - 1) + j;
      if (srcT < 0 || srcT >= steps) continue;
      const srcOff = srcT * inCh;
      for (let ic = 0; ic < inCh; ic++) {
        sum += w[baseOc + ic * kernel + j]! * seq[srcOff + ic]!;
      }
    }
    rawBuf[oc] = sum;
  }
  let mean = 0;
  for (let i = 0; i < outCh; i++) mean += rawBuf[i]!;
  mean /= outCh;
  let varSum = 0;
  for (let i = 0; i < outCh; i++) { const d = rawBuf[i]! - mean; varSum += d * d; }
  const invStd = 1 / Math.sqrt(varSum / outCh + eps);
  for (let i = 0; i < outCh; i++) {
    const v = (rawBuf[i]! - mean) * invStd * lnW[i]! + lnB[i]!;
    outBuf[outOffset + i] = v / (1 + Math.exp(-v));
  }
}

export class Policy {
  repeatChoice = 0;
  /** Decoded 5-head choice: steer (0 none, 1 left, 2 right, 3 both), accel (0 none/retap, 1 forward, 2 back), drift, booster, exceed. */
  readonly choice: number[] = [0, 0, 0, 0, 0];
  readonly obsDim: number;
  readonly histFrames: number;
  readonly inputDim: number;
  readonly chunkSteps: number;
  readonly ensembleDecay: number;
  readonly actionMode: "factorized" | "joint";
  readonly lastLogits: Float32Array;
  private readonly formatKind: "v1" | "v17" | "v18";
  private readonly perFrameNorm: boolean;
  private readonly mean: Float32Array;
  private readonly scale: Float32Array;
  private readonly input: Float32Array;
  private readonly lnEps: number;
  private readonly layers: LinearLayer[];
  private readonly conv1?: CausalConvLayer;
  private readonly conv2?: CausalConvLayer;
  private readonly seqBuf?: Float32Array;
  private readonly c1Raw?: Float32Array;
  private readonly c1Out?: Float32Array;
  private readonly c2Raw?: Float32Array;
  private readonly trunkIn?: Float32Array;
  private readonly inProj?: { lin: LinearLayer; lnW: Float32Array; lnB: Float32Array };
  private readonly blocks: ResBlock[];
  private readonly outNorm?: { w: Float32Array; b: Float32Array };
  private readonly head?: LinearLayer;
  private readonly hBuf?: Float32Array;
  private readonly tmpA?: Float32Array;
  private readonly tmpB?: Float32Array;
  private readonly ensWeights?: Float32Array;
  private readonly ensSum?: Float32Array;
  private readonly ensW?: Float32Array;
  private readonly rawChoice: number[];

  constructor(readonly file: PolicyFile) {
    if (file.actionSchema !== undefined) validateRepeatMetadata(file);
    if (file.format === "v18") this.formatKind = "v18";
    else if (file.format === "v17") this.formatKind = "v17";
    else if (file.format === 1) this.formatKind = "v1";
    else throw new Error(`driver file format ${file.format} is not known to this page`);

    this.obsDim = file.obsDim;
    this.histFrames = Math.max(1, Math.trunc(file.histFrames ?? 1));
    this.inputDim = this.obsDim * this.histFrames;
    this.chunkSteps = this.formatKind === "v18" ? Math.max(1, Math.trunc(file.chunkSteps ?? 4)) : 1;
    this.ensembleDecay = this.formatKind === "v18" ? Number(file.ensembleDecay ?? 0.65) : 0;
    this.actionMode = file.actionMode ?? (file.heads.length === 3 ? "joint" : "factorized");
    this.lnEps = file.lnEps ?? 1e-5;

    if (this.actionMode === "joint") {
      if (file.heads.length !== 3 || file.heads[0] !== 8 || ![4, 6].includes(file.heads[1]!) || file.heads[2] !== 2)
        throw new Error(`unsupported joint driver action heads ${file.heads}`);
    } else {
      if (file.actionSchema !== REPEAT_SCHEMA && (file.heads.length !== 5 || ![3, 4].includes(file.heads[0]!) || file.heads.slice(1).join() !== "3,2,2,2"))
        throw new Error(`unsupported driver action heads ${file.heads}`);
    }

    this.mean = floats(file.mean);
    this.scale = floats(file.scale);
    if (this.mean.length === this.inputDim && this.scale.length === this.inputDim) {
      this.perFrameNorm = false;
    } else if (this.mean.length === this.obsDim && this.scale.length === this.obsDim) {
      this.perFrameNorm = true;
    } else {
      throw new Error("driver file is damaged: mean/scale length does not match obsDim or obsDim * histFrames");
    }

    this.input = new Float32Array(this.inputDim);
    this.rawChoice = file.heads.map(() => 0);
    const logitsPerStep = file.heads.reduce((sum, size) => sum + size, 0);

    if (this.formatKind === "v1") {
      if (!file.layers?.length) throw new Error("driver file is damaged: missing layers");
      this.layers = file.layers.map(loadLinear);
      this.blocks = [];
      const outputs = this.layers[this.layers.length - 1]!.rows;
      if (this.layers[0]!.cols !== this.inputDim || outputs !== logitsPerStep)
        throw new Error("driver file is damaged: its sizes do not fit together");
      this.lastLogits = this.layers[this.layers.length - 1]!.out;
      return;
    }

    // Shared V17 / V18 Pre-LN ResMLP backbone
    if (!file.inProj || !file.head || !Array.isArray(file.blocks))
      throw new Error(`${this.formatKind} driver file is damaged: missing inProj, blocks, or head`);
    this.layers = [];
    let expectedInCols = this.inputDim;

    if (this.formatKind === "v18") {
      if (!file.tconv?.conv1 || !file.tconv?.conv2)
        throw new Error("v18 driver file is damaged: missing tconv.conv1 or tconv.conv2");
      this.conv1 = loadCausalConv(file.tconv.conv1);
      this.conv2 = loadCausalConv(file.tconv.conv2);
      if (this.conv1.inCh !== this.obsDim || this.conv2.inCh !== this.conv1.outCh)
        throw new Error("v18 driver file is damaged: tconv channel dimensions do not match");
      const convDim = this.conv2.outCh;
      this.seqBuf = new Float32Array(this.inputDim);
      this.c1Raw = new Float32Array(this.conv1.outCh);
      this.c1Out = new Float32Array(this.histFrames * this.conv1.outCh);
      this.c2Raw = new Float32Array(convDim);
      this.trunkIn = new Float32Array(this.obsDim + convDim);
      expectedInCols = this.obsDim + convDim;
    }

    const inLin = loadLinear(file.inProj);
    const hidden = inLin.rows;
    const inLnW = floats(file.inProj.lnW), inLnB = floats(file.inProj.lnB);
    if (inLin.cols !== expectedInCols || inLnW.length !== hidden || inLnB.length !== hidden)
      throw new Error(`${this.formatKind} driver file is damaged: inProj dimensions do not match`);
    this.inProj = { lin: inLin, lnW: inLnW, lnB: inLnB };

    this.blocks = file.blocks.map(spec => {
      const lnW = floats(spec.lnW), lnB = floats(spec.lnB);
      const fc1 = loadLinear(spec.fc1), fc2 = loadLinear(spec.fc2);
      if (lnW.length !== hidden || lnB.length !== hidden ||
          fc1.cols !== hidden || fc1.rows !== fc2.cols || fc2.rows !== hidden)
        throw new Error(`${this.formatKind} driver file is damaged: residual block dimensions do not match`);
      return { lnW, lnB, fc1, fc2 };
    });
    if (file.outNorm) {
      const w = floats(file.outNorm.w), b = floats(file.outNorm.b);
      if (w.length !== hidden || b.length !== hidden)
        throw new Error(`${this.formatKind} driver file is damaged: outNorm dimensions do not match`);
      this.outNorm = { w, b };
    }
    this.head = loadLinear(file.head);
    const expectedHeadRows = this.chunkSteps * logitsPerStep;
    if (this.head.cols !== hidden || this.head.rows !== expectedHeadRows)
      throw new Error(`${this.formatKind} driver file is damaged: head dimensions do not match`);

    this.hBuf = new Float32Array(hidden);
    this.tmpA = new Float32Array(hidden);
    const maxMid = this.blocks.reduce((m, blk) => Math.max(m, blk.fc1.rows), hidden);
    this.tmpB = new Float32Array(maxMid);

    if (this.formatKind === "v18") {
      this.ensWeights = new Float32Array(this.chunkSteps);
      for (let s = 0; s < this.chunkSteps; s++) this.ensWeights[s] = s === 0 ? 1 : Math.pow(this.ensembleDecay, s);
      this.ensSum = new Float32Array(this.chunkSteps * logitsPerStep);
      this.ensW = new Float32Array(this.chunkSteps);
      this.lastLogits = new Float32Array(logitsPerStep);
    } else {
      this.lastLogits = this.head.out;
    }
  }

  /** Clears receding-horizon temporal ensemble state at episode reset (no-op for v1/v17). */
  reset(): void {
    this.repeatChoice = 0;
    if (this.ensSum) this.ensSum.fill(0);
    if (this.ensW) this.ensW.fill(0);
  }

  private normalizeInput(obs: Float32Array): void {
    if (obs.length !== this.inputDim)
      throw new Error(`Policy expected ${this.inputDim} observation values, got ${obs.length}`);
    const x = this.input, f = Math.fround;
    if (this.perFrameNorm) {
      const d = this.obsDim;
      for (let i = 0; i < x.length; i++) {
        const mIdx = i % d;
        x[i] = Math.max(-8, Math.min(8, f(f(obs[i]! - this.mean[mIdx]!) / this.scale[mIdx]!)));
      }
    } else {
      for (let i = 0; i < x.length; i++) {
        x[i] = Math.max(-8, Math.min(8, f(f(obs[i]! - this.mean[i]!) / this.scale[i]!)));
      }
    }
  }

  /** Computes raw K-step chunk logits `[chunkSteps * logitsPerStep]` without mutating temporal ensemble state. */
  forwardChunk(obs: Float32Array): Float32Array {
    this.normalizeInput(obs);
    const x = this.input;
    if (this.formatKind === "v1") {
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
      return from;
    }

    const inProj = this.inProj!, h = this.hBuf!, tmpA = this.tmpA!, tmpB = this.tmpB!, eps = this.lnEps;
    let projSrc = x;
    if (this.formatKind === "v18") {
      const H = this.histFrames, F = this.obsDim, seq = this.seqBuf!, c1 = this.conv1!, c2 = this.conv2!;
      const c1Raw = this.c1Raw!, c1Out = this.c1Out!, c2Raw = this.c2Raw!, trunkIn = this.trunkIn!;
      // Reorder newest-first [t, t-1, ..., t-(H-1)] into chronological [t-(H-1), ..., t]
      for (let tau = 0; tau < H; tau++) {
        const srcSlot = (H - 1 - tau) * F;
        seq.set(x.subarray(srcSlot, srcSlot + F), tau * F);
      }
      // Causal conv1 across tau = 0..H-1
      for (let tau = 0; tau < H; tau++) {
        causalConvStep(seq, H, tau, c1, c1Raw, c1Out, tau * c1.outCh, eps);
      }
      // Build trunk_in = [x_cur (0..F-1), conv2(c1Out) @ tau = H-1 (F..F+C-1)]
      trunkIn.set(x.subarray(0, F), 0);
      causalConvStep(c1Out, H, H - 1, c2, c2Raw, trunkIn, F, eps);
      projSrc = trunkIn;
    }

    linearInto(projSrc, inProj.lin.out, inProj.lin);
    layerNormInto(inProj.lin.out, h, inProj.lnW, inProj.lnB, eps);
    siluInplace(h);
    for (const blk of this.blocks) {
      layerNormInto(h, tmpA, blk.lnW, blk.lnB, eps);
      const midOut = blk.fc1.rows === tmpB.length ? tmpB : blk.fc1.out;
      linearInto(tmpA, midOut, blk.fc1);
      siluInplace(midOut);
      linearInto(midOut, tmpA, blk.fc2);
      for (let i = 0; i < h.length; i++) h[i] = h[i]! + tmpA[i]!;
    }
    let headIn = h;
    if (this.outNorm) {
      layerNormInto(h, tmpA, this.outNorm.w, this.outNorm.b, eps);
      headIn = tmpA;
    }
    linearInto(headIn, this.head!.out, this.head!);
    return this.head!.out;
  }

  /** Computes current-step logits into this.lastLogits (updating TemporalEnsembleState for format="v18"). */
  forward(obs: Float32Array): Float32Array {
    const raw = this.forwardChunk(obs);
    if (this.formatKind !== "v18") return raw;

    const K = this.chunkSteps, L = this.lastLogits.length, out = this.lastLogits;
    const sumBuf = this.ensSum!, wBuf = this.ensW!, wStep = this.ensWeights!;
    if (this.ensembleDecay === 0 || K === 1) {
      sumBuf.fill(0); wBuf.fill(0);
      out.set(raw.subarray(0, L));
      return out;
    }
    for (let s = 0; s < K; s++) {
      const ws = wStep[s]!;
      const off = s * L;
      for (let l = 0; l < L; l++) sumBuf[off + l] = sumBuf[off + l]! + ws * raw[off + l]!;
      wBuf[s] = wBuf[s]! + ws;
    }
    const invW0 = 1 / wBuf[0]!;
    for (let l = 0; l < L; l++) out[l] = sumBuf[l]! * invW0;
    // Shift future queue left by 1
    sumBuf.copyWithin(0, L, K * L);
    sumBuf.fill(0, (K - 1) * L);
    wBuf.copyWithin(0, 1, K);
    wBuf[K - 1] = 0;
    return out;
  }

  /** Original action IDs 0..71, plus the both-direction chords 72..95. */
  act(obs: Float32Array): number {
    const logits = this.forward(obs);
    let offset = 0;
    for (let head = 0; head < this.rawChoice.length; head++) {
      const size = this.file.heads[head]!;
      let best = 0;
      for (let k = 1; k < size; k++) if (logits[offset + k]! > logits[offset + best]!) best = k;
      this.rawChoice[head] = best;
      offset += size;
    }
    if (this.actionMode === "joint") {
      const sd = this.rawChoice[0]!, ab = this.rawChoice[1]!, ex = this.rawChoice[2]!;
      this.choice[0] = sd & 3;
      this.choice[1] = this.file.heads[1] === 6 ? (ab % 3) : (ab & 1);
      this.choice[2] = sd >> 2;
      this.choice[3] = this.file.heads[1] === 6 ? Math.floor(ab / 3) : (ab >> 1);
      this.choice[4] = ex;
    } else {
      for (let i = 0; i < 5; i++) this.choice[i] = this.rawChoice[i]!;
    }
    this.repeatChoice = this.file.actionSchema === REPEAT_SCHEMA ? this.rawChoice[5]! : 0;
    return encodeAction(this.choice);
  }
}
