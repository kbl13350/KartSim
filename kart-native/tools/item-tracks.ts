// The tracks of the web's item rooms, one id per line, for tests/tracks/run.py.
//   node item-tracks.mjs <site folder>       bundled by tools/bundle-head.mjs
import { itemTrackCatalog } from "@head/resources/track-catalog.ts";
import { openLibrary } from "./head-track";

for (const track of await itemTrackCatalog(await openLibrary(process.argv[2]!))) console.log(track.id);
