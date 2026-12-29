using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using dnlib.DotNet;
using HybridCLR;
using HybridCLR.Commands;
using HybridCLR.Installer;
using HybridCLR.Settings;
using Newtonsoft.Json;
using UnityEditor;
using UnityEditor.Build;
using UnityEngine;

namespace KartClient.Editor
{
    public static class HotBuild
    {
        static string Arg(string name, string fallback = null)
        {
            var args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : fallback;
        }

        static long Serial => long.TryParse(Arg("-kart-serial"), out var id) && id > 0 ?
            id : throw new BuildFailedException("Expected -kart-serial <positive integer>.");
        static bool Mobile(BuildTarget target) => target is BuildTarget.Android or BuildTarget.iOS;
        static string Platform(BuildTarget target) => target switch
        {
            BuildTarget.StandaloneOSX => "macos", BuildTarget.StandaloneWindows64 => "windows",
            BuildTarget.Android => "android", BuildTarget.iOS => "ios",
            _ => throw new BuildFailedException("Unsupported platform " + target)
        };

        static string Digest(byte[] bytes)
        {
            using var sha = SHA256.Create();
            return BitConverter.ToString(sha.ComputeHash(bytes), 0, 16).Replace("-", "").ToLowerInvariant();
        }

        // Platform variants of the same sources have the same stamp. Changes to base APIs require a new generation.
        static string Source()
        {
            const string root = "Assets/Scripts/";
            var list = Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories)
                .Where(s => s.EndsWith(".cs") || s.EndsWith(".asmdef"))
                .Select(s => s.Replace('\\','/')).OrderBy(s => s, StringComparer.Ordinal);
            var text = string.Join("\n", list.Select(file => file.Substring(root.Length) + " " + Digest(File.ReadAllBytes(file))));
            return Digest(Encoding.UTF8.GetBytes(text));
        }

        [MenuItem("Kart/Build/Update scripts")]
        public static void Code()
        {
            var target = EditorUserBuildSettings.activeBuildTarget;
            var serial = Serial;
            string folder = Path.GetFullPath("../Builds/code/" + Platform(target));
            Directory.CreateDirectory(folder);
            string temp = Path.GetFullPath("Library/KartScripts/" + target);
            string file = Path.Combine(temp, "Kart.Game.dll");
            File.Delete(file);
            var dev = Environment.GetCommandLineArgs().Contains("-development");
            CompileDllCommand.CompileDll(temp, target, dev);
            using var module = ModuleDefMD.Load(File.ReadAllBytes(file));
            if (module.Assembly.Name != "Kart.Game") throw new BuildFailedException("Missing Kart.Game assembly");
            if (module.GetTypes().SelectMany(x => x.Methods).Any(m => m.HasImplMap))
                throw new BuildFailedException("Keep native imports in Kart.Base.");
            string rename = "Kart.Game.U" + serial;
            module.Assembly.Name = rename;
            module.Name = rename + ".dll";
            module.Write(Path.Combine(folder, "Kart.Game.dll"));
            File.WriteAllText(Path.Combine(folder, "source.txt"), Source());
            File.WriteAllText(Path.Combine(folder, "serial.txt"), serial.ToString());
            File.WriteAllText(Path.Combine(folder, "profile.txt"), Application.unityVersion + (dev ? " development" : " release"));
            Debug.Log("Kart update scripts: " + rename + " in " + folder);
        }

        public static void Update()
        {
            Code();
            HotArt.BuildActive();
        }

        static string[] MobileMetadata(BuildTarget target, bool development)
        {
            if (!Application.unityVersion.StartsWith("6000.7."))
                throw new BuildFailedException("Install Unity 6000.7.x for the pinned mobile runtime.");
            var installer = new InstallerController();
            if (!installer.HasInstalledHybridCLR() || installer.InstalledLibil2cppVersion != installer.PackageVersion)
                installer.InstallFromLocal(Path.GetFullPath("../.work/il2cpp/libil2cpp"));
            var config = HybridCLRSettings.instance;
            config.enable = true;
            config.hotUpdateAssemblies = Array.Empty<string>();
            config.hotUpdateAssemblyDefinitions = Array.Empty<UnityEditorInternal.AssemblyDefinitionAsset>();
            config.preserveHotUpdateAssemblies = new[] { "Kart.Game" };
            HybridCLRSettings.Save();
            EditorUserBuildSettings.development = development;
            // Analyse Kart.Game to generate bridges. Only versioned Kart.Game.U<n> assemblies are interpreted.
            // A placeholder named Kart.Game would shadow the built-in AOT assembly during reflection.
            PrebuildCommand.GenerateAll();
            File.WriteAllText(Path.Combine(SettingsUtil.GeneratedCppDir, "AssemblyManifest.inc"), "// No fixed-name patch assemblies.\n");
            var folder = SettingsUtil.GetAssembliesPostIl2CppStripDir(target);
            string path = "Assets/StreamingAssets/aot";
            Directory.CreateDirectory(path);
            var names = Directory.GetFiles(folder, "*.dll").Select(Path.GetFileName)
                .Where(x => x != "Kart.Game.dll" && x != "Assembly-CSharp.dll").OrderBy(x => x).ToArray();
            if (!names.Contains("mscorlib.dll") || !names.Contains("Kart.Base.dll"))
                throw new BuildFailedException("Incomplete AOT output in " + folder);
            foreach (string dll in names) File.Copy(Path.Combine(folder, dll), Path.Combine(path, dll + ".bytes"), true);
            return names;
        }

        public static void Base(BuildTarget target, bool development)
        {
            if (target != EditorUserBuildSettings.activeBuildTarget)
                throw new BuildFailedException("Switch the active build target first.");
            if (!KartBase.Updates.Configured) throw new BuildFailedException("Run tools/update.py export-key first.");
            if (Arg("-kart-version") is string playerVersion) PlayerSettings.bundleVersion = playerVersion;
            string physics = Digest(File.ReadAllBytes("../native/kartclient.wasm"));
            if (!File.Exists("Assets/GameFont/Resources/BootFont.otf") || !File.Exists("Assets/GameFont/Resources/BootKorean.ttf")) throw new BuildFailedException("Run tools/boot_font.py first.");
            Directory.CreateDirectory("Assets/StreamingAssets");
            AssetDatabase.DeleteAsset("Assets/StreamingAssets/aot");
            if (Directory.Exists("Assets/StreamingAssets/aot")) Directory.Delete("Assets/StreamingAssets/aot", true);
            string[] aot = Array.Empty<string>();
            File.Copy("../native/wasm3-LICENSE", "Assets/StreamingAssets/wasm3-LICENSE.txt", true);
            File.Copy("Packages/com.code-philosophy.hybridclr/LICENSE", "Assets/StreamingAssets/HybridCLR-LICENSE.txt", true);
            if (Mobile(target)) aot = MobileMetadata(target, development);
            else
            {
                SettingsUtil.Enable = false;
                PlayerSettings.SetScriptingBackend(NamedBuildTarget.Standalone, ScriptingImplementation.Mono2x);
            }
            var info = new { generation = KartBase.BaseInfo.Generation, serial = Serial,
                version = Arg("-kart-version", PlayerSettings.bundleVersion), code = Source(), physics, aot };
            File.WriteAllText("Assets/StreamingAssets/base.json", JsonConvert.SerializeObject(info), new UTF8Encoding(false));
            AssetDatabase.Refresh();
        }
    }
}
