import { storyMenuText } from "./story-menu-text";
import { storySpeakerText } from "./story-dialogue-text";
import { readStoryAi, type StoryAi } from "./story-ai";
import type { StoryCourseRule } from "./story-course";

/**
 * Release story mode (故事模式) data, zeta_cn_scenario.rho:
 * scenario.bml lists the chapters, each chapter folder holds
 * scenarioSteps.bml (the steps), scenarioSelect.bml (its map), one
 * <readyStage>/drive.bml per step (the race) and scene/<visualScene>.bml
 * (the dialogue played before the race).
 */

export interface StoryNode {
  name: string;
  attributes: Array<{ name: string; value: string }>;
  children: StoryNode[];
}

export interface StoryChapter {
  id: number;
  name: string;
  title: string;
  subTitle?: string;
  desc: string;
  /** 第一章…第四章, the main storyline. */
  regular: boolean;
  /** Chapter that has to be cleared first. */
  preClearChapterId?: number;
  /** showNewIcon: the release blinks NEW on the chapter card. */
  showNew: boolean;
}

export interface StoryStep {
  id: number;
  title: string;
  synopsis: string;
  howToClear: string;
  missionText: string;
  visualScene?: string;
  readyStage: string;
  /** preConditionId, "10|11" listing alternatives; empty when the step opens at once. */
  preConditionIds: number[];
  /** otherWayLockId: steps on the other branch of a fork. */
  otherWayLockIds: number[];
  /** isFinalStep: clearing it clears the chapter (forks skip the other branch). */
  isFinalStep: boolean;
  /** 30 drive, 31 knockout, 32 checkPoint, 34/35 aiKart, 36 item, 37 hold; 1/3/15 multiplayer goals. */
  type: number;
  /** "multi": a goal met in multiplayer races, with no race of its own here. */
  mode: "single" | "multi";
  /** Ending dialogue played after the step is cleared. */
  extraScene?: string;
  prize?: string;
  /** Step badge, stage_common scenario/step_<id>@zz ("01", "03A"…). */
  stepTitleId?: string;
}

/**
 * Race kinds: the element names of drive.bml, plus "CheckPoint"
 * (checkPoint.bml), "KnockOut" (knockout.bml) and "AiKart" (aiKart.bml).
 */
export type StoryMissionKind = "TimeAttack" | "Shadow" | "Tracing" | "Escape" |
  "Delivery" | "ItemAttack" | "ItemAttackCheckPoint" | "CheckPoint" | "KnockOut" | "AiKart";

export interface StoryRival {
  kartId?: number;
  characterId?: number;
  name?: string;
  paint?: number;
  dye?: number;
  /** Ghost recording in the step folder, without ".ksv". */
  ksv: string;
}

export interface StoryKnockout {
  type: "rank" | "lap";
  startOffsetMs: number;
  rivals: Array<Omit<StoryRival, "ksv">>;
}

export interface StoryMission {
  kind: StoryMissionKind | string;
  fixedKartId?: number;
  fixedCharId?: number;
  track: string;
  laps: number;
  /** Milliseconds; 0 or absent means no limit. */
  timeLimitMs: number;
  /** Resolved BaseParam speed in 国服 terms: 0 普通S1, 1 快速S2, 2 高速S3, 7 标准. */
  speed: number;
  rival?: StoryRival;
  ai?: StoryAi;
  course?: StoryCourseRule;
  knockout?: StoryKnockout;
  /**
   * Tracing (追击) and Escape (逃脱): the rival's head start in ms of its
   * recording (negative: it sets off after the player) and the gap in metres
   * the mission allows.
   */
  chase?: { startOffsetMs: number; distanceM: number };
}

/** A mission needs its race-specific data before the Start button can be enabled. */
export function playableStoryMission(mission: StoryMission): boolean {
  switch (mission.kind) {
    case "TimeAttack": return true;
    case "Shadow": return !!mission.rival;
    case "Tracing":
    case "Escape": return !!mission.chase && !!mission.rival;
    case "KnockOut": return !!mission.rival && !!mission.knockout?.rivals.length;
    case "AiKart": return !!mission.ai;
    case "Delivery":
    case "CheckPoint":
    case "ItemAttack":
    case "ItemAttackCheckPoint": return !!mission.course;
    default: return false;
  }
}

