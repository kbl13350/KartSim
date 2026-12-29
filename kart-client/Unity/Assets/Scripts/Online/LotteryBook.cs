using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by Json.NET
    sealed class LotteryItem
    {
        public int category, itemId, count = 1, days;
        public string name, currency;
        /// <summary>Something out of a pack that was left out because it is owned for good.</summary>
        public bool owned;
        public string Key => $"{category}:{itemId}";
    }
    sealed class LotteryActivity { public bool open, enabled; public long? start, end; }
    sealed class LotteryPack { public int stockId, minExp; public string name, currency; public long price; public LotteryItem[] items = { }; }
    sealed class LotteryDaily { public bool available, claimed; public LotteryItem[] items = { }; }
    /// <summary>What is used up, and how much of it there is.</summary>
    sealed class LotteryStuff { public int category, itemId, owned; public string name; public string Key => $"{category}:{itemId}"; }

    sealed class HuntSlot
    {
        public int slot, stockId, chance;
        public string rarity = "normal";
        public LotteryItem[] items = { };
        /// <summary>For certain at the latest after that many draws, how many were counted and how many are left.</summary>
        public int acquireCount, counter;
        public int? remaining;
        public int Left => remaining ?? acquireCount;
    }
    sealed class HuntBoard
    {
        public sealed class Rest { public int rewards, chance; }
        public sealed class Stuff { public LotteryStuff material, other, eventMaterial; }
        public LotteryActivity activity;
        public int huntId, rewards;
        public HuntSlot[] slots;
        public Rest others = new();
        public Stuff materials;
        public LotteryPack[] packs = { };
        public LotteryDaily daily;

        public int Magnifiers => materials.material.owned + (materials.eventMaterial?.owned ?? 0);
        public int Uses => Math.Min(Magnifiers, materials.other.owned);
        public IEnumerable<HuntSlot> Sure => slots.Where(slot => slot.acquireCount > 0).OrderBy(slot => slot.slot);
    }

    sealed class LotteryDraw
    {
        public sealed class Ball { public int number; public bool duplicate; public int[] lines = { }; }
        public LotteryItem[] items = { };
        public string rarity;
        /// <summary>Granted because it was due, made with the activity's own magnifier, one of the best.</summary>
        public bool pity, notice;
        [JsonProperty("event")] public bool special;
        public Ball bingo;
    }
    sealed class LotteryResult
    {
        public sealed class Stop { public string code; public LotteryItem item; }
        public LotteryDraw[] draws = { }, prizes = { };
        public Stop stopped;
        public Wallet wallet;
        public Dictionary<string, int> holdings = new();
        public Dictionary<string, int> counters;
        public HuntSlot[] slots;
        public BingoState bingo;
        public IEnumerable<LotteryItem> Got => draws.Concat(prizes).SelectMany(draw => draw.items);
    }

    sealed class GachaEntry { public int itemId, owned; public string name; public bool featured, open; public LotteryStuff key; }
    sealed class GachaList { public LotteryActivity activity; public LotteryDaily daily; public GachaEntry[] lotteries; }
    sealed class GachaDetail
    {
        public sealed class Lottery { public int itemId, sets = 1, rewards; public string name, caption = "", desc = "", effect = ""; }
        public sealed class Span { public long from, until; public bool limited; }
        public sealed class Stock { public int stockId, left, count, weight; public LotteryItem[] items = { }; }
        public sealed class Row { public int stockId; public bool notice; public LotteryItem[] items = { }; }
        public sealed class Prize { public int points; public LotteryItem[] items = { }; }
        public sealed class Mileage { public int points; [JsonProperty("event")] public bool special; public Prize[] prizes = { }; }
        public long serverTime;
        public Span[] windows = { };
        public Stock[] limited = { };
        public Lottery lottery;
        public LotteryActivity activity;
        public int owned;
        public LotteryStuff key;
        public Row[] summary = { };
        public Mileage mileage;
        public LotteryPack[] packs = { };

        public int Uses => key == null ? owned : Math.Min(owned, key.owned);
        /// <summary>How many the second button uses.</summary>
        public int Many => Mathf.Clamp(Uses, 1, 10);
        /// <summary>When its prizes change next, in milliseconds since 1970.</summary>
        public long? Next => windows.SelectMany(one => new[] { one.from, one.until }).Where(at => at > serverTime).OrderBy(at => at).Cast<long?>().FirstOrDefault();
    }

    sealed class BingoState
    {
        public sealed class Cell { public int index, number; public bool marked; }
        public sealed class Line { public int index, stockId; public int[] cells; public LotteryItem[] rewards = { }; public bool complete, rewarded; }
        public sealed class Set { public int id, mileagePoints; public LotteryItem[] rewards = { }; }
        public sealed class Board { public int round; public Cell[] cells; public Line[] lines; public int[] completedLines = { }, rewardedLines = { }; public int? lastNumber; public bool complete; }
        public sealed class Stuff { public LotteryStuff regular, key; [JsonProperty("event")] public LotteryStuff special; }
        public LotteryActivity activity;
        public int eventId, setId, points;
        public Set[] sets;
        public Board board;
        public bool canSelect, canClaimMileage;
        public Stuff materials;
        public LotteryPack[] packs = { };
        public LotteryDaily daily;

        public Set Chosen => sets.First(one => one.id == setId);
        public int Gems => materials.regular.owned + materials.special.owned;
        /// <summary>The indices are used for places on the board.</summary>
        public bool Whole => board is { cells: { Length: 25 }, lines: { Length: 12 } } && board.cells.Select(cell => cell.index).Distinct().Count(index => index is >= 0 and < 25) == 25 && board.lines.Select(line => line.index).Distinct().Count(index => index is >= 0 and < 12) == 12
            && board.cells.All(cell => cell.number is > 0 and <= 50) && sets?.Any(one => one.id == setId) == true && materials is { regular: not null, special: not null, key: not null };
    }
