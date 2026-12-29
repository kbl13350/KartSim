using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>Windows of the original as the web client lays them out, with their pictures and frames: a folder of webui (tools/webui_myroom.py).</summary>
    sealed class WebWindows
    {
#pragma warning disable 0649
        sealed class Book { public Dictionary<string, WebNode> trees; public Dictionary<string, JArray[]> frames; public Dictionary<string, string> words; }
#pragma warning restore 0649
        readonly string folder;
        readonly Book book;
        static readonly Dictionary<string, WebWindows> known = new();

        WebWindows(string name) => (folder, book) = (name + "/", JsonConvert.DeserializeObject<Book>(File.ReadAllText(Path.Combine(WebUi.Folder, name, name + ".json"))));

        public static WebWindows Of(string name) => known.TryGetValue(name, out var windows) ? windows : known[name] = new WebWindows(name);

        public WebNode this[string tree] => book.trees[tree];
        public Dictionary<string, JArray[]> Frames => book.frames;
        public Texture2D Art(string name) => WebUi.Has(folder + name) ? WebUi.Picture(folder + name) : null;
        readonly Dictionary<(int, int), Texture2D> balloons = new();

        /// <summary>
        /// The yellow talk balloon, put together at its own size (talk-balloon-frame.ts): smoothed piece by piece it takes up the white and coloured pixels
        /// beside it in the original's picture. Its colours hold their alpha already (KartStage.Laid), as the browser smooths them.
        /// </summary>
        public Texture2D Balloon(int width, int height)
        {
            if (balloons.TryGetValue((width, height), out var known)) return known;
            var frame = book.frames["YellowTalkBalloon"][0];
            int[] Of(int part) => frame[part].ToObject<int[]>();
            int[] caption = Of(1), side = Of(2), bottom = Of(5), margin = Of(6);
            var atlas = new Texture2D(2, 2);
            atlas.LoadImage(File.ReadAllBytes(WebUi.PathOf($"{folder}frame-{(string)frame[0]}.png")));
            // Where a pixel comes from in a row whose ends are kept and whose middle is drawn out.
            static int From(int at, int size, int of, int before, int after) => at < before ? at : at >= size - after ? of - size + at : before + (2 * (at - before) + 1) * (of - before - after) / (2 * (size - before - after));
            var pixels = new Color32[width * height];
            for (int y = 0; y < height; y++)
            {
                int foot = y < height - bottom[3] ? 0 : 2, row = atlas.height - 1 - caption[1] - From(y, height, caption[3] + side[3] + bottom[3], caption[3], bottom[3]);
                for (int x = 0; x < width; x++)
                {
                    Color32 one = atlas.GetPixel(caption[0] + From(x, width, caption[2], margin[foot], margin[foot + 1]), row);
                    byte Held(byte part) => (byte)((part * one.a + 127) / 255);
                    pixels[(height - 1 - y) * width + x] = new Color32(Held(one.r), Held(one.g), Held(one.b), one.a);
                }
            }
            Object.Destroy(atlas);
            var made = balloons[(width, height)] = new Texture2D(width, height, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = "Balloon" };
            made.SetPixels32(pixels);
            made.Apply(false, true);
            return made;
        }

        /// <summary>One of the original's sentences: a window's own, or one that belongs to none.</summary>
        public string Word(string tree, string key) => tree != null && book.trees[tree].strings is { } words && words.TryGetValue(key, out string text) || book.words.TryGetValue(key, out text) ? GameLanguage.Translate(text) : key;

        /// <summary>The first control of that name.</summary>
        public static WebNode Find(WebNode node, string name)
        {
            if (node.name == name) return node;
            foreach (var part in node.parts ?? System.Array.Empty<WebNode>()) if (Find(part, name) is { } found) return found;
            return null;
        }
    }
}
