// Generated bridge for the release channel resolver, vehicle assembly and
// frozen race identities. Keep the runtime and menus on the same TS rules.
export function applySeasonModes(file, text) {
  // Preserve the adjacent Brave and Deathmatch guards when those transforms
  // run again on generated output.
  const afterChannel = '  if (n === "deathmatch") return e === "speedTeamCombine" && (t === void 0 || t === "p3553"); // deathmatch(lobby)';
  const afterRace = "  validateDeathmatchRace(n, e); // deathmatch(frozen-race)";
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
      afterChannel,
      afterChannel + "\n  if(isTier(n)||tierFromChannel(e))return isTier(n)&&tierFromChannel(e)===n&&(t===undefined||t==='p3553');\n  if(seasonRP(n)||rpModeForChannel(e))return seasonRP(n)&&rpModeForChannel(e)===n&&(t===undefined||t==='p3553');",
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
    patch(afterRace, afterRace + "\n  assertTierRace(n,e);");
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
  if (file === "formats.js") {
    text = 'import { specialMode, specialModes } from "../multiplayer/rotation-rules.ts";\n' + text;
    patch("const He = {", 'const He = {\n  flagTeam: { mode:"team", speed:7, gameType:7 },\n  RotationMode: { mode:"individual", speed:7, gameType:71 },');
    patch('He[n].mode === e && He[n].speed === t', '(He[n].mode === e || n === "RotationMode" && e === "team") && He[n].speed === t');
    patch("const xX = {", "const xX = {\n  ...Object.fromEntries(specialModes.map(m=>[m.gameplay,m.name])),");
    patch("function cw(n) {", "function cw(n) {\n  if(specialMode(n))return true;");
    patch(afterChannel, afterChannel + "\n  if(specialMode(n))return specialMode(n).channel===e && (t===undefined||t==='p3553');");
    patch('  const e = He[n.channelName].mode === "team";', '  if(specialMode(n.gameplay))return specialMode(n.gameplay).gameType;\n  const e = He[n.channelName].mode === "team";');
    patch("function roomModeLabelSource(n) {", "function roomModeLabelSource(n) {\n  if(specialMode(n.gameplay))return specialMode(n.gameplay).name;");
  }
  if (file === "library.js") {
    patch("function vI(n) {\n  switch (n) {", 'function vI(n) {\n  switch (n) {\n    case 68: return Object.freeze({ [Pn]: !0, modeId:n, kind:"ordinary", team:true });\n    case 7: case 8: case 50: case 51: case 67:\n      return Object.freeze({ [Pn]: !0, modeId:n, kind:"item", team:[7,51,67].includes(n) });');
  }
  if (file === "vehicle.js") {
    text = 'import { specialMode, isDuo, isFlag, duoColors, teamNumber, validDuoRace, validFlagState } from "../multiplayer/rotation-rules.ts";\nimport { timeAttackTrackCatalogAll as allArenaChoices } from "../resources/track-catalog.ts";\n' + text;
    text = 'import { FlagModels } from "../multiplayer/flag-models.ts";\n' + text;
    patch("    const itemRaceFields = await loadItemRaceFields(g, C, i, itemWorldFieldOps);",
      '    const flagModels = t.flag ? await FlagModels.load(g,C,i,itemPresenterOps,t.flag.gameType===7) : undefined;\n    if(flagModels)S.push(()=>flagModels.dispose());\n    const itemRaceFields = await loadItemRaceFields(g, C, i, itemWorldFieldOps);');
    patch("      itemCubes: itemRaceFields?.cubes,", "      flagModels,\n      itemCubes: itemRaceFields?.cubes,");
    patch("      drivingMode: vI(SX(e)),", "      gameplay: G2(e),\n      drivingMode: vI(SX(e)),");
    patch("    gameType: o.gameType,", "    gameType: specialMode(e.gameplay)?.gameType ?? o.gameType,");
    patch("  assertTierRace(n,e);", '  assertTierRace(n,e);\n  const special = specialMode(n.gameplay);\n  if(special && (special.team !== (n.mode === "team") || (isDuo(n.gameplay) && !validDuoRace(e)) || (isFlag(n.gameplay) && !validFlagState(e.flag,n.gameplay,new Set(e.roster.map(x=>x.playerId))))))throw Error("本局队伍或夺旗规则无效。");');
    patch('n.mode === "team" &&\n      ![1, 2].every', 'n.mode === "team" && !isDuo(n.gameplay) &&\n      ![1, 2].every');
    patch(': r.team !== 1 && r.team !== 2)', ': !teamNumber(r.team,isDuo(n.gameplay)))');
    patch(': isItemRaceRoom(e) // item-mode(lobby)', ': isFlag(e.gameplay) ? allArenaChoices(g)\n          : isItemRaceRoom(e) // item-mode(lobby)');
    patch('const Q = e.mode === "team" || t.roadblock', 'const Q = isDuo(e.gameplay) ? duoColors : e.mode === "team" || t.roadblock');
  }
  if (file === "ui.js") {
    text = 'import { characterArchive } from "../resources/character-archive.ts";\n' + text;
    patch(
      "  const h = n.files.filter((L) => L.containerId === u.containerId),\n    d = (L) => {\n      const k = (L.canonicalPath ?? L.virtualPath).replaceAll(\"\\\\\", \"/\"),\n        D = k.toLowerCase().lastIndexOf(\"/costume/\");\n      return D >= 0 ? k.slice(D + 1) : k.slice(k.lastIndexOf(\"/\") + 1);\n    },\n    f = new Map(h.map((L) => [d(L).toLowerCase(), L])),\n",
      "  const f = await characterArchive(n.files, u),\n",
    );
  }
  return text;
}
