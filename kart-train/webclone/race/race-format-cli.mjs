// Shared validator/legacy importer for the Python HTTP server and command-line tools.
import { readFileSync } from 'node:fs';
import { readRace } from './race-format.mjs';
try {
  const race = readRace(JSON.parse(readFileSync(process.argv[2], 'utf8')));
  process.stdout.write(JSON.stringify(race));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
