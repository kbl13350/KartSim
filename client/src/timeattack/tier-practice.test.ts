import test from "node:test";
import assert from "node:assert/strict";
import { startTierPractice } from "./tier-practice";
import { tierChannel, tiers } from "../multiplayer/tier-rules";
import type { ReadyHomeController } from "./ready-home";
import type { StoryRaceRequest } from "../story/story-race";

for (const mode of ["tierSpeed", "tierItem"] as const)
  test(mode + " practice preserves the selected car, course and random group and returns once", async () => {
    const id = tiers.games[mode].levels[0]![0]!;
    const before = { vehicleItemId: 12, trackId: "old" },
      options = { speed: 1 },
      group = { id: "custom" };
    let story: StoryRaceRequest | undefined, selected: unknown, settings: unknown;
    const events: unknown[] = [];
    const c = {
      host: {
        getSelection: () => before,
        getReadyOptions: () => options,
        getLibrary: () => ({ timeAttackTrackCatalog: async () => [{ id, path: "track/" + id }] }),
        shell: { current: "Race" },
        setSelection: (value: unknown) => (selected = value),
        setReadyOptions: (value: unknown) => (settings = value),
      },
      activeRandomGroup: group,
      randomTrackSession: { selectGroup: (v: unknown) => events.push(v) },
      multiplayer: { leaveRoom: async () => true },
      closeMultiplayer: (v: boolean) => events.push(v),
      openMultiplayer: (...args: unknown[]) => events.push(args),
      startRaceFromReady: (s: typeof before & { story: StoryRaceRequest }, opts: { speed: number }) => {
        assert.equal(s.vehicleItemId, 12);
        assert.equal(opts.speed, 7);
        assert.equal(s.trackId, id);
        assert.equal(c.activeRandomGroup, undefined);
        story = s.story;
      },
    } as unknown as ReadyHomeController;
    await startTierPractice(c, "bogus", mode);
    assert.deepEqual(events, []);
    await startTierPractice(c, id, mode);
    assert.ok(story);
    assert.equal(story.onFinish, undefined);
    story.restore?.();
    assert.equal(c.activeRandomGroup, group);
    assert.equal(selected, before);
    assert.equal(settings, options);
    for (let i = 0; i < 2; i++)
      story.onReturn?.({} as Parameters<NonNullable<StoryRaceRequest["onReturn"]>>[0]);
    assert.deepEqual(events, [undefined, false, "custom", [tierChannel(mode), mode]]);
  });