#pragma warning restore 0649

    /// <summary>What the lotteries say (lottery-model.ts, lottery-api.ts).</summary>
    static class LotteryWords
    {
        static string Coin(string currency) => currency switch { "coupon" => "点券", "lucci" => "金币", _ => "K币" };

        public static string Line(LotteryItem item)
        {
            string name = GameLanguage.Translate(string.IsNullOrEmpty(item.name) ? "道具" : item.name);
            if (item.count > 1 || item.currency != null) name += $" ×{item.count:N0}";
            return item.days > 0 ? GameLanguage.Translate($"{name}（{item.days}天）") : name;
        }
        public static string Lines(IEnumerable<LotteryItem> items) => string.Join(" + ", items.Select(Line));
        public static string List(IEnumerable<LotteryItem> items) => string.Join(GameLanguage.Translate("、"), items.Select(Line));
        public static string Price(LotteryPack pack) => $"{pack.price:N0} {GameLanguage.Translate(Coin(pack.currency))}";
        public static string Amount(long amount, string currency) => $"{amount:N0} {GameLanguage.Translate(Coin(currency))}";
        public static long Of(Wallet wallet, string currency) => currency switch { "coupon" => wallet.coupon, "lucci" => wallet.lucci, _ => wallet.koin };

        static string Day(long ms) { var day = DateTimeOffset.FromUnixTimeMilliseconds(ms).LocalDateTime; return $"{day.Year}.{day.Month}.{day.Day}"; }
        public static string Period(long? start, long? end) => (start, end) switch
        {
            ({ } from, { } to) => $"{Day(from)} ~ {Day(to - 1000)}", ({ } from, null) => $"{Day(from)}开始", (null, { } to) => $"{Day(to - 1000)}截止", _ => "",
        };

        /// <summary>A chance told in millionths.</summary>
        public static string Chance(int parts) => (parts / 10000.0).ToString(parts >= 10000 ? "0.##" : "0.####", System.Globalization.CultureInfo.InvariantCulture) + "%";

        static readonly Regex holes = new("%[ds]"), numbered = new(@"%(\d)!s!"), tints = new(@"\[color:[^\]]*\]|\[/color\]");
        /// <summary>One of the original's sentences with its holes filled, without its colours.</summary>
        public static string Fill(string sentence, params object[] values)
        {
            int next = 0;
            sentence = numbered.Replace(GameLanguage.Translate(sentence), hole => $"{values.ElementAtOrDefault(int.Parse(hole.Groups[1].Value) - 1)}");
            return tints.Replace(holes.Replace(sentence, _ => $"{values.ElementAtOrDefault(next++)}"), "");
        }
        /// <summary>The same with its colours.</summary>
        public static string Tinted(string sentence, object value) => holes.Replace(GameLanguage.Translate(sentence), _ => $"{value}");

        /// <summary>Why a request ended early; null when it did not.</summary>
        public static string Stopped(LotteryResult result)
        {
            if (result.stopped is not { } stopped) return null;
            string name = GameLanguage.Translate(stopped.item?.name ?? "道具");
            return stopped.code switch
            {
                "INSUFFICIENT_ITEMS" => result.draws.Length > 0 ? $"{name}不足，已停止。" : $"{name}持有数量不足，无法使用。",
                "ALREADY_OWNED" => $"抽到了已永久持有的「{name}」，本次未消耗道具，请重新尝试。",
                "LOTTERY_EMPTY" => "这个抽奖道具目前没有可抽取的奖励。",
                "BINGO_COMPLETE" => "BINGO面板已完成，请领取奖励。",
                "BINGO_MILEAGE_READY" => "积分已达标，请领取积分奖励。",
                _ => $"已停止（{stopped.code}）。",
            };
        }

        public static string Refusal(string code) => code switch
        {
            "BINGO_UNAVAILABLE" => "BINGO活动暂未开放。", "BINGO_BOARD_LOCKED" => "当前面板已有进度，请先完成面板或领取积分奖励。", "BINGO_NOT_READY" => "当前尚未达到领奖条件。", "INVALID_BINGO_SET" => "找不到这个BINGO面板。",
            "BINGO_COMPLETE" => "BINGO面板已完成，请领取奖励。", "BINGO_MILEAGE_READY" => "积分已达标，请领取积分奖励。", "LOTTERY_CLOSED" => "活动当前未开放。", "LOTTERY_NOT_FOUND" => "找不到这个抽奖道具。", "PACK_NOT_FOUND" => "该礼包已下架。",
            "INVALID_COUNT" => "使用数量无效。", "INVALID_ACTIVITY" => "活动无效。", "NOTHING_TO_CLAIM" => "今天没有可领取的免费道具。", "ALREADY_CLAIMED" => "今天的免费道具已经领取过了。", "INSUFFICIENT_FUNDS" => "余额不足，无法兑换。",
            "EXP_REQUIRED" => "经验不足，暂时无法兑换该礼包。", "PRICE_CHANGED" => "价格已变化，请重新打开后再试。", "REQUEST_ID_CONFLICT" => "请求冲突，请重新操作。", "INVALID_REQUEST_ID" or "INVALID_REQUEST" => "请求无效，请重新操作。",
            "LOGIN_REQUIRED" or "SESSION_REPLACED" => "登录已失效，请重新登录。", "RATE_LIMITED" or "TOO_MANY_ATTEMPTS" => "操作过于频繁，请稍后再试。", "DATA_SERVICE_UNAVAILABLE" or "NETWORK_ERROR" => "数据服务暂时不可用，请稍后再试。",
            "INTERNAL_ERROR" => "服务器内部错误，请稍后再试。", "NOT_FOUND" => "抽奖服务暂未开放。", "INVALID_RESPONSE" => "服务器返回的数据无效，请稍后再试。", _ => $"操作失败（{code}），请稍后再试。",
        };
        public static string Refusal(ServerException refused) => Refusal(refused.Code);

        /// <summary>The schedule under a lottery's name.</summary>
        public static string Schedule(GachaDetail detail)
        {
            static string When(long ms) => DateTimeOffset.FromUnixTimeMilliseconds(ms).ToOffset(TimeSpan.FromHours(8)).ToString("MM-dd HH:mm", System.Globalization.CultureInfo.InvariantCulture);
            var special = detail.windows.FirstOrDefault(one => one.limited && one.until > detail.serverTime);
            string told;
            if (special != null) told = $"限量 {When(special.from)}–{When(special.until - 1000)[^5..]}";
            else
            {
                long? from = detail.windows.FirstOrDefault()?.from, until = detail.windows.LastOrDefault()?.until;
                told = Period(from is > 0 ? from : detail.activity.start, until is > 0 ? until : detail.activity.end);
            }
            return detail.activity.open ? told : told == "" ? "活动未开放" : "活动未开放 " + told;
        }

        /// <summary>What it gives, over its buttons.</summary>
        public static string Gives(GachaDetail detail)
        {
            string effect = detail.lottery.effect;
            // Locate the award clause in the source before translating the full description.
            int at = Array.FindIndex(effect.Split('|'), line => line.Contains("获得"));
            if (at >= 0)
            {
                string translated = GameLanguage.Translate(effect);
                return translated.Split('|').ElementAtOrDefault(at)?.Trim() ?? translated;
            }
            return detail.lottery.sets > 1 ? $"可同时获得{detail.lottery.sets}种道具" : "可获得构成道具中的1种";
        }
    }
}
