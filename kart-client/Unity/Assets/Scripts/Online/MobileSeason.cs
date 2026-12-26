using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>活动 on the phone: a page with a column of the season's events. What they do is the same as in the windows of the computer (DesktopSeason.cs).</summary>
    partial class OnlinePages
    {
        const string EventsTitle = "活动";
        static readonly (string id, string name)[] eventParts =
        {
            ("attend", "签到任务"), ("online", "在线有礼"), ("jackpot", "天降财神"), ("wish", "心愿"), ("promise", "约定"), ("pixel", "像素娃娃机"), ("exchange", "繁荣兑换所"), ("mix", "合成"),
            ("duel", "赛道对决"), ("treasureHunt", "寻宝活动"), ("gacha", "精品道具"), ("bingo", "BINGO2"),
        };
        static readonly Color LitCard = new(1, 0.93f, 0.62f), LitCardDeep = new(1, 0.85f, 0.45f), Done = new(0.22f, 0.66f, 0.25f);

        SeasonDesk season;
        RectTransform seasonPage;
        SeasonView seasonShown;
        Action seasonPaint, seasonTick;
        string eventPart = "attend";
        int waitingGifts;
        GameObject counting;
        /// <summary>Where 赛道对决 and the ranked races lead back to when they were opened from here; null: to the tracks.</summary>
        Action soloFrom;

        SeasonState Mine => season.State;
        SeasonCatalog Events => season.Book;

        // ---- in and out

        /// <summary>Asks for the season and draws a page of it, which is drawn again whenever something has changed.</summary>
        void EnterSeason(Action paint)
        {
            if (NeedsStarter()) return;
            Run(async () =>
            {
                var from = page;
                await SeasonPak.Open();
                if (season != null) season.closed = true;
                var desk = new SeasonDesk(server) { tell = Tell, ask = words => Answer("确认", words, "确定", "取消"), ended = home };
                try { await desk.Pulse(); }
                catch (ServerException refused) when (!refused.EndsLogin) { Tell(SeasonBook.Refusal(refused)); return; }
                if (page != from) return;
                (season, seasonPaint) = (desk, paint);
                desk.changed = SeasonChanged;
                desk.paid = () => { if (page == seasonPage) seasonShown = null; };
                paint();
            });
        }

        /// <summary>Begins a page of the season; `tick` is called each second.</summary>
        void SeasonPage(string title, Action backTo, Action tick = null)
        {
            Begin(title, backTo);
            (seasonPage, seasonShown, seasonTick) = (page, season.View, tick);
            Canvas.ForceUpdateCanvases();
            page.gameObject.AddComponent<SeasonClock>().each = () =>
            {
                if (season.closed || page != seasonPage || !page.gameObject.activeInHierarchy) return;
                SeasonChanged();
                seasonTick?.Invoke();
                if (season.Due && !season.Busy && !dialog) SeasonQuietly(season.Pulse);
            };
        }

        void SeasonChanged() { if (page && page == seasonPage && !dialog && season.View != seasonShown) Again(seasonPaint); }

        async void SeasonQuietly(Func<Awaitable> work)
        {
            try { await work(); }
            catch (ServerException refused) { if (refused.EndsLogin && page == seasonPage) home(); }
        }

        async void SeasonDo(string action, string key = null, int index = 0, string question = null, bool silent = false, Action<SeasonReceipt> done = null, JObject more = null)
        {
            var desk = season;
            if (await desk.Do(SeasonDesk.Action(action, key, index, more), question, silent) is not { } receipt || season != desk || page != seasonPage) return;
            SeasonChanged();
            done?.Invoke(receipt);
        }

        void SoloFrom(Action from, string part)
        {
            soloFrom = from;
            ShowSolo(soloTrack ?? Content.Track("village_R01"), part);
        }

        void OpenEvents(string part = null) => EnterSeason(() =>
        {
            soloFrom = home;
            ShowEvents(part ?? (Events.attend.Open(season.Now) ? eventPart : eventPart == "attend" ? "online" : eventPart));
        });

        void ShowEvents(string part)
        {
            if (part is "treasureHunt" or "gacha" or "bingo") { OpenLuck(part); return; }
            if (part == "duel") { ShowSolo(soloTrack ?? Content.Track("village_R01"), part); return; }
            (eventPart, seasonPaint) = (part, () => ShowEvents(part));
            SeasonPage(EventsTitle, home);
            menus.Sidebar(eventParts, part, id => { soloFrom = () => OpenEvents(); ShowEvents(id); });
            Money(-24);
            switch (part)
            {
                case "attend": AttendPart(); break;
                case "online": OnlinePart(); break;
                case "jackpot": JackpotPart(); break;
                case "wish": WishPart(); break;
                case "promise": PromisePart(); break;
                case "pixel": PixelPart(); break;
                case "exchange": ExchangePart(); break;
                default: MixPart(); break;
            }
        }

        /// <summary>From the first home page on: tells the server that the player is here, on whatever page and in a race, which counts for 在线有礼.
        /// What waits to be taken is told on the pages; in a race nothing is seen of them, so then after it.</summary>
        void CountOnline()
        {
            if (counting || !server.LoggedIn || !server.Me.onboarded) return;
            counting = new GameObject("Season");
            counting.AddComponent<SeasonClock>().Every(30, () =>
            {
                if (server.LoggedIn) SeasonQuietly(async () =>
                {
                    int ready = await server.Beat();
                    if (ready > waitingGifts && !menus.Safe.gameObject.activeInHierarchy) return;
                    if (ready > waitingGifts) Tell("在线奖励已就绪，请点击“在线有礼”领取");
                    waitingGifts = ready;
                });
            });
        }

        /// <summary>Nobody is logged in any more.</summary>
        void StopCounting()
        {
            if (counting) UnityEngine.Object.Destroy(counting);
            (counting, waitingGifts) = (null, 0);
        }

        /// <summary>On the home page: a mark at the buttons behind which something can be taken now.</summary>
        void MarkGifts() => SeasonQuietly(async () =>
        {
            var from = page;
            if (!server.LoggedIn || !server.Me.onboarded) return;
            var found = await server.Season();
            var gifts = SeasonStatus.Of(found, (long)found["account"]["now"]).claimable;
            if (page != from) return;
            foreach (var (name, waits) in new[] { ("签到任务", gifts.Contains("attendance")), ("在线有礼", gifts.Contains("online")), ("通行证", gifts.Contains("pass")), ("活动", gifts.Any(one => one != "pass")) })
                if (waits && page.Find(name) is { } place) Icon("home_badge", place, TopRight, new Vector2(-6, 0), 34).preserveAspect = true;
        });

        // ---- what the parts are made of

        float EventsWide => page.rect.width - Inner - 18;

        RectTransform Panel(float x, float y, float wide, float high)
        {
            var panel = At("Panel", page, TopLeft, new Vector2(x, y), new Vector2(wide, high));
            Round(panel, Dark, DarkBelow, 8);
            return panel;
        }

        static Text Said(Transform on, string words, float x, float y, float wide, float high, int size, Color color, TextAnchor anchor = TextAnchor.MiddleLeft) =>
            Label(Lines(words, true), on, TopLeft, new Vector2(x, y), new Vector2(wide, high), size, anchor, color).Fitted();

        /// <summary>What is much too long for one line goes on in the next, and is smaller only when these are too many; `Fitted` alone never breaks Chinese.</summary>
        static Text Flowing(Text text)
        {
            if (text.preferredWidth < text.rectTransform.sizeDelta.x * 1.2f) return text;
            text.text = text.text.Replace("\n", "　");
            text.resizeTextForBestFit = false;
            while (text.preferredHeight > text.rectTransform.sizeDelta.y && text.fontSize > 12) text.fontSize--;
            return text;
        }

        static RectTransform Gauge(Transform on, float x, float y, float wide, float high, float part)
        {
            var bar = At("Gauge", on, TopLeft, new Vector2(x, y), new Vector2(wide, high));
            Round(bar, new Color(0.05f, 0.1f, 0.25f, 0.9f), new Color(0.05f, 0.1f, 0.25f, 0.9f), high / 2);
            if (part > 0) Round(At("Fill", bar, TopLeft, Vector2.zero, new Vector2(Mathf.Max(high, wide * Mathf.Clamp01(part)), high)), Yellow, YellowDeep, high / 2);
            return bar;
        }

        /// <summary>A thing in a blue frame with how many there are; a press tells what it is.</summary>
        RectTransform Prize(Transform on, Vector2 corner, Vector2 at, float size, SeasonGoods one, string words = null, Action pressed = null)
        {
            var place = At("Prize", on, corner, at, new Vector2(size, size));
            Framed(place, Pale, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8, 2);
            if (one == null) return place;
            Clickable(place.GetComponent<Slant>(), pressed ?? (() => Tell(words ?? new[] { one }.Told())));
            SeasonPak.Goods(place, size * 0.84f, one.category, one.itemId);
            if (one.count > 1) Label("×" + one.count, place, BottomRight, new Vector2(-6, 2), new Vector2(size - 10, size * 0.3f), (int)(size * 0.22f), TextAnchor.LowerRight, Color.white).Outlined(Navy, 1.5f);
            return place;
        }

        static void Veil(RectTransform over, string words, Color color)
        {
            var veil = At("Veil", over, Center, Vector2.zero, over.sizeDelta - new Vector2(4, 4));
            Round(veil, new Color(0.1f, 0.15f, 0.3f, 0.62f), new Color(0.1f, 0.15f, 0.3f, 0.62f), 8).raycastTarget = false;
            Label(words, veil, Center, Vector2.zero, new Vector2(over.sizeDelta.x - 16, 60), words.Length == 1 ? 52 : 30, TextAnchor.MiddleCenter, color).Fitted().Outlined(Navy, 2);
        }

        static void CardGround(RectTransform card, bool lit = false) => Framed(card, lit ? YellowDeep : new Color(0.6f, 0.78f, 1), lit ? LitCard : Color.white, lit ? LitCardDeep : new Color(0.89f, 0.93f, 1), 8, lit ? 4 : 2);

        /// <summary>So wide that a row holds as many cards.</summary>
        float LeastOf(int columns) => Mathf.Floor((EventsWide + 6) / columns);

        // ---- 签到任务

        void AttendPart()
        {
            var (s, t) = (Mine, Events.attend);
            long day = season.View.account.day, distance = s.Of("distance." + day), goal = t.goals.ElementAtOrDefault(Math.Max(0, s.attendance - 1));
            bool came = s.lastVisit >= day, can = !came && t.Open(season.Now) && s.attendance < t.stages.Length, success = goal > 0 && distance >= goal && came;
            int today = Math.Min(t.stages.Length, s.attendance + (came ? 0 : 1));
            float banner = Mathf.Min(760, EventsWide * 0.52f);
            SeasonPak.Show(page, TopLeft, new Vector2(Inner, -96), new Vector2(banner, 134), "attend");
            var panel = Panel(Inner + banner + 14, -96, EventsWide - banner - 14, 134);
            float wide = panel.sizeDelta.x - 36;
            Said(panel, t.Open(season.Now) ? t.Dates : "活动时间 " + t.Dates, 18, -6, wide, 34, 23, Soft);
            Said(panel, success ? "今天的任务完成了，明天签到可再领升级奖励。" : goal == 0 ? SeasonPak.Word("attend.lastDayQuestNotice") : $"多人游戏累计行驶 {goal / 1000.0:0.###} 公里", 18, -40, wide, 44, 26, Color.white);
            if (goal > 0) { Gauge(panel, 18, -96, wide - 200, 18, distance / (float)goal); Said(panel, $"{distance / 1000.0:0.00} / {goal / 1000.0:0.###} km", panel.sizeDelta.x - 190, -86, 172, 38, 23, Gold, TextAnchor.MiddleRight); }

            Grid(t.stages.Length, "", 244, 290, (card, i) =>
            {
                var (stage, number, wideCard) = (t.stages[i], i + 1, card.sizeDelta.x);
                bool claimed = number <= s.attendance, current = number == today;
                long before = i > 0 ? t.goals.ElementAtOrDefault(i - 1) : 0;
                bool upgrade = before > 0 && (number == s.attendance + 1 && s.Of("distance." + s.lastVisit) >= before || s.Has("attendUpgrade." + number));
                CardGround(card, current);
                Said(card, SeasonPak.Word("attend.attendCount", number), 14, -8, wideCard - 28, 38, 26, Ink, TextAnchor.MiddleCenter);
                float size = Mathf.Min(116, (wideCard - 44) / 2);
                void Half(int[] stocks, float x, string caption, bool own, bool lost)
                {
                    var items = season.Goods(stocks).ToArray();
                    var place = Prize(card, TopLeft, new Vector2(x, -50), size, items.FirstOrDefault(), caption + "　" + items.Told());
                    if (own) Veil(place, "已领取", Color.white); else if (lost) Veil(place, "任务失败", new Color(1, 0.6f, 0.55f));
                    Said(card, caption, x - 6, -54 - size, size + 12, 34, 21, Quiet, TextAnchor.MiddleCenter);
                }
                bool two = stage.upgrade is { Length: > 0 } && i > 0;
                Half(stage.stocks, two ? 14 : (wideCard - size) / 2, "签到奖励", claimed, false);
                if (two) Half(stage.upgrade, wideCard - 14 - size, "任务奖励", claimed && upgrade, claimed && !upgrade);
                if (current && can) Push(card, SeasonPak.Word("attend.getAttendReward"), Bottom, new Vector2(0, 10), new Vector2(wideCard - 28, 58), Look.Main, 27, () => SeasonDo("attend"));
                else Said(card, current ? "今天" : claimed ? "" : upgrade ? "升级奖励已解锁" : i > 0 && before > 0 ? $"前一天行驶 {before / 1000.0:0.###} 公里可得任务奖励" : SeasonPak.Word("attend.firstDayNotice"), 10, -card.sizeDelta.y + 64, wideCard - 20, 56, 20, current ? Brown : Quiet, TextAnchor.MiddleCenter);
            }, least: LeastOf(EventsWide > 1500 ? 6 : 5));
        }

        // ---- 在线有礼

        void OnlinePart()
        {
            var (now, day, s) = (season.Now, season.View.account.day, Mine);
            var one = Events.online.FirstOrDefault(part => part.Open(now)) ?? Events.online.FirstOrDefault(part => part.from > now) ?? Events.online[^1];
            s.onlineClaims.TryGetValue(one.id, out int count);
            s.online.TryGetValue(one.id, out long total);
            var reward = season.Reward(one.stocks[0]);
            long until = Math.Min(one.until, day + one.end * 60000L);
            var panel = Panel(Inner, -96, EventsWide, 130);
            float wide = panel.sizeDelta.x;
            Said(panel, one.title, 22, -8, wide * 0.5f, 48, 33, Gold);
            Said(panel, one.Dates, 22, -56, wide * 0.5f, 34, 23, Soft);
            Said(panel, $"每天 {SeasonBook.Clock(one.start)} ~ {SeasonBook.Clock(one.end)}，在线每满 {one.minutes} 分钟可领取 {reward.items.Told()}。", 22, -90, wide - 440, 34, 22, Color.white);
            Said(panel, "总累计", wide - 460, -14, 200, 34, 23, Soft, TextAnchor.MiddleCenter);
            Said(panel, total / 60000 + "分", wide - 460, -50, 200, 62, 44, Color.white, TextAnchor.MiddleCenter);
            Said(panel, "剩余时间", wide - 240, -14, 220, 34, 23, Soft, TextAnchor.MiddleCenter);
            var left = Said(panel, "", wide - 240, -50, 220, 62, 44, Cyan, TextAnchor.MiddleCenter);
            var below = Label("", page, BottomLeft, new Vector2(Inner, 16), new Vector2(EventsWide, 44), 24, TextAnchor.MiddleCenter, Soft);
            void Tick()
            {
                long at = season.Now;
                bool active = one.Open(at), today = active && at >= day + one.start * 60000L && at < until;
                int remaining = (int)Math.Max(0, (until - at + 59999) / 60000);
                left.text = $"{remaining / 60:00}:{remaining % 60:00}";
                below.text = active ? today ? "点击已激活的领取按钮获得奖励，活动期间累计时间不会重置。" : "当前不在累计时段，活动期间可领取已解锁的奖励。" : at < one.from ? "活动尚未开始" : "活动已经结束。";
            }
            seasonTick = Tick;
            Tick();
            int first = count / 10 * 10;
            float high = Mathf.Min(300, (page.rect.height - 240 - 66) / 2);
            Grid(10, "", 240, high, (card, i) =>
            {
                int step = first + i + 1;
                bool claimed = step <= count, ready = !claimed && one.Open(season.Now) && total >= step * (long)one.minutes * 60000, next = ready && step == count + 1;
                CardGround(card, ready);
                float wideCard = card.sizeDelta.x, size = Mathf.Min(wideCard - 60, high - 14 - 130);
                Said(card, one.minutes * step + "分", 10, -6, wideCard - 20, 42, 28, Ink, TextAnchor.MiddleCenter);
                var place = Prize(card, new Vector2(0.5f, 1), new Vector2(0, -50), size, reward.items[0], reward.items.Told());
                if (claimed) Veil(place, "道具已发放", Color.white);
                if (next) Push(card, "领取", Bottom, new Vector2(0, 10), new Vector2(wideCard - 28, 60), Look.Main, 28, () => SeasonDo("online", null, one.id));
                else Said(card, reward.name, 8, -high + 14 + 66, wideCard - 16, 52, 23, Ink, TextAnchor.MiddleCenter);
            }, least: LeastOf(5), under: 60);
        }

        // ---- 天降财神

        void JackpotPart()
        {
            var (j, account) = (Events.jackpot, season.View.account);
            long start = Math.Max(j.from, account.day + j.start * 60000L), end = Math.Min(j.until, account.day + j.end * 60000L);
            float scale = Mathf.Min((EventsWide - 20) / 1014, (page.rect.height - 130) / 562);
            var board = At("Board", page, TopLeft, new Vector2(Inner + (EventsWide - 1014 * scale) / 2, -108 - (page.rect.height - 120 - 562 * scale) / 2), new Vector2(1014, 562));
            board.localScale = new Vector3(scale, scale, 1);
            if (account.jackpot > 0)
            {
                var items = season.Goods(account.jackpot <= j.winners ? j.all.Concat(j.stocks) : j.all).ToArray();
                SeasonPak.Show(board, Center, Vector2.zero, new Vector2(912, 562), "jackpot-won");
                for (int i = 0; i < items.Length; i++) Prize(board, new Vector2(0.5f, 1), new Vector2((i - (items.Length - 1) / 2f) * 190, -178), 150, items[i]);
                Said(board, $"天降财神第 {account.jackpot} 名|{items.Told()}|请在奖励箱中确认。", 157, -360, 700, 110, 25, Navy, TextAnchor.MiddleCenter);
                return;
            }
            SeasonPak.Show(board, Center, Vector2.zero, new Vector2(1014, 562), "jackpot");
            Said(board, "你是幸运儿吗！大奖在等着你哦！", 157, -134, 700, 48, 28, Brown, TextAnchor.MiddleCenter);
            var figures = Enumerable.Range(0, 8).Select(i => Label("0", board, TopLeft, new Vector2(175 + i * 71.75f, -202), new Vector2(71.75f, 70), 48, TextAnchor.MiddleCenter, Gold)).ToArray();
            var words = Label("", board, TopLeft, new Vector2(257, -291), new Vector2(500, 176), 23, TextAnchor.MiddleCenter, Navy).Fitted();
            void Tick()
            {
                long now = season.Now, left = Math.Max(0, ((now < start ? start - now : end - now) + 999) / 1000);
                string status = now >= j.until ? "活动已结束" : account.jackpot == 0 ? now >= end ? "正在开奖" : "今日已参加，等待开奖" : now < start ? "距开始" : "今天未参加", told = left.ToString("00000000");
                for (int i = 0; i < 8; i++) figures[i].text = told[i].ToString();
                words.text = $"{status}{(left > 0 ? "（剩余秒数）" : "")}\n{j.Dates}\n每天 {SeasonBook.Clock(j.start)} ~ {SeasonBook.Clock(j.end)} 期间在线可参加。\n前 {j.winners} 名 {season.Goods(j.stocks).Told()}\n参与奖励 {season.Goods(j.all).Told()}";
            }
            seasonTick = Tick;
            Tick();
        }
    }

    /// <summary>Calls once a second, or after as many seconds as it is told.</summary>
    sealed class SeasonClock : MonoBehaviour
    {
        public Action each;
        float seconds = 1, left = 1;
        public void Every(float time, Action act) => (seconds, left, each) = (time, 0.5f, act);
        void Update() { if ((left -= Time.unscaledDeltaTime) > 0) return; left = seconds; each(); }
    }
}
