import assert from "node:assert/strict";
import test from "node:test";
import { encodeRunReplay } from "./ranked-race";
import { storyGhostSources, storyStepResult } from "./ready-story";
import { chapterHeaderShift, currentStoryStep, storyColor, storyMapPages, storyMissionImage,
  storyMissionText, storyPageOf, windowTextWidth, wrapStoryText } from "../ui/story-windows";

const mission = (kind: string, extra: object = {}) => ({ kind, track: "forest_I01", laps: 3,
  timeLimitMs: 0, speed: 0, ...extra });

test("故事关卡通关判定", () => {
  assert.deepEqual(storyStepResult(mission("TimeAttack"), { finished: false, elapsedMs: 0 }, 0),
    { cleared: false, message: "任务失败：没有完成比赛" });
  assert.equal(storyStepResult(mission("TimeAttack"), { finished: true, elapsedMs: 90_000 }, 0)
    .cleared, true);
  assert.equal(storyStepResult(mission("TimeAttack", { timeLimitMs: 26_000 }),
    { finished: true, elapsedMs: 26_500 }, 0).message, "任务失败：没有在规定时间内完成");
  const shadow = mission("Shadow", { rival: { ksv: "x", name: "黑妞" } });
  assert.equal(storyStepResult(shadow, { finished: true, elapsedMs: 113_000 }, 113_550).cleared, true);
  assert.equal(storyStepResult(shadow, { finished: true, elapsedMs: 113_550 }, 113_550).message,
    "任务失败：没有赢过黑妞");
});

test("名次赛按照先发时差检查过线，追击优先采用比赛中的判定", () => {
  const rank = mission("KnockOut", { knockout: { type: "rank", startOffsetMs: 2000 } });
  assert.equal(storyStepResult(rank, { finished: true, elapsedMs: 109_181 }, 111_182).cleared, true);
  assert.equal(storyStepResult(rank, { finished: true, elapsedMs: 109_182 }, 111_182).cleared, false);
  const chase = mission("Tracing", { chase: { startOffsetMs: 3000, distanceM: 30 } });
  for (const cleared of [true, false])
    assert.equal(storyStepResult(chase, { finished: false, cleared, elapsedMs: 40_000 }, 97_325).cleared, cleared);
});

const rivalEquipment = { character: 1, kart: 1, kartPaint: 0, characterColor: 0,
  plate: 0, goggle: 0, balloon: 0, headBand: 0, handGearL: 0, plateText: "", playerName: "x" };

test("对手录像从录制时的起跑槽位出发，玩家让到空槽位", () => {
  const stamps = Array.from({ length: 10 }, (_unused, index) => ({ time: index,
    x: 0, y: -index * 10, z: 500, w: 10_000, qx: 0, qy: 0, qz: 0, status: 0 }));
  const rivalKsv = (startSlot: number) => encodeRunReplay({ record: { stamps } },
    { ...rivalEquipment, startSlot }, "forest_I01", 113_550, 0);
  const catalog = { karts: [{ itemId: 849, path: "kart" }], characters: [{ itemId: 3, path: "rider" }] };
  const shadow = mission("Shadow", { rival: { ksv: "forest_I01_0", kartId: 849, characterId: 3,
    name: "黑妞" } }) as never;
  // A solo rival can also have been recorded in the second slot.
  for (const slot of [0, 1]) {
    const { sources, timeMs } = storyGhostSources(rivalKsv(slot), "forest_I01", shadow, catalog);
    assert.equal(sources[0]!.equipment.startSlot, slot);
    assert.equal(sources[0]!.equipment.kart, 849);
    assert.equal(sources[0]!.equipment.character, 3);
    assert.equal(sources[0]!.equipment.playerName, "黑妞");
    assert.equal(timeMs, 113_550);
  }
});

test("追逃录像只跳过与真实发车位同为零时刻的原点占位帧", () => {
  const grid = { time: 0, x: 300, y: 200, z: 500, w: 10_000, qx: 0, qy: 0, qz: 0, status: 0 };
  const start = { ...grid, x: 0, y: 0, z: -29500 };
  const read = (kind: string, first = start, gridTime = 0) => {
    const stamps = [first, { ...grid, time: gridTime }, { ...grid, time: 10, x: 320 }];
    const bytes = encodeRunReplay({ record: { stamps } }, { ...rivalEquipment, startSlot: 0 },
      "world_R04", 90_000, 0);
    const chase = kind === "Shadow" ? undefined : { startOffsetMs: 1000, distanceM: 20 };
    const { sources } = storyGhostSources(bytes, "world_R04", mission(kind, { chase }),
      { karts: [], characters: [] });
    return (sources[0]!.record as { stamps: typeof stamps }).stamps.map(stamp => stamp.x);
  };
  assert.deepEqual(read("Tracing"), [300, 320]);
  assert.deepEqual(read("Escape"), [300, 320]);
  assert.deepEqual(read("Shadow"), [0, 300, 320]);
  assert.deepEqual(read("Tracing", { ...start, x: 1 }), [1, 300, 320]);
  assert.deepEqual(read("Tracing", start, 1), [0, 300, 320]);
});

