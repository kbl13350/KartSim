#!/usr/bin/env node

// Put the official site (client/site) at the web root of the build and the
// game at /play/: dist/index.html -> dist/play/index.html. The game's own
// files keep their addresses (/assets/, /editor.html, /sw.js, …). The game
// page and the map editor get the game's path in a meta tag, which
// src/app/game-path.ts reads. Running it again on the same build only
// refreshes the site's files.
import { cp, mkdir, readFile, readdir, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const GAME_PATH = "/play/";
// Addresses that belong to the game, to the server or to mounted folders.
// The Docker build has no archive links in dist/ (client/Dockerfile), so
// looking there would not find these.
const RESERVED = ["assets", "editor.html", "sw.js", "manifest.webmanifest", "p3553", "__p3553", "ui",
  "classic-hud", "play", "download", "kart-client", "multiplayer", "api"];

const project = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const isGamePage = (html) => /<main id="app"/.test(html);
const read = (file) => readFile(file, "utf8").catch((error) => {
  if (error?.code === "ENOENT") return undefined;
  throw error;
});

export async function addSite(site, dist) {
  const entries = (await readdir(site).catch(() => [])).filter((name) => !name.startsWith("."));
  if (!entries.includes("index.html")) throw new Error(`The official site has no main page: ${path.join(site, "index.html")}`);

  const gamePage = path.join(dist, GAME_PATH, "index.html");
  const root = await read(path.join(dist, "index.html"));
  const fresh = root !== undefined && isGamePage(root);
  const game = fresh ? root : await read(gamePage);
  if (game === undefined || !isGamePage(game)) throw new Error(`No game page in ${dist}: run "vite build" first`);

  const taken = new Set([...RESERVED, ...(fresh ? await readdir(dist) : [])].filter((name) => name !== "index.html"));
  const conflicts = entries.filter((name) => taken.has(name));
  if (conflicts.length) throw new Error(`Files of the site would replace files of the game: ${conflicts.map((name) => `/${name}`).join(", ")}`);

  if (fresh) {
    await mkdir(path.dirname(gamePage), { recursive: true });
    await rename(path.join(dist, "index.html"), gamePage);
  }
  for (const file of [gamePage, path.join(dist, "editor.html")]) {
    const html = await readFile(file, "utf8");
    if (html.includes('name="kart-game-path"')) continue;
    if (!html.includes("</head>")) throw new Error(`No </head> in ${file}`);
    await writeFile(file, html.replace("</head>", `  <meta name="kart-game-path" content="${GAME_PATH}" />\n  </head>`));
  }
  const manifestFile = path.join(dist, "manifest.webmanifest");
  const manifest = await read(manifestFile);
  if (manifest !== undefined) await writeFile(manifestFile, `${JSON.stringify({ ...JSON.parse(manifest), start_url: GAME_PATH }, null, 2)}\n`);

  for (const name of entries) {
    await rm(path.join(dist, name), { recursive: true, force: true });
    await rm(path.join(dist, `${name}.gz`), { force: true }); // written by precompress-build.mjs for the page before
    await cp(path.join(site, name), path.join(dist, name), { recursive: true, filter: (file) => path.basename(file) !== ".DS_Store" });
  }
  return entries;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const entries = await addSite(path.join(project, "site"), path.join(project, "dist"));
  console.log(`Moved the game to ${GAME_PATH} and added the official site: ${entries.map((name) => `/${name}`).join(", ")}.`);
}
