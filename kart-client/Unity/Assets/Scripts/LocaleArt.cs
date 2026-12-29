using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace KartClient
{
    /// <summary>Language-specific UI art shared by the touch interface and desktop races.
    /// Keep the existing texture object so cached sprites, atlases and hidden views update together.</summary>
    static class LocaleArt
    {
        const string Chapter = "pack/chapters/";
        static readonly PicturePak ui = new("locale-ui.pak"), cards = new("locale-cards.pak");
        static readonly Dictionary<string, Texture2D> touch = new();
        static readonly List<(Texture2D texture, string key)> live = new();

        public static Awaitable Open() => ui.Open();
        public static Awaitable OpenCards() => cards.Open();

        public static Texture2D Touch(string name) => Local(name) ?? KartBase.Art.Load<Texture2D>(name);
        public static async Awaitable<Texture2D> TouchAsync(string name) => Local(name) ?? await KartBase.Art.LoadAsync<Texture2D>(name);

        static Texture2D Local(string name)
        {
            if (touch.TryGetValue(name, out var known) && known) return known;
            string key = "touch/" + name;
            if (!ui.Has("en/" + key)) return null;
            var image = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
            Fill(image, key, null);
            return touch[name] = image;
        }

        static byte[] Variant(string key)
        {
            if (!key.StartsWith(Chapter, System.StringComparison.Ordinal)) return ui.Read(GameLanguage.Code + "/" + key);
            // Chapter packs already contain their Chinese cards. A single-state design serves all four button states.
            if (GameLanguage.Index == 0) return SchoolPack.Of("chapters")?.File(key[Chapter.Length..]);
            string path = GameLanguage.Code + "/" + key;
            return cards.Read(path) ?? (path.Length > 2 && path[^2] == '-' && path[^1] is '1' or '2' or '3' ? cards.Read(path[..^1] + "0") : null);
        }

        public static void Fill(Texture2D image, string key, byte[] original)
        {
            bool localized = ui.Has("en/" + key) || key.StartsWith(Chapter + "card-", System.StringComparison.Ordinal);
            var bytes = localized && (GameLanguage.Index != 0 || original == null) ? Variant(key) : original;
            if (bytes == null || !image.LoadImage(bytes, true)) throw new InvalidDataException(key);
            if (!localized) return;
            if (live.Count % 128 == 127) live.RemoveAll(entry => !entry.texture);
            live.Add((image, key));
        }

        public static void Refresh()
        {
            live.RemoveAll(entry => !entry.texture);
            foreach (var (image, key) in live)
            {
                var bytes = Variant(key);
                if (bytes != null && !image.LoadImage(bytes, true)) Debug.LogError(key);
            }
        }
    }
}
