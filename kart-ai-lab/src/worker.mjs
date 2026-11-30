import { parentPort, workerData } from 'node:worker_threads';
import path from 'node:path';
import { appendFileSync } from 'node:fs';
import { setImmediate as yieldLoop } from 'node:timers/promises';
import { createRecordedEnvironment } from './recording.mjs';
import { Policy, assertCompatible, summarizeEvaluation } from './policy.mjs';
import { atomicJson, readJson, taskDir } from './storage.mjs';

let command = null;
parentPort.on('message', msg => { if (['pause', 'stop'].includes(msg.type)) command = msg.type; });
const send = data => parentPort.postMessage(data);
const { task, checkpointFile } = workerData;
const dir = taskDir(task.id), c = task.config;
let policy;
try {
  const env = await createRecordedEnvironment(c);
  const checkpoint = checkpointFile ? readJson(checkpointFile) : null;
  if (checkpoint) assertCompatible(checkpoint, env.signature);
  policy = new Policy(c, checkpoint?.policy);
  await policy.restoreOptimizer(checkpoint?.policy);
  // Resuming the same task keeps counters. A child task starts its own budget.
  const progress = checkpoint?.taskId === task.id ? checkpoint.progress : task;
  let steps = progress.steps || 0, iteration = progress.iteration || 0, episodes = progress.episodes || 0;
  let bestMs = progress.bestMs ?? null, history = progress.history || [], evaluation = progress.evaluation || null;
  let trainedMs = progress.trainedMs || 0, lastTick = Date.now(), lastEmit = 0;
  let observation = env.reset();
  let lastResult = progress.lastResult || null;
  const stats = () => ({ steps, iteration, episodes, bestMs, history, evaluation, trainedMs, lastResult });
  const recorded = (environment, phase) => ({ ...environment.replay(), run: {
    phase, checkpoint: 'latest', trainingSteps: steps, iteration, recordedAt: new Date().toISOString() } });
  const elapsedTick = () => { const now = Date.now(); trainedMs += now - lastTick; lastTick = now; };
  async function save(kind = 'latest') {
    elapsedTick();
    atomicJson(path.join(dir, `${kind}.json`), { format: 'kart-ai-checkpoint-v1',
      taskId: task.id, savedAt: new Date().toISOString(), signature: env.signature, config: c,
      progress: stats(), policy: await policy.serialize() });
  }
  async function emit(status = 'running', message = '正在采集驾驶经验') {
    elapsedTick(); send({ type: 'progress', patch: { ...stats(), status, message,
      stepsPerSecond: steps / Math.max(trainedMs / 1000, 1), signature: env.signature },
      live: { ...env.replay(false), frames: env.frames.slice(-300), route: undefined } });
    lastEmit = Date.now(); await yieldLoop();
  }
  await emit();
  while (steps < c.totalSteps && !command) {
    const rollout = [];
    while (rollout.length < c.rolloutSteps && steps < c.totalSteps && !command) {
      const decision = policy.predict(observation);
      const transition = env.step(decision.action);
      rollout.push({ observation, ...decision, reward: transition.reward, done: transition.done,
        truncated: transition.truncated, terminalValue: transition.truncated ? policy.predict(transition.observation, true).value : 0 });
      observation = transition.observation; steps++;
      if (transition.done) {
        episodes++; lastResult = transition.result;
        appendFileSync(path.join(dir, 'episodes.jsonl'), JSON.stringify({ at: new Date().toISOString(), kind: 'train', steps, ...lastResult }) + '\n');
        atomicJson(path.join(dir, 'latest-replay.json'), recorded(env, 'training'));
        observation = env.reset((policy.rng.next() - 0.5) * 0.8);
      }
      if (Date.now() - lastEmit > 800) await emit();
      else if (steps % 16 === 0) await yieldLoop();
    }
    if (rollout.length) {
      const metrics = policy.update(rollout, policy.predict(observation, true).value); iteration++;
      history.push({ iteration, steps, loss: metrics.loss, reward: rollout.reduce((s, r) => s + r.reward, 0) / rollout.length,
        bestMs, completionRate: evaluation?.completionRate ?? null, medianMs: evaluation?.medianMs ?? null });
      if (history.length > 2000) history = history.filter((_, i) => i % 2 === 0 || i > history.length - 500);
      await save(); await emit('running', 'PPO 参数已更新，检查点已保存');
    }
    if (!command && (iteration % c.evaluationEvery === 0 || steps >= c.totalSteps)) {
      const results = [], evalEnv = await createRecordedEnvironment(c);
      let fastestReplay = null;
      await emit('evaluating', `正在整场评估：共 ${c.evaluationEpisodes} 局`);
      for (let n = 0; n < c.evaluationEpisodes && !command; n++) {
        let obs = evalEnv.reset(c.evaluationEpisodes === 1 ? 0 : (n / (c.evaluationEpisodes - 1) - 0.5) * 0.8);
        while (!evalEnv.done && !command) {
          obs = evalEnv.step(policy.predict(obs, true).action).observation;
          if (evalEnv.steps % 32 === 0) await yieldLoop();
          if (Date.now() - lastEmit > 1000) {
            elapsedTick(); send({ type: 'progress', patch: { ...stats(), status: 'evaluating', message: `整场评估 ${n + 1}/${c.evaluationEpisodes}` },
              live: { ...evalEnv.replay(false), route: undefined, frames: evalEnv.frames.slice(-300) } }); lastEmit = Date.now();
          }
        }
        if (command) break;
        const result = evalEnv.result(); results.push(result);
        const evaluationReplay = recorded(evalEnv, 'evaluation');
        if (result.completed && (!fastestReplay || result.timeMs < fastestReplay.result.timeMs)) fastestReplay = evaluationReplay;
        atomicJson(path.join(dir, 'latest-replay.json'), evaluationReplay);
        appendFileSync(path.join(dir, 'episodes.jsonl'), JSON.stringify({ at: new Date().toISOString(), kind: 'evaluation', steps, index: n, ...result }) + '\n');
      }
      // Interrupted evaluation never updates the leaderboard from a partial batch.
      if (!command && results.length === c.evaluationEpisodes) {
        evaluation = { ...summarizeEvaluation(results), atSteps: steps, episodes: results, startOffsets: '固定 -0.4m 至 +0.4m；确定性策略' };
        if (fastestReplay && (bestMs === null || fastestReplay.result.timeMs < bestMs)) {
          bestMs = fastestReplay.result.timeMs;
          fastestReplay.run.checkpoint = 'best';
          atomicJson(path.join(dir, 'best-replay.json'), fastestReplay); await save('best');
        }
        Object.assign(history[history.length - 1], { bestMs, completionRate: evaluation.completionRate,
          medianMs: evaluation.medianMs, evalBestMs: evaluation.bestMs });
        await save(); await emit();
      }
    }
  }
  atomicJson(path.join(dir, 'live-replay.json'), recorded(env, 'training'));
  await save();
  const status = command === 'pause' ? 'paused' : command === 'stop' ? 'stopped' : 'completed';
  send({ type: 'done', patch: { ...stats(), status, message: status === 'completed' ? '训练预算已完成' : '检查点已保存，可继续训练' } });
} catch (e) {
  send({ type: 'error', message: e.message });
} finally {
  policy?.dispose(); parentPort.close();
}
