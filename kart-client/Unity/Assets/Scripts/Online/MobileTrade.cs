using System;
using System.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>繁荣兑换所 and 合成 on the phone (DesktopTrade.cs on the computer).</summary>
    partial class OnlinePages
    {
        static readonly (int id, string name)[] shops = { (3, "皮蛋兑换所"), (5, "葱头兑换所"), (6, "VIP兑换所") };
        int shopPart = 3;
        string mixGroup;

        void ExchangePart()
        {
            var offers = Events.offers.Where(one => one.group == "exchange" && one.costs[0].itemId == shopPart).OrderBy(one => one.order).ToArray();
            Parts(shops.Select(one => (one.id.ToString(), one.name)).ToList(), shopPart.ToString(), id => { shopPart = int.Parse(id); ShowEvents("exchange"); });
            var purse = At("Purse", page, TopRight, new Vector2(-24, -98), new Vector2(230, 50));
            SeasonPak.Show(purse, new Vector2(0, 0.5f), Vector2.zero, new Vector2(48, 48), "stamp-" + shopPart);
            if (offers.Length > 0) Said(purse, season.Held(offers[0].costs[0]).ToString("N0") + " 个", 58, 0, 172, 50, 28, Color.white);
            OfferCards(offers, offers.Length > 0 ? $"{(offers[0].until > 0 ? $"剩余 {Math.Max(0, (offers[0].until - season.Now + SeasonBook.Day - 1) / SeasonBook.Day)} 天　" : "")}{offers[0].Dates}\n{SeasonBook.Plain(SeasonPak.Word("exchange.topGuideTxt_" + shopPart))}" : "", "exchange");
        }

        void MixPart()
        {
            var offers = Events.offers.Where(one => one.group == "mix").ToArray();
            var groups = offers.Select(one => one.label).Distinct().ToArray();
            if (!groups.Contains(mixGroup)) mixGroup = (offers.FirstOrDefault(one => one.Open(season.Now)) ?? offers[0]).label;
            Parts(groups.Select(one => (one, one + (offers.Any(offer => offer.label == one && season.About(offer).reason == "") ? " !" : ""))).ToList(), mixGroup, id => { mixGroup = id; ShowEvents("mix"); });
            var shown = offers.Where(one => one.label == mixGroup).OrderBy(one => one.order).ToArray();
            OfferCards(shown, "期限　" + shown[0].Dates, "mix");
        }

        void OfferCards(SeasonOffer[] offers, string below, string action)
        {
            Said(page, below, Inner, -page.rect.height + 92, EventsWide, 84, 22, Soft);
            Grid(offers.Length, "现在没有可以兑换的道具", 166, 276, (card, i) =>
            {
                var offer = offers[i];
                var (_, items, reason, limit) = season.About(offer);
                float wide = card.sizeDelta.x;
                CardGround(card);
                Said(card, items.FirstOrDefault()?.name ?? offer.label, 10, -4, wide - 20, 44, 26, Ink, TextAnchor.MiddleCenter);
                var place = At("Picture", card, new Vector2(0.5f, 1), new Vector2(0, -50), new Vector2(wide - 30, 130));
                if (items.Length > 0) SeasonPak.Goods(place, 130, items[0].category, items[0].itemId);
                if (items.FirstOrDefault()?.count > 1) Said(card, "×" + items[0].count, wide - 110, -146, 96, 34, 25, Ink, TextAnchor.MiddleRight);
                if (limit != "") Flag(card, limit);
                var price = At("Price", card, Bottom, new Vector2(0, 4), new Vector2(wide - 8, 58));
                bool can = reason == "";
                Shape(price, can ? Yellow : new Color(0.7f, 0.75f, 0.86f), can ? YellowDeep : new Color(0.6f, 0.66f, 0.8f));
                var cost = offer.costs[0];
                SeasonPak.Goods(At("Cost", price, new Vector2(0, 0.5f), new Vector2(10, 0), new Vector2(50, 50)), 50, cost.category, cost.itemId);
                Said(price, action == "mix" ? $"{season.Held(cost)} / {cost.count}" : cost.count.ToString(), 64, 0, wide - 78, 58, 27, can ? Brown : Ink, TextAnchor.MiddleCenter);
                Clickable(card.GetComponent<Slant>(), () => OfferCard(offer, action));
            }, least: 244, under: 96);
        }

        void OfferCard(SeasonOffer offer, string action)
        {
            var (name, items, reason, limit) = season.About(offer);
            bool mix = action == "mix";
            var card = Window(mix ? "组合道具" : "道具兑换", Over(shade, shade), new Vector2(1000, 600));
            var place = At("Picture", card, TopLeft, new Vector2(36, -104), new Vector2(320, 300));
            Framed(place, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 10);
            if (items.Length > 0) SeasonPak.Goods(place, 250, items[0].category, items[0].itemId);
            Said(card, name, 386, -100, 580, 76, 34, Ink);
            Said(card, string.Join("　", new[] { limit, offer.Dates }.Where(part => part != "")), 386, -178, 580, 40, 24, Quiet);
            Said(card, mix ? "组合需要的道具" : "兑换需要的道具", 386, -228, 580, 36, 25, SkyDeep);
            for (int i = 0; i < offer.costs.Length; i++)
            {
                var cost = offer.costs[i];
                long held = season.Held(cost);
                Prize(card, TopLeft, new Vector2(386 + i * 140, -270), 122, new SeasonGoods { category = cost.category, itemId = cost.itemId, name = cost.name, count = 1 }, $"{cost.name}　持有 {held} / {cost.count}");
                Said(card, $"{held} / {cost.count}", 376 + i * 140, -396, 142, 40, 25, held >= cost.count ? Ink : new Color(0.9f, 0.3f, 0.3f), TextAnchor.MiddleCenter);
            }
            if (reason != "") Said(card, reason, 36, -600 + 108, 560, 80, 26, new Color(0.9f, 0.3f, 0.3f));
            Push(card, mix ? "开始组合" : "兑换", BottomRight, new Vector2(-36, 28), new Vector2(330, 88), reason == "" ? Look.Main : Look.Off, 36, () => { if (reason == "") SeasonDo(action, offer.id, 0, mix ? $"消耗{offer.costs.Told()}，组合{name}？" : $"要使用{offer.costs.Told()}兑换{name}吗？"); });
        }
    }
}
