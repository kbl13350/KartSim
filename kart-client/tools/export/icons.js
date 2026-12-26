// Draws the web client's line icons for item kinds side by side, white on transparent:  ?kinds=kart,character
import { kindIconMarkup } from "../../../client/src/shop/shop-icons";

// The interface's own symbols, for what the web client has none of.
const own = {
  shop: '<path d="M8 10h7l6 22h25l6-16H18" /><circle cx="25" cy="39" r="3.4" fill="currentColor"/><circle cx="42" cy="39" r="3.4" fill="currentColor"/>',
  bag: '<path d="M16 17h32v25H16z M13 9h38v8H13z M27 24h10"/>',
  person: '<circle cx="32" cy="15" r="8.5" fill="currentColor"/><path d="M15 42c0-11 7-16 17-16s17 5 17 16z" fill="currentColor"/>',
  race: '<path d="M17 6v37 M17 8h31v19H17 M17 17.5h31 M27 8v19 M38 8v19"/>',
  box: '<path d="M14 14 32 6l18 8v20l-18 8-18-8z M14 14l18 8 18-8 M32 22v20"/>',
  lock: '<rect x="18" y="21" width="28" height="21" rx="4" fill="currentColor"/><path d="M24 21v-6a8 8 0 0 1 16 0v6"/>',
  gift: '<path d="M14 18h36v7H14z M17 25h30v17H17z M32 18v24 M32 18c-4-9-14-9-13-3 0 3 6 3 13 3 7 0 13 0 13-3 1-6-9-6-13 3"/>',
  // ---- in colour, after the start screen of the mobile game
  home_video: '<rect x="14" y="7" width="36" height="34" rx="4" fill="#8fd2ff" stroke="none"/><path d="M14 16h36 M22 7l4 9 M32 7l4 9 M42 7l4 9" stroke="#2f73c9" stroke-width="3"/><path d="M27 21v14l12-7z" fill="#fff" stroke="none"/>',
  home_grid: '<g fill="#8fd2ff" stroke="none"><rect x="13" y="6" width="17" height="16" rx="3"/><rect x="34" y="6" width="17" height="16" rx="3"/><rect x="13" y="26" width="17" height="16" rx="3"/><rect x="34" y="26" width="17" height="16" rx="3" fill="#d9f1ff"/></g>',
  home_board: '<rect x="15" y="8" width="34" height="35" rx="4" fill="#8fd2ff" stroke="none"/><rect x="25" y="4" width="14" height="8" rx="3" fill="#e6f6ff" stroke="none"/><path d="M22 20l3 3 5-6 M22 32l3 3 5-6 M35 21h8 M35 33h8" stroke="#2f73c9"/>',
  home_charge: '<path d="M13 38h38l-4-15H17z" fill="#ffb43c" stroke="#fff0b8" stroke-width="2"/><path d="M20 23l4-13h16l4 13z" fill="#ffd66b" stroke="#fff0b8" stroke-width="2"/><circle cx="21" cy="38" r="5" fill="#8a4410" stroke="#fff0b8" stroke-width="2"/><circle cx="43" cy="38" r="5" fill="#8a4410" stroke="#fff0b8" stroke-width="2"/>',
  home_perks: '<path d="M15 18h34l3 24H12z" fill="#ff8fc6" stroke="#ffe0f1" stroke-width="2"/><path d="M24 18c0-14 16-14 16 0" stroke="#ffe0f1"/><path d="M35 21l-8 10h6l-3 8 9-11h-6z" fill="#fff" stroke="none"/>',
  home_top: '<path d="M17 21V8h6V5h18v3h6v13" fill="#bfe0ff" stroke="none"/><rect x="8" y="20" width="48" height="21" rx="4" fill="#cfe8ff" stroke="none"/><text x="32" y="37" font-family="Arial" font-weight="900" font-size="17" text-anchor="middle" fill="#2c4d80" stroke="none">TOP</text>',
  home_mail: '<rect x="10" y="9" width="44" height="31" rx="4" fill="#cfe8ff" stroke="none"/><path d="M11 12l21 16 21-16" stroke="#4d78b8"/>',
  home_gear: '<g stroke="#dcefff" stroke-width="8" stroke-linecap="butt"><path d="M32 3v42 M11 24h42 M17.2 9.2l29.6 29.6 M46.8 9.2L17.2 38.8"/></g><circle cx="32" cy="24" r="14.5" fill="#dcefff" stroke="none"/><circle cx="32" cy="24" r="6.5" fill="#4d78b8" stroke="none"/>',
  home_wifi: '<path d="M12 19c12-11 28-11 40 0 M19 27c8-7 18-7 26 0" stroke="#ffe27a" stroke-width="4"/><circle cx="32" cy="36" r="4" fill="#ffe27a" stroke="none"/>',
  home_plus: '<circle cx="32" cy="24" r="16" fill="#4d78b8" fill-opacity=".45" stroke="#bfe0ff" stroke-width="2.5"/><path d="M32 16v16 M24 24h16" stroke="#dcefff" stroke-width="4"/>',
  home_chat: '<path d="M12 8h40a4 4 0 0 1 4 4v20a4 4 0 0 1-4 4H30l-9 8v-8h-9a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4z" stroke="#fff"/><g fill="#fff" stroke="none"><circle cx="22" cy="22" r="3"/><circle cx="32" cy="22" r="3"/><circle cx="42" cy="22" r="3"/></g>',
  home_lock: '<circle cx="32" cy="25" r="17" fill="#7fe0c8"/><circle cx="32" cy="25" r="17" fill="none" stroke="#d6fff2" stroke-width="2"/><path d="M26.5 24v-5a5.5 5.5 0 0 1 11 0v5" stroke="#2f7f86" stroke-width="3.4"/><rect x="23" y="23" width="18" height="13" rx="3" fill="#2f7f86" stroke="none"/><circle cx="32" cy="29.5" r="2" fill="#d6fff2" stroke="none"/>',
  home_cards: '<rect x="14" y="6" width="25" height="33" rx="4" fill="#4aa9e8" stroke="#c9ecff" stroke-width="2" transform="rotate(-10 26 22)"/><rect x="25" y="9" width="25" height="33" rx="4" fill="#7fd0ff" stroke="#e6f7ff" stroke-width="2"/><path d="M29 26c5-7 12-7 17 0-5 7-12 7-17 0z" fill="#fff" stroke="none"/><circle cx="37.5" cy="26" r="3.6" fill="#2f73c9" stroke="none"/>',
  home_people: '<g fill="#f3b877" stroke="none"><circle cx="24" cy="15" r="9"/><path d="M10 41c0-19 28-19 28 0z"/></g><g fill="#ffdcae" stroke="none"><circle cx="42" cy="18" r="8"/><path d="M29 42c0-18 26-18 26 0z"/></g>',
  home_house: '<path d="M9 24L32 5l23 19z" fill="#ffc46b" stroke="#ffedc9" stroke-width="2"/><path d="M15 24h34v18H15z" fill="#ffe3b0" stroke="none"/><rect x="27" y="29" width="10" height="13" fill="#c97a35" stroke="none"/>',
  home_bulb: '<circle cx="32" cy="19" r="15" fill="#ff8d8d" stroke="#ffd9d4" stroke-width="2"/><path d="M34 9l-8 11h6l-3 9 9-12h-6z" fill="#fff3c4" stroke="none"/><path d="M26 37h12 M28 43h8" stroke="#ffd9d4" stroke-width="4"/>',
  home_wheel: '<circle cx="32" cy="24" r="19" fill="#27407a" stroke="#bcd9ff" stroke-width="3"/><circle cx="32" cy="24" r="6" fill="#e6f4ff" stroke="none"/><path d="M32 18V7 M26 27l-10 6 M38 27l10 6" stroke="#6fb7ff" stroke-width="6"/>',
  home_cart: '<path d="M6 7h8l3 7h39l-6 18H20z" fill="#ffc933" stroke="#fff0a8" stroke-width="2"/><path d="M27 15l2 16 M37 15v16 M47 15l-3 16 M18 22h34" stroke="#b86e00" stroke-width="2"/><circle cx="25" cy="40" r="4.5" fill="#ffc933" stroke="#fff0a8" stroke-width="2"/><circle cx="43" cy="40" r="4.5" fill="#ffc933" stroke="#fff0a8" stroke-width="2"/>',
  home_gift: '<rect x="14" y="21" width="36" height="22" rx="3" fill="#59b9f5" stroke="#d3f0ff" stroke-width="2"/><rect x="11" y="13" width="42" height="10" rx="3" fill="#8ed6ff" stroke="#e6f7ff" stroke-width="2"/><path d="M32 13v30" stroke="#fff" stroke-width="5"/><path d="M32 12c-4-10-14-9-13-3 0 3 6 3 13 3 7 0 13 0 13-3 1-6-9-7-13 3" stroke="#fff"/>',
  home_lucky: '<ellipse cx="32" cy="24" rx="28" ry="20" fill="#7a2bd0" stroke="#ffb3f3" stroke-width="3" stroke-dasharray="3 5"/><text x="32" y="31" font-family="Arial" font-weight="900" font-style="italic" font-size="15" text-anchor="middle" fill="#ffe34d" stroke="#d4358c" stroke-width="1" >LUCKY</text>',
  home_castle: '<path d="M16 42V18l5 4 4-13 7 8 7-8 4 13 5-4v24z" fill="#6bb36b" stroke="#d8f5cf" stroke-width="2"/><path d="M27 42V32c0-7 10-7 10 0v10z" fill="#f2e2b8" stroke="none"/><circle cx="24" cy="26" r="2.4" fill="#fff" stroke="none"/><circle cx="40" cy="26" r="2.4" fill="#fff" stroke="none"/>',
  home_versus: '<rect x="13" y="8" width="33" height="33" rx="5" fill="#7fc4ff" stroke="#e3f4ff" stroke-width="2"/><text x="29" y="31" font-family="Arial" font-weight="900" font-style="italic" font-size="17" text-anchor="middle" fill="#fff" stroke="none">VS</text><path d="M40 14l12 10-12 10z" fill="#c78bff" stroke="#f1dfff" stroke-width="2"/>',
  home_letter: '<g transform="rotate(-14 32 24)"><rect x="10" y="9" width="44" height="30" rx="3" fill="#e8413f" stroke="#ffc2a8" stroke-width="2"/><path d="M11 11l21 14 21-14" stroke="#ffb13c"/><circle cx="32" cy="25" r="6" fill="#ffd35c" stroke="none"/></g>',
  home_bell: '<path d="M18 40c3-4 3-7 3-14 0-17 22-17 22 0 0 7 0 10 3 14z" fill="#ffbf2f" stroke="#fff0b0" stroke-width="2"/><circle cx="32" cy="42" r="4" fill="#e5872a" stroke="none"/><path d="M26 22c0-6 3-8 6-8" stroke="#fff3c4"/>',
  home_banquet: '<rect x="14" y="16" width="36" height="27" rx="3" fill="#8f5be0" stroke="#e2ceff" stroke-width="2"/><path d="M32 16v27 M14 25h36" stroke="#ffc93c" stroke-width="5"/><path d="M32 15c-5-11-15-8-13-2 1 3 7 2 13 2 6 0 12 1 13-2 2-6-8-9-13 2" stroke="#ffc93c"/>',
  home_star: '<path d="M32 13l5 9 10 1-7 7 2 11-10-5-10 5 2-11-7-7 10-1z" fill="#fff" stroke="#fff"/><path d="M32 13c-6-4-6-9-3-10 M32 13c5-3 9-8 6-10" stroke="#fff"/>',
  home_badge: '<circle cx="32" cy="24" r="18" fill="#ffc21f" stroke="#fff2b0" stroke-width="3"/><path d="M32 13v13" stroke="#8a4a00" stroke-width="6"/><circle cx="32" cy="35" r="3.4" fill="#8a4a00" stroke="none"/>',
  home_hexagon: '<path d="M32 3l19 10.5v21L32 45 13 34.5v-21z" fill="#fff" stroke="#fff"/>',
};
const svg = kind => own[kind] ? `<svg viewBox="0 0 64 48" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">${own[kind]}</svg>` : kindIconMarkup(kind);

try {
  const kinds = new URLSearchParams(location.search).get("kinds").split(","), canvas = new OffscreenCanvas(256 * kinds.length, 192);
  const context = canvas.getContext("2d");
  for (const [index, kind] of kinds.entries()) {
    const picture = new Image();
    picture.src = "data:image/svg+xml," + encodeURIComponent(svg(kind).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="192" color="#fff" '));
    await picture.decode();
    context.drawImage(picture, 256 * index, 0);
  }
  await fetch("/out/icons", { method: "POST", body: await canvas.convertToBlob({ type: "image/png" }) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
