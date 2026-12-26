// Every step of the web's story mode as it reads it: node story-list.mjs <site folder> → JSON lines. `rivals`: tests/tracks/rivals.json.
import { StoryResources } from "@head/story/story-resources.ts";
import { openLibrary } from "./head-track";

const [site, what] = process.argv.slice(2), library = await openLibrary(site!), story = new StoryResources(library), rows: any[] = [];
for (const chapter of await story.loadChapters()) for (const step of await story.loadSteps(chapter.name).catch(() => []))
  rows.push({ chapter, step, mission: step.mode === "multi" ? undefined : await story.loadMission(chapter.name, step).catch(error => ({ error: String(error) })) });
if (what === "rivals") {
  const list = rows.filter(row => row.mission?.ai).map(({ chapter, step, mission }) => ({ name: `${chapter.name}_${step.id}`, track: mission.track, laps: mission.laps, ai: mission.ai }));
  // season/battle-window.ts: three beside the player, four against him, in its own speeds.
  const one = list[0]!.ai, battle = Array.from({ length: 7 }, (_, i) => ({ ...one, opponents: undefined, mode: "speed", accel: 32, startTick: 0, speed: ((i < 3 ? 0.96 : 1.02) * 170 / 100) * (1 - (i % 4) * 0.012) * 100 }));
  list.push({ name: "battle", track: "village_R01", laps: 2, ai: { ...battle[0], opponents: battle.slice(1) } });
  console.log(`[\n${list.map(row => JSON.stringify(row)).join(",\n")}\n]`);
} else for (const row of rows) console.log(JSON.stringify(row));
process.exit(0);
