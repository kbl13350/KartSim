// Runs in the web client before its own code, for the photographs of the shop (shop.sh).
// only("a,b", "c", words): nothing but the elements a and b without c is on the page; texts only with `words`. The #no#no#no lets what is hidden win over an element shown by its id.
window.only = (show, gone, words) => {
  let sheet = document.querySelector("#only");
  if (!sheet) { sheet = document.createElement("style"); sheet.id = "only"; document.head.append(sheet); }
  const all = list => list.split(",").flatMap(one => [one, one + " *"]).join(",");
  sheet.textContent = show ? `body *{visibility:hidden!important}${all(show)}{visibility:visible!important}${gone ? `:is(${all(gone)},#no#no#no){visibility:hidden!important}` : ""}${words ? "" : ".ks-shop .ks-text{color:transparent!important;text-shadow:none!important}"}` : "";
};
// push(label, n) presses the nth button of that name, soon(label) waits for it and opens the menu 菜单 when it is not there.
window.push = (label, n = 0) => {
  const button = [...document.querySelectorAll("button,[role=button],[role=menuitem],[role=tab]")].filter(one => (one.getAttribute("aria-label") ?? one.textContent).trim() === label)[n];
  button?.click();
  return button ? label : "none " + label;
};
window.soon = async label => {
  for (let i = 0; i < 60; i++) {
    if (push(label) === label) return label;
    if (i % 8 === 0) push("菜单");
    await new Promise(done => setTimeout(done, 200));
  }
  return "none " + label;
};
// upper(n) leaves nothing but the picture of the uppermost window on the page, or of the nth from the top.
window.upper = (n = 1) => {
  document.querySelector("#top")?.removeAttribute("id");
  [...document.querySelectorAll("[data-ui-layer=popup]")].at(-n).id = "top";
  only("#top canvas", "", 1);
};
// With window.madeUp = "sale" some cards are cheaper, with any other every battery counts as paid and the gift box is full (or empty): states the test server does not give.
{
  const ask = window.fetch.bind(window), day = 86400000, now = 1766534400000;
  const goods = [["红羊车 迅", 3, 1639, 30, 1], ["跑宝", 1, 502, 0, 1], ["情书", 32, 1, 0, 10], ["概念车I 迅", 3, 1587, 7, 1], ["皮蛋", 1, 2, 0, 1], ["黑妞", 1, 3, 90, 1], ["疾影 迅", 3, 1587, 0, 1], ["蓝蓝", 1, 6, 30, 1]];
  const gift = (i, state) => ({ id: 100 - i, sender: "送礼的人" + i, recipient: "对照", message: "新年快乐，一起来跑" + i, name: goods[i % 8][0], offerId: "o", price: 100, category: goods[i % 8][1], itemId: goods[i % 8][2], days: goods[i % 8][3], count: goods[i % 8][4], createdAt: now - i * day, state, ...(state === "received" ? { resolvedAt: now - i * day / 2 } : {}) });
  // The dark that windows lay over the page is left out of their photographs.
  const fill = CanvasRenderingContext2D.prototype.fillRect;
  CanvasRenderingContext2D.prototype.fillRect = function (x, y, w, h) { if (!(window.sheer && w >= 1600 && h >= 900)) fill.call(this, x, y, w, h); };
  const json = value => new Response(JSON.stringify(value), { headers: { "Content-Type": "application/json" } });
  window.fetch = async (input, init) => {
    const url = String(input?.url ?? input);
    if (window.madeUp && /\/api\/shop\/gifts\?page=/.test(url)) {
      if (window.madeUp === "empty") return json({ incoming: [], history: [], total: 0, page: 0 });
      const page = Math.min(1, +new URL(url, location.href).searchParams.get("page"));
      return json({ incoming: Array.from({ length: page ? 3 : 8 }, (_, i) => gift(page * 8 + i, "pending")), history: Array.from({ length: 10 }, (_, i) => gift(i, "received")), total: 11, page });
    }
    if (window.hold && /\/api\/shop\/gifts\/(send|resolve)/.test(url)) return new Promise(() => {});  // never answered: the look while something is sent
    const answer = await ask(input, init);
    if (window.madeUp === "sale" && /\/api\/shop\/catalog/.test(url) && answer.ok) {
      const body = await answer.json(), cards = body.shopTabs[0].subTabs[0].cardItems;
      for (const [i, percent] of [15, 44, 70].entries()) { const item = body.items.find(one => one.category + ":" + one.itemId === cards[i]); item.marks = ["discount"]; for (const offer of item.offers) { offer.originalPrice = Math.round(offer.price * 100 / (100 - percent)); offer.discountPercent = percent; } }
      return json(body);
    }
    if (!window.madeUp || !/\/api\/account(\?|$)/.test(url) || !answer.ok) return answer;
    const body = await answer.json();
    if (body.batteries) body.batteries = { paid: body.wallet.coupon - 1200, activity: 1200, expiring: 700, expiresAt: now + 20 * day };
    return json(body);
  };
}
