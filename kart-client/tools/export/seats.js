// Exports what the seats of a room show besides their cards: the button that hands the room over and the small pictures of the emblems. Used by webui_rooms.py.
import { U1 } from "@game/generated/library.js";
import { loadEmblemTable } from "@game/myroom/myroom-data.ts";
import { loadGame } from "./load.js";

const send = (name, body) => fetch(`/out/item/${name}`, { method: "POST", body });

try {
  const { library } = await loadGame();
  await send("masterChange", await U1(library, ["stage_/gameReady"], "btn_masterChange_1@cn").bytes());
  for (const id of (await loadEmblemTable(library)).keys()) {
    const [file] = library.canonicalCandidates(`etc_/emblem/${id}_20.png`);
    if (file) await send(`emblem-${id}`, await file.bytes());
  }
  await fetch("/out/done", { method: "POST", body: "" });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
