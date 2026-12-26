// The item race's tables: every item with its states and behaviour, the equipment's item abilities, the special boosters.
import { loadGame } from "./load.js";
import { ITEM_REGISTRY, loadItemCatalog } from "@game/item/item-catalog.ts";
import { PASSIVE_SLOTS, animalBoosterIcon } from "@game/item/item-passives.ts";

const states = definition => [...definition.states.values()].map(({ name, lifeMs, size, itemSize, item, firing, fired, itemFx, firingFx, firedFx, auxFx }) =>
  ({ name, life: lifeMs, size, itemSize, item, firing, fired, itemFx, firingFx, firedFx, auxFx }));

try {
  const { library } = await loadGame(), passives = {}, animals = {};
  // Items of a later client update, when the local packs are older than the web client's code.
  const missing = ITEM_REGISTRY.filter(item => item.definition && !library.exactCanonicalCandidates(`item/${item.folder}/item.bml`).length);
  for (const item of missing) ITEM_REGISTRY.splice(ITEM_REGISTRY.indexOf(item), 1);
  const catalog = await loadItemCatalog(library);
  let rows = 0;
  for (let id = 0; id < 65536; id++) {
    for (const tag of Object.keys(PASSIVE_SLOTS)) {
      const row = catalog.passives.attributes(tag, id);
      if (row) { (passives[tag] ??= {})[id] = row; rows++; }
    }
    const icon = animalBoosterIcon(catalog.animalBoosters, id);
    if (icon !== undefined) animals[id] = icon;
  }
  if (rows !== catalog.passives.size) throw Error(`${rows} of ${catalog.passives.size} rows of the item table found`);
  const items = catalog.items.map(item => ({ idx: item.idx, name: item.name, folder: item.folder, base: item.base,
    title: item.title, description: item.description, behaviour: item.behaviour, states: states(item) }));
  const body = JSON.stringify({ missing: missing.map(item => item.name), items, cube: states(catalog.cube), passives, animals });
  await fetch("/out/items", { method: "POST", body });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