export type StorySceneCommand =
  | { type: "background"; texture: string }
  | { type: "bgm"; theme?: string; file?: string }
  | { type: "char"; id: string; remove: boolean; x?: number; flip?: boolean; emotion?: string }
  | { type: "message"; name: string; text: string }
  | { type: "enter" }
  | { type: "shake"; timeMs: number }
  | { type: "sound"; file: string };

const attribute = (node: StoryNode, name: string): string | undefined =>
  node.attributes.find(entry => entry.name === name)?.value;

const integer = (value: string | undefined): number | undefined => {
  if (value === undefined || value.trim() === "") return undefined;
  const number = Number(value);
  return Number.isInteger(number) ? number : undefined;
};

/** "10|11" or "09" → [10, 11] / [9]; "0" means no step. */
export function storyIdList(value: string | undefined): number[] {
  return (value ?? "").split("|").map(entry => entry.trim()).filter(Boolean)
    .map(Number).filter(id => Number.isInteger(id) && id > 0);
}

/** The release joins lines with "|". */
export function storyText(value: string | undefined): string {
  return (value ?? "").split("|").map(line => line.trim()).filter(Boolean).join("\n");
}

export function readStoryChapters(list: StoryNode): StoryChapter[] {
  const chapters: StoryChapter[] = [];
  for (const node of list.children) {
    if (node.name !== "Chapter" || attribute(node, "active") === "false") continue;
    const id = integer(attribute(node, "id"));
    const name = attribute(node, "name");
    const subTitle = attribute(node, "subTitle");
    if (id === undefined || !name) continue;
    chapters.push({
      id, name,
      title: storyMenuText(attribute(node, "title") ?? name),
      subTitle: subTitle === undefined ? undefined : storyMenuText(subTitle),
      desc: storyMenuText(storyText(attribute(node, "desc")?.replace(/\n/g, "|"))),
      regular: attribute(node, "regularChapter") === "true",
      preClearChapterId: integer(attribute(node, "preClearChapterId")),
      showNew: attribute(node, "showNewIcon") === "true",
    });
  }
  // Main storyline first, in chapter order; the rest newest first as released.
  const regular = chapters.filter(chapter => chapter.regular)
    .sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }));
  return [...regular, ...chapters.filter(chapter => !chapter.regular)];
}

export function readStorySteps(list: StoryNode): StoryStep[] {
  const steps: StoryStep[] = [];
  for (const node of list.children) {
    if (node.name !== "Step") continue;
    const id = integer(attribute(node, "id"));
    const readyStage = attribute(node, "readyStage");
    if (id === undefined || !readyStage) continue;
    const level = node.children.find(child => child.name === "Level");
    steps.push({
      id, readyStage,
      title: storyMenuText(attribute(node, "title") ?? `${id}`),
      synopsis: storyMenuText(storyText(attribute(node, "synopsis"))),
      howToClear: storyMenuText(storyText(attribute(node, "howToClear"))),
      missionText: storyMenuText(attribute(node, "missionText") ?? ""),
      visualScene: attribute(node, "visualScene"),
      preConditionIds: storyIdList(attribute(node, "preConditionId")),
      otherWayLockIds: storyIdList(attribute(node, "otherWayLockId")),
      isFinalStep: attribute(node, "isFinalStep") === "true",
      type: integer(attribute(node, "type")) ?? 30,
      mode: attribute(node, "mode") === "multi" ? "multi" : "single",
      extraScene: attribute(node, "extraScene"),
      prize: level ? attribute(level, "prize") : undefined,
      stepTitleId: attribute(node, "stepTitleId"),
    });
  }
  return steps.sort((a, b) => a.id - b.id);
}

