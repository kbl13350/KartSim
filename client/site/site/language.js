// Which language the page is shown in: the one named in the address (?lang=ko), then the one chosen here or in the game,
// then the first of the browser's languages that the page has. English for everyone else.
// The page itself is written in Chinese; site.js puts the words of texts.js in their place, and until then nothing is shown.
(() => {
  const has = { zh: "zh-CN", en: "en", ko: "ko" };
  const known = (tag) => has[/^(zh|en|ko)(?![a-z])/i.exec(tag)?.[1].toLowerCase()];
  let chosen;
  try { chosen = localStorage.getItem("kartsim.language"); } catch { /* no storage: the browser's language */ }
  const wishes = [new URLSearchParams(location.search).get("lang"), chosen, ...(navigator.languages ?? [navigator.language])];
  const page = document.documentElement;
  page.lang = wishes.map(known).find(Boolean) ?? "en";
  if (page.lang !== "zh-CN") page.classList.add("translating");
})();
