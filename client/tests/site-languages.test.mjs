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

// Exercise the actual download code with a local manifest and no browser or network.
async function downloads(lang, navigator, packages, address = "http://localhost:5173/") {
  const html = read("index.html");
  const rows = [...html.matchAll(/<li data-platform="(\w+)">([\s\S]*?)<\/li>/g)].map(([, platform, body]) => {
    const row = { dataset: { platform }, classList: { add: (name) => { row.highlight = name; } } };
    const elements = { h3: { textContent: platform, dataset: {} } };
    for (const [, name] of body.matchAll(/\bdata-([\w-]+)\b/g)) elements[`[data-${name}]`] = {};
    if (platform === "ios") {
      assert.match(body, /<span data-needs>[^<]+<\/span><strong [^>]*id="ios-signing" data-user-signing>IPA 未签名，请自行签名后再安装。<\/strong>/);
      elements["[data-user-signing]"].id = "ios-signing";
    }
    row.querySelector = (name) => elements[name];
    if (elements["[data-get]"]) elements["[data-get]"].replaceWith = link => { row.link = link; };
    return row;
  });
  const client = {};
  const document = {
    documentElement: { lang }, createElement: () => ({ setAttribute(name, value) { this[name] = value; } }),
    querySelector: (name) => name === "[data-client]" ? client : null,
    querySelectorAll: (name) => name === "[data-platform]" ? rows : [],
  };
  const source = read("site/site.js");
  const logic = source.slice(source.indexOf("const $"), source.indexOf("if (column !== undefined)")) +
    source.slice(source.indexOf("// ---- the downloads"), source.indexOf("// ---- who is there"));
  const requests = [];
  const fetch = async (path) => {
    requests.push(path);
    return { ok: true, json: () => ({ packages }) };
  };
  await runInNewContext(`(async () => { ${logic} })()`, {
    AbortSignal, document, navigator, texts, fetch, URLSearchParams, location: new URL(address),
  });
  assert.deepEqual(requests, ["/download/latest.json"]);
  return { client, ios: rows.find(row => row.dataset.platform === "ios"), rows };
}

test("the device offer and unsigned IPA notice survive loading the four packages", async () => {
  const packages = {
    ios: { file: "KartSim-iOS-arm64.ipa", requires: "iOS 16.1", signing: "user" },
    macos: { file: "Mac.zip" }, windows: { file: "Windows.zip" }, android: { file: "Android.apk" },
  };
  for (const [lang, userAgent, offer] of [["zh-CN", "iPhone", "下载 iOS 客户端"], ["en", "iPad", "Download for iOS"], ["ko", "Macintosh", "iOS용 다운로드"]]) {
    const { client, rows, ios } = await downloads(lang, { userAgent, platform: "MacIntel", maxTouchPoints: 5 }, packages);
    assert.equal(rows.filter(row => row.link).length, 4);
    assert.equal(client.textContent, offer);
    assert.equal(ios.highlight, "yours");
    assert.equal(ios.link.href, "/download/KartSim-iOS-arm64.ipa");
    assert.equal(ios.link["aria-describedby"], "ios-signing");
    assert.equal(ios.querySelector("[data-user-signing]").hidden, false);
    assert.match(ios.querySelector("[data-needs]").textContent, /iOS 16\.1/);
  }
  const missing = await downloads("en", { userAgent: "iPhone" }, {});
  assert.equal(missing.ios.link, undefined);
  assert.equal(missing.ios.querySelector("[data-get]").textContent, "Unavailable");
});

test("all four play links open kartweb.org directly only on the official site", () => {
  const html = read("index.html");
  const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].find(([, code]) => code.includes("kartweb.org/play"));
  assert.ok(script);
  for (const [address, expected] of [
    ["https://kartweb.app/", "https://kartweb.org/play/"],
    ["https://kartweb.app/?lang=ko&download=origin", "https://kartweb.org/play/"],
    ["http://localhost:8780/", "/play/"],
    ["https://kartweb.app.example.org/", "/play/"],
  ]) {
    const links = [...html.matchAll(/<a\b[^>]* href="(\/play\/)"/g)].map(([, href]) => ({ href }));
    assert.equal(links.length, 4);
    const document = { querySelectorAll(selector) {
      assert.equal(selector, 'a[href="/play/"]');
      return links;
    } };
    runInNewContext(script[1], { document, location: new URL(address) });
    for (const link of links) assert.equal(link.href, expected, address);
  }
});

