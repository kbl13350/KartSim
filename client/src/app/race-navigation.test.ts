import assert from "node:assert/strict";
import test from "node:test";
import { returnToReady, type RaceApplication } from "./race-navigation";
import type { StoryRaceOutcome } from "../story/story-race";

function fixture(halted: boolean) {
  const events: string[] = [];
  const ready = { homeRequested: false, homePage: "single" };
  const story = {
    restore() {
      events.push("restore");
      ready.homeRequested = true;
      ready.homePage = "single";
    },
    onAbort() { events.push("abort"); },
    onReturn(outcome: StoryRaceOutcome) { events.push("story:" + outcome.finished); },
  };
  const app = {
    shell: { started: true, halted }, racePageTransition: false, ready,
    session: { selection: { story }, lifecycle: { finishElapsedMs: 120_000 } },
    presenter: { afterNextFrame: async (callback: () => unknown) => {
      events.push("frame");
      if (halted) throw new Error("race cannot render");
      return callback();
    } },
    audio: { context: { resume: async () => { events.push("audio"); } } },
    hud: { showDebugText: (message: string) => events.push(message) },
    async enterTimeAttackReady() {
      events.push(ready.homeRequested ? ready.homePage : "practice");
      app.shell.halted = false;
      app.shell.started = false;
    },
  } as unknown as RaceApplication;
  const curtain = () => { events.push("curtain"); return () => events.push("close"); };
  return { app, events, curtain };
}

test("a halted race returns straight to the lobby without a frame, result or chapter window", async () => {
  const { app, events, curtain } = fixture(true);
  await Promise.all([returnToReady(app, curtain), returnToReady(app, curtain)]);
  assert.deepEqual(events, ["restore", "abort", "home"]);
  assert.equal(app.shell.halted, false);
  assert.equal(app.racePageTransition, false);
});

test("a normal story return still presents its last frame and hands back the outcome", async () => {
  const { app, events, curtain } = fixture(false);
  await returnToReady(app, curtain);
  assert.deepEqual(events, ["frame", "curtain", "audio", "restore", "single", "story:true", "close"]);
  assert.equal(app.racePageTransition, false);
});

test("a halted AI or ranked race restores settings without reporting a result", async () => {
  for (const mode of ["aiRace", "ranked"]) {
    const { app, events, curtain } = fixture(true);
    const run = {
      restore() { events.push("restore"); },
      onReturn() { events.push("return"); },
      onResult() { events.push("result"); },
    };
    app.session = { selection: { [mode]: run } };
    await returnToReady(app, curtain);
    assert.deepEqual(events, ["restore", "home"]);
  }
});

test("a failed multiplayer stage releases the room before rebuilding Ready", async () => {
  const { app, events, curtain } = fixture(true);
  app.shell.started = false;
  app.session = {};
  app.ready.multiplayer = {};
  app.ready.closeMultiplayer = (open, restore) => events.push(`close:${open}:${restore}`);
  await returnToReady(app, curtain);
  assert.deepEqual(events, ["close:false:false", "home"]);
});
