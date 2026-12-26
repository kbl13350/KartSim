using System;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>寻宝, 精品道具场 and BINGO2 (server-go/LOTTERY.md): all chances, stocks and balances are the server's.</summary>
    public sealed partial class Server
    {
        sealed class PackBought { public Wallet wallet = null; public LotteryItem[] items = { }; }

        async Awaitable<LotteryResult> Drawn(string path, JObject body)
        {
            body["requestId"] = Guid.NewGuid().ToString();
            var result = Parsed<LotteryResult>(await Ask(path, body.ToString(Formatting.None)));
            if (Me != null && result.wallet != null) Me.wallet = result.wallet;
            return result;
        }

        static BingoState Whole(BingoState state) => state?.Whole == true ? state : throw new ServerException("INVALID_RESPONSE", true);

        async Awaitable<LotteryResult> Played(string action, JObject body)
        {
            var result = await Drawn("/api/lottery/bingo/" + action, body);
            Whole(result.bingo);
            return result;
        }

        internal async Awaitable<HuntBoard> TreasureHunt()
        {
            var board = Parsed<HuntBoard>(await Ask("/api/lottery/treasure-hunt"));
            return board is { slots: not null, activity: not null, daily: not null, materials: { material: not null, other: not null } } ? board : throw new ServerException("INVALID_RESPONSE", true);
        }
        internal async Awaitable<LotteryResult> Hunt(int count) => await Drawn("/api/lottery/treasure-hunt/draw", new JObject { ["count"] = count });

        internal async Awaitable<GachaList> Gachas() => Parsed<GachaList>(await Ask("/api/lottery/gacha"));
        internal async Awaitable<GachaDetail> Gacha(int itemId) => Parsed<GachaDetail>(await Ask("/api/lottery/gacha/" + itemId));
        internal async Awaitable<LotteryResult> UseGacha(int itemId, int count) => await Drawn("/api/lottery/gacha/draw", new JObject { ["itemId"] = itemId, ["count"] = count });

        internal async Awaitable<BingoState> Bingo() => Whole(Parsed<BingoState>(await Ask("/api/lottery/bingo")));
        internal async Awaitable<LotteryResult> BingoSelect(int setId) => await Played("select", new JObject { ["setId"] = setId });
        internal async Awaitable<LotteryResult> BingoDraw(int itemId, int count) => await Played("draw", new JObject { ["itemId"] = itemId, ["count"] = count });
        /// <summary>`mode`: board or mileage.</summary>
        internal async Awaitable<LotteryResult> BingoClaim(string mode) => await Played("claim", new JObject { ["mode"] = mode });

        /// <summary>What a pack of an activity brought.</summary>
        internal async Awaitable<LotteryItem[]> BuyPack(LotteryPack pack)
        {
            var bought = Parsed<PackBought>(await Ask("/api/lottery/packs/buy", new JObject
                { ["requestId"] = Guid.NewGuid().ToString(), ["stockId"] = pack.stockId, ["expectedPrice"] = pack.price, ["expectedCurrency"] = pack.currency }.ToString(Formatting.None)));
            if (Me != null && bought.wallet != null) Me.wallet = bought.wallet;
            return bought.items;
        }

        /// <summary>The free things of the day: treasureHunt, gacha or bingo.</summary>
        internal async Awaitable<LotteryItem[]> ClaimDaily(string activity)
        {
            var given = Parsed<PackBought>(await Ask("/api/lottery/daily", new JObject { ["activity"] = activity }.ToString(Formatting.None)));
            if (Me != null && given.wallet != null) Me.wallet = given.wallet;
            return given.items;
        }
    }
}
