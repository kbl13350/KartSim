using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>在线有礼, 天降财神 and 签到任务 (client/src/season/timed.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed class OnlinePage : SeasonPage
        {
            public override void Tick() => hall.Again();

            public override void Paint(SeasonHall u)
            {
                long now = Now, day = Desk.View.account.day;
                var event_ = Book.online.FirstOrDefault(one => one.Open(now)) ?? Book.online.FirstOrDefault(one => one.from > now) ?? Book.online[^1];
                State.onlineClaims.TryGetValue(event_.id, out int count);
                State.online.TryGetValue(event_.id, out long total);
                var reward = Desk.Reward(event_.stocks[0]);
                bool active = event_.Open(now);
                long until = Math.Min(event_.until, day + event_.end * 60000L);
                bool today = active && now >= day + event_.start * 60000L && now < until;
                int remaining = (int)Math.Max(0, (until - now + 59999) / 60000), first = count / 10 * 10;
                string hour = (remaining / 60).ToString("00");

                void Step(int i, WebNode node, Rect at)
                {
                    bool claimed = i <= count, ready = total >= i * (long)event_.minutes * 60000 && active && !claimed;
                    u.Draw("online", new Easel.Hooks
                    {
                        visible = (name, _) => name.StartsWith("getReward") && name.Length > 9 && char.IsDigit(name[9]) ? ready && i == count + 1 : name.StartsWith("receiveDone") ? claimed : null,
                        picture = name => name == "panelType" ? "playtime_itemslot_normal_" + (claimed ? "완료" : ready ? "활성" : "일반") : null,
                        label = name => name switch { "needTime" => event_.minutes * i + "分", "rewardStockName" => reward.name, _ => null },
                        after = (name, place) => { if (name == "rewardStockItem") u.Item(reward.items[0], place); },
                        button = name => name.StartsWith("getReward") && name.Length > 9 && char.IsDigit(name[9]) ? (() => hall.Do("online", null, event_.id), Busy, false, "领取") : null,
                    }, 0, 0, node);
                }

                u.Draw("online", new Easel.Hooks
                {
                    label = name => name switch
                    {
                        "eventTitle" => event_.title, "eventPeriod" => u.Word("online", "addTimeEventPeriod") + event_.Dates, "totalAddTime" => total / 60000 + "分",
                        "curAddTimeHour1" => hour[..1], "curAddTimeHour2" => hour[1..2], "curAddTimeMin" => (remaining % 60).ToString("00"),
                        "eventInfo" => $"每天 {SeasonBook.Clock(event_.start)} ~ {SeasonBook.Clock(event_.end)}，在线每满 {event_.minutes} 分钟可领取 {reward.items.Told()}。|" + (active
                            ? today ? "点击已激活的领取按钮获得奖励，活动期间累计时间不会重置。" : "当前不在累计时段，活动期间可领取已解锁的奖励。" : now < event_.from ? "活动尚未开始" : "活动已经结束。"),
                        _ => null,
                    },
                    draw = (name, node, at) =>
                    {
                        if (!name.StartsWith("step") || !int.TryParse(name[4..], out int step)) return false;
                        foreach (var part in node.parts ?? Array.Empty<WebNode>()) Step(first + step, part, at);
                        return true;
                    },
                    button = name => name == "closeButton" ? (Leave, false, false, "关闭") : null,
                });
            }
        }

        sealed class JackpotPage : SeasonPage
        {
            public override void Tick() => hall.Again();

            public override void Paint(SeasonHall u)
            {
                var j = Book.jackpot;
                var account = Desk.View.account;
                long now = Now, start = Math.Max(j.from, account.day + j.start * 60000L), end = Math.Min(j.until, account.day + j.end * 60000L);
                long countdown = Math.Max(0, ((now < start ? start - now : end - now) + 999) / 1000);
                var items = Desk.Goods(account.jackpot <= j.winners ? j.all.Concat(j.stocks) : j.all).ToArray();
                (Action, bool, bool, string)? Exit(string name) => name == "okButton" ? (Leave, false, false, "确定") : null;
                if (account.jackpot > 0)
                {
                    u.Draw("jackpotPrize", new Easel.Hooks
                    {
                        after = (name, at) => { if (name == "itemList") for (int i = 0; i < items.Length; i++) u.Item(items[i], new Rect(at.x + (at.width - items.Length * 200) / 2 + i * 200, at.y, 200, at.height)); },
                        label = name => name == "systemMsg" ? $"天降财神第 {account.jackpot} 名|{items.Told()}|请在奖励箱中确认。" : null, button = Exit,
                    });
                    return;
                }
                string status = now >= j.until ? "活动已结束" : account.jackpot == 0 ? now >= end ? "正在开奖" : "今日已参加，等待开奖" : now < start ? "距开始" : "今天未参加";
                u.Draw("jackpot", new Easel.Hooks
                {
                    label = name => name switch
                    {
                        "titleMsg" => "你是幸运儿吗！大奖在等着你哦！",
                        "systemMsg" => $"{status}{(countdown > 0 ? "（剩余秒数）" : "")}|{j.Dates}|每天 {SeasonBook.Clock(j.start)} ~ {SeasonBook.Clock(j.end)} 期间在线可参加。|前 {j.winners} 名 {Desk.Goods(j.stocks).Told()}|参与奖励 {Desk.Goods(j.all).Told()}", _ => null,
                    },
                    draw = (name, node, at) => { if (name != "curPoint") return false; u.Board.Digits(node, countdown.ToString("00000000"), at); return true; },
                    button = Exit,
                });
            }
        }

        sealed class AttendPage : SeasonPage
        {
            int center, row;
            bool list;
            SeasonAttend Event => Book.attend;
            int Today => Math.Min(Event.stages.Length, State.attendance + (State.lastVisit >= Desk.View.account.day ? 0 : 1));

            public override void Begin() => center = Today;

            public override void Leave()
            {
                if (!list) { hall.Close(); return; }
                list = false;
                hall.Again();
            }

            void Turn(int step)
            {
                if (list) row = Mathf.Clamp(row + step, 0, Mathf.Max(0, Event.stages.Length - 10)); else center = Mathf.Clamp(center + step, 1, Event.stages.Length);
                hall.Again();
            }

            public override void Turn(int step, Vector2 at) => Turn(step);
            public override void Key(Keyboard keys) { if (keys.rightArrowKey.Struck()) Turn(1); if (keys.leftArrowKey.Struck()) Turn(-1); }

            public override void Paint(SeasonHall u)
            {
                var s = State;
                var t = Event;
                long day = Desk.View.account.day, distance = s.Of("distance." + day), goal = t.goals.ElementAtOrDefault(Math.Max(0, s.attendance - 1));
                bool can = !Busy && s.lastVisit < day && t.Open(Now) && s.attendance < t.stages.Length, success = goal > 0 && distance >= goal && s.lastVisit >= day;
                int today = Today;
                string Labels(string name, int at)
                {
                    if (at < 1 || at > t.stages.Length) return "";
                    var stage = t.stages[at - 1];
                    return name switch { "attendCount" => SeasonBook.Filled(u.Word("attend", "attendCount"), at), "normalRewardName" => Desk.Goods(stage.stocks).Told(), "upgradeRewardName" => at == 1 ? "" : Desk.Goods(stage.upgrade).Told(), _ => null };
                }

                void Slot(WebNode node, Rect at, int number)
                {
                    var stage = t.stages[number - 1];
                    bool claimed = number <= s.attendance, current = number == today, later = number > 1;
                    long before = later ? t.goals.ElementAtOrDefault(number - 2) : 0;
                    bool upgrade = later && before > 0 && (number == s.attendance + 1 && s.Of("distance." + s.lastVisit) >= before || s.Has("attendUpgrade." + number));
                    u.Draw("attend", new Easel.Hooks
                    {
                        label = name => Labels(name, number),
                        visible = (name, _) => name switch
                        {
                            "today" => current, "tomorrow" => number == today + 1, "normal" => true, "upgrade" or "rewardItemTypeUpgrade" => later, "alreadyGetRewardNormal" => claimed, "alreadyGetRewardUpgrade" => claimed && upgrade,
                            "missionFail" => later && claimed && !upgrade, "missionProgressUpgrade" => later && !claimed && !upgrade, "missionSuccess" => false, _ => null,
                        },
                        after = (name, place) =>
                        {
                            if (name is not ("normal" or "upgrade")) return;
                            var items = Desk.Goods(name == "normal" ? stage.stocks : stage.upgrade).ToArray();
                            u.Item(items.FirstOrDefault(), new Rect(place.x, place.y + 14, place.width, 108), items.Told());
                        },
                    }, at.x - node.at[0], at.y - node.at[1], node);
                    if (number == 1) u.Rich(u.Word("attend", "firstDayNotice"), new Rect(at.x, at.y + 285, at.width, 82), 14, 0x404b5f, 0);
                    if (!current || !can) return;
                    var button = new Rect(at.x + 10, at.y + 186, at.width - 20, 36);
                    u.Art("button_" + (u.Board.StateOf("领取道具") + 1), button);
                    u.Rich(u.Word("attend", "getAttendReward"), button, 16, 0x5f4c10, 0);
                    u.Board.Press("领取道具", button.x, button.y, button.width, button.height, () => hall.Do("attend", done: _ => center = Today));
                }

                u.Draw("attend", new Easel.Hooks
                {
                    visible = (name, _) => name switch { "slotFirst" => center == 1, "slotLast" => center == t.stages.Length, "missionSuccessStar" or "missionSuccessStr" => success, "upgradeRewardName" => false, _ => null },
                    label = name => name switch
                    {
                        "eventDate_allUser" => t.Dates, "lblMissionTitle" => success ? u.Word("attend", "complete") : goal == 0 ? u.Word("attend", "lastDayQuestNotice") : $"多人游戏累计行驶 {goal / 1000.0:0.###} 公里",
                        "lblMissionCount" => goal > 0 ? $"{distance / 1000.0:0.00} / {goal / 1000.0:0.###} km" : "", _ => null,
                    },
                    draw = (name, node, at) =>
                    {
                        if (name.Length != 6 || !name.StartsWith("slot_") || !char.IsDigit(name[5])) return false;
                        int number = center + name[5] - '0' - 2;
                        if (number >= 1 && number <= t.stages.Length) Slot(node, at, number);
                        return true;
                    },
                    button = name => name switch
                    {
                        "leftBtn" => (() => Turn(-1), center == 1, false, "上一次"), "rightBtn" => (() => Turn(1), center == t.stages.Length, false, "下一次"),
                        "missionAttendReward_allUser" => (() => { list = true; hall.Again(); }, false, false, "签到奖励"), "ok" => (Leave, false, false, "关闭"), _ => null,
                    },
                });
                if (!list) return;
                u.Modal();
                u.Draw("attendRewards", new Easel.Hooks
                {
                    after = (name, at) =>
                    {
                        if (name != "listRewardItems") return;
                        foreach (var (stage, i) in t.stages.Skip(row).Take(10).Select((stage, i) => (stage, i)))
                            u.Draw("attendRow", new Easel.Hooks { visible = (key, _) => key == "todayRewardBG" ? stage.level == today : null, label = key => Labels(key, stage.level) }, at.x, at.y + i * 42);
                        u.Bar(new Rect(at.x + 900, at.y, 12, 410), row, t.stages.Length - 10, 10, to => { row = to; u.Again(); });
                    },
                });
            }
        }
    }
}
