import assert from "node:assert/strict";
import test from "node:test";

import { AI_TRAINING_ROOM_URL, isLocalDeployment } from "./local-deployment";

test("本地部署只认本机地址；线上和局域网地址都不是", () => {
  for (const hostname of ["localhost", "127.0.0.1", "[::1]"]) assert.equal(isLocalDeployment({ hostname }), true, hostname);
  for (const hostname of ["kartsim.example.com", "192.168.1.20", "kartsim.localhost", "localhost.example.com", ""])
    assert.equal(isLocalDeployment({ hostname }), false, hostname);
  assert.equal(isLocalDeployment({}), false);
  assert.equal(isLocalDeployment(undefined), false, "no window: tests and the server side");
  assert.equal(new URL(AI_TRAINING_ROOM_URL).hostname, "127.0.0.1", "the AI 训练室 is reached on this computer only");
});
