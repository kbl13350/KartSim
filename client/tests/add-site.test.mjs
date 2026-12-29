import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";

import { addSite } from "../tools/add-site.mjs";

const page = (body) => `<!doctype html>\n<html>\n  <head>\n    <title>x</title>\n  </head>\n  <body>${body}</body>\n</html>\n`;
const META = '<meta name="kart-game-path" content="/play/" />';

function folders(t, siteFiles) {
  const root = mkdtempSync(path.join(tmpdir(), "kart-site-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const write = (files) => {
    for (const [name, content] of Object.entries(files)) {
      mkdirSync(path.dirname(path.join(root, name)), { recursive: true });
      writeFileSync(path.join(root, name), content);
    }
  };
  write({
    "dist/index.html": page('<main id="app"></main><script type="module" src="/assets/main-1.js"></script>'),
    "dist/editor.html": page('<div id="editor"></div>'), "dist/assets/main-1.js": "game",
    "dist/manifest.webmanifest": '{"start_url":"/","scope":"/"}', ...siteFiles,
  });
  return { site: path.join(root, "site"), dist: path.join(root, "dist"), write,
    read: (name) => readFileSync(path.join(root, name), "utf8"), has: (name) => existsSync(path.join(root, name)) };
}

test("the game moves to /play/ and the site takes the root", async (t) => {
  const files = folders(t, { "site/index.html": page("site"), "site/site/a.css": "a", "site/.DS_Store": "", "site/site/.DS_Store": "" });
  await addSite(files.site, files.dist);
  assert.equal(files.read("dist/index.html"), page("site"));
  assert.equal(files.read("dist/site/a.css"), "a");
  assert.equal(files.has("dist/.DS_Store") || files.has("dist/site/.DS_Store"), false);
  const game = files.read("dist/play/index.html");
  assert.match(game, /<main id="app">/);
  assert.ok(game.indexOf(META) > 0 && game.indexOf(META) < game.indexOf("</head>"));
  assert.ok(files.read("dist/editor.html").includes(META));
  assert.deepEqual(JSON.parse(files.read("dist/manifest.webmanifest")), { start_url: "/play/", scope: "/" });

  // Again on the same build, after an edit of the site and with the .gz files of the first time.
  files.write({ "site/index.html": page("site 2"), "site/site/b.css": "b", "dist/index.html.gz": "old", "dist/site/a.css.gz": "old" });
  await addSite(files.site, files.dist);
  assert.equal(files.read("dist/index.html"), page("site 2"));
  assert.equal(files.read("dist/site/b.css"), "b");
  assert.equal(files.has("dist/index.html.gz") || files.has("dist/site/a.css.gz"), false);
  assert.equal(files.read("dist/play/index.html"), game);
});

test("a site that would replace files of the game is refused before anything changes", async (t) => {
  for (const name of ["assets/x.css", "editor.html", "play/index.html", "download/latest.json", "p3553/a.rho"]) {
    const files = folders(t, { "site/index.html": page("site"), [`site/${name}`]: "x" });
    const before = files.read("dist/index.html");
    await assert.rejects(addSite(files.site, files.dist), new RegExp(`replace files of the game: /${name.split("/")[0]}`));
    assert.equal(files.read("dist/index.html"), before);
    assert.equal(files.has("dist/play"), false);
  }
});

test("a missing site or a missing game page is an error", async (t) => {
  const files = folders(t, { "site/site/a.css": "a" });
  await assert.rejects(addSite(files.site, files.dist), /no main page/);
  files.write({ "site/index.html": page("site"), "dist/index.html": page("site") });
  await assert.rejects(addSite(files.site, files.dist), /No game page/);
});

test("the site, game, editor and installed game share the KartSim logo", async (t) => {
  const home = readFileSync(new URL("../site/index.html", import.meta.url), "utf8");
  const files = folders(t, {
    "site/index.html": home,
    "dist/manifest.webmanifest": JSON.stringify({ id: "/", start_url: "/", scope: "/", display: "fullscreen", icons: [{ src: "/old.svg" }] }),
    "dist/editor.html": page('<div id="editor"></div>').replace("</head>", META + '\n<link rel="icon" href="/old.svg">\n</head>'),
    "dist/editor.html.gz": "stale", "dist/manifest.webmanifest.gz": "stale",
  });
  await addSite(files.site, files.dist);
  assert.equal(home.match(/<img src="\/site\/kartsim-192.png"/g)?.length, 2, "navigation and footer");
  const pages = ["dist/index.html", "dist/play/index.html", "dist/editor.html"];
  const first = pages.map(files.read);
  for (const page of first) {
    const head = page.split("</head>")[0];
    assert.match(head, /<link rel="icon" type="image\/png" sizes="48x48" href="\/site\/kartsim-48.png">/);
    assert.match(head, /<link rel="apple-touch-icon" sizes="180x180" href="\/site\/kartsim-180.png">/);
    assert.match(head, /<link rel="manifest" href="\/manifest.webmanifest">/);
    assert.doesNotMatch(head, /old.svg|site\/icon.svg/);
  }
  assert.ok(first[1].includes('src="/assets/main-1.js"'));
  assert.deepEqual(JSON.parse(files.read("dist/manifest.webmanifest")), {
    id: "/", start_url: "/play/", scope: "/", display: "fullscreen", icons: [
      { src: "/site/kartsim-192.png", sizes: "192x192", type: "image/png" },
      { src: "/site/kartsim-512.png", sizes: "512x512", type: "image/png" },
    ],
  });
  assert.equal(files.has("dist/editor.html.gz") || files.has("dist/manifest.webmanifest.gz"), false);
  await addSite(files.site, files.dist);
  assert.deepEqual(pages.map(files.read), first, "no duplicate icon links or path tags");
  for (const name of ["index.html", "editor.html"])
    assert.doesNotMatch(readFileSync(new URL(`../${name}`, import.meta.url), "utf8"), /\/site\/kartsim-/);
});
