import assert from 'node:assert/strict';
import { catalog, KartEnvironment } from '../src/simulator.mjs';
import { DEFAULT_CONFIG } from '../src/config.mjs';
import { Policy } from '../src/policy.mjs';

const result = await catalog();
for (const t of result.tracks) console.log(`${t.available ? 'PASS' : 'SKIP'} ${t.id}: ${t.available ? `${t.sections} 段 / ${t.triangles} 个碰撞三角形` : t.reason}`);
const config = { ...DEFAULT_CONFIG, rolloutSteps: 64, epochs: 1 };
const env = await KartEnvironment.create(config);
const policy = new Policy(config);
const roll = []; let obs = env.reset();
for (let i = 0; i < 64; i++) {
  const decision = policy.predict(obs), step = env.step(decision.action);
  roll.push({ ...decision, ...step, observation: obs, terminalValue: step.truncated ? policy.predict(step.observation, true).value : 0 });
  obs = step.done ? env.reset() : step.observation;
}
const before = (await policy.serialize()).weights;
const loss = policy.update(roll, policy.predict(obs, true).value);
const checkpoint = await policy.serialize();
assert.notDeepEqual(checkpoint.weights, before, 'PPO 必须实际更新参数');
const action = policy.predict(obs, true);
policy.dispose();
const restored = new Policy(config, checkpoint);
await restored.restoreOptimizer(checkpoint);
assert.deepEqual(restored.predict(obs, true), action, '模型导出 / 导入必须保持策略一致');
restored.dispose();
console.log(`PASS PPO 更新、模型保存与恢复，loss=${loss.loss.toFixed(5)}`);
console.log('本检查不代表模型已完成整场比赛。');
