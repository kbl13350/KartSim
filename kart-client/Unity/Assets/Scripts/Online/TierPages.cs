using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>
    /// 个人竞速等级赛 and 个人道具等级赛 in the place of a list of rooms: the season's board, the queue for eight, the tracks to practise on
    /// (multiplayer/tier-screen.ts). This part is the same for phone and desktop, below is the phone's look; DesktopTier.cs has the other.
    /// </summary>
    public partial class OnlinePages
    {
        private protected sealed class TierState
        {
            public TierSeason season;
            public TierView view;
            /// <summary>The queue's last answer, null while one does not wait.</summary>
            public JObject waiting;
            /// <summary>Whether one still waits is not known.</summary>
            public bool recovering, busy;
            public int epoch;
            /// <summary>The class whose tracks are shown for practice, null without.</summary>
            public int? pool;
            public int top;
            public float poll, change = float.PositiveInfinity;
            public bool Matching => waiting != null || recovering;
        }
        private protected TierState tier = new();
        private protected bool InTier => RoomGames.Tier(mode.gameplay);
        /// <summary>Nothing else can be begun while a match is looked for.</summary>
        private protected bool TierBlocked => InTier && Room == null && (tier.Matching || tier.busy);

        static long Clock => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        long TierNow => tier.view?.board.now ?? Clock;

        private protected void EnterTier()
        {
            if (tier.season?.mode != mode.gameplay) tier = new TierState { season = TierRules.Season(mode.gameplay, Clock) };
            tier.pool = null;
            ReadTier(true);
        }

        /// <summary>The season shown stays until the new board is there.</summary>
        private protected async void ReadTier(bool sync = false)
        {
            var own = tier;
            int mine = ++own.epoch;
            own.busy = true;
            Fresh();
            try
            {
                var view = await server.Tier(own.season.id);
                if (own != tier || mine != own.epoch) return;
                if (view.board?.id != own.season.id || view.board.rows == null || view.prizes?.prizes.ContainsKey(own.season.id) != true) throw new ServerException("INVALID_RESPONSE");
                if (sync && TierRules.Season(mode.gameplay, view.board.now) is var today && today.id != own.season.id) { own.season = today; ReadTier(); return; }
                own.view = view;
                own.change = TierRules.NextChange(own.season, view.board.now) is { } next ? Time.realtimeSinceStartup + (next - view.board.now + 100) / 1000f : float.PositiveInfinity;
                if (view.board.eligible) Tell("赛季奖励可领取，领取后请到奖励箱查看。");
            }
            catch (ServerException refused)
            {
                if (own != tier || mine != own.epoch) return;
                if (own.view != null) own.season = TierRules.Of(own.view.board.id);
                if (refused.EndsLogin) home(); else Tell(TierRules.Tell(refused.Code));
            }
            finally { if (own == tier && mine == own.epoch) { own.busy = false; Fresh(); } }
        }

        private protected void OtherSeason()
        {
            var list = TierRules.Seasons.Where(season => season.mode == mode.gameplay && season.from <= TierNow).ToArray();
            if (tier.busy || list.Length < 2) return;
            tier.season = list[(Array.IndexOf(list, tier.season) + 1) % list.Length];
            ReadTier();
        }
        private protected bool HasOtherSeason => TierRules.Seasons.Any(season => season.mode == mode.gameplay && season.id != tier.view.board.id && season.from <= TierNow);
        private protected string OtherSeasonName => TierRules.Of(tier.view.board.id) is var shown && TierRules.Seasons.Any(season => season.mode == mode.gameplay && season.from > shown.from && season.from <= TierNow) ? "当前赛季" : "上一赛季";

        private protected async void ClaimTier()
        {
            if (tier.busy || tier.Matching || tier.view?.board.eligible != true) return;
            tier.busy = true;
            Fresh();
            bool won = false;
            try { await server.ClaimTier(tier.season.id); won = true; }
            catch (ServerException refused) { Tell(TierRules.Tell(refused.Code)); }
            tier.busy = false;
            if (!won) { Fresh(); return; }
            ReadTier();
            while (tier.busy) await Awaitable.NextFrameAsync();
            if (InTier && Room == null && multi) ShowTierResult();
        }

        // ---- the queue

        private protected async void JoinTier()
        {
            if (tier.busy || tier.Matching || !lobby.Connected || tier.view?.board.open != true) return;
            await QueueTier("tier-join", tier.season.id);
        }

        private protected async void CancelTier() { if (tier.Matching && !tier.busy) await QueueTier("tier-cancel"); }

        async Awaitable QueueTier(string type, int? season = null)
        {
            var own = tier;
            own.epoch++;
            own.busy = true;
            Fresh();
            try { Accept(own, await lobby.Tier(type, season)); }
            catch (LobbyException refused)
            {
                Tell(Lobby.Tell(refused));
                // Whether the queue has heard of it is not known.
                if (type == "tier-cancel" || !refused.Message.All(letter => letter is >= 'A' and <= 'Z' or '_')) (own.recovering, own.poll) = (true, Time.realtimeSinceStartup + 1);
            }
            finally { own.busy = false; Fresh(); }
        }

        void Accept(TierState own, JObject reply)
        {
            if (own != tier || (string)reply["type"] != "tier-queue") return;  // the match is made: the room is there
            own.recovering = false;
            if ((bool)reply["waiting"]) (own.waiting, own.poll) = (reply, Time.realtimeSinceStartup + 1);
            else
            {
                own.waiting = null;
                string code = (string)reply["code"];
                Tell(string.IsNullOrEmpty(code) ? "已取消匹配。" : Lobby.Tell(code));
            }
        }

        /// <summary>Every frame while the page is up.</summary>
        void TickTier()
        {
            if (Time.realtimeSinceStartup >= tier.change && !tier.busy && !tier.Matching && !dialog) { tier.change = float.PositiveInfinity; ReadTier(true); }
            if (!tier.Matching || tier.busy || Time.realtimeSinceStartup < tier.poll) return;
            tier.poll = float.PositiveInfinity;
            PollTier();
        }

        async void PollTier()
        {
            var own = tier;
            int mine = own.epoch;
            try { var reply = await lobby.Tier("tier-status"); if (mine == own.epoch) Accept(own, reply); }
            catch (LobbyException) { if (mine == own.epoch) { Tell("正在恢复匹配状态…"); own.poll = Time.realtimeSinceStartup + 1; } }
            if (own == tier && mine == own.epoch) Fresh();
        }

        /// <summary>The room or the connection has ended the waiting.</summary>
        void ForgetQueue() => (tier.waiting, tier.recovering, tier.busy, tier.epoch) = (null, false, false, tier.epoch + 1);

        // ---- practice

        /// <summary>A race alone, which counts for nothing, and back to this page (timeattack/tier-practice.ts).</summary>
        private protected void PractiseTier(string id)
        {
            if (TierBlocked) return;
            if (Content.Known(id) is not { } known || Content.Track(id) is not { } track) { Tell("当前资源不包含该赛道"); return; }
            menus.RaceTask(new SoloTask { track = track, mode = new SoloMode(SoloMode.Standard, false), Judge = _ => true, Back = _ => { }, aside = true });
        }

        /// <summary>How long one waits, minutes and seconds.</summary>
        private protected string Waited { get { int seconds = (int)((double?)tier.waiting?["elapsedMs"] ?? 0) / 1000; return $"{seconds / 60:00}:{seconds % 60:00}"; } }
        private protected int InQueue => (int?)tier.waiting?["count"] ?? 0;

        // ---- the phone's look

        static Texture2D TierArt(string name) => LocaleArt.Touch("tier/" + name);
        static void Emblem(Transform parent, Vector2 corner, Vector2 at, Vector2 size, string name)
        {
            var image = At("Emblem", parent, corner, at, size).gameObject.AddComponent<UnityEngine.UI.RawImage>();
            (image.texture, image.raycastTarget) = (TierArt(name), false);
            float wide = image.texture.width / size.x, high = image.texture.height / size.y, most = Mathf.Max(wide, high);
            image.rectTransform.sizeDelta = new Vector2(image.texture.width / most, image.texture.height / most);
        }

        private protected virtual void DrawTier()
        {
            if (tier.view is not { } view) { Label(tier.busy ? "正在读取赛季…" : "暂时没有赛季信息", live, Center, new Vector2(Inner / 2, 0), new Vector2(900, 60), 30, TextAnchor.MiddleCenter, Soft); return; }
            var season = TierRules.Of(view.board.id);
            var score = view.board.score;
            var place = Stretch("Tier", live);
            place.offsetMin = new Vector2(Inner, 116); place.offsetMax = new Vector2(-18, -160);
            Canvas.ForceUpdateCanvases();
            float width = place.rect.width, height = place.rect.height, upper = tier.Matching ? height : height * 0.6f;
            RectTransform Card(string name, float x, float y, float wide, float high)
            {
                var card = At(name, place, TopLeft, new Vector2(x, -y), new Vector2(wide, high));
                Round(card, new Color(0.09f, 0.16f, 0.4f, 0.72f), new Color(0.06f, 0.11f, 0.3f, 0.72f), 10);
                return card;
            }
            void Line(Transform card, string text, float y, int px, Color color, float wide, bool bold = false) => Label(text, card, new Vector2(0.5f, 1), new Vector2(0, -y), new Vector2(wide - 16, px * 1.5f), px, TextAnchor.MiddleCenter, color, bold).Fitted();

            float third = (width - 24) / 3;
            var me = Card("Me", 0, 0, third, upper);
            var (grade, title, value) = TierRules.Placement(score);
            if (grade == 0 && score.games > 0) Line(me, title, (upper - 150) / 2 - 10, 40, Color.white, third, true);
            else Emblem(me, new Vector2(0.5f, 1), new Vector2(0, -16), new Vector2(200, upper - 150), grade > 0 ? $"big{TierRules.Class(grade)}{TierRules.Step(grade)}" : "none");
            Line(me, grade > 0 ? title : "定级赛", upper - 118, 30, Soft, third, true);
            Line(me, value, upper - 68, 34, Color.white, third, true);

            var stats = Card("Season", third + 12, 0, third, upper);
            var rows = new[] { ("参赛次数", score.games.ToString()), ("完赛次数", score.finishes.ToString()), ("胜利次数", score.wins.ToString()), ("最高分数", score.peak > 0 ? score.peak + " MP" : "—") };
            for (int i = 0; i < rows.Length; i++)
            {
                float y = 16 + i * (upper - 32) / rows.Length;
                Label(rows[i].Item1, stats, TopLeft, new Vector2(24, -y), new Vector2(190, 56), 26, TextAnchor.MiddleLeft, Soft);
                Label(rows[i].Item2, stats, TopRight, new Vector2(-24, -y), new Vector2(170, 56), 31, TextAnchor.MiddleRight, Color.white, true).Fitted();
            }

            var rank = Card("Rank", 2 * (third + 12), 0, third, upper);
            if (tier.Matching)
            {
                Line(rank, tier.recovering ? "正在恢复匹配状态…" : "正在匹配", 24, 32, Color.white, third, true);
                Line(rank, tier.recovering ? "…" : $"{InQueue} / 8", 84, 58, Gold, third, true);
                Line(rank, Waited, 180, 40, new Color(0.65f, 0.94f, 1), third, true);
                Line(rank, "随机赛道", 246, 25, Soft, third);
                Push(page ? live : live, "取消匹配", BottomRight, new Vector2(-18, 22), new Vector2(300, 80), tier.busy ? Look.Off : Look.Main, 34, CancelTier, true);
                return;
            }
            bool end = view.board.now >= season.until;
            Line(rank, end ? "赛季已结束" : view.board.open ? "开放中" : "暂未开放", 14, 26, view.board.open ? new Color(0.65f, 0.94f, 1) : Soft, third);
            Line(rank, end ? "最终排名" : "预计排名", 64, 26, Soft, third);
            Line(rank, score.rank > 0 ? "#" + score.rank : "—", 104, 58, Color.white, third, true);
            Line(rank, score.rank > 0 ? $"前 {view.Percent}%" : "暂无排名", 194, 26, Soft, third);
            if (HasOtherSeason) Chip(rank, OtherSeasonName + " »", third / 2 - 95, -upper + 68, false, OtherSeason, 190);

            float below = upper + 12, high = height - below - 40;
            var prizes = TierRules.Prizes(view);
            for (int i = 0; i < prizes.Length; i++)
            {
                var card = Card("Prize", i * (third + 12), below, third, high);
                Line(card, $"{GameLanguage.Translate(prizes[i].label)}  {(prizes[i].level is { } level ? GameLanguage.Translate(TierRules.Label(level.grade)) : "—")}", 6, 24, Color.white, third);
                Gifts(card, view.Goods(prizes[i].stock), new Vector2(0.5f, 0), new Vector2(0, 8), third - 16, high - 52);
            }
            Label($"赛季时间  {TierRules.Period(season)}    每日开放  {season.dailyHour}:00 ~ 23:59    奖励领取时间  {TierRules.China(season.reward.from)} ~ {TierRules.China(season.reward.until - 1)}", place, BottomLeft, new Vector2(4, 0), new Vector2(width - 8, 34), 22, TextAnchor.MiddleLeft, Soft).Fitted();

            float x = Inner, wide = Mathf.Min(200, (width - 280) / 4 - 10);
            foreach (var (name, act) in new (string, Action)[] { ("前100名", ShowTierRanks), ("赛道练习", ShowTierTracks), ("我的道具", () => Change(OpenInventory)), ("奖励一览", ShowTierPrizes) })
            {
                Push(live, name, BottomLeft, new Vector2(x, 22), new Vector2(wide, 80), tier.busy ? Look.Off : Look.Second, 28, act);
                x += wide + 10;
            }
            bool may = !tier.busy && (view.board.open || view.board.eligible);
            Push(live, view.board.eligible ? "领取奖励" : "开始匹配", BottomRight, new Vector2(-18, 22), new Vector2(270, 80), may ? Look.Main : Look.Off, 36, view.board.eligible ? ClaimTier : JoinTier, true);
        }

        /// <summary>Things in a row with how many there are.</summary>
        static void Gifts(Transform parent, TierGoods[] goods, Vector2 corner, Vector2 at, float width, float height)
        {
            var row = At("Gifts", parent, corner, at, new Vector2(width, height));
            float step = Mathf.Min(height * 1.2f, width / Mathf.Max(1, goods.Length));
            for (int i = 0; i < goods.Length; i++)
            {
                var one = At("Gift", row, Center, new Vector2((i - (goods.Length - 1) / 2f) * step, 0), new Vector2(step, height));
                string own = $"goods_{goods[i].category}_{goods[i].itemId}";
                var space = new Vector2(step - 8, height - 20);
                if (TierArt(own)) Emblem(one, Center, new Vector2(0, 10), space, own); else ItemPicture.Show(one, Center, new Vector2(0, 10), space, goods[i].category, goods[i].itemId, null);
                Label(goods[i].count > 1 ? "×" + goods[i].count : "", one, Bottom, Vector2.zero, new Vector2(step, 30), 22, TextAnchor.MiddleCenter, Color.white, true).Outlined(Ground, 2);
            }
        }

        /// <summary>A window whose rows can be drawn up and down.</summary>
        RectTransform Rows(string title, int count, float high, Action<RectTransform, int> draw, float top = 0)
        {
            var card = Window(title, Over(shade, shade), new Vector2(1240, 760));
            var view = At("Rows", card, TopLeft, new Vector2(30, -96 - top), new Vector2(1180, 640 - top));
            view.gameObject.AddComponent<UnityEngine.UI.RectMask2D>();
            Shape(view, Color.clear, Color.clear).raycastTarget = true;
            var content = At("Content", view, TopLeft, Vector2.zero, new Vector2(1180, count * high));
            var scroll = view.gameObject.AddComponent<UnityEngine.UI.ScrollRect>();
            (scroll.content, scroll.viewport, scroll.horizontal, scroll.scrollSensitivity) = (content, view, false, 40);
            for (int i = 0; i < count; i++)
            {
                var row = At("Row", content, TopLeft, new Vector2(0, -i * high), new Vector2(1180, high - 8));
                draw(row, i);
            }
            return card;
        }

        static readonly Color rowLight = new(0.93f, 0.96f, 1), rowDark = new(0.86f, 0.91f, 1);

        private protected virtual void ShowTierRanks()
        {
            var view = tier.view;
            var (rows, me) = (view.board.rows, view.board.score);
            var card = Window("前100名玩家排名", Over(shade, shade), new Vector2(1240, 780));
            card.name = "TierRanks";
            float x = 30;
            foreach (var (gameplay, name) in new[] { ("tierSpeed", "竞速"), ("tierItem", "道具") }) x = Chip(card, name, x, -88, mode.gameplay == gameplay, () => OtherRanks(gameplay), 110);
            Label("赛季时间  " + TierRules.Period(TierRules.Of(view.board.id)), card, TopLeft, new Vector2(x + 16, -88), new Vector2(560, 56), 24, TextAnchor.MiddleLeft, Dim).Fitted();
            var field = Field(card, TopRight, new Vector2(-30, -88), new Vector2(330, 56), "请输入车手名称", limit: 24);

            var own = At("Own", card, TopLeft, new Vector2(30, -154), new Vector2(1180, 58));
            Round(own, new Color(1, 0.93f, 0.7f), new Color(1, 0.88f, 0.55f), 6);
            Label("我的排名", own, TopLeft, new Vector2(20, 0), new Vector2(150, 58), 26, TextAnchor.MiddleLeft, Ink, true);
            Label(me.rank > 0 ? $"{me.rank}名   前 {view.Percent}%" : "-名   前 -%", own, TopLeft, new Vector2(180, 0), new Vector2(330, 58), 27, TextAnchor.MiddleLeft, Ink, true).Fitted();
            if (me.peak > 0) Emblem(own, new Vector2(0, 0.5f), new Vector2(560, 0), new Vector2(48, 48), $"grade_{TierRules.Class(TierRules.Grade(me.mp))}");
            Label("等级  " + (me.peak > 0 ? GameLanguage.Translate(TierRules.Label(TierRules.Grade(me.mp))) : "-"), own, TopLeft, new Vector2(620, 0), new Vector2(240, 58), 26, TextAnchor.MiddleLeft, Ink).Fitted();
            Label("分数  " + (me.peak > 0 ? me.mp + " MP" : "-"), own, TopLeft, new Vector2(880, 0), new Vector2(280, 58), 26, TextAnchor.MiddleLeft, SkyDeep, true).Fitted();

            foreach (var (name, at, wide, anchor) in new[] { ("排名", 38f, 70f, TextAnchor.MiddleCenter), ("车手名", 120, 200, TextAnchor.MiddleLeft), ("等级", 336, 170, TextAnchor.MiddleLeft), ("分数", 516, 120, TextAnchor.MiddleLeft), ("最终驾驶卡丁车", 640, 180, TextAnchor.MiddleLeft), ("俱乐部", 830, 130, TextAnchor.MiddleLeft) })
                Label(name, card, TopLeft, new Vector2(at, -214), new Vector2(wide, 38), 22, anchor, Dim).Fitted();

            RectTransform list = null;
            void List(string sought)
            {
                if (list) UnityEngine.Object.Destroy(list.gameObject);
                list = Stretch("List", card);
                var found = Enumerable.Range(0, rows.Length).Where(i => sought == "" || rows[i].name.ToLowerInvariant().Contains(sought)).ToArray();
                if (found.Length == 0) Label(sought == "" ? "暂无排名" : "未找到该车手", list, Center, new Vector2(0, -100), new Vector2(600, 50), 28, TextAnchor.MiddleCenter, Dim);
                else Grid(found.Length, "", 246, 66, (row, i) => Rider(row, rows[found[i]], found[i] + 1), 30, 2000, list, 20);
            }
            field.onValueChanged.AddListener(text => List(text.Trim().ToLowerInvariant()));
            List("");

            void Rider(RectTransform row, TierRider one, int rank)
            {
                int grade = TierRules.Grade(one.mp);
                string kart = one.kart > 0 ? Content.Kart(one.kart)?.title ?? "-" : "-";
                float high = row.sizeDelta.y;
                var (upper, lower) = one.me ? (new Color(1, 0.93f, 0.7f), new Color(1, 0.88f, 0.55f)) : rank % 2 != 0 ? (rowLight, rowLight) : (rowDark, rowDark);
                Round(row, upper, lower, 6);
                Label(rank.ToString(), row, TopLeft, new Vector2(8, 0), new Vector2(70, high), 28, TextAnchor.MiddleCenter, rank <= 3 ? Red : Ink, true);
                Label(one.name, row, TopLeft, new Vector2(90, 0), new Vector2(206, high), 26, TextAnchor.MiddleLeft, Ink).Literal().Fitted().supportRichText = false;
                Emblem(row, new Vector2(0, 0.5f), new Vector2(306, 0), new Vector2(44, 44), $"grade_{TierRules.Class(grade)}");
                Label(TierRules.Label(grade), row, TopLeft, new Vector2(358, 0), new Vector2(120, high), 25, TextAnchor.MiddleLeft, Ink).Fitted();
                Label($"{one.mp} MP", row, TopLeft, new Vector2(486, 0), new Vector2(116, high), 25, TextAnchor.MiddleLeft, SkyDeep).Fitted();
                Label(kart, row, TopLeft, new Vector2(610, 0), new Vector2(182, high), 23, TextAnchor.MiddleLeft, Dim).Fitted();
                Label(string.IsNullOrEmpty(one.club) ? "-" : one.club, row, TopLeft, new Vector2(800, 0), new Vector2(126, high), 23, TextAnchor.MiddleLeft, Dim).Literal().Fitted().supportRichText = false;
                Push(row, "车手信息", new Vector2(1, 0.5f), new Vector2(-128, 0), new Vector2(116, high - 6), Look.Second, 23, () => LookAtRider(one.name, true));
                if (one.kart > 0) Push(row, "赛车信息", new Vector2(1, 0.5f), new Vector2(-6, 0), new Vector2(116, high - 6), Look.Second, 23, () => Upon(() => Warn("赛车信息", TierRules.RiderKart(one.name, kart))));
            }
        }

        /// <summary>The page goes over to the other of the two races, with its ranks open as soon as they are there.</summary>
        async void OtherRanks(string gameplay)
        {
            if (tier.busy || mode.gameplay == gameplay) return;
            Choose(RoomModes.Of(gameplay));
            var there = page;
            while (tier.busy) await Awaitable.NextFrameAsync();
            if (page == there && mode.gameplay == gameplay && !dialog && tier.view != null) ShowTierRanks();
        }

        private protected virtual void ShowTierPrizes()
        {
            var view = tier.view;
            var (levels, ranks) = (view.Table.levels, view.Table.ranks);
            Rows("等级赛奖励一览", levels.Length + ranks.Length, 84, (row, i) =>
            {
                Round(row, i % 2 == 0 ? rowLight : rowDark, i % 2 == 0 ? rowLight : rowDark, 6);
                bool place = i < ranks.Length;
                var level = place ? null : levels[i - ranks.Length];
                if (!place) Emblem(row, new Vector2(0, 0.5f), new Vector2(12, 0), new Vector2(60, 60), $"grade_{TierRules.Class(level.grade)}");
                Label(place ? $"前{ranks[i].rank}名" : TierRules.Label(level.grade), row, TopLeft, new Vector2(84, 0), new Vector2(160, 76), 27, TextAnchor.MiddleLeft, Ink, true).Fitted();
                Label("赛季奖励  " + TierRules.Words(view.Goods(place ? ranks[i].stock : level.stock)) + (place ? "" : "\n达成奖励  " + TierRules.Words(view.Goods(level.reach))), row, TopLeft, new Vector2(250, 0), new Vector2(920, 76), 23, TextAnchor.MiddleLeft, Dim).Fitted();
            });
        }

        private protected virtual void ShowTierTracks() => TierTracks(TierRules.TrackLevel(tier.view.board.score.mp));

        void TierTracks(int level)
        {
            var ids = TierRules.Tracks(mode.gameplay, level);
            const int Columns = 4;
            RectTransform card = null;
            card = Rows($"赛道练习  {ids.Length}", (ids.Length + Columns - 1) / Columns, 226, (row, i) =>
            {
                for (int at = i * Columns; at < Mathf.Min(ids.Length, (i + 1) * Columns); at++)
                {
                    string id = ids[at];
                    var known = Content.Known(id);
                    var one = At("Track", row, TopLeft, new Vector2(at % Columns * 295, 0), new Vector2(285, 218));
                    Clickable(Body(one, Pale, new Color(0.26f, 0.5f, 0.95f)), () => { Close(); PractiseTier(id); });
                    Label(known?.title ?? id, one, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(265, 36), 23, TextAnchor.MiddleCenter, Color.white).Fitted();
                    if (known == null) continue;
                    ItemPicture.ShowCard(one, new Vector2(0.5f, 1), new Vector2(0, -42), new Vector2(273, 136), known.card);
                    Stars(one, BottomLeft, new Vector2(10, 4), 23, known.difficulty);
                }
            }, 70);
            var tabs = At("Classes", card, TopLeft, new Vector2(30, -86), new Vector2(1180, 60));
            float x = 0;
            for (int i = 0; i < TierRules.Classes.Length; i++) { int other = i; x = Chip(tabs, TierRules.Classes[i], x, 0, i == level, () => { Close(); TierTracks(other); }, 186); }
        }

        private protected virtual void ShowTierResult()
        {
            var view = tier.view;
            var score = view.board.score;
            var card = Window(mode.gameplay == "tierSpeed" ? "竞速等级赛结果" : "道具等级赛结果", Over(shade, shade), new Vector2(980, 600));
            void Side(string title, int mp, float x)
            {
                int grade = TierRules.Grade(mp);
                Label(title, card, TopLeft, new Vector2(x, -96), new Vector2(300, 44), 26, TextAnchor.MiddleCenter, Dim);
                Emblem(card, TopLeft, new Vector2(x + 90, -146), new Vector2(120, 120), $"grade_{TierRules.Class(grade)}");
                Label($"{GameLanguage.Translate(TierRules.Label(grade))}\n分数 {mp}", card, TopLeft, new Vector2(x, -270), new Vector2(300, 80), 27, TextAnchor.MiddleCenter, Ink);
            }
            Side("赛季最终等级", score.mp, 30);
            Side("赛季最高等级", score.peak, 340);
            Label($"{score.rank}名\n(前{view.Percent}%)", card, TopLeft, new Vector2(650, -150), new Vector2(300, 110), 32, TextAnchor.MiddleCenter, Ink, true);
            Gifts(card, TierRules.Won(view), BottomLeft, new Vector2(30, 120), 920, 120);
            Label("已获取该奖励，请前往奖励箱确认奖励。", card, Bottom, new Vector2(0, 26), new Vector2(560, 70), 25, TextAnchor.MiddleLeft, Dim);
            Push(card, "确认", BottomRight, new Vector2(-30, 24), new Vector2(230, 84), Look.Main, 34, Close);
        }
    }
}
