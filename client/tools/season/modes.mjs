// Generated bridge for the release channel resolver, vehicle assembly and
// frozen race identities. Keep the runtime and menus on the same TS rules.
export function applySeasonModes(file, text) {
  const patch = (before, after) => {
    if (text.split(before).length !== 2)
      throw Error(file + " season bridge missing or ambiguous: " + before.slice(0, 80));
    text = text.replace(before, () => after);
  };
  if (file === "formats.js") {
    text = 'import { isTier, tierFromChannel, tierName } from "../multiplayer/tier-rules.ts";\n' + text;
    text = 'import { rpModeForChannel, rpModeLabel, seasonRP } from "../multiplayer/season-rp.ts";\n' + text;
    patch(
      "const He = {",
      'const He = {\n  tierMatching_speedIndi:{ mode:"individual", speed:7, gameType:1 },\n  tierMatching_itemNewItemIndi:{ mode:"individual", speed:7, gameType:2 },\n  bokbulbokSpeedIndi: { mode:"individual", speed:7, gameType:29 },\n  bokbulbokItemNewItemIndi: { mode:"individual", speed:7, gameType:27 },',
    );
    patch(
      '  rp: "RP竞速",',
      '  rp: "RP竞速",\n  tierSpeed:"个人竞速等级赛", tierItem:"个人道具等级赛",\n  rpSpeed:"个人 RP 竞速", rpItem:"个人 RP 道具",',
    );
    patch("function cw(n) {", "function cw(n) {\n  if(isTier(n)||seasonRP(n))return true;");
    patch(
      "function To(n, e, t) {",
      "function To(n, e, t) {\n  if(isTier(n)||tierFromChannel(e))return isTier(n)&&tierFromChannel(e)===n&&(t===undefined||t==='p3553');\n  if(seasonRP(n)||rpModeForChannel(e))return seasonRP(n)&&rpModeForChannel(e)===n&&(t===undefined||t==='p3553');",
    );
    patch(
      '    case "rp":',
      '    case "tierItem": return 2;\n    case "tierSpeed": return 1;\n    case "rpItem": return 27;\n    case "rpSpeed": return 29;\n    case "rp":',
    );
    patch(
      "function roomModeLabelSource(n) {",
      "function roomModeLabelSource(n) {\n  if(isTier(n.gameplay))return tierName(n.gameplay);\n  if(seasonRP(n.gameplay))return rpModeLabel(n.gameplay);",
    );
  }
  if (file === "library.js") {
    patch("const Yc = [", 'const Yc = [\n  {code:20,groupId:"item:crazy:1",title:"疯狂随机",cardToken:"crazyRandom@zz"},');
    text = 'import { validDraws, sameDraw, rolledSlots } from "../multiplayer/season-rp.ts";\n' + text;
    patch(
      text.slice(text.indexOf('const Y00 = "web-rp-speed-v1"'), text.indexOf("function mI(n) {")),
      "function ba(n,e) { return validDraws(n,e); }\n\n",
    );
    patch("([e, t]) => [e, { ...t }]", "([e, t]) => [e, structuredClone(t)]");
    patch(
      "i.kartId === e.draws[t].kartId &&\n            i.flyingPetId === e.draws[t].flyingPetId",
      "sameDraw(i,e.draws[t])",
    );
    patch(
      "const t = { ...n.itemIds, 3: e.kartId, 52: e.flyingPetId };",
      "const t = { ...n.itemIds, ...rolledSlots(e) };",
    );
    patch("    case 2: // item-mode(lobby)", "    case 27:\n    case 2: // item-mode(lobby)");
  }
  if (file === "vehicle.js") {
    text = 'import { assertTierRace } from "../multiplayer/tier-rules.ts";\n' + text;
    patch("    tierSeasonId: 0,", "    tierSeasonId: e.tierSeason ?? 0,");
    patch("function w40(n, e) {", "function w40(n, e) {\n  assertTierRace(n,e);");
    // The 光棍节 balloon references @zz but ships only @cn and @tw.
    // Prefer the exact reference, then use the CN variant if present.
    patch(
      "    for (const r of mk) {",
      '    for (const name of (i.endsWith("@zz") ? [i, i.slice(0,-3) + "@cn"] : [i])) for (const r of mk) {',
    );
    patch(
      "const s = n.exactCanonicalCandidates(`${e}/${i}.${r}`);",
      "const s = n.exactCanonicalCandidates(`${e}/${name}.${r}`);",
    );
    patch('G2(n) === "rp"\n      ? !ba(', '["rp","rpItem","rpSpeed"].includes(G2(n))\n      ? !ba(');
    patch('G2(n) === "item"\n      ? !isItemRaceRules', "isItemRaceRoom(n)\n      ? !isItemRaceRules");
    patch('G2(e) === "item" // item-mode(lobby)', "isItemRaceRoom(e) // item-mode(lobby)");
  }
  return text;
}
