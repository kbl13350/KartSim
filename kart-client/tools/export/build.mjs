// Bundles the exporter page with the web client's own loaders:  node build.mjs <web client> <folder with node_modules> <page.js> <out.js>
import { createRequire } from "node:module";
import { readFileSync, realpathSync } from "node:fs";
import path from "node:path";
const [client, modules, entry, outfile] = process.argv.slice(2).map(item => path.resolve(item));
const { build } = createRequire(path.join(modules, "package.json"))("esbuild");
await build({ entryPoints: [entry], outfile, bundle: true, platform: "browser", format: "esm", target: "es2022",
  // The rider scene checks instanceof PerspectiveCamera. Resolve three from the same copy as the game.
  nodePaths: [path.join(client, "node_modules"), path.join(modules, "node_modules")], logLevel: "warning",
  plugins: [{ name: "game", setup(b) {
    b.onResolve({ filter: /^@game\// }, args => ({ path: realpathSync(path.join(client, "src", args.path.slice(6))) }));
    // The DXT decoder is internal to the generated module; the exporter needs it to write plain RGBA textures.
    b.onLoad({ filter: /[\\/]generated[\\/]formats\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8");
      if (!/function uK\(n, e\)/.test(source)) throw Error("formats.js no longer has the expected DXT fallback (uK)");
      if (!source.includes("const Rt = new WeakMap()") || !source.includes("bias: x2(e)")) throw Error("formats.js no longer has the expected drawing order (Rt)");
      if (!source.includes("async function sZ(n, e, t)") || !source.includes("async function oZ(n)")) throw Error("formats.js no longer has the expected plates (sZ, oZ)");
      return { contents: `${source}\nexport { uK as decodeCompressedTexture, dj as updateMaterialEntry, m4 as buttonStates, sZ as plateOf, oZ as plainPlate };\nexport const sortRecord = object => Rt.get(object);`, loader: "js" };
    });
    // The pictures of what is worn on the cards of 我的物品 (garage.js).
    b.onLoad({ filter: /[\\/]generated[\\/]ui\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8");
      if (!source.includes("async function La0(n, e, t, i)")) throw Error("ui.js no longer has the expected cards (La0)");
      return { contents: `${source}\nexport { La0 as cardOf };`, loader: "js" };
    });
    // The moving parts of the tachometers (hud.js).
    b.onLoad({ filter: /[\\/]generated[\\/]library\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8");
      if (!source.includes("function Rw(n, e, t = {})") || !source.includes("class Iw {") || !source.includes("async function eI(n, e, t, i") || !source.includes("async function hI(n, e")) throw Error("library.js no longer has the expected moving panels");
      return { contents: `${source}\nexport { Rw as loadMovingPanel, Iw as MovingPanel, fn as OverlayRenderer, eI as loadRaceHud, hI as loadBanners, dI as ActionPanel, tI as RaceHud, oI as loadMinimap, itemHudDependencies, multiplayerResultDependencies,
  giantBoostHudDependencies, roadblockResultDependencies, te as WindowView, ya as resourceBeside };`, loader: "js" };
    });
    // Paint and dye: an exporter page can ask for any two colours instead of an item's (load.js).
    b.onLoad({ filter: /[\\/]generated[\\/]vehicle\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8");
      if (source.split("palette: We,").length !== 3) throw Error("vehicle.js no longer has the expected two palette readers");
      for (const name of ["function $50(n, e", "function O50(n, e", "function E50(n, e", "const characterAssetOps = {", "const vehicleAssetOps = {", "const chargerEffectOps = {", "class s6 {", "class rv {", "function ie0(n, e, t, i)", "function de0(n, e)", "function le0(n)", "function _S(n)"]) if (!source.includes(name)) throw Error(`vehicle.js no longer has ${name}`);
      return { contents: `${source.replaceAll("palette: We,", "palette: (...args) => globalThis.exportPalette ?? We(...args),")}
export { $50 as loadTachometer, O50 as chooseTachometer, t3 as kartResources, characterAssetOps, s6 as LampFlares, rv as ExhaustSmoke, vehicleAssetOps, chargerEffectOps, I30 as ReadyCamera,
  ie0 as wornFiles, de0 as wornTextures, le0 as lightOpaqueParts, _S as sceneLength };`, loader: "js" };
    });
    // The scene's nodes, to follow what moves.
    b.onLoad({ filter: /[\\/]track-scene-assembly\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8"), place = "    rootObjects,\n    settings: model.settings,";
      if (source.split(place).length !== 2) throw Error("track-scene-assembly.js no longer has the expected result");
      return { contents: source.replace(place, "    store, materialEntries, morphControllers, blackPlanes,\n" + place), loader: "js" };
    });
    // The garage page's own loaders, tables and sums (garage.js).
    b.onLoad({ filter: /[\\/]generated[\\/]app\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8"), start = source.indexOf('const Oy = document.querySelector("#app");'), end = source.indexOf("export {", start);
      if (start < 0 || end < 0) throw Error("app.js no longer starts the game where it did");
      return { contents: source.slice(0, start) + source.slice(end), loader: "js" };
    });
    b.onLoad({ filter: /[\\/]generated[\\/]GarageXView-[\w-]+\.js$/ }, args => {
      const source = readFileSync(args.path, "utf8");
      for (const name of ["function zi(library", "function Wt(library", "async function cs(library", "function Me(source, vehicle", "function $n(part, strings", "function Fi(vehicle)", "function qi(a, e, t)"]) if (!source.includes(name)) throw Error(`GarageXView no longer has ${name}`);
      return { contents: `${source}
export { Je as loadPartModelScene, zi as loadGarageAssets, Wt as loadTuningAssets, cs as loadScoreSource, Me as vehicleScores, $n as partName, Fi as vehicleFunctions, qi as partsOf, da as loadRadar, ha as radarBaseline, la as radarAxes, ui as factoryAllowed, bi as loadSpecification, xs as createPreview, vs as defaultVersion, K as configurationOf, ie as writeConfiguration, te as applyConfiguration, fs as xunSkills, ms as factoryAbilities, Mt as factoryGroups, Ts as loadSkillAssets, Ns as xunPartLevel, Pn as isMaxPart, Vs as nextLevel };`, loader: "js" };
    });
    b.onResolve({ filter: /\?raw$/ }, args => ({ path: path.resolve(args.resolveDir, args.path.slice(0, -4)), namespace: "raw" }));
    b.onLoad({ filter: /.*/, namespace: "raw" }, args => ({
      contents: `export default ${JSON.stringify(readFileSync(args.path, "utf8"))};`, loader: "js" }));
  } }] });
