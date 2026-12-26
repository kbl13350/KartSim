// What 卡丁城 needs beside its scenery, by the web client's own modules, into a folder:
//   node city-data.mjs <folder>
// roads.bin  the samples of the roads' middle lines: x z y tx tz, five doubles each (city-coordinates.ts)
// kerbs.bin  the collision triangles that are kerbs, 32 bits each (city-kerbs.ts)
// nav.bin    the road network of the map, unpacked (city-nav.ts reads it)
// city.json  the map, the traffic's network, the people, their quests and the radio's songs
import { writeFileSync } from "node:fs";
import path from "node:path";
import { gunzipSync } from "node:zlib";
import kerbBytes from "@head/city/city-kerbs.bin";
import navBytes from "@head/city/city-nav.bin";
import map from "@head/city/city-map.json";
import network from "@head/city/traffic-network.json";
import people from "@head/city/city-npcs.json";
import quests from "@head/city/city-quests.json";
import radio from "@head/city/city-radio-songs.json";
import { decodeKerbs } from "@head/city/city-kerbs.ts";
import { roadSamplePoints } from "@head/city/city-coordinates.ts";

const folder = process.argv[2]!, write = (name: string, data: Uint8Array | string) => writeFileSync(path.join(folder, name), data);
const bytes = (data: ArrayBufferView) => new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
write("roads.bin", bytes(Float64Array.from(roadSamplePoints().flatMap(road => [road.x, road.z, road.y, road.tx, road.tz]))));
write("kerbs.bin", bytes(Uint32Array.from(decodeKerbs(kerbBytes as unknown as Uint8Array).indices)));
write("nav.bin", gunzipSync(navBytes as unknown as Uint8Array));
const { meta, roadTypes, roads, districts, pois, world, rules, props } = map as any;
write("city.json", JSON.stringify({ map: { name: meta.name, extent: meta.extent, seaLevel: world.seaLevel, roadTypes, roads, districts, pois, rules, props }, network, people: (people as any).npcs, quests, songs: (radio as any).songs }));
