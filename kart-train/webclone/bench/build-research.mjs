// Bundle local harness changes against a read-only game installation.
// node build-research.mjs CLIENT ENTRY OUTPUT
import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';

const [clientArg, entryArg, outputArg] = process.argv.slice(2);
if (!clientArg || !entryArg || !outputArg) throw new Error('Expected CLIENT ENTRY OUTPUT');
const client = path.resolve(clientArg), output = path.resolve(outputArg);
if (output.toLowerCase().startsWith(`${client.toLowerCase()}${path.sep}`))
  throw new Error('Research builds must not write into the source installation');
const { build } = createRequire(path.join(client, 'package.json'))('esbuild');
mkdirSync(path.dirname(output), { recursive: true });
await build({
  entryPoints: [path.resolve(entryArg)], outfile: output, bundle: true,
  platform: 'node', format: 'esm', target: 'node22',
  nodePaths: [path.join(client, 'node_modules')],
  loader: { '.csv': 'text', '.txt': 'text', '.kml': 'text', '.xml': 'text' },
  plugins: [{ name: 'read-only-game-sources', setup(b) {
    b.onResolve({ filter: /^\.\/src\// }, args => {
      const base = path.join(client, args.path.slice(2));
      const resolved = [base, `${base}.ts`, `${base}.js`, path.join(base, 'index.ts')]
        .find(candidate => statSync(candidate, { throwIfNoEntry: false })?.isFile());
      if (!resolved) throw new Error(`Missing game source: ${base}`);
      return { path: resolved };
    });
    b.onResolve({ filter: /\?(raw|url)$/ }, args => ({
      path: path.resolve(args.resolveDir, args.path.replace(/\?(raw|url)$/, '')), namespace: 'raw-text',
    }));
    b.onLoad({ filter: /.*/, namespace: 'raw-text' }, args => ({
      contents: `export default ${JSON.stringify(readFileSync(args.path, 'utf8'))};`, loader: 'js',
    }));
  } }],
  logLevel: 'warning',
});
console.log(`Research bundle: ${output}`);
