using System;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>排位计时赛 (ui/ranking-ready-window.ts and timeattack/ready-ranking.ts of the web client): a track's best runs, and a paid run for them.</summary>
    sealed partial class DesktopPages
    {
        const string RankedTitle = "排位计时赛";
        /// <summary>The window's own track and way, kept until the game is closed; both begin with the ready page's.</summary>
        TrackEntry rankTrack;
        SoloMode rankMode;
        bool rankGhost, forRanking;
        Ranking ranking;
        string rankTold;
        /// <summary>What changes over the window's picture and the kart, and a question over that.</summary>
        RectTransform rankLive, rankBox;

        void OpenRanking()
        {
            if (rankTrack == null) (rankTrack, rankMode, rankGhost) = (Picked, new SoloMode(SoloMode.Ready.speed == SoloMode.Endless ? SoloMode.Endless : SoloMode.Standard, SoloMode.Team), SoloGhost.Wanted);
            forRanking = false;
            var window = OpenWindow(Shut);
            window.gameObject.AddComponent<WebKeys>().Set(code => { if (code is 28 or 156 or 63 && !rankBox) StartRanked(); });
            WebUi.Fill(window, 0, 0, 1600, 900, new Color(0, 0, 0, 0.392f), true);
            var over = Raised(window);
            TimeArt.Page(over, "ranking");
            KartStage.Show(over, 350, 115, 500, 450, 29.05f, 5.55f, 4.373f, 0.8f, true, 45.83f, -0.2f);
            rankLive = WebUi.Box("Live", over, 0, 0, 1600, 900);
            AskRanking();
        }

        async void AskRanking()
        {
            var (track, mode, live) = (rankTrack, rankMode, rankLive);
            (rankTold, ranking) = ("正在读取赛道排名…", null);
            ShowRanking();
            Ranking found = null;
            string told = null;
            try
            {
                found = await server.RankingOf(track.id, mode);
                if (found.rows is not { Length: > 0 }) told = "该赛道还没有排位纪录。";
            }
            catch (ServerException refused) { told = refused.Message; }
            if (!live || track != rankTrack || !mode.Equals(rankMode)) return;
            (ranking, rankTold) = (found, told);
            ShowRanking();
        }

        void ShowRanking()
        {
            var over = rankLive;
            WebParts.Clear(over);
            if (!ItemPicture.ShowCut(over, 155, 613, 348, 202, rankTrack.card, true)) NoCard(over, rankTrack, 155, 613, 348, 202);
            string title = (rankTrack.reverse ? "[反]" : "") + rankTrack.title;
            WebParts.Word(over, title, 194, 805, 16, 0xffffff, apart: 2).Rimmed(1);

            void Value(string text, float line) => WebParts.Word(over, text, 838.5f, line, 14, 0x546481, TextAnchor.MiddleRight);
            Value(ranking?.ranked is { bestMs: > 0 } best ? Clock(best.bestMs) : "??:??:??", 672);
            Value($"{(rankMode.speed == SoloMode.Standard ? "标准速度" : "无限")} / {(rankMode.team ? "组队赛" : "个人赛")}", 716);
            if (ranking?.ranked is { bestMs: > 0 } run) Value(run.kart?.name ?? "", 758);
            Value(title, 800);

            void Way(string icon, float y, string left, string right, float leftX, float rightX, bool first, Action other)
            {
                WebUi.Draw(over, "solo/ready-" + icon, 858, y - 16, 71, 52);
                void Half(string name, string side, float x, float wordX, bool stands)
                {
                    string look = "solo/ready-" + side;
                    var ground = WebUi.Draw(over, look + (stands ? 3 : 0), x, y, 65, 22);
                    var word = WebParts.Word(over, name, wordX, y + 17, 14, Unchosen);
                    if (!stands) WebParts.Stated(over, name, x, y, 65, 22, other, state => (ground.texture, word.color) = (WebUi.Picture(look + state), state == 1 ? Color.white : WebUi.Hex(Unchosen)));
                }
                Half(left, "left", 1037, leftX, first);
                Half(right, "right", 1104, rightX, !first);
            }
            void Change(int speed, bool team) { rankMode = new SoloMode(speed, team); AskRanking(); }
            Way("speed" + rankMode.speed, 664, "标准速度", "无限", 1041, 1122, rankMode.speed == SoloMode.Standard, () => Change(rankMode.speed == SoloMode.Standard ? SoloMode.Endless : SoloMode.Standard, rankMode.team));
            Way(rankMode.team ? "mode1" : "mode0", 721, "个人赛", "组队赛", 1048, 1115, !rankMode.team, () => Change(rankMode.speed, !rankMode.team));
            if (SoloGhost.Kept(rankMode.Key(rankTrack.id))) Way("ghost" + (rankGhost ? 1 : 2), 778, "ON", "OFF", 1058, 1122, rankGhost, () => { rankGhost = !rankGhost; ShowRanking(); });
            else
            {
                WebUi.Draw(over, "solo/ready-ghost" + (rankGhost ? 1 : 2), 858, 762, 71, 52);
                WebParts.Word(over, "无纪录", 1082, 794, 14, 0xffffff);
            }

            Func<int, string> Three(string name) => state => $"garage/ta/{name}_{state + 1}@zz";
            WebParts.Button(over, "开始", Three("btn_singleStart2"), 1203, 608, 248, 66, StartRanked);
            WebParts.Word(over, $"{ranking?.fee ?? 500} 金币", 1348, 663, 14, 0xffffff, TextAnchor.MiddleCenter);
            WebParts.Button(over, "我的物品", Three("contest_btn_myItem"), 1203, 681, 248, 66, OpenInventory);
            WebParts.Button(over, "选择赛道", state => $"solo/ready-tracks{state}", 1203, 755, 248, 66, () =>
            {
                (forRoom, forRanking, forReplays, pickItem, pickSpeed) = (false, true, false, true, true);
                Pick(rankTrack, null);
            });
            WebParts.Button(over, "Close", state => "solo/close" + state, 1428, 56, 26, 26, Shut);

            if (rankTold != null) WebUi.Say(over, rankTold, 991, 186, 458, 24, 16, Pale, TextAnchor.MiddleCenter);
            for (int i = 0; i < Math.Min(10, ranking?.rows?.Length ?? 0); i++)
            {
                var row = ranking.rows[i];
                float y = 193 + 42 * i;
                int ink = row.self ? 0xffe248 : 0xffffff;
                WebParts.Word(over, row.rank.ToString(), 1016.4f, y, 14, ink, TextAnchor.MiddleCenter);
                WebParts.Word(over, row.nickname, 1053, y, 14, ink).Literal();
                WebParts.Word(over, row.kartName, 1201, y, 14, ink);
                WebParts.Word(over, Clock(row.bestMs), 1402.4f, y, 14, ink, TextAnchor.MiddleCenter);
                if (row.hasReplay) WebUi.Press(over, $"观看 {row.nickname} 的录像", 991, 166 + 42 * i, 458, 42, () => WatchReplay(RankedReplay(rankTrack, rankMode, row), () => (view, desk.ToRace, tipsOpen) = ("timeattack", true, false), OpenRanking, text => RankSay("回放：" + text)));
            }
        }

        /// <summary>The messenger's window over the ranking, which stays.</summary>
        void RankSay(string words, Action yes = null)
        {
            if (rankBox) UnityEngine.Object.Destroy(rankBox.gameObject);
            var box = rankBox = WebUi.Box("Box", dialog, 0, 0, 1600, 900);
            void Leave() => UnityEngine.Object.Destroy(box.gameObject);
            Workshop.Box(box, RankedTitle, words, 0, 27, null, 0, 900, "确定", yes == null ? null : "取消", () => { Leave(); yes?.Invoke(); }, Leave);
        }

        void StartRanked()
        {
            if (desk.ToRace) return;
            RankSay($"进行排位计时赛需要{ranking?.fee ?? 500}金币，确定要进行吗？", () => Run(async () =>
            {
                var (track, mode, request) = (rankTrack, rankMode, Guid.NewGuid().ToString());
                try { await server.EnterRanked(track.id, mode, request); }
                catch (ServerException refused) when (!refused.EndsLogin) { RankSay("排位计时赛：" + RankedWords(refused)); return; }
                (view, desk.ToRace, tipsOpen) = ("timeattack", true, false);
                menus.RaceTask(RankedTask(track, mode, rankGhost, request, text => { OpenRanking(); RankSay(text); }));
            }));
        }
    }

    public partial class OnlinePages
    {
        private protected static string RankedWords(ServerException refused) => refused.Code == "INSUFFICIENT_FUNDS" ? "金币不足，无法进行排位计时赛。" : refused.Message;

        /// <summary>A paid run for the ranking: it counts as an own run, too, and its recording is handed in with it.</summary>
        private protected SoloTask RankedTask(TrackEntry track, SoloMode mode, bool ghost, string request, Action<string> tell)
        {
            SettledRace settled = null;
            bool ended = false;
            string kart = Content.Kart(Outfit.kart)?.title;
            return new SoloTask
            {
                track = track, mode = mode,
                Rivals = async address => ghost && SoloGhost.Recording(mode.Key(track.id)) is { } best ? await SoloGhost.Of(best, address) : Array.Empty<SoloGhost>(),
                Line = async (outcome, run) =>
                {
                    try { settled = await HandIn(new RankedRun { requestId = request, mode = "ranked", replay = Convert.ToBase64String(run.Write()) }, track.id, mode, outcome, kart); }
                    finally { ended = true; }
                },
                Back = async outcome =>
                {
                    if (!outcome.finished) { tell("没有完成比赛，本次排位成绩不计。"); return; }
                    while (!ended) await Awaitable.NextFrameAsync();
                    string time = RaceNews.Clock(outcome.ms);
                    tell(settled == null || settled.modeBestMs == 0 ? $"用时 {time}，成绩未能上传到赛道排名。"
                        : settled.modeNewRecord ? $"新的排位纪录 {time}！当前排名第 {settled.rank} 名{(settled.topTen ? "，录像已保存到赛道排名。" : "。")}"
                        : $"用时 {time}，没有刷新排位纪录（{RaceNews.Clock(settled.modeBestMs)}），当前排名第 {settled.rank} 名。");
                },
            };
        }
    }
}
