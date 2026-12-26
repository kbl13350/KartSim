// Exports what is heard of a kart and around a track:  ?list=common,karts,tracks,pets,engine-<name>,around-<file>,…
//   common          the sounds all karts share, those of the roads under them, of the start, the laps and the warnings
//   karts           which engine each kart is heard with, and its generation (json)
//   tracks          the sounds that stand beside the tracks and where (json)
//   pets            which flying pets say something when they come, and that
//   engine-<name>   the sounds of one engine; what it lacks comes from engine-common
//   around-<file>   one sound beside tracks
import { e3, s2, T, y9 } from "@game/generated/formats.js";
import { x4 as FlyingPet } from "@game/generated/library.js";
import { cv as parameters, kartResources } from "@game/generated/vehicle.js";
import { findTrackChoice } from "@game/resources/track-duplicates.ts";
import { xmasTrackModelPath } from "@game/resources/xmas-theme.ts";
import { parseRoadSoundConfig } from "@game/vehicle/kart-audio-runtime.ts";
import { collectDummySounds } from "@game/vehicle/track-surround-audio.ts";
import { exportEach, loadTrack } from "./load.js";
import { Pack } from "./pack.js";
import { packedSound } from "./sound.js";

const COMMON = ["fx/kart/crash.ogg", "fx/kart/shock.ogg", "fx/kart/drift.ogg", "fx/kart/transforming.ogg", "fx/kart/slipStream.ogg", "fx/kart/draft.ogg", "fx/item/magnet/using.ogg",
  "fx/etc/reset.flac", "fx/etc/count_n.flac", "fx/etc/count_go.flac", "fx/etc/lab_count.flac", "fx/etc/final_lab.flac", "fx/etc/ro_count.flac", "fx/etc/wrongway.flac",
  "fx/etc/slot_changer.flac", "fx/surround/비소리작아짐.ogg"].map(path => `sound_/${path}`);
const ENGINE = ["motor", "boosterStart", "boosterDrift", "booster", "boosterZone", "boosterJumpZone", "boosterDelivery", "boosterPlay", "dualBoosterReady", "dualBooster", "charger", "exceed", "transforming"];

const only = (library, path) => { const files = library.exactCanonicalCandidates(path); if (files.length > 1) throw Error(`${files.length} files ${path}`); return files[0]; };

async function packed(library, document, paths) {
  const pack = new Pack(), sounds = [];
  for (const path of paths) sounds.push(await packedSound(pack, path, await library.get(path).bytes()));
  return pack.body({ ...document, sounds });
}

async function common({ library }) {
  const roads = parseRoadSoundConfig(await library.get("sound_/fx/road/road.bml").bytes(), s2, T).flatMap(({ name, filename, spacing, volume0, volume100 }) => {
    const path = `sound_/fx/road/${filename}.flac`;
    return only(library, path) ? [{ name, path, spacing, volume0, volume100 }] : [];
  });
  return packed(library, { kind: "sounds", roadSounds: roads }, [...COMMON, ...new Set(roads.map(({ path }) => path))]);
}

async function karts({ library }) {
  const rows = [], problems = [];
  for (const { itemId, path, systemKey, engineGrade } of (await library.timeAttackGarageCatalog()).karts) {
    if (!itemId && systemKey !== "practiceKart") continue;
    try {
      const { engineSound } = parameters((await kartResources(library, path, systemKey)).parameter.value), engine = engineSound || "common";
      rows.push({ id: itemId, grade: engineGrade ?? 0, engine: ENGINE.some(name => only(library, `sound_/fx/kart/engine_${engine}/${name}.ogg`)) ? engine : "common" });
    } catch (error) { problems.push(`${itemId}: ${error}`); }
  }
  return JSON.stringify({ rows, problems });
}

async function pets({ library }) {
  const petSounds = [];
  for (const { itemId, internalId, kind } of (await library.timeAttackGarageCatalog()).equipment) {
    const sound = kind === "flyingPet" && (await FlyingPet.load(library, internalId)).sound("펫머리얹기");
    if (sound) petSounds.push({ pet: itemId, path: sound.virtualPath });
  }
  return packed(library, { kind: "sounds", petSounds }, new Set(petSounds.map(({ path }) => path)));
}

/** Sound markers inside the track's events (parsed by the client's loader, which only the few tracks with one need). */
const marked = node => node?.additionalProperty?.children?.some(({ name }) => name === "sound") || node?.children?.some(child => marked(child?.value ?? child));

async function tracks(game, ids) {
  const { library } = game, rows = [], files = {}, problems = [], list = await library.timeAttackTrackCatalog();
  const file = name => files[name.toLowerCase()] ??= ["ogg", "wav", "flac"].map(ending => `sound_/fx/surround/${name}.${ending}`).filter(path => only(library, path));
  const place = ({ filename, maxVolume, maxRadius, minVolume, minRadius, spacing, panning, timeLineOffset, timeLine }, at) => {
    if (timeLineOffset !== -1 || file(filename).length > 1) throw Error(`${filename}: the client does not play it`);
    return file(filename).length ? [{ path: file(filename)[0], at, maxVolume, maxRadius, minVolume, minRadius, spacing, panning, timeLine }] : [];
  };
  for (const id of ids) try {
    const path = findTrackChoice(list, id)?.path ?? `track_/${id}/track.1s`, model = y9(await library.get(xmasTrackModelPath(library, path, id) ?? path).bytes());
    const around = collectDummySounds(model).flatMap(({ config, position: [x, y, z] }) => place(config, [x, z, -y])), events = [];
    if (model.root.trackObjects?.some(({ kind, object }) => kind !== "ToDummy" && marked(object))) {
      const map = await loadTrack(game, id);
      for (const { sound, renderRoot } of map.eventProjections) if (sound) {
        const { x, y, z } = e3([0, 0, 0], map.renderScene.clientWorldElements(renderRoot));
        events.push(...place(sound, [x, y, z]));
      }
    }
    if (around.length + events.length) rows.push({ id, around, events });
  } catch (error) { problems.push(`${id}: ${error?.stack ?? error}`); }
  return JSON.stringify({ rows, problems });
}

await exportEach((game, name, query) => {
  const [, kind, rest] = /^([a-z]+)-?(.*)$/.exec(name), { library } = game;
  if (kind === "common") return common(game);
  if (kind === "karts") return karts(game);
  if (kind === "pets") return pets(game);
  if (kind === "tracks") return tracks(game, query.get("ids").split(","));
  if (kind === "engine") {
    const paths = ENGINE.map(sound => `sound_/fx/kart/engine_${rest}/${sound}.ogg`).filter(path => only(library, path));
    if (!paths.length) throw Error("an engine without a sound");
    return packed(library, { kind: "sounds" }, paths);
  }
  return packed(library, { kind: "sounds" }, [`sound_/fx/surround/${decodeURIComponent(rest)}`]);
});
