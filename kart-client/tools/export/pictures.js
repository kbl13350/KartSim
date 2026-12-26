// Draws items as the web client's shop shows them, on transparent ground:  ?items=3:1587:zenithXUN,9:12:…&size=card
// &later=<ms>: drawn a second time that much after the first, when a character has got up from the pose it drives in.
// &light: with the light that some items only add to what is behind them (whole).
// The answer: for each item four bytes of length (0: it has no picture) and the PNG.
import { loadGame } from "./load.js";
import { loadGarageShopPreview } from "@game/timeattack/shop-preview-garage.ts";

Object.defineProperty(window, "devicePixelRatio", { value: 2 });  // drawn at twice the size of the shop's cards

/** A PNG cannot hold light that is only added to what is behind it. A picture with some comes over black, and below it how much of the ground it covers. */
function whole(canvas) {
  const { width, height } = canvas, picture = Object.assign(document.createElement("canvas"), { width, height: height * 2 }), context = picture.getContext("2d");
  context.fillRect(0, 0, width, height * 2);
  context.drawImage(canvas, 0, 0);
  const own = canvas.getContext("2d").getImageData(0, 0, width, height), cover = own.data, over = context.getImageData(0, 0, width, height).data;
  let light = false;
  for (let i = 0; i < cover.length; i += 4) {
    const alpha = cover[i + 3];
    light ||= Math.max(over[i], over[i + 1], over[i + 2]) > alpha + 5;
    cover[i] = cover[i + 1] = cover[i + 2] = alpha;
    cover[i + 3] = 255;
  }
  context.putImageData(own, 0, height);
  return light ? picture : canvas;
}

try {
  const query = new URLSearchParams(location.search), size = query.get("size") ?? "card";
  const { library } = await loadGame(), shop = await loadGarageShopPreview(library), parts = [];
  // The kart every driver has is not sold: the shop would not draw it by itself.
  async function practiceKart() {
    const kart = shop.catalog.karts.find(row => row.systemKey === "practiceKart");
    shop.acquire("practice", kart);
    await shop.loaded(kart, "practice", new AbortController().signal);
    return shop.draw(kart, size);
  }
  const later = +(query.get("later") ?? 0), now = performance.now.bind(performance);
  let passed = 0;
  performance.now = () => now() + passed;
  for (const item of query.get("items").split(",")) {
    const [category, itemId, ...internalId] = item.split(":");
    let picture;
    try {
      const draw = () => itemId === "0" ? practiceKart() : shop.snapshot({ category: +category, itemId: +itemId, internalId: internalId.join(":"), size }, new AbortController().signal);
      let drawn = await draw();
      if (later) { passed += later; drawn = await draw(); }
      if (drawn) picture = await new Promise(done => (query.has("light") ? whole(drawn.canvas) : drawn.canvas).toBlob(done, "image/png"));
    } catch (error) { console.warn(item, String(error)); }
    parts.push(new Uint32Array([picture?.size ?? 0]), ...(picture ? [picture] : []));
  }
  await fetch("/out/pictures", { method: "POST", body: new Blob(parts) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
