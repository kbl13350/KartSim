// Dump the route metadata the Python GPU tick needs: sections, gates, RL gates,
// finish distances and practice starts.  Run through build-research.mjs:
//   node build-research.mjs ../KartSim-src/client gpu-track-meta.ts out.mjs
//   node out.mjs village_I04 out.json
import { writeFileSync } from "node:fs";
import { loadRailRegistry } from "../KartSim-src/client/rail-config";
import { KartEnv } from "../KartSim-src/client/kartenv";
import { buildTrackInfo } from "../KartSim-src/client/kartrl";

const trackId = process.argv[2] ?? "village_I04";
const out = process.argv[3] ?? "track-meta.json";
const track = `${trackId}-track.1s`;
const railConfig = await loadRailRegistry(track);
const env = new KartEnv({ track, trackId, param: "practiceV1-param.xml", laps: 1,
  kartItemId: 1636, speedGrade: 7, version: "国服", railConfig });
const info = buildTrackInfo(env);

const v = (p: any) => [p.x, p.y, p.z];
const gate = (g: any) => ({
  triangles: g.triangles.map((tri: any[]) => tri.map(v)),
  normal: v(g.normal), final: !!g.final, name: g.name ?? "",
});
const sections = env.world.sections.map((section: any) => ({
  length: section.length,
  surface: section.surface ?? "",
  frames: section.frames.map((frame: any) => ({
    position: v(frame.position), forward: v(frame.forward), up: v(frame.up),
  })),
  outgoing: section.outgoing.map((edge: any) => ({ section: edge.section, gate: gate(edge.gate) })),
  incoming: section.incoming.map((edge: any) => ({ section: edge.section, gate: gate(edge.gate) })),
}));

const plainGate = (g: any) => ({ c: v(g.c), n: v(g.n) });
const meta = {
  trackId,
  firstSection: env.road.firstSection,
  lastSection: env.road.lastSection,
  lapTarget: env.laps ?? 1,
  sections,
  info: {
    gateIn: info.gateIn.map(plainGate),
    gateOut: info.gateOut.map(plainGate),
    next: info.next,
    chord: info.chord,
    lapLength: info.lapLength,
    sectionDistance: info.sectionDistance ?? null,
    lapDistance: info.lapDistance ?? null,
    starts: info.starts.map((s: any) => ({ section: s.section, position: v(s.position), forward: v(s.forward) })),
    jumpHint: info.jumpHint ?? null,
    finish: info.finish ? { regular: info.finish.regular, final: info.finish.final, first: info.finish.first } : null,
    branchProgress: info.branchProgress ? { metres: info.branchProgress.metres, exits: info.branchProgress.exits } : null,
    finishDriftGuard: info.finishDriftGuard ? [...info.finishDriftGuard] : null,
  },
};
writeFileSync(out, JSON.stringify(meta));
console.log(`track ${trackId}: ${sections.length} sections, ${info.starts.length} starts -> ${out}`);
