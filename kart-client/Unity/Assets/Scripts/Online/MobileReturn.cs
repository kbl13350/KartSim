using System;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>回归任务 on the phone: the wishes of 黑妞 and her promise (DesktopReturn.cs on the computer).</summary>
    partial class OnlinePages
    {
        static string Back(string key, params object[] values) => SeasonPak.Word("back." + key, values);

        string Until(string key, long time) => Back(key, new object[] { Math.Max(0, (time - season.Now + SeasonBook.Day - 1) / SeasonBook.Day) }.Concat(SeasonBook.Beijing(time - 1).Split(' ', '-', ':')).ToArray());

        // ---- 黑妞的心愿

        void WishPart()
        {
            var (s, back) = (Mine, Events.back);
            var w = s.wishes;
            bool active = s.returnAt > 0 && back.Open(season.Now) && w.cards?.Length > 0;
            Speech("wish", active ? Back("returnMissionGuide1") + "\n" + Until("missionPeriodLast", back.until) : s.returnAt > 0 ? "今日心愿已结束" : $"离线{back.offline}天后回归的车手可参加。");
            long again = 0;
            seasonTick = () =>
            {
                // A new day has new wishes.
                long now = season.Now;
                if (now < again || now < season.View.account.day + SeasonBook.Day && !(w.day > 0 && now >= w.day + SeasonBook.Day)) return;
                again = now + 30000;
                SeasonQuietly(season.Refresh);
            };
            float high = page.rect.height - 96 - 146 - 190 - 24, wide = (EventsWide - 2 * 14) / 3;
            for (int i = 0; i < (w.cards?.Length ?? 0); i++)
                if (Events.tasks.FirstOrDefault(one => one.group == "return" && one.id == w.cards[i].id) is { } wish) WishCard(wish, w.cards[i], Inner + i * (wide + 14), wide, high, active);

            var panel = Panel(Inner, -page.rect.height + 190 + 12, EventsWide, 190);
            float begin = Mathf.Min(370, EventsWide * 0.3f), place = (EventsWide - begin) / back.stages.Length, side = Mathf.Min(116, place - 10);
            Said(panel, Back("addCountTitle"), 20, -8, begin - 40, 40, 27, Gold);
            Said(panel, Back("addMissionCountTotal", w.total), 20, -50, begin - 40, 40, 26, Color.white);
            Said(panel, Back("addMissionRewardBox"), 20, -96, begin - 40, 80, 21, Soft);
            for (int i = 0; i < back.stages.Length; i++)
            {
                var stage = back.stages[i];
                var prize = Prize(panel, TopLeft, new Vector2(begin + i * place + (place - side) / 2, -14), side, season.Reward(stage.stocks[0]).items[0], Back("addMissionCountEach", stage.level) + "　" + season.Reward(stage.stocks[0]).items.Told());
                if (w.total >= stage.level) Veil(prize, "✓", new Color(0.5f, 1, 0.45f));
                Said(panel, Back("addMissionCountEach", stage.level), begin + i * place, -138, place, 40, 23, w.total >= stage.level ? Gold : Color.white, TextAnchor.MiddleCenter);
            }
        }

        /// <summary>黑妞 with what she says.</summary>
        void Speech(string picture, string words)
        {
            var image = SeasonPak.Show(page, TopLeft, new Vector2(Inner, -96), new Vector2(EventsWide, 134), picture);
            float scale = image.rectTransform.sizeDelta.y / image.texture.height;
            var card = At("Speech", page, TopLeft, new Vector2(Inner + image.rectTransform.sizeDelta.x + 12, -100), new Vector2(EventsWide - image.rectTransform.sizeDelta.x - 12, 118));
            Round(card, Dark, DarkBelow, 8);
            Label(Lines(Back(picture == "wish" ? "diziniMission" : "promiseEvent")), image.transform, TopLeft, new Vector2(150 * scale, -20 * scale), new Vector2(image.rectTransform.sizeDelta.x - 170 * scale, 70 * scale), 34, TextAnchor.MiddleCenter, Ink).Fitted();
            Said(card, words, 20, -6, card.sizeDelta.x - 40, 106, 25, Color.white);
        }

        void WishCard(SeasonTask wish, WishCard state, float x, float wide, float high, bool active)
        {
            var card = At("Wish", page, TopLeft, new Vector2(x, -242), new Vector2(wide, high));
            bool ready = state.complete && state.stock == 0;
            CardGround(card, ready);
            Flowing(Said(card, "“" + Back("diziniLine" + wish.id).Replace("|", "") + "”", 18, -8, wide - 36, 62, 23, Quiet, TextAnchor.MiddleCenter));
            Flowing(Said(card, wish.desc + (wish.goal > 1 ? $"\n{state.progress} / {wish.goal}" : ""), 18, -72, wide - 36, 84, 28, Ink, TextAnchor.MiddleCenter));
            Said(card, Back(wish.stocks.Length > 1 ? "missionRewardType_Select" : "missionRewardType_Single"), 18, -158, wide - 36, 32, 22, SkyDeep, TextAnchor.MiddleCenter);
            float size = Mathf.Min(112, high - 192 - 150), step = size + 12;
            for (int i = 0; i < wish.stocks.Length; i++)
            {
                var reward = season.Reward(wish.stocks[i]);
                var prize = Prize(card, new Vector2(0.5f, 1), new Vector2((i - (wish.stocks.Length - 1) / 2f) * step, -194), size, reward.items[0], reward.items.Told());
                if (state.stock == wish.stocks[i]) Veil(prize, "✓", new Color(0.5f, 1, 0.45f));
            }
            if (state.complete)
            {
                Said(card, SeasonBook.Plain(Back(ready ? "missionClear_RewardNotSelect" : "missionClear_CheckRewardBox")), 14, -high + 146, wide - 28, 60, 21, ready ? Brown : Quiet, TextAnchor.MiddleCenter);
                Push(card, ready ? Back("claimReward") : Back("paidMissionComplete"), Bottom, new Vector2(0, 14), new Vector2(wide - 36, 66), ready && active ? Look.Main : Look.Off, 28, () => { if (ready && active) WishClaim(wish); });
                return;
            }
            float half = (wide - 48) / 2;
            int letters = half < 170 ? 20 : 22;
            Push(card, Back("paidComplete"), BottomLeft, new Vector2(18, 86), new Vector2(half, 58), active ? Look.Second : Look.Off, letters, () => { if (active) WishPay(wish, true); });
            Push(card, Back("missionReroll"), BottomRight, new Vector2(-18, 86), new Vector2(half, 58), active ? Look.Second : Look.Off, letters, () => { if (active) WishPay(wish, false); });
            Push(card, Back("missionShortCut"), Bottom, new Vector2(0, 14), new Vector2(wide - 36, 62), active ? Look.Main : Look.Off, 28, () => { if (active) Follow(wish); });
        }

        void WishPay(SeasonTask wish, bool skip)
        {
            var cost = Events.back.cost;
            int price = Mine.wishes.changed > 0 ? cost.count : 0;
            string words = Back($"ask{(price > 0 ? "Paid" : "Free")}Mission{(skip ? "Complete" : "Reroll")}") + (price > 0 ? $"|{cost.name} {season.Held(cost)} / {price}" : "");
            SeasonDo(skip ? "wishComplete" : "wishChange", Mine.wishes.day.ToString(), wish.id, words, false, _ => { if (skip && wish.stocks.Length > 1) WishClaim(wish); }, new JObject { ["price"] = price });
        }

        void WishClaim(SeasonTask wish, int stock = 0)
        {
            var card = Window(Back("claimReward"), Over(shade, shade), new Vector2(980, 600));
            Said(card, Back("missionRewardSelectGuide1", wish.desc), 40, -92, 900, 84, 28, Ink, TextAnchor.MiddleCenter);
            for (int i = 0; i < wish.stocks.Length; i++)
            {
                int id = wish.stocks[i];
                var reward = season.Reward(id);
                float x = (i - (wish.stocks.Length - 1) / 2f) * 190;
                var place = At("Choice", card, new Vector2(0.5f, 1), new Vector2(x, -186), new Vector2(174, 216));
                CardGround(place, id == stock);
                void Choose() { Close(); WishClaim(wish, id); }
                Clickable(place.GetComponent<Slant>(), Choose);
                Prize(place, new Vector2(0.5f, 1), new Vector2(0, -10), 140, reward.items[0], pressed: Choose);
                Said(place, reward.name, 6, -152, 162, 58, 22, Ink, TextAnchor.MiddleCenter);
            }
            Said(card, Back("missionRewardSelectGuide2"), 40, -410, 900, 88, 23, Quiet, TextAnchor.MiddleCenter);
            Push(card, Back("claimReward"), Bottom, new Vector2(0, 22), new Vector2(330, 80), stock > 0 ? Look.Main : Look.Off, 34, () =>
            {
                if (stock == 0) return;
                Close();
                SeasonDo("wishClaim", Mine.wishes.day.ToString(), wish.id, more: new JObject { ["stock"] = stock });
            });
        }

        void Follow(SeasonTask wish)
        {
            if (SeasonBook.Way(wish) is not var (where, at)) { return; }
            switch (where)
            {
                case "competitive": SoloFrom(() => OpenEvents(), "contest"); break;
                case "ranked": SoloFrom(() => OpenEvents(), "ranking"); break;
                case "practice": OpenTracks(); break;
                case "story": OpenStory(at == null ? null : int.Parse(at)); break;
                case "license": OpenSchool(at == null ? null : int.Parse(at)); break;
                case "friends": OpenSocial(); break;
                case "club": OpenClubs(); break;
                case "house": OpenHouse(); break;
                case "garage": OpenGarage(at); break;
                case "multiplayer": OpenRooms(at); break;
                case "battle": OpenBattle(); break;
            }
        }

        // ---- 黑妞的约定

        void PromisePart()
        {
            var s = Mine;
            long now = season.Now, day = season.View.account.day;
            var offer = Events.promises.FirstOrDefault(one => s.promiseTarget is { Length: > 0 } target ? one.target == target : one.target == "return" ? s.returnAt > 0 : one.Open(season.View.account.createdAt));
            var promise = offer ?? Events.promises[0];
            var plan = promise.choices.FirstOrDefault(one => one.stages.Length == s.promiseDays);
            long end = plan != null ? Math.Min(promise.until, (s.promiseAt + 28800000) / SeasonBook.Day * SeasonBook.Day - 28800000 + plan.days * SeasonBook.Day) : promise.until;
            bool eligible = offer != null && promise.Open(now) && now < end, check = eligible && plan != null && !s.Has("promise." + day) && s.promiseCount < s.promiseDays;
            Speech("promise", (plan == null ? eligible ? Back("promiseInfo1") + "\n" + Back("promiseInfo2").Split('|')[0] : "回归或新加入的车手可参加。" : Back("promiseLoginDays", s.promiseCount) + "　" + Back("promiseInfo3")) + "\n" + Until("promisePeriod", end));
            if (plan != null) { PromiseDays(page, plan, 244, Inner, check); return; }
            Grid(promise.choices.Length, "", 244, page.rect.height - 244 - 34, (card, i) =>
            {
                var choice = promise.choices[i];
                var reward = season.Reward(choice.stages[^1].stocks[0]);
                float wide = card.sizeDelta.x, high = card.sizeDelta.y, size = Mathf.Min(wide - 60, high - 340);
                CardGround(card);
                Said(card, choice.stages.Length + "天", 10, -10, wide - 20, 70, 50, SkyDeep, TextAnchor.MiddleCenter);
                Prize(card, new Vector2(0.5f, 1), new Vector2(0, -90), size, reward.items[0], reward.items.Told());
                Said(card, reward.name, 10, -100 - size, wide - 20, 60, 27, Ink, TextAnchor.MiddleCenter);
                Push(card, Back("promiseRewardView"), Bottom, new Vector2(0, 94), new Vector2(wide - 40, 62), Look.Second, 27, () =>
                {
                    var window = Window(Back("promiseRewardView") + "　" + choice.stages.Length + "天", Over(shade, shade), new Vector2(1240, 780));
                    PromiseDays(window, choice, 90, 24, false);
                });
                Push(card, Back("promiseSelectOpenDays"), Bottom, new Vector2(0, 18), new Vector2(wide - 40, 68), eligible ? Look.Main : Look.Off, 30, () => { if (eligible) SeasonDo("promise", null, choice.stages.Length, $"确定与黑妞约定登录{choice.stages.Length}天吗？"); });
            }, least: LeastOf(promise.choices.Length));
        }

        /// <summary>The days of a promise with what each gives, and what comes on top on some.</summary>
        void PromiseDays(RectTransform on, PromiseChoice plan, float below, float left, bool check)
        {
            bool own = on == page;
            Grid(plan.stages.Length, "", below, 244, (card, i) =>
            {
                var stage = plan.stages[i];
                bool done = own && stage.level <= Mine.promiseCount, ready = check && stage.level == Mine.promiseCount + 1, more = stage.upgrade is { Length: > 0 };
                float wide = card.sizeDelta.x, size = Mathf.Min(118, (wide - 40) / 2);
                CardGround(card, ready || more);
                Said(card, Back("promiseDays", stage.level), 10, -4, wide - 20, 38, 25, Ink, TextAnchor.MiddleCenter);
                void One(int[] stocks, float x, string head)
                {
                    var reward = season.Reward(stocks[0]);
                    var prize = Prize(card, new Vector2(0.5f, 1), new Vector2(x, -46), size, reward.items[0], head + "　" + reward.items.Told());
                    if (done) Veil(prize, "✓", new Color(0.5f, 1, 0.45f));
                }
                One(stage.stocks, more ? -size / 2 - 6 : 0, Back("promiseDays", stage.level));
                if (more) One(stage.upgrade, size / 2 + 6, Back("promiseSpecialDays", stage.level));
                if (ready) Push(card, Back("claimReward"), Bottom, new Vector2(0, 8), new Vector2(wide - 28, 54), Look.Main, 26, () => SeasonDo("checkin"));
                else Flowing(Said(card, more ? Back("promiseSpecialDays", stage.level) : season.Reward(stage.stocks[0]).name, 6, -170, wide - 12, 54, 21, more ? Brown : Quiet, TextAnchor.MiddleCenter));
            }, left, own ? LeastOf(5) : 230, own ? null : on);
        }
    }
}
