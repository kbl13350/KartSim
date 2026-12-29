using System.Collections.Generic;
using System.IO;
using System.Text;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What comes with the app about the season's events: the original's sentences (season.json) and pictures (season.pak, tools/webui_season.py).</summary>
    static class SeasonPak
    {
        static Dictionary<string, string> words;
        static Dictionary<string, int[]> places;
        static FileStream pak;
        static long start;
        static readonly Dictionary<string, Texture2D> pictures = new();

        public static async Awaitable Open()
        {
            if (words != null) return;
            var file = new FileStream(await GamePack.LocalFile("season.pak"), FileMode.Open, FileAccess.Read, FileShare.Read);
            using var reader = new BinaryReader(file, Encoding.UTF8, true);
            places = JsonConvert.DeserializeObject<Dictionary<string, int[]>>(Encoding.UTF8.GetString(reader.ReadBytes(reader.ReadInt32())));
            (start, pak) = (file.Position, file);
            words = JsonConvert.DeserializeObject<Dictionary<string, string>>(Encoding.UTF8.GetString(await GamePack.Read("season.json")));
        }

        /// <summary>A sentence ("back.missionShortCut"), with numbers and names put in.</summary>
        public static string Word(string key, params object[] values) => SeasonBook.Filled(Raw(key), values);
        public static string Raw(string key) => words.TryGetValue(key, out string text) ? text : key;

        public static Texture2D Look(string name)
        {
            if (pictures.TryGetValue(name, out var known)) return known;
            if (places == null || !places.TryGetValue(name, out var at)) return pictures[name] = null;
            var bytes = new byte[at[1]];
            pak.Position = start + at[0];
            for (int read = 0; read < bytes.Length;) read += pak.Read(bytes, read, bytes.Length - read) is > 0 and var got ? got : throw new EndOfStreamException("season.pak");
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
            LocaleArt.Fill(picture, "mobile/season/" + name, bytes);
            return pictures[name] = picture;
        }

        /// <summary>A picture as large as its place allows.</summary>
        public static RawImage Show(Transform on, Vector2 corner, Vector2 at, Vector2 size, string name)
        {
            var picture = Look(name);
            if (!picture) return null;
            float scale = Mathf.Min(size.x / picture.width, size.y / picture.height);
            var image = At(name, on, corner, at, new Vector2(picture.width, picture.height) * scale).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget) = (picture, false);
            return image;
        }

        /// <summary>What the season gives, as the web client pictures it (menus/item-icons.ts).</summary>
        public static void Goods(Transform on, float size, int category, int itemId)
        {
            string own = (category, itemId) switch { (34, 883 or 884) => "gacha", (34, 834) => "gacha-2", (77, _) => "lamp-" + itemId, _ => null };
            if (own == null || !Show(on, Center, Vector2.zero, new Vector2(size, size), own)) ItemPicture.Show(on, Center, Vector2.zero, new Vector2(size, size), category, itemId, "etc");
        }
    }
}