test("多人关卡沿用原始场次和公里数格式，通关显示完整目标", () => {
  assert.equal(storyMissionImage(mission("Multi")), "mq_멀티@zz");
  const distance = { amount: 27653, target: 50000 };
  assert.equal(storyMissionText("行驶 50Km %.2fkm / %.2fkm", false, distance),
    "行驶 50Km 27.65km / 50.00km");
  assert.equal(storyMissionText("目标 %.1fKm/50Km", true, distance), "目标 50.0Km/50Km");
  assert.equal(storyMissionText("目标 %d/%d", false, { amount: 4, target: 20 }), "目标 4/20");
  assert.equal(storyMissionText("多人游戏 %d回/10回", false, { amount: 12, target: 10 }),
    "多人游戏 10回/10回");
});

test("任务文字与概要", () => {
  assert.equal(storyMissionText("赛道完成 %d回/%d回", false), "赛道完成 0回/1回");
  assert.equal(storyMissionText("对决胜利 %d回/%d回", true), "对决胜利 1回/1回");
  assert.equal(storyColor("255 42 55 80"), "rgba(42,55,80,1)");
  assert.equal(storyColor(undefined, "black"), "black");
});

test("地图上的车手停在第一个未通关的开放关卡", () => {
  const steps = [1, 2, 3].map(id => ({ id, title: "", synopsis: "", howToClear: "",
    missionText: "", readyStage: `1-${id}`, preConditionIds: id > 1 ? [id - 1] : [],
    otherWayLockIds: [], isFinalStep: id === 3, type: 30, mode: "single" as const }));
  const cleared = new Set([1]);
  const isCleared = (step: { id: number }) => cleared.has(step.id);
  const isOpen = (step: { preConditionIds: number[] }) =>
    step.preConditionIds.length === 0 || step.preConditionIds.some(id => cleared.has(id));
  assert.equal(currentStoryStep(steps, isCleared, isOpen)?.id, 2);
  cleared.add(2).add(3);
  assert.equal(currentStoryStep(steps, isCleared, isOpen)?.id, 3);
  // A fork's locked branch is never where the rider stands: the last cleared step is.
  cleared.delete(3);
  assert.equal(currentStoryStep(steps, isCleared, () => false)?.id, 2);
});

test("剧情文字按宽度换行", () => {
  const context = { measureText: (text: string) => ({ width: text.length * 10 }) } as never;
  assert.deepEqual(wrapStoryText(context, "一二三四五\n六", 30), ["一二三", "四五", "六"]);
});

test("任务类型对应原版任务图", () => {
  assert.equal(storyMissionImage({ kind: "TimeAttack", timeLimitMs: 0 }), "mq_타임어택@zz");
  assert.equal(storyMissionImage({ kind: "TimeAttack", timeLimitMs: 26_000 }), "mq_시간체크@zz");
  assert.equal(storyMissionImage({ kind: "Shadow", timeLimitMs: 0 }), "mq_섀도우@zz");
  assert.equal(storyMissionImage({ kind: "Escape", timeLimitMs: 0 }), "mq_추격@zz");
  assert.equal(storyMissionImage({ kind: "KnockOut", timeLimitMs: 0 }), "mq_넉다운@zz");
});

test("章节标签变长时标题向右让开", () => {
  const measure = () => 20;
  // 发行版 cn 布局：章节标签 x=32，分隔线 x=86，标题 x=102。
  assert.equal(chapterHeaderShift(32, 86, windowTextWidth("章节", 20, measure)), 0);
  assert.equal(chapterHeaderShift(32, 86, windowTextWidth("第一章", 20, measure)), 18);
});

test("宽地图分页：每个关卡都能完整出现在某一页", () => {
  const step = (x: number) => ({ x, y: 0, width: 66, height: 66 });
  // 1536 wide map, 764 wide window; a step at 758 straddles the first edge.
  const rects = [step(100), step(690), step(758), step(1400)];
  const pages = storyMapPages(1536, 764, rects);
  assert.deepEqual(pages, [0, 758, 772]);
  for (const rect of rects) {
    const page = pages[storyPageOf(pages, 764, rect)]!;
    assert.ok(rect.x >= page && rect.x + rect.width <= page + 764, `step at ${rect.x}`);
  }
  assert.deepEqual(storyMapPages(764, 764, rects), [0]);
});
