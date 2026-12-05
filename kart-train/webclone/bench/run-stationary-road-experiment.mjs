// Read resources from an installation; write all build/test outputs to this worktree.
// node webclone/bench/run-stationary-road-experiment.mjs RESOURCE_ROOT
import { copyFileSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../..');
const [resourceArg] = process.argv.slice(2);
if (!resourceArg) throw new Error('Expected RESOURCE_ROOT');
const source = path.resolve(resourceArg), client = path.join(source, 'webclone/KartSim-src/client');
const output = path.join(root, '.cache/stationary-road-training');
if (source !== root && output.toLowerCase().startsWith(`${source.toLowerCase()}${path.sep}`))
  throw new Error('Experiment outputs must not be placed inside the read-only source installation');
mkdirSync(output, { recursive: true });
copyFileSync(path.join(client, 'kart-profiles.json'), path.join(output, 'kart-profiles.json'));
const run = argv => execFileSync(process.execPath, argv, { cwd: root, windowsHide: true, stdio: 'inherit', timeout: 240000 });
for (const entry of ['stationary-roads.test', 'env-server'])
  run([path.join(here, 'build-research.mjs'), client, path.join(here, `${entry}.ts`), path.join(output, `${entry}.mjs`)]);
run([path.join(output, 'stationary-roads.test.mjs'), source, output]);
console.log(`Experiment evidence: ${output}`);
