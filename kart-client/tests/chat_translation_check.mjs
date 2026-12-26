/**
 * Plays the same made-up talk of a room to the web client's chat-translation.ts and to RoomTranslations.cs: lines come and go, answers of the server come
 * late, not at all or with nothing new, and time passes. Compares what is asked for, in which order, and what stands under every line after each step.
 *
 *     node tests/chat_translation_check.mjs
 *
 * Needs Unity (its .NET SDK compiles the C# side) and Node 22.18 or newer.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url)), client = process.env.KART_WEB_CLIENT ?? join(here, "../../client");
const unity = process.env.UNITY_CONTENTS ?? "/Applications/Unity/Hub/Editor/6000.6.7f1/Unity.app/Contents";
const RUNS = 400, STEPS = 120;

registerHooks({
  resolve: (name, context, next) => name.includes("i18n/locale") || name.includes("account-token-store") ? { url: `none:${name}`, shortCircuit: true }
    : next(name.startsWith(".") && !/\.[a-z]+$/.test(name) ? `${name}.ts` : name, context),
  load(url, context, next) {
    if (url.startsWith("none:")) return { format: "module", source: "export const gameLocale = () => 'zh-CN'; export const tokenAccess = () => undefined;", shortCircuit: true };
    if (!url.endsWith("/chat-translation.ts")) return next(url, context);
    // Node only strips types; these constructor parameters are also fields.
    const source = readFileSync(fileURLToPath(url), "utf8").replace(/constructor\(private request: TranslateMessage = requestChatTranslation,\s*private now: \(\) => number = Date\.now\) \{\}/,
      "request: any; now: any; constructor(request: any, now: any) { this.request = request; this.now = now; }");
    return { format: "module-typescript", source, shortCircuit: true };
  },
});
const { RoomChatTranslations, roomTranslationLines } = await import(join(client, "src/multiplayer/chat-translation.ts"));

let seed = 20261226;
const random = n => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return Math.floor(seed / 4294967296 * n); };
const words = ["hello", "你好", " ", "", "(笑)", "gg (笑)", "ㅎㅇ", "x".repeat(120), "y".repeat(121), "\u{1F60A}".repeat(120), "\u{1F60A}".repeat(121), "one\ntwo", "\u00a0", "快来", "ready?", "again"];
const read = text => text.replace("(笑)", "").trim() === text.trim() ? text : text.replace("(笑)", "").trim();

/** What happens: a line of the talk, the answer to the n-th open question, time, a room's update without news. */
const runs = Array.from({ length: RUNS }, () => {
  let sequence = 0;
  return Array.from({ length: STEPS }, () => {
    const dice = random(10);
    if (dice < 4) return { say: { sequence: sequence += 1 + random(3), playerId: `p${random(5)}`, text: words[random(words.length)] } };
    if (dice < 7) return { answer: random(3), with: ["none", "same", "fails", "text", "text", "text"][random(6)] };
    return dice < 9 ? { pass: random(20000) } : { update: true };
  });
});

async function play(steps) {
  const told = [], chat = [], open = [];
  let now = 0, changes = 0, asked = 0;
  const translations = new RoomChatTranslations((text, target, context) => {
    told.push(["ask", text, context.map(one => [one.speaker, one.text])]);
    return new Promise((resolve, reject) => open.push({ resolve, reject, text, number: asked++ }));
  }, () => now);
  const sync = () => translations.sync(roomTranslationLines(chat, "p0", read), "zh-CN", () => changes++);
  for (const step of steps) {
    if (step.say) { chat.push(step.say); if (chat.length > 32) chat.shift(); sync(); }
    if (step.pass) now += step.pass;
    if (step.update) sync();
    if (step.answer !== undefined && open.length) {
      const [one] = open.splice(step.answer % open.length, 1);
      if (step.with === "fails") one.reject(new Error("no")); else one.resolve(step.with === "none" ? undefined : step.with === "same" ? one.text : `译${one.number}`);
    }
    await new Promise(resolve => setImmediate(resolve));
    told.push([changes, chat.map(line => { const text = read(line.text), other = translations.get(line.sequence, text, "zh-CN"); return other && other !== text ? other : null; })]);
  }
  return told;
}
const wanted = [];
for (const steps of runs) wanted.push(await play(steps));

const work = mkdtempSync(join(tmpdir(), "chat-"));
writeFileSync(join(work, "input.json"), JSON.stringify(runs));
const sdk = join(unity, "Resources/Scripting/DotNetSdk"), dotnet = join(sdk, "dotnet"), engine = join(unity, "Resources/Scripting/Managed/UnityEngine");
const ask = (...args) => execFileSync(dotnet, args, { encoding: "utf8", maxBuffer: 1 << 28 });
const version = ask("--list-sdks").match(/^(\S+)/)[1], runtime = ask("--list-runtimes").match(/Microsoft\.NETCore\.App (\S+) \[(.+)\]/);
const references = [...["System.Runtime", "System.Private.CoreLib", "System.Collections", "System.Linq", "System.Console", "System.Runtime.Extensions", "System.Linq.Expressions", "System.ComponentModel.TypeConverter", "System.ObjectModel", "System.ComponentModel.Primitives", "netstandard"]
  .map(name => join(runtime[2], runtime[1], `${name}.dll`)), join(engine, "UnityEngine.CoreModule.dll"), join(unity, "Resources/Scripting/Managed/Newtonsoft.Json.dll")];
const out = join(work, "check.dll"), scripts = join(here, "../Unity/Assets/Scripts/Online");
try {
  ask(join(sdk, "sdk", version, "Roslyn/bincore/csc.dll"), "-nologo", "-nostdlib", "-langversion:preview", "-optimize", "-nowarn:CS0649,CS0169,CS0067", `-out:${out}`, ...references.map(path => `-r:${path}`),
    join(here, "ChatTranslationCheck.cs"), join(scripts, "RoomTranslations.cs"));
} catch (error) { console.error(error.stdout); process.exit(1); }
writeFileSync(join(work, "check.runtimeconfig.json"), JSON.stringify({ runtimeOptions: { tfm: "net8.0", framework: { name: "Microsoft.NETCore.App", version: runtime[1] } } }));
for (const path of references.slice(-2)) writeFileSync(join(work, path.split("/").pop()), readFileSync(path));
const got = JSON.parse(ask(out, join(work, "input.json")));

let different = 0, asks = 0;
wanted.forEach((steps, run) => {
  asks += steps.filter(one => one[0] === "ask").length;
  const at = steps.findIndex((step, i) => JSON.stringify(step) !== JSON.stringify(got[run][i]));
  if (at < 0 && steps.length === got[run].length) return;
  if (different++ < 3) console.log(`run ${run}, entry ${at}:\n  web ${JSON.stringify(steps[at])}\n  C#  ${JSON.stringify(got[run][at])}`);
});
console.log(`${RUNS} talks of ${STEPS} steps with ${asks} questions compared, ${different} different`);
process.exit(different ? 1 : 0);
