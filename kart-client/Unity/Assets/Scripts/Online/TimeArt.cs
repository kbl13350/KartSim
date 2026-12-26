using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The original's windows of 赛道对决, the rankings and the replays (tools/webui_tamodes.py); their pictures are drawn like the garage's.</summary>
    static class TimeArt
    {
#pragma warning disable 0649
        sealed class Book
        {
            public Dictionary<string, WebNode> trees;
            public Dictionary<string, JArray[]> frames;
            public Dictionary<string, float[]> plates;
            public Dictionary<string, SoloWord[]> words;
        }
#pragma warning restore 0649
        static Book book;

        static Book Data
        {
            get
            {
                if (book != null) return book;
                book = JsonConvert.DeserializeObject<Book>(File.ReadAllText(WebUi.PathOf("garage/ta/ta.json")));
                foreach (var (name, states) in book.frames) Garage.Book.frames.TryAdd(name, states);
                foreach (var (name, place) in book.plates) (Solo.Data.plates[name], Solo.Data.words[name]) = (place, book.words[name]);
                return book;
            }
        }

        public static WebNode Tree(string name) => Data.trees[name];
        /// <summary>A control of a window.</summary>
        public static WebNode Find(string tree, string name)
        {
            static WebNode In(WebNode node, string name) => node.name == name ? node : node.parts?.Select(part => In(part, name)).FirstOrDefault(found => found != null);
            return In(Tree(tree), name);
        }
        /// <summary>The file of one of the original's pictures, as tools/export/trees.js spells it.</summary>
        public static string Named(string picture) => "ta/" + string.Concat(picture.Select(letter => letter < 128 ? letter.ToString() : $"~{(int)letter:x}"));

        /// <summary>A page written down from the web client, with its words.</summary>
        public static RectTransform Page(Transform parent, string name) => Data == null ? null : Solo.Page(parent, name, picture: "garage/ta/" + name);
    }

#pragma warning disable 0649
    [Serializable] public class PackRun { public string name; public PackBlob data; }
    [Serializable] public class PackPortrait { public int character; public bool beaten; public PackBlob data; }
    public partial class PackDocument { public PackRun[] runs; public PackPortrait[] portraits; }
#pragma warning restore 0649

    /// <summary>The opponents of 赛道对决 (tools/solo_content.py): how they drove, and their pictures.</summary>
    static class Duelists
    {
        static PackData pack;
        static readonly Dictionary<(int, bool), Texture2D> portraits = new();

        public static async Awaitable Load(string server) => pack ??= await Content.Get("solo", Content.Solo("duels") ?? throw new InvalidDataException("资源目录里没有赛道对决"), server);

        /// <summary>The recording of a stage, driven by whom the server names.</summary>
        public static Ksv Run(DuelStage stage)
        {
            var run = Array.Find(pack.Document.runs, one => one.name == stage.ksv) ?? throw new InvalidDataException($"缺少 {stage.npc.name} 的对决录像 {(stage.ksv is { Length: > 0 } name ? name : "（未配置）")}。");
            var read = Ksv.Read(pack.Bytes(run.data).ToArray());
            if (read.players.Count == 0) throw new InvalidDataException($"{stage.npc.name} 的对决录像里没有车手。");
            var driver = read.players[0];
            driver.name = stage.npc.name;
            if (Content.Kart(stage.npc.kartId) != null) driver.kart = stage.npc.kartId;
            if (Content.Rider(stage.npc.characterId, 0) != null) driver.character = stage.npc.characterId;
            (driver.paint, driver.dye) = (stage.npc.color, stage.npc.dye);
            read.players.RemoveRange(1, read.players.Count - 1);
            return read;
        }

        /// <summary>The portrait; `beaten` null when the original has none of the beaten opponent.</summary>
        public static Texture2D Portrait(int character, bool beaten)
        {
            if (portraits.TryGetValue((character, beaten), out var known)) return known;
            Texture2D picture = null;
            if (pack != null && Array.Find(pack.Document.portraits, one => one.character == character && one.beaten == beaten) is { } found)
            {
                picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = "Portrait" };
                picture.LoadImage(pack.Bytes(found.data).ToArray(), true);
            }
            if (pack != null) portraits[(character, beaten)] = picture;
            return picture;
        }
    }
}
