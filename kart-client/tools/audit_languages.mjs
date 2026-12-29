// node tools/audit_languages.mjs [Game/languages.json] [.work/language-audit.json]
// Companion files at the report path: .tsv for per-file counts and
// .unresolved.json for translation failures. No proprietary assets required.
// Point DOTNET at a .NET SDK executable or UNITY_CONTENTS at the Unity editor's Contents.
import { execFileSync, spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";

const project = resolve(import.meta.dirname, "..");
const assets = join(project, "Unity/Assets");
const input = resolve(process.argv[2] || join(project, "Game/languages.json"));
const report = resolve(process.argv[3] || join(project, ".work/language-audit.json"));
const hub = "/Applications/Unity/Hub/Editor";
const editors = process.env.UNITY_CONTENTS ? [process.env.UNITY_CONTENTS] : !existsSync(hub) ? [] :
  readdirSync(hub).sort().reverse().map(version => join(hub, version, "Unity.app/Contents"));
const embedded = editors.map(editor => join(editor, "Resources/Scripting/DotNetSdk/dotnet")).find(existsSync);
const dotnet = process.env.DOTNET || embedded || "dotnet";
if (process.argv.includes("--if-available") && !spawnSync(dotnet, ["--list-sdks"]).stdout?.length) {
  console.log("Skipped Roslyn language audit (no .NET SDK found)");
  process.exit(0);
}
const ask = (...args) => execFileSync(dotnet, args, { encoding: "utf8" });
const sdk = [...ask("--list-sdks").matchAll(/^(\d+\.\d+\.\d+) \[(.+)\]/gm)].at(-1);
const runtime = [...ask("--list-runtimes").matchAll(/^Microsoft.NETCore.App (\d+\.\d+\.\d+) \[(.+)\]/gm)].at(-1);
if (!sdk || !runtime) throw Error("Roslyn audit requires a .NET SDK");
const compiler = join(sdk[2], sdk[1], "Roslyn/bincore");
const libs = join(runtime[2], runtime[1]);
const work = mkdtempSync(join(tmpdir(), "kart-audit-"));
try {
  const references = readdirSync(libs).filter(f => f.endsWith(".dll")).map(f => join(libs, f));
  for (const lib of ["Microsoft.CodeAnalysis.dll", "Microsoft.CodeAnalysis.CSharp.dll"]) {
    references.push(join(compiler, lib));
    copyFileSync(join(compiler, lib), join(work, lib));
  }
  const target = join(work, "LanguageAudit.dll");
  execFileSync(dotnet, [join(compiler, "csc.dll"), "-nologo", "-nostdlib", "-langversion:latest", "-out:" + target,
    ...references.map(path => "-r:" + path), join(assets, "Scripts/LanguageTable.cs"), join(import.meta.dirname, "LanguageAudit.cs")],
    { stdio: "inherit" });
  writeFileSync(join(work, "LanguageAudit.runtimeconfig.json"), JSON.stringify({
    runtimeOptions: { framework: { name: "Microsoft.NETCore.App", version: runtime[1] } }
  }));
  mkdirSync(dirname(report), { recursive: true });
  process.exitCode = spawnSync(dotnet, [target, assets, input, report], { stdio: "inherit" }).status ?? 1;
  console.log("Detailed report:", report);
} finally {
  rmSync(work, { recursive: true, force: true });
}
