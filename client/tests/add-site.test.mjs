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
