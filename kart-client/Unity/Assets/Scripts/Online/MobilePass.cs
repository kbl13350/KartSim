using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>跑跑通行证 and 任务 on the phone (DesktopPass.cs and DesktopQuests.cs on the computer).</summary>
    partial class OnlinePages
    {
        const string PassTitle = "跑跑通行证";
        static readonly string[] passKinds = { "normal", "premium", "special" }, passNames = { "普通通行证", "豪华通行证", "特殊通行证" };
        /// <summary>How far the two rows of levels are moved; below 0 they are to show where the player is.</summary>
        readonly float[] passAt = { -1, -1 };

        SeasonTrack PassOf(int type) => Events.pass.tracks.First(one => one.kind == passKinds[type]);
        bool PassUnlocked(int type) => type == 0 || (type == 1 ? Mine.premium : Mine.special);
        long PassPoints(int type) => type == 2 ? Mine.specialPoints : Mine.passPoints;
        bool PassClaimed(int type, SeasonStage stage) => Mine.Has($"pass.{passKinds[type]}.{stage.level}");
        bool PassReady(int type, SeasonStage stage) => Events.pass.Open(season.Now) && PassUnlocked(type) && stage.points <= PassPoints(type) && !PassClaimed(type, stage);
        (int type, SeasonStage stage)[] PassWaiting() => Enumerable.Range(0, 3).SelectMany(type => PassOf(type).stages.Where(stage => PassReady(type, stage)).Select(stage => (type, stage))).ToArray();

        void OpenPass() { passAt[0] = passAt[1] = -1; EnterSeason(ShowPass); }

        void ShowPass()
        {
            seasonPaint = ShowPass;
            SeasonPage(PassTitle, home);
            Money(-24);
            var (s, pass) = (Mine, Events.pass);
            var normal = PassOf(0);
            bool active = pass.Open(season.Now), most = normal.Level(s.passPoints) == normal.stages.Length;
            int level = normal.Level(s.passPoints), shown = most && s.premium && s.special ? 2 : 0;
            var track = PassOf(shown);
            long points = PassPoints(shown), tickets = season.Held(23, 96), spend = Math.Min(tickets, (most ? s.passPoints : normal.stages[level].points) - s.passPoints);
            int at = track.Level(points);
            var next = at < track.stages.Length ? track.stages[at] : null;
            long since = at > 0 ? track.stages[at - 1].points : 0, day = (season.Now - pass.from) / SeasonBook.Day;
            int tasks = pass.days[0].Length, done = active && day < pass.days.Length ? Enumerable.Range(0, tasks).Count(i => s.Has($"dailyPass.{day}.{i}")) : 0;
            float wide = page.rect.width - 2 * Left;

            // Where the player is.
            var head = Panel(Left, -96, wide, 124);
            Said(head, pass.name, 24, -8, wide * 0.28f, 50, 34, Gold);
            Said(head, active ? $"还剩 {Math.Max(0, (pass.until - season.Now + SeasonBook.Day - 1) / SeasonBook.Day)} 天" : "活动时间", 24, -58, 150, 34, 25, Color.white);
            Said(head, pass.Dates, active ? 176 : 150, -58, wide * 0.28f - 130, 34, 21, Soft);
            float x = wide * 0.31f, end = wide - 260;
            Label($"LV {at}", head, TopLeft, new Vector2(x, -14), new Vector2(150, 62), 46, TextAnchor.MiddleLeft, shown == 2 ? new Color(0.85f, 0.7f, 1) : Cyan, true).Fitted();
            string need = next != null ? $"需要的通行证积分　{points} / {next.points}" : "已达到最高等级";
            bool narrow = end - x < 700;
            if (!narrow) Said(head, need, x + 160, -14, end - x - 470, 62, 25, Color.white);
            if (next != null) Label($"LV {at + 1}", head, TopLeft, new Vector2(end - 150, -14), new Vector2(150, 62), 38, TextAnchor.MiddleRight, Soft, true).Fitted();
            Gauge(head, x, narrow ? -80 : -86, end - x, narrow ? 30 : 18, next != null ? (points - since) / (float)Math.Max(1, next.points - since) : 1);
            if (narrow) Said(head, need, x, -80, end - x, 30, 22, Color.white, TextAnchor.MiddleCenter);
            Push(head, $"升级券 ×{tickets}", TopLeft, new Vector2(end - 312, -18), new Vector2(156, 54), active && !most ? Look.Second : Look.Off, 23, () => { if (active && !most) PassUpgrade(level, spend); });
            Push(head, $"通行证任务\n{done} / {tasks}", TopRight, new Vector2(-18, -14), new Vector2(216, 96), Look.Second, 26, OpenTasks);

            // The levels: two rows of rewards, and the third pass with levels of its own.
            float last = 176, cell = 148, unit = (page.rect.height - 96 - 124 - 12 - 108 - 2 * 40 - 12) / 3;
            float y = -232;
            for (int part = 0; part < 2; part++)
            {
                int from = part * 2, many = 2 - part, which = part;
                var rows = PassOf(from);
                var board = Panel(Left, y, wide, 40 + unit * many);
                board.gameObject.AddComponent<RectMask2D>();
                Said(board, $"最终奖励　LV {rows.stages.Length}", 8, 0, last + 100, 40, 22, Color.white, TextAnchor.MiddleCenter);
                for (int i = 0; i < many; i++)
                {
                    int type = from + i;
                    var name = At("Name", board, TopLeft, new Vector2(4, -40 - i * unit), new Vector2(110, unit - 4));
                    Round(name, PassColor(type, false), PassColor(type, true), 8);
                    Label(passNames[type].Replace("通行证", "\n通行证"), name, Center, new Vector2(0, PassUnlocked(type) ? 0 : 20), name.sizeDelta, 25, TextAnchor.MiddleCenter, type == 2 ? Color.white : Ink);
                    if (!PassUnlocked(type)) Icon("home_lock", name, Bottom, new Vector2(0, 14), 40).preserveAspect = true;
                    PassCell(board, new Vector2(118, -40 - i * unit), new Vector2(last - 4, unit - 4), type, PassOf(type).stages[^1]);
                }
                var view = At("Levels", board, TopLeft, new Vector2(118 + last, 0), new Vector2(wide - 122 - last, 40 + unit * many));
                view.gameObject.AddComponent<RectMask2D>();
                Shape(view, Color.clear, Color.clear).raycastTarget = true;
                var content = At("Content", view, TopLeft, Vector2.zero, new Vector2(rows.stages.Length * cell, view.sizeDelta.y));
                var scroll = view.gameObject.AddComponent<ScrollRect>();
                (scroll.content, scroll.viewport, scroll.vertical, scroll.scrollSensitivity) = (content, view, false, 40);
                int now = rows.Level(PassPoints(from));
                foreach (var stage in rows.stages)
                {
                    float left = (stage.level - 1) * cell;
                    if (stage.level == now) Shape(At("Now", content, TopLeft, new Vector2(left, -2), new Vector2(cell - 4, 36)), new Color(0.1f, 0.75f, 1), new Color(0.05f, 0.5f, 0.95f));
                    Label($"LV {stage.level}", content, TopLeft, new Vector2(left, 0), new Vector2(cell - 4, 40), 24, TextAnchor.MiddleCenter, stage.level <= now ? Color.white : Soft);
                    for (int i = 0; i < many; i++) PassCell(content, new Vector2(left, -40 - i * unit), new Vector2(cell - 4, unit - 4), from + i, PassOf(from + i).stages[stage.level - 1]);
                }
                float room = Mathf.Max(0, content.sizeDelta.x - view.sizeDelta.x);
                content.anchoredPosition = new Vector2(-Mathf.Clamp(passAt[which] < 0 ? (now - 2) * cell : passAt[which], 0, room), 0);
                scroll.onValueChanged.AddListener(_ => passAt[which] = -content.anchoredPosition.x);
                y -= 40 + unit * many + 12;
            }

            var waiting = PassWaiting();
            Push(page, waiting.Length > 0 ? $"领取所有奖励 ({waiting.Length})" : "领取所有奖励", BottomRight, new Vector2(-Left, 18), new Vector2(330, 80), waiting.Length > 0 ? Look.Main : Look.Off, 32, () => { if (waiting.Length > 0) PassClaim(waiting, true); });
            float right = -Left - 346;
            for (int type = 2; type > 0; type--)
            {
                int which = type;
                if (PassUnlocked(type)) continue;
                Push(page, "兑换" + passNames[type], BottomRight, new Vector2(right, 18), new Vector2(290, 80), active ? Look.Second : Look.Off, 28, () => { if (active) PassBuy(which); });
                right -= 306;
            }
            Label("请注意赛季期间，务必在赛季结束前领取所有奖励！\n[特殊通行证]只有在跑跑通行证等级到达满级时参与，并持有豪华通行证才可领取奖励。", page, BottomLeft, new Vector2(Left, 18), new Vector2(wide + right + Left, 80), 21, TextAnchor.MiddleLeft, Soft).Fitted();
        }

        static Color PassColor(int type, bool below) => type switch
        {
            0 => below ? new Color(0.85f, 0.88f, 0.96f) : Color.white, 1 => below ? new Color(0.97f, 0.76f, 0.2f) : new Color(1, 0.88f, 0.42f), _ => below ? new Color(0.36f, 0.24f, 0.62f) : new Color(0.55f, 0.4f, 0.85f),
        };

        void PassCell(Transform on, Vector2 at, Vector2 size, int type, SeasonStage stage)
        {
            bool own = PassClaimed(type, stage), ready = PassReady(type, stage), open = PassUnlocked(type) && stage.points <= PassPoints(type);
            var reward = season.Reward(stage.stocks[0]);
            var card = At("Reward", on, TopLeft, at, size);
            Framed(card, ready ? new Color(1, 0.55f, 0.1f) : new Color(0.2f, 0.28f, 0.5f), PassColor(type, false), PassColor(type, true), 6, ready ? 4 : 2);
            Clickable(card.GetComponent<Slant>(), () =>
            {
                if (ready) PassClaim(new[] { (type, stage) }, false);
                else if (!PassUnlocked(type) && Events.pass.Open(season.Now)) PassBuy(type);
                else Tell($"{GameLanguage.Translate(passNames[type])} LV {stage.level}　{reward.items.Told()}");
            });
            float side = Mathf.Min(size.x - 12, size.y - (ready ? 44 : 14));
            var place = At("Picture", card, new Vector2(0.5f, 1), new Vector2(0, -6), new Vector2(side, side));
            SeasonPak.Goods(place, side * 0.86f, reward.items[0].category, reward.items[0].itemId);
            if (reward.items[0].count > 1) Label("×" + reward.items[0].count, card, TopRight, new Vector2(-8, -4), new Vector2(80, 30), 23, TextAnchor.UpperRight, type == 2 ? Color.white : Ink);
            if (ready)
            {
                var bar = At("Take", card, Bottom, new Vector2(0, 5), new Vector2(size.x - 12, 34));
                Round(bar, Yellow, YellowDeep, 6);
                Label("领取", bar, Center, Vector2.zero, bar.sizeDelta, 24, TextAnchor.MiddleCenter, Brown);
            }
            else if (own) Veil(card, "✓", new Color(0.5f, 1, 0.45f));
            else if (!open) Round(At("Veil", card, Center, Vector2.zero, size - new Vector2(4, 4)), new Color(0.1f, 0.14f, 0.28f, 0.5f), new Color(0.1f, 0.14f, 0.28f, 0.5f), 6).raycastTarget = false;
        }

        void PassClaim((int type, SeasonStage stage)[] some, bool all) => SeasonDo(all ? "passAll" : "pass", all ? null : passKinds[some[0].type], all ? 0 : some[0].stage.level, null, true, given =>
        {
            var granted = (given.stocks ?? Array.Empty<int>()).ToList();
            var got = all ? some.Where(one => granted.Remove(one.stage.stocks[0])).ToArray() : some;
            if (got.Length == 0 || all && granted.Count > 0) { Tell(given.message); return; }
            var card = Window(PassTitle + "奖励", Over(shade, shade), new Vector2(980, 640));
            Grid(got.Length, "", 90, 96, (row, i) =>
            {
                var (type, stage) = got[i];
                var reward = season.Reward(stage.stocks[0]);
                CardGround(row);
                Prize(row, new Vector2(0, 0.5f), new Vector2(8, 0), 66, reward.items[0]);
                Said(row, $"{passNames[type].Replace("通行证", "")}　LV {stage.level}", 90, 0, 170, row.sizeDelta.y, 25, Quiet);
                Said(row, reward.name, 264, 0, row.sizeDelta.x - 280, row.sizeDelta.y, 27, Ink);
            }, 24, 600, card, 120);
            Said(card, $"已将{got.Length}个跑跑通行证奖励发放至奖励箱。", 30, -536, 600, 80, 25, Quiet);
            Push(card, "确定", BottomRight, new Vector2(-30, 24), new Vector2(270, 80), Look.Main, 34, Close);
        });

        void PassUpgrade(int level, long spend)
        {
            if (spend <= 0) { Tell("没有通行证升级券。"); return; }
            SeasonDo("level", "normal", (int)spend, $"使用 {spend} 张通行证升级券，增加 {spend} 积分？", true, _ =>
            {
                int now = PassOf(0).Level(Mine.passPoints);
                if (now > level) Ask("升级", $"{GameLanguage.Translate(Events.pass.name)}\n达到 LV {now}！", "确定", null); else Tell("已使用通行证升级券");
            });
        }

        void PassBuy(int type)
        {
            bool most = PassOf(0).Level(Mine.passPoints) == PassOf(0).stages.Length;
            if (type == 2 && !(most && Mine.premium)) { Tell(SeasonBook.Plain(SeasonPak.Word("passMain.disableType5_" + (!Mine.premium && !most ? 1 : !most ? 2 : 3))).Replace("|", "")); return; }
            var track = PassOf(type);
            bool held = season.Held(23, track.item) > 0;
            var card = Window("跑跑通行证商店", Over(shade, shade), new Vector2(920, 560));
            var place = At("Pass", card, TopLeft, new Vector2(36, -104), new Vector2(300, 300));
            Framed(place, Pale, PassColor(type, false), PassColor(type, true), 10);
            SeasonPak.Goods(place, 240, 23, track.item);
            Said(card, passNames[type], 366, -100, 520, 60, 42, Ink);
            Said(card, type == 1 ? "兑换豪华通行证，可领取豪华通行证阶段奖励。" : "只有跑跑通行证达到满级，且激活豪华通行证才可兑换特殊通行证。", 366, -166, 520, 80, 26, Ink);
            Said(card, type == 1 ? "豪华通行证，豪华通行证礼包，奢豪礼包中仅限兑换1个商品。" : "特殊通行证等级只有在已持有特殊通行证状态下进行升级。", 366, -250, 520, 70, 23, new Color(0.9f, 0.3f, 0.3f));
            if (held) Said(card, passNames[type] + "兑换券 ×1", 366, -330, 520, 60, 34, Ink);
            else { Coin(card, TopLeft, new Vector2(366, -338), 46, "coupon"); Said(card, track.price.ToString("N0"), 424, -330, 300, 62, 42, Ink); }
            Push(card, "兑换", BottomRight, new Vector2(-36, 28), new Vector2(330, 88), Look.Main, 36, () => SeasonDo("activate", track.kind, 0, $"确定使用{(held ? GameLanguage.Translate(passNames[type]) + "兑换券" : track.price + " 电池")}兑换{GameLanguage.Translate(passNames[type])}吗？", true,
                _ => Ask(PassTitle, $"{GameLanguage.Translate(passNames[type])}已激活！\n请领取奖励！", "确定", null), new JObject { ["price"] = held ? 0 : track.price }));
        }

        // ---- 任务

        const string TasksTitle = "任务";
        static readonly (string id, string name)[] taskParts = { ("pass", "通行证任务"), ("normal", "普通任务"), ("club", "俱乐部任务") };
        string taskPart = "pass";

        /// <summary>On the home page: the first task of the day that is still open, once the server has told; a press leads to the tasks, its button to where it is done.</summary>
        void NameTask(RectTransform strip, Text words, RectTransform go) => SeasonQuietly(async () =>
        {
            if (!server.LoggedIn || !server.Me.onboarded) return;
            var list = await server.Quests();
            var next = list.quests.FirstOrDefault(one => one.group == "pass" && !one.locked && one.completedAt == 0) ?? list.quests.FirstOrDefault(one => one.group == "normal" && !one.locked && one.completedAt == 0);
            if (!strip || next == null) return;
            words.text = $"{GameLanguage.Translate(next.title)}   {next.value}/{next.target}";
            void Tasks() { taskPart = next.group; OpenTasks(); }
            Clickable(strip.GetComponent<Slant>(), Tasks);
            var pressed = go.GetComponent<Button>().onClick;
            pressed.RemoveAllListeners();
            pressed.AddListener(() => (Place(next) ?? Tasks)());
            go.GetComponent<PressSound>().kind = PageSounds.Kind.click;
            go.GetComponentInChildren<Text>().text = "去完成";
        });

        /// <summary>Where a task is done: at the tracks, or in the game with the most rooms that count for it; null for one of the original's own.</summary>
        Action Place(Quest task)
        {
            if (task.channels.Contains("timeAttack")) return OpenTracks;
            var rooms = RoomModes.All.Where(mode => mode.channels.All(task.channels.Contains)).OrderByDescending(mode => mode.channels.Length).FirstOrDefault();
            return rooms == null ? null : () => OpenRooms(rooms.id);
        }

        void OpenTasks()
        {
            if (NeedsStarter()) return;
            Run(async () =>
            {
                var from = page;
                await SeasonPak.Open();
                QuestList list;
                try { list = await server.Quests(); }
                catch (ServerException refused) when (!refused.EndsLogin) { Tell("任务：" + SocialBook.Refusal(refused)); return; }
                if (page != from) return;
                await MyRoomBook.Open();
                if (list.quests.All(one => one.group != taskPart)) taskPart = "normal";
                ShowTasks(list, SeasonBook.Fresh(list.quests, server.Me.account.username));
            });
        }

        void ShowTasks(QuestList list, HashSet<int> fresh)
        {
            Begin(TasksTitle, home);
            menus.Sidebar(taskParts, taskPart, id => { taskPart = id; ShowTasks(list, fresh); });
            Money(-24);
            var own = list.quests.Where(one => one.group == taskPart && (taskPart != "club" || list.hasClub)).ToArray();
            Label(taskPart switch { "pass" => "完成任务获得通行证积分，每天 06:00 更新。前一阶段完成后开放下一阶段。", "club" => "加入俱乐部后开放的任务。", _ => "完成任务即可获得奖励，奖励会发往奖励箱。" }, page, TopLeft, new Vector2(Inner, -96), new Vector2(EventsWide - 260, 54), 24, TextAnchor.MiddleLeft, Soft).Fitted();
            if (taskPart == "pass") Push(page, PassTitle, TopRight, new Vector2(-24, -96), new Vector2(230, 58), Look.Main, 27, OpenPass);
            Grid(own.Length, taskPart == "club" && !list.hasClub ? SeasonBook.Plain(SeasonPak.Word("quests.clubQuestNotOpen")) : "现在没有任务。", 166, 142, (card, i) =>
            {
                var one = own[i];
                bool done = one.completedAt > 0;
                float wide = card.sizeDelta.x, prizes = 118 * Mathf.Max(1, one.rewards.Length);
                CardGround(card);
                string stage = one.group == "pass" ? $"{i + 1}阶段　" : one.reset switch { "daily" => "每日　", "weekly" => "每周　", _ => "" };
                Said(card, $"<color=#3d8ff7>{GameLanguage.Translate(stage)}</color>{GameLanguage.Translate(one.title)}{(fresh.Contains(one.id) && !done && !one.locked && one.group != "pass" ? "　<color=#f25c66>NEW</color>" : "")}", 22, -6, wide - prizes - 230, 44, 29, Ink);
                string prior = one.group == "pass" ? SeasonPak.Word("quests.CloseDaily") : SeasonPak.Word("quests.kPrevQuestComplete", GameLanguage.Translate(list.quests.FirstOrDefault(other => other.id == one.pre)?.title ?? ""));
                Said(card, one.locked ? prior : one.mission is { Length: > 0 } ? one.mission : one.desc, 22, -48, wide - prizes - 230, 32, 22, Quiet);
                Gauge(card, 22, -96, wide - prizes - 510, 16, one.Percent / 100f);
                Said(card, SeasonBook.Progress(one, key => SeasonPak.Raw("quests." + key)), wide - prizes - 478, -84, 270, 40, 21, Quiet);
                Said(card, done ? "已完成" : one.locked ? "未开放" : one.Percent + "%", wide - prizes - 200, 0, 176, card.sizeDelta.y, 30, done ? Done : one.locked ? Quiet : Blue, TextAnchor.MiddleCenter);
                for (int k = 0; k < one.rewards.Length; k++) TaskPrize(card, new Vector2(-14 - (one.rewards.Length - 1 - k) * 118, 0), one.rewards[k]);
                Clickable(card.GetComponent<Slant>(), () => Ask(one.title, $"{one.desc.Replace("|", "\n")}\n{(one.mission ?? "").Replace("|", "\n")}\n任务时间　{SeasonBook.Period(one)}", "确定", null));
            }, least: 1300);
        }

        void TaskPrize(RectTransform card, Vector2 at, QuestReward one)
        {
            var place = At("Prize", card, new Vector2(1, 0.5f), at, new Vector2(108, 108));
            Framed(place, Pale, new Color(0.3f, 0.46f, 0.86f), new Color(0.17f, 0.24f, 0.55f), 8, 2);
            Clickable(place.GetComponent<Slant>(), () => Tell(SeasonBook.Told(one)));
            string count = null;
            if (one.passPoints > 0) { SeasonPak.Show(place, Center, new Vector2(0, 8), new Vector2(56, 56), "pass-point"); count = one.passPoints.ToString(); }
            else if (one.currency is { Length: > 0 } coin)
            {
                if (coin == "rp") SeasonPak.Show(place, Center, new Vector2(0, 8), new Vector2(84, 60), "RP"); else Coin(place, Center, new Vector2(0, 8), 58, coin);
                count = one.count > 0 ? one.count.ToString() : null;
            }
            else if (one.emblem > 0) Sign(place, Center, Vector2.zero, new Vector2(88, 88), "e-" + one.emblem);
            else { SeasonPak.Goods(place, 88, one.category, one.itemId); count = one.count > 1 ? "×" + one.count : null; }
            if (count != null) Label(count, place, Bottom, new Vector2(0, 2), new Vector2(100, 32), 24, TextAnchor.MiddleCenter, Color.white).Outlined(Navy, 1.5f);
        }
    }
}
