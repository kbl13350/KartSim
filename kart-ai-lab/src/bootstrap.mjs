import { registerHooks } from 'node:module';
import { readFileSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { register } from 'tsx/esm/api';

try { process.loadEnvFile(new URL('../.env', import.meta.url)); }
catch (error) { if (error.code !== 'ENOENT') throw error; }

// Support both the repository subdirectory and the original adjacent layout.
// Keep path discovery outside the physics fingerprint so existing models remain compatible.
if (!process.env.KARTSIM_ROOT && existsSync(new URL('../../client/package.json', import.meta.url)))
  process.env.KARTSIM_ROOT = fileURLToPath(new URL('../..', import.meta.url));

registerHooks({
  load(url, context, next) {
    if (url.startsWith('file:') && url.endsWith('?raw')) {
      return { format: 'module', shortCircuit: true,
        source: `export default ${JSON.stringify(readFileSync(new URL(url.slice(0, -4)), 'utf8'))}` };
    }
    return next(url, context);
  },
});
register();
globalThis.document ??= { createElement: () => ({ relList: { supports: () => true } }) };
