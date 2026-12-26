using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>回归任务: the wishes of 黑妞 and her promise (client/src/season/return.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed class ReturnPage : SeasonPage
        {
            bool promise;
            int preview, choice, claim, stock;
            long again;

            public override void Begin() => promise = State.returnAt == 0;

            public override void Leave()
            {
                if (preview == 0 && claim == 0) { hall.Close(); return; }
                preview = claim = stock = 0;
                hall.Again();
            }

            public override void Tick()
            {
                long now = Now;
                var wishes = State.wishes;
                if (now >= again && (now >= Desk.View.account.day + SeasonBook.Day || wishes.day > 0 && now >= wishes.day + SeasonBook.Day))
                {
                    again = now + 30000;
                    claim = stock = 0;
                    hall.Quiet(Desk.Refresh());
                }
                else if (wishes.cards?.Any(one => one.complete && one.stock == 0) == true) hall.Again();
            }

            SeasonTask Task(int id) => Book.tasks.FirstOrDefault(one => one.group == "return" && one.id == id);
            string Said(string key, params object[] values) => SeasonBook.Filled(hall.Word("back", key), values);

            string Left(string key, long time)
            {
                string[] parts = SeasonBook.Beijing(time - 1).Split(' ', '-', ':');
                return Said(key, new object[] { Math.Max(0, (time - Now + SeasonBook.Day - 1) / SeasonBook.Day) }.Concat(parts).ToArray());
            }

            SeasonPromise Offer => Book.promises.FirstOrDefault(one => State.promiseTarget is { Length: > 0 } target ? one.target == target : one.target == "return" ? State.returnAt > 0 : one.Open(Desk.View.account.createdAt));

            void Pay(SeasonTask wish, bool skip)
            {
                var back = Book.back;
                int price = State.wishes.changed > 0 ? back.cost.count : 0;
                string words = Said($"ask{(price > 0 ? "Paid" : "Free")}Mission{(skip ? "Complete" : "Reroll")}") + (price > 0 ? $"|{back.cost.name} {Desk.Held(back.cost)} / {price}" : "");
                hall.Do(skip ? "wishComplete" : "wishChange", State.wishes.day.ToString(), wish.id, words, done: _ => { if (skip && wish.stocks.Length > 1) (claim, stock) = (wish.id, 0); }, more: new JObject { ["price"] = price });
            }

            void Slots(SeasonHall u, Rect box, SeasonTask wish, bool large, int awarded = 0)
            {
                int side = large ? 90 : 60, gap = large ? 10 : 5;
                float start = (box.width - side * wish.stocks.Length - gap * (wish.stocks.Length - 1)) / 2;
                for (int i = 0; i < wish.stocks.Length; i++)
                {
                    int id = wish.stocks[i];
                    var reward = Desk.Reward(id);
                    var item = reward.items[0];
                    u.Draw(large ? "backPick" : "backSlot", new Easel.Hooks
                    {
                        label = name => name == "itemCount" ? item.count > 1 ? "x" + item.count : "" : null, after = (name, at) => { if (name == "itemPanel") u.Item(item, at, reward.items.Told()); },
                        visible = (name, _) => name == "rewardCheck" ? (large ? stock : awarded) == id : null,
                        button = name => large && name == "rewardSlotName" ? (() => { stock = id; u.Again(); }, Busy, false, reward.name) : null,
                    }, box.x + start + i * (side + gap), box.y);
                }
            }

            void Missions(SeasonHall u, Rect box, bool active)
            {
                var (s, back) = (State, Book.back);
                var w = s.wishes;
                u.Draw("backMissions", new Easel.Hooks
                {
                    label = name => name switch
                    {
                        "addCount" => Said("addMissionCountTotal", w.total), "missionPeriodLast" => Left(name, back.until),
                        "diziniGuide_Desc1" when !active => s.returnAt > 0 ? "今日心愿已结束" : $"离线{back.offline}天后回归的车手可参加。", _ => null,
                    },
                    draw = (name, _, at) =>
                    {
                        if (name == "addCountProgressBarCover")
                        {
                            int n = back.stages.Count(one => w.total >= one.level), next = n < back.stages.Length ? back.stages[n].level : w.total, last = n > 0 ? back.stages[n - 1].level : 0;
                            float height = Mathf.Clamp(Mathf.Floor((n - 1 + (w.total - last) / (float)Math.Max(1, next - last)) * 77 + 10.5f), 0, at.height);
                            if (height > 0) u.Cut("returnUser_bar", at, new Rect(at.x, at.y, at.width, height));
                            return true;
                        }
                        if (name.StartsWith("missionCardAttach"))
                        {
                            var card = w.cards?.ElementAtOrDefault(name[^1] - '0');
                            if (card != null && Task(card.id) is { } wish) Card(u, wish, card, at, active);
                            return true;
                        }
                        if (!name.StartsWith("addCountRewardCon")) return false;
                        int index = name[^1] - '1';
                        var stage = back.stages[index];
                        var reward = Desk.Reward(stage.stocks[0]);
                        u.Draw("backExtra", new Easel.Hooks
                        {
                            visible = (one, _) => one switch { "addCountSlotCheck" => w.total >= stage.level, "addCountSlotCurrent" => w.total < stage.level && w.total >= (index > 0 ? back.stages[index - 1].level : 0), _ => null },
                            label = one => one switch { "addCountNum" => Said("addMissionCountEach", stage.level), "itemCount" => reward.items[0].count > 1 ? "x" + reward.items[0].count : "", _ => null },
                            after = (one, place) => { if (one == "itemPanel") u.Item(reward.items[0], place, reward.items.Told()); },
                        }, at.x, at.y);
                        return true;
                    },
                }, box.x, box.y);
            }

            void Card(SeasonHall u, SeasonTask wish, WishCard card, Rect at, bool active)
            {
                bool ready = card.complete && card.stock == 0, locked = Busy || !active || card.complete;
                u.Draw("backCard", new Easel.Hooks
                {
                    visible = (name, _) => name switch { "missionClearBg" => card.complete, "missionClear_Click" => ready, _ when name.StartsWith("selectReward_Blink") => ready && name[^1] - '0' == 1 + Now / 1000 % 2, _ => null },
                    label = name => name switch
                    {
                        "diziniLine" => Said("diziniLine" + wish.id), "missionDesc" => wish.desc + (wish.goal > 1 ? $"|{card.progress} / {wish.goal}" : ""), "rewardTitle" => Said(wish.stocks.Length > 1 ? "missionRewardType_Select" : "missionRewardType_Single"),
                        "missionClear_Guide" => Said(ready ? "missionClear_RewardNotSelect" : "missionClear_CheckRewardBox"), _ => null,
                    },
                    after = (name, place) => { if (name == "rewardSlotCon") Slots(u, place, wish, false, card.stock); },
                    button = name => name switch
                    {
                        "missionShorcut" => (() => hall.Follow(wish), locked, false, Said("missionShortCut")), "missionPaidComplete" => (() => Pay(wish, true), locked, false, Said("paidComplete")), "missionChange" => (() => Pay(wish, false), locked, false, Said("missionReroll")),
                        "missionClear_Click" => (() => { (claim, stock) = (wish.id, 0); u.Again(); }, Busy || !active, false, Said("claimReward")), _ => null,
                    },
                }, at.x, at.y);
            }

            void Rewards(SeasonHall u, SeasonPromise target, int days, bool special, Rect at, bool check)
            {
                var chosen = target.choices.First(one => one.days == days);
                var stages = chosen.stages.Where(one => !special || one.upgrade?.Length > 0).ToArray();
                int many = chosen.stages.Length;
                float width = special ? 184 : 203, height = special ? 156 : 540 / (many / 5f) - 6;
                for (int i = 0; i < stages.Length; i++)
                {
                    var stage = stages[i];
                    var reward = Desk.Reward((special ? stage.upgrade : stage.stocks)[0]);
                    bool ready = preview == 0 && !special && check && stage.level == State.promiseCount + 1;
                    u.Draw(special ? "promiseBonus" : "promise" + days, new Easel.Hooks
                    {
                        visible = (name, _) => name == "complete" ? preview == 0 && stage.level <= State.promiseCount : null, label = name => name switch { "daysLbl" => Said(special ? "promiseSpecialDays" : "promiseDays", stage.level), "stockNameLbl" => reward.name, _ => null },
                        after = (name, place) =>
                        {
                            if (name != "rewardSlotName") return;
                            float size = Mathf.Min(145, place.height - 78);
                            u.Item(reward.items[0], new Rect(place.x + (place.width - size) / 2, place.y + (place.height - size) / 2, size, size));
                            u.Note(place, reward.items.Told());
                        },
                        button = name => name == "rewardSlotName" && ready ? (() => hall.Do("checkin"), Busy, false, Said("claimReward")) : null,
                    }, at.x + (special ? 0 : i % 5 * (width + 6)), at.y + (special ? i : i / 5) * (height + 6));
                }
            }

            public override void Paint(SeasonHall u)
            {
                var s = State;
                long now = Now;
                var offer = Offer;
                var target = offer ?? Book.promises[0];
                var plan = target.choices.FirstOrDefault(one => one.stages.Length == s.promiseDays);
                long end = plan != null ? Math.Min(target.until, (s.promiseAt + 28800000) / SeasonBook.Day * SeasonBook.Day - 28800000 + plan.days * SeasonBook.Day) : target.until;
                bool active = s.returnAt > 0 && Book.back.Open(now) && s.wishes.cards?.Length > 0, eligible = offer != null && target.Open(now) && now < end;
                bool check = eligible && plan != null && !s.Has("promise." + Desk.View.account.day) && s.promiseCount < s.promiseDays, pending = s.wishes.cards?.Any(one => one.complete && one.stock == 0) == true;

                void Kind(Rect box, WebNode node, string name, PromiseChoice one)
                {
                    int days = one.days;
                    var reward = Desk.Reward(one.stages[^1].stocks[0]);
                    u.Draw("promise", new Easel.Hooks
                    {
                        visible = (id, _) => id switch { "effectImg" => choice == days, "shadowImg" => choice != 0 && choice != days, _ => null }, label = id => id == "stockNameLbl" ? reward.name : null,
                        button = id => id == name ? (() => { choice = days; u.Again(); }, Busy, choice == days, one.stages.Length + "天") : id == "previewBtn" + days ? (() => { preview = days; u.Again(); }, false, false, one.stages.Length + "天奖励预览") : null,
                        after = (id, at) => { if (id == "itemAttachWnd") u.Item(reward.items[0], new Rect(at.x + 81, at.y + 102, 112, 104), reward.items.Told()); },
                    }, box.x, box.y, node);
                }

                void Promises(Rect box) => u.Draw("promise", new Easel.Hooks
                {
                    visible = (name, _) => name switch { "promiseRewardWnd" => plan != null, "promiseSelectWnd" => plan == null, _ => null },
                    label = name => name switch { "promisePeriod" => Left(name, end), "loginDaysLbl" => Said("promiseLoginDays", s.promiseCount), _ => null },
                    draw = (name, node, at) =>
                    {
                        if (name == "specialAttachWnd" && plan != null) Rewards(u, target, plan.days, true, at, check);
                        if (name == "rewardAttachdWnd" && plan != null) Rewards(u, target, plan.days, false, at, check);
                        else if (name == "promiseType")
                            foreach (var part in node.parts ?? Array.Empty<WebNode>()) { if (int.TryParse((part.name ?? "").Replace("promiseType", ""), out int days) && target.choices.FirstOrDefault(one => one.days == days) is { } one) Kind(box, part, part.name, one); }
                        else return false;
                        return true;
                    },
                    button = name =>
                    {
                        if (name != "promiseSelectTypeBtn") return null;
                        int days = target.choices.FirstOrDefault(one => one.days == choice)?.stages.Length ?? 0;
                        return (() => hall.Do("promise", null, days, $"确定与黑妞约定登录{days}天吗？"), days == 0 || !eligible || Busy, false, Said("promiseSelectOpenDays"));
                    },
                }, box.x, box.y);

                u.Draw("back", new Easel.Hooks
                {
                    visible = (name, _) => name switch { "showNotice1" => pending, "showNotice2" => eligible && (plan == null || check), _ => null },
                    draw = (name, _, at) =>
                    {
                        if (name == "missionAttachWnd") { if (!promise) Missions(u, at, active); }
                        else if (name == "promiseAttachWnd") { if (promise) Promises(at); }
                        else return false;
                        return true;
                    },
                    button = name => name switch
                    {
                        "exitBtn" => (Leave, false, false, "关闭"), "tabbtn1" => (() => { promise = false; u.Again(); }, Busy || s.returnAt == 0, !promise, Said("diziniMission")), "tabbtn2" => (() => { promise = true; u.Again(); }, Busy, promise, Said("promiseEvent")), _ => null,
                    },
                });
                if (preview > 0)
                {
                    int days = preview;
                    u.Modal();
                    u.Draw("promisePreview", new Easel.Hooks
                    {
                        visible = (name, _) => name == "promiseEventReward" ? true : null, button = name => name == "exitBtn" ? (Leave, false, false, "关闭") : null,
                        after = (name, at) => { if (name is "popupRewardAttachdWnd" or "popupSpecialAttachWnd") Rewards(u, target, days, name == "popupSpecialAttachWnd", at, check); },
                    });
                }
                if (claim == 0 || Task(claim) is not { } wish) return;
                u.Modal();
                u.Draw("backSelect", new Easel.Hooks
                {
                    label = name => name == "missionRewardSelectGuide1" ? Said(name, wish.desc) : null, after = (name, at) => { if (name == "rewardSelectSlotCon") Slots(u, at, wish, true); },
                    button = name => name switch
                    {
                        "cancel" => (Leave, false, false, "关闭"), "ok" => (() => hall.Do("wishClaim", s.wishes.day.ToString(), claim, more: new JObject { ["stock"] = stock }, done: _ => preview = claim = stock = 0), stock == 0 || Busy, false, Said("claimReward")), _ => null,
                    },
                });
            }
        }
    }
}
