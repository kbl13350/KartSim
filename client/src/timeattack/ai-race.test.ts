import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { parseAIInput, AIFrameClock, MAX_AI_FILE_BYTES } from "./ai-input-file";
import { resetAIRace, captureAIResult, type AIRaceRequest, type AIRaceResultHost } from "./ai-race";
import { TimeAttackLifecycle, type TimeAttackAction } from "./lifecycle";
import { DrivingInputAccumulator } from "../input/driving-input";
import { drainTimeAttackDrivingInput, routeBaseDrivingCommand, routeTimeAttackDrivingCommand,
  routeTimeAttackRaceCommand, timeAttackDrivingSnapshot } from "./driving-input-bridge";
import { updateTimeAttackDriving } from "./driving-loop";
import { decodeReplayFile } from "./replay-file";
import { showTimeAttackResult } from "./action-dispatch";
import { GhostPoseRecorder, GhostParticipantStream, GhostRecorder } from "./ghost-runtime";
import { applyRaceOptions } from "../app/race-configuration";
import { toggleRacePause } from "../app/application-controls";

const fixture = () => readFileSync(new URL("../../../testdata/ai-runs/input.json", import.meta.url));
const parsedFixture = () => JSON.parse(fixture().toString());
const bytes = (value: unknown) => new TextEncoder().encode(JSON.stringify(value));
/** The fixture written in 8 ms ticks: the same key events, on ticks that are half as long. */
const fixture8 = () => {
  const file = parsedFixture(); file.timing.tickMs = 8;
  for (const tick of file.ticks) tick.timeMs = tick.tick * 8;
  return bytes(file);
};

test("AI input accepts ordered pulses and ignores imported physics/positions/results", () => {
  const input = parseAIInput(fixture());
  assert.equal(input.trackId, "village_R01"); assert.equal(input.kartId, 1587);
  assert.equal(input.laps, 2); assert.equal(input.durationMs, 32); assert.equal(input.tickMs, 16);
  assert.deepEqual(input.ticks[0]!.slice(-2), [{ action: 5, down: true }, { action: 5, down: false }]);
  assert.equal("environment" in input, false); assert.equal("raceMs" in input, false); assert.equal("start" in input, false);
});
test("AI input accepts a recording in 8 ms ticks and keeps its tick length", () => {
  const input = parseAIInput(fixture8());
  assert.equal(input.tickMs, 8); assert.equal(input.durationMs, 16);
  assert.deepEqual(input.ticks, parseAIInput(fixture()).ticks);
  // Ten minutes are 75,000 ticks of 8 ms; one more is too long.
  const long = (ticks: number) => { const file = parsedFixture(); file.timing.tickMs = 8;
    file.ticks = Array.from({ length: ticks }, (_, tick) => ({ tick, timeMs: tick * 8, edges: [] })); return bytes(file); };
  assert.equal(parseAIInput(long(75_000)).durationMs, 600_000);
  assert.throws(() => parseAIInput(long(75_001)));
  // A file's times have to be in its own tick length: neither 16 ms steps in an 8 ms file, nor the reverse.
  for (const change of [(f: any) => { f.timing.tickMs = 8; }, (f: any) => { f.ticks[1].timeMs = 8; },
    (f: any) => { f.timing.tickMs = 4; }, (f: any) => { f.timing.tickMs = "8"; }, (f: any) => { delete f.timing.tickMs; },
  ]) { const file = parsedFixture(); change(file); assert.throws(() => parseAIInput(bytes(file))); }
});
test("AI input rejects malformed timelines, unsupported events/configuration and size", () => {
  for (const change of [
    (f: any) => { f.ticks[1].timeMs = 17; }, (f: any) => { delete f.ticks[0].edges; },
    (f: any) => { f.ticks[0].edges[0].action = 999; }, (f: any) => { f.ticks[0].edges[0].down = 1; },
    (f: any) => { f.race.kart.itemId = 1; }, (f: any) => { f.race.laps = 0; },
    (f: any) => { f.conversion.sourceConfiguration.speed = -1; }, (f: any) => { f.conversion.sourceConfiguration.startSlot = 9; },
    (f: any) => { f.timing.tickMs = 64; }, (f: any) => { f.ticks = []; },
    (f: any) => { f.conversion.sourceConfiguration.region = "unknown"; },
  ]) { const file = parsedFixture(); change(file); assert.throws(() => parseAIInput(bytes(file))); }
  assert.throws(() => parseAIInput(new Uint8Array(MAX_AI_FILE_BYTES + 1)));
  assert.throws(() => parseAIInput(Uint8Array.of(0xff)));
});
test("user attachment preserves all 5770 ticks and 2666 edges", { skip: !process.env.AI_INPUT_FIXTURE }, () => {
  const input = parseAIInput(readFileSync(process.env.AI_INPUT_FIXTURE!));
  assert.equal(input.ticks.length, 5770); assert.equal(input.ticks.flat().length, 2666);
  assert.equal(input.durationMs, 92320); assert.equal(input.kartId, 1587); assert.equal(input.laps, 2);
});

