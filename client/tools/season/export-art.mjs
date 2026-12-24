// node --import tsx tools/season/export-art.mjs [--check]
// Keep the original periods so a cached web build switches at the same time
// as the released client. These are lookups, not a second layout definition.
import fs from "node:fs";
import { fields, source, period, root } from "./source.mjs";

const { read, library } = await source();
const loading = await read("loading/loading.xml");
const promotions = await read("promote/promote.xml");
const event = await read("promote/eventPopup.xml");
function image(dir, name) {
  if (!name || !library.canonicalCandidates("zeta_/cn/" + dir + "/" + name + ".png")[0])
    throw Error("Missing artwork " + dir + "/" + name);
  return name;
}
const art = {
  loading: loading.children.flatMap((group) =>
    group.children.map((node) => {
      const a = fields(node);
      return {
        ...period(a.openPeriod),
        small: image("loading", a.texture1400),
        normal: image("loading", a.texture1600),
        large: image("loading", a.texture1920),
      };
    }),
  ),
  promotions: promotions.children.flatMap((group) =>
    group.children.map((node) => {
      const a = fields(node);
      return { ...period(a.openPeriod), name: image("promote", a.image), weight: +a.promoteWeight };
    }),
  ),
  popup: event.children.map((node) => {
    const a = fields(node);
    return { ...period(a.openPeriod), name: image("promote", a.texture) };
  }),
};
if (!art.loading.some((a) => !a.from && !a.until) || !art.promotions.length || !art.popup.length)
  throw Error("Incomplete lobby illustration settings");
const file = root + "client/src/ui/season-art.json";
const text = JSON.stringify(art, null, 2) + "\n";
if (process.argv.includes("--check")) {
  if (fs.readFileSync(file, "utf8") !== text) throw Error("Out of date " + file);
} else fs.writeFileSync(file, text);
console.log("Season artwork", art.loading.length, art.promotions.length, art.popup.length);
