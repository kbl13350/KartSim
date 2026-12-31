// The songs of the pages and races as the web client chooses them, the sounds of its interface, and what the drivers in a room say with the expressions.
import { cP } from "@game/generated/world.js";
import { Fc0 } from "@game/generated/ui.js";
import { raceBgmArchiveTracks, selectRaceBgmTheme, GARAGE_MUSIC_PATHS } from "@game/timeattack/race-bgm-resources.ts";
import { INTERFACE_AUDIO_PATHS } from "@game/timeattack/interface-audio.ts";
import { parseOfficialBgmChoices } from "@game/ui/settings-window-assets.ts";
import { isXmasTrack, XMAS_BGM_THEME } from "@game/resources/xmas-theme.ts";
import { loadMyRoomCatalog } from "@game/ui/my-room-catalog.ts";
import { myRoomBgmPath } from "@game/myroom/my-room-bgm.ts";
import { loadMyRoomBgmSources } from "@game/myroom/my-room-music.ts";
import { expandTrackChoices } from "@game/resources/track-duplicates.ts";
import { resourceText } from "@game/i18n/locale.ts";
import { loadGame } from "./load.js";
import { packedSound } from "./sound.js";
import { Pack } from "./pack.js";

try {
  const { library } = await loadGame();
  const file = path => { const found = library.exactCanonicalCandidates(path); if (found.length !== 1) throw Error(`${path}: ${found.length} files`); return found[0]; };
  const text = async path => { const bytes = await file(path).bytes(); return new TextDecoder(bytes[0] === 255 ? "utf-16le" : "utf-8").decode(bytes); };
  const list = await text("zeta_/cn/content/bgmList.xml"), names = await text("etc_/bgmList.xml");
  const found = parseOfficialBgmChoices(list, names);
  const bag = new DOMParser().parseFromString(names, "application/xml"), titles = new Map([...bag.documentElement.children].map(song => [song.getAttribute("n"), resourceText([...song.children], (entry, key) => entry.getAttribute(key))]));
  const songs = {};
  const take = (path, title) => {
    const [folder, name] = path.replace(/\.ogg$/i, "").split("/").slice(-2), known = Object.keys(songs).find(id => songs[id].path === path);
    const id = known ?? (/^[-\w]+$/.test(name) ? `${folder}-${name}` : `${folder}-song${Object.values(songs).filter(song => song.path.includes(`/${folder}/`)).length}`);
    songs[id] ??= { path, title: title ?? titles.get(name) ?? "" };
    return id;
  };
  const about = { songs, themes: {}, tracks: {}, choices: [] };
  about.missing = found.filter(song => library.exactCanonicalCandidates(song.path).length !== 1).map(song => song.path);
  about.choices = found.map(({ label, path }) => ({ label, id: library.exactCanonicalCandidates(path).length === 1 ? take(path, label) : null }));
  for (const track of expandTrackChoices(await library.timeAttackTrackCatalog())) {
    const metadata = await library.trackMetadata(track.id);
    let theme;
    try { theme = isXmasTrack(track.id) ? XMAS_BGM_THEME : selectRaceBgmTheme(metadata); } catch (error) { (about.without ??= []).push(track.id); continue; }
    about.tracks[track.id] = theme;
    about.themes[theme] ??= (theme === XMAS_BGM_THEME ? [theme] : [theme, `${theme}2`]).flatMap(name => raceBgmArchiveTracks(library, name).map(song => take(`sound_/bgm/${name}/${song.name}`)));
  }
  // 极速方程 races on other tracks to songs of its own (race-asset-builder.ts).
  about.tracks.formula = "f1";
  about.themes.f1 ??= ["f1", "f12"].flatMap(name => raceBgmArchiveTracks(library, name).map(song => take(`sound_/bgm/${name}/${song.name}`)));
  const { lobby, room } = Fc0(list), main = name => `sound_/bgm/main/${name}.ogg`;
  about.pages = Object.fromEntries(Object.entries({ ready: main("single"), garage: GARAGE_MUSIC_PATHS[0], lobby, room, win: main("game_win"), lose: main("game_lose"), finish: main("game_end"), podium: main("game_result") })
    .map(([page, path]) => [page, take(path)]));
  const [places, music] = [await loadMyRoomCatalog(library), await loadMyRoomBgmSources(library)];
  for (const place of places) { const path = myRoomBgmPath(0, place, { ...music, stageDefault: undefined }); if (path) take(path); }
  // The local main-menu archive also has KartStory, outside the numbered choices in bgmList.xml.
  // Allocate it last so ordinal IDs of older non-ASCII filenames are stable.
  const story = main("KartStory");
  if (library.exactCanonicalCandidates(story).length === 1 && !found.some(song => song.path === story))
    about.choices.unshift({ label: "KARTSTORY", id: take(story, "KARTSTORY") });
  // myroom.json calls a song by its folder and name; those whose name cannot be a file's here have another id
  about.names = Object.fromEntries(Object.entries(songs).map(([id, song]) => [song.path.replace(/\.ogg$/i, "").split("/").slice(-2).join("-"), id]).filter(([name, id]) => name !== id));
  for (const [id, song] of Object.entries(songs)) await fetch(`/out/song/${id}`, { method: "POST", body: await file(song.path).bytes() });
  const pack = new Pack(), sounds = [];
  for (const [name, path] of Object.entries({ ...INTERFACE_AUDIO_PATHS, countdown: "sound_/fx/interface/waitingroom_countdown.ogg", missionSuccess: "sound_/fx/etc/missionSuccess@zz.ogg", missionFail: "sound_/fx/etc/missionFail@zz.ogg" })) sounds.push({ ...await packedSound(pack, path, await file(path).bytes()), name });
  await fetch("/out/sounds", { method: "POST", body: new Blob(pack.body({ kind: "interface", sounds })) });
  const emotions = await cP(library);
  for (const { itemId, internalId } of (await library.itemTableGarageDefinitions()).filter(item => item.kind === "character"))
    for (const { index, soundName } of emotions) {
      const voice = library.get(`sound_/character/${internalId}/${soundName}.ogg`);
      if (voice) await fetch(`/out/voice/${itemId}-${index}`, { method: "POST", body: await voice.bytes() });
    }
  await fetch("/out/about", { method: "POST", body: JSON.stringify(about) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