test("the official site uses the resource host for installers and keeps an origin fallback", async () => {
  const packages = {
    macos: { file: "KartSim-1.1.0-macOS-arm64.zip" }, windows: { file: "KartSim-1.1.0-Windows-x64.zip" },
    android: { file: "KartSim-1.1.0-Android-arm64.apk" }, ios: { file: "KartSim-1.1.0-iOS-arm64.ipa" },
  };
  for (const [address, host] of [
    ["https://kartweb.app/", "https://kartweb.org"],
    ["https://kartweb.app/?download=https://example.org/", "https://kartweb.org"],
    ["https://kartweb.app/?lang=ko&download=origin#download", ""],
    ["http://127.0.0.1:5173/", ""],
    ["https://kartweb.app.example.org/", ""],
  ]) {
    const { rows } = await downloads("en", {}, packages, address);
    for (const [platform, { file }] of Object.entries(packages)) {
      assert.equal(rows.find(row => row.dataset.platform === platform).link.href, `${host}/download/${file}`, address);
    }
  }
});

test("installer names cannot change host, directory or package type", async () => {
  for (const file of ["https://example.org/file.ipa", "//example.org/file.ipa", "../file.ipa", "dir\\file.ipa",
    "bad%2ffile.ipa", "file?name=.ipa", "file#name.ipa", ".ipa", "..", "mac.zip", "file.ipa.html", 1]) {
    const { ios } = await downloads("en", {}, { ios: { file } }, "https://kartweb.app/");
    assert.equal(ios.link, undefined, String(file));
    assert.equal(ios.querySelector("[data-get]").textContent, "Unavailable");
  }
});

test("old fullscreen launches find the game while explicit site links stay on the site", () => {
  function redirect({ referrer = "", search = "", hash = "", mode = "fullscreen" } = {}) {
    let target;
    runInNewContext(read("site/old-links.js"), {
      URLSearchParams, navigator: {}, sessionStorage: {}, document: { referrer },
      matchMedia: query => ({ matches: query === `(display-mode: ${mode})` }),
      location: { pathname: "/", search, hash, replace(url) { target = url; } },
    });
    return target;
  }
  assert.equal(redirect(), "/play/");
  assert.equal(redirect({ mode: "standalone" }), "/play/");
  assert.equal(redirect({ search: "?lang=ko" }), undefined);
  assert.equal(redirect({ hash: "#download" }), undefined);
  assert.equal(redirect({ referrer: "https://example.org/" }), undefined);
  assert.equal(redirect({ mode: "browser" }), undefined);
  assert.equal(redirect({ search: "?testmap=abc&lang=en" }), "/play/?testmap=abc&lang=en");
});

test("51.LA loads only on the official home page and initializes after the SDK loads", () => {
  const scripts = [...read("index.html").matchAll(/<script>([\s\S]*?)<\/script>/g)]
    .filter(([, code]) => code.includes("LA_COLLECT"));
  assert.equal(scripts.length, 1);
  for (const [hostname, pathname, expected] of [
    ["kartweb.app", "/", true], ["kartweb.app", "/index.html", true],
    ["127.0.0.1", "/", false], ["kartweb.app", "/play/", false], ["kartweb.app", "/editor.html", false],
  ]) {
    const tags = [], calls = [];
    const window = { LA: { init: (config) => calls.push({ ...config }) } };
    const document = { createElement: (tag) => ({ tag }), head: { append: (el) => tags.push(el) } };
    runInNewContext(scripts[0][1], { location: { hostname, pathname }, document, window });
    assert.equal(tags.length, Number(expected));
    assert.equal(calls.length, 0);
    if (!expected) continue;
    const [sdk] = tags;
    assert.equal(sdk.tag, "script");
    assert.equal(sdk.id, "LA_COLLECT");
    assert.equal(sdk.src, "https://sdk.51.la/js-sdk-pro.min.js");
    assert.equal(sdk.async, true);
    sdk.onload();
    assert.deepEqual(calls, [{ id: "3SGvXOZIZO1zMHcs", ck: "3SGvXOZIZO1zMHcs" }]);
  }
});
