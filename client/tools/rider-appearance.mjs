// Share the descriptor cache, equipped outfit and ordinary pet with the
// generated garage/room preview, without altering standalone character cards.
export function applyRiderAppearance(file, source) {
  const patch = (before, after) => {
    if (source.split(before).length !== 2) throw Error("Rider preview changed: " + before);
    source = source.replace(before, () => after);
  };
  if (file === "multiplayer.js") {
    patch("alwaysLink = false, kartId = 0) { return createLobbyAvatarCamera(lobbyAvatarCameraDependencies, team, reverse, linkedCharacterId, alwaysLink, kartId);",
      "alwaysLink = false, kartId = 0, groundPet = false) { return createLobbyAvatarCamera(lobbyAvatarCameraDependencies, team, reverse, linkedCharacterId, alwaysLink, kartId, groundPet);");
    return source;
  }
  if (file === "vehicle.js") {
    // Ordinary pets are mounted on the kart body, so the linked rider's
    // decoration sockets are not needed for slot 21.
    patch("[8, 9, 11, 12, 16, 17, 21, 26, 52].some", "[8, 9, 11, 12, 16, 17, 26, 52].some");
    patch("左右手饰、宠物、炫光和飞宠", "左右手饰、炫光和飞宠");
    // Special finish gestures 34/35 may be absent from a costume. Keep a
    // valid pose for the sequencer when the race requests either gesture.
    for (const clip of ["f22", "f23"])
      patch(`${clip}: g9(n, "${clip}"),`, `${clip}: n.get("${clip}") ?? g9(n, "f10"),`);
    const start = source.indexOf("      ((e = (async () => {", source.indexOf("function D10(n) {"));
    const end = source.indexOf("      ES.set(n, e)),", start);
    if (start < 0 || end < start || !source.slice(start, end).includes("gw.parse("))
      throw Error("Character descriptor loader changed");
    return 'import { costumeTables } from "../resources/character-costumes.ts";\n' +
      source.slice(0, start) + "      ((e = costumeTables(n).then(([direct, sets]) => gw.parse(direct, sets))),\n" +
      source.slice(end);
  }
  if (file !== "ui.js") return source;
  patch("C = SR([...f.keys()], v, xR(E)),", "C = fallbackFaceSources([...f.keys()], v, xR(E), SR),");
  patch("async function Ho(n, e,", "export { Ho as loadCharacterCard };\n\nasync function Ho(n, e,");
  patch("    flyingPet: 52,", "    flyingPet: 52,\n    pet: 21,\n    uniform: 18,");
  patch("  let M, E, _, C, S, G, I;", "  let M, E, _, C, S, G, I, uniformUnavailable = false, hasGroundPet = false;");
  patch("((M = await Ho(n, t, i, r, h.panelMode, g, e.characterAniType, p, l)),",
    "(({ rider: M, unavailable: uniformUnavailable } = await dressCharacter(n, t, a.equipment.itemIds[18],\n" +
    "          item => Ho(n, item, i, r, h.panelMode, g, e.characterAniType, p, l))),");
  patch("        const O = await Ma(n, a.equipment.itemIds[52]);",
    '        hasGroundPet = await equipGroundPet(Q, n, a.equipment.itemIds[21], i, r, d ? "linked-preview" : "preview");\n' +
    "        const O = await Ma(n, a.equipment.itemIds[52]);");
  patch("      flyingPet: _,", "      flyingPet: _,\n      uniformUnavailable, hasGroundPet,");
  return 'import { dressCharacter, fallbackFaceSources } from "../resources/character-costumes.ts";\n' +
    'import { equipGroundPet } from "../vehicle/rider-pet.ts";\n' + source;
}
