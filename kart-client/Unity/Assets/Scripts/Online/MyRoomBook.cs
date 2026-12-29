using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from myroom.json (tools/webui_myroom.py) and by the server
    public sealed class MyRoomFile { public int bytes; public string hash; }
    /// <summary>A place where a room can be: the points are x, y, z and the floor below them, in the web client's coordinates.</summary>
    public sealed class MyRoomPlace
    {
        public int id;
        public string title, song;
        public bool standard;
        public MyRoomFile pack, walk;
        public float kartScale;
        public float[] rider, parking, area;
        /// <summary>Karts of visitors stand in `row` (from seat 1 on), those on show at `displays`.</summary>
        public float[][] displays, row, riders;
    }
    public sealed class MyRoomSong { public int id; public string label, song; }
    public sealed class CareerInfo
    {
        public int id, mainType, subType, careerType, clearValue, rewardPoint, rewardEmblemId, preClearCareerId;
        public string title, desc, help, texture;
        public bool showCondition, hidden;
        public int[] multiIds;
        /// <summary>What it needs: one of several careers each of them.</summary>
        public int Target => multiIds.Length > 0 ? multiIds.Length : clearValue;
    }
    public sealed class EmblemInfo { public int id; public string name, desc; }

    public sealed class CareerState { public int id, value; public string state; public bool locked, untracked; public long completedAt; public bool Done => state == "rewarded"; public bool Ready => state == "complete"; }
    public sealed class CareerDate { public int id; public long completedAt; }
    public sealed class CareerList { public string nickname; public bool owner; public int points; public Progress progress; public CareerState[] careers; public CareerDate[] recent; }
    public sealed class CareerGain { public int point, points, emblem; }
    public sealed class EmblemOwned { public int id; public long acquiredAt; }
    public sealed class EmblemList { public string nickname; public bool owner; public EmblemOwned[] emblems; public int[] main; }
    public sealed class DictionaryPart { public int category; public string name; public int[] items, collected; }
    public sealed class DictionaryReward { public int category, item, count; }
    public sealed class DictionaryList { public string nickname; public bool owner; public DictionaryPart[] categories; public Dictionary<int, int> kartGrades; public DictionaryReward reward; public int total, collected, rewarded, claimable; }
    public sealed class DictionaryGain { public int items, koin; public Wallet wallet; public DictionaryList dictionary; }
