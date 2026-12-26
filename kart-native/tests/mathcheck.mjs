// Writes Math.* results of this JavaScript engine as binary records to stdout; mathcheck.cpp compares its own
// results with them bit for bit.  node tests/mathcheck.mjs [count] | ./build/mathcheck
// A record is five doubles: function id, three arguments, result.
const count = Number(process.argv[2] ?? 300000);
let seed = 0x1234abcd;
const rng = () => { seed = (seed + 0x6D2B79F5) >>> 0; let t = seed; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const uniform = (lo, hi) => lo + (hi - lo) * rng();
const wide = () => (rng() < 0.5 ? -1 : 1) * Math.pow(10, uniform(-12, 6)) * rng();
const f = Math.fround;
const specials = [0, -0, 1, -1, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, Infinity, -Infinity, NaN, Math.PI, -Math.PI, Math.PI / 2,
  Math.PI / 4, 3 * Math.PI / 4, 1e-320, -1e-320, 1e308, 0.49999999999999994, -0.49999999999999994, 4503599627370497.5, 2 ** 31, -(2 ** 31), 2 ** 32, 2 ** 53];
const any = new Float64Array(1), bits = new Uint32Array(any.buffer);
const records = [];
const push = (id, a, b, c, r) => { records.push(id, a, b, c, r); };
const chunk = () => { const out = Buffer.from(new Float64Array(records).buffer); records.length = 0; process.stdout.write(out); };
for (const a of specials) {
  push(0, a, 0, 0, Math.sin(a)); push(1, a, 0, 0, Math.cos(a)); push(3, a, 0, 0, Math.exp(a)); push(6, a, 0, 0, Math.round(a));
  push(9, a, 0, 0, a >>> 0); push(10, a, 0, 0, a | 0);
  for (const b of specials) { push(2, a, b, 0, Math.atan2(a, b)); push(4, a, b, 0, Math.hypot(a, b)); push(7, a, b, 0, Math.max(a, b)); push(8, a, b, 0, Math.min(a, b));
    if (b !== 0 && Number.isFinite(a) && Number.isFinite(b)) push(11, a, b, 0, a % b);
    for (const c of specials.slice(0, 12)) push(5, a, b, c, Math.hypot(a, b, c)); }
}
chunk();
for (let i = 0; i < count; i++) {
  let a = i % 4 === 0 ? uniform(-10, 10) : i % 4 === 1 ? f(uniform(-4, 4)) : i % 4 === 2 ? wide() : uniform(-2000, 2000);
  push(0, a, 0, 0, Math.sin(a)); push(1, a, 0, 0, Math.cos(a));
  // Beyond 2^19 * pi/2 the reduction is another one: any double, sizes that broken curves of tracks reach, whole numbers, and close to multiples of pi/2.
  bits[0] = rng() * 2 ** 32; bits[1] = rng() * 2 ** 32;
  a = i % 4 === 0 ? any[0] : i % 4 === 1 ? f((rng() - 0.5) * 10 ** uniform(6, 12)) : i % 4 === 2 ? Math.floor(2 ** uniform(19, 60)) : Math.round(2 ** uniform(0, 53)) * (Math.PI / 2);
  push(0, a, 0, 0, Math.sin(a)); push(1, a, 0, 0, Math.cos(a));
  a = i % 3 === 0 ? uniform(-40, 10) : i % 3 === 1 ? f(-Math.abs(wide())) : uniform(-745, 709);
  push(3, a, 0, 0, Math.exp(a));
  let y = i % 3 === 0 ? uniform(-100, 100) : i % 3 === 1 ? f(uniform(-1, 1)) : wide();
  let x = i % 3 === 0 ? uniform(-100, 100) : i % 3 === 1 ? f(uniform(-1, 1)) : wide();
  push(2, y, x, 0, Math.atan2(y, x));
  push(4, y, x, 0, Math.hypot(y, x));
  const z = i % 2 ? wide() : f(uniform(-300, 300));
  push(5, y, x, z, Math.hypot(y, x, z));
  const r = i % 2 ? uniform(-1e6, 1e6) : Math.round(uniform(-1000, 1000)) + (rng() < 0.5 ? 0.5 : -0.5) + (rng() < 0.3 ? 1e-13 * (rng() - 0.5) : 0);
  push(6, r, 0, 0, Math.round(r));
  push(7, y, x, 0, Math.max(y, x)); push(8, y, x, 0, Math.min(y, x));
  const big = uniform(-1e11, 1e11);
  push(9, big, 0, 0, big >>> 0); push(10, big, 0, 0, big | 0);
  if (x !== 0) push(11, y * 1000, x, 0, (y * 1000) % x);
  push(12, y, 0, 0, Math.fround(y));
  if (records.length > 500000) chunk();
}
chunk();
