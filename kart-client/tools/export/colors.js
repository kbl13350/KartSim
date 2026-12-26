// The colours of every paint (category 2) and dye (70), and each character's own dye.
import { loadCharacterColorTable } from "@game/resources/character-color-table.ts";

export async function colorTable({ library }) {
  const table = await loadCharacterColorTable(library), rows = map => [...map].map(([id, { primary, high }]) => ({ id, primary, high }));
  return { paints: rows(table.colors), dyes: rows(table.riderColors), characters: Object.fromEntries(table.characterColorIds) };
}
