// The viewer bundles against the installed game, including the game's own effect loaders that build.mjs exposes
// for the player effects (kart-extras.js). A game update that renames them fails here, not in the browser.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const client = path.resolve(process.argv[2] ?? process.env.KART_RACE_PROBE_CLIENT ?? path.join(here, '../KartSim-src/client'));
const output = mkdtempSync(path.join(os.tmpdir(), 'kart-race-viewer-'));
try {
  const bundle = path.join(output, 'viewer.js');
  execFileSync(process.execPath, [path.join(here, 'build.mjs'), client, bundle], { stdio: 'pipe' });
  const code = readFileSync(bundle, 'utf8');
  for (const expected of ['loadDriftEffects', 'createRoadDust', 'loadExhaust', 'loadCrash', 'loadShockWave', 'loadZetAir',
    'loadMotionBlur', 'RaceExtras', 'RouteFollower', 'resetRouteState', 'updateDriftVisualView'])
    assert.ok(code.includes(expected), `the bundle carries ${expected}`);
  console.log(`PASS the race viewer bundles with the game's player-effect loaders (${(code.length / 1048576).toFixed(1)} MB)`);
} finally {
  assert.ok(path.resolve(output).startsWith(path.resolve(os.tmpdir()) + path.sep));
  rmSync(output, { recursive: true, force: true });
}