function harness(finish = true, recording: Uint8Array = fixture()) {
  const lifecycle = new TimeAttackLifecycle(), accumulator = new DrivingInputAccumulator();
  const commands: unknown[] = [], steps: unknown[] = [];
  let lap = 1, returned = 0, saved = 0;
  const ai: AIRaceRequest = { id: 1, input: parseAIInput(recording), cursor: 0, clock: new AIFrameClock(),
    restore() {}, onReturn() {}, onResult() { saved++; } };
  const session = { selection: { aiRace: ai }, lifecycle, coordinator: { run(now: number, snapshot: unknown) {
    if (lifecycle.phase === 2) { steps.push({ now, snapshot: { ...snapshot as object } }); if (finish && steps.length === 2) lap = 3; }
    return { schedule: { nowMs: now }, route: { lap } };
  } } };
  resetAIRace(lifecycle, session.selection, 1000);
  const physics = { body: { position: {} }, synchronizeClock() {}, consumeRailResetRequest: () => false,
    consumeSpeedSlotReordered: () => false, updateModeInventory: () => false, timeAttackTeamGaugeSettledAtMs: () => 0,
    handleDrivingCommand(command: unknown) { commands.push(command); }, startRaceBooster() { commands.push("start-booster"); },
    startPlayBooster() {}, cancelControls() {}, setRaceMotionLocked() {} };
  const inputDeps = { racingPhase: 2, forwardAction: 2, activeRace: () => true,
    acceptsTimeAttackInput: () => true, isTachometer: (_: unknown): _ is never => false };
  const inputHost = { input: { drain: () => ({ cancelled: true, transitions: [{ action: 3, down: true }] }) },
    drivingInput: accumulator, getPhysics: () => physics, getLifecycle: () => lifecycle, getLampFlares: () => undefined,
    getTachometer: () => undefined, autoForward: { apply() { throw Error("human assistance applied"); } },
    nitroSeamless: { press() { throw Error("human assistance applied"); } } };
  const bridge: any = { host: inputHost,
    handleDrivingCommand: (c: any, now: number, time: number) => routeTimeAttackDrivingCommand(bridge,c,now,time,inputDeps),
    handleBaseDrivingCommand: (c: any) => routeBaseDrivingCommand(bridge,c),
    handleTimeAttackDrivingCommand: (c: any, now: number, time: number) => routeTimeAttackRaceCommand(bridge,c,now,time,inputDeps),
    getDrivingSnapshot: () => timeAttackDrivingSnapshot(bridge), resetTacho1InputMode() {} };
  const stamps = [{ time: 0, x: 0, y: 0, z: 0, w: 0, qx: 0, qy: 0, qz: 0, status: 0 }];
  const host: any = { session, shell: { started: true, halted: false },
    getPhysics: () => physics, getTrack: () => ({ data: { lapTarget: 2 }, getRouteState: () => ({ lap }) }),
    advanceResetCompletion() {}, handleTimeAttackActions(actions: TimeAttackAction[]) {
      for (const action of actions) if (action.kind === "finish") lifecycle.acceptLocalCompletion();
    }, drainDrivingInput: (now: number, time: number) => drainTimeAttackDrivingInput(bridge,now,time,inputDeps),
    getDrivingSnapshot: () => bridge.getDrivingSnapshot(), updateActiveRaceCamera() {},
    updateTimeAttackRoute(now: number, old: number, next: number) {
      if (old !== next) host.handleTimeAttackActions(lifecycle.tick({ rawNowMs: now, routeProgress: next, finishThreshold: 2, currentLap: next, totalLaps: 2 }));
    }, ghostRecorder: { update(now: number) {
      const t = Math.max(0, Math.floor((now-lifecycle.startAtMs+7000)/100));
      if (t>stamps.at(-1)!.time) stamps.push({ ...stamps[0]!, time:t });
    }, finish: () => [{ record: { stamps } }] },
    currentGhostEquipment: () => ({ kart: 1587, character: 1, playerName: "tester", plateText: "", startSlot: 0 }),
    warpNext: { tick() {}, presentationVisible: () => true, blackBarRatio: () => 0 },
    applyWarpNextActions() {}, audio: {}, presentationClockMs: 0, kartView: { root: { visible: true } },
    returnToReady: async () => { returned++; } };
  const stage: any = { host, checkLowHeightReset() {}, checkAutomaticReset() {}, initiateSpeedReset() {}, lastTeamGaugeSettledAtMs: 0 };
  const update = (now: number) => updateTimeAttackDriving(stage,now,{ isDrivingPhase: p => p>=1 && p<=3,
    isRaceFinished: () => lifecycle.phase>=3, countdownPhase:1, finishAcceptedPhase:3, refreshTachometer() {} });
  return { ai, lifecycle, commands, steps, host, update, counts: () => ({ saved, returned }) };
}
test("AI v1 recordings keep one drift request per Shift hold across ticks", () => {
  const f = parsedFixture();
  f.ticks[0].edges = [{ action: 1, down: true }, { action: 4, down: true }];
  f.ticks[1].edges = [{ action: 1, down: false }, { action: 0, down: true }];
  const h = harness(true, bytes(f));
  for (let wall = 1000; !h.ai.result && wall < 12000; wall += 16) {
    h.ai.clock.advance(wall, false, h.update, () => h.lifecycle.phase === 1 ? h.lifecycle.startAtMs : undefined);
  }
  assert.equal(h.ai.cursor, 2);
  assert.deepEqual(h.commands.filter((command: any) => command.kind === "drift-start"),
    [{ kind: "drift-start", direction: -1 }]);
});
test("AI race is identical at 30/60/144 Hz and with stalls; human controls cannot change it", () => {
  const outputs = [30,60,144].map(fps => {
    const h=harness(); let wall=1000; h.ai.clock.advance(wall,false,h.update);
    for(let i=0; !h.ai.result && i<5000; i++) {
      wall+=1000/fps+(i===100?350:0);
      h.ai.clock.advance(wall,false,now=>{h.update(now);return !h.ai.result;},()=>h.lifecycle.phase===1?h.lifecycle.startAtMs:undefined);
    }
    assert.equal(h.ai.error,undefined); assert.equal(h.ai.result?.elapsedMs,32); assert.equal(h.ai.result?.status,"finished");
    assert.deepEqual(h.counts(),{saved:1,returned:1});
    assert.equal(h.commands.filter((c:any)=>c.kind==="use-item-or-booster").length,1);
    assert.equal(h.commands.filter((c:any)=>c.kind==="instant-acceleration").length,1);
    assert.equal(h.commands.some((c:any)=>c.kind==="reverse-down"),false);
    const replay=decodeReplayFile(h.ai.replay!).recording;
    assert.equal(replay.bestTimeMs,32); assert.equal(replay.trackName,"village_R01");
    assert.equal(replay.players[0]!.equipment.kart,1587); assert.equal(replay.records[0]!.stamps.at(-1)!.time,70);
    return { commands:h.commands,steps:h.steps };
  });
  assert.deepEqual(outputs[0],outputs[1]);assert.deepEqual(outputs[1],outputs[2]);
});
test("an 8 ms recording runs in 8 ms steps, at any frame rate, and its time counts 8 ms ticks", () => {
  const outputs = [30,60,144].map(fps => {
    const h=harness(true,fixture8()); let wall=1000; h.ai.clock.advance(wall,false,h.update);
    for(let i=0; !h.ai.result && i<5000; i++) {
      wall+=1000/fps+(i===100?350:0);
      h.ai.clock.advance(wall,false,now=>{h.update(now);return !h.ai.result;},()=>h.lifecycle.phase===1?h.lifecycle.startAtMs:undefined);
    }
    assert.equal(h.ai.clock.tickMs,8); assert.equal(h.ai.error,undefined);
    assert.equal(h.ai.result?.status,"finished"); assert.equal(h.ai.result?.elapsedMs,16); assert.equal(h.ai.result?.runMs,16);
    assert.deepEqual(h.steps.map((step:any)=>step.now-h.lifecycle.startAtMs),[8,16]);
    assert.equal(decodeReplayFile(h.ai.replay!).recording.bestTimeMs,16);
    return { commands:h.commands,steps:h.steps };
  });
  assert.deepEqual(outputs[0],outputs[1]);assert.deepEqual(outputs[1],outputs[2]);
  // The same key events as the 16 ms fixture, sent to the kart in the same order.
  const sixteen=harness(); let wall=1000; sixteen.ai.clock.advance(wall,false,sixteen.update);
  for(let i=0; !sixteen.ai.result && i<5000; i++) { wall+=16;
    sixteen.ai.clock.advance(wall,false,now=>{sixteen.update(now);return !sixteen.ai.result;},()=>sixteen.lifecycle.phase===1?sixteen.lifecycle.startAtMs:undefined); }
  assert.equal(sixteen.ai.clock.tickMs,16);
  assert.deepEqual(sixteen.steps.map((step:any)=>step.now-sixteen.lifecycle.startAtMs),[16,32]);
  assert.deepEqual(outputs[0]!.commands,sixteen.commands);
});
test("exhausted inputs produce an unfinished KSV and cannot enter normal settlement", () => {
  const h=harness(false); h.update(1000);
  for(let now=1016;!h.ai.result && now<9000;now+=now===7992?8:16)h.update(now);
  assert.equal(h.ai.result?.status,"unfinished");assert.equal(h.ai.result?.elapsedMs,0);
  assert.equal(decodeReplayFile(h.ai.replay!).recording.bestTimeMs,0);
  assert.doesNotThrow(()=>showTimeAttackResult({host:h.host} as never,{} as never,0));
  captureAIResult(h.host as AIRaceResultHost,true); assert.equal(h.ai.result?.status,"unfinished");
});
test("pause/hidden intervals do not consume input budget; restarting clears the run", () => {
  const clock=new AIFrameClock();clock.reset(1000);const times:number[]=[];
  clock.advance(1000,false,n=>{times.push(n);});clock.advance(1032,false,n=>{times.push(n);});
  clock.advance(11032,true,()=>assert.fail());clock.suspend();clock.advance(21032,false,()=>assert.fail());
  clock.advance(21048,false,n=>{times.push(n);});assert.deepEqual(times,[1016,1032,1048]);
  // A clock reset for an 8 ms recording steps in 8 ms; one reset without a tick length is back at 16.
  clock.reset(2000,8);const fine:number[]=[];
  clock.advance(2000,false,n=>{fine.push(n);});clock.advance(2020,false,n=>{fine.push(n);});clock.advance(2032,false,n=>{fine.push(n);});
  assert.deepEqual(fine,[2008,2016,2024,2032]);
  clock.reset(3000);assert.equal(clock.tickMs,16);clock.reset(3000,5);assert.equal(clock.tickMs,16);
  const h=harness();h.ai.cursor=1;h.ai.error="old";resetAIRace(h.lifecycle,h.host.session.selection,9999);
  assert.equal(h.ai.cursor,0);assert.equal(h.ai.clock.now,9999);assert.equal(h.ai.error,undefined);
  captureAIResult(h.host as AIRaceResultHost,true);assert.equal(h.ai.result?.status,"cancelled");assert.equal(h.ai.replay,undefined);
});

