#!/usr/bin/env node
// From client/: node --import tsx tools/export-speed-random-tracks.mjs [--check]
import { readFileSync, writeFileSync } from "node:fs";
import { Yc as roomCards } from "../src/generated/library.js";
import { timeAttackRandomTrackGroups } from "../src/resources/track-catalog.ts";
import { indexedTrackLibrary } from "./export-track-catalog.mjs";

const target = new URL("../../server-go/internal/game/lobby/speed-random-tracks.json", import.meta.url);
const library = indexedTrackLibrary();
const groups = await timeAttackRandomTrackGroups(library);
const playable = new Set((await library.timeAttackTrackCatalog()).map(track => track.id));
const pools = {};
for (const { code, groupId } of roomCards) {
  if (!groupId.startsWith("speed:")) continue;
  // The preview of the new-track card is capped at ten. Use the draw list.
  const ids = groups.find(group => group.id === groupId)?.trackIds;
  if (!ids?.length || new Set(ids).size !== ids.length || Object.hasOwn(pools, code))
    throw new Error(`Invalid speed random pool ${code} (${groupId})`);
  for (const id of ids) {
    if (!playable.has(id)) throw new Error(`${groupId}: missing from track picker: ${id}`);
  }
  pools[code] = ids;
}

const text = JSON.stringify(pools, null, 2) + "\n";
if (process.argv.includes("--check")) {
  if (readFileSync(target, "utf8") !== text) throw new Error("speed-random-tracks.json is stale");
} else writeFileSync(target, text);
console.log("Speed random tracks by room code", Object.fromEntries(
  Object.entries(pools).map(([code, ids]) => [code, ids.length])));
