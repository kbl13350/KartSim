import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { loadResourceLibrary } from "../tools/economy-export/resource-library.mjs";
import { storyDialogueLoaders } from "../src/i18n/catalogs/story-dialogue/index.ts";
import { itemNameTranslations } from "../src/i18n/catalogs/item-names.ts";
import { storyMenuTranslations } from "../src/i18n/catalogs/story-menu.ts";
import { storyChapterCardPaths } from "../src/story/story-card-art.ts";
import { storySpeakerText } from "../src/story/story-dialogue-text.ts";
import { storyPrizeText } from "../src/story/story-prize-text.ts";
import { clearStoryStep, emptyStoryProgress, isChapterCleared, isChapterOpen, isStepAvailable,
  parseStoryProgress, requiredStepCount } from "../src/story/story-progress.ts";

const root = fileURLToPath(new URL("../../", import.meta.url));
const chapter = "chapter_panda";

test("未知的尖端城市 opens from a new profile and all 20 steps resolve their actual race assets", {
  skip: !existsSync(root + "mirror/p3553/scenario_panda.rho") && "no story archive in this checkout",
}, async () => {
  const { library } = await loadResourceLibrary(root);
  const { StoryResources, SCENE_ROOT } = await import("../src/story/story-resources.ts");
  const { playableStoryMission, storyScenePages } = await import("../src/story/story-data.ts");
  const { storyGhostSources } = await import("../src/timeattack/ready-story.ts");
  const story = new StoryResources(library);
  const chapters = await story.loadChapters();
  assert.equal(chapters.length, 53);
  const panda = chapters.find(entry => entry.name === chapter);
  assert.equal(panda.id, 61);
  assert.equal(panda.title, "未知的尖端城市");
  assert.deepEqual(chapters.filter(entry => entry.showNew).map(entry => entry.name), [chapter]);
  assert.equal(storyChapterCardPaths(library, chapter).length, 4);
  const steps = await story.loadSteps(chapter);
  assert.equal(steps.length, 20);
  assert.equal(requiredStepCount(steps), 20);
  const map = await story.loadMap(chapter);
  assert.equal(map.children.filter(node => node.name === "BlinkButton").length, 20);

  let progress = emptyStoryProgress();
  assert.ok(isChapterOpen(progress, panda, chapters, new Map()));
  const catalog = await library.timeAttackGarageCatalog();
  const tracks = new Set((await library.timeAttackTrackCatalog()).map(track => track.id));
  const karts = new Set(catalog.karts.map(kart => kart.itemId));
  const characters = new Set(catalog.characters.map(actor => actor.itemId));
  for (const [index, key] of ["wei", "shao", "meibao", "paobao"].entries()) {
    const rider = catalog.characters.find(actor => actor.itemId === 502 + index);
    assert.equal(rider.internalId, key);
    assert.equal(library.get(rider.path).sourceName, "character_" + key + ".rho");
  }
  const lines = await storyDialogueLoaders.chapter_panda();
  const emotions = await story.loadEmotions();
  const roots = [SCENE_ROOT, SCENE_ROOT + "/bg"];
  const kinds = [];
  let pages = 0, recordings = 0, opponents = 0;
  for (const step of steps) {
    assert.equal(isChapterCleared(progress, chapter, steps), false);
    assert.ok(isStepAvailable(progress, chapter, step), step.title);
    if (step.id < steps.length) assert.equal(isStepAvailable(progress, chapter, steps[step.id]), false);
    assert.ok(step.prize, step.title);
    for (const text of [step.title, step.synopsis, step.howToClear, step.missionText]) {
      if (text) assert.ok(storyMenuTranslations[text], text);
    }
    for (const [index, locale] of ["en", "ko"].entries())
      assert.doesNotMatch(storyPrizeText(step.prize, name => itemNameTranslations[name]?.[index] ?? name, locale),
        /\p{Script=Han}/u);
    const mission = await story.loadMission(chapter, step);
    assert.ok(playableStoryMission(mission), step.title);
    kinds.push(mission.kind);
    assert.ok(tracks.has(mission.track), mission.track);
    assert.ok(karts.has(mission.fixedKartId), step.title);
    assert.ok(characters.has(mission.fixedCharId), step.title);
    if (mission.rival) {
      const bytes = await story.loadGhost(chapter, step, mission.rival.ksv);
      const { sources, timeMs } = storyGhostSources(bytes, mission.track, mission, catalog);
      assert.ok(timeMs > 0);
      const rivals = mission.knockout?.rivals ?? [mission.rival];
      assert.equal(new Set(sources.map(source => source.equipment.startSlot)).size, rivals.length);
      for (const [i, source] of sources.entries()) {
        const npc = rivals[i];
        assert.equal(source.equipment.character, npc.characterId);
        assert.equal(source.equipment.kart, npc.kartId);
        assert.equal(source.equipment.kartPaint, npc.paint);
        assert.equal(source.equipment.characterColor, npc.dye);
        assert.equal(source.equipment.playerName, npc.name);
        assert.equal(source.timeOffsetMs ?? 0, mission.knockout?.startOffsetMs ?? mission.chase?.startOffsetMs ?? 0);
        assert.ok(source.record.stamps.length > 100);
      }
      recordings++;
      opponents += sources.length;
    }
    const scene = storyScenePages(await story.loadScene(chapter, step.visualScene));
    assert.ok(scene.length, step.title);
    for (const page of scene) {
      assert.ok(lines[page.text], page.text);
      for (const locale of ["en", "ko"])
        assert.doesNotMatch(storySpeakerText(page.speaker, locale), /\p{Script=Han}/u);
      for (const half of ["_1", "_2"]) {
        assert.ok([".jpg", ".png"].some(ext => story.hasFile(roots, page.background + half, ext)), page.background);
      }
      for (const { id, emotion } of page.characters) {
        const actor = emotions.get(id);
        const files = actor?.get(emotion) ?? actor?.get("normal") ?? actor?.get("stop1");
        assert.ok(files?.length && story.hasFile(roots, files[0], ".png"), id + " " + emotion);
      }
    }
    pages += scene.length;
    progress = clearStoryStep(progress, chapter, step.id);
  }
  assert.deepEqual(kinds, ["TimeAttack", "TimeAttack", "Tracing", "KnockOut", "TimeAttack", "Tracing",
    "TimeAttack", "Shadow", "Tracing", "KnockOut", "AiKart", "TimeAttack", "KnockOut",
    "ItemAttackCheckPoint", "AiKart", "Escape", "Shadow", "Delivery", "CheckPoint", "KnockOut"]);
  assert.deepEqual([pages, recordings, opponents], [259, 10, 16]);
  assert.ok(isChapterCleared(parseStoryProgress(JSON.stringify(progress)), chapter, steps));
});
