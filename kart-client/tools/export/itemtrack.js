// Exports what an item race adds to tracks: the item boxes and traps, where they are and how they move:  ?list=<id>,…
import { y9 } from "@game/generated/formats.js";
import { carriedHazards, hazardItemModel } from "@game/item/hazard-scenery-items.ts";
import { loadItemGameTrackSources } from "@game/item/item-race-map.ts";
import { findTrackChoice } from "@game/resources/track-duplicates.ts";
import { exportEach, loadItems } from "./load.js";
import { Pack } from "./pack.js";
import { SceneWriter } from "./scene.js";

const place = ({ x, y, z }) => [x, y, z];

await exportEach(async (game, id) => {
  const { library, builder } = game;
  await loadItems(game);
  const row = findTrackChoice(await library.timeAttackTrackCatalog(), id);
  const model = y9(await library.get(row.path).bytes()), carriers = new Map(carriedHazards(model.root.trackObjects).map(hazard => [hazard.anchor, hazard]));
  let sources = await loadItemGameTrackSources(library, model, id);
  // What there is without items: a hazard on a carrier. There the course's own name of a model counts, and nothing is shown
  // where there is no such file (panda_S01's bananas: `bare`).
  const carried = new Map();
  for (const { id: hazard, anchor } of sources.hazards.hazards) {
    const carrier = carriers.get(anchor);
    if (carrier) carried.set(hazard, { carried: true, bare: !await hazardItemModel(library, carrier.kind, carrier.model) });
  }
  const pack = new Pack(), writer = new SceneWriter(pack);
  let nodeOf = () => -1;
  if (sources.hazards.hazards.length || sources.cubes.cubes.some(cube => cube.anchor)) {
    // What moves them is a part of the track's scene.
    const map = await builder.loadMultiplayerMap(row.path, id, "item");
    sources = { cubes: map.itemCubeSource, hazards: map.itemHazardSource };
    map.scene.updateMatrixWorld(true);
    nodeOf = writer.collect(map.renderScene, { meshes: false, only: new Set([...sources.cubes.cubes, ...sources.hazards.hazards].map(thing => thing.anchor).filter(Boolean)) });
  }
  const { cubes, hazards: { hazards } } = sources;
  if (!cubes.cubes.length && !hazards.length) throw Error("no items on this track");
  return pack.body({ kind: "itemTrack", id, theme: cubes.theme, boxRadius: cubes.radius, boxEatenMs: cubes.eatenLifeMs,
    boxes: cubes.cubes.map(cube => ({ id: cube.id, place: place(cube.position), node: cube.anchor ? nodeOf(cube.anchor) : -1 })),
    // `carried`: also there in races without items, where a mine or a banana on a carrier only shows.
    // A hidden mine without a model of its own shows nothing.
    hazards: await Promise.all(hazards.map(async hazard => ({ id: hazard.id, item: hazard.itemIdx, radius: hazard.radius, place: place(hazard.position), node: nodeOf(hazard.anchor), ...carried.get(hazard.id),
      model: hazard.kind === "mineHidden" && !hazard.model ? "" : (await hazardItemModel(library, hazard.kind, hazard.model))?.path ?? "" }))),
    scenes: writer.scenes, sceneNodes: writer.nodes });
});
