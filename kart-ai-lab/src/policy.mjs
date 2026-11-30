import * as tf from '@tensorflow/tfjs';
import { ACTIONS, OBS_SIZE, guideAction } from './simulator.mjs';

export class Random {
  constructor(seed = 42) { this.state = seed >>> 0; }
  next() {
    this.state = (this.state + 0x6D2B79F5) >>> 0;
    let t = this.state; t = Math.imul(t ^ t >>> 15, t | 1);
    t ^= t + Math.imul(t ^ t >>> 7, t | 61);
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  }
}

export function computeGAE(samples, bootstrapValue, gamma = 0.99, lambda = 0.95) {
  const advantages = new Array(samples.length), returns = new Array(samples.length);
  let gae = 0, nextValue = bootstrapValue;
  for (let i = samples.length - 1; i >= 0; i--) {
    const s = samples[i];
    // Time-limit truncation bootstraps its final state but never crosses episode boundaries.
    const v = s.done ? (s.truncated ? s.terminalValue : 0) : nextValue;
    const delta = s.reward + gamma * v - s.value;
    gae = delta + gamma * lambda * (s.done ? 0 : 1) * gae;
    advantages[i] = gae; returns[i] = gae + s.value; nextValue = s.value;
  }
  return { advantages, returns };
}

let policySerial = 0;
export class Policy {
  constructor(config, checkpoint) {
    this.config = config; this.rng = new Random(config.seed);
    this.prefix = `p${policySerial++}_`;
    this.variables = [];
    const weights = checkpoint?.weights;
    const shapes = [[OBS_SIZE, 32], [32], [32, 32], [32], [32, ACTIONS.length], [ACTIONS.length], [32, 1], [1]];
    if (weights && (weights.length !== shapes.length || shapes.some((shape, i) =>
      JSON.stringify(weights[i]?.shape) !== JSON.stringify(shape) || !Array.isArray(weights[i]?.values) ||
      weights[i].values.length !== shape.reduce((a, b) => a * b, 1) ||
      weights[i].values.some(x => typeof x !== 'number' || !Number.isFinite(x)))))
      throw new Error('模型权重的尺寸或数值无效');
    this.variables = shapes.map((shape, i) => tf.tidy(() => {
      const initial = weights ? tf.tensor(weights[i].values, shape) :
        (i % 2 ? tf.zeros(shape) : tf.randomNormal(shape, 0, i === 4 ? 0.01 : Math.sqrt(1 / shape[0]), 'float32', config.seed + i));
      return tf.variable(initial, true, `${this.prefix}${i}`);
    }));
    if (checkpoint?.rngState !== undefined) this.rng.state = checkpoint.rngState >>> 0;
    this.optimizer = tf.train.adam(config.learningRate);
  }

  forward(xs, prior) {
    const [w1, b1, w2, b2, wa, ba, wv, bv] = this.variables;
    const h1 = xs.matMul(w1).add(b1).tanh();
    const h2 = h1.matMul(w2).add(b2).tanh();
    return { logits: h2.matMul(wa).add(ba).add(prior.mul(this.config.guidance)),
      value: h2.matMul(wv).add(bv).reshape([-1]) };
  }

  predict(observation, deterministic = false) {
    return tf.tidy(() => {
      const xs = tf.tensor2d([observation]);
      const prior = tf.oneHot(tf.tensor1d([guideAction(observation)], 'int32'), ACTIONS.length);
      const out = this.forward(xs, prior), probabilities = tf.softmax(out.logits).dataSync();
      let action = 0;
      if (deterministic) { for (let i = 1; i < probabilities.length; i++) if (probabilities[i] > probabilities[action]) action = i; }
      else {
        let choice = this.rng.next(); action = probabilities.length - 1;
        for (let i = 0; i < probabilities.length; i++) { choice -= probabilities[i]; if (choice <= 0) { action = i; break; } }
      }
      return { action, logProb: Math.log(Math.max(probabilities[action], 1e-10)), value: out.value.dataSync()[0] };
    });
  }

