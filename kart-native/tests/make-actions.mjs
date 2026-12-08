// Writes a reproducible list of driving actions (one byte per race per decision) for the parity check:
// mostly forward with random steering, some drifting, boosters and instant acceleration, like env-server's bench.
//   node tests/make-actions.mjs <out.bin> <decisions> <races> [seed=1] [style=mixed|forward]
import { writeFileSync } from "node:fs";
const [out, decisionsArg, racesArg, seedArg, style] = process.argv.slice(2);
const decisions = Number(decisionsArg), races = Number(racesArg);
let seed = (Number(seedArg ?? 1) * 2654435761) >>> 0;
const rng = () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const encode = ([steer, accel, drift, boost, exceed]) => steer === 3
  ? 72 + accel + 3 * drift + 6 * boost + 12 * exceed : steer + 3 * accel + 9 * drift + 18 * boost + 36 * exceed;
const bytes = Buffer.alloc(decisions * races);
// Each race keeps a steering choice for a while, so karts drift and reach speed instead of jittering in place.
const hold = Array.from({ length: races }, () => ({ steer: 0, left: 0 }));
for (let d = 0; d < decisions; d++) for (let r = 0; r < races; r++) {
  const h = hold[r];
  if (h.left-- <= 0) { h.steer = style === "forward" ? (rng() < 0.7 ? 0 : 1 + Math.floor(rng() * 2)) : Math.floor(rng() * 4); h.left = Math.floor(rng() * 12); }
  const accel = rng() < (style === "forward" ? 0.97 : 0.85) ? 1 : Math.floor(rng() * 3);
  bytes[d * races + r] = encode([h.steer, accel, rng() < 0.1 ? 1 : 0, rng() < 0.05 ? 1 : 0, rng() < 0.03 ? 1 : 0]);
}
writeFileSync(out, bytes);
