using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>任务 (client/src/menus/quest-screen.ts): the three lists on the left, the chosen task with its rewards on the right.</summary>
    sealed partial class DesktopPages
    {
        void OpenQuests() => Run(async () =>
        {
            const int Dark = 0x2a3750, Grey = 0x586981, Seen = 7;
            if (questWindow) return;
            await MyRoomBook.Open();
            QuestList list;
            try { list = await server.Quests(); }
            catch (ServerException refused) { if (refused.EndsLogin) throw; Tell("任务：" + SocialBook.Refusal(refused)); return; }
            var windows = WebWindows.Of("events");
            var tree = windows["quests"];
            string Word(string key) => windows.Word("quests", key);
            var groups = new[] { "pass", "normal", "club" }.ToDictionary(group => group, group => list.quests.Where(one => one.group == group).ToArray());
            var fresh = SeasonBook.Fresh(list.quests, server.Me.account.username);
            var all = groups.Values.SelectMany(one => one).ToArray();
            var chosen = all.FirstOrDefault(one => !one.locked && one.completedAt == 0) ?? all.FirstOrDefault();
            int first = 0;
            string guide = null;
            RectTransform window = null;
            Easel board = null;
            string Stage(Quest quest) => Array.IndexOf(groups["pass"], quest) + 1 + Word("KartPassDaily");
            void Close() => Lower(window);
            Action Clicked(Action act) => () => { PageSounds.Play(PageSounds.Kind.click); act(); };

            void Lines(Easel b, string words, Rect at, int color, float x = 0, float y = 0)
            {
                var lines = b.Lines(words, 14, at.width - x);
                float top = Mathf.Floor(at.y + y + (at.height - (lines.Count * 21 - 1)) / 2);  // the browser writes on whole pixels
                for (int i = 0; i < lines.Count; i++) b.From(lines[i], at.x + x, top + i * 21 + 10, 14, color);
            }

            void Row(Easel b, WebNode node, Quest quest)
            {
                bool pass = quest.group == "pass", done = quest.completedAt > 0, locked = quest.locked, lit = quest == chosen || b.Near(quest.title);
                var hooks = new Easel.Hooks
                {
                    common = true,
                    visible = (name, _) => name switch { "resetType" or "title" => !(pass && locked), "clearIcon" => done, "closeImage" or "closeLabel" => pass && locked, "newButton" => fresh.Contains(quest.id) && !done && !locked && !pass, "pc" => false, _ => null },
                    picture = name => name == "questBtn" ? $"quest_btn_slot{(done ? "Clear" : locked ? "Normal" : "Base")}_{(lit ? 2 : 1)}@zz" : null,
                    label = name => name switch { "resetType" => pass ? Stage(quest) : Word(quest.reset), "title" => $"{GameLanguage.Translate(quest.title)} ({quest.Percent}%)", "closeLabel" => Word("CloseDaily"), "questBtn" => "", _ => null },
                    ink = name => name is "resetType" or "title" && lit && !done && !locked ? 0xffffff : null,
                    button = name => name == "questBtn" ? (Clicked(() => chosen = quest), false, false, quest.title) : null,
                };
                foreach (var part in node.parts) b.Tree(part, hooks);
            }

            void Reward(Easel b, WebNode node, QuestReward reward) => Array.ForEach(node.parts, part => b.Tree(part, new Easel.Hooks
            {
                common = true, visible = (name, _) => reward == null ? name is "rewardBG" or "rewardEmpty" : name is "rewardBG" or "rewardStock" or "rewardLabel",
                draw = (name, _, at) =>
                {
                    if (name == "rewardLabel") Lines(b, SeasonBook.Told(reward), at, Grey, 5, 1);
                    else if (name == "rewardStock") Picture(b, reward, at);
                    else return false;
                    return true;
                },
            }));

            void Picture(Easel b, QuestReward one, Rect at)
            {
                if (one.passPoints > 0) { b.Art("pass-point", at.x + at.width / 2 - 14, at.y + at.height / 2 - 14, 28, 28); return; }
                if (one.emblem > 0) { b.Fit(MyRoomBook.Sign("e-" + one.emblem), at.x + 6, at.y + 6, at.width - 12, at.height - 12); return; }
                string own = one.currency is { Length: > 0 } coin ? coin == "rp" ? "RP" : coin == "coupon" ? "common_icon_cash" : "common_icon_" + coin
                    : (one.category, one.itemId) switch { (34, 883 or 884) => "newgacha_goodsicon_1", (34, 834) => "newgacha_goodsicon_2", _ => null };
                if (own != null) b.Fit(windows.Art(own), at.x + 6, at.y + 6, at.width - 12, at.height - 12, one.currency is { Length: > 0 } ? 1.4f : 1);
                else b.Thing(one.category, one.itemId, at.x + 6, at.y + 6, at.width - 12, at.height - 12, 1, at.width - 12);
            }

            void Condition(Easel b, Rect at)
            {
                if (chosen is { locked: true })
                {
                    b.Art("img_pointImposible", at.x + 6, at.y + 6);
                    b.From(chosen.group == "pass" ? Word("CloseDaily") : SeasonBook.Filled(Word("kPrevQuestComplete"), GameLanguage.Translate(list.quests.FirstOrDefault(one => one.id == chosen.pre)?.title ?? chosen.pre.ToString())), at.x + 22, at.y + 10, 14, Dark);
                }
                else if (chosen?.group == "club") b.Rich(Word(list.hasClub ? "kClubJoined" : "clubQuestNotOpen"), at.x, at.y, at.width, at.height, 14, Dark, 0, true);
            }

            void Gauge(Easel b, Rect at)
            {
                if (chosen == null) return;
                string look = chosen.locked || chosen.completedAt > 0 ? Garage.Spelled("_비활성") : "";
                float part = Mathf.Min(1, chosen.completedAt > 0 ? 1 : chosen.value / (float)Math.Max(1, chosen.target));
                b.Art("img_questGageBG" + look, at.x, at.y + 28, at.width, 8);
                if (part > 0 && windows.Art("img_questGageOn" + look) is { } full) b.Art("img_questGageOn" + look, at.x, at.y + 28, at.width * part, 8, new Rect(0, 0, full.width * part, full.height));
                b.Rich(SeasonBook.Progress(chosen, Word), at.x, at.y + 2, at.width, at.height, 14, Grey, 1, true);
            }

            void Paint(Easel b) => b.Tree(tree, new Easel.Hooks
            {
                common = true,
                visible = (name, _) =>
                {
                    if (name.StartsWith("guidePanel_")) return guide == name[11..] || Easel.Zone.Under && Easel.Zone.Under.name == "帮助 " + name[11..];
                    return name switch
                    {
                        "listZeroInfo" => groups["pass"].Length == 0, "clubDim" => !list.hasClub, "lblEmptyConditions" => chosen is { locked: false } && chosen.group != "club",
                        "questGageBG" or "questGageOn" or "questGageBGDisable" or "questGageOnDisable" or "challengeShadow" or "btn_trackInfo" or "trackThumbBg" or "subTitle4" or "onlyPCRoomDesc" => false,
                        "title" or "desc1" or "desc2" or "desc3" or "desc4" or "subTitle1" or "subTitle2" or "subTitle3" or "dailyDesc" or "weeklyDesc" or "repeatDesc" => true, _ => null,
                    };
                },
                label = name => name switch
                {
                    "QuestTitleCaption" => chosen == null ? "" : chosen.group == "pass" ? $"[{GameLanguage.Translate(Stage(chosen))}] {GameLanguage.Translate(chosen.title)}" : chosen.title, "period" => chosen == null ? "" : SeasonBook.Period(chosen), "QuestHowTo" => chosen?.mission ?? "",
                    "thisQuestStatus" => chosen == null ? "" : chosen.completedAt > 0 ? Word("questComplete") : chosen.locked ? Word("questDisable") : Word("questEnable"), "repeatDesc" => "完成后可获得1次奖励（不初始化）",
                    "CaptionQuestStatus" or "QuestDesc" or "questProgressLabel" => "", _ => null,
                },
                ink = name => name == "thisQuestStatus" && chosen != null ? chosen.completedAt > 0 ? 0xffe248 : chosen.locked ? 0xff6060 : 0x3cc860 : null,
                draw = (name, node, at) =>
                {
                    foreach (var (group, rows) in groups)
                        if (name.StartsWith(group + "Row"))
                        {
                            // Without a club its box only tells that there is none.
                            if (rows.ElementAtOrDefault(int.Parse(name[(group.Length + 3)..]) + (group == "normal" ? first : 0)) is { } quest && (group != "club" || list.hasClub)) Row(b, node, quest);
                            return true;
                        }
                    if (name.Length != 7 || !name.StartsWith("reward") || !char.IsDigit(name[6])) return false;
                    Reward(b, node, chosen?.rewards.ElementAtOrDefault(name[6] - '0'));
                    return true;
                },
                after = (name, at) =>
                {
                    if (name == "QuestDesc") Lines(b, chosen?.desc ?? "", at, Dark);
                    else if (name == "CaptionQuestStatus") b.From(" " + Word("enableState"), at.x + 5, at.y + 15, 14, Grey);
                    else if (name == "emptyContainer") Condition(b, at);
                    else if (name == "questProgressLabel") Gauge(b, at);
                },
                button = name => name.StartsWith("infoBtn_") ? (Clicked(() => guide = guide == name[8..] ? null : name[8..]), false, false, "帮助 " + name[8..]) : name switch
                {
                    "cancelButton" => (Close, false, false, "关闭"), "okButton" => (Close, false, false, "确认"), "goKartPassBtn" => (() => { Close(); OpenSeason("pass"); }, false, false, Word("goKartPass")), _ => null,
                },
                zone = (name, place) => Heard.Of(place, false, name.StartsWith("infoBtn_")),
            });

            questWindow = window = Raise("任务信息", Close);
            BesideFocus(window, Close);
            Heard.Of(window, false, false);  // only the tasks and what explains them are heard
            board = Easel.On(window, "Window", Paint).Whole();
            board.from = windows;
            board.wheel = (_, step) => { first = Mathf.Clamp(first + step, 0, Mathf.Max(0, groups["normal"].Length - Seen)); board.Again(); };
            board.Now();
        });

        RectTransform questWindow;
    }
}
