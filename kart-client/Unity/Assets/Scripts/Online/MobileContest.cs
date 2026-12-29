using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>竞争排位赛 on a phone: a page of 计时赛 with what DesktopContest has in its windows.</summary>
    public partial class OnlinePages
    {
        int contestSlot;
        string contestGhost;

        static string TitleOf(string id) => Array.Find(Content.Everything, one => one.id == id) is { } track ? TitleOf(track) : id;

        /// <summary>Of the kart that is worn, as far as the shop tells; 0 when only the server knows.</summary>
        int WornEngine => Array.Find(server.Items.Values.ToArray(), item => item.category == Server.KartSlot && item.itemId == Worn(Server.KartSlot))?.engineGrade ?? 0;

        async void ShowContest()
        {
            var from = page;
            if (!server.LoggedIn) { SoloNote(SoloPanel(96, 20), "请登录后参加竞争排位赛"); return; }
            var waits = Label("正在读取竞争排位赛…", page, Center, new Vector2(Inner / 2, 0), new Vector2(600, 60), 27, TextAnchor.MiddleCenter, Soft);
            ContestView view;
            try { view = await server.Contest(); }
            catch (ServerException refused) { if (page == from) waits.text = ContestRefusal(refused); return; }
            if (page != from) return;
            UnityEngine.Object.Destroy(waits.gameObject);
            var (season, week, board) = (view.Season, view.Week, view.board);
            contestSlot = Mathf.Clamp(contestSlot, 0, week.slots.Length - 1);
            var slot = week.slots[contestSlot];
            var best = board.Of(board.week, slot.track);
            var track = Array.Find(Content.Everything, one => one.id == slot.track);
            if (track == null) { SoloNote(SoloPanel(96, 20), "这条赛道还没有开放"); return; }
            SoloCard(track, "本周最佳", ("赛道分数", best != null ? best.points + "分" : "-"), ("纪录", best != null ? $"{ContestView.Clock(best.time)}　{best.record}分" : "-"), ("撞击次数", best != null ? $"{best.crashes} 次　{best.crash}分" : "-"),
                ("加速次数", best != null ? $"{best.boosters} 次　{best.booster}分" : "-"), ("卡丁车", best != null ? Content.Kart(best.kart)?.title ?? best.kart.ToString() : "-"), ("行驶条件", $"驾驶{GameLanguage.Translate(ContestView.Engines[slot.engine])}卡丁车"));

            var about = SoloPanel(96, 0);
            (about.anchorMin, about.offsetMin) = (new Vector2(0, 1), new Vector2(SoloLeft, -96 - 160));
            var total = board.positions[0];
            Label($"{GameLanguage.Translate(season.Title)}　第{board.week}周", about, TopLeft, new Vector2(20, -8), new Vector2(SoloRight - 300, 42), 27, TextAnchor.MiddleLeft, Gold).Fitted();
            Label(season.Dates, about, TopRight, new Vector2(-20, -8), new Vector2(270, 42), 22, TextAnchor.MiddleRight, Soft).Fitted();
            Label(ContestView.Level(total.grade), about, TopLeft, new Vector2(20, -56), new Vector2(170, 90), 46, TextAnchor.MiddleLeft, Color.white, true).Fitted();
            Label($"赛季　{GameLanguage.Translate(total.Place())}　{total.points}分\n本周　{GameLanguage.Translate(board.positions[board.week].Place())}　{view.Points}分", about, TopLeft, new Vector2(196, -56), new Vector2(SoloRight - 216, 90), 25, TextAnchor.MiddleLeft, Color.white).Fitted();

            var panel = SoloPanel(268, 124);
            float step = (page.rect.height - 268 - 124 - 14) / (week.slots.Length + 0.45f);
            for (int i = 0; i < week.slots.Length; i++)
            {
                int which = i;
                var (id, run) = (week.slots[i].track, board.Of(board.week, week.slots[i].track));
                var row = At("Slot", panel, TopLeft, new Vector2(12, -8 - i * step), new Vector2(SoloRight - 24, step - 8));
                var size = row.sizeDelta;
                bool chosen = i == contestSlot;
                Framed(row, chosen ? Yellow : new Color(0.35f, 0.55f, 0.95f, 0.8f), new Color(0.24f, 0.4f, 0.8f, 0.92f), new Color(0.15f, 0.25f, 0.58f, 0.92f), 8, chosen ? 4 : 2);
                Clickable(row.GetComponent<Slant>(), () => { contestSlot = which; SoloAgain(); });
                if (Array.Find(Content.Everything, one => one.id == id) is { } its)
                {
                    ItemPicture.ShowCard(row, TopRight, new Vector2(-8, -8), new Vector2((size.y - 16) * 1.5f, size.y - 16), its.card);
                    Stars(row, TopLeft, new Vector2(18, -48), 22, its.difficulty);
                }
                Label(TitleOf(id), row, TopLeft, new Vector2(18, -6), new Vector2(size.x - size.y * 1.5f - 30, 42), 28, TextAnchor.MiddleLeft, Color.white, true).Fitted();
                Label($"{(run != null ? run.points + "分" : "没有成绩")}　今日 {view.Used(id)}/{week.daily}", row, BottomLeft, new Vector2(18, 6), new Vector2(size.x - size.y * 1.5f - 30, 38), 24, TextAnchor.MiddleLeft, run != null ? Gold : Soft).Fitted();
            }
            Label($"参与额外奖励 {season.bonus}分　已完成 {board.Week(board.week).Length}/{week.slots.Length}", panel, Bottom, new Vector2(0, 6), new Vector2(SoloRight - 40, 36), 23, TextAnchor.MiddleCenter, Soft).Fitted();

            // What is told already comes first; the prizes wait for the next time.
            var news = (dialog ? null : board.awards)?.Where(prize => PlayerPrefs.GetInt(ContestNotice(prize)) == 0).ToArray() ?? Array.Empty<ContestPrize>();
            foreach (var prize in news) PlayerPrefs.SetInt(ContestNotice(prize), 1);
            if (news.Length > 0) SoloSay("竞争排位赛排名奖励", "竞争排位赛排名奖励已发放至奖励箱。\n" + string.Join("\n", news.Take(4).Select(prize => $"{(prize.week > 0 ? $"第{prize.week}周" : "赛季")}　{GameLanguage.Translate(ContestView.Level(prize.grade))}　{GameLanguage.Translate(prize.Place())}")));
            bool ghost = best != null && contestGhost == slot.track;
            SoloButtons(($"开始 {GameLanguage.Translate(view.Price(slot.track).Replace(ContestTitle, ""))}", Look.Main, 360, () =>
            {
                int engine = WornEngine;
                if (!board.open) SoloSay(ContestTitle, view.Closed.Replace('|', '\n'));
                else if (engine > 0 && engine != slot.engine || Worn(Server.KartSlot) == 0) SoloSay(ContestTitle, "请在我的道具中选择符合引擎要求的赛车。");
                else SoloSay(ContestTitle, view.Question(slot.track).Replace('|', '\n'), "确定", () => Run(async () =>
                {
                    try { await StartContest(view, slot.track, ghost, words => { ShowSolo(soloTrack, "contest"); if (words != null) SoloSay(ContestTitle, words); }); }
                    catch (ServerException refused) when (!refused.EndsLogin) { SoloAgain(); SoloSay(ContestTitle, ContestRefusal(refused)); }
                }));
            }), ("详情", Look.Second, 130, () => ContestBoardOf(view, 0)), (best == null ? "幻影 无" : ghost ? "幻影 开" : "幻影 关", best == null ? Look.Off : Look.Second, 150, () => { if (best != null) { contestGhost = ghost ? null : slot.track; SoloAgain(); } }));
        }

        /// <summary>A window with the ranking of the season or the week, the own weeks and what is to be won.</summary>
        void ContestBoardOf(ContestView view, int tab, int leaf = 0, string whose = null, ContestRecord shown = null)
        {
            const int Shown = 8;
            var (season, board) = (view.Season, view.board);
            var card = Window(whose ?? ContestTitle, Over(shade, shade), new Vector2(1080, 700), literalTitle: whose != null);
            var tabs = new[] { "赛季排名", "本周排名", "我的排名信息", "奖励信息", "以往赛季" };
            for (int i = 0; i < tabs.Length; i++)
            {
                int which = i;
                Push(card, tabs[i], TopLeft, new Vector2(20 + i * 210, -84), new Vector2(200, 52), i == tab && whose == null ? Look.Main : Look.Second, 25, () => Turn(which));
            }
            float y = -150;
            RectTransform Line(float high, bool lit = false)
            {
                var row = At("Line", card, TopLeft, new Vector2(20, y), new Vector2(1040, high - 6));
                Round(row, lit ? new Color(1, 0.93f, 0.62f) : new Color(0.86f, 0.91f, 1), lit ? new Color(1, 0.88f, 0.5f) : new Color(0.8f, 0.87f, 0.98f), 8);
                y -= high;
                return row;
            }
            void Cell(RectTransform row, string text, float x, float wide, TextAnchor anchor = TextAnchor.MiddleLeft, int size = 25, bool literal = false) => Label(text, row, TopLeft, new Vector2(x, 0), new Vector2(wide, row.sizeDelta.y), size, anchor, Ink).Literal(literal).Fitted();
            void Turn(int to, int at = 0) => Run(async () =>
            {
                if (to < 2) view = await server.Contest(season.id, to == 0 ? 0 : board.week);
                if (to == 4) foreach (var one in view.catalog.seasons.Where(one => one.until <= season.from)) contestPast[one.id] = (await server.Contest(one.id)).board.positions[0];
                Close();
                ContestBoardOf(view, to, at);
            });

            if (tab < 2)
            {
                if (board.period != (tab == 0 ? 0 : board.week)) { Turn(tab); return; }
                int leaves = Mathf.Max(1, Mathf.CeilToInt((board.ranks?.Length ?? 0) / (float)Shown));
                var mine = board.positions[board.period];
                Label($"我的排名　{GameLanguage.Translate(ContestView.Level(mine.grade))}　{GameLanguage.Translate(mine.Place())}　{mine.points}分", card, BottomLeft, new Vector2(30, 24), new Vector2(660, 60), 26, TextAnchor.MiddleLeft, Quiet).Fitted();
                if (board.ranks is not { Length: > 0 }) Label("还没有排名。", card, Center, Vector2.zero, new Vector2(600, 60), 28, TextAnchor.MiddleCenter, Quiet);
                foreach (var one in (board.ranks ?? Array.Empty<ContestRider>()).Skip(leaf * Shown).Take(Shown))
                {
                    var row = Line(56, one.me);
                    Cell(row, one.rank.ToString(), 0, 70, TextAnchor.MiddleCenter);
                    Cell(row, one.name, 84, 300, literal: true);
                    Cell(row, one.club, 390, 200, size: 22, literal: true);
                    Cell(row, ContestView.Level(one.grade), 596, 110);
                    Cell(row, one.points + "分", 700, 150, TextAnchor.MiddleRight);
                    Clickable(row.GetComponent<Slant>(), () => Run(async () =>
                    {
                        ContestRecord data = one.me ? board : await server.ContestOf(season.id, board.period, one.name);
                        Close();
                        ContestBoardOf(view, 2, 0, one.name, data);
                    }));
                    if (!one.me) Push(row, one.reported ? "已举报" : "举报", TopRight, new Vector2(-6, -4), new Vector2(110, 42), one.reported ? Look.Off : Look.Second, 22, () =>
                    {
                        if (one.reported) return;
                        Close();
                        SoloSay("举报", $"确认举报车手“{one.name}”的竞争排位赛成绩？", "确定", () => Run(async () =>
                        {
                            try { await server.Report(season.id, board.period, one.name); one.reported = true; Tell("已提交举报"); }
                            catch (ServerException refused) when (!refused.EndsLogin) { Tell(ContestRefusal(refused)); }
                        }));
                    });
                }
                Push(card, "上一页", BottomRight, new Vector2(-310, 24), new Vector2(130, 60), leaf > 0 ? Look.Second : Look.Off, 25, () => { if (leaf > 0) { Close(); ContestBoardOf(view, tab, leaf - 1); } });
                Label($"{leaf + 1} / {leaves}", card, BottomRight, new Vector2(-170, 24), new Vector2(130, 60), 26, TextAnchor.MiddleCenter, Ink);
                Push(card, "下一页", BottomRight, new Vector2(-30, 24), new Vector2(130, 60), leaf < leaves - 1 ? Look.Second : Look.Off, 25, () => { if (leaf < leaves - 1) { Close(); ContestBoardOf(view, tab, leaf + 1); } });
            }
            else if (tab == 2)
            {
                shown ??= board;
                foreach (var week in season.weeks)
                {
                    var (at, ahead) = (shown.positions[week.id], week.id > board.week);
                    var row = Line(118, week.id == board.week);
                    Cell(row, $"第{week.id}周", 20, 90);
                    Cell(row, ahead ? "敬请期待" : ContestView.Level(at.grade), 120, 130);
                    if (ahead) continue;
                    Cell(row, at.Place().Replace(" / ", "\n"), 250, 150);
                    Cell(row, at.points + "分", 400, 130);
                    Cell(row, string.Join("\n", week.slots.Select(slot => $"{GameLanguage.Translate(TitleOf(slot.track))}　{shown.Of(week.id, slot.track)?.points ?? 0}分")), 560, 460, size: 23);
                }
                Label("只有完成每周的3个赛道后，该周分数才会反映在赛季排名。", card, Bottom, new Vector2(0, 26), new Vector2(1000, 40), 23, TextAnchor.MiddleCenter, Quiet).Fitted();
            }
            else if (tab == 3)
            {
                var (weekly, whole) = (season.prizes[board.week], season.prizes[0]);
                string Gifts(int[] stocks) => string.Join(GameLanguage.Translate("、"), stocks.Where(view.catalog.rewards.ContainsKey).Select(stock => GameLanguage.Translate(view.catalog.rewards[stock].name)));
                for (int i = 0; i < weekly.Length; i++)
                {
                    var bar = view.catalog.grades[i * 5];
                    var row = Line(80);
                    Cell(row, $"{GameLanguage.Translate(ContestView.Classes[i])}\n{(i > 0 ? $"前{(bar.percent / 100f).ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)}%" : $"第1~{bar.rank}名")}", 20, 130, size: 23);
                    Cell(row, $"本周　{Gifts(weekly[i].stocks)}\n赛季　{Gifts(whole[i].stocks)}", 160, 860, size: 23);
                }
            }
            else
                foreach (var one in view.catalog.seasons.Where(one => one.until <= season.from).Reverse().Take(8))
                {
                    var (at, row) = (contestPast[one.id], Line(60));
                    Cell(row, one.Title, 20, 300);
                    Cell(row, ContestView.Level(at.grade), 340, 200);
                    Cell(row, at.Place(), 560, 440, TextAnchor.MiddleRight);
                }
        }

        readonly System.Collections.Generic.Dictionary<int, ContestPosition> contestPast = new();
    }
}
