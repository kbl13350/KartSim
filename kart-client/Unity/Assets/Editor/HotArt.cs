using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build;
using UnityEngine;

namespace KartClient.Editor
{
    public static class HotArt
    {
        [MenuItem("Kart/Build/Update art for active target")]
        public static void BuildActive() => Build(EditorUserBuildSettings.activeBuildTarget);

        public static string Build(BuildTarget target)
        {
            string name = target switch
            {
                BuildTarget.StandaloneOSX => "macos", BuildTarget.StandaloneWindows64 => "windows",
                BuildTarget.iOS => "ios", BuildTarget.Android => "android",
                _ => throw new BuildFailedException($"Unsupported target {target}")
            };
            string output = Path.GetFullPath("../Builds/art");
            Directory.CreateDirectory(output);
            AssetDatabase.Refresh();
            var sources = KartBase.Art.Sources();
            foreach (string key in new[] { "GameFont", "Korean", "KoreanLicense", "KartToon", "ui_loading", "touch_left", "race/race", "city/city", "arena/arena", "school/school", "item_etc" })
                if (!sources.ContainsKey(key)) throw new BuildFailedException($"Missing art: {key}. Export resources for the Unity client first.");
            var entries = sources.OrderBy(pair => pair.Key, StringComparer.Ordinal).ToArray();
            var build = new AssetBundleBuild
            {
                assetBundleName = name,
                assetNames = entries.Select(pair => pair.Value).ToArray(),
                addressableNames = entries.Select(pair => pair.Key.ToLowerInvariant()).ToArray()
            };
            var result = BuildPipeline.BuildAssetBundles(output, new[] { build },
                BuildAssetBundleOptions.ChunkBasedCompression | BuildAssetBundleOptions.StrictMode, target);
            string path = Path.Combine(output, name);
            if (!result || !File.Exists(path)) throw new BuildFailedException($"Failed to build {path}");
            Debug.Log($"Kart: built {path} ({sources.Count} assets)");
            return path;
        }
    }
}