#pragma warning restore 0649

    /// <summary>What comes with the app about 小屋: the rooms, careers, emblems and songs of the original.</summary>
    static class MyRoomBook
    {
        const int Usual = 16;

        sealed class Book { public MyRoomPlace[] rooms; public MyRoomSong[] choices; public string usual; public CareerInfo[] careers; public EmblemInfo[] emblems; public Dictionary<int, int> strides; public MyRoomFile walk; public Dictionary<string, string> words; }

        static Book book;
        static FileStream signs;
        static long signsAt;
        static Dictionary<string, int[]> signPlaces;
        static readonly Dictionary<string, Texture2D> pictures = new();

        public static async Awaitable Open()
        {
            if (book != null) return;
            var file = new FileStream(await GamePack.LocalFile("signs.pak"), FileMode.Open, FileAccess.Read, FileShare.Read);
            using var reader = new BinaryReader(file, Encoding.UTF8, true);
            signPlaces = JsonConvert.DeserializeObject<Dictionary<string, int[]>>(Encoding.UTF8.GetString(reader.ReadBytes(reader.ReadInt32())));
            (signsAt, signs) = (file.Position, file);
            var found = JsonConvert.DeserializeObject<Book>(Encoding.UTF8.GetString(await GamePack.Read("myroom.json")));
            (Careers, Emblems) = (found.careers.ToDictionary(one => one.id), found.emblems.ToDictionary(one => one.id));
            book = found;
        }

        public static MyRoomPlace[] Rooms => book.rooms;
        public static MyRoomSong[] Songs => book.choices;
        public static Dictionary<int, CareerInfo> Careers { get; private set; }
        public static Dictionary<int, EmblemInfo> Emblems { get; private set; }
        public static MyRoomPlace Room(int id) => book.rooms.FirstOrDefault(room => room.id == (id == 0 ? Usual : id)) ?? book.rooms.First(room => room.id == Usual);
        /// <summary>One of the original's sentences about couples, the expedition or the dictionary.</summary>
        public static string Word(string key) => book.words.TryGetValue(key, out string text) ? GameLanguage.Translate(text) : key;
        public static int Stride(int character) => book.strides.TryGetValue(character, out int clip) ? clip : -1;

        public static Awaitable<PackData> Scenery(MyRoomPlace room, string server) => Content.Get("rooms", Entry(room.id.ToString(), room.pack), server);
        public static Awaitable<PackData> Walls(MyRoomPlace room, string server) => Content.Get("rooms", Entry("walk-" + room.id, room.walk), server);
        public static Awaitable<PackData> Strides(string server) => Content.Get("rooms", Entry("walk", book.walk), server);
        static PackEntry Entry(string id, MyRoomFile file) => new() { id = id, hash = file.hash, bytes = file.bytes };

        /// <summary>
        /// The song of a room, as "folder-name" of its file: the one chosen in 管理, else the place's own, else the one that the player chose for the home page.
        /// </summary>
        public static string Song(int choice, int room) => book.choices.FirstOrDefault(one => one.id == choice)?.song
            ?? (Room(room).song is { Length: > 0 } own ? own : Content.SongOf("lobby", WebUi.Wanted ? GameOptions.Current.music : "")?.id ?? book.usual);
        /// <summary>Told when a room's song begins, and with null when the room is left: what plays music listens.</summary>
        public static Action<string> Sings;

        /// <summary>A small picture: e-(emblem), c-(career's picture), c-s_(the same smaller), g-(glove).</summary>
        public static Texture2D Sign(string name)
        {
            if (pictures.TryGetValue(name, out var known)) return known;
            if (signPlaces == null || !signPlaces.TryGetValue(name, out var at)) return pictures[name] = null;
            var bytes = new byte[at[1]];
            signs.Position = signsAt + at[0];
            for (int read = 0; read < bytes.Length;) read += signs.Read(bytes, read, bytes.Length - read) is > 0 and var got ? got : throw new EndOfStreamException("signs.pak");
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
            LocaleArt.Fill(picture, "mobile/signs/" + name, bytes);
            return pictures[name] = picture;
        }

        // ---- careers

        static readonly HashSet<int> distances = new() { 46, 50 };

        /// <summary>What a career asks for, with how far it is; roads are counted in tenths of a kilometre.</summary>
        public static string Condition(CareerInfo info, int value)
        {
            if (!info.showCondition) return info.desc;
            int shown = Math.Min(value, info.Target);
            return distances.Contains(info.careerType) ? $"{GameLanguage.Translate(info.desc)} ({shown / 10f:0.0}/{info.Target / 10f:0.0})" : $"{GameLanguage.Translate(info.desc)} ({shown}/{info.Target})";
        }

        /// <summary>The conditions one below the other: those of a career made of others are their names.</summary>
        public static (string text, bool done)[] Conditions(CareerInfo info, CareerState state, CareerList list) => info.multiIds.Length == 0
            ? new[] { (Condition(info, state.value), state.state != "playing") }
            : info.multiIds.Take(3).Select(id => (Careers.TryGetValue(id, out var part) ? part.title : id.ToString(), list.careers.Any(one => one.id == id && one.Done))).ToArray();

        /// <summary>The careers of a tab; `filter` is empty for all, else playing, complete or rewarded.</summary>
        public static (CareerInfo info, CareerState state)[] CareersOf(CareerList list, int sub, string filter) =>
            list.careers.Where(one => !one.locked && (filter == "" || one.state == filter) && Careers.TryGetValue(one.id, out var info) && info.subType == sub && !(info.hidden && one.state == "playing")).Select(one => (Careers[one.id], one)).ToArray();

        /// <summary>For the four kinds of careers how many are done and how many there are.</summary>
        public static (int done, int all)[] Totals(CareerList list)
        {
            var totals = new (int done, int all)[4];
            foreach (var one in list.careers)
                if (Careers.TryGetValue(one.id, out var info) && info.mainType is >= 1 and <= 4) totals[info.mainType - 1] = (totals[info.mainType - 1].done + (one.Done ? 1 : 0), totals[info.mainType - 1].all + 1);
            return totals;
        }

        /// <summary>What the player is told when a career is done.</summary>
        public static string Gained(CareerInfo info, CareerGain gain) => info.title + " 成就已完成"
            + (gain.emblem > 0 ? "，获得徽章：" + (Emblems.TryGetValue(gain.emblem, out var emblem) ? emblem.name : gain.emblem.ToString()) : "") + (gain.point > 0 ? "，成就积分 +" + gain.point : "");

        public static bool Waiting(CareerList list, int sub) => list.careers.Any(one => one.Ready && !one.locked && Careers.TryGetValue(one.id, out var info) && info.subType == sub);
        public static string Date(long at) => at == 0 ? "" : DateTimeOffset.FromUnixTimeMilliseconds(at).LocalDateTime.ToString("yyyy. MM. dd");

        /// <summary>The kinds and their tabs.</summary>
        public static readonly (string title, (int sub, string name)[] tabs)[] CareerTabs =
        {
            ("普通", new[] { (1, "普通"), (2, "社交"), (3, "收藏") }), ("多人游戏", new[] { (4, "行驶"), (5, "竞速"), (6, "道具"), (7, "模式") }),
            ("单人游戏", new[] { (8, "计时赛"), (9, "驾照考试"), (10, "挑战模式"), (11, "故事模式"), (16, "车手学院") }), ("车库", new[] { (12, "部件"), (14, "合成"), (15, "车辆升级") }),
        };
        public static readonly (string id, string name)[] Filters = { ("", "全部"), ("playing", "未完成"), ("complete", "可完成"), ("rewarded", "完成") };

        // ---- the dictionary

        public sealed class Shelf { public string name; public (string name, int category, int type)[] parts; }
        public static readonly Shelf[] Shelves =
        {
            new() { name = "车辆", parts = new[] { ("全部车辆", 3, 0), ("竞速车辆", 3, 2), ("道具车辆", 3, 1) } }, new() { name = "角色", parts = new[] { ("角色", 1, 0), ("宠物", 21, 0), ("飞行宠物", 52, 0) } },
            new() { name = "装备道具", parts = new[] { ("气球", 9, 0), ("头饰", 11, 0), ("护目镜", 8, 0) } }, new() { name = "装饰道具", parts = new[] { ("炫光", 26, 0), ("喷漆", 2, 0), ("印迹", 27, 0) } },
        };
    }

    /// <summary>What was collected of each part of the shelves (my-room-dictionary.ts).</summary>
    sealed class MyRoomDictionary
    {
        public sealed class Kept { public int category, id; public bool here; public string name; }
        /// <summary>The first is all grades.</summary>
        public const int Grades = 14;

        readonly DictionaryList list;
        public readonly Kept[][] all;
        public readonly float[] shares;

        public MyRoomDictionary(Server server, DictionaryList list, Func<ShopItem, string> nameOf)
        {
            this.list = list;
            all = MyRoomBook.Shelves.SelectMany(shelf => shelf.parts).Select(part =>
            {
                var row = list.categories.FirstOrDefault(one => one.category == part.category);
                if (row == null) return Array.Empty<Kept>();
                var collected = row.collected.ToHashSet();
                return row.items.Select(id => (id, item: server.Items.TryGetValue($"{part.category}:{id}", out var known) ? known : null)).Where(one => part.type == 0 || one.item?.kartType == part.type)
                    .Select(one => new Kept { category = part.category, id = one.id, here = collected.Contains(one.id), name = one.item != null ? nameOf(one.item) : ItemPicture.Name(part.category, one.id) ?? one.id.ToString() }).ToArray();
            }).ToArray();
            shares = all.Select(one => one.Length == 0 ? 0 : (float)one.Count(item => item.here) / one.Length).ToArray();
        }

        public Kept[] Of(int part, int grade, string words)
        {
            words = words.Trim().ToLowerInvariant();
            return all[part].Where(one => (grade == 0 || list.kartGrades.TryGetValue(one.id, out int its) && its == grade) && (words == "" || one.name.ToLowerInvariant().Contains(words))).ToArray();
        }

        public static string Grade(int one) => MyRoomBook.Word("engineGrade" + (one + Grades) % Grades);
    }

    /// <summary>What the pages of 小屋 ask of the server.</summary>
    public sealed partial class Server
    {
        /// <summary>The settings of the own room as the web client keeps them; read after LoadOwned.</summary>
        internal JObject MyRoom => profile?["myRoom"] as JObject ?? new JObject();
        internal JObject Looks => profile == null ? null : new JObject { ["equipment"] = profile["equipment"]?.DeepClone(), ["garage"] = profile["garage"]?.DeepClone(), ["initial"] = profile["initial"]?.DeepClone() };

        /// <summary>The karts that can be on show in the room: the starred ones first, in the order in which they were starred.</summary>
        internal List<(OwnedItem kart, bool starred)> RoomKarts()
        {
            var karts = Owned.Where(one => one.category == KartSlot).ToList();
            var starred = (profile?["favoriteItems"] as JArray ?? new JArray()).Select(entry => karts.FirstOrDefault(kart => Same(entry, kart))).Where(kart => kart != null).ToList();
            return starred.Select(kart => (kart, true)).Concat(karts.Where(kart => !starred.Contains(kart)).Select(kart => (kart, false))).ToList();
        }

        /// <summary>Changes settings of the room; everything else in the profile stays.</summary>
        internal async Awaitable KeepRoom(JObject changes)
        {
            ReadProfile(await Ask("/api/account/profile"));
            var changed = (JObject)profile.DeepClone();
            if (changed["myRoom"] is not JObject room) changed["myRoom"] = room = new JObject();
            room.Merge(changes, new JsonMergeSettings { MergeArrayHandling = MergeArrayHandling.Replace });
            string text = changed.ToString(Formatting.None);
            await Ask("/api/account/profile", text, "PUT");
            ReadProfile(text);
        }

        static string Visit(string nickname, string password) => new JObject { ["nickname"] = nickname, ["password"] = password ?? "" }.ToString(Formatting.None);

        /// <summary>One's own, or those of somebody else, who may have put a password before them.</summary>
        internal async Awaitable<CareerList> Careers(string nickname = null, string password = null) => Parsed<CareerList>(nickname == null ? await Ask("/api/careers") : await Ask("/api/myroom/careers", Visit(nickname, password)));
        internal async Awaitable<EmblemList> Emblems(string nickname = null, string password = null) => Parsed<EmblemList>(nickname == null ? await Ask("/api/emblems") : await Ask("/api/myroom/emblems", Visit(nickname, password)));
        internal async Awaitable<DictionaryList> Dictionary(string nickname = null, string password = null) => Parsed<DictionaryList>(nickname == null ? await Ask("/api/dictionary") : await Ask("/api/myroom/dictionary", Visit(nickname, password)));
        /// <summary>Who one is in love with, who is here and what letter waits; with a body it changes that.</summary>
        internal async Awaitable<JObject> Couple(JObject action = null) => JObject.Parse(await Ask("/api/myroom/couple", action?.ToString(Formatting.None)));
        internal async Awaitable<CareerGain> CompleteCareer(int id) => Parsed<CareerGain>(await Ask("/api/careers/complete", $"{{\"careerId\":{id}}}"));
        internal async Awaitable<EmblemList> ChooseEmblems(int first, int second) => Parsed<EmblemList>(await Ask("/api/emblems/main", $"{{\"main\":[{first},{second}]}}"));
        internal async Awaitable<DictionaryGain> ClaimDictionary()
        {
            var gain = Parsed<DictionaryGain>(await Ask("/api/dictionary/reward", "{}"));
            if (Me != null && gain.wallet != null) Me.wallet = gain.wallet;
            return gain;
        }
    }
}
