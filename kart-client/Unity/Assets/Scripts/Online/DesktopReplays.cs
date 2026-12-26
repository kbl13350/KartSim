using System;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>回放 of the 单人游戏 page (drawReplayList of ui/main-menu-view.ts): the own runs, what the league shows, and the ranking's best ten of a track.</summary>
    sealed partial class DesktopPages
    {
        const string ReplayTitle = "我的回放";
        static readonly (ReplayEntry.From from, string name, string picture, float x, float y)[] replayTabs =
        {
            (ReplayEntry.From.Mine, "我的回放", "replay_my", 128, 209), (ReplayEntry.From.League, "联赛回放", "replay_league", 406, 209), (ReplayEntry.From.Others, "其他回放", "replay_other", 128, 347),
        };

        ReplayEntry.From replayTab;
        readonly int[] replayPage = new int[3];
        ReplayEntry[] replays;
        string replayError;
        Easel replayBoard;
        TrackEntry otherTrack;
        SoloMode otherMode;
        bool forReplays;

        void ShowReplays()
        {
            Open(() => { }, "single");
            TimeArt.Page(page, "replays");
            foreach (var button in Solo.Data.menus["timeattack"].Where(one => !one.key.StartsWith("cats:")))
            {
                // Written down with 计时赛 chosen, so these two come from the original's own tree.
                string name = button.key[(button.key.IndexOf(':') + 1)..];
                var looks = name is "cat_timeAttack" or "cat_replay" ? ReplayArt(name) : null;
                WebParts.Button(page, "›" + button.label, state => looks != null ? "garage/" + looks[name == "cat_replay" ? 2 : state] : WebParts.Looks(Solo.Menu(page, button.picture))(state), button.at[0], button.at[1], button.at[2], button.at[3], MenuPress(button));
            }
            replayBoard = Easel.On(page, "Replays", DrawReplays);
            replayBoard.wheel = (_, way) => TurnReplays(way);
            AskReplays();
            replayBoard.Now();
            if (toast) toast.SetAsLastSibling();
        }

        async void AskReplays()
        {
            var (board, tab) = (replayBoard, replayTab);
            (replays, replayError) = (null, null);
            board.Again();
            if (otherTrack == null) (otherTrack, otherMode) = (Picked, new SoloMode(SoloMode.Ready.speed == SoloMode.Endless ? SoloMode.Endless : SoloMode.Standard, SoloMode.Team));
            var (track, mode) = (otherTrack, otherMode);
            ReplayEntry[] found = Array.Empty<ReplayEntry>();
            string error = null;
            try
            {
                if (tab == ReplayEntry.From.Mine) found = MyReplays();
                else if (!server.LoggedIn) error = tab == ReplayEntry.From.League ? "请先登录后再查看联赛回放。" : "请先登录后再查看其他回放。";
                else found = tab == ReplayEntry.From.League ? await LeagueReplays() : await OtherReplays(track, mode);
            }
            catch (ServerException refused) { error = refused.Message; }
            if (!board || board != replayBoard || tab != replayTab || track != otherTrack || !mode.Equals(otherMode)) return;
            (replays, replayError) = (found, error);
            replayPage[(int)tab] = Mathf.Min(replayPage[(int)tab], LastReplays);
            board.Again();
        }

        int ReplaysShown => replayTab == ReplayEntry.From.Others ? 2 : 3;
        int LastReplays => Mathf.Max(0, ((replays?.Length ?? 0) - 1) / ReplaysShown);

        void TurnReplays(int way)
        {
            ref int at = ref replayPage[(int)replayTab];
            at = Mathf.Clamp(at + way, 0, LastReplays);
            replayBoard.Again();
        }

        /// <summary>What says why something could not be done, and what asks before it is.</summary>
        void ReplaySay(string words, Action yes = null, string no = null) => Inform(ReplayTitle, words, yes, no);

        void DrawReplays(Easel b)
        {
            foreach (var (from, name, picture, x, y) in replayTabs)
            {
                int state = from == replayTab ? 2 : b.StateOf(name);
                b.Art(ReplayArt(picture)[state], x, y);
                b.Press(name, x, y, 272, 134, () => { if (from == replayTab) return; replayTab = from; AskReplays(); });
            }
            void Turn(string name, string picture, float x, int way, bool may)
            {
                b.Art(ReplayArt(picture)[may ? b.StateOf(name) : 3], x, 719, 370, 24);
                b.Press(name, x, 719, 370, 24, () => TurnReplays(way), !may);
            }
            int page = replayPage[(int)replayTab];
            Turn("上一页", "prev", 710, -1, page > 0);
            Turn("下一页", "next", 1088, 1, page < LastReplays);
            Rounded(b, "导入录像 .ksv", 1286, 189, 164, 30, ShowReplayFiles);

            const float left = 709;
            float top = 227;
            if (replayTab == ReplayEntry.From.Others)
            {
                b.Art("ta/replay_list_01", left, top, 750, 128);
                b.Mid("其他回放　排位榜上其他车手的录像", left + 361, top + 15.5f, 20, 0xffffff);
                Column(b, left + 18, top, ("赛道", TitleOf(otherTrack)), ("设置", ReplayEntry.Way(otherMode)));
                void Set(string name, int i, Action pressed) => Rounded(b, name, left + 430 + i * 104, top + 62, 96, 32, pressed);
                Set("选择赛道", 0, () => { (forRoom, forRanking, forReplays, pickItem, pickSpeed) = (false, false, true, true, true); Pick(otherTrack, null); });
                Set("切换速度", 1, () => { otherMode = new SoloMode(otherMode.speed == SoloMode.Standard ? SoloMode.Endless : SoloMode.Standard, otherMode.team); AskReplays(); });
                Set("切换模式", 2, () => { otherMode = new SoloMode(otherMode.speed, !otherMode.team); AskReplays(); });
                top += 132;
            }
            if (replays == null || replays.Length == 0)
            {
                b.Mid(replayError ?? (replays == null ? "读取中…" : replayTab == ReplayEntry.From.Mine ? "还没有回放记录。完成练习计时赛或排位计时赛后，这里会保存你的跑法。"
                    : replayTab == ReplayEntry.From.League ? "管理员还没有发布联赛回放。" : "这个赛道和设置的排位榜上还没有带录像的纪录。"), 1084, top + 30, 16, 0x586981);
                return;
            }
            foreach (var one in replays.Skip(page * ReplaysShown).Take(ReplaysShown))
            {
                string name = "回放：" + one.title;
                b.Art($"ta/replay_list_0{b.StateOf(name) + 1}", left, top, 750, 128);
                b.Mid(b.Short(one.title, 20, 584), left + 300, top + 15.5f, 20, 0xffffff);
                Column(b, left + 18, top, ("车手", one.shownRider ?? one.rider), ("日期 / 时间", one.Date), ("赛道", one.trackTitle));
                Column(b, left + 400, top, ("卡丁车", string.IsNullOrEmpty(one.kart) ? "—" : one.kart), ("记录", RaceNews.Clock(one.ms)), ("设置", one.Settings));
                if (!string.IsNullOrEmpty(one.note)) b.From(b.Short(one.note, 13, 700), left + 18, top + 115, 13, 0x586981);
                b.Press(name, left, top, 750, 128, () => WatchReplay(one, LeaveForReplay, ShowReplays, text => ReplaySay("回放：" + text)));
                Rounded(b, "导出 .ksv", left + 602, top + 3, 108, 25, () => TakeAway(one, Tell));
                if (one.from == ReplayEntry.From.Mine)
                {
                    string delete = "删除回放：" + one.title;
                    b.Art($"ta/btn_replayDelete_{b.StateOf(delete) + 1}", left + 721, top + 2, 26, 26);
                    b.Press(delete, left + 721, top + 2, 26, 26, () => ReplaySay($"要删除这条回放吗？\n{one.trackTitle}　{RaceNews.Clock(one.ms)}", () => { Forget(one); AskReplays(); }, "取消"));
                }
                top += 132;
            }
        }

        void LeaveForReplay() => (view, desk.ToRace, tipsOpen) = ("replays", true, false);

        static string[] ReplayArt(string name) => Array.FindLast(TimeArt.Tree("replayMenu").parts, part => part.name == name && part.series != null).series;

        static void Column(Easel b, float x, float top, params (string caption, string value)[] rows)
        {
            for (int i = 0; i < rows.Length; i++)
            {
                float y = top + 44 + i * 22;
                b.From(rows[i].caption, x, y + 7, 14, 0x586981);
                b.Fill(x + 83, y, 1, 18, 0xaab0be);
                b.From(b.Short(rows[i].value, 14, 270), x + 95, y + 7, 14, 0x2a3750);
            }
        }

        /// <summary>The web client's own blue buttons.</summary>
        static void Rounded(Easel b, string name, float x, float y, float width, float height, Action pressed)
        {
            int color = b.StateOf(name) switch { 1 => 0x3496e6, 2 => 0x106eb4, _ => 0x2481ff };
            const float r = 6;
            var picture = Garage.Art("ta/round");
            float[] from = { 0, r, r + 2, 2 * r + 2 }, across = { x, x + r, x + width - r, x + width }, down = { y, y + r, y + height - r, y + height };
            for (int i = 0; i < 9; i++)
                b.Draw(picture, across[i % 3], down[i / 3], across[i % 3 + 1] - across[i % 3], down[i / 3 + 1] - down[i / 3], new Rect(from[i % 3], from[i / 3], from[i % 3 + 1] - from[i % 3], from[i / 3 + 1] - from[i / 3]), 1, color);
            b.Mid(name, x + width / 2, y + height / 2, 15, 0xffffff);
            b.Press(name, x, y, width, height, pressed);
        }

        // ---- files

        int fileRow;

        /// <summary>The files in the folder: to be watched once, or to be raced against as the own ghost.</summary>
        void ShowReplayFiles()
        {
            var files = ReplayFiles.All;
            fileRow = 0;
            var window = OpenWindow(Shut);
            WebUi.Fill(window, 0, 0, 1600, 900, new Color(0, 0, 0, 0.392f), true);
            var board = Easel.On(window, "Files", b =>
            {
                const int shown = 8;
                b.Frame("CaptionDialog", 0, 440, 180, 720, 500);
                b.Mid("导入录像 .ksv", 800, 206, 20, 0xffffff);
                b.Fill(447, 220, 706, 452, 0xffffff);
                b.From(ReplayFiles.Shows ? "把 .ksv 放进回放文件夹，再从这里选。" : "把 .ksv 放进游戏的 replays 文件夹，再从这里选。", 466, 244, 14, 0x586981);
                if (ReplayFiles.Shows) Rounded(b, "打开文件夹", 1020, 229, 116, 30, ReplayFiles.Show);
                if (files.Length == 0) b.Mid("文件夹里还没有 .ksv 录像。", 800, 430, 16, 0x586981);
                for (int i = 0; i < Mathf.Min(shown, files.Length - fileRow); i++)
                {
                    var file = files[fileRow + i];
                    float y = 270 + i * 44;
                    b.Fill(466, y, 654, 40, 0xf0f4fa);
                    b.From(b.Short(file.Name, 14, 420), 478, y + 20, 14, 0x2a3750);
                    void Take(bool keep) => BringIn(file, keep, LeaveForReplay, ShowReplays, (track, mode) => { Shut(); TakeGhost(track, mode); }, text => { Shut(); ReplaySay(text); });
                    Rounded(b, "观看", 922, y + 6, 88, 28, () => Take(false));
                    Rounded(b, "作为影子", 1020, y + 6, 92, 28, () => Take(true));
                }
                b.Bar("条", 1126, 270, 12, shown * 44 - 4, files.Length, shown, fileRow, row => { fileRow = row; b.Again(); });
                Rounded(b, "刷新", 664, 632, 130, 32, ShowReplayFiles);
                Rounded(b, "关闭", 806, 632, 130, 32, Shut);
            });
            board.wheel = (_, way) => { fileRow = Mathf.Clamp(fileRow + way, 0, Mathf.Max(0, files.Length - 8)); board.Again(); };
            board.Now();
        }

        /// <summary>The ready page on the track and in the way of a ghost that was brought in.</summary>
        void TakeGhost(TrackEntry track, SoloMode mode)
        {
            (chance, picked, SoloGhost.Wanted) = (null, track, true);
            (SoloMode.Team, SoloMode.Version) = (mode.team, mode.version);
            if (mode.speed is SoloMode.Standard or SoloMode.Endless) (SoloMode.Switch, SoloMode.Setting) = (mode.speed, SoloMode.Standard); else SoloMode.Setting = mode.speed;
            Go("ready");
        }
    }
}
