// What there is to export, and what the two paint kinds look like.
import { IP as favoriteId } from "@game/generated/world.js";
import { colorTable } from "./colors.js";
import { loadGame } from "./load.js";
import { THEME_TITLES } from "@game/resources/resource-groups.ts";
import { EXTRA_TRACK_CATEGORIES } from "@game/resources/extra-tracks.ts";
import { expandTrackChoices } from "@game/resources/track-duplicates.ts";
import { uniformRiders } from "@game/resources/character-costumes.ts";

try {
  const game = await loadGame(), { library } = game, garage = await library.timeAttackGarageCatalog(), tracks = [], doubles = [], shown = await library.timeAttackTrackCatalog();
  // Doubles: second names of tracks that the picker hides. A room, a replay or a random pick can still name one.
  for (const row of expandTrackChoices(shown)) {
    const metadata = await library.trackMetadata(row.id);
    let favorite;
    try { favorite = favoriteId(row); } catch { /* a theme the web client cannot keep as a favourite either */ }
    const of = shown.find(track => track.duplicateAliases?.includes(row))?.id;
    (of ? doubles : tracks).push({ ...row, of, laps: metadata?.laps, metadata, favorite });
  }
  // Which of the shapes of a head a character has, for the goggles that come in several (also the characters karts turn into).
  const goggles = Object.fromEntries((await library.itemTableGarageDefinitions()).filter(item => item.kind === "character" && item.goggleType).map(item => [item.itemId, item.goggleType]));
  // A uniform can have different models and animations per character. Do not
  // export a copy of the default body for an unsupported pairing.
  const supported = await uniformRiders(library), uniforms = [];
  for (const item of garage.equipment) if (item.kind === "uniform") {
    const riders = supported.get(item.internalId);
    for (const character of garage.characters) if (riders?.has(character.internalId))
      uniforms.push({ uniform: item.itemId, character: character.itemId });
  }
  const body = JSON.stringify({ tracks, doubles, themes: { ...THEME_TITLES, ...EXTRA_TRACK_CATEGORIES }, karts: garage.karts, characters: garage.characters, equipment: garage.equipment, goggles, uniforms,
    colors: await colorTable(game) }, (_, value) => value instanceof Map ? Object.fromEntries(value) : value);
  await fetch("/out/list", { method: "POST", body });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
