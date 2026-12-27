using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What a game of the 轮换模式 is and what it gives each day (multiplayer/rotation-window.ts), and the rules of 死斗模式.</summary>
    static class ModeInfo
    {
        public const string DeathRules = "红蓝各4人，把对手撞落赛道得分。先到20分或180秒结束，3秒后复活，复活保护2秒；这些时限与分数为Web重建规则。原版createSpeed1暂按当前标准速度频道运行。";
        static readonly string[] tasks = { "", "Join", "Goalin", "Win", "Play", "GoalinRanking" };
        static readonly string[] weekdays = { "周日", "周一", "周二", "周三", "周四", "周五", "周六" };

        public static int[] Days(string gameplay) => RoomModes.All.First(one => one.gameplay == gameplay).days;
        public static string DayNames(string gameplay) => string.Join(" / ", Days(gameplay).Select(day => weekdays[day]));
        static int Of(JToken task, string field) => (int?)task[field] ?? 0;

        /// <summary>Category 0 are 金币 (0) and RP (1).</summary>
        public static TierGoods Reward(JToken task) => task["item"] is JObject item ? item.ToObject<TierGoods>()
            : new TierGoods { itemId = Of(task, "rp") > 0 ? 1 : 0, count = Of(task, "rp") > 0 ? Of(task, "rp") : Of(task, "lucci"), name = Of(task, "rp") > 0 ? "RP" : "金币" };

        public static string Title(JToken task, Func<string, string> word) => word("missionType_" + tasks[Of(task, "type")]).Replace("%d", Of(task, "rank").ToString());

        /// <summary>How often the reward has been taken today, and how often it can be.</summary>
        public static string Count(string gameplay, JToken task, int index, JObject season, Func<string, string> word)
        {
            const long Day = 86400000, Zone = 8 * 3600000;
            long now = (long?)season?["account"]?["now"] ?? DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(), start = (now + Zone) / Day * Day - Zone;
            int id = (int)RoomGames.Data["modes"].First(one => (string)one["gameplay"] == gameplay)["id"], count = (int?)season?["account"]["state"]["progress"]?[$"rotation.{start}.{id}.{index}"] ?? 0, limit = Of(task, "limit");
            string text = word(count >= limit ? "missionCountTxt" : "missionCountTxtEnable");
            foreach (int number in new[] { count, limit }) if (text.IndexOf("%d", StringComparison.Ordinal) is var at && at >= 0) text = text.Remove(at, 2).Insert(at, number.ToString());
            return text;
        }
    }

    public partial class OnlinePages
    {
        /// <summary>The rewards' counters of today come after the window.</summary>
        private protected JObject seasonNow;
        private protected async void ReadSeason(Action done)
        {
            seasonNow = null;
            try { seasonNow = await server.Season(); done(); }
            catch (ServerException refused) { if (refused.EndsLogin) home(); else Tell(TierRules.Tell(refused.Code)); }
        }

        static Dictionary<string, string> modeWords;
        static string ModeWord(string key) => (modeWords ??= JsonConvert.DeserializeObject<Dictionary<string, string>>(KartBase.Art.Load<TextAsset>("tier/rotation").text)).TryGetValue(key, out string text) ? text : "";

        private protected virtual void ShowMode(string gameplay)
        {
            if (gameplay == "deathmatch") { Warn("死斗模式", ModeInfo.DeathRules); return; }
            var game = RoomGames.Mode(gameplay);
            seasonNow = null;
            var card = Window(game.name, Over(shade, shade), new Vector2(1180, 700));
            Emblem(card, TopLeft, new Vector2(30, -96), new Vector2(500, 220), "mode_" + gameplay);
            Label("开放时间  " + ModeInfo.DayNames(gameplay) + "  0:00 ~ 23:59", card, TopLeft, new Vector2(556, -96), new Vector2(590, 50), 28, TextAnchor.MiddleLeft, SkyDeep, true).Fitted();
            Label(ModeWord($"gameType_{game.desc}_modeDesc").Replace('|', '\n'), card, TopLeft, new Vector2(556, -150), new Vector2(590, 166), 26, TextAnchor.UpperLeft, Ink).Fitted();
            Label("模式任务", card, TopLeft, new Vector2(34, -326), new Vector2(300, 48), 28, TextAnchor.MiddleLeft, Ink, true);
            Label("每日奖励领取次数", card, TopRight, new Vector2(-34, -326), new Vector2(300, 48), 23, TextAnchor.MiddleRight, Dim);
            string Plain(int i) => System.Text.RegularExpressions.Regex.Replace(ModeInfo.Count(gameplay, game.tasks[i], i, seasonNow, ModeWord), @"\[.*?\]", "");
            var counts = new UnityEngine.UI.Text[game.tasks.Count];
            for (int i = 0; i < game.tasks.Count; i++)
            {
                var task = game.tasks[i];
                var row = At("Task", card, TopLeft, new Vector2(30, -378 - i * 116), new Vector2(1120, 106));
                Round(row, i % 2 == 0 ? rowLight : rowDark, i % 2 == 0 ? rowLight : rowDark, 6);
                var reward = ModeInfo.Reward(task);
                Gifts(row, new[] { reward }, new Vector2(0, 0.5f), new Vector2(10, 0), 120, 96);
                Label(ModeInfo.Title(task, ModeWord), row, TopLeft, new Vector2(150, 0), new Vector2(720, 106), 30, TextAnchor.MiddleLeft, Ink).Fitted();
                counts[i] = Label(Plain(i), row, TopRight, new Vector2(-26, 0), new Vector2(200, 106), 32, TextAnchor.MiddleRight, SkyDeep, true);
            }
            Label("每日领取奖励次数达到上限后将无法获得奖励，次数将于每日0点重置。\n奖励将发放至奖励箱中，若中途退出游戏或行驶任务的赛道完成度未达到一定距离，则无法获得奖励。", card, BottomLeft, new Vector2(34, 16), new Vector2(1110, 62), 21, TextAnchor.MiddleLeft, Dim);
            ReadSeason(() => { for (int i = 0; i < counts.Length; i++) if (counts[i]) counts[i].text = Plain(i); });
        }
    }

    sealed partial class DesktopPages
    {
        /// <summary>模式信息 or, for 死斗模式, the original's picture and 玩法说明.</summary>
        void ModeButton()
        {
            bool death = mode.gameplay == "deathmatch";
            var rule = WebUi.Press(live, "Rules", death ? 1318 : 1346, 153, death ? 226 : 198, 42, () => ShowMode(mode.gameplay));
            var art = death ? WebUi.Draw(rule, "garage/tier/death-up", 0, 0, 124, 42) : null;
            var words = WebUi.Say(rule, death ? "玩法说明" : "模式信息 »", death ? 132 : 0, 0, death ? 94 : 198, 42, 17, 0xcce6ff, death ? TextAnchor.MiddleLeft : TextAnchor.MiddleRight);
            Feel.On(rule, (over, down) =>
            {
                words.color = over ? Color.white : WebUi.Hex(0xcce6ff);
                if (death) art.texture = WebUi.Picture("garage/tier/death-" + (down ? "down" : over ? "over" : "up"));
            });
        }

        private protected override void ShowMode(string gameplay)
        {
            if (gameplay == "deathmatch") { base.ShowMode(gameplay); return; }
            var game = RoomGames.Mode(gameplay);
            var words = TierTree("rotation").strings;
            string Word(string key) => words.TryGetValue(key, out string text) ? text : "";
            var days = ModeInfo.Days(gameplay);
            int index = 0;
            Easel board = null;
            string File(string name) => "tier/" + System.Text.RegularExpressions.Regex.Replace(name, @"[^\w@-]", letter => $"~{(int)letter.Value[0]:x}", System.Text.RegularExpressions.RegexOptions.ECMAScript);
            (board, _) = TierWindow("ModeInfo", "rotation", (b, close) => new Easel.Hooks
            {
                reckoned = true,
                visible = (name, _) =>
                {
                    if (name is "rewardItem_1" or "rewardItem_2") index = name[^1] - '1';
                    return name == "rewardItemTxt" ? false : name.StartsWith("selectedMissionScheduleBg_") ? name[^1] - '0' == days.Length : name.Length == 4 && name.StartsWith("day") ? name[3] - '0' < days.Length : null;
                },
                picture = name => name == "modeGuideImg" ? File("modeThumb_" + game.guide) : name.Length == 4 && name.StartsWith("day") && name[3] - '0' < days.Length ? $"tier/icon_{days[name[3] - '0']}" : null,
                label = name =>
                {
                    if (name is "selectedModeGuideTitle" or "selectedMissionTitleBig") return game.name;
                    if (index >= game.tasks.Count) return null;
                    var task = game.tasks[index];
                    return name switch
                    {
                        "rewardCountInfo" => "×" + ModeInfo.Reward(task).count, "missionNumber" => Word("missionNumber_" + (index + 1)),
                        "missionTitle" => ModeInfo.Title(task, Word), "missionCount" => ModeInfo.Count(gameplay, task, index, seasonNow, Word), _ => null,
                    };
                },
                draw = (name, node, at) =>
                {
                    if (name == "selectedModeGuideTxt") { b.Words(node, string.Join("|", b.Lines(Word($"gameType_{game.desc}_modeDesc"), node.size ?? 14, at.width)), at); return true; }
                    if (name != "rewardItemPanel" || index >= game.tasks.Count) return false;
                    Present(b, ModeInfo.Reward(game.tasks[index]), at.x, at.y, at.width, at.height);
                    return true;
                },
                button = name => name is "ok" or "okButton" ? (close, false, false, name == "ok" ? "关闭" : "确定") : null,
            });
            ReadSeason(() => { if (board) board.Again(); });
        }
    }
}