function storyCourse(race: string, kind: string | undefined,
  value: (name: string) => string | undefined): StoryCourseRule | undefined {
  const series = (name: string): number[] => {
    const list = (value(name) ?? "").split(";").map(s => s.trim()).filter(Boolean).map(Number);
    return list.every(n => Number.isSafeInteger(n) && (n > 0 || (name === "timeValue" && n === 0))) ? list : [];
  };
  if (race === "Delivery") {
    const limit = value("collision") === undefined ? 0 : integer(value("collision"));
    if (limit !== undefined && limit >= 0) return { kind: "Delivery", maxCollisions: limit };
  }
  if (kind === "CheckPoint" && race === "MaxSpeed") {
    const speeds = series("speedValue");
    if (speeds.length) return { kind: "MaxSpeed", speeds };
  }
  const times = series("timeValue");
  if (kind === "CheckPoint" && race === "TimeAttack" && times.length)
    return { kind: "TimeCheckPoint", times };
  if (race === "ItemAttackCheckPoint" || race === "ItemAttack") {
    const target = value("targetBlockName") ?? "";
    const rockets = integer(value("RocketCount")) ?? 0;
    if (rockets < 0 || rockets > 100) return undefined;
    if (race === "ItemAttack" && rockets && ["targetBlock1","targetBlock2"].includes(target))
      return {kind:"ItemAttack", target, rockets};
    if (value("useItemId") === "6" && !target)
      return {kind:"ItemAttackCheckPoint",times, target, rockets, booster:true};
    if (times.length && ["target_panda","target_gate","targetOrgel"].includes(target))
      return {kind:"ItemAttackCheckPoint", times, target, rockets};
  }
  return undefined;
}

/** Legacy story levels are one-based. Both 0 and 1 select S1. */
function storySpeed(base: StoryNode | undefined): number {
  if (!base) return 0;
  const level = attribute(base, "levelSpec");
  const speed = level === undefined
    ? integer(attribute(base, "gameSpeed")) ?? 0
    : Math.max(0, (integer(level) ?? 0) - 1);
  return speed >= 0 && speed < 9 ? speed : 0;
}

/**
 * The first race element and its level 0 content. checkPoint.bml and
 * knockout.bml keep the track and laps on the race element itself.
 */
export function readStoryMission(drive: StoryNode, kind?: StoryMissionKind): StoryMission {
  const race = drive.children.find(child => child.name !== "BaseParam");
  if (!race) throw new Error("故事关卡缺少比赛定义。");
  const content = race.children.find(child => child.name === "LevelContent" &&
    attribute(child, "level") === "0") ??
    race.children.find(child => child.name === "LevelContent");
  const track = (content && attribute(content, "track")) ?? attribute(race, "track");
  if (!track) throw new Error("故事关卡缺少赛道。");
  // Content first, then the race element, as the release files vary.
  const value = (key: string): string | undefined =>
    (content && attribute(content, key)) ?? attribute(race, key);
  const ksv = content && attribute(content, "ksv");
  const base = drive.children.find(child => child.name === "BaseParam");
  const course = storyCourse(race.name, kind, value);
  const knockout: StoryKnockout | undefined = race.name === "KnockOut" && content ? {
    type: value("type") === "rank" ? "rank" : "lap",
    startOffsetMs: integer(value("startOffset")) ?? 0,
    rivals: content.children.filter(n => n.name === "ShadowKart").map(n => ({
      name: storySpeakerText(attribute(n, "characterName") ?? ""),
      characterId: integer(attribute(n, "characterId")), kartId: integer(attribute(n, "kartId")),
      paint: integer(attribute(n, "colorId")), dye: integer(attribute(n, "dyeId")),
    })),
  } : undefined;
  return {
    kind: kind ?? race.name,
    ...(race.name === "AiKart" ? { ai: readStoryAi(race, content) } : {}),
    ...(course && { course }),
    ...(knockout && { knockout }),
    fixedKartId: attribute(race, "isFixedKart") === "true"
      ? integer(attribute(race, "fixedKartId")) : undefined,
    fixedCharId: attribute(race, "isFixedChar") === "true"
      ? integer(attribute(race, "fixedCharId")) : undefined,
    track,
    laps: integer(value("laps")) ?? 3,
    timeLimitMs: integer(value("timeLimit")) ?? 0,
    speed: storySpeed(base),
    chase: race.name === "Tracing" || race.name === "Escape" ? {
      startOffsetMs: integer(value("startOffset")) ?? 0,
      distanceM: integer(value("distance")) ?? 20,
    } : undefined,
    rival: ksv ? {
      ksv,
      kartId: integer(value("kartId")),
      characterId: integer(value("characterId")),
      ...(value("colorId") !== undefined && { paint: integer(value("colorId")) }),
      ...(value("dyeId") !== undefined && { dye: integer(value("dyeId")) }),
      name: value("characterName") === undefined ? undefined : storySpeakerText(value("characterName")!),
    } : undefined,
  };
}

