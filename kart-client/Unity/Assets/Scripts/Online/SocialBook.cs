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
#pragma warning disable 0649  // filled in from social.json (tools/webui_social.py) and by the server
    public sealed class BoxEntry { public long id, createdAt, expiresAt; public string source, message, name, currency; public int category, itemId, count = 1, days; }
    public sealed class BoxList { public BoxEntry[] entries = Array.Empty<BoxEntry>(); public int days; }
    public sealed class RiderClub { public int id, mark, frame, level, grade; public string name; }
    public sealed class RiderStats { public int races, wins, podiums; public long points; }
    public sealed class RiderProgress { public int level = 1, license; public string glove = ""; public long proUntil; }
    public sealed class RiderCard { public string nickname, presence = "offline"; public long createdAt; public RiderProgress progress = new(); public RiderStats stats = new(); public int[] mainEmblems = Array.Empty<int>(); public bool self; public RiderClub club; }
#pragma warning restore 0649

    /// <summary>What comes with the app about friends, chats and clubs: the original's sentences, the signs of the clubs and the small faces.</summary>
    static class SocialBook
    {
        public sealed class Face { public string text; public int x, y; }
        sealed class Book { public Dictionary<string, string> words; public Face[] faces; public int[] cell, sheet; public string order = ""; }

        static Book book;
        static FileStream signs;
        static long signsAt;
        static Dictionary<string, int[]> places;
        static readonly Dictionary<char, int> order = new();
        static readonly Dictionary<string, Texture2D> pictures = new();

        public static async Awaitable Open()
        {
            if (book != null) return;
            var file = new FileStream(await GamePack.LocalFile("clubs.pak"), FileMode.Open, FileAccess.Read, FileShare.Read);
            using var reader = new BinaryReader(file, Encoding.UTF8, true);
            places = JsonConvert.DeserializeObject<Dictionary<string, int[]>>(Encoding.UTF8.GetString(reader.ReadBytes(reader.ReadInt32())));
            (signsAt, signs) = (file.Position, file);
            book = JsonConvert.DeserializeObject<Book>(Encoding.UTF8.GetString(await GamePack.Read("social.json")));
            for (int i = 0; i < book.order.Length; i++) order[book.order[i]] = i;
        }

        public static string Word(string key) => book.words.TryGetValue(key, out string text) ? GameLanguage.Translate(text) : key;
        public static Face[] Faces => book.faces;
        /// <summary>The size of one face, and that of the picture "faces" with all of them.</summary>
        public static int[] Cell => book.cell;
        public static int[] Sheet => book.sheet;

        /// <summary>mark-(id), frame-(id), both also with _s, and faces.</summary>
        public static Texture2D Sign(string name)
        {
            if (pictures.TryGetValue(name, out var known)) return known;
            if (places == null || !places.TryGetValue(name, out var at)) return pictures[name] = null;
            var bytes = new byte[at[1]];
            signs.Position = signsAt + at[0];
            for (int read = 0; read < bytes.Length;) read += signs.Read(bytes, read, bytes.Length - read) is > 0 and var got ? got : throw new EndOfStreamException("clubs.pak");
            var picture = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp, name = name };
            picture.LoadImage(bytes, true);
            return pictures[name] = picture;
        }

        /// <summary>Names as the web client sorts them (zh-Hans-CN): signs, digits, Chinese by its sound, then the letters, small ones first.</summary>
        public static readonly IComparer<string> Names = Comparer<string>.Create((one, other) =>
        {
            for (int i = 0; i < Math.Min(one.Length, other.Length); i++) if (Place(one[i]).CompareTo(Place(other[i])) is not 0 and var way) return way;
            return one.Length != other.Length ? one.Length - other.Length : string.CompareOrdinal(other, one);
        });
        static int Place(char letter) => order.TryGetValue(letter, out int place) ? place : char.IsLetter(letter) ? 0x10000 + char.ToLowerInvariant(letter) : -1;

        /// <summary>A line of a talk in pieces: words, or a face ("/微笑/").</summary>
        public static IEnumerable<(string text, Face face)> Pieces(string text)
        {
            var words = new StringBuilder();
            for (int i = 0; i < text.Length;)
            {
                int end = text[i] == '/' ? text.IndexOf('/', i + 1) : -1;
                var face = end > i ? book.faces.FirstOrDefault(one => one.text == text[i..(end + 1)]) : null;
                if (face == null) { words.Append(text[i++]); continue; }
                if (words.Length > 0) { yield return (words.ToString(), null); words.Clear(); }
                yield return (face.text, face);
                i = end + 1;
            }
            if (words.Length > 0) yield return (words.ToString(), null);
        }

        // ---- 奖励箱 (reward-box-screen.ts)

        const long Hour = 3_600_000, Day = 24 * Hour;
        static string Money(string currency, string other) => currency switch { "lucci" => "金币", "koin" => "酷币", "coupon" => "点券", _ => other };
        static string Grouped(long number) => number.ToString("#,0", System.Globalization.CultureInfo.InvariantCulture);
        public static string Title(BoxEntry one, bool display = true)
        {
            string name = display ? GameLanguage.Translate(one.name) : one.name;
            if (string.IsNullOrEmpty(one.currency)) return one.count > 1 ? $"{name} ×{one.count}" : name;
            return one.name.Any(char.IsDigit) ? name : Grouped(one.count) + (display && GameLanguage.Index != 0 ? " " : "") + name;
        }
        public static string Left(BoxEntry one, long now) => Math.Max(0, one.expiresAt - now) is var left && left >= Day ? left / Day + "天" : Math.Max(1, (left + Hour - 1) / Hour) + "小时";
        public static string Kept(BoxEntry one) => !string.IsNullOrEmpty(one.currency) ? "" : one.days > 0 ? $"{one.days} 天" : "永久";
        public static string About(BoxEntry one) => string.IsNullOrEmpty(one.currency) ? $"数量：{one.count}个|使用期限：{(one.days > 0 ? one.days + "天" : "永久")}" : $"{Grouped(one.count)} {GameLanguage.Translate(Money(one.currency, one.name))}|领取后直接存入账户。";
        /// <summary>When it came, by the clock of Beijing.</summary>
        public static string Came(BoxEntry one) => DateTimeOffset.FromUnixTimeMilliseconds(one.createdAt).ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-M-d H:mm");

        public static string Claimed(BoxEntry[] got)
        {
            string list = string.Join(GameLanguage.Translate("、"), got.Select(item => Title(item)));
            if (list.Length > 22) list = GameLanguage.Translate($"{Title(got[0])[..Math.Min(16, Title(got[0]).Length)]}等{got.Length}个道具");
            return $"已成功领取：{list}。|（领取的道具可以在我的道具中确认。）";
        }

        // ---- 车手信息 (rider-card.ts)

        static readonly string[] licences = { "新手", "初级", "L3", "L2", "L1", "PRO" };
        public static string Licence(int level) => licences.ElementAtOrDefault(level - 1) ?? "";
        public static string Date(long at) => DateTimeOffset.FromUnixTimeMilliseconds(at).ToOffset(TimeSpan.FromHours(8)).ToString("yyyy年M月d日");

        public static (string label, string value)[] Record(RiderCard card) => new[]
        {
            ("目前状态", card.presence switch { "online" => "游戏大厅", "ingame" or "inGame" => "房间", _ => "不在线" }), ("驾照", Licence(card.progress.license) is { Length: > 0 } licence ? licence + "驾照" : "暂无"), ("俱乐部", card.club?.name ?? "未加入"),
            ("注册时间", card.createdAt > 0 ? Date(card.createdAt) : "-"), ("比赛场次", Grouped(card.stats.races) + "场"),
            ("胜利", $"{Grouped(card.stats.wins)}场（胜率 {(card.stats.races > 0 ? (card.stats.wins * 100.0 / card.stats.races).ToString("0.0") + "%" : "-")}）"), ("前三名", Grouped(card.stats.podiums) + "场"), ("积分", Grouped(card.stats.points)),
        };

        public static string LicenceNotice(RiderCard card) => Licence(card.progress.license) is { Length: > 0 } name
            ? $"{card.nickname} 的驾照：{GameLanguage.Translate(name)}驾照{(card.progress.proUntil > DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() ? $"|PRO驾照有效期至 {GameLanguage.Translate(Date(card.progress.proUntil))}" : "")}" : Word("licenseWarning1");

        public static string Refusal(ServerException refused) => refused.Code switch
        {
            "LOGIN_REQUIRED" => "请先登录。", "REWARD_BOX_EMPTY" => "没有可以领取的道具。", "INVALID_CLAIM" => "领取道具失败。", "UNKNOWN_RIDER" => "找不到该车手。", "INVALID_NICKNAME" => "请输入车手名称。",
            "RATE_LIMITED" => "操作过于频繁，请稍后再试。", "DATA_SERVICE_UNAVAILABLE" or "NETWORK_ERROR" => "服务暂时不可用，请稍后再试。", _ => $"操作失败（{refused.Code}），请稍后再试。",
        };
    }

    public sealed partial class Server
    {
        internal async Awaitable<BoxList> RewardBox() => Parsed<BoxList>(await Ask("/api/reward-box"));
        /// <summary>What was taken, and what is left.</summary>
        internal async Awaitable<(BoxEntry[] got, BoxEntry[] left)> ClaimRewards(IEnumerable<long> ids)
        {
            var answer = JObject.Parse(await Ask("/api/reward-box/claim", new JObject { ["ids"] = new JArray(ids) }.ToString(Formatting.None)));
            if (Me != null && answer["account"]?["wallet"] is JObject wallet) Me.wallet = wallet.ToObject<Wallet>();
            return (answer["claim"]?["claimed"]?.ToObject<BoxEntry[]>() ?? Array.Empty<BoxEntry>(), answer["entries"]?.ToObject<BoxEntry[]>() ?? Array.Empty<BoxEntry>());
        }
        internal async Awaitable<RiderCard> Rider(string nickname) => Parsed<RiderCard>(await Ask("/api/riders/" + Uri.EscapeDataString(nickname)));
    }
}
