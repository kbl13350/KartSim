import assert from "node:assert/strict";
import test from "node:test";
import { KART_STORY_PATH, mainMenuBgmChoices } from "./settings-window-assets";

test("the local KartStory track appears exactly once when available and preserves official IDs", () => {
  const lobby = { id: 1, label: "Lobby", path: "sound_/bgm/main/lobby.ogg" };
  const track = { id: 9, label: "Other label", path: "sound_/bgm/main/KartStory.ogg" };
  assert.deepEqual(mainMenuBgmChoices([lobby], path => path === lobby.path), [lobby]);
  assert.deepEqual(mainMenuBgmChoices([lobby], () => true), [
    { id: -1, label: "KARTSTORY", path: KART_STORY_PATH }, lobby,
  ]);
  assert.deepEqual(mainMenuBgmChoices([lobby, track, track], path => path === KART_STORY_PATH), [
    { id: 9, label: "KARTSTORY", path: track.path },
  ]);
});
