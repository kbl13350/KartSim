// Extract one file of a track container from the local p3553 mirror.
// Run from webclone/KartSim-src/client:
//   node esbuild-bench.mjs rho-extract.ts rho-extract.mjs
//   node rho-extract.mjs <trackId e.g. village_R02> [file=track.1s] [out=<trackId>-<file>]
import { closeSync, fstatSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { inflateSync } from "node:zlib";
import { RhoReader } from "./src/codecs/rho";
import { Rho5Reader } from "./src/codecs/rho5";

// This runs from webclone/KartSim-src/client (train.prepare copies and bundles it there); the mirror is webclone/site.
const MIRROR = (process.env.KART_RESOURCE_ROOT
  ? `${path.resolve(process.env.KART_RESOURCE_ROOT, "webclone/site")}/`
  : fileURLToPath(new URL("../../site/", import.meta.url))).replace(/\\/g, "/");
const trackId = process.argv[2];
const file = process.argv[3] ?? "track.1s";
const out = process.argv[4] ?? `${trackId}-${file}`;
const index = JSON.parse(inflateSync(readFileSync(`${MIRROR}__p3553/archive-index`)).toString("utf8"));
const reverse = /_rvs$/i.test(trackId ?? "");
const sourceTrackId = reverse ? trackId.replace(/_rvs$/i, "") : trackId;
const trackFile = reverse && file === "track.1s" ? "track_rvs.1s" : file;
const entry = (index.rho as any[]).find(r => r.name.toLowerCase() === `track_${sourceTrackId}.rho`.toLowerCase());
if (entry) {
  if (!entry.files.some((f: any) => f.path === trackFile)) {
    console.log(`RESULT error=no ${trackFile}; files=${entry.files.map((f: any) => f.path).join(",")}`); process.exit(1);
  }
  const buf = readFileSync(`${MIRROR}p3553/${entry.name}`);
  const source = {
    name: entry.name, size: buf.length,
    arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer,
    slice: (start = 0, end = buf.length) => ({
      arrayBuffer: async () => { const s = buf.subarray(start, end); return s.buffer.slice(s.byteOffset, s.byteOffset + s.byteLength) as ArrayBuffer; },
    }),
  };
  const data = new Uint8Array(await new RhoReader(source as any, entry).read(trackFile));
  writeFileSync(out, data);
  console.log(`RESULT wrote ${out} bytes=${data.length} from ${entry.name}:${trackFile}; files=${entry.files.map((f: any) => f.path).join(",")}`);
} else {
  const rho5Entry = (index.rho5 ?? []).find((pack: any) =>
    pack.files.some((f: any) => f.path.toLowerCase() === `track_/${sourceTrackId}/${trackFile}`.toLowerCase()));
  if (!rho5Entry) { console.log(`RESULT error=no container track_${trackId}.rho or rho5 track`); process.exit(1); }
  const trackPath = `track_/${sourceTrackId}/${trackFile}`;
  const fileSource = (name: string) => {
    const path = `${MIRROR}p3553/${name}`;
    const descriptor = openSync(path, "r");
    const size = fstatSync(descriptor).size;
    closeSync(descriptor);
    const read = (start: number, end: number): ArrayBuffer => {
      const handle = openSync(path, "r");
      try {
        const bytes = new Uint8Array(end - start);
        readSync(handle, bytes, 0, bytes.length, start);
        return bytes.buffer;
      } finally {
        closeSync(handle);
      }
    };
    return { name, size, arrayBuffer: async () => read(0, size),
      slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }) };
  };
  const parts = [...rho5Entry.parts].sort((a: any, b: any) => a.id - b.id).map((part: any) => fileSource(part.name));
  const data = new Uint8Array(await new Rho5Reader(rho5Entry, parts as any).read(trackPath));
  writeFileSync(out, data);
  console.log(`RESULT wrote ${out} bytes=${data.length} from ${rho5Entry.name}:${trackPath}`);
}
