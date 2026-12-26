// What a race of 驾照 or 故事 shows over the picture besides the usual: the result of its mission, the prompts and hints of the lessons
// (covers), the clock that counts down and the counters of the story's missions (panels), as the web client draws them on 1600 x 900.
import { T as attribute, d5 as panels, lt as bounds, p2 as decode, s2 as readBml, y9 as readScene } from "@game/generated/formats.js";
import { U1 as resource } from "@game/generated/library.js";
import { ActionSceneView, loadActionScene } from "@game/story/mission-result-action.ts";
import { DRILL_OK_SCENE, DRILL_PROMPTS } from "@game/license/license-mission.ts";
import { licenseEventScenes } from "@game/license/license-course.ts";
import { licenseScenePath, STILL_SCENE_MS } from "@game/license/license-scenes.ts";
import { extraTrackCategory } from "@game/resources/extra-tracks.ts";
import { HudTextRasterizer } from "@game/ui/item-hud-text.ts";
import { labelStyle } from "@game/ui/item-hud-assets.ts";
import { loadGame } from "./load.js";
import { cover, describe, failed, post } from "./art.js";

const out = { failed, covers: [], panels: {}, events: {} };
const attempt = async (name, work) => { try { await work(); } catch (error) { failed[name] = String(error?.stack ?? error); } };
const each = function* (node) { yield node; for (const child of node.children) yield* each(child); };
const named = (root, name) => [...each(root)].find(node => attribute(node, "name") === name) ?? (() => { throw Error(`no panel ${name}`); })();
// As stage.bml of the original looks for pictures, the Chinese ones first (story/chase-panel.ts, license/mission-timer-panel.ts).
const ROOTS = ["zeta_/cn/stage/common", "stage_/common", "stage_/common/icon", "stage_/speedIndiGame", "stage_/itemIndiGame", "stage_/snDriveGame"];
const COUNTERS = { chase: ["snDriveGame", "mq_window@zz", "tracingPanel"], speed: ["snCheckPoint", "mq_window@zz", "chSpeedPanel"], passed: ["snCheckPoint", "mq_window@zz", "okSpeedPanel"],
  bonus: ["snCheckPoint", "mq_window@zz", "timeCheckPanel"], count: ["speedIndiGame", "collisionMission", "mission"], timer: ["speedIndiGame", "missionTimer"] };

try {
  const { library } = await loadGame(), courses = new URLSearchParams(location.search).get("courses").split(","), scenes = new Set([...DRILL_PROMPTS.map(prompt => prompt.scene), DRILL_OK_SCENE, "아이템_미사일"]);
  for (const course of courses) await attempt(course, async () => {
    const events = licenseEventScenes(readScene(await library.get(`track_/${course}/track.1s`).bytes()).root.trackObjects);
    // Only the courses made for lessons tell of their points, and only from these one falls out (trainingCourse of vehicle/load-track-map.ts).
    if (extraTrackCategory({ folder: course, variant: "" }) === "resource:training") out.events[course] = Object.fromEntries(events);
    for (const scene of events.values()) scenes.add(scene);
  });
  const view = new ActionSceneView(), textures = new Map();
  const film = async (name, path, options) => attempt(name, async () => {
    const clip = await loadActionScene(library, path, textures, options);
    clip.model.scene.reset(1000);
    out.covers.push({ ...await cover(name, [clip.model.scene.object], (renderer, ms) => view.draw(renderer, clip, 1000 + ms), clip.durationMs), scene: options ? name : undefined });
  });
  await film("mission-success", "stage_/common/action/missionSuccess@zz.1s");
  await film("mission-fail", "stage_/common/action/missionFail@zz.1s");
  for (const name of scenes) {
    const chinese = licenseScenePath(name.replace(/@zz$/, "@cn"));
    await film(name, name.endsWith("@zz") && library.canonicalCandidates(chinese).length === 1 ? chinese : licenseScenePath(name), { orthographic: true, staticMs: STILL_SCENE_MS });
  }
  for (const [name, [folder, file, panel]] of Object.entries(COUNTERS)) await attempt(name, async () => {
    const window = readBml(await resource(library, [`stage_/${folder}`], file, ".bml").bytes()), root = panel ? named(window, panel) : window, pictures = new Map();
    for (const node of each(root)) {
      const texture = attribute(node, "texture");
      if (texture && !pictures.has(texture)) pictures.set(texture, await decode(await resource(library, ROOTS, texture).bytes()));
    }
    for (const label of [...each(root)].filter(node => node.name === "Label")) {
      // The words are drawn once with the label's own letters: what is delivered may be hit so often, and the missiles left.
      const at = bounds(label), style = labelStyle(label, attribute), draw = new HudTextRasterizer();
      for (const [key, text] of [...Array.from({ length: 10 }, (_, i) => [`hits${i + 1}`, `撞击次数${i + 1}次以内`]), ["ammo", "剩余导弹"]]) {
        const image = draw.draw({ style, maxWidth: at.width, text });
        pictures.set(key, image);
        (out.captions ??= {})[key] = [at.left + Math.floor((at.width - image.width) / 2), image.width, image.height];
      }
      label.name = "Panel";
      label.attributes = [{ name: "name", value: "missionText" }, { name: "texture", value: "hits1" }, { name: "leftTopTex", value: "0 0" }, { name: "align", value: "vcenter" }];
    }
    out.panels[name] = await describe(panels(root, pictures), pictures, "panel/");
  });
  await post("school2d", JSON.stringify(out));
} catch (error) { await post("error", String(error?.stack ?? error)); }