  update(samples, bootstrapValue) {
    const c = this.config, { advantages, returns } = computeGAE(samples, bootstrapValue, c.gamma, c.gaeLambda);
    const mean = advantages.reduce((a, b) => a + b, 0) / advantages.length;
    const std = Math.sqrt(advantages.reduce((s, a) => s + (a - mean) ** 2, 0) / advantages.length + 1e-8);
    const normalized = advantages.map(a => (a - mean) / std);
    const indices = samples.map((_, i) => i); let lossSum = 0, batches = 0;
    for (let epoch = 0; epoch < c.epochs; epoch++) {
      for (let i = indices.length - 1; i > 0; i--) { const j = Math.floor(this.rng.next() * (i + 1)); [indices[i], indices[j]] = [indices[j], indices[i]]; }
      for (let start = 0; start < indices.length; start += c.batchSize) {
        const ids = indices.slice(start, start + c.batchSize);
        const loss = tf.tidy(() => {
          const xs = tf.tensor2d(ids.map(i => samples[i].observation));
          const prior = tf.oneHot(tf.tensor1d(ids.map(i => guideAction(samples[i].observation)), 'int32'), ACTIONS.length);
          const actions = tf.oneHot(tf.tensor1d(ids.map(i => samples[i].action), 'int32'), ACTIONS.length);
          const oldLog = tf.tensor1d(ids.map(i => samples[i].logProb));
          const adv = tf.tensor1d(ids.map(i => normalized[i]));
          const ret = tf.tensor1d(ids.map(i => returns[i]));
          const { value, grads } = tf.variableGrads(() => {
            const out = this.forward(xs, prior);
            const logProbs = tf.logSoftmax(out.logits);
            const selected = logProbs.mul(actions).sum(1);
            const ratio = selected.sub(oldLog).exp();
            const policyLoss = tf.minimum(ratio.mul(adv), ratio.clipByValue(1 - c.clip, 1 + c.clip).mul(adv)).mean().neg();
            const valueLoss = out.value.sub(ret).square().mean().mul(0.5);
            const entropy = logProbs.exp().mul(logProbs).sum(1).mean().neg();
            return policyLoss.add(valueLoss).sub(entropy.mul(c.entropy));
          }, this.variables);
          const norm = tf.sqrt(tf.addN(Object.values(grads).map(g => g.square().sum())));
          const factor = tf.minimum(tf.scalar(1), tf.scalar(0.5).div(norm.add(1e-8)));
          this.optimizer.applyGradients(Object.fromEntries(Object.entries(grads).map(([n, g]) => [n, g.mul(factor)])));
          return value.dataSync()[0];
        });
        if (!Number.isFinite(loss)) throw new Error('训练损失出现非有限值，请降低学习率');
        lossSum += loss; batches++;
      }
    }
    return { loss: lossSum / batches, samples: samples.length };
  }

  async serialize() {
    const opt = await this.optimizer.getWeights();
    const optimizer = opt.map(w => ({ name: w.name.replace(this.prefix, 'policy_'), shape: w.tensor.shape, values: Array.from(w.tensor.dataSync()) }));
    // Adam owns its moment tensors; only the freshly allocated iteration scalar is ours.
    if (opt[0]?.name === 'iter') opt[0].tensor.dispose();
    return { format: 'kart-ai-policy-v1', rngState: this.rng.state,
      weights: this.variables.map(v => ({ shape: v.shape, values: Array.from(v.dataSync()) })), optimizer };
  }

  async restoreOptimizer(checkpoint) {
    if (!checkpoint?.optimizer?.length) return;
    const weights = checkpoint.optimizer.map(w => ({ name: w.name.replace('policy_', this.prefix),
      tensor: tf.tensor(w.values, w.shape, w.name === 'iter' ? 'int32' : 'float32') }));
    try { await this.optimizer.setWeights(weights); } finally { weights.forEach(w => w.tensor.dispose()); }
  }

  dispose() { this.variables.forEach(v => v.dispose()); this.optimizer.dispose(); }
}

export function assertCompatible(checkpoint, signature) {
  if (checkpoint?.format !== 'kart-ai-checkpoint-v1' || checkpoint.policy?.format !== 'kart-ai-policy-v1') throw new Error('不是支持的训练模型文件');
  const differences = Object.keys(signature).filter(k => JSON.stringify(checkpoint.signature?.[k]) !== JSON.stringify(signature[k]));
  if (differences.length) {
    throw new Error(`模型与当前环境不兼容：${differences.join('、') || '规则字段'}。请新建训练任务。`);
  }
  if (!Array.isArray(checkpoint.policy.weights) || checkpoint.policy.weights.length !== 8) throw new Error('模型缺少网络权重');
}

export function summarizeEvaluation(episodes) {
  const completed = episodes.filter(e => e.completed), times = completed.map(e => e.timeMs).sort((a, b) => a - b);
  const n = times.length;
  return { count: episodes.length, completed: n, completionRate: n / Math.max(episodes.length, 1),
    bestMs: n ? times[0] : null, medianMs: n ? (times[Math.floor((n - 1) / 2)] + times[Math.floor(n / 2)]) / 2 : null,
    collisions: episodes.reduce((s, e) => s + e.collisions, 0) / Math.max(episodes.length, 1),
    maxProgress: Math.max(0, ...episodes.map(e => e.progress)) };
}
