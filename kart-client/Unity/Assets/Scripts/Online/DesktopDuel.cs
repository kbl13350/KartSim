using System;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The ready page's tab 赛道对决 (ui/ready-missions.ts and timeattack/ready-duel.ts of the web client): stages against recorded drivers.</summary>
    sealed partial class DesktopPages
    {
        /// <summary>The tab is open; F5 starts the duel then.</summary>
        bool dueling;
        /// <summary>The chosen stage from 1 on, 0 for the first that is open and not won; and how late its driver starts.</summary>
        int duelStage, duelLevel;
        string duelTold;

        /// <summary>The event on the picked track, else the first.</summary>
        Duel DuelHere => Array.Find(server.Duels, duel => duel.trackId == Picked.id) ?? server.Duels.FirstOrDefault();

        (DuelStage stage, DuelStanding standing) DuelNow(Duel duel)
        {
            if (duelStage == 0) duelStage = Array.Find(duel.standing, one => one.open && !one.won)?.stage ?? (duel.standing.All(one => one.won) ? duel.standing.Length : 1);
            return (duel.stages[duelStage - 1], duel.standing[duelStage - 1]);
        }

        static string Beijing(long ms) => DateTimeOffset.FromUnixTimeMilliseconds(ms).ToOffset(TimeSpan.FromHours(8)).ToString("yyyy-M-d HH:mm", System.Globalization.CultureInfo.InvariantCulture);

        void ShowDuel(RectTransform page)
        {
            TimeArt.Page(page, "duel");
            var duel = DuelHere;
            var track = duel == null ? Picked : Content.Track(duel.trackId);
            var player = KartStage.Show(page, 147, 110, 586, 480, 29.05f, 5.55f, 4.373f, 0.8f, true, 45.83f, -0.2f);
            if (duel != null) SeatRival(KartStage.Beside(page, 550, 129, 586, 480, 29.05f, 5.55f, 4.373f, 0.8f, 45.83f, -0.2f), duel);
            WebUi.Draw(page, "garage/ta/timeAttack_match_iconVS", 596, 342, 73, 49);
            ReadyTabs(page);
            if (track != null) ReadyCard(page, track);
            var body = WebUi.Box("Duel", page, 0, 0, 1600, 900);
            Options(WebUi.Box("Options", page, 0, 0, 1600, 900), null);
            ReadyButtons(page, state => "garage/ta/timeAttack_main_btnVsMatching_" + (state + 1) + "@zz", "开始对决");
            WebParts.Word(page, "赛道对决期间", 191, 123, 16, 0xffe248, apart: 2).Rimmed(1);
            if (duel == null)
            {
                if (duelTold != null) WebUi.Say(page, duelTold, 1034, 154, 416, 40, 16, Pale, TextAnchor.MiddleCenter);
                return;
            }
            WebParts.Word(page, $"{Beijing(duel.from)} ~ {Beijing(duel.to)}", 314, 123, 16, 0xffffff, apart: 2).Rimmed(1);
            Easel rows = null;
            rows = Easel.On(page, "Stages", b => DuelRows(b, duel)).Now();
            DuelFacts(body, duel);
            LoadPortraits(rows);
        }

        async void LoadPortraits(Easel rows)
        {
            try { await Duelists.Load(server.Address); if (rows) rows.Again(); }
            catch (Exception error) when (error is IOException or InvalidDataException) { Notice(error.Message); }
        }

        /// <summary>The opponent beside the VS: only its paint and dye, and the player's number plate.</summary>
        async void SeatRival(KartStage place, Duel duel)
        {
            var npc = DuelNow(duel).stage.npc;
            var mine = Outfit;
            var player = new Ksv.Player { kart = Content.Kart(npc.kartId) != null ? npc.kartId : mine.kart, character = Content.Rider(npc.characterId, 0) != null ? npc.characterId : mine.character, paint = npc.color, dye = npc.dye };
            if (mine.worn?.TryGetValue(4, out int plate) == true) player.worn[4] = plate;
            try
            {
                var kart = await SoloGhost.Build(player, server.Address, true);
                if (place) place.Seat(kart); else UnityEngine.Object.Destroy(kart.gameObject);
            }
            catch (Exception error) when (error is IOException or InvalidDataException) { Notice("对手预览加载失败：" + error.Message); }
        }

        void DuelRows(Easel b, Duel duel)
        {
            for (int i = 0; i < duel.stages.Length; i++)
            {
                var (stage, standing) = (duel.stages[i], duel.standing[i]);
                bool chosen = standing.open && stage.stage == duelStage;
                float y = 140 + 146 * i;
                if (standing.open) b.Press(stage.stage + " 阶段", 1034, y, 416, 146, () => { if (stage.stage != duelStage) { (duelStage, duelLevel) = (stage.stage, 0); ShowReady(false); } });
                b.Tree(TimeArt.Tree("duelRow"), new Easel.Hooks
                {
                    visible = (name, _) => name switch
                    {
                        "infoPanel" or "portraitPanel" or "rewardPanel" => standing.open,
                        "closeMsg" => !standing.open,
                        "clearCover" => standing.won && !Duelists.Portrait(stage.npc.characterId, true),
                        _ => null,
                    },
                    label = _ => "",
                    picture = name => name == "" ? $"ta/timeAttack_main_slotVsBG{(!standing.open ? 3 : chosen ? 1 : 2)}" : null,
                    draw = (name, node, at) =>
                    {
                        if (name == "portrait")
                        {
                            var picture = (standing.won ? Duelists.Portrait(stage.npc.characterId, true) : null) ?? Duelists.Portrait(stage.npc.characterId, false);
                            if (picture) b.Draw(picture, at.x, at.y, at.width, at.height);
                            return true;
                        }
                        if (name != "rewardPanel") return false;
                        for (int slot = 0; slot < node.parts.Length; slot++) DuelReward(b, slot < stage.rewards.Length ? stage.rewards[slot] : null, standing.won, at.x + slot * 74, at.y);
                        return true;
                    },
                }, 1034, y);
                if (!standing.open) { b.Mid("在上一阶段胜利时开放", 1330, y + 72, 16, 0xb3b3b3); continue; }
                int ink = chosen ? 0x3c3c3c : 0xffffff;
                b.From($"{stage.stage} 阶段", 1224, y + 23, 14, ink);
                b.From(stage.npc.name, 1224, y + 49, 16, ink);
            }
        }

        static void DuelReward(Easel b, GoalReward gift, bool won, float x, float y)
        {
            if (gift == null) { b.Art("ta/timeAttack_main_slotVsEmpty", x, y); return; }
            string picture = gift.type is "lucci" or "rp" ? "solo/gift/" + gift.type : $"solo/gift/{gift.category}-{gift.itemId}";
            if (WebUi.Has(picture)) b.Fit(WebUi.Picture(picture), x + 2, y + 2, 64, 64, 9);
            else b.Thing(gift.category, gift.itemId, x + 2, y + 2, 64, 64, side: 64);
            string caption = gift.type == "lucci" ? $"{gift.value}金币" : gift.type == "rp" ? $"RP {gift.value}" : null;
            if (caption != null) b.Mid(caption, x + 34, y + 60, 14, 0xffffff, 0, 1);
            if (gift.count > 1) b.Upto($"{gift.count}个", x + 65, y + 60, 14, 0xffffff);
            if (won) b.Art("ta/timeAttack_main_slotVsClear", x, y);
        }

        /// <summary>What the opponent drove, and how late it starts; with each change they are written anew.</summary>
        void DuelFacts(RectTransform at, Duel duel)
        {
            WebParts.Clear(at);
            var (stage, standing) = DuelNow(duel);
            int late = Late(stage);
            Values(at, new SoloMode(stage.speed, stage.teamBooster).Label, Clock(stage.targetMs + late), Content.Kart(stage.npc.kartId)?.title ?? $"卡丁车 {stage.npc.kartId}", "0 回", "");
            WebUi.Draw(at, "garage/ta/timeAttack_main_iconLevel0", 865, 763, 71, 52);
            WebParts.Word(at, duelLevel == 0 ? "无" : $"{late / 1000f:0.#}秒后出发", 1102, 795, 14, 0xffffff, TextAnchor.MiddleCenter);
            if (standing.difficulty > 0 && !standing.won)
                WebUi.Press(at, "难度设定", 1035, 776, 134, 26, () => { duelLevel = (duelLevel + 1) % (standing.difficulty + 1); DuelFacts(at, duel); });
            if (standing.won) WebUi.Draw(at, "garage/ta/timeAttack_match_iconVsComplete@zz", 654, 338, 292, 58);
        }

        int Late(DuelStage stage) => duelLevel < stage.difficulties.Length ? stage.difficulties[duelLevel].advantageMs : 0;

        void StartDuel()
        {
            var duel = DuelHere;
            if (duel == null || !DuelNow(duel).standing.open) { Tell("在上一阶段胜利时开放"); return; }
            var track = Content.Track(duel.trackId);
            if (track == null) { Tell($"赛道 {duel.trackId} 不在本地资源中"); return; }
            (view, desk.ToRace, tipsOpen) = ("ready", true, false);
            menus.RaceTask(DuelTask(duel, duelStage, duelLevel, track, text =>
            {
                // How far the player is now came with the end. The goals of the page may still be on their way: they would open the tab over the message.
                if (view == "ready" && server.DuelTracks.Contains(Picked.id)) { (dueling, duelStage, duelLevel) = (true, 0, 0); ShowReady(false); }
                Inform("赛道对决", text);
            }));
        }
    }

    public partial class OnlinePages
    {
        /// <summary>The race of a stage; `tell` says on the page afterwards how it ended.</summary>
        private protected SoloTask DuelTask(Duel duel, int number, int level, TrackEntry track, Action<string> tell)
        {
            var stage = duel.stages[number - 1];
            int late = level < stage.difficulties.Length ? stage.difficulties[level].advantageMs : 0, target = stage.targetMs + late;
            return new SoloTask
            {
                track = track, mode = new SoloMode(stage.speed, stage.teamBooster),
                Rivals = async address =>
                {
                    await Duelists.Load(address);
                    return await SoloGhost.Of(Duelists.Run(stage), address, -late);
                },
                Judge = ms => ms < target,
                Back = outcome => EndDuel(duel, stage, level, outcome, tell),
            };
        }

        async void EndDuel(Duel duel, DuelStage stage, int level, SoloOutcome outcome, Action<string> tell)
        {
            string npc = stage.npc.name, request = Guid.NewGuid().ToString();
            static string Time(int ms) => $"{ms / 60000:00}:{ms / 1000 % 60:00}:{ms / 10 % 100:00}";
            try
            {
                var end = await server.SettleDuel(duel.key, stage.stage, level, outcome, request);
                var result = end.result;
                var lines = new System.Collections.Generic.List<string>();
                if (end.won)
                {
                    lines.Add($"对决胜利！用时 {Time(outcome.ms)}，战胜了 {npc}（{Time(end.targetMs)}）。");
                    lines.AddRange(stage.messages?.win ?? Array.Empty<string>());
                    if (result.firstWin) lines.Add("胜利奖励已放入奖励箱。");
                    if (!string.IsNullOrEmpty(result.bonus?.type)) lines.Add("难度奖励已放入奖励箱。");
                }
                else
                {
                    lines.Add(outcome.finished ? $"对决失败，用时 {Time(outcome.ms)}，没有赢过 {npc}（{Time(end.targetMs)}）。" : "对决失败，没有完成比赛。");
                    if (result.difficulty > level && result.difficulty > 0)
                    {
                        float seconds = result.difficulty < stage.difficulties.Length ? stage.difficulties[result.difficulty].advantageMs / 1000f : 0;
                        lines.Add($"已连续落败 {result.losses} 次：可在 难度设定 中让 {npc} 晚 {seconds:0.#}秒 出发。");
                        lines.AddRange(stage.messages?.difficulty ?? Array.Empty<string>());
                    }
                }
                tell(string.Join("\n", lines));
            }
            catch (ServerException refused) { tell("赛道对决结算失败：" + refused.Message); }
        }
    }
}
