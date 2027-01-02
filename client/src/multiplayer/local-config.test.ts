import assert from "node:assert/strict";
import test from "node:test";
import { fetchAuthConfig } from "../account/account-api";
import { createLocalMultiplayerConfig } from "./local-config";

test("the local data service is configured without the downloaded remote config", () => {
  assert.deepEqual(createLocalMultiplayerConfig("http://127.0.0.1:8780"), {
    backendOrigin: "http://127.0.0.1:8787",
    frontendOrigins: ["http://127.0.0.1:8780"], transport: "auto",
  });
  assert.equal(createLocalMultiplayerConfig("http://127.0.0.1:8780",
    { VITE_MULTIPLAYER_TRANSPORT: "websocket" }).transport, "websocket");
  assert.throws(() => createLocalMultiplayerConfig("http://127.0.0.1:8780",
    { VITE_MULTIPLAYER_TRANSPORT: "udp" }));
  assert.deepEqual(createLocalMultiplayerConfig("http://localhost:8780", {
    VITE_MULTIPLAYER_BACKEND_ORIGIN: "http://localhost:9000",
    VITE_MULTIPLAYER_TRANSPORT: "webrtc",
  }).backendOrigin, "http://localhost:9000");
  assert.throws(() => createLocalMultiplayerConfig("https://example.test"));
});

test("LAN play reaches the backend through the page's own origin", () => {
  const lan = { VITE_MULTIPLAYER_SAME_ORIGIN: "1" };
  assert.equal(createLocalMultiplayerConfig("https://192.168.1.8:8780", lan).backendOrigin,
    "https://192.168.1.8:8780");
  assert.equal(createLocalMultiplayerConfig("https://kart-mac.local:8780", lan).backendOrigin,
    "https://kart-mac.local:8780");
});

test("the official CDN page uses the data service and requires its explicit origin", async () => {
  const page = "https://kartweb.org";
  const config = createLocalMultiplayerConfig(page, { VITE_MULTIPLAYER_SAME_ORIGIN: "1" });
  assert.equal(config.backendOrigin, "https://kartweb.app");
  assert.deepEqual(config.frontendOrigins, [page]);
  const auth = (backendOrigin: string | null) => fetchAuthConfig(async url => {
    assert.equal(url, "https://kartweb.app/multiplayer/auth/config");
    return Response.json({ loginRequired: true, backendOrigin });
  }, config.backendOrigin, page);
  assert.equal((await auth("https://kartweb.app")).loginRequired, true);
  await assert.rejects(auth(null), { message: "BACKEND_ORIGIN_MISMATCH" });
});

test("the CDN default only applies to its exact HTTPS origin and respects explicit backends", () => {
  const env = { VITE_MULTIPLAYER_SAME_ORIGIN: "1" };
  for (const page of ["https://kartweb.app", "http://kartweb.org", "https://kartweb.org:8780",
    "https://kartweb.org.example.com", "https://self-hosted.test"]) {
    assert.equal(createLocalMultiplayerConfig(page, env).backendOrigin, page);
  }
  assert.equal(createLocalMultiplayerConfig("https://kartweb.org", {
    ...env, VITE_MULTIPLAYER_BACKEND_ORIGIN: "https://data.test",
  }).backendOrigin, "https://data.test");
});
