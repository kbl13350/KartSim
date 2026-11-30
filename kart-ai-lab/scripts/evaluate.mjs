import { parseArgs } from 'node:util';
import path from 'node:path';
import { mkdirSync } from 'node:fs';
import { readJson, atomicJson } from '../src/storage.mjs';
import { validateConfig } from '../src/config.mjs';
import { createRecordedEnvironment } from '../src/recording.mjs';
import { controlDocument, controlsCsv } from '../public/controls.js';
import { writeFileSync } from 'node:fs';
import { Policy, assertCompatible, summarizeEvaluation } from '../src/policy.mjs';

const { values } = parseArgs({ options: { model: { type: 'string' }, episodes: { type: 'string', default: '3' }, output: { type: 'string' } } });
if (!values.model) {
  console.error('用法：npm run evaluate -- --model data/tasks/<任务ID>/best.json [--episodes 3] [--output output/evaluation-新名称]');
  process.exitCode = 1;
} else {
  let policy;
  try {
    const checkpoint = readJson(path.resolve(values.model));
    const config = validateConfig({ ...checkpoint.config, evaluationEpisodes: Number(values.episodes) });
    const env = await createRecordedEnvironment(config); assertCompatible(checkpoint, env.signature);
    policy = new Policy(config, checkpoint.policy);
    const output = path.resolve(values.output || `output/evaluation-${Date.now()}`);
    // Refuse to replace any earlier evidence.
    mkdirSync(path.dirname(output), { recursive: true, mode: 0o700 });
    mkdirSync(output, { recursive: false, mode: 0o700 });
    const episodes = [];
    for (let i = 0; i < config.evaluationEpisodes; i++) {
      let obs = env.reset(config.evaluationEpisodes === 1 ? 0 : (i / (config.evaluationEpisodes - 1) - 0.5) * 0.8);
      while (!env.done) obs = env.step(policy.predict(obs, true).action).observation;
      const result = env.result(); episodes.push(result);
      const replay = env.replay(), actions = controlDocument(replay);
      atomicJson(path.join(output, `replay-${i + 1}.json`), replay);
      atomicJson(path.join(output, `actions-${i + 1}.json`), actions);
      writeFileSync(path.join(output, `actions-${i + 1}.csv`), controlsCsv(actions), { mode: 0o600 });
      console.log(`第 ${i + 1} 局：${result.completed ? (result.timeMs / 1000).toFixed(3) + ' 秒（完整比赛）' : result.reason}，碰撞 ${result.collisions} 次，进度 ${(result.progress * 100).toFixed(1)}%`);
    }
    const report = { createdAt: new Date().toISOString(), model: path.resolve(values.model),
      signature: env.signature, config, ...summarizeEvaluation(episodes), episodes };
    atomicJson(path.join(output, 'report.json'), report);
    console.log(`完成率 ${(report.completionRate * 100).toFixed(1)}%，中位用时 ${report.medianMs == null ? '无完赛' : report.medianMs / 1000 + ' 秒'}。结果：${output}`);
  } catch (e) { console.error(e.message); process.exitCode = 1; }
  finally { policy?.dispose(); }
}
