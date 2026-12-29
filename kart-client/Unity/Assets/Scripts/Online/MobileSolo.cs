using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>计时赛 on a phone: practice in every way with its goals, 赛道对决, 排位计时赛 and 回放, as DesktopSolo, DesktopDuel, DesktopRanking and DesktopReplays have them.</summary>
    public partial class OnlinePages
    {
        static readonly (string id, string name)[] soloParts = { ("practice", "练习"), ("duel", "赛道对决"), ("ranking", "排位赛"), ("contest", "竞争排位"), ("formula", FormulaCup.Title), ("license", License.Title), ("story", Story.Title), ("replays", "回放") };
        /// <summary>The levels of the web client's settings (tools/webui_solo.py has them from there).</summary>
        static readonly (string version, (int speed, string name)[] speeds)[] soloSpeeds =
        {
            (SoloMode.Now, new[] { (7, "标准速度"), (4, "无限"), (6, "真·无限"), (3, "慢速S0"), (0, "普通S1"), (1, "快速S2"), (2, "高速S3") }),
            ("国服复古", new[] { (0, "新手"), (1, "初级"), (2, "L3"), (3, "L2"), (4, "L1"), (5, "Pro") }),
            (SoloMode.Old, new[] { (0, "新手"), (1, "初级"), (2, "L3"), (3, "L2"), (4, "L1"), (5, "Pro") }),
        };
        static readonly Color Quiet = new(0.4f, 0.47f, 0.68f), Dark = new(0.08f, 0.14f, 0.34f, 0.82f), DarkBelow = new(0.1f, 0.24f, 0.5f, 0.86f);

        string soloPart = "practice";
        /// <summary>The track of the page; the duel has its own.</summary>
        TrackEntry soloTrack;
        /// <summary>The way that is ranked, of which only four are; and of the recordings looked at.</summary>
        SoloMode rankedMode = new(SoloMode.Standard, false), othersMode = new(SoloMode.Standard, false);
        ReplayEntry.From replaysFrom;
        int stageChosen, stageLate;
        Goal[] soloGoals;

        /// <summary>`again`: only something on the page has changed.</summary>
        void ShowSolo(TrackEntry track, string part = null, bool again = false)
        {
            (soloTrack, soloPart) = (track, part ?? soloPart);
            Begin("计时赛", soloFrom ?? ShowTracks);
            menus.Sidebar(soloParts, soloPart, id => { if (id == "replays") replaysFrom = ReplayEntry.From.Mine; ShowSolo(soloTrack, id); });
            Canvas.ForceUpdateCanvases();
            switch (soloPart)
            {
                case "duel": ShowDuels(!again); break;
                case "ranking": ShowRanked(); break;
                case "contest": ShowContest(); break;
                case "formula": ShowFormula(); break;
                case "license": ShowSchool(); break;
                case "story": ShowStories(); break;
                case "replays": ShowRuns(); break;
                default: ShowPractice(); break;
            }
        }

        void SoloAgain() => ShowSolo(soloTrack, again: true);

        // ---- the parts of the pages

        float SoloLeft => Inner + SoloWide + 20;
        float SoloWide => Mathf.Min(440, (page.rect.width - Inner - 18) * 0.38f);
        float SoloRight => page.rect.width - SoloLeft - 18;

        /// <summary>The track at the left, and under it what stands about it.</summary>
        void SoloCard(TrackEntry track, string head, params (string caption, string value)[] lines)
        {
            float wide = SoloWide, high = wide * 0.7f;
            var card = At("Track", page, TopLeft, new Vector2(Inner, -96), new Vector2(wide, high));
            Framed(card, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
            ItemPicture.ShowCard(card, new Vector2(0.5f, 1), new Vector2(0, -5), new Vector2(wide - 10, high - 54), track.card);
            Label(TitleOf(track), card, Bottom, new Vector2(0, 3), new Vector2(wide - 24, 46), 28, TextAnchor.MiddleCenter, Color.white).Fitted();
            Stars(card, TopLeft, new Vector2(14, -8), 26, track.difficulty);
            var sheet = Menus.Sheet(page, head, TopLeft, new Vector2(Inner, -110 - high), new Vector2(wide, 74 + 42 * lines.Length));
            for (int i = 0; i < lines.Length; i++)
            {
                Label(lines[i].caption, sheet, TopLeft, new Vector2(22, -62 - 42 * i), new Vector2(120, 40), 24, TextAnchor.MiddleLeft, Quiet);
                Label(lines[i].value, sheet, TopLeft, new Vector2(140, -62 - 42 * i), new Vector2(wide - 160, 40), 26, TextAnchor.MiddleRight, Ink).Fitted();
            }
        }

        RectTransform SoloPanel(float top, float bottom)
        {
            var panel = Stretch("Panel", page);
            (panel.anchorMin, panel.offsetMin, panel.offsetMax) = (Vector2.zero, new Vector2(SoloLeft, bottom), new Vector2(-18, -top));
            Round(panel, Dark, DarkBelow, 10).raycastTarget = true;
            return panel;
        }

        /// <summary>A line of choices; the one that stands is bright.</summary>
        void Choice(RectTransform panel, float y, string caption, params (string name, bool on, Action act)[] choices)
        {
            Label(caption, panel, TopLeft, new Vector2(20, -y), new Vector2(130, 58), 26, TextAnchor.MiddleLeft, Soft);
            float space = SoloRight - 160, wide = Mathf.Min(190, (space - 16) / choices.Length - 8);
            for (int i = 0; i < choices.Length; i++)
            {
                var (name, on, act) = choices[i];
                Push(panel, name, TopLeft, new Vector2(152 + i * (wide + 8), -y - 2), new Vector2(wide, 54), on ? Look.Main : act == null ? Look.Off : Look.Second, 25, () => { act?.Invoke(); });
            }
        }

        void SoloButtons(params (string name, Look look, float wide, Action act)[] buttons)
        {
            float x = 18;
            foreach (var (name, look, wide, act) in buttons)
            {
                Push(page, name, BottomRight, new Vector2(-x, 20), new Vector2(wide, 86), look, look == Look.Main ? 38 : 30, act, look == Look.Main);
                x += wide + 12;
            }
        }

        void SoloNote(RectTransform panel, string text) => Label(text, panel, Center, Vector2.zero, new Vector2(SoloRight - 40, 90), 27, TextAnchor.MiddleCenter, Soft).Fitted();

        /// <summary>Says something, or asks when there is a `yes`.</summary>
        void SoloSay(string title, string words, string yes = null, Action act = null)
        {
            var lines = InLines(words, 29, 788);
            var card = Window(title, Over(shade, shade), new Vector2(860, 240 + 44 * lines.Count));
            Label(string.Join("\n", lines), card, TopLeft, new Vector2(36, -88), new Vector2(788, 44 * lines.Count + 20), 29, TextAnchor.MiddleCenter, Ink);
            if (yes == null) { Push(card, "确定", Bottom, new Vector2(0, 26), new Vector2(280, 88), Look.Main, 34, Close); return; }
            Push(card, "取消", Bottom, new Vector2(-160, 26), new Vector2(280, 88), Look.Second, 34, Close);
            Push(card, yes, Bottom, new Vector2(160, 26), new Vector2(280, 88), Look.Main, 34, () => { Close(); act(); });
        }

        // ---- practice

        void ShowPractice()
        {
            var (track, mode) = (soloTrack, SoloMode.Ready);
            int best = menus.Best(track.id);
            var run = best > 0 ? Records.Run(mode.Key(track.id)) : default;
            SoloCard(track, "目前记录", ("行驶设定", mode.Label), ("最高纪录", best > 0 ? RaceNews.Clock(best) : "还没有"), ("卡丁车", run.kart ?? ""),
                ("撞击次数", best > 0 ? $"{run.crashes} 回" : ""), ("加速次数", best > 0 ? $"{run.boosters} 回" : ""), ("资源", Content.Here(track) ? "已经在本机" : $"开始时下载 {Megabytes(track)}"));
            var ways = SoloPanel(96, 0);
            (ways.anchorMin, ways.offsetMin) = (new Vector2(0, 1), new Vector2(SoloLeft, -96 - 206));
            void Set(Action act) { act(); SoloAgain(); }
            string name = soloSpeeds.First(one => one.version == mode.version).speeds.First(one => one.speed == mode.speed).name;
            Choice(ways, 10, "速度", ("标准速度", mode.version == SoloMode.Now && mode.speed == SoloMode.Standard, () => Set(() => Drive(SoloMode.Now, SoloMode.Standard))),
                ("无限", mode.version == SoloMode.Now && mode.speed == SoloMode.Endless, () => Set(() => Drive(SoloMode.Now, SoloMode.Endless))),
                (SoloMode.Switches ? "更多速度" : name, !SoloMode.Switches, ShowSpeeds));
            Choice(ways, 74, "加速模式", ("个人赛", !SoloMode.Team, () => Set(() => SoloMode.Team = false)), ("组队赛", SoloMode.Team, () => Set(() => SoloMode.Team = true)));
            if (best > 0 && SoloGhost.Kept(mode.Key(track.id))) Choice(ways, 138, "我的幻影", ("开", SoloGhost.Wanted, () => Set(() => SoloGhost.Wanted = true)), ("关", !SoloGhost.Wanted, () => Set(() => SoloGhost.Wanted = false)));
            else Choice(ways, 138, "我的幻影", ("无纪录", false, null));

            bool starred = server.IsFavorite(track);
            var buttons = new List<(string, Look, float, Action)> { ("开始比赛", Look.Main, 266, () => menus.RaceOn?.Invoke(track)), ("选择赛道", Look.Second, 170, ShowTracks) };
            if (server.LoggedIn && track.favoriteTheme >= 0) buttons.Add((starred ? "取消收藏" : "收藏", Look.Second, 150, () => Run(async () =>
            {
                await server.Favorite(track, !starred);
                SoloAgain();
                Tell(starred ? "已取消收藏" : "已收藏，网页版也能看到");
            })));
            SoloButtons(buttons.ToArray());
            ShowSoloGoals(track, SoloPanel(314, 124));
        }

        static void Drive(string version, int speed)
        {
            SoloMode.Version = version;
            bool switched = version == SoloMode.Now && speed is SoloMode.Standard or SoloMode.Endless;
            if (switched) SoloMode.Switch = speed;
            SoloMode.Setting = switched ? SoloMode.Standard : speed;
        }

        void ShowSpeeds()
        {
            var card = Window("选择速度", Over(shade, shade), new Vector2(900, 560));
            float y = -92;
            foreach (var (version, speeds) in soloSpeeds)
            {
                Label(version, card, TopLeft, new Vector2(30, y), new Vector2(300, 40), 27, TextAnchor.MiddleLeft, Quiet);
                for (int i = 0; i < speeds.Length; i++)
                {
                    var (speed, name) = speeds[i];
                    var ready = SoloMode.Ready;
                    Push(card, name, TopLeft, new Vector2(30 + i % 6 * 141, y - 44 - i / 6 * 62), new Vector2(133, 56), ready.version == version && ready.speed == speed ? Look.Main : Look.Second, 24, () => { Drive(version, speed); SoloAgain(); });
                }
                y -= 44 + (speeds.Length + 5) / 6 * 62 + 12;
            }
        }

        async void ShowSoloGoals(TrackEntry track, RectTransform panel)
        {
            if (!server.LoggedIn) { SoloNote(panel, "登录后可查看练习目标与赛道对决。"); return; }
            var waits = Label("正在读取练习目标…", panel, Center, Vector2.zero, new Vector2(500, 60), 27, TextAnchor.MiddleCenter, Soft);
            try { soloGoals = await server.GoalsOf(track.id); }
            catch (ServerException refused) { if (panel) waits.text = refused.Message; return; }
            if (!panel) return;
            UnityEngine.Object.Destroy(waits.gameObject);
            Fill();

            void Fill()
            {
                foreach (Transform old in panel) UnityEngine.Object.Destroy(old.gameObject);
                if (soloGoals.Length == 0) { SoloNote(panel, "该赛道没有练习目标。"); return; }
                float step = Mathf.Min(116, (panel.rect.height - 12) / soloGoals.Length);
                for (int i = 0; i < soloGoals.Length; i++) Row(soloGoals[i], At("Goal", panel, TopLeft, new Vector2(12, -8 - i * step), new Vector2(SoloRight - 24, step - 8)));
            }
            void Row(Goal goal, RectTransform row)
            {
                var stage = goal.stages[Mathf.Clamp(goal.current, 1, goal.stages.Length) - 1];
                var size = row.sizeDelta;
                Round(row, new Color(0.2f, 0.34f, 0.7f, 0.9f), new Color(0.14f, 0.24f, 0.56f, 0.9f), 8);
                Label(goal.type == "crash" ? goal.title.Replace("%s", stage.requirement.ToString()) : goal.title, row, TopLeft, new Vector2(16, -4), new Vector2(size.x - 250, 38), 26, TextAnchor.MiddleLeft, Color.white).Fitted();
                Label(goal.hidden ? $"{RaceNews.Clock(stage.requirement)} 以内完成" : $"{stage.stage}阶段   {Math.Min(stage.value, stage.count)} / {stage.count}", row, BottomLeft, new Vector2(16, 6), new Vector2(size.x - 250, 36), 24, TextAnchor.MiddleLeft, goal.hidden ? Gold : Soft);
                if (stage.rewards is { Length: > 0 }) Prize(row, stage.rewards[0], new Vector2(-8, 0), size.y - 8);
                if (goal.stages.All(one => one.claimed)) Label("已完成", row, new Vector2(1, 0.5f), new Vector2(-size.y - 16, 0), new Vector2(130, 44), 26, TextAnchor.MiddleRight, Gold, true);
                if (!stage.cleared || stage.claimed) return;
                string request = Guid.NewGuid().ToString();
                Push(row, "领取", new Vector2(1, 0.5f), new Vector2(-size.y - 16, 0), new Vector2(130, 56), Look.Main, 27, () => Run(async () =>
                {
                    try { soloGoals = await server.ClaimGoal(track.id, goal.index, stage.stage, request); }
                    catch (ServerException refused) when (!refused.EndsLogin) { Tell("领取失败：" + refused.Message); return; }
                    if (panel) Fill();
                    Tell("已领取练习目标奖励，请到奖励箱查收。");
                }));
            }
        }

        /// <summary>What a goal or a stage gives, at the right of its row.</summary>
        static void Prize(RectTransform row, GoalReward gift, Vector2 at, float side)
        {
            var place = At("Prize", row, new Vector2(1, 0.5f), at, new Vector2(side, side));
            Round(place, new Color(1, 1, 1, 0.16f), new Color(1, 1, 1, 0.1f), 8);
            bool money = gift.type is "lucci" or "rp";
            if (!money) ItemPicture.Show(place, Center, new Vector2(0, 8), new Vector2(side - 20, side - 24), gift.category, gift.itemId, "etc");
            Label(gift.type == "lucci" ? $"{gift.value}\n金币" : gift.type == "rp" ? $"RP\n{gift.value}" : gift.count > 1 ? $"{gift.name} ×{gift.count}" : gift.name, place, money ? Center : Bottom, Vector2.zero,
                new Vector2(side - 6, money ? side : 28), money ? 23 : 18, TextAnchor.MiddleCenter, money ? Gold : Color.white).Fitted();
        }

        // ---- 赛道对决

        async void ShowDuels(bool anew)
        {
            var from = page;
            if (!server.LoggedIn) { SoloNote(SoloPanel(96, 20), "登录后可查看练习目标与赛道对决。"); return; }
            if (anew)
            {
                (stageChosen, stageLate) = (0, 0);
                var waits = Label("正在读取赛道对决…", page, Center, new Vector2(Inner / 2, 0), new Vector2(600, 60), 27, TextAnchor.MiddleCenter, Soft).Fitted();
                // The events come with the goals of any track, and with them how far the player is.
                try { await server.GoalsOf(soloTrack.id); }
                catch (ServerException refused) { if (page == from) waits.text = refused.Message; return; }
                if (page != from) return;
                UnityEngine.Object.Destroy(waits.gameObject);
            }
            var duel = Array.Find(server.Duels, one => one.trackId == soloTrack.id) ?? server.Duels.FirstOrDefault();
            var track = duel == null ? null : Content.Track(duel.trackId);
            if (track == null) { SoloNote(SoloPanel(96, 20), "当前没有进行中的赛道对决。"); return; }
            int number = stageChosen > 0 && stageChosen <= duel.stages.Length ? stageChosen : Array.Find(duel.standing, one => one.open && !one.won)?.stage ?? duel.standing.Length;
            var (stage, standing) = (duel.stages[number - 1], duel.standing[number - 1]);
            int level = Mathf.Min(stageLate, standing.won ? 0 : standing.difficulty), late = level < stage.difficulties.Length ? stage.difficulties[level].advantageMs : 0;
            SoloCard(track, "对手信息", ("对手", stage.npc.name), ("行驶设定", new SoloMode(stage.speed, stage.teamBooster).Label), ("最高纪录", RaceNews.Clock(stage.targetMs + late)),
                ("卡丁车", Content.Kart(stage.npc.kartId)?.title ?? $"卡丁车 {stage.npc.kartId}"), ("难度设定", late == 0 ? "无" : $"{late / 1000f:0.#}秒后出发"));

            static string Day(long ms) => DateTimeOffset.FromUnixTimeMilliseconds(ms).ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-M-d HH:mm", System.Globalization.CultureInfo.InvariantCulture);
            var panel = SoloPanel(96, 124);
            Label($"期间 {Day(duel.from)} ~ {Day(duel.to)}", panel, TopLeft, new Vector2(20, -8), new Vector2(SoloRight - 40, 44), 25, TextAnchor.MiddleLeft, Gold).Fitted();
            float step = Mathf.Min(170, (page.rect.height - 96 - 124 - 64) / duel.stages.Length);
            try { await Duelists.Load(server.Address); }
            catch (Exception error) when (error is IOException or InvalidDataException) { Tell(error.Message); }
            if (page != from) return;
            for (int i = 0; i < duel.stages.Length; i++) Row(duel.stages[i], duel.standing[i], At("Stage", panel, TopLeft, new Vector2(12, -56 - i * step), new Vector2(SoloRight - 24, step - 8)));
            var buttons = new List<(string, Look, float, Action)> { ("开始对决", standing.open ? Look.Main : Look.Off, 266, () =>
            {
                if (!standing.open) { Tell("在上一阶段胜利时开放"); return; }
                menus.RaceTask(DuelTask(duel, number, level, track, text => { ShowSolo(track, "duel"); SoloSay("赛道对决", text); }));
            }) };
            if (standing.difficulty > 0 && !standing.won) buttons.Add(("难度设定", Look.Second, 190, () => { stageLate = (level + 1) % (standing.difficulty + 1); SoloAgain(); }));
            SoloButtons(buttons.ToArray());

            void Row(DuelStage one, DuelStanding stands, RectTransform row)
            {
                var size = row.sizeDelta;
                bool chosen = one.stage == number;
                Framed(row, chosen ? Yellow : new Color(0.35f, 0.55f, 0.95f, 0.8f), new Color(0.24f, 0.4f, 0.8f, 0.92f), new Color(0.15f, 0.25f, 0.58f, 0.92f), 8, chosen ? 4 : 2);
                if (!stands.open) { Label($"{one.stage} 阶段　在上一阶段胜利时开放", row, Center, Vector2.zero, size, 26, TextAnchor.MiddleCenter, Soft); return; }
                Clickable(row.GetComponent<Slant>(), () => { (stageChosen, stageLate) = (one.stage, 0); SoloAgain(); });
                float side = size.y - 16;
                var face = (stands.won ? Duelists.Portrait(one.npc.characterId, true) : null) ?? Duelists.Portrait(one.npc.characterId, false);
                if (face)
                {
                    var picture = At("Face", row, TopLeft, new Vector2(8, -8), new Vector2(side * face.width / face.height, side)).gameObject.AddComponent<RawImage>();
                    (picture.texture, picture.raycastTarget) = (face, false);
                }
                float x = side * 1.5f + 20;
                Label($"{one.stage} 阶段{(stands.won ? "　已胜利" : "")}", row, TopLeft, new Vector2(x, -10), new Vector2(260, 40), 25, TextAnchor.MiddleLeft, stands.won ? Gold : Soft);
                Label(one.npc.name, row, TopLeft, new Vector2(x, -50), new Vector2(200, 46), 32, TextAnchor.MiddleLeft, Color.white, true);
                float box = Mathf.Min(side, 100);
                for (int i = 0; i < one.rewards.Length; i++) Prize(row, one.rewards[i], new Vector2(-10 - (one.rewards.Length - 1 - i) * (box + 8), 0), box);
            }
        }

        // ---- 排位计时赛

        async void ShowRanked()
        {
            var (track, mode, from) = (soloTrack, rankedMode, page);
            void Set(int speed, bool team) { rankedMode = new SoloMode(speed, team); SoloAgain(); }
            var ways = SoloPanel(96, 0);
            (ways.anchorMin, ways.offsetMin) = (new Vector2(0, 1), new Vector2(SoloLeft, -96 - 206));
            Choice(ways, 10, "速度", ("标准速度", mode.speed == SoloMode.Standard, () => Set(SoloMode.Standard, mode.team)), ("无限", mode.speed == SoloMode.Endless, () => Set(SoloMode.Endless, mode.team)));
            Choice(ways, 74, "加速模式", ("个人赛", !mode.team, () => Set(mode.speed, false)), ("组队赛", mode.team, () => Set(mode.speed, true)));
            if (SoloGhost.Kept(mode.Key(track.id))) Choice(ways, 138, "我的幻影", ("开", SoloGhost.Wanted, () => { SoloGhost.Wanted = true; SoloAgain(); }), ("关", !SoloGhost.Wanted, () => { SoloGhost.Wanted = false; SoloAgain(); }));
            else Choice(ways, 138, "我的幻影", ("无纪录", false, null));
            var panel = SoloPanel(314, 124);
            void Card(Ranking known) => SoloCard(track, "目前记录", ("目前纪录", known?.ranked is { bestMs: > 0 } best ? RaceNews.Clock(best.bestMs) : "??:??:??"),
                ("选择速度", $"{(mode.speed == SoloMode.Standard ? "标准速度" : "无限")} / {(mode.team ? "组队赛" : "个人赛")}"), ("卡丁车", known?.ranked is { bestMs: > 0 } run ? run.kart?.name ?? "" : ""));
            if (!server.LoggedIn) { Card(null); SoloNote(panel, "请先登录后再查看赛道排名。"); return; }
            var waits = Label("正在读取赛道排名…", panel, Center, Vector2.zero, new Vector2(500, 60), 27, TextAnchor.MiddleCenter, Soft);
            Ranking found;
            try { found = await server.RankingOf(track.id, mode); }
            catch (ServerException refused) { if (page == from) { waits.text = refused.Message; Card(null); } return; }
            if (page != from) return;
            UnityEngine.Object.Destroy(waits.gameObject);
            Card(found);
            if (found.rows is not { Length: > 0 }) SoloNote(panel, "该赛道还没有排位纪录。");
            int count = Math.Min(10, found.rows?.Length ?? 0);
            float step = (page.rect.height - 314 - 124 - 16) / 10;
            for (int i = 0; i < count; i++)
            {
                var row = found.rows[i];
                var line = At("Row", panel, TopLeft, new Vector2(10, -8 - i * step), new Vector2(SoloRight - 20, step - 3));
                var ink = row.self ? Gold : Color.white;
                float wide = line.sizeDelta.x;
                Shape(line, new Color(1, 1, 1, i % 2 == 0 ? 0.1f : 0.04f), new Color(1, 1, 1, i % 2 == 0 ? 0.1f : 0.04f));
                Label(row.rank.ToString(), line, TopLeft, new Vector2(4, 0), new Vector2(52, step - 3), 26, TextAnchor.MiddleCenter, row.rank <= 3 ? Gold : ink, true);
                Label(row.nickname, line, TopLeft, new Vector2(64, 0), new Vector2(wide * 0.3f, step - 3), 25, TextAnchor.MiddleLeft, ink).Literal().Fitted();
                Label(row.kartName, line, TopLeft, new Vector2(74 + wide * 0.3f, 0), new Vector2(wide * 0.7f - 280, step - 3), 23, TextAnchor.MiddleLeft, Soft).Fitted();
                Label(RaceNews.Clock(row.bestMs), line, TopRight, new Vector2(-64, 0), new Vector2(130, step - 3), 25, TextAnchor.MiddleRight, ink);
                if (!row.hasReplay) continue;
                Label("▶", line, TopRight, new Vector2(-12, 0), new Vector2(40, step - 3), 22, TextAnchor.MiddleCenter, Yellow);
                Clickable(line.GetComponent<Slant>(), () => WatchReplay(RankedReplay(track, mode, row), () => { }, () => ShowSolo(track, "ranking"), text => SoloSay("排位计时赛", "回放：" + text)));
            }
            SoloButtons(($"开始 {found.fee}金币", Look.Main, 330, () => SoloSay("排位计时赛", $"进行排位计时赛需要{found.fee}金币，确定要进行吗？", "确定", () => Run(async () =>
            {
                string request = Guid.NewGuid().ToString();
                try { await server.EnterRanked(track.id, mode, request); }
                catch (ServerException refused) when (!refused.EndsLogin) { SoloSay("排位计时赛", RankedWords(refused)); return; }
                menus.RaceTask(RankedTask(track, mode, SoloGhost.Wanted, request, text => { ShowSolo(track, "ranking"); SoloSay("排位计时赛", text); }));
            }))), ("选择赛道", Look.Second, 170, ShowTracks));
        }

        // ---- 回放

        async void ShowRuns()
        {
            var from = page;
            var tab = replaysFrom;
            Parts(new() { ("0", "我的回放"), ("1", "联赛回放"), ("2", "其他回放") }, ((int)tab).ToString(), id => { replaysFrom = (ReplayEntry.From)int.Parse(id); SoloAgain(); });
            Push(page, "导入录像", TopRight, new Vector2(-18, -96), new Vector2(170, 52), Look.Second, 26, ShowRunFiles);
            float below = 166;
            if (tab == ReplayEntry.From.Others)
            {
                var ways = At("Ways", page, TopLeft, new Vector2(Inner, -164), new Vector2(0, 66));
                (ways.anchorMax, ways.offsetMin, ways.offsetMax) = (Vector2.one, new Vector2(Inner, -230), new Vector2(-18, -164));
                Round(ways, Dark, DarkBelow, 8);
                Label($"{TitleOf(soloTrack)}　{ReplayEntry.Way(othersMode)}", ways, TopLeft, new Vector2(20, 0), new Vector2(page.rect.width - Inner - 520, 66), 26, TextAnchor.MiddleLeft, Color.white).Fitted();
                Push(ways, "选择赛道", TopRight, new Vector2(-306, -7), new Vector2(150, 52), Look.Second, 25, ShowTracks);
                Push(ways, "切换速度", TopRight, new Vector2(-154, -7), new Vector2(146, 52), Look.Second, 25, () => { othersMode = new SoloMode(othersMode.speed == SoloMode.Standard ? SoloMode.Endless : SoloMode.Standard, othersMode.team); SoloAgain(); });
                Push(ways, "切换模式", TopRight, new Vector2(-6, -7), new Vector2(142, 52), Look.Second, 25, () => { othersMode = new SoloMode(othersMode.speed, !othersMode.team); SoloAgain(); });
                below = 240;
            }
            ReplayEntry[] runs = Array.Empty<ReplayEntry>();
            string told = tab switch { ReplayEntry.From.Mine => "还没有回放记录。完成练习计时赛或排位计时赛后，这里会保存你的跑法。", ReplayEntry.From.League => "管理员还没有发布联赛回放。", _ => "这个赛道和设置的排位榜上还没有带录像的纪录。" };
            try
            {
                if (tab == ReplayEntry.From.Mine) runs = MyReplays();
                else if (!server.LoggedIn) told = tab == ReplayEntry.From.League ? "请先登录后再查看联赛回放。" : "请先登录后再查看其他回放。";
                else runs = tab == ReplayEntry.From.League ? await LeagueReplays() : await OtherReplays(soloTrack, othersMode);
            }
            catch (ServerException refused) { told = refused.Message; }
            if (page != from) return;
            if (runs.Length == 0)
            {
                Label(told, page, Center, new Vector2(Inner / 2, -40), new Vector2(page.rect.width - Inner - 60, 100), 28, TextAnchor.MiddleCenter, Soft).Fitted();
                return;
            }
            Grid(runs.Length, "", below, 262, (card, i) =>
            {
                var one = runs[i];
                var size = card.sizeDelta;
                Clickable(Body(card, Pale, new Color(0.26f, 0.5f, 0.95f)), () => ShowRun(one));
                bool league = tab == ReplayEntry.From.League;
                Label(league ? one.title : one.trackTitle, card, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(size.x - 18, 40), 24, TextAnchor.MiddleCenter, Color.white).Fitted();
                if (one.track != null) ItemPicture.ShowCard(card, new Vector2(0.5f, 1), new Vector2(0, -46), new Vector2(size.x - 10, size.y - 122), one.track.card);
                Label((league ? one.trackTitle + "　" : "") + (one.shownRider ?? one.rider), card, BottomLeft, new Vector2(12, 38), new Vector2(size.x - 24, 34), 23, TextAnchor.MiddleLeft, Color.white).Fitted();
                Label(RaceNews.Clock(one.ms), card, BottomLeft, new Vector2(12, 4), new Vector2(130, 34), 25, TextAnchor.MiddleLeft, Gold);
                Label("▶", card, BottomRight, new Vector2(-12, 4), new Vector2(40, 34), 24, TextAnchor.MiddleRight, Yellow);
            });
        }

        void ShowRun(ReplayEntry one)
        {
            var lines = new[] { ("车手", one.shownRider ?? one.rider), ("日期 / 时间", one.Date), ("赛道", one.trackTitle), ("卡丁车", string.IsNullOrEmpty(one.kart) ? "—" : one.kart), ("记录", RaceNews.Clock(one.ms)), ("设置", one.Settings) };
            bool noted = !string.IsNullOrEmpty(one.note);
            var card = Window(one.title, Over(shade, shade), new Vector2(900, noted ? 556 : 500));
            for (int i = 0; i < lines.Length; i++)
            {
                Label(lines[i].Item1, card, TopLeft, new Vector2(40, -92 - i * 46), new Vector2(170, 44), 25, TextAnchor.MiddleLeft, Quiet);
                Label(lines[i].Item2, card, TopLeft, new Vector2(220, -92 - i * 46), new Vector2(640, 44), 28, TextAnchor.MiddleLeft, Ink).Fitted();
            }
            if (noted) Label(one.note, card, TopLeft, new Vector2(40, -372), new Vector2(820, 48), 23, TextAnchor.MiddleLeft, Quiet).Fitted();
            Push(card, "观看", BottomRight, new Vector2(-30, 26), new Vector2(230, 88), Look.Main, 38, () => { Close(); WatchReplay(one, () => { }, () => ShowSolo(soloTrack, "replays"), text => SoloSay("回放", text)); });
            Push(card, "导出 .ksv", BottomRight, new Vector2(-274, 26), new Vector2(200, 88), Look.Second, 30, () => TakeAway(one, Tell));
            if (one.from == ReplayEntry.From.Mine) Push(card, "删除", BottomRight, new Vector2(-488, 26), new Vector2(150, 88), Look.Second, 30, () =>
                SoloSay("我的回放", $"要删除这条回放吗？\n{one.trackTitle}　{RaceNews.Clock(one.ms)}", "删除", () => { Forget(one); SoloAgain(); }));
        }

        void ShowRunFiles()
        {
            var files = ReplayFiles.All;
            var card = Window("导入录像 .ksv", Over(shade, shade), new Vector2(980, 600));
            if (files.Length == 0) Label("把 .ksv 放进游戏的 replays 文件夹，再从这里选。", card, Center, Vector2.zero, new Vector2(900, 60), 28, TextAnchor.MiddleCenter, Quiet);
            var view = At("Files", card, TopLeft, new Vector2(20, -88), new Vector2(940, 490));
            view.gameObject.AddComponent<RectMask2D>();
            Shape(view, Color.clear, Color.clear).raycastTarget = true;
            var content = At("Content", view, TopLeft, Vector2.zero, new Vector2(940, files.Length * 74 + 8));
            var scroll = view.gameObject.AddComponent<ScrollRect>();
            (scroll.content, scroll.viewport, scroll.horizontal, scroll.scrollSensitivity) = (content, view, false, 40);
            for (int i = 0; i < files.Length; i++)
            {
                var file = files[i];
                var row = At("File", content, TopLeft, new Vector2(0, -i * 74), new Vector2(940, 68));
                Round(row, new Color(0.86f, 0.91f, 1), new Color(0.8f, 0.87f, 0.98f), 8);
                Label(file.Name, row, TopLeft, new Vector2(18, 0), new Vector2(570, 68), 25, TextAnchor.MiddleLeft, Ink).Fitted();
                void Take(bool keep) => BringIn(file, keep, Close, () => ShowSolo(soloTrack, "replays"), (track, mode) =>
                {
                    Close();
                    (SoloGhost.Wanted, SoloMode.Team) = (true, mode.team);
                    Drive(mode.version, mode.speed);
                    ShowSolo(track, "practice");
                }, text => SoloSay("回放", text));
                Push(row, "观看", TopRight, new Vector2(-172, -7), new Vector2(130, 54), Look.Main, 27, () => Take(false));
                Push(row, "作为影子", TopRight, new Vector2(-12, -7), new Vector2(150, 54), Look.Second, 27, () => Take(true));
            }
        }
    }

    /// <summary>What a race of one's own adds to the phone's picture: the ghosts on the map, how far they are, and the team gauge.</summary>
    static class MobileSoloDisplay
    {
        static MapDots dots;
        static RectTransform teamBar, teamFill;
        static Text gap;

        public static void Show(RaceHud hud, in KartState state)
        {
            bool alone = MobileRaceDisplay.Current == null, team = alone && RaceHud.TeamGauge != null, ghosts = alone && RaceHud.Running.Length > 0;
            if (ghosts && !dots)
            {
                dots = Stretch("Ghosts", hud.MapBox).gameObject.AddComponent<MapDots>();
                gap = Label("", hud.Layer, TopLeft, new Vector2(20, -152), new Vector2(420, 40), 26, TextAnchor.MiddleLeft, Color.white, true).Outlined(new Color(0.05f, 0.1f, 0.2f, 0.75f));
            }
            if (dots)
            {
                dots.gameObject.SetActive(ghosts);
                gap.gameObject.SetActive(ghosts && FormulaRace.Current == null);
                if (ghosts)
                {
                    dots.Route(hud.Route);
                    dots.Show(state, RaceHud.Running);
                    var ghost = RaceHud.Running[0];
                    float ahead = state.lapDistance - ghost.Distance;
                    gap.text = $"{ghost.Name}　{(ahead >= 0 ? "落后" : "领先")} {Mathf.Abs(ahead):0} m";
                }
            }
            if (team && !teamBar)
            {
                teamBar = At("Team", hud.Dash, Bottom, new Vector2(0, 130), new Vector2(256, 18));
                Shape(teamBar, new Color(1, 1, 1, 0.9f), new Color(1, 1, 1, 0.9f));
                Shape(At("Empty", teamBar, Center, Vector2.zero, new Vector2(250, 12)), new Color(0.12f, 0.2f, 0.32f), new Color(0.2f, 0.3f, 0.42f));
                Shape(teamFill = At("Fill", teamBar, new Vector2(0, 0.5f), new Vector2(3, 0), new Vector2(0, 12)), new Color(0.5f, 0.75f, 1), new Color(0.12f, 0.4f, 0.95f));
                Label("组队", teamBar, new Vector2(0, 0.5f), new Vector2(-64, 0), new Vector2(60, 26), 18, TextAnchor.MiddleRight, Soft, true).Outlined(new Color(0.05f, 0.1f, 0.2f, 0.75f), 1);
            }
            if (!teamBar) return;
            teamBar.gameObject.SetActive(team);
            if (team) teamFill.sizeDelta = new Vector2(250 * Mathf.Clamp01(RaceHud.TeamGauge.Value), 12);
        }
    }
}
