import assert from "node:assert/strict";
import test from "node:test";
import { V0 as layoutRect } from "../generated/formats.js";
import { node } from "./bml-kit";
import { rankingTrackCard } from "./ranking-ready-window";

test("AI and ranked time attack keep the picture inside the setting background's 348×202 opening", () => {
  const slot = { x: 143, y: 601, width: 372, height: 226 };
  const card = rankingTrackCard(node("TrackCard", {
    trackRect: "12 12 360 214", trackNameRect: "50 185 320 207",
  }));
  const box = layoutRect(card, slot);
  assert.deepEqual(box, slot);
  assert.deepEqual(layoutRect(card.children[0], box), { x: 155, y: 613, width: 348, height: 202 });
  assert.deepEqual(layoutRect(card.children[1], box), { x: 193, y: 786, width: 270, height: 22 });
});

test("track picture and title follow the template's right and bottom edges", () => {
  const card = rankingTrackCard(node("TrackCard", {
    trackRect: "8 6 312 194", trackNameRect: "40 154 290 176",
  }));
  const box = layoutRect(card, { x: 0, y: 0, width: 320, height: 200 });
  assert.deepEqual(layoutRect(card.children[0], box), { x: 8, y: 6, width: 304, height: 188 });
  assert.deepEqual(layoutRect(card.children[1], box), { x: 40, y: 154, width: 250, height: 22 });
});
