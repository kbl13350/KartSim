// node --import tsx tools/season/export-rp.mjs [--check]
import fs from "node:fs";
import { formatDocument } from "../economy-export/canonical.mjs";
import { source, fields as a, rows, root, period } from "./source.mjs";
import { itemTrackCatalog } from "../../src/resources/track-catalog.ts";
import { findTrackChoice } from "../../src/resources/track-duplicates.ts";

const { library, read, items } = await source();
const garage = await library.timeAttackGarageCatalog();
const itemMap = JSON.parse(
  fs.readFileSync(root + "server-go/internal/game/itemmode/itemmode.json", "utf8"),
).tracks;
const channels = rows(rows(await read("content/channel.xml"), "Multiplay")[0], "Channel");
const data = {};
const effects = {};
for (const node of rows(await read("content/bokbulbok/bokbulbok.xml"), "bokbulbokInfo")) {
  const item = a(node).type === "item";
  const channel = item ? "bokbulbokItemNewItemIndi" : "bokbulbokSpeedIndi";
  const { openPeriod, gameType, createSpeed } = a(channels.find((n) => a(n).name === channel));
  const dates = period(a(rows(node, "Schedule")[0].children[0]).date);
  if (
    a(node).enable !== "true" ||
    createSpeed !== "7" ||
    +gameType !== (item ? 27 : 29) ||
    JSON.stringify(period(openPeriod)) !== JSON.stringify(dates)
  )
    throw Error("RP channel schedule mismatch " + channel);
  const pool = rows(node, "gradeItemList")[0].children.map((n) => {
    const f = a(n),
      category = +f.itemCatId,
      id = +f.itemId;
    const entry = items.get(category + ":" + id);
    const title = entry?.name;
    if (category === 3) effects[id] = (entry?.effect || entry?.desc || "").trim().replace(/\r?\n/g, "|");
    const found =
      category === 3
        ? garage.karts.some((k) => k.itemId === id)
        : category === 7
          ? id === 1
          : garage.equipment.some((k) => k.itemId === id && k.category === category);
    if (!found || !title)
      throw Error(
        "Missing RP equipment " +
          category +
          ":" +
          id +
          " " +
          title +
          " available " +
          JSON.stringify(garage.equipment.find((k) => k.itemId === id)).slice(0, 240),
      );
    return { category, id, title, grade: +f.grade, weight: +f.prob };
  });
  const sets = ["bokItemSet", "bulbokItemSet"].flatMap((name, index) =>
    rows(node, name)[0].children.map((set) => ({
      level: +a(set).Level,
      weight: +a(set).prob,
      lucky: index === 0,
      slots: set.children.map((n) => ({ category: +a(n).itemCatId, grade: +a(n).grade })),
    })),
  );
  const catalog = item ? await itemTrackCatalog(library) : await library.timeAttackTrackCatalog();
  const tracks = rows(node, "trackList")[0].children.map((n) => a(n).id);
  for (const id of tracks)
    if (!findTrackChoice(catalog, id) || (item && !itemMap.some((m) => m.id === id && m.cubes > 0)))
      throw Error("Missing RP track " + id);
  const key = item ? "rpItem" : "rpSpeed";
  data[key] = { channel, gameType: +gameType, ...dates, pool, sets, tracks };
  console.log(key, pool.length, sets.length, tracks.length);
}
// Kart descriptions are UI data only. Keep the multiplayer pool revision independent.
const effectsFile = root + "client/src/multiplayer/rp-kart-effects.json";
const descriptions = formatDocument(effects).text;
if (process.argv.includes("--check")) {
  if (fs.readFileSync(effectsFile, "utf8") !== descriptions) throw Error("RP effects are out of date");
} else fs.writeFileSync(effectsFile, descriptions);
const { text } = formatDocument(data);
for (const file of ["server-go/internal/shared/competition/rp.json", "client/src/multiplayer/rp.json"]) {
  if (process.argv.includes("--check")) {
    if (fs.readFileSync(root + file, "utf8") !== text) throw Error(file + " is out of date");
  } else fs.writeFileSync(root + file, text);
}
