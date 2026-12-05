import { readFileSync } from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';

/** Driver shorthand repeats one policy; a lineup binds an independent policy to each start slot. */
export function loadLineup(inputPath, count = 8) {
  const input = JSON.parse(readFileSync(inputPath, 'utf8'));
  if (input.format === 'kart-lineup' && input.version !== 1) throw Error('不支持的比赛名单版本');
  const wanted = input.format === 'kart-lineup' && Array.isArray(input.participants) ? input.participants.length : count;
  if (!Number.isInteger(count) || count < 1 || count > 8 || wanted < 1 || wanted > 8)
    throw Error('比赛需要 1–8 位选手');
  const entries = input.format === 'kart-lineup' ? input.participants
    : Array.from({ length: wanted }, (_, slot) => ({ id: `ai-${slot + 1}`, name: `AI ${slot + 1}`, driver: inputPath }));
  if (!Array.isArray(entries) || entries.length !== wanted) throw Error('比赛名单人数不对');
  const ids = new Set();
  return entries.map((entry, slot) => {
    if (!entry || typeof entry.id !== 'string' || !entry.id || ids.has(entry.id) ||
        typeof entry.name !== 'string' || !entry.name.trim() || entry.name.length > 64 ||
        typeof entry.driver !== 'string' || !entry.driver) throw Error(`比赛名单第 ${slot + 1} 位选手无效`);
    ids.add(entry.id);
    const driverPath = input.format === 'kart-lineup' ? path.resolve(path.dirname(inputPath), entry.driver) : path.resolve(inputPath);
    const bytes = readFileSync(driverPath), file = JSON.parse(bytes.toString('utf8'));
    const soloName = wanted === 1 && typeof file.name === 'string' && file.name.trim() ? file.name.trim() : entry.name;
    return { slot, id: entry.id, name: soloName, file, driverPath,
      sha256: createHash('sha256').update(bytes).digest('hex') };
  });
}
