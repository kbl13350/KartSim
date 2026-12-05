import { createRequire } from 'node:module';
import { readFileSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const here = path.dirname(fileURLToPath(import.meta.url));
const [client, output] = process.argv.slice(2);
if (!client || !output) throw Error('Expected CLIENT_DIRECTORY OUTPUT_FILE');
const requireGame = createRequire(path.join(path.resolve(client), 'package.json'));
const { build } = requireGame('esbuild');
mkdirSync(path.dirname(output), { recursive: true });
await build({ entryPoints: [path.join(here, 'viewer.js')], outfile: output,
  bundle: true, platform: 'browser', format: 'esm', target: 'es2022',
  nodePaths: [path.join(client, 'node_modules')],
  plugins: [{ name: 'read-only-game', setup(b) {
    b.onResolve({ filter: /^@game\// }, args => ({ path: path.join(client, 'src', args.path.slice(6)) }));
    // Expose the installed loader's original motor decoder without changing its source file,
    // and the game's own loaders of the effects it draws for the kart the player drives
    // (drift marks and smoke, road dust, exhaust, crash sparks, shock wave, speed air, boost blur).
    b.onLoad({ filter: /[\\/]generated[\\/]vehicle\.js$/ }, args => {
      const source = readFileSync(args.path, 'utf8');
      if (!source.includes('const kartAudioLoadOps = { decodeMotor:'))
        throw Error('Installed game no longer exposes the expected native audio loader');
      for (const expected of ['const vehicleAssetOps = {', 'loadDriftEffects:', 'createRoadDust:', 'loadExhaust:',
        'loadCrash:', 'loadShockWave:', 'loadZetAir:', 'loadMotionBlur:'])
        if (!source.includes(expected)) throw Error(`Installed game no longer has the expected effect loader (${expected})`);
      // The rule for when the ordinary exhaust shows is a function of this file that the time-attack stage names.
      const stage = readFileSync(path.join(path.dirname(args.path), 'timeattack.js'), 'utf8');
      const exhaustRule = /\bisExhaustActive: (\w+)\b/.exec(stage)?.[1];
      if (!exhaustRule || !source.includes(`function ${exhaustRule}(`))
        throw Error('Installed game no longer exposes the expected exhaust rule');
      return { contents: source + `\nexport { kartAudioLoadOps as spectatorAudioLoadOps, vehicleAssetOps as spectatorVehicleAssetOps, ${exhaustRule} as spectatorExhaustActive };`, loader: 'js' };
    });
    b.onResolve({ filter: /\?raw$/ }, args => ({
      path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: 'raw',
    }));
    b.onLoad({ filter: /.*/, namespace: 'raw' }, args => ({
      contents: `export default ${JSON.stringify(readFileSync(args.path, 'utf8'))};`, loader: 'js',
    }));
  } }], logLevel: 'warning' });
console.log(`Race spectator: ${output}`);
