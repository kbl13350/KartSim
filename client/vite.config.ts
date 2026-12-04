import { defineConfig, type Plugin } from "vite";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

// Reuse the downloaded assets during development without copying 3.49 GiB
// into the build output. The source project contains the application code.
const projectDir = fileURLToPath(new URL(".", import.meta.url));
const mirrorDir = fileURLToPath(new URL("../mirror", import.meta.url));

// run-lan.sh serves other devices over HTTPS: the game needs a secure context
// (crypto.subtle, crypto.randomUUID, OPFS), and the services are proxied on
// the page origin so those pages can reach them without mixed content. The
// game server WebSocket goes to one game node (listed with a null origin,
// KART_PUBLIC_ORIGIN=same-origin); every other request goes to the data service.
const lanCert = process.env.KART_LAN_CERT;
const lanKey = process.env.KART_LAN_KEY;
const backend = process.env.KART_LAN_BACKEND ?? "http://127.0.0.1:8787";
const gameBackend = process.env.KART_LAN_GAME_BACKEND ?? "http://127.0.0.1:8788";
const lan = lanCert && lanKey ? {
  https: { cert: readFileSync(lanCert), key: readFileSync(lanKey) },
  // Vite tries these in order, so the game node's routes must come first. All are
  // anchored so /multiplayer-config.js stays a static file.
  proxy: {
    "^/multiplayer/ws(?:[?#]|$)": { target: gameBackend, ws: true, xfwd: true },
    // WebRTC signaling goes to the game node too; its media path is UDP, direct.
    "^/multiplayer/offer(?:[?#]|$)": { target: gameBackend, xfwd: true },
    // The global lobby's socket is the data service's (GLOBAL_LOBBY.md).
    "^/multiplayer/lobby/ws(?:[?#]|$)": { target: backend, ws: true, xfwd: true },
    "^/multiplayer/": { target: backend, xfwd: true },
    "^/api/(?:messenger|myroom)/ws(?:[?#]|$)": { target: backend, ws: true, xfwd: true },
    "^/api/": { target: backend, xfwd: true },
  },
} : {};

/**
 * Warns when mirror/p3553 holds other versions of the containers than
 * mirror/__p3553/resources names (a worktree's hand-cloned mirror after a
 * rebase): the game fails on them with "…与资源清单版本不一致". Missing
 * containers (a sparse checkout) are not reported.
 */
function mirrorCheck(): Plugin {
  return {
    name: "kart-mirror-check",
    configureServer(server) {
      let files: Array<{ name: string; size: number }>;
      try {
        files = JSON.parse(readFileSync(new URL("../mirror/__p3553/resources", import.meta.url), "utf8")).files;
      } catch {
        return;
      }
      const wrong: string[] = [];
      for (const file of files) {
        let size: number;
        try { size = statSync(new URL(`../mirror/p3553/${file.name}`, import.meta.url)).size; } catch { continue; }
        if (size !== file.size) wrong.push(`${file.name}（清单 ${file.size}，实际 ${size}）`);
      }
      if (wrong.length) server.config.logger.warn(`mirror/p3553 有 ${wrong.length} 个资源与资源清单版本不一致：` +
        `${wrong.slice(0, 5).join("、")}${wrong.length > 5 ? "…" : ""}`);
    },
  };
}

export default defineConfig({
  define: { __AI_RUNTIME_VERSION__: JSON.stringify(aiRuntimeVersion()) },
  plugins: [mirrorCheck()],
  publicDir: mirrorDir,
  build: {
    copyPublicDir: false, target: "es2022",
    // 地图工坊是第二个页面（editor.html）。
    rollupOptions: { input: { main: fileURLToPath(new URL("index.html", import.meta.url)), editor: fileURLToPath(new URL("editor.html", import.meta.url)) } },
  },
  server: {
    host: "127.0.0.1",
    port: 8780,
    strictPort: true,
    fs: { allow: [projectDir, mirrorDir] },
    ...lan,
  },
});

/** Stamp the physics/data actually bundled, including uncommitted local rule changes. */
function aiRuntimeVersion(): string {
  const hash = createHash("sha256");
  for (const folder of ["app", "driving", "physics", "input", "world", "vehicle", "timeattack", "game/ghost", "resources", "generated"]) {
    const walk = (relative: string): void => {
      for (const entry of readdirSync(new URL(`./src/${relative}/`, import.meta.url), { withFileTypes: true }).sort((a,b) => a.name.localeCompare(b.name))) {
        const name = `${relative}/${entry.name}`;
        if (entry.isDirectory()) walk(name);
        else if (!/\.test\./.test(name) && /\.(ts|js|json|csv)$/.test(name)) hash.update(name).update(readFileSync(new URL(`./src/${name}`, import.meta.url)));
      }
    };
    walk(folder);
  }
  hash.update(readFileSync(new URL("../mirror/__p3553/resources", import.meta.url)));
  return `p3553-ai1-${hash.digest("hex").slice(0,16)}`;
}
