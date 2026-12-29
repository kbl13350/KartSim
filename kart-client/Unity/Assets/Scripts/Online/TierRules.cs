using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace KartClient
{
#pragma warning disable 0649  // filled in from room-games.json and the service's answers
    sealed class TierSpan { public long from, until; }
    sealed class TierSeason
    {
        public int id, dailyHour;
        public string mode;
        public long from, until;
        public TierSpan period, reward;
    }
    sealed class TierScore { public int mp, peak, games, finishes, wins, streak, delta, rank; public bool claimed; }
    sealed class TierRider { public string name, club; public int mp, peak, wins, kart, mark, frame; public bool me; }
    sealed class TierBoard { public long now; public int id, total; public bool open, eligible; public TierScore score; public TierRider[] rows; }
    sealed class TierGoods { public int category, itemId, count, days; public string name; }
    sealed class TierReward { public TierGoods[] items; }
    sealed class TierLevel { public int grade, stock, reach; }
    sealed class TierPlace { public int rank, stock; }
    sealed class TierTable { public TierLevel[] levels; public TierPlace[] ranks; }
    sealed class TierPrizes { public Dictionary<int, TierReward> rewards; public Dictionary<int, TierTable> prizes; }
    sealed class TierView
    {
        public TierBoard board;
        public TierPrizes prizes;
        [JsonIgnore] public TierTable Table => prizes.prizes[board.id];
        public TierGoods[] Goods(int? stock) => stock is { } id && prizes.rewards.TryGetValue(id, out var reward) ? reward.items : Array.Empty<TierGoods>();
        public string Percent => board.total > 0 ? (board.score.rank * 100.0 / board.total).ToString("0.00") : "-";
    }
#pragma warning restore 0649

    /// <summary>The seasons and grades of the 等级赛 (multiplayer/tier-rules.ts); room-games.json has the numbers.</summary>
    static class TierRules
    {
        const long Hour = 3600000, Day = 24 * Hour;
        static readonly string[] names = { "钻石", "铂金", "黄金", "白银", "黄铜" };
        public static readonly string[] Classes = { "黄铜", "白银", "黄金", "铂金", "钻石", "王者" };
        static JObject Data => (JObject)RoomGames.Data["tier"];
        static TierSeason[] seasons;
        public static TierSeason[] Seasons => seasons ??= Data["seasons"].ToObject<TierSeason[]>();
        public static int PlacementRaces => (int)Data["formula"]["PT"]["count"];

        public static TierSeason Of(int id) => Seasons.First(season => season.id == id);
        public static TierSeason Season(string mode, long at)
        {
            var own = Seasons.Where(season => season.mode == mode).ToArray();
            return own.FirstOrDefault(season => season.period.from <= at && at < season.period.until) ?? own.FirstOrDefault(season => season.from > at) ?? own[^1];
        }

        /// <summary>When the matching or the rewards open or close next, in China's time.</summary>
        public static long? NextChange(TierSeason season, long now)
        {
            long midnight = (now + 8 * Hour) / Day * Day - 8 * Hour;
            var changes = new List<long> { season.from, season.until, season.reward.from, season.reward.until, season.period.until };
            if (now >= season.from && now < season.until) { changes.Add(midnight + season.dailyHour * Hour); changes.Add(midnight + Day); }
            return changes.Where(time => time > now).Cast<long?>().Min();
        }

        public static string Label(int grade) => grade == 1 ? "王者" : grade is < 2 or > 26 ? "定级中" : $"{names[(grade - 2) / 5]} {(grade - 2) % 5 + 1}";
        public static int Grade(int mp) => 26 - (Data["grades"].LastOrDefault(one => mp >= (int)one["minMP"]) is { } found ? (int)found["rank"] : 0);
        /// <summary>0 is 黄铜, 5 王者.</summary>
        public static int Class(int grade) => 5 - (int)Math.Ceiling((grade - 1) / 5.0);
        public static string Step(int grade) => grade == 1 ? "" : ((grade - 2) % 5 + 1).ToString();
        /// <summary>The tracks drawn for each class, the lowest first.</summary>
        public static string[] Tracks(string mode, int level) { var levels = (JArray)Data["games"][mode]["levels"]; return levels[Math.Min(level, levels.Count - 1)].Values<string>().ToArray(); }
        public static int TrackLevel(int mp) => Data["classes"].Values<int>().ToList().FindIndex(least => mp >= least) is var at && at < 0 ? 0 : 5 - at;

        /// <summary>No grade before all races for the placement are driven.</summary>
        public static (int grade, string title, string value) Placement(TierScore me)
        {
            if (me.peak > 0) { int grade = Grade(me.mp); return (grade, Label(grade), $"{me.mp} MP"); }
            return (0, me.games > 0 ? "定级中" : "尚未定级", $"{Math.Min(me.games, PlacementRaces)} / {PlacementRaces}");
        }

        public static string China(long time) => DateTimeOffset.FromUnixTimeMilliseconds(time + 8 * Hour).UtcDateTime.ToString("yyyy-MM-dd HH:mm");
        public static string Period(TierSeason season) => $"{China(season.from)} ~ {China(season.until - 1)}";
        public static string Words(IEnumerable<TierGoods> goods) => string.Join(GameLanguage.Translate("、"), goods.Select(one => SeasonBook.ItemLabel(one.name, one.days, one.count)));

        // An explicit title keeps the nickname in a literal template slot.
        public static string RiderKart(string rider, string kart) => GameLanguage.Index == 0
            ? $"{rider} · {kart}" : $"车手 {rider} · 赛车 {GameLanguage.Translate(kart)}";

        /// <summary>The three rewards of the page: what is won now, what the next grade gives, what reaching it gives.</summary>
        public static (string label, TierLevel level, int? stock)[] Prizes(TierView view)
        {
            var levels = view.Table.levels;
            int grade = view.board.score.peak > 0 ? Grade(view.board.score.peak) : 0;
            var next = levels[grade > 0 ? Math.Max(0, grade - 2) : levels.Length - 1];
            var current = grade > 0 ? levels[grade - 1] : null;
            return new[] { ("当前等级奖励", current, current?.stock), ("下一级奖励", next, (int?)next.stock), ("达成奖励", next, (int?)next.reach) };
        }

        /// <summary>What a finished season has brought.</summary>
        public static TierGoods[] Won(TierView view)
        {
            var bonus = view.Table.ranks.FirstOrDefault(place => place.rank >= view.board.score.rank);
            return view.Goods(view.Table.levels[Grade(view.board.score.peak) - 1].stock).Concat(view.Goods(bonus?.stock)).ToArray();
        }

        /// <summary>The words of a refusal (season/api.ts seasonError).</summary>
        public static string Tell(string code) => code switch
        {
            "SEASON_CLOSED" => "活动时间已过或还未开始", "SEASON_CLAIMED" => "奖励已经领取", "SEASON_LOCKED" => "尚未满足条件", "SEASON_LIMIT" => "已达到本期上限", "LOGIN_REQUIRED" => "请先登录账号",
            "NETWORK_ERROR" => "无法连接活动服务，请重试", _ => "活动服务暂不可用 · " + code,
        };
    }
}
