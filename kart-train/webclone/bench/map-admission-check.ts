import assert from "node:assert/strict";
import { blockingRuntimeIssues } from "../KartSim-src/client/kartenv";

const xml = (name: string, attributes: [string, string][], children: any[] = []) =>
  ({ name, attributes: attributes.map(([n, value]) => ({ name: n, value })), children });

const movable = (name: string, ordinal: number | undefined, type?: string) => ({
  kind: "ToMovableObject", name, instanceOrdinal: ordinal,
  property: type === undefined ? undefined : xml("property", [], [xml("object", [["type", type]])]),
});

const issue = (label: string, type: string) =>
  `ToMovableObject ${label} 的 object type=${type} consumer 尚未闭合`;

const parsed = { root: { kind: "track", name: "track", scene: {} as never, trackObjects: [
  movable("inert-a", 1),                       // no property node: the release reads type=<missing>
  movable("", 12, "dummy"),
  movable("inert-a-2", 2, "dummy"),            // must not be matched by the "inert-a" label
  movable("evt", 3, "event"),
  movable("trap", 4, "waterMine"),
  { kind: "ToLucci", name: "coin" },
] } };

const issues = [
  issue("inert-a", "<missing>"),
  issue("#12", "dummy"),
  issue("inert-a-2", "dummy"),
  issue("evt", "event"),
  issue("trap", "waterMine"),
  "ToLucci coin 的 runtime consumer 尚未闭合",
];

assert.deepEqual(blockingRuntimeIssues(parsed, issues), [
  issue("evt", "event"),
  issue("trap", "waterMine"),
  "ToLucci coin 的 runtime consumer 尚未闭合",
], "visual-only movable objects must not block; every other issue must stay");

// A map blocked only by visual-only objects is now admissible.
assert.deepEqual(blockingRuntimeIssues(parsed, [issue("inert-a", "<missing>"), issue("#12", "dummy")]), []);

// A real runtime object that shares a visual-only object's name still blocks.
assert.deepEqual(blockingRuntimeIssues(parsed, [issue("inert-a", "event")]), [issue("inert-a", "event")]);

// Untyped objects still block under their own kinds.
assert.deepEqual(blockingRuntimeIssues({ root: { trackObjects: [] } }, issues), issues);

console.log("PASS missing/dummy movables are visual-only; event, hazards and other kinds still block");