export function readStoryScene(scene: StoryNode): StorySceneCommand[] {
  const commands: StorySceneCommand[] = [];
  for (const node of scene.children) {
    switch (node.name) {
      case "BackGround": {
        const texture = attribute(node, "texture");
        if (texture) commands.push({ type: "background", texture });
        break;
      }
      case "Bgm":
        commands.push({ type: "bgm", theme: attribute(node, "theme"), file: attribute(node, "file") });
        break;
      case "Char": {
        const id = attribute(node, "id");
        if (!id) break;
        const x = Number(attribute(node, "pos")?.trim().split(/\s+/)[0]);
        commands.push({ type: "char", id, remove: attribute(node, "remove") === "true",
          x: Number.isFinite(x) ? x : undefined,
          flip: attribute(node, "flip") === undefined ? undefined : attribute(node, "flip") === "true",
          emotion: attribute(node, "emotion") });
        break;
      }
      case "Msg":
        commands.push({ type: "message", name: attribute(node, "name") ?? "",
          text: storyText(attribute(node, "string")) });
        break;
      case "Enter":
        commands.push({ type: "enter" });
        break;
      case "Shake":
        commands.push({ type: "shake", timeMs: integer(attribute(node, "time")) ?? 500 });
        break;
      case "fxSound": {
        const file = attribute(node, "file");
        if (file) commands.push({ type: "sound", file });
        break;
      }
    }
  }
  return commands;
}

/** emotion.bml: character id → emotion → sprite texture names. */
export function readStoryEmotions(root: StoryNode): Map<string, Map<string, string[]>> {
  const characters = new Map<string, Map<string, string[]>>();
  for (const character of root.children) {
    const emotions = new Map<string, string[]>();
    for (const emotion of character.children) {
      const textures = [attribute(emotion, "texture"), attribute(emotion, "texture2")]
        .filter((texture): texture is string => !!texture);
      if (textures.length) emotions.set(emotion.name, textures);
    }
    characters.set(character.name, emotions);
  }
  return characters;
}

/** One dialogue page: everything up to the next <Enter/>. */
export interface StoryScenePage {
  background?: string;
  characters: Array<{ id: string; x: number; flip: boolean; emotion: string }>;
  speaker: string;
  text: string;
  shakeMs?: number;
  sound?: string;
}

/** Fold the command list into pages the player clicks through. */
export function storyScenePages(commands: readonly StorySceneCommand[]): StoryScenePage[] {
  const pages: StoryScenePage[] = [];
  let background: string | undefined;
  const characters = new Map<string, { id: string; x: number; flip: boolean; emotion: string }>();
  let speaker = "";
  let text = "";
  let shakeMs: number | undefined;
  let sound: string | undefined;
  let pending = false;
  const flush = (): void => {
    if (!pending) return;
    pages.push({ background, characters: [...characters.values()].map(entry => ({ ...entry })),
      speaker, text, shakeMs, sound });
    shakeMs = undefined;
    sound = undefined;
    pending = false;
  };
  for (const command of commands) {
    switch (command.type) {
      case "background": background = command.texture; break;
      case "char":
        if (command.remove) characters.delete(command.id);
        else {
          const previous = characters.get(command.id);
          characters.set(command.id, {
            id: command.id,
            x: command.x ?? previous?.x ?? 7.5,
            flip: command.flip ?? previous?.flip ?? false,
            emotion: command.emotion ?? previous?.emotion ?? "normal",
          });
        }
        break;
      case "message": speaker = command.name; text = command.text; pending = true; break;
      case "shake": shakeMs = command.timeMs; break;
      case "sound": sound = command.file; break;
      case "enter": flush(); break;
    }
  }
  flush();
  return pages;
}
