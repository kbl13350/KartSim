import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const script = readFileSync(new URL("../../mirror/sw.js", import.meta.url), "utf8");
const origin = "https://kartweb.app";
const version = "0123456789abcdef";
const path = `/p3553/track_village_C106.rho?v=${version}`;

// A successful cross-origin fetch exposes only the headers allowed by CORS.
function binary(body = "abcdef", headers = {}, status = 200) {
  const response = new Response(body, { status, headers: {
    "Content-Type": "application/octet-stream", "Content-Length": String(body.length), ...headers,
  } });
  return Object.defineProperty(response, "type", { value: "cors" });
}

function worker(cdn, site = origin) {
  const requests = [], timers = new Set();
  let handle, time = 0;
  runInNewContext(script, {
    URL, Headers, Request, Response, AbortSignal, AbortController, Date: { now: () => time },
    setTimeout(fn, ms) { const timer = { fn, at: time + ms }; timers.add(timer); return timer; },
    clearTimeout(timer) { timers.delete(timer); },
    self: {
      location: { origin: site },
      addEventListener(name, callback) { if (name === "fetch") handle = callback; },
    },
    async fetch(input, init) {
      const request = input instanceof Request ? input : new Request(input, init);
      requests.push(request);
      return new URL(request.url).origin === site ? new Response("origin") : cdn(request);
    },
  }, { filename: "mirror/sw.js" });
  return {
    requests, timers,
    advance(ms) {
      time += ms;
      for (const timer of timers) if (time >= timer.at) { timers.delete(timer); timer.fn(); }
    },
    get(url = path, options) {
      let result;
      const request = new Request(new URL(url, site), options);
      handle({ request, respondWith(promise) { result = promise; } });
      return result;
    },
  };
}

test("only the version and the archive filename reach the resource host", async () => {
  const sw = worker(() => binary());
  for (const name of ["aaa.pk", "track_village_C106.rho", "DataPack2_00000.rho5"]) {
    const response = await sw.get(`/p3553/${name}?v=${version}`, {
      credentials: "include", headers: { Authorization: "private", "X-Extra": "local" },
    });
    const sent = sw.requests.at(-1);
    assert.equal(sent.url, `https://kartweb.org/kart-web/files/${version}/${name}.bin`);
    assert.deepEqual([...sent.headers], []);
    assert.equal(sent.mode, "cors");
    assert.equal(sent.credentials, "omit");
    assert.equal(sent.redirect, "error");
    assert.equal(sent.referrerPolicy, "no-referrer");
    assert.equal(sent.cache, "no-store");
    assert.equal(response.headers.get("X-KartSim-SW"), "archive-cdn");
    assert.equal(await response.text(), "abcdef");
  }
  assert.equal(sw.requests.length, 3);
  assert.equal(sw.timers.size, 0);
});

test("bounded, open-ended and EOF-clipped ranges keep the exact 206 metadata", async () => {
  for (const [range, end] of [["bytes=2-3", 3], ["bytes=2-", 5], ["bytes=2-999", 5]]) {
    const bytes = "abcdef".slice(2, end + 1);
    const contentRange = `bytes 2-${end}/6`;
    const sw = worker(() => binary(bytes, { "Content-Range": contentRange }, 206));
    const response = await sw.get(path, { headers: { Range: range, "X-Private": "local" } });
    assert.deepEqual([...sw.requests[0].headers], [["range", range]]);
    assert.equal(response.status, 206);
    assert.equal(response.headers.get("Content-Range"), contentRange);
    assert.equal(await response.text(), bytes);
  }
});

test("an untrusted or incompatible response retries the original request without altering it", async () => {
  const partial = value => binary("cd", { "Content-Range": value }, 206);
  for (const fail of [
    () => { throw new TypeError("CORS"); },
    () => new Response("no CORS"),
    () => binary("missing", {}, 404),
    () => binary("<html>", { "Content-Type": "text/html; charset=utf-8", "Content-Range": "bytes 2-3/6" }, 206),
    () => binary(),
    () => binary("cd", {}, 206),
    () => partial("bytes 0-1/6"),
    () => partial("bytes 2-4/6"),
    () => partial("bytes 2-3/*"),
    () => partial("bytes 2-3/3"),
    () => binary("cd", { "Content-Length": "7", "Content-Range": "bytes 2-3/6" }, 206),
    () => binary("cd", { "Content-Encoding": "gzip", "Content-Range": "bytes 2-3/6" }, 206),
  ]) {
    const sw = worker(fail);
    const response = await sw.get(path, { headers: { Range: "bytes=2-3", "X-Private": "local" } });
    assert.equal(await response.text(), "origin");
    assert.equal(sw.requests.length, 2);
    const original = sw.requests[1];
    assert.equal(original.url, origin + path);
    assert.equal(original.headers.get("X-Private"), "local");
    assert.equal(original.headers.get("Range"), "bytes=2-3");
    assert.equal(sw.timers.size, 0);
  }
});

test("full downloads reject HTML, redirects, empty payloads and unsolicited partial files", async () => {
  for (const fail of [
    () => binary("<html>", { "Content-Type": "text/html" }),
    () => Object.defineProperty(binary(), "redirected", { value: true }),
    () => binary(""),
    () => binary("cd", { "Content-Range": "bytes 2-3/6" }, 206),
  ]) {
    const sw = worker(fail);
    assert.equal(await (await sw.get()).text(), "origin");
  }
});

test("unsupported paths, queries, ranges and development servers stay on their own origin", async () => {
  const sw = worker(() => binary());
  for (const url of [path.split("?")[0], path + "&v=" + version, path + "&extra=foo", path + "0",
    path.replace(version, "not-a-version"), path.replace("track", "%2Ftrack"), path.replace("track", "a..b")]) {
    assert.equal(await (await sw.get(url)).text(), "origin");
  }
  for (const range of ["bytes=0-1,3-4", "bytes=-4", "bytes=8-2", "bytes=9007199254740992-"]) {
    assert.equal(await (await sw.get(path, { headers: { Range: range } })).text(), "origin");
  }
  assert.equal(sw.requests.every(request => new URL(request.url).origin === origin), true);
  assert.equal(sw.get("/__p3553/resources"), undefined);
  assert.equal(sw.get("/__p3553/archive-index"), undefined);
  assert.equal(sw.get(path, { method: "POST" }), undefined);
  assert.equal(sw.get("https://example.org" + path), undefined);
  const dev = worker(() => binary(), "http://localhost:8780");
  assert.equal(await (await dev.get()).text(), "origin");
});

function stalled(request) {
  return new Promise((_, reject) => request.signal.addEventListener("abort", () => reject(request.signal.reason)));
}

test("a stalled CDN times out once, bypasses the next blocks and later recovers", async () => {
  let tries = 0;
  const sw = worker(request => ++tries === 1 ? stalled(request) : binary());
  const response = sw.get();
  sw.advance(5000);
  assert.equal(await (await response).text(), "origin");
  assert.equal(await (await sw.get()).text(), "origin");
  assert.equal(tries, 1);
  sw.advance(60_000);
  assert.equal(await (await sw.get()).text(), "abcdef");
  assert.equal(tries, 2);
});

test("cancelling a background download never starts a fallback or disables the CDN", async () => {
  const controller = new AbortController();
  const sw = worker(request => sw.requests.length === 1 ? stalled(request) : binary());
  const response = sw.get(path, { signal: controller.signal });
  controller.abort();
  await assert.rejects(response, { name: "AbortError" });
  assert.equal(sw.requests.length, 1);
  assert.equal(sw.timers.size, 0);
  assert.equal(await (await sw.get()).text(), "abcdef");
});
