import assert from "node:assert/strict";
import test from "node:test";

import { gamePath } from "./game-path";

function pathWith(content?: string): string {
  const saved = globalThis.document;
  Object.assign(globalThis, { document: { querySelector: (selector: string) => {
    assert.equal(selector, 'meta[name="kart-game-path"]');
    return content === undefined ? null : { content };
  } } });
  try { return gamePath(); } finally { Object.assign(globalThis, { document: saved }); }
}

test("the game's path is the one the build wrote into the page, else /", () => {
  assert.equal(pathWith("/play/"), "/play/");
  assert.equal(pathWith(), "/");
  assert.equal(pathWith(""), "/");
});
