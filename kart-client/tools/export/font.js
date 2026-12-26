// Exports the font of the game's own menus.
import { loadGame } from "./load.js";

try {
  const { library } = await loadGame();
  const file = library.canonicalCandidates("gui_/font/SourceHanSansCN-Bold.otf")[0];
  if (!file) throw Error("the game resources have no SourceHanSansCN-Bold.otf");
  await fetch("/out/font", { method: "POST", body: await file.bytes() });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
