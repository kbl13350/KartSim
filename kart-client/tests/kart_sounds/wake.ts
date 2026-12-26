// What a race with others adds to the kart's sounds, reckoned again by the web client's own SlipstreamBoost, SlipstreamAudio and finish
// countdown from what our game had in every tick (-dev-sound-log <heard> writes that into <heard>.wake), and compared with what it played.
//   node wake.mjs <heard> …       bundled like web.ts, with generated/world.js:vr0
import { readFileSync } from "node:fs";
import { SlipstreamBoost } from "@head/multiplayer/race-driving-scales.ts";
import { SlipstreamAudio } from "@head/vehicle/slipstream-effects.ts";
const { vr0: FinishCountdown }: any = await import("@head/generated/world.js");

/** The files' lengths in ms. */
const files: Record<string, number> = { slipStream: 41160 / 44.1, draft: 60574 / 22.05, ro_count: 10720 / 22.05 };
let failed = false;
for (const file of process.argv.slice(2)) {
  let now = 0, ticks = 0, apart = 0; const playing = new Set<Source>(), starts: Record<string, number> = {};
  class Source {
    buffer: any = null; onended: (() => void) | null = null; loop = false; end = 0;
    start() { this.end = this.loop ? Infinity : now + files[this.buffer.name]!; playing.add(this); starts[this.buffer.name] = (starts[this.buffer.name] ?? 0) + 1; }
    stop() { playing.delete(this); } disconnect() {}
  }
  const point = ([x, y, z]: string[]) => ({ x: Number(x), y: Number(y), z: Number(z) }), rows = (name: string) => readFileSync(name, "utf8").trim().split("\n").map(line => line.split("|"));
  const heard = new Map(rows(file).map(([place, sounds]) => [place!.split(" ")[0], (sounds ?? "").split(";").map(one => one.split(":")[0]!).filter(name => name in files).sort().join(" ")]));
  const audio = new SlipstreamAudio({ createBufferSource: () => new Source() } as any, { name: "slipStream" } as any, { name: "draft" } as any, { loop: (source: any, on) => { source.loop = on; }, connect() {} });
  const boost = new SlipstreamBoost(), countdown = new FinishCountdown();
  for (const [tick, own, others] of rows(`${file}.wake`)) {
    const [at, end, draftTick, factor, suspended, speed, ...place] = own!.split(" ");
    now = Number(at);
    for (const source of [...playing]) if (source.end <= now) { playing.delete(source); source.onended?.(); }
    if (countdown.update(now, end === "-" ? undefined : Number(end))) { const source = new Source(); source.buffer = { name: "ro_count" }; source.start(); }
    // Ours writes a tick down before it listens to the wake in it.
    const ours = heard.get(tick!), web = [...playing].map(source => source.buffer.name).sort().join(" ");
    if (ours !== undefined) { ticks++; if (ours !== web && apart++ < 5) console.log(`  ${tick}: web ${web || "-"}, ours ${ours || "-"}`); }
    boost.update(now, point(place), Number(speed), (others ? others.split(";") : []).map(one => { const [playerId, ...at] = one.split(" "); return { playerId: playerId!, position: point(at), forward: point(at.slice(3)) }; }),
      Number(draftTick), Number(factor), suspended === "1");
    audio.update(boost.presentationVisible, boost.hudActive);
  }
  console.log(`${file}: ${ticks} ticks, ${apart} differ, begun ${JSON.stringify(starts)}`);
  failed ||= apart > 0 || !ticks;
}
process.exit(failed ? 1 : 0);
