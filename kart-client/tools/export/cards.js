// The small pictures of tracks:  ?items=<id>,…   The answer: for each four bytes of length (0: it has none) and the PNG.
import { loadGame } from "./load.js";
import { resolveTrackCardResource } from "@game/ui/track-picker-window-assets.ts";

try {
  const { library } = await loadGame(), parts = [];
  const paths = new Map((await library.timeAttackTrackCatalog()).map(row => [row.id, row.path]));
  for (const id of new URLSearchParams(location.search).get("items").split(",")) {
    let picture;
    try { picture = await resolveTrackCardResource(library, paths.get(id)).bytes(); } catch { /* none */ }
    parts.push(new Uint32Array([picture?.length ?? 0]), ...(picture ? [picture] : []));
  }
  await fetch("/out/cards", { method: "POST", body: new Blob(parts) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
