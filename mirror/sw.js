// Routes local KartSim archive downloads through a Service Worker. The game
// already stores large containers in OPFS, so this worker only caches the
// small, content-hashed WASM decoder.
const WASM_CACHE = "kartsim-wasm-v1";
const WASM_PATH = "/assets/motor-vorbis-B0OpSz3w.wasm";
const ARCHIVE_PATH = /^\/p3553\/(?:[^/]+\.rho5?|aaa\.pk)$/i;
const ARCHIVE_HOST = "https://kartweb.org/kart-web/files/";
let retryArchivesAt = 0;

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names
          .filter((name) => name.startsWith("kartsim-wasm-") && name !== WASM_CACHE)
          .map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (ARCHIVE_PATH.test(url.pathname)) {
    event.respondWith(loadArchive(request, url));
  } else if (url.pathname === WASM_PATH) {
    event.respondWith(loadWasm(request));
  }
});

// The OPFS reader stops using ranges for the rest of the session if it sees
// a whole file in reply to a range. Check the CDN response before handing it on.
function validArchive(response, range) {
  if (response.type !== "cors" || response.redirected || !response.body) return false;
  const headers = response.headers;
  const length = Number(headers.get("Content-Length"));
  if (!Number.isSafeInteger(length) || length <= 0 ||
      !/^(?:application|binary)\/octet-stream(?:;|$)/i.test(headers.get("Content-Type")) ||
      (headers.get("Content-Encoding") || "identity") !== "identity") return false;
  if (!range) return response.status === 200 && !headers.has("Content-Range");
  const match = /^bytes (\d+)-(\d+)\/(\d+)$/i.exec(headers.get("Content-Range"));
  if (response.status !== 206 || !match) return false;
  const start = Number(match[1]), end = Number(match[2]), size = Number(match[3]);
  // An open end (resume) and an end beyond EOF both stop at the last byte.
  return Number.isSafeInteger(size) && start === Number(range[1]) && start < size &&
    end === Math.min(Number(range[2] || size - 1), size - 1) && length === end - start + 1;
}

async function loadArchive(request, url) {
  const version = /^\?v=([a-f0-9]{16})$/.exec(url.search);
  const name = /^\/p3553\/(\w[\w.-]*\.rho5?|aaa\.pk)$/.exec(url.pathname)?.[1];
  const header = request.headers.get("Range");
  const range = /^bytes=(\d+)-(\d*)$/i.exec(header);
  const singleRange = range && Number.isSafeInteger(Number(range[1])) &&
    (!range[2] || (Number.isSafeInteger(Number(range[2])) && Number(range[2]) >= Number(range[1])));
  if (url.origin === "https://kartweb.app" && request.mode === "cors" && request.destination === "" &&
      version && name && !name.includes("..") && (header === null || singleRange) &&
      Date.now() >= retryArchivesAt && typeof AbortSignal.any === "function") {
    request.signal.throwIfAborted();
    const timeout = new AbortController();
    const timer = setTimeout(() => timeout.abort(), 5000);
    try {
      // The version must be part of the path. The CDN can ignore query strings.
      const response = await fetch(`${ARCHIVE_HOST}${version[1]}/${name}.bin`, {
        mode: "cors", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer",
        cache: "no-store", headers: range ? { Range: header } : {},
        signal: AbortSignal.any([request.signal, timeout.signal]),
      });
      if (validArchive(response, range)) return tagged(response, "archive-cdn");
      response.body?.cancel().catch(() => {});
    } catch {
      // A network or CORS failure should cost one attempt, not one per block.
    } finally {
      // Only bound the wait for headers. Large downloads continue streaming.
      clearTimeout(timer);
    }
    request.signal.throwIfAborted();
    retryArchivesAt = Date.now() + 60_000;
  }
  return tagged(await fetch(request), "archive");
}

async function loadWasm(request) {
  // A partial request cannot be answered with a cached full-file 200 response.
  if (request.headers.has("range")) {
    return tagged(await fetch(request), "wasm-network");
  }

  let cache;
  try {
    cache = await caches.open(WASM_CACHE);
    const hit = await cache.match(request);
    if (hit) return tagged(hit, "wasm-cache");
  } catch (error) {
    console.warn("KartSim WASM cache unavailable", error);
  }

  const response = await fetch(request);
  if (cache && response.status === 200) {
    try {
      await cache.put(request, response.clone());
    } catch (error) {
      console.warn("KartSim WASM cache write failed", error);
    }
  }
  return tagged(response, "wasm-network");
}

function tagged(response, route) {
  if (response.status !== 200 && response.status !== 206) return response;
  const headers = new Headers(response.headers);
  headers.set("X-KartSim-SW", route);
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}
