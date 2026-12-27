using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using Object = UnityEngine.Object;

namespace KartBase
{
    /// <summary>One bundle for this platform. Only the selected game assembly asks for the assets in it.</summary>
    public static class Art
    {
        static AssetBundle bundle;
#if UNITY_EDITOR
        static Dictionary<string, string> local;

        // The editor and bundle build use the exact same keys, including folder names and excluding file extensions.
        public static Dictionary<string, string> Sources()
        {
            var names = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            foreach (string group in new[] { "GameFont", "GameTouch", "Icons", "Shaders" })
            {
                string root = $"Assets/{group}/Art/";
                if (!Directory.Exists(root)) throw new DirectoryNotFoundException($"游戏美术资源目录不存在：{root}");
                foreach (string item in Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories))
                {
                    string path = item.Replace('\\', '/');
                    string ext = Path.GetExtension(path);
                    if (ext is not (".otf" or ".ttf" or ".json" or ".bytes" or ".jpg" or ".png" or ".shader")) continue;
                    string key = path.Substring(root.Length, path.Length - root.Length - ext.Length);
                    if (!names.TryAdd(key, path)) throw new InvalidDataException($"资源名重复：{names[key]} 和 {path}");
                }
            }
            return names;
        }
#endif
        public static void Open(string path)
        {
            if (bundle) bundle.Unload(true);
#if UNITY_EDITOR
            local = null;
            if (string.IsNullOrEmpty(path)) { local = Sources(); return; }
#endif
            bundle = AssetBundle.LoadFromFile(path);
            if (!bundle) throw new InvalidDataException("无法打开当前平台的美术资源包");
            if (!Load<Font>("GameFont") || !Load<Shader>("KartToon") || !Load<Texture2D>("ui_loading"))
            {
                bundle.Unload(true);
                throw new InvalidDataException("美术资源包缺少字体、着色器或启动图片");
            }
        }

        public static T Load<T>(string name) where T : Object
        {
#if UNITY_EDITOR
            if (local != null) return local.TryGetValue(name, out string path) ? UnityEditor.AssetDatabase.LoadAssetAtPath<T>(path) : null;
#endif
            // Some pictures have a fallback when the bundle has no art of that name.
            return bundle.LoadAsset<T>(name.ToLowerInvariant());
        }

        public static async Awaitable<T> LoadAsync<T>(string name) where T : Object
        {
#if UNITY_EDITOR
            if (local != null) return Load<T>(name);
#endif
            var read = bundle.LoadAssetAsync<T>(name.ToLowerInvariant());
            await read;
            return read.asset as T;
        }
    }
}
