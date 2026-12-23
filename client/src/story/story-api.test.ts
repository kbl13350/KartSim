import test from "node:test";
import assert from "node:assert/strict";
import { AccountServiceError } from "../account/account-api";
import type { BrowserAccountSession } from "../account/browser-session";
import { beginStory, fetchStory, finishStory, multiplayerGoal } from "./story-api";

test("account receipts survive an interruption and stay scoped to the server and account", async () => {
  const local = new Map<string, string>();
  const before = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      setItem: (k: string, v: string) => local.set(k, v),
      getItem: (k: string) => local.get(k) ?? null,
      removeItem: (k: string) => local.delete(k),
    },
  });
  try {
    const stage = { chapter: 61, step: 1, track: "world_R01" };
    const cleared = { chapter_panda: [1] };
    const finish = { key: "receipt", track: stage.track, laps: 1, elapsedMs: 75000 };
    const calls: string[] = [];
    let fail = 503,
      refresh = 0;
    function account(username: string, backendOrigin = "a") {
      return {
        backendOrigin,
        summary: () => ({ account: { username } }),
        async refresh() {
          refresh++;
        },
        async requestJson(url: string, options?: { body: string }) {
          calls.push(url);
          if (url === "/api/story/start") {
            assert.deepEqual(JSON.parse(options!.body), stage);
            return { ...stage, key: finish.key, start: 10000 };
          }
          if (url === "/api/story/finish") {
            assert.deepEqual(JSON.parse(options!.body), finish);
            if (fail) throw new AccountServiceError("STORY_RUN_EXPIRED", fail);
            return { key: finish.key, first: true };
          }
          return { progress: { cleared }, steps: {} };
        },
      } as unknown as BrowserAccountSession;
    }
    const session = account("test");
    assert.equal((await beginStory(session, stage.chapter, stage.step, stage.track)).key, finish.key);
    await assert.rejects(finishStory(session, finish));
    assert.equal(local.size, 1);
    await fetchStory(account("other"));
    await fetchStory(account("test", "other"));
    assert.equal(calls.filter((c) => c.endsWith("/finish")).length, 1);
    fail = 0;
    assert.deepEqual((await fetchStory(account("test"), 61)).progress.cleared, cleared);
    assert.deepEqual(calls.slice(-2), ["/api/story/finish", "/api/story?chapter=61"]);
    assert.equal(refresh, 1);
    assert.equal(local.size, 0);
    fail = 409;
    await assert.rejects(finishStory(session, finish));
    assert.equal(local.size, 0);
  } finally {
    if (before) Object.defineProperty(globalThis, "localStorage", before);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
});

test("distance goals show kilometres while finish goals show counts", () => {
  assert.match(multiplayerGoal({ kind: "distance", goal: 50000, reward: "" }, 23500), /23\.5 \/ 50 公里/);
  assert.match(multiplayerGoal({ kind: "finish", goal: 2, reward: "" }, 1), /完赛 +1 \/ 2 回/);
});
