import { parentPort, workerData } from 'node:worker_threads';
import path from 'node:path';
import { setImmediate as yieldLoop } from 'node:timers/promises';
import { createRecordedEnvironment } from './recording.mjs';
import { Policy, assertCompatible } from './policy.mjs';
import { atomicJson, readJson, taskDir } from './storage.mjs';

const { task, checkpointFile } = workerData;
const dir = taskDir(task.id), request = task.pendingEvaluation;
let command = null, policy;
parentPort.on('message', msg => { if (['pause', 'stop'].includes(msg.type)) command = msg.type; });
try {
  const checkpoint = readJson(checkpointFile), env = await createRecordedEnvironment(task.config);
  assertCompatible(checkpoint, env.signature);
  policy = new Policy(task.config, checkpoint.policy);
  let obs = env.reset(), lastEmit = 0;
  while (!env.done && !command) {
    obs = env.step(policy.predict(obs, true).action).observation;
    if (env.steps % 32 === 0) await yieldLoop();
    if (Date.now() - lastEmit > 800) {
      parentPort.postMessage({ type: 'progress', patch: { status: 'evaluating', message: '模型试跑中，正在记录完整按键' },
        live: { ...env.replay(false), route: undefined, frames: env.frames.slice(-300) } });
      lastEmit = Date.now();
    }
  }
  const recordedAt = new Date().toISOString();
  const replay = { ...env.replay(), run: { phase: 'model-run', checkpoint: request.checkpoint,
    trainingSteps: checkpoint.progress.steps, iteration: checkpoint.progress.iteration, recordedAt } };
  atomicJson(path.join(dir, command ? 'live-replay.json' : 'latest-replay.json'), replay);
  parentPort.postMessage({ type: 'done', patch: { pendingEvaluation: null,
    status: command === 'pause' ? 'paused' : command === 'stop' ? 'stopped' : request.returnStatus,
    message: command ? '试跑已中断，现场轨迹已保存' : '模型试跑已完成，可查看结果与完整按键记录',
    ...(!command ? { lastRun: { ...replay.run, result: replay.result } } : {}) } });
} catch (e) {
  parentPort.postMessage({ type: 'error', message: e.message });
} finally { policy?.dispose(); parentPort.close(); }
