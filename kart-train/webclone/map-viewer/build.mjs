// Bundle against an existing game installation without writing into it.
import { createRequire } from 'node:module';
import { readFileSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const [client, output] = process.argv.slice(2);
if (!client || !output) throw new Error('Expected CLIENT_DIRECTORY OUTPUT_FILE');
const requireGame = createRequire(path.join(path.resolve(client), 'package.json'));
const { build } = requireGame('esbuild');
mkdirSync(path.dirname(output), { recursive: true });
await build({
  entryPoints: { [path.basename(output, '.js')]: path.join(here, 'viewer-entry.js'),
    'map-viewer': path.join(here, 'map-viewer.mjs') }, outdir: path.dirname(output),
  bundle: true, splitting: true, chunkNames: 'chunks/[name]-[hash]',
  platform: 'browser', format: 'esm', target: 'es2022',
  nodePaths: [path.join(client, 'node_modules')],
  plugins: [{
    name: 'read-only-game-sources',
    setup(b) {
      b.onResolve({ filter: /^@game\// }, args => ({
        path: path.join(client, 'src', args.path.slice(6)),
      }));
      b.onResolve({ filter: /\?raw$/ }, args => ({
        path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: 'raw-text',
      }));
      b.onLoad({ filter: /.*/, namespace: 'raw-text' }, args => ({
        contents: `export default ${JSON.stringify(readFileSync(args.path, 'utf8'))};`, loader: 'js',
      }));
    },
  }],
  logLevel: 'warning',
});
console.log(`Viewer bundle: ${output}`);
