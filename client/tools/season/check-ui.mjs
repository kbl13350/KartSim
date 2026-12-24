// node --import tsx tools/season/check-ui.mjs <extracted DataPack root>
// Check the actual first matching file, including priority overlays. Reading
// the base pack would miss a broken mount or an obsolete shadowing definition.
import fs from "node:fs";
import path from "node:path";
import { isDeepStrictEqual } from "node:util";
import { root } from "./source.mjs";
import { loadResourceLibrary, parseNormalizedXml, utf16Bytes } from "../economy-export/resource-library.mjs";

const source = process.argv[2];
if (!source || !fs.existsSync(path.join(source, "etc_/itemTable.kml"))) {
  throw Error("Expected the extracted DataPack root");
}
const { library, formats, xml } = await loadResourceLibrary(root);
const counts = { layouts: 0, textures: 0, models: 0, fonts: 0 };
const issues = [];

function layout(node) {
  // BML retains the node name, attributes and ordered children. Attributes
  // have no ordering, but children control paint order and hit testing.
  return [
    node.name,
    node.attributes.map((a) => [a.name, a.value]).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)),
    node.children.map(layout),
  ];
}
function parse(bytes) {
  let text = bytes.toString(bytes[0] === 255 ? "utf16le" : "utf8").trimStart();
  // roomEmblem's string bag declares exactly this inline nbsp alias.
  // The resource parser intentionally does not handle arbitrary DTDs.
  text = text
    .replace('<!DOCTYPE xsl:stylesheet[ <!ENTITY nbsp "&#160;"> ]>', "")
    .replaceAll("&nbsp;", "&#160;")
    .replace(/encoding=.UTF-8./i, "encoding='UTF-16'");
  if (!text.startsWith("<?xml")) text = "<?xml version='1.0' encoding='UTF-16'?>" + text;
  return parseNormalizedXml(xml.parseResourceXml, utf16Bytes(text)).root;
}

for (const folder of ["stage", "dialog", "dialog2", "gui", "zeta/cn", "zeta_/cn"]) {
  const dir = path.join(source, folder);
  for (const relative of fs.readdirSync(dir, { recursive: true }).sort()) {
    const file = folder + "/" + relative.replaceAll(path.sep, "/");
    if (!/\.(xml|png|jpg|bmp|dds|tga|1s|otf|bmh|bmx)$/i.test(file)) continue;
    const definition = file.endsWith(".xml");
    const rawXml = definition && folder === "zeta_/cn";
    // Exclude gameplay tables, recordings, audio and development files.
    if (
      definition &&
      folder.startsWith("zeta") &&
      !/window|dialog|template|bag|layout|\/launcher\/|\/ppl\.xml$|\/loading\/|\/promote\/(promote|eventPopup)\.xml$/i.test(
        file,
      )
    )
      continue;
    const mapped = file.replace(/^(stage|dialog2|gui|zeta)\//, "$1_/");
    const canonical = rawXml ? mapped : mapped.replace(/\.xml$/, ".bml");
    try {
      const first = library.canonicalCandidates(canonical)[0];
      if (!first) throw Error("missing " + canonical);
      const expected = fs.readFileSync(path.join(source, file));
      const actual = Buffer.from(await first.bytes());
      if (definition && !rawXml) {
        if (!isDeepStrictEqual(layout(formats.s2(actual)), layout(parse(expected))))
          throw Error("layout differs");
      } else if (!actual.equals(expected)) throw Error("bytes differ");
      const kind = definition
        ? "layouts"
        : /\.1s$/i.test(file)
          ? "models"
          : /\.(otf|bmh|bmx)$/i.test(file)
            ? "fonts"
            : "textures";
      counts[kind]++;
    } catch (error) {
      issues.push([file, error.message]);
    }
  }
}
console.log("Verified client UI", counts);
if (issues.length) {
  console.error(issues.slice(0, 30));
  throw Error(issues.length + " mismatched or unreadable files");
}
