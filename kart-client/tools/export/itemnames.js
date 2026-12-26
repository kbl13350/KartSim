// The internal names of all items in the original's table, by which the web client finds the models of rewards that the shop does not sell.
import { itemModelNames } from "@game/menus/item-icons.ts";
import { loadGame } from "./load.js";

try {
  await fetch("/out/names", { method: "POST", body: JSON.stringify(Object.fromEntries(await itemModelNames((await loadGame()).library))) });
} catch (error) { await fetch("/out/error", { method: "POST", body: String(error?.stack ?? error) }); }