test("AI recorder retains ten minutes of input plus the complete countdown", () => {
  const dependencies = { interpolatePose: (_: any, current: any) => current, encodeStamp: (pose: any) => pose };
  const recorder = new GhostRecorder(1500, () => new GhostParticipantStream(new GhostPoseRecorder(1500, dependencies)));
  recorder.addParticipant({ equipment: {}, startSlot: 0, recordingDurationMs: 607100, sample: timeMs => ({ timeMs }) });
  for (let time=0;time<=607000;time+=100) recorder.update(time);
  assert.equal((recorder.finish()[0]!.record as any).stamps.at(-1).timeMs,607000);
  const ordinary = new GhostPoseRecorder(1500,dependencies); ordinary.update({ timeMs:0 }); ordinary.update({ timeMs:600000 });
  assert.equal(ordinary.stopped,true);
});

test("AI factory rules disable automatic dual boost without modifying user settings", () => {
  const configured:boolean[]=[];
  const host:any={session:{selection:{aiRace:{}}},gameOptions:{toonLine:false,dualBoostAuto:true},getPhysics:()=>({setDualBoostAuto:(value:boolean)=>configured.push(value)})};
  const deps:any={setToonLinesEnabled(){},isManualBoostTachometer:()=>false};
  applyRaceOptions({host},1587,deps); host.session.selection={}; applyRaceOptions({host},1587,deps);
  assert.deepEqual(configured,[false,true]); assert.equal(host.gameOptions.dualBoostAuto,true);
});

test("AI countdown can pause and resume without changing its simulation clock", () => {
  const h=harness(); h.update(1000);
  const host:any={session:h.host.session,shell:{current:"Racing",halted:false},paused:false,
    audio:{},handleTimeAttackActions(){}};
  const before=h.ai.clock.now;
  toggleRacePause(host,()=>99999,5);assert.equal(host.paused,true);assert.equal(h.lifecycle.phase,1);
  toggleRacePause(host,()=>111111,5);assert.equal(host.paused,false);assert.equal(h.ai.clock.now,before);
});

test("only untagged recordings default to legacy physics, independently of tick length", () => {
  for (const source of [fixture(), fixture8()]) {
    const file = JSON.parse(new TextDecoder().decode(source));
    assert.equal(parseAIInput(source).physicsVersion, 1);
    for (const physicsVersion of [1, 2])
      assert.equal(parseAIInput(bytes({ ...file, physicsVersion })).physicsVersion, physicsVersion);
    for (const physicsVersion of [0, 3, 1.5, "2", null, true, {}])
      assert.throws(() => parseAIInput(bytes({ ...file, physicsVersion })), /physicsVersion/);
  }
});
