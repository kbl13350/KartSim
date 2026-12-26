// Races that neither the web's tests nor the random ones are sure to make.
import { controllerFixture, pose, settle } from "./recorder";
import test from "./shim";

type Any = any;
const MAGNET = 5, ahead = (now: number) => pose({ x: (now - 200) / 90, y: 0, z: 60 + (now - 200) / 20 });   // the other kart drives on

/** Two magnets, the second used `at` ms after the start; `events` is what the physics tells of it. */
async function magnets(at: number, before: Any[]): Promise<void> {
  const f: Any = controllerFixture({ capacity: 2 }), effects = f.physics.itemEffects;
  let slots = [MAGNET, MAGNET], uses = 0;
  f.connection.reply = ({ action, fields }: Any) => ({ type: "item", action: action === "use" ? "used" : "slots", slots, slotRounds: [0, 0],
    ...(action === "use" ? { playerId: "self", useId: ++uses, itemId: fields.itemId, targets: [fields.targetId], startAt: f.state.now + 1000, etaMs: 0 } : {}) });
  f.connection.emit({ action: "slots", slots, slotRounds: [0, 0], reason: "gain", itemId: MAGNET, playerId: "self" });
  const drive = (from: number, to: number) => {
    for (let now = from; now < to; now += 16) { f.state.now = effects.clockMs = now; f.poses.set("rival", ahead(now)); f.controller.update(now); }
  };
  const pull = async (press: number, events: Any[], left: number[]) => {
    f.controller.handleCommand({ kind: "use", phase: "press" }, press);
    drive(press, press + 600);
    slots = left;
    f.controller.handleCommand({ kind: "use", phase: "release" }, f.state.now);
    await settle();
    const now = f.state.now;
    effects.events.push(...events.map(event => ({ kind: "pull", atMs: now, ...event })), { kind: "pull", phase: "start", atMs: now });
    effects.effects.set("pull", { startMs: now, endMs: now + 3000 });
  };
  drive(100, 200);
  await pull(200, [], [MAGNET, -1]);
  drive(816, at);
  await pull(at, before, [-1, -1]);
  drive(at + 616, at + 3400);
}

test("a second magnet while the first still pulls", () => magnets(1200, [{ phase: "end", reason: "replaced" }]));
test("a second magnet in the frame in which the first has arrived", () => magnets(2400, [{ phase: "end", reason: "arrived" }]));
