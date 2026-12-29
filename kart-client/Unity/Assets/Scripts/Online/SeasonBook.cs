using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by Newtonsoft
    /// <summary>A span of the season's calendar, in milliseconds since 1970; 0 for no end.</summary>
    class SeasonSpan
    {
        public long from, until;
        public bool Open(long now) => from <= now && (until <= 0 || now < until);
        /// <summary>"12-24 06:00 至 01-07 05:59", in Beijing's time.</summary>
        public string Dates => string.Join(GameLanguage.Translate(" 至 "), new[] { from > 0 ? SeasonBook.Beijing(from)[5..] : "", until > 0 ? SeasonBook.Beijing(until - 1)[5..] : GameLanguage.Translate("长期") }.Where(part => part != ""));
    }
    sealed class SeasonGoods { public int category, itemId, count, days; public string name; }
    sealed class SeasonReward { public int stockId; public string name; public SeasonGoods[] items; }
    sealed class SeasonStage { public int level; public long points; public int[] stocks, upgrade; }
    sealed class SeasonTrack
    {
        public string kind;
        public int item;
        public long price;
        public SeasonStage[] stages;
        public int Level(long points) => stages.Count(stage => stage.points <= points);
    }
    sealed class PassTask { public int id, points, goal; public string desc; }
    /// <summary>A wish of 回归任务, or what else the events count.</summary>
    sealed class SeasonTask : SeasonSpan { public int id, kind, pre, target, shortcut, game, difficulty, emblem, goal; public string group, desc, name, rule, reset; public bool retry; public int[] stocks; }
    /// <summary>What 繁荣兑换所 and 合成 give for other things.</summary>
    sealed class SeasonOffer : SeasonSpan { public string id, group, label, reset; public int limit, order; public SeasonGoods[] costs; public int[] stocks; }
    /// <summary>An event of some hours of each day; `start` and `end` are minutes of the day.</summary>
    sealed class SeasonHours : SeasonSpan { public int id, minutes, start, end, winners; public string title; public int[] stocks, all; }
    sealed class SeasonPass : SeasonSpan { public int id; public string name; public SeasonTrack[] tracks; public PassTask[][] days; }
    sealed class SeasonReturn : SeasonSpan { public int id, days, offline; public SeasonGoods cost; public SeasonStage[] stages; }
    sealed class PromiseChoice { public int days; public SeasonStage[] stages; }
    sealed class SeasonPromise : SeasonSpan { public string target; public PromiseChoice[] choices; }
    sealed class SeasonAttend : SeasonSpan { public int id; public long[] goals; public SeasonStage[] stages; }
    sealed class SeasonPixel : SeasonSpan { public SeasonGoods cost; public SeasonStage[] stages; }
    sealed class SeasonCatalog
    {
        public SeasonOffer[] offers;
        public Dictionary<int, SeasonReward> rewards;
        public SeasonTask[] tasks;
        public SeasonPass pass;
        public SeasonReturn back;
        public SeasonPromise[] promises;
        public SeasonAttend attend;
        public SeasonHours[] online;
        public SeasonHours jackpot;
        public SeasonPixel pixel;
        /// <summary>挑战赛, which belongs to another page.</summary>
        public JObject campaign;
    }
    sealed class WishCard { public int id, progress, stock; public bool complete; }
    sealed class Wishes { public long day; public int changed, total; public WishCard[] cards; }
    sealed class PixelRound { public string key; public long start, end; public uint seed; public int level; }
    struct PixelMove { public int at, column; }
    sealed class SeasonState
    {
        public Dictionary<string, long> progress = new();
        public Dictionary<string, bool> claimed = new();
        public long passPoints, specialPoints, lastVisit, returnAt, promiseAt;
        public bool premium, special;
        public int attendance, returnDays, promiseDays, promiseCount, battlePoints;
        public string promiseTarget;
        public Dictionary<int, long> online = new();
        public Dictionary<int, int> onlineClaims = new();
        public Wishes wishes = new();
        public PixelRound pixel;
        public bool Has(string key) => claimed != null && claimed.TryGetValue(key, out bool on) && on;
        public long Of(string key) => progress != null && progress.TryGetValue(key, out long value) ? value : 0;
    }
    sealed class SeasonAccount
    {
        public long now, day, week, createdAt;
        public Dictionary<string, int> usage = new();
        public Dictionary<string, long> holdings = new();
        /// <summary>The place that 天降财神 gave today: 0 while it is not drawn, below 0 for who has not taken part.</summary>
        public int jackpot;
        public SeasonState state;
    }
    sealed class SeasonView { public SeasonCatalog catalog; public SeasonAccount account; }
    /// <summary>What the server answers to an action.</summary>
    sealed class SeasonReceipt { public int[] stocks; public string message; public PixelRound round; public int score; public JObject battle; }

    sealed class QuestReward { public string name, currency; public int category, itemId, count, days, emblem, passPoints; }
    sealed class Quest
    {
        public int id, kind, target, rank, pre, value;
        public string group, reset, title, desc, mission;
        /// <summary>Where it counts: channels of the rooms, or "timeAttack"; none for a task of the game's own.</summary>
        public string[] channels = Array.Empty<string>();
        public QuestReward[] rewards = Array.Empty<QuestReward>();
        public long completedAt, periodStart, periodEnd;
        public bool locked;
        public int Percent => completedAt > 0 ? 100 : Math.Min(100, value * 100 / Math.Max(1, target));
    }
    sealed class QuestList { public Quest[] quests; public bool hasClub; public int passPoints; }
