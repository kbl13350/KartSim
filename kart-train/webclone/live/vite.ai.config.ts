// Builds the AI page: the game's own client plus the AI hooks, into dist-ai. live.py build copies this file
// and the live-*.ts sources next to the client (webclone/KartSim-src/client) and runs
//   npx vite build --config vite.ai.config.ts        (with VITE_MULTIPLAYER_SAME_ORIGIN=1)
// The client's source files stay as they are on disk: the calls are added while bundling. The build fails
// when a place to add them is not found exactly once (the client's source changed; look at HOOKS).
import { defineConfig, mergeConfig, type Plugin } from "vite";
import { existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import base from "./vite.config.ts";

// The share downloads its assets into webclone/site, rather than the upstream repository's mirror folder.
// The release mirror has already hashed the audio worker's filename once. Resolve that file explicitly;
// Vite can then bundle the real worker without a second copy of the resource mirror or changes to game code.
const site = fileURLToPath(new URL("../../site/", import.meta.url));
const assets = fileURLToPath(new URL("../../site/assets/", import.meta.url));
const workerName = "VorbisDecodeWorker-IhDQFtip.js";
const workers = existsSync(assets) ? readdirSync(assets).filter(name => /^VorbisDecodeWorker-IhDQFtip(?:-[\w-]+)?\.js$/.test(name)) : [];
const worker = workers.includes(workerName) ? workerName : workers.length === 1 ? workers[0] : null;
if (!worker) throw new Error("AI 页面缺少音频解码资源或找到了多个版本。请先在分享版根目录运行 python webclone/mirror.py sync，再重试。");

interface Hook { file: string; find: string; put: string; where: "before" | "top" | "replace" }

const HOOKS: Hook[] = [
  { file: "src/timeattack/ready-replays.ts", find: "", put: 'import { loadLocalFeaturedMenu } from "../../live-replays";\n', where: "top" },
  { file: "src/timeattack/ready-replays.ts", find: "return featuredEntries(await fetchFeaturedReplays(session));",
    put: "return loadLocalFeaturedMenu();", where: "replace" },
  { file: "src/timeattack/ready-home.ts", find: "", put: 'import { deleteLeagueReplay } from "../../live-replays";\n', where: "top" },
  { file: "src/timeattack/ready-home.ts", find: "onReplayDelete: entry => {",
    put: `onReplayDelete: entry => {
        if (entry.source === "featured") {
          void deleteLeagueReplay(replays, entry).then(deleted => {
            if (deleted && controller.activeHome === view) refreshReplays("league");
          }).catch(error => view.showNotice("删除回放：" + (error instanceof Error ? error.message : String(error))));
          return;
        }`, where: "replace" },
  { file: "src/ui/main-menu-view.ts", find: "const remove = { x: box.x + box.width - 26 - 3, y: box.y + 2, width: 26, height: 26 };",
    put: 'const removeWidth = entry.source === "featured" ? 58 : 26;\n        const remove = { x: box.x + box.width - removeWidth - 3, y: box.y + 2, width: removeWidth, height: 26 };', where: "replace" },
  { file: "src/ui/main-menu-view.ts", find: "const state = art?.remove[st(removeKey, this.hovered, this.pressed)];",
    put: `if (entry.source === "featured") {
          context.fillStyle = this.hovered === removeKey ? "rgb(190,52,52)" : "rgb(155,45,45)";
          context.beginPath();
          context.roundRect(remove.x, remove.y, remove.width, remove.height, 4);
          context.fill();
          label("删除", remove, 15, "white", "center");
        }
        const state = entry.source === "featured" ? undefined : art?.remove[st(removeKey, this.hovered, this.pressed)];`, where: "replace" },
  { file: "src/ui/main-menu-view.ts", find: 'else label("×", remove, 18, this.hovered === removeKey ? "white" : "rgb(220,220,220)", "center");',
    put: 'else if (entry.source !== "featured") label("×", remove, 18, this.hovered === removeKey ? "white" : "rgb(220,220,220)", "center");', where: "replace" },
  // the steppable clock has to exist before any game module runs
  { file: "src/main.ts", find: "", put: 'import "../live-clock";\n', where: "top" },
  { file: "src/timeattack/driving-loop.ts", find: "", put: 'import { aiBeforeInput, aiAllowsDrivingStep } from "../../live-hook";\n', where: "top" },
  { file: "src/timeattack/driving-loop.ts", find: "host.advanceResetCompletion(effectiveNowMs);",
    put: "if (!aiAllowsDrivingStep(stage, effectiveNowMs)) return;\n  ", where: "before" },
  // once per time-attack frame, right before the game reads that frame's keys
  { file: "src/timeattack/driving-loop.ts", find: "host.drainDrivingInput(effectiveNowMs, rawNowMs);",
    put: "aiBeforeInput(stage, effectiveNowMs);\n  ", where: "before" },
  { file: "src/timeattack/start-grid.ts", find: "", put: 'import { aiBeforePlacement } from "../../live-hook";\n', where: "top" },
  // where a race puts the kart on the start grid, before the slot's place is worked out
  { file: "src/timeattack/start-grid.ts",
    find: "const offset = formulaOf(host.session) ? -1.7 : dependencies.slotOffset(host.currentPlayerSlot);",
    put: "aiBeforePlacement(host);\n  ", where: "before" },
  { file: "src/timeattack/action-dispatch.ts", find: "", put: 'import { aiKeepsRecord } from "../../live-hook";\n', where: "top" },
  // where a finished race is saved as the player's record and ghost
  { file: "src/timeattack/action-dispatch.ts", find: "action.isNewRecord && !storyRaceOf(host.session.selection)",
    put: "aiKeepsRecord(host) && ", where: "before" },
  { file: "src/timeattack/ready-flow.ts", find: "", put: 'import { aiReadyShown, aiStartRace } from "../../live-hook";\n', where: "top" },
  { file: "src/timeattack/ready-flow.ts", find: "", put: 'import { prepareReadyAppearance } from "../../live-appearance";\n', where: "top" },
  { file: "src/timeattack/ready-flow.ts", find: "const { selection, library, bgm } = controller.readyStageContext();",
    put: "let { selection, library, bgm } = controller.readyStageContext();", where: "replace" },
  { file: "src/timeattack/ready-flow.ts", find: "garage?.freeze();",
    put: "const appearance = await prepareReadyAppearance(host, selection);\n    selection = appearance.selection;\n    profile = appearance.profile;\n    ", where: "before" },
  { file: "src/timeattack/ready-flow.ts", find: "await host.startRace(resolvedSelection);",
    put: "await aiStartRace(host, resolvedSelection);", where: "replace" },
  // Ready has been shown and its opening lock has been released.
  { file: "src/timeattack/ready-flow.ts", find: "if (readyShown) syncReadyHome(controller as unknown as ReadyHomeController);",
    put: "if (readyShown) aiReadyShown(controller);\n    ", where: "before" },
];

function aiHooks(): Plugin {
  const done = new Set<Hook>();
  return {
    name: "ai-live-hooks",
    enforce: "pre",
    transform(code, id) {
      const path = id.split("?")[0]!.replace(/\\/g, "/");
      let out = code;
      for (const hook of HOOKS) {
        if (!path.endsWith(`/client/${hook.file}`)) continue;
        if (hook.where === "top") out = hook.put + out;
        else {
          const at = out.indexOf(hook.find);
          if (at < 0 || out.indexOf(hook.find, at + 1) >= 0)
            this.error(`AI page: "${hook.find}" is not in ${hook.file} exactly once; the client's source changed`);
          out = out.slice(0, at) + hook.put + out.slice(at + (hook.where === "replace" ? hook.find.length : 0));
        }
        done.add(hook);
      }
      return out === code ? null : { code: out, map: null };
    },
    buildEnd() {
      const missed = HOOKS.filter(hook => !done.has(hook)).map(hook => hook.file);
      if (missed.length) this.error(`AI page: nothing was added to ${[...new Set(missed)].join(", ")}; the client's files moved`);
    },
  };
}

export default mergeConfig(base, defineConfig({
  publicDir: site,
  resolve: { alias: { [`/assets/${workerName}`]: fileURLToPath(new URL(`../../site/assets/${worker}`, import.meta.url)) } },
  plugins: [aiHooks()],
  build: { outDir: "dist-ai", emptyOutDir: true },
}));
