import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { texts } from "../site/site/texts.js";

const read = (name) => readFileSync(new URL(`../site/${name}`, import.meta.url), "utf8");
const chinese = /[\p{Script=Han}、。，：；？！（）]/u;

/** The Chinese texts of the page that site.js looks for: whole text nodes and three attributes. */
function pageTexts() {
  const html = read("index.html").replace(/<!--.*?-->|<(noscript|style|select)\b.*?<\/\1>/gs, (part) => part.match(/<select[^>]*>/)?.[0] ?? "");
  const nodes = html.split(/<[^>]*>/).map((text) => text.trim());
  const attributes = [...html.matchAll(/\s(?:alt|aria-label|content)="([^"]*)"/g)].map((match) => match[1]);
  return [...nodes, ...attributes].filter((text) => chinese.test(text));
}

const code = read("site/site.js").replace(/^\s*(?:\/\/|\/\*\*).*$/gm, "");
const codeTexts = [...code.matchAll(/"([^"\n]*)"/g)].map((match) => match[1]).filter((text) => chinese.test(text));

test("every text of the site has its English and Korean", () => {
  const used = new Set([...pageTexts(), ...codeTexts]);
  assert.ok(used.size > 100);
  assert.deepEqual([...used].filter((text) => !Object.hasOwn(texts, text)), [], "missing in site/site/texts.js");
  assert.deepEqual(Object.keys(texts).filter((text) => !used.has(text)), [], "no longer used");
  assert.doesNotMatch(code.replace(/"[^"\n]*"/g, ""), chinese, "a Chinese text of site.js that is no plain string");
});

test("translations keep the places for values and leave no Chinese", () => {
  const places = (text) => (text.match(/\{\w+\}/g) ?? []).sort();
  for (const [source, translated] of Object.entries(texts)) {
    assert.equal(translated.length, 2, source);
    for (const text of translated) {
      assert.deepEqual(places(text), places(source), source);
      assert.doesNotMatch(text, chinese, source);
    }
  }
});

/** What language.js makes of a visitor. */
function shown({ languages, saved, search = "", storage = true }) {
  const page = { lang: "zh-CN", classList: { add: (name) => { page.hidden = name === "translating"; } }, hidden: false };
  runInNewContext(read("site/language.js"), {
    URLSearchParams, document: { documentElement: page }, location: { search }, navigator: { languages },
    localStorage: { getItem: (key) => { if (!storage) throw new Error("denied"); return key === "kartsim.language" ? saved ?? null : null; } },
  });
  assert.equal(page.hidden, page.lang !== "zh-CN");
  return page.lang;
}

test("the browser's language decides until someone chooses", () => {
  assert.equal(shown({ languages: ["zh-CN", "en"] }), "zh-CN");
  assert.equal(shown({ languages: ["zh-TW"] }), "zh-CN");
  assert.equal(shown({ languages: ["en-GB", "zh-CN"] }), "en");
  assert.equal(shown({ languages: ["ko-KR", "en-US"] }), "ko");
  assert.equal(shown({ languages: ["ko"], storage: false }), "ko");
  // Not one of the three: the next language of the browser, else English.
  assert.equal(shown({ languages: ["ja-JP", "ko"] }), "ko");
  assert.equal(shown({ languages: ["fr", "kok"] }), "en");
  assert.equal(shown({ languages: [] }), "en");
  // A choice, then an address.
  assert.equal(shown({ languages: ["en"], saved: "zh-CN" }), "zh-CN");
  assert.equal(shown({ languages: ["en"], saved: "zh-CN", search: "?lang=ko" }), "ko");
  assert.equal(shown({ languages: ["ko"], saved: "constructor", search: "?lang=xx" }), "ko");
});
