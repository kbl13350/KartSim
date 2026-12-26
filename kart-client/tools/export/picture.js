// Exports one picture of the game:  ?path=item/slot/item6.png
import { loadGame } from "./load.js";

try {
  const { library } = await loadGame(), path = new URLSearchParams(location.search).get("path");
  const file = library.canonicalCandidates(path)[0];
  if (!file) throw Error(`no ${path}`);
  const picture = await createImageBitmap(new Blob([await file.bytes()])), canvas = new OffscreenCanvas(picture.width, picture.height);
  canvas.getContext("2d").drawImage(picture, 0, 0);
  await fetch("/out/picture", { method: "POST", body: await canvas.convertToBlob({ type: "image/png" }) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
