using System;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>赛车探险队, the largest window of 小屋 (my-room-expedition.ts): the missions of the week, who goes, and what they bring back.</summary>
    sealed partial class DesktopPages
    {
        sealed partial class House
        {
            const float PickWide = 172, PickHigh = 194;

            string Called(int category, int id, string system = null) => NameOf(of.Named(new OwnedItem { category = category, itemId = id, systemKey = system }));

            async Awaitable Expedition()
            {
                if (visit.Visiting) return;
                const float step = 188, left = 144, top = 261, high = 560;
                var team = new Expeditions(server) { Notice = async (title, words) => await of.Message(title, words) };
                await team.Load();
                if (!Here) return;
                await Open(done =>
                {
                    RectTransform window = null;
                    Easel board = null, list = null;
                    float at = 0;
                    float Whole() => (team.View.missions.Length + (Adds() ? 1 : 0)) * step;
                    void Shut() { if (team.Busy) return; team.Changed = () => { }; of.Lower(window); done(); }
                    team.Changed = () => { if (!window) return; at = Mathf.Clamp(at, 0, Mathf.Max(0, Whole() - high)); board.beat = list.beat = team.View.missions.Length == 0 || team.View.missions.Any(one => one.state == "running") ? 1 : 0; board.Again(); list.Again(); };
                    window = of.Raise("赛车探险队", Shut);
                    board = Paint(window, b => b.Tree(windows["expedition"], Main(b)));
                    list = Paint(window, b =>
                    {
                        int i = 0;
                        foreach (var mission in team.View.missions) Card(b, mission, top + i++ * step - at);
                        if (Adds()) Card(b, null, top + i * step - at);
                    }, "Missions", true, left - 4, top - 4, 612, 568);
                    foreach (var one in new[] { board, list }) one.rolled = (mouse, pixels) => { if (new Rect(left, top, 604, high).Contains(mouse)) { at += pixels; team.Changed(); } };
                    team.Changed();
                    board.Now(); list.Now();
                    bool Adds() => team.Addable > 0 || team.View.missions.Length > 0;

                    // ---- the right side: the chosen mission

                    Easel.Hooks Main(Easel b)
                    {
                        var mission = team.Mission;
                        string state = team.State(mission);
                        var draft = mission != null && team.Waits(mission) ? team.DraftOf(mission) : null;
                        bool car = false;
                        int place = -1;
                        string prize = null;
                        Expeditions.Member member = null;
                        return new Easel.Hooks
                        {
                            loose = true,
                            visible = (name, _) =>
                            {
                                if (name.StartsWith("selectedExpeditionCrewCon_")) { place = name[^1] - '0'; member = draft?.members[place]; }
                                if (name == "selectedExpeditionFriendCon") place = 3;
                                if (name.StartsWith("rewardContainer_")) prize = name[16..];
                                bool full = member?.Full == true;
                                return name switch
                                {
                                    "expeditionContainer" or "bonusTimeRewardContainer" or "startBtn" => draft != null,
                                    "autoFillBtn" => draft != null && !draft.members.Any(one => one.Full), "autoFillOffBtn" => draft != null && draft.members.Any(one => one.Full),
                                    "expeditionInprogressContainer" => state == "running", "expeditionWaitForGetRewardContainer" => state == "done",
                                    "expeditionAllCompleteMissionContainer" => mission == null && team.AllDone, "expeditionNoAvailableMissionContainer" => mission == null && !team.AllDone,
                                    "coupleIcon" => false, "selectCrewBtn" => !full, "deleteCrewBtn" or "selectCrewBgBtn" or "selectKartBgBtn" => full, "specificIcon" => full, "12TuningLevel" => member?.kart?.level > 0,
                                    "selectFriendBtn" => draft?.friend == null, "deleteFriendBtn" or "selectFriendBgBtn" => draft?.friend != null,
                                    "rewardContainer_Rp" => mission?.exp > 0, "rewardContainer_Lucci" => mission?.lucci > 0, "rewardContainer_Stock" => mission?.reward.items.Length > 0, _ => null,
                                };
                            },
                            draw = (name, node, box) =>
                            {
                                if (name == "selectCrewBgBtn") car = false;
                                if (name == "selectKartBgBtn") car = true;
                                switch (name)
                                {
                                    case "missionList": return true;
                                    case "selectedCrew":
                                        if (member?.Full == true) b.Thing(car ? Server.KartSlot : 1, car ? member.kart.itemId : member.character.itemId, box.x, box.y, box.width, box.height, 1, 150);
                                        return true;
                                    case "selectedFriend":
                                        if (draft?.friend != null) b.Thing(1, draft.friend.character, box.x, box.y + 16, box.width, box.height - 16, 1, box.height - 16);
                                        return false;
                                    case "missionProgressBar": Part(b, node, box, mission == null ? 0 : team.Done(mission, team.Left(mission))); return true;
                                    case "missionResetProgressBar": b.Art(node.picture, box.x, box.y, box.width * team.WeekDone, box.height, null, team.WeekDone > 0 ? 1 : 0); return true;
                                    case "rewardPanel":
                                        if (prize == "Stock") { var item = mission.reward.items[0]; if (!b.Sign(item.category, item.itemId, box.x, box.y, box.width, box.height, 1.5f)) b.Fit(windows.Art("icon_rewardBox"), box.x, box.y, box.width, box.height, 2); }
                                        else b.Fit(windows.Art(prize == "Rp" ? "icon_rp" : "icon_lucci"), box.x, box.y, box.width, box.height, 2);
                                        return true;
                                }
                                return false;
                            },
                            picture = name => name switch
                            {
                                "specificIcon" => $"tag_theme_{(car ? member.kart.specific : member.character.specific)}@zz", "12TuningLevel" => "tuning_mark_s_" + Mathf.Min(5, member.kart.level),
                                "selectCrewBgBtn" => member.character.specific == mission.specific ? "slotItem_character_1" : "slotItem_noReward_1", _ => null,
                            },
                            label = name =>
                            {
                                switch (name)
                                {
                                    case "myTokenLbl": return team.View.tokens.ToString();
                                    case "missionCountLbl": return $"[color:255 22 225 255]{team.View.started}[/color]/{team.View.limit}";
                                    case "friendNameLbl": return draft?.friend?.nickname ?? "";
                                    case "missionTrackName": return mission == null ? "" : Content.Known(mission.trackId)?.title ?? mission.trackId;
                                    case "missionTime": return mission == null ? "" : team.Span(team.Left(mission));
                                    case "missionReduceTimeBtn": return team.View.rules.basic.reduceTimeTokens.ToString();
                                    case "missionCompleteBtn": return mission == null ? "" : team.CompleteCost(mission).ToString();
                                    case "missionResetTime": return team.WeekLeft;
                                    case "bonusTime": return draft == null ? "" : team.TimeWords(team.Bonus(mission).time);
                                    case "bonusReward": return draft == null ? "" : team.RewardWords(team.Bonus(mission).reward);
                                    case "bonusDesc":
                                        if (state == "done") return prize switch { "Rp" => "经验 +" + mission.exp, "Lucci" => "金币 +" + mission.lucci, _ => Expeditions.NameOf(mission.reward.items[0]) };
                                        if (place == 3) return draft?.friend == null ? "" : team.RewardWords(team.ByFriend(mission, draft.friend.specific));
                                        return member?.Full != true ? "" : car ? team.TimeWords(team.ByKart(mission, member.kart).time) : team.RewardWords(team.ByCharacter(mission, member.character.specific));
                                }
                                return null;
                            },
                            button = name =>
                            {
                                bool off = team.Busy;
                                int which = place;
                                return name switch
                                {
                                    "close" => (Shut, off, false, "关闭"),
                                    "autoFillBtn" => (() => team.AutoFill(mission), off, false, "自动填充"), "autoFillOffBtn" => (() => team.Clear(mission), off, false, "全部解除"),
                                    "startBtn" => (() => Go(() => team.Start(mission)), off || !team.Departs(mission), false, "探险队出发"),
                                    "selectCrewBtn" => (() => Pick(team, mission, which), off, false, "队员" + (which + 1)), "selectCrewBgBtn" => (() => Pick(team, mission, which), off, false, "队员角色" + (which + 1)), "selectKartBgBtn" => (() => Pick(team, mission, which), off, false, "队员车辆" + (which + 1)),
                                    "deleteCrewBtn" => (() => { draft.members[which] = new(); team.Changed(); }, off, false, "移除队员" + (which + 1)),
                                    "selectFriendBtn" or "selectFriendBgBtn" => (() => PickFriend(team, mission), off, false, "探险队好友"), "deleteFriendBtn" => (() => { draft.friend = null; team.Changed(); }, off, false, "移除好友"),
                                    "missionReduceTimeBtn" => (() => Tokens(team, mission, "reduce"), off, false, "缩短时间"), "missionCompleteBtn" => (() => Tokens(team, mission, "complete"), off, false, "立即完成"),
                                    "getReward" => (() => Go(() => team.Claim(mission)), off, false, "领取探险奖励"), _ => null,
                                };
                            },
                        };
                    }

                    // ---- the left side: the missions

                    void Card(Easel b, ExpeditionMission mission, float y)
                    {
                        if (y + step < top || y > top + high) return;
                        string state = team.State(mission), key = mission == null ? null : "任务" + mission.slot;
                        bool chosen = mission != null && mission.slot == team.Selected, waits = mission != null && team.Waits(mission), rp = true, off = team.Busy;
                        var (exp, lucci) = mission == null ? (0, 0) : team.Payout(mission);
                        var item = mission?.reward.items.FirstOrDefault();
                        bool over = key != null && b.Near(key);
                        if (key != null) b.Press(key, left, y, 604, 186, () => team.Select(mission.slot), off);
                        b.Tree(windows["mission"], new Easel.Hooks
                        {
                            loose = true,
                            visible = (name, _) =>
                            {
                                if (name.StartsWith("bonus")) rp = name.StartsWith("bonusRp") || rp && !name.StartsWith("bonusLucci");
                                return name switch
                                {
                                    "missionInfoContainer" => mission != null, "missionBuyContainer" => mission == null && !team.AnyWaits && team.Addable > 0, "missionWaitingContainer" => mission == null && team.AnyWaits && team.Addable > 0,
                                    "missionNoneContainer" => mission == null && team.Addable <= 0, "missionListBgSelected" => chosen, "missionListBgOver" => over && !chosen, "missionCardAddTag" => mission?.added == true,
                                    "missionProgressBar" => state == "running", "missionProgressBar_complete" => state == "done", "missionChangeBtn" => waits, "bonusRpContainer" => exp > 0, "bonusLucciContainer" => lucci > 0,
                                    "missionState_InProgressArrow" or "missionCardPanelBg" or "missionCardTutorialBg" or "missionProgressBar_g" => false, _ => null,
                                };
                            },
                            draw = (name, node, box) =>
                            {
                                if (node.picture == "trackFrame" && Content.Known(mission.trackId) is { } track) b.Track(track.card, box.x + 4, box.y + 4, box.width - 8, box.height - 8, 3);
                                if (name == "bonusStock" && item != null && b.Sign(item.category, item.itemId, box.x, box.y, box.width, box.height)) { Count(box); return true; }
                                if (name != "missionProgressBar") return false;
                                Part(b, node, box, team.Done(mission, team.Left(mission)));
                                return true;
                            },
                            picture = name => name switch { "specificIcon" => $"tag_theme_{mission.specific}@zz", "missionState" => state switch { "running" => "mission_tag_y", "done" => "mission_tag_b", "blocked" => "mission_tag_d", _ => "mission_tag_g@zz" }, _ => null },
                            label = name => name switch
                            {
                                "expeditionMissionDesc" => team.Addable > 0 && team.AnyWaits ? MyRoomBook.Word("addMissionDesc_1").Replace("%d", team.Addable.ToString()) : null,
                                "missionBuyBtn" => team.View.rules.basic.addMissionTokens.ToString(), "missionChangeBtn" => team.View.rules.basic.changeMissionTokens.ToString(),
                                "missionStateLbl" => MyRoomBook.Word(state switch { "running" => "inProgress", "done" => "complete", "blocked" => "cannotProgress", _ => "beforeStart" }),
                                "missionTime" => state == "running" ? team.Span(team.Left(mission)) : state == "done" ? MyRoomBook.Word("complete") : mission.hours + "小时",
                                "bonusAmountLbl" => (rp ? exp : lucci).ToString(), _ => null,
                            },
                            after = (name, box) =>
                            {
                                if (name == "specificIcon") b.From(Content.Known(mission.trackId)?.title ?? mission.trackId, box.xMax + 6, box.y + 11, 16, Ink);
                                if (name == "bonusStock" && item != null) Count(box);
                            },
                            button = name => name == "missionChangeBtn" ? (() => Tokens(team, mission, "change"), off, false, "更换任务" + mission.slot) : name == "missionBuyBtn" ? (() => Tokens(team, null, "add"), off || !team.View.canAdd, false, "添加任务") : null,
                        }, left, y);
                        void Count(Rect box) { if (item.count > 1) b.Say("×" + item.count, box.xMax - 4, box.yMax - 18 + 0.8f, 40, 20, 14, 0xffffff, -1, 0, 0.55f, 1, 2); }
                    }
                });

                static async void Go(Func<Awaitable<bool>> what) => await what();
            }

            /// <summary>The first part of a bar, cut and not drawn together.</summary>
            void Part(Easel b, WebNode node, Rect box, float share)
            {
                var picture = windows.Art(node.picture);
                if (share > 0) b.Draw(picture, box.x, box.y, box.width * share, box.height, new Rect(0, 0, picture.width * share, picture.height));
            }

            /// <summary>One card of those who can go: a driver, a kart or a friend.</summary>
            void Choice(Easel b, string tree, string key, int category, int id, int specific, int level, bool match, bool chosen, bool taken, string name, string bonus, float x, float y, Action pressed)
            {
                bool friend = tree == "friendCard";
                string series = category == Server.KartSlot ? "slotItem_kart_" : match ? "slotItem_character_" : "slotItem_noReward_";
                b.Tree(windows[tree], new Easel.Hooks
                {
                    loose = true,
                    visible = (part, _) => part switch { "crewCardSelectedBg" or "friendCardSelectedBg" => chosen, "specificIcon" => true, "12TuningLevel" => level > 0, "coupleIcon" => false, _ => null },
                    picture = part => part switch { "specificIcon" => $"tag_theme_{specific}@zz", "12TuningLevel" => "tuning_mark_s_" + Mathf.Min(5, level), "crewBtn" or "friendBtn" => series + (taken ? 4 : chosen ? 3 : b.StateOf(key) + 1), _ => null },
                    label = part => part switch { "bonusAmountLbl" => bonus, "friendNameLbl" => name, _ => null },
                    button = part => part is "crewBtn" or "friendBtn" ? (pressed, taken, chosen, key) : null,
                    draw = (part, _, box) =>
                    {
                        if (part is not ("myCrew" or "charKartPreview")) return false;
                        if (friend) b.Thing(category, id, box.x, box.y + 18, box.width, box.height - 18, 1, box.height - 18);
                        else
                        {
                            b.Thing(category, id, box.x, box.y, box.width, box.height, 1, 150);
                            b.Say(name, box.x + 4, box.yMax - 36 + 0.7f, box.width - 8, 18, 13, 0xffffff, 0, 0, 0.55f, 1, 2);
                        }
                        if (taken) b.Fill(x, y, 164, 186, 0x141c2c, 0.55f);
                        return !friend;
                    },
                }, x, y);
            }

            /// <summary>选择探险队编队: a driver and a kart for one of the three places.</summary>
            async void Pick(Expeditions team, ExpeditionMission mission, int member)
            {
                var draft = team.DraftOf(mission);
                var (rider, kart) = (draft.members[member].character, draft.members[member].kart);
                var (characters, karts) = team.Taken(mission, member);
                float[] at = { 0, 0 };
                await Open(done =>
                {
                    RectTransform window = null;
                    Easel board = null;
                    var lists = new Easel[2];
                    void Shut() { of.Lower(window); done(); }
                    void Yes() { draft.members[member] = new() { character = rider, kart = kart }; Shut(); team.Changed(); }
                    window = of.Raise("选择探险队编队", Shut);
                    board = Paint(window, b => b.Tree(windows["crew"], new Easel.Hooks
                    {
                        loose = true,
                        visible = (name, _) => name switch { "noAvailableCharactersLabel" => team.Crew.characters.Length == 0, "noAvailableKartsLabel" => team.Karts.Length == 0, "itemListBar" => false, _ => null },
                        draw = (name, _, _) => name is "myCharList" or "myKartList",
                        button = name => name switch { "ok" => (Yes, rider == null || kart == null, false, "确定"), "cancel" => (Shut, false, false, "取消"), "cancelButton" => (Shut, false, false, "关闭"), _ => null },
                    })).Now();
                    for (int side = 0; side < 2; side++)
                    {
                        int which = side;
                        float left = side == 0 ? 282 : 806;
                        const float top = 141, high = 582;
                        lists[side] = Paint(window, b =>
                        {
                            int count = which == 0 ? team.Crew.characters.Length : team.Karts.Length;
                            for (int i = 0; i < count; i++)
                            {
                                float x = left + i % 3 * PickWide, y = top + i / 3 * PickHigh - at[which];
                                if (y + 186 < top || y > top + high) continue;
                                if (which == 0)
                                {
                                    var one = team.Crew.characters[i];
                                    Choice(b, "crewCard", "角色" + one.itemId, 1, one.itemId, one.specific, 0, one.specific == mission.specific, rider?.itemId == one.itemId, characters.Contains(one.itemId), Called(1, one.itemId), team.RewardWords(team.ByCharacter(mission, one.specific)), x, y, () => { rider = one; board.Again(); });
                                }
                                else
                                {
                                    var one = team.Karts[i];
                                    Choice(b, "crewCard", "车辆" + one.Id, Server.KartSlot, one.itemId, one.specific, one.level, one.specific == mission.specific, kart?.Id == one.Id, karts.Contains(one.Id), Called(Server.KartSlot, one.itemId, one.kartKey), team.TimeWords(team.ByKart(mission, one).time), x, y, () => { kart = one; board.Again(); });
                                }
                            }
                        }, side == 0 ? "Characters" : "Karts", true, left - 4, top - 4, 528, 586).Now();
                        lists[side].keep = 60;
                    }
                    void Turn(Vector2 mouse, float pixels)
                    {
                        int side = mouse.x >= 806 ? 1 : 0, rows = ((side == 0 ? team.Crew.characters.Length : team.Karts.Length) + 2) / 3;
                        at[side] = Mathf.Clamp(at[side] + pixels, 0, Mathf.Max(0, rows * PickHigh - 582));
                        lists[side].Again();
                    }
                    foreach (var one in lists) one.rolled = Turn;
                });
            }

            async void PickFriend(Expeditions team, ExpeditionMission mission)
            {
                var draft = team.DraftOf(mission);
                var friend = draft.friend;
                float at = 0;
                await Open(done =>
                {
                    const float left = 371, top = 143, high = 582;
                    RectTransform window = null;
                    Easel board = null, list = null;
                    void Shut() { of.Lower(window); done(); }
                    void Yes() { draft.friend = friend; Shut(); team.Changed(); }
                    window = of.Raise("选择探险队好友", Shut);
                    board = Paint(window, b => b.Tree(windows["friends"], new Easel.Hooks
                    {
                        loose = true,
                        visible = (name, _) => name switch { "noAvailableFriendsLabel" => team.Crew.friends.Length == 0, "friendListBar" => false, _ => null },
                        draw = (name, _, _) => name == "friendList",
                        button = name => name switch { "ok" => (Yes, friend == null, false, "确定"), "cancel" => (Shut, false, false, "取消"), "cancelButton" => (Shut, false, false, "关闭"), _ => null },
                    })).Now();
                    list = Paint(window, b =>
                    {
                        for (int i = 0; i < team.Crew.friends.Length; i++)
                        {
                            var one = team.Crew.friends[i];
                            float x = left + i % 5 * PickWide, y = top + i / 5 * PickHigh - at;
                            if (y + 186 >= top && y <= top + high) Choice(b, "friendCard", "好友" + one.nickname, 1, one.character, one.specific, 0, one.specific == mission.specific, friend == one, one.usedToday, one.nickname, team.RewardWords(team.ByFriend(mission, one.specific)), x, y, () => { friend = one; board.Again(); });
                        }
                    }, "Friends", true, left - 4, top - 4, 868, 586).Now();
                    list.rolled = (_, pixels) => { at = Mathf.Clamp(at + pixels, 0, Mathf.Max(0, (team.Crew.friends.Length + 4) / 5 * PickHigh - high)); list.Again(); };
                });
            }

            /// <summary>使用探险币: 缩短时间 step by step, 立即完成, 更换任务 and 添加任务.</summary>
            async void Tokens(Expeditions team, ExpeditionMission mission, string action)
            {
                bool reduce = action == "reduce", timed = reduce || action == "complete";
                var rules = team.View.rules.basic;
                var (words, count) = team.Tokens(action, mission);
                string own = MyRoomBook.Word("racingTokenDescReduce30Min");
                await Open(done =>
                {
                    RectTransform window = null;
                    int Most() => Mathf.Max(1, team.Steps(mission));
                    int Cost() => reduce ? count * rules.reduceTimeTokens : count;
                    void Shut() { if (team.Busy) return; of.Lower(window); done(); }
                    async void Use() { if (team.Busy) return; if (Cost() > team.View.tokens) Shut(); if (await team.Spend(action, mission?.slot ?? 0, count, Cost())) Shut(); }
                    window = of.Raise("使用探险币", Shut);
                    var board = Paint(window, b =>
                    {
                        if (reduce) count = Mathf.Clamp(count, 1, Most());
                        long left = timed ? team.Left(mission) : 0, after = reduce ? Math.Max(0, left - count * team.Unit) : 0;
                        b.Tree(windows["token"], new Easel.Hooks
                        {
                            loose = true,
                            visible = (name, _) => name switch { "missionTime_before" or "arrow0" or "missionTime_after" or "missionProgressBarBg" or "missionProgressBar_b" or "missionProgressBar_y" => timed, "subCountBtn" or "addCountBtn" => reduce, _ => null },
                            draw = (name, node, box) =>
                            {
                                if (name is "missionProgressBar_b" or "missionProgressBar_y") { Part(b, node, box, team.Done(mission, name[^1] == 'b' ? left : after)); return true; }
                                if (node.text != own) return false;
                                b.Rich(words, box.x, box.y, box.width, box.height, 16, Ink, 0, true);
                                return true;
                            },
                            label = name => name switch { "missionTime_before" => team.Span(left), "missionTime_after" => team.Span(after), "countTokenLbl" => Cost().ToString(), "myToken" => team.View.tokens.ToString(), "afterToken" => (team.View.tokens - Cost()).ToString(), _ => null },
                            button = name => name switch
                            {
                                "subCountBtn" => (() => count--, count <= 1, false, "减少"), "addCountBtn" => (() => count++, count >= Most(), false, "增加"),
                                "okButton" => (Use, team.Busy, false, "使用"), "cancelButton" => (Shut, team.Busy, false, "取消"), _ => null,
                            },
                        });
                    });
                    board.beat = timed ? 1 : 0;
                    board.Now();
                });
            }
        }
    }
}
