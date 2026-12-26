using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>繁荣兑换所 and 合成 (client/src/season/trade.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed class ExchangePage : SeasonPage
        {
            SeasonOffer[] offers;
            Dictionary<int, string> tabs;
            int shop, row;
            string selected = "";
            SeasonOffer order;

            public override void Begin()
            {
                offers = Book.offers.Where(one => one.group == "exchange").ToArray();
                tabs = new();
                foreach (var one in offers) tabs[int.Parse(one.id.Split('.')[1])] = one.label;
                shop = tabs.Keys.First();
            }

            public override void End() => hall.Undress();
            SeasonOffer[] All => offers.Where(one => one.label == tabs[shop]).OrderBy(one => one.order).ToArray();
            int Rows => Math.Max(0, (All.Length + 3) / 4 - 3);

            void Scroll(int to) { row = Mathf.Clamp(to, 0, Rows); hall.Again(); }
            public override void Turn(int step, Vector2 at) { if (order == null) Scroll(row + step); }
            public override void Key(Keyboard keys)
            {
                if (order != null) return;
                if (keys.upArrowKey.Struck()) Scroll(row - 1);
                if (keys.downArrowKey.Struck()) Scroll(row + 1);
            }

            public override void Leave()
            {
                if (order == null) { hall.Close(); return; }
                order = null;
                hall.Again();
            }

            void Buy(SeasonHall u)
            {
                var (name, items, reason, _) = Desk.About(order);
                var cost = order.costs[0];
                long owned = Desk.Held(cost);
                string id = order.id;
                u.Modal();
                u.Draw("exchangeBuy", new Easel.Hooks
                {
                    label = one => one switch
                    {
                        "myKoin" => owned.ToString(), "itemName" => string.Join("、", items.Select(item => item.name)), "lblAskBuy" => reason != "" ? reason : $"要使用{order.costs.Told()}兑换{name}吗？", _ => null,
                    },
                    draw = (one, node, at) =>
                    {
                        if (one != "afterKoin") return false;
                        u.Rich((owned - cost.count).ToString(), at, node.size ?? 16, 0x2a3750, 1);
                        return true;
                    },
                    after = (one, at) =>
                    {
                        if (one == "itemPanel") u.Item(items[0], at, name);
                        if (one == "cmbStock") u.Rich(order.costs.Told(), new Rect(at.x + 8, at.y, at.width - 16, at.height), 14, 0x2a3750, -1);
                    },
                    button = one => one switch
                    {
                        "cancelButton" => (Leave, Busy, false, "取消"), "okButton" => (() => hall.Do("exchange", id, done: _ => order = null), reason != "" || Busy, false, "确定"), _ => null,
                    },
                });
            }

            void Card(SeasonHall u, SeasonOffer offer, Rect at)
            {
                var (name, items, reason, limit) = Desk.About(offer);
                var cost = offer.costs[0];
                bool over = u.Board.Near(name) || u.Board.Near("兑换 " + name), shut = reason != "" && reason != "材料不足";
                WebNode card = u.Tree("exchangeCard");
                u.Draw("exchangeCard", new Easel.Hooks
                {
                    visible = (one, _) => one switch { "buy" => over || selected == offer.id, "exchangeTagWide" => limit != "", "notExchangeable" or "notExchangeable_eventBuyCount" => shut, _ => null },
                    label = one => one switch { "shopCard" => "", "price" => cost.count.ToString(), "exchangeTagLbl" => limit, "notExchangeable_eventBuyCount" => reason, _ => null },
                    picture = one => one == "priceType" ? "img_exchangeCoin_" + shop : null,
                    after = (one, place) =>
                    {
                        if (one == "shopCard") u.Rich(items.FirstOrDefault()?.name ?? offer.label, new Rect(place.x, place.y + 2, place.width, 34), card.size ?? 16, Easel.Ink(card.colors?[0]).rgb, 0);
                        if (one == "item") u.Item(items.FirstOrDefault(), place, $"{name}|{offer.costs.Told()}{(limit != "" ? " · " + limit : "")}");
                    },
                    button = one => one switch
                    {
                        "shopCard" => (() => { selected = offer.id; u.Wear(items.FirstOrDefault()); u.Again(); }, Busy, selected == offer.id, name),
                        "buy" => (() => { order = offer; u.Again(); }, Busy, false, "兑换 " + name), _ => null,
                    },
                }, at.x, at.y);
            }

            public override void Paint(SeasonHall u)
            {
                var all = All;
                var example = all[0];
                string hint = u.Word("exchange", "topGuideTxt_" + shop);
                u.Draw("exchange", new Easel.Hooks
                {
                    visible = (name, _) => name.StartsWith("bg_") && name != "bg_main" ? name == "bg_" + shop : name.StartsWith("shopItemId") ? tabs.ContainsKey(int.Parse(name[10..])) : name switch
                    {
                        "itemListBar" => Rows > 0, "seasonPeriodDim" => !example.Open(Now), "seasonRemainingDay" or "seasonRemainingDayUnit" or "seasonToTimeTxt" => example.until > 0, _ => null,
                    },
                    picture = name => name == "priceType" ? "img_exchangeCoin_" + shop : null,
                    label = name => name switch
                    {
                        "charName" => u.Of.server.Me?.account.nickname ?? "", "curBoomhillKoin" => Desk.Held(example.costs[0]).ToString("N0", System.Globalization.CultureInfo.InvariantCulture), "seasonTitle_exchange" => tabs[shop], "seasonGuideDetail" => hint,
                        "seasonToTimeTxt" => u.Word("exchange", "seasonToTimeTxt2"), "seasonRemainingDay" => Math.Max(0, (example.until - Now + SeasonBook.Day - 1) / SeasonBook.Day).ToString(), "seasonPeriod" => example.Dates, _ => null,
                    },
                    after = (name, at) =>
                    {
                        if (name == "itemList") foreach (var (offer, i) in all.Skip(row * 4).Take(12).Select((offer, i) => (offer, i))) Card(u, offer, new Rect(at.x + i % 4 * 230, at.y + i / 4 * 194, 230, 194));
                        if (name == "itemListBar") u.Bar(at, row, Rows, 3, Scroll);
                        if (name == "charKartPreview") u.Rider(at);
                    },
                    button = name => name.StartsWith("shopItemId") && int.Parse(name[10..]) is var id && tabs.ContainsKey(id) ? (() => { (shop, row, selected) = (id, 0, ""); u.Again(); }, Busy, shop == id, tabs[id]) : name switch
                    {
                        "reset" => (() => { selected = ""; u.Wear(null); u.Again(); }, false, false, "初始状态"), "goBackButton" => (Leave, false, false, "退出"), "info" => (() => hall.Tell(SeasonBook.Plain(hint)), false, false, "兑换说明"), _ => null,
                    },
                });
                if (order != null) Buy(u);
            }
        }

        sealed class MixPage : SeasonPage
        {
            SeasonOffer[] offers;
            string[] groups;
            SeasonOffer selected;

            public override void Begin()
            {
                offers = Book.offers.Where(one => one.group == "mix").ToArray();
                groups = offers.Select(one => one.label).Distinct().ToArray();
                selected = offers.FirstOrDefault(one => one.Open(Now)) ?? offers[0];
            }

            void Choose(SeasonOffer offer) { selected = offer; hall.Again(); }

            public override void Paint(SeasonHall u)
            {
                var (name, items, reason, limit) = Desk.About(selected);
                var list = offers.Where(one => one.label == selected.label).OrderBy(one => one.order).ToArray();

                void Tab(string title, Rect at)
                {
                    var group = offers.Where(one => one.label == title).ToArray();
                    var tab = u.Tree("mixTab").parts[0];
                    u.Draw("mixTab", new Easel.Hooks
                    {
                        visible = (one, _) => one == "mixable" ? !Busy && group.Any(offer => Desk.About(offer).reason == "") : null, label = one => one == "mixNameLabel" ? "" : null,
                        after = (one, place) =>
                        {
                            // The words are moved by the stringPos of the button, too, as the web client writes them with its description.
                            if (one == "") u.Rich(title, new Rect(place.x + 16 + (tab.shift?[0] ?? 0), place.y, place.width - 30, place.height), tab.size ?? 16, Easel.Ink(tab.colors?[0]).rgb, -1);
                        },
                        button = one => one == "" ? (() => Choose(group[0]), Busy, selected.label == title, title) : null,
                    }, at.x, at.y);
                }

                void Slot(SeasonOffer offer, Rect at)
                {
                    var choice = Desk.About(offer);
                    u.Draw("mixSlot", new Easel.Hooks
                    {
                        visible = (one, _) => one == "possiblePanel" ? choice.reason == "" && !Busy : null, label = one => one == "itemNameLabel" ? "" : null,
                        picture = one => one == "mixEntityCard" ? "mix_img_slotBG_" + (offer == selected ? 3 : at.Contains(u.Mouse) ? 2 : 1) : null,
                        after = (one, place) =>
                        {
                            if (one == "shopItemContainer") u.Item(choice.items.FirstOrDefault(), place, choice.name);
                            if (one == "itemNameContainer") u.Rich(choice.items.FirstOrDefault()?.name ?? "", place, 14, 0xffffff, 0);
                        },
                        button = one => one == "mixEntityCard" ? (() => Choose(offer), Busy, false, choice.name) : null,
                    }, at.x, at.y);
                }

                void Cost(SeasonGoods cost, Rect at) => u.Draw("mixCost", new Easel.Hooks
                {
                    label = one => one == "itemNameLabel" ? "" : null,
                    after = (one, place) =>
                    {
                        long held = Desk.Held(cost);
                        if (one == "shopItemContainer") u.Item(cost, place, $"{cost.name}|持有 {held} / {cost.count}");
                        if (one == "itemNameContainer") u.Rich($"{held} / {cost.count}", place, 14, held >= cost.count ? 0xffffff : 0xff7269, 0);
                    },
                }, at.x, at.y);

                u.Draw("mix", new Easel.Hooks
                {
                    visible = (one, _) => one switch
                    {
                        "acquirePossible" or "mixPossibleLabel" or "possiblePanel" => reason == "", "acquireConditional" => reason == "材料不足", "acquireImpossible" => reason != "" && reason != "材料不足", "mixImpossibleLabel" => reason != "", _ => null,
                    },
                    label = one => one switch { "periodLabel" => selected.Dates, "seletedItemNameLabel" => items.FirstOrDefault()?.name, "mixImpossibleLabel" => reason == "材料不足" ? reason : "不可组合", _ => null },
                    after = (one, at) =>
                    {
                        if (one == "mixNameList") for (int i = 0; i < groups.Length; i++) Tab(groups[i], new Rect(at.x, at.y + i * 53, 246, 52));
                        if (one == "itemSelector") for (int i = 0; i < list.Length; i++) Slot(list[i], new Rect(at.x + i % 3 * 188, at.y + i / 3 * 168, 188, 168));
                        if (one == "resultItem") u.Item(items.FirstOrDefault(), at, string.Join("|", new[] { name, limit, reason }.Where(part => part != "")));
                        if (one == "requireItemList") for (int i = 0; i < selected.costs.Length; i++) Cost(selected.costs[i], new Rect(at.x + i % 4 * 114, at.y + i / 4 * 116, 104, 106));
                        if (one == "okButton") u.Note(at, reason != "" ? reason : limit);
                    },
                    button = one => one == "okButton" ? (() => hall.Do("mix", selected.id, 0, $"消耗{selected.costs.Told()}，组合{name}？"), reason != "" || Busy, false, "开始组合") : null,
                });
            }
        }
    }
}
