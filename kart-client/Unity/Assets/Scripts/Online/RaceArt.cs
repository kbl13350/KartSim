using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Threading.Tasks;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from race.json (tools/race2d.py)
    public sealed class ArtNode
    {
        public string kind, name = "", picture, text, align = "", color, fill, render = "";
        public int parent;
        public float[] at;
        public bool hidden;
        public WebGlyphs characters;
        /// <summary>Which part of the picture it shows: left, top, right, bottom.</summary>
        public float[] part;
    }
    public sealed class ArtPiece { public int count; public bool add, deep, moves; public int[] index; public float[] uv; }
    public sealed class ArtTitle { public string key, chinese; public bool icon; }
    public sealed class ArtWords { public string name, description; }
    public sealed class ArtItems { public string abuseText; public ArtWords prompt; public Dictionary<int, ArtWords> descriptions; }
    public sealed class ArtData
    {
        public float[] advance;
        public Dictionary<string, WebPart[]> teamGauge;
        public Dictionary<string, ArtNode[]> results;
        public int[] teams;
        public Cover[] covers;
        public ArtTitle[] titles;
        public Dictionary<int, int> dyes;
        public ArtItems item;
        public CardData card;
    }

    /// <summary>
    /// Something that covers the screen for a while: the pieces of the game's own model, with their corners for every 40 ms.
    /// It is read when it is first wanted, beside the game.
    /// </summary>
    public sealed class Cover
    {
        public string name, file;
        /// <summary>What the original calls a hint of the lessons, where the name of its file is another.</summary>
        public string scene;
        public int stepMs, fine, frames, durationMs, holdMs, fadeInMs, pictures;
        public ArtPiece[] pieces;

        [JsonIgnore] public string home = "race";
        [JsonIgnore] public byte[] body;
        [JsonIgnore] public Texture2D[] textures;
        [JsonIgnore] public int[] corners, places;  // where a piece's corners and picture places begin in a frame
        [JsonIgnore] public int frameBytes;
        bool wanted;
        public static int Loading { get; private set; }

        public bool Ready
        {
            get
            {
                if (!wanted) Load();
                return body != null;
            }
        }

        async void Load()
        {
            wanted = true;
            Loading++;
            try
            {
                (corners, places) = (new int[pieces.Length], new int[pieces.Length]);
                int at = pieces.Length * 4;
                for (int i = 0; i < pieces.Length; i++) { corners[i] = at; at += pieces[i].count * 4; }
                for (int i = 0; i < pieces.Length; i++) if (pieces[i].moves) { places[i] = at; at += pieces[i].count * 8; }
                frameBytes = at;
                var packed = Resources.Load<TextAsset>($"{home}/cover/{file}").bytes;
                var pictures = new Texture2D[this.pictures];
                for (int i = 0; i < pictures.Length; i++)
                {
                    var request = Resources.LoadAsync<Texture2D>($"{home}/cover/{name}-{i}");
                    await request;
                    pictures[i] = (Texture2D)request.asset;
                    if (home == "school" && !WebUi.Wanted && Resources.Load<Texture2D>($"{home}/cover/{name}-{i}-touch") is { } touch && touch) pictures[i] = touch;  // it names the button, not the key
                    pictures[i].wrapMode = TextureWrapMode.Repeat;
                }
                var read = await Task.Run(() =>
                {
                    using var from = new GZipStream(new MemoryStream(packed), CompressionMode.Decompress);
                    var all = new byte[frames * frameBytes];
                    for (int have = 0; have < all.Length;)
                    {
                        int more = from.Read(all, have, all.Length - have);
                        if (more == 0) throw new InvalidDataException($"{file}: {have} of {all.Length} bytes");
                        have += more;
                    }
                    return all;
                });
                (textures, body) = (pictures, read);
            }
            catch (Exception error) { Debug.LogException(error); }
            finally { Loading--; }
        }
    }

    /// <summary>The pictures of races against others, from Resources/race (tools/race2d.py). Computers and phones both use them.</summary>
    static class RaceArt
    {
        static ArtData data;
        static readonly Dictionary<string, Texture2D> pictures = new();
        static readonly Dictionary<string, Cover> covers = new();

        public static bool There => Resources.Load<TextAsset>("race/race");
        public static ArtData Data => data ??= JsonConvert.DeserializeObject<ArtData>(Resources.Load<TextAsset>("race/race").text);
        /// <summary>A picture, or null when the game has none of that name.</summary>
        public static Texture2D Picture(string name)
        {
            if (pictures.TryGetValue(name, out var known)) return known;
            var found = Resources.Load<Texture2D>("race/" + name);
            if (!found) found = Resources.Load<Texture2D>("arena/" + name);
            return pictures[name] = found ? found : Resources.Load<Texture2D>("school/" + name);
        }

        public static Cover Cover(string name)
        {
            if (covers.Count == 0) foreach (var one in Data.covers) covers[one.name] = one;
            return covers.TryGetValue(name, out var cover) ? cover : ArenaArt.Cover(name) ?? SchoolArt.Cover(name);
        }

        /// <summary>What another part of the game brings, under names of its own.</summary>
        public static void Learn(Cover cover) { Cover(cover.name); covers[cover.name] = cover; }
        public static void Learn(string name, Texture2D picture) => pictures[name] = picture;
    }
}
