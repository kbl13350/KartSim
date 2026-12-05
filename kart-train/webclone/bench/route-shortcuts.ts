export interface BranchFork {
  section: number;
  preferred: number;
}

/**
 * Finds native forks and the outgoing edge whose remaining route to the start/finish line
 * is shortest by the track's own section lengths. Dead ends are ignored; a fork with no
 * reachable continuation keeps its first outgoing edge. This is read-only route data and
 * does not change the observation lookahead.
 */
export function shortestBranchForks(sections: readonly any[], firstSection: number): BranchFork[] {
  const count = sections.length;
  if (!sections[firstSection]) return [];
  const exits = sections.map(s => s.outgoing.map((edge: { section: number }) => edge.section));
  const lengths = sections.map(s => Math.max(0, Number(s.length) || 0));
  const remaining = new Array<number>(count).fill(Infinity);
  const settled = new Array<boolean>(count).fill(false);
  remaining[firstSection] = 0;
  // Dijkstra on the reversed section graph. Traversing `from` costs its own length.
  for (let step = 0; step < count; step++) {
    let current = -1;
    for (let index = 0; index < count; index++) {
      if (!settled[index] && remaining[index]! < Infinity &&
          (current < 0 || remaining[index]! < remaining[current]!)) current = index;
    }
    if (current < 0) break;
    settled[current] = true;
    for (let from = 0; from < count; from++) {
      if (!exits[from]!.includes(current)) continue;
      const cost = remaining[current]! + lengths[from]!;
      if (cost < remaining[from]!) remaining[from] = cost;
    }
  }
  const forks: BranchFork[] = [];
  exits.forEach((outgoing, section) => {
    if (outgoing.length < 2) return;
    let preferred = outgoing[0]!;
    let cost = remaining[preferred]!;
    for (const candidate of outgoing.slice(1)) {
      if (remaining[candidate]! < cost) {
        preferred = candidate;
        cost = remaining[candidate]!;
      }
    }
    forks.push({ section, preferred });
  });
  return forks;
}
