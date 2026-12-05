import assert from "node:assert/strict";
import { shortestBranchForks } from "./route-shortcuts";

const sections = [
  { length: 10, outgoing: [{ section: 1 }, { section: 2 }] },
  { length: 100, outgoing: [{ section: 3 }] },
  { length: 5, outgoing: [{ section: 3 }] },
  { length: 10, outgoing: [{ section: 0 }] },
];
assert.deepEqual(shortestBranchForks(sections, 0), [{ section: 0, preferred: 2 }]);

// A dead end is not a shortcut even when its first section is shorter.
const deadEnd = [
  { length: 10, outgoing: [{ section: 1 }, { section: 2 }] },
  { length: 1, outgoing: [] },
  { length: 40, outgoing: [{ section: 3 }] },
  { length: 10, outgoing: [{ section: 0 }] },
];
assert.deepEqual(shortestBranchForks(deadEnd, 0), [{ section: 0, preferred: 2 }]);

// A fork with no reachable continuation keeps its original first edge.
const unreachable = [
  { length: 10, outgoing: [{ section: 1 }, { section: 2 }] },
  { length: 1, outgoing: [] },
  { length: 2, outgoing: [] },
];
assert.deepEqual(shortestBranchForks(unreachable, 0), [{ section: 0, preferred: 1 }]);
console.log("PASS shortest branch selection ignores dead ends and keeps a fallback");