#pragma warning restore 0649

    /// <summary>What both interfaces know of the season (client/src/season/api.ts, shortcuts.ts, trade.ts and menus/quest-screen.ts).</summary>
    static class SeasonBook
    {
        public const long Day = 86400000;

        /// <summary>"2026-12-25 14:00" in Beijing's time.</summary>
        public static string Beijing(long time) => DateTimeOffset.FromUnixTimeMilliseconds(time + 28800000).ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);

        public static string Refusal(ServerException refused) => refused.Code switch
        {
            "SEASON_CLOSED" => "活动时间已过或还未开始", "SEASON_CLAIMED" => "奖励已经领取", "GARAGE_CHANGED" => "车辆或部件状态已变化，请重新选择", "QUANTITY_LIMIT" => "超过部件碎片携带数量上限",
            "SEASON_LOCKED" => "尚未满足条件", "SEASON_LIMIT" => "已达到本期上限", "SEASON_OWNED" => "已永久拥有该道具", "ITEM_NOT_ENOUGH" => "材料不足，请检查奖励箱", "INSUFFICIENT_FUNDS" => "电池余额不足",
            "PRICE_CHANGED" => "价格已变化，请刷新后重试", "LOGIN_REQUIRED" => "请先登录账号", "INVALID_CAMPAIGN_RESULT" => "挑战赛已失效或成绩不符合本局条件，请重新开始", "INVALID_SEASON_ACTION" => "操作无效，请刷新后重试",
            "REQUEST_ID_CONFLICT" => "请求冲突，请刷新重试", "INVALID_RESPONSE" => "无法连接活动服务，请重试", "NETWORK_ERROR" => "活动服务暂不可用 · DATA_SERVICE_UNAVAILABLE", _ => "活动服务暂不可用 · " + refused.Code,
        };

        // Keep the original names in inventory data. Format each reward before
        // joining the list so quantities and durations remain attached to it.
        public static string ItemLabel(string name, int days, int count)
        {
            string label = GameLanguage.Translate(name);
            if (days > 0) label = GameLanguage.Translate($"{label}（{days}天）");
            return count > 1 ? $"{label} ×{count}" : label;
        }

        public static string Told(this IEnumerable<SeasonGoods> items) => string.Join(GameLanguage.Translate("、"), items.Select(one => ItemLabel(one.name, one.days, one.count)));

        /// <summary>What a colour is written with in the original's sentences.</summary>
        public static string Plain(string text) => System.Text.RegularExpressions.Regex.Replace(text, @"\[/?color[^\]]*\]", "");

        static readonly System.Text.RegularExpressions.Regex slot = new("%[sd]");
        /// <summary>One of the original's sentences with its numbers and names put in.</summary>
        public static string Filled(string text, params object[] values) { int at = 0; return slot.Replace(GameLanguage.Translate(text), _ => at < values.Length ? values[at++].ToString() : ""); }

        public static string Clock(int minutes) => $"{minutes / 60:00}:{minutes % 60:00}";

        /// <summary>Where a wish of 回归任务 is fulfilled; a place and what is meant there, null if nowhere.</summary>
        public static (string page, string at)? Way(SeasonTask wish)
        {
            switch (wish.shortcut)
            {
                case 2: return wish.game switch { 16 => ("competitive", null), 15 => ("ranked", null), 17 => ("practice", null), _ => null };
                case 3: return ("story", wish.kind == 16 && wish.target > 0 ? wish.target.ToString() : null);
                case 4: return ("license", wish.target > 0 ? wish.target.ToString() : null);
                case 5: return (wish.kind == 18 ? "house" : "friends", null);
                case 6: return ("garage", "parts");
                case 7: return ("garage", "level");
                case 8: return ("garage", wish.kind == 27 ? "disassembleParts" : "disassemble");
                case 9: return ("club", null);
                case 10: return ("multiplayer", wish.game == 4 ? "itemTeam" : "itemIndi");
                case 11: return ("multiplayer", wish.game switch { 7 or 8 => "speedInfinit", 3 => "speedTeam", _ => "speedIndi" });
                case 12: return wish.game switch { 13 => ("battle", null), 14 => ("multiplayer", "flagTeam"), _ => null };
                default: return null;
            }
        }

        /// <summary>"目前 2回 / 目标 3回" with the original's colours; `words` are the window's own sentences.</summary>
        public static string Progress(Quest quest, Func<string, string> words)
        {
            int value = quest.completedAt > 0 ? quest.target : quest.value;
            if (quest.kind != 3) return Filled(words("missionTextDefault") ?? "[color:255 36 129 255]目前 %d回[/color] / 目标 %d回", value, quest.target);
            string far = words("missionTextDistance") ?? "[color:255 36 129 255]目前 %.1fkm[/color] / 目标 %.1fkm";
            foreach (int metres in new[] { value, quest.target })
            {
                int at = far.IndexOf("%.1f", StringComparison.Ordinal);
                if (at >= 0) far = far[..at] + (metres / 10.0).ToString("0.0", CultureInfo.InvariantCulture) + far[(at + 4)..];
            }
            return far;
        }

        /// <summary>"2026-10-11 6:00 ~ 2026-10-12 5:59".</summary>
        public static string Period(Quest quest)
        {
            static string Part(long time) => DateTimeOffset.FromUnixTimeMilliseconds(time + 28800000).ToString("yyyy-M-d H:mm", CultureInfo.InvariantCulture);
            return quest.periodEnd <= 0 ? "无期限" : $"{Part(quest.periodStart)} ~ {Part(quest.periodEnd - 60000)}";
        }

        public static string Told(QuestReward reward) => reward.currency is { Length: > 0 } || reward.emblem > 0 || reward.passPoints > 0 || reward.count <= 1 ? GameLanguage.Translate(reward.name) : ItemLabel(reward.name, 0, reward.count);

        const string SeenKey = ".questSeen.";
        /// <summary>The tasks that were not listed before; from now on they are known. At the first time none is told to be new.</summary>
        public static HashSet<int> Fresh(Quest[] quests, string account)
        {
            string key = Server.Place + SeenKey + account, kept = PlayerPrefs.GetString(key, null);
            var seen = string.IsNullOrEmpty(kept) ? null : kept.Split(',').Select(id => int.TryParse(id, out int number) ? number : 0).ToHashSet();
            var unseen = quests.Select(one => one.id).Where(id => seen?.Contains(id) != true).ToArray();
            if (seen == null || unseen.Length > 0) PlayerPrefs.SetString(key, string.Join(",", (seen ?? new()).Concat(unseen)));
            return seen == null ? new() : unseen.ToHashSet();
        }
    }

    public sealed partial class Server
    {
        internal async Awaitable<SeasonView> SeasonView()
        {
            string text = await Ask("/api/season");
            try
            {
                var view = JsonConvert.DeserializeObject<SeasonView>(text, lenient);
                if (view?.account?.state != null && view.catalog?.tasks != null && view.catalog.offers != null && view.catalog.pass?.tracks?.Length > 0) return view;
            }
            catch (JsonException) { }
            throw new ServerException("INVALID_RESPONSE", true);
        }

        /// <summary>Lists that the server leaves out as null stay empty ones.</summary>
        static readonly JsonSerializerSettings lenient = new() { NullValueHandling = NullValueHandling.Ignore };

        internal async Awaitable<SeasonReceipt> SeasonAct(JObject action)
        {
            string text = await Ask("/api/season/action", action.ToString(Formatting.None));
            try { if (JsonConvert.DeserializeObject<SeasonReceipt>(text, lenient) is { message: not null } receipt) return receipt; }
            catch (JsonException) { }
            throw new ServerException("INVALID_RESPONSE", true);
        }

        internal async Awaitable<QuestList> Quests()
        {
            string text = await Ask("/api/quests");
            try { if (JsonConvert.DeserializeObject<QuestList>(text, lenient) is { quests: not null } list) return list; }
            catch (JsonException) { }
            throw new ServerException("INVALID_RESPONSE", true);
        }
    }

    /// <summary>
    /// The season as one window has it (client/src/season/screen.ts): what the server says, the server's clock, and one action at a time. An
    /// action whose outcome is not known is asked again under the same number.
    /// </summary>
    sealed class SeasonDesk
    {
        readonly Server server;
        readonly Dictionary<string, string> unsettled = new();
        double loaded, beaten = double.NegativeInfinity;
        int reads;
        public SeasonView View { get; private set; }
        public bool Busy { get; private set; }
        /// <summary>The window is gone: what still comes is not told.</summary>
        public bool closed;
        /// <summary>Something of the season is new; the player's money is.</summary>
        public Action changed, paid;
        public Action<string> tell;
        public Func<string, Awaitable<bool>> ask;
        public Action ended;

        public SeasonDesk(Server server) => this.server = server;

        public SeasonState State => View.account.state;
        public SeasonCatalog Book => View.catalog;
        public long Now => View.account.now + (long)((Time.realtimeSinceStartupAsDouble - loaded) * 1000);
        public long Held(SeasonGoods goods) => Held(goods.category, goods.itemId);
        public long Held(int category, int itemId) => View.account.holdings.TryGetValue($"{category}:{itemId}", out long count) ? count : 0;
        public IEnumerable<SeasonGoods> Goods(IEnumerable<int> stocks) => (stocks ?? Array.Empty<int>()).SelectMany(id => Book.rewards.TryGetValue(id, out var reward) ? reward.items : Array.Empty<SeasonGoods>());
        public SeasonReward Reward(int stock) => Book.rewards.TryGetValue(stock, out var reward) ? reward : null;

        public async Awaitable Refresh()
        {
            int serial = ++reads;
            var next = await server.SeasonView();
            if (closed || serial != reads) return;
            (View, loaded) = (next, Time.realtimeSinceStartupAsDouble);
            changed?.Invoke();
        }

        /// <summary>Tells the server that the player is here and asks how things stand.</summary>
        public async Awaitable Pulse()
        {
            beaten = Time.realtimeSinceStartupAsDouble;
            try { await server.Beat(); } catch (ServerException refused) when (!refused.EndsLogin) { }
            if (!closed) await Refresh();
        }

        /// <summary>Half a minute has gone since the last time.</summary>
        public bool Due => Time.realtimeSinceStartupAsDouble - beaten > 30;

        /// <summary>What the server is asked to do; `key` and `index` say with what, `more` holds what only some actions have.</summary>
        public static JObject Action(string action, string key = null, int index = 0, JObject more = null)
        {
            var made = new JObject { ["action"] = action };
            if (key != null) made["key"] = key;
            if (index != 0) made["index"] = index;
            if (more != null) made.Merge(more);
            return made;
        }

        public async Awaitable<SeasonReceipt> Do(JObject action, string question = null, bool silent = false)
        {
            if (closed || Busy) return null;
            Busy = true;
            changed?.Invoke();
            try
            {
                if (question != null && !await ask(question) || closed) return null;
                string command = action.ToString(Formatting.None);
                if (!unsettled.TryGetValue(command, out string number)) unsettled[command] = number = Guid.NewGuid().ToString();
                SeasonReceipt receipt;
                try { receipt = await server.SeasonAct(new JObject(action) { ["requestId"] = number }); }
                catch (ServerException refused) when (!refused.Retry || refused.Code is "TOO_MANY_ATTEMPTS") { unsettled.Remove(command); throw; }
                unsettled.Remove(command);
                if (closed) return null;
                Wallet();
                if (!silent) tell(receipt.message + (receipt.stocks?.Length > 0 ? "，奖励已发往奖励箱" : ""));
                try { await Refresh(); }
                catch (ServerException refused) when (!refused.EndsLogin) { tell("操作已完成，重新打开窗口可查看最新数据。"); }
                return receipt;
            }
            catch (ServerException refused)
            {
                if (refused.EndsLogin) ended(); else if (!closed) tell(SeasonBook.Refusal(refused));
                return null;
            }
            finally
            {
                Busy = false;
                if (!closed) changed?.Invoke();
            }
        }

        async void Wallet() { try { await server.Refresh(); } catch (ServerException) { return; } if (!closed) paid?.Invoke(); }

        // ---- 繁荣兑换所 and 合成 (offerState of trade.ts)

        /// <summary>What an offer gives, how often it was taken, and why it cannot be taken now ("" if it can).</summary>
        public (string name, SeasonGoods[] items, string reason, string limit) About(SeasonOffer offer)
        {
            var items = Goods(offer.stocks).ToArray();
            View.account.usage.TryGetValue(offer.id, out int taken);
            string reason = offer.limit > 0 && taken >= offer.limit ? "已达兑换上限" : !offer.Open(Now) ? offer.Dates : offer.costs.Any(cost => Held(cost) < cost.count) ? "材料不足" : "";
            return (items.Told(), items, reason, offer.limit > 0 ? $"{(offer.reset == "daily" ? "每日" : offer.reset == "weekly" ? "每周" : "本期")} {taken}/{offer.limit}" : "");
        }
    }
}
