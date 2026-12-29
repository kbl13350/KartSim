using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>跑跑通行证 (client/src/season/pass.ts): three rows of rewards by level, what buys the two better passes, and the vouchers for levels.</summary>
    sealed partial class DesktopPages
    {
        sealed class PassPage : SeasonPage
        {
            const long Hour = 3600000;
            static readonly int[] types = { 0, 3, 5 };
            static string Kind(int type) => type switch { 0 => "normal", 3 => "premium", _ => "special" };
            static string Title(int type) => type switch { 0 => "普通通行证", 3 => "豪华通行证", _ => "特殊通行证" };

            sealed class Award { public int type; public SeasonStage stage; public SeasonReward reward; }
            string modal;
            int buying = 3, row, first, firstSpecial;
            Award[] receipt = Array.Empty<Award>();
            bool wearing;

            SeasonPass Pass => Book.pass;
            SeasonTrack Track(int type) => Pass.tracks.First(one => one.kind == Kind(type));
            SeasonTrack Normal => Track(0);
            SeasonTrack Special => Track(5);
            Award Of(int type, SeasonStage stage) => new() { type = type, stage = stage, reward = Desk.Reward(stage.stocks[0]) };

            void Locate()
            {
                first = Mathf.Clamp(Normal.Level(State.passPoints) - 2, 0, Mathf.Max(0, Normal.stages.Length - 5));
                firstSpecial = Mathf.Clamp(Special.Level(State.specialPoints) - 2, 0, Mathf.Max(0, Special.stages.Length - 5));
            }

            public override void Begin() => Locate();
            public override void End() => hall.Undress();

            public override void Leave()
            {
                if (modal == null) hall.Close();
                else { modal = null; hall.Again(); }
            }

            void Scroll(int step, float? y = null)
            {
                if (modal == "list") row = Mathf.Clamp(row + step, 0, Mathf.Max(0, receipt.Length - 12));
                else if (modal == null)
                {
                    if (y is null or < 590) first = Mathf.Clamp(first + step, 0, Mathf.Max(0, Normal.stages.Length - 5));
                    if (y is null or >= 590) firstSpecial = Mathf.Clamp(firstSpecial + step, 0, Mathf.Max(0, Special.stages.Length - 5));
                }
                hall.Again();
            }

            public override void Turn(int step, Vector2 at) => Scroll(step, at.y);

            public override void Key(Keyboard keys)
            {
                if (keys.leftArrowKey.Struck()) Scroll(-1);
                if (keys.rightArrowKey.Struck()) Scroll(1);
                if (modal == null && keys.f1Key.wasPressedThisFrame) hall.Tell("用[鼠标滚轮][键盘左/右方向键]来滚动等级");
            }

            bool Unlocked(int type) => type == 0 || (type == 3 ? State.premium : State.special);
            bool Earned(int type, SeasonStage stage) => stage.points <= (type == 5 ? State.specialPoints : State.passPoints);
            bool Claimed(int type, SeasonStage stage) => State.Has($"pass.{Kind(type)}.{stage.level}");
            bool Available(int type, SeasonStage stage) => Pass.Open(Now) && Unlocked(type) && Earned(type, stage) && !Claimed(type, stage);
            Award[] All() => types.SelectMany(type => Track(type).stages.Where(stage => Available(type, stage)).Select(stage => Of(type, stage))).ToArray();
            string Said(string key, params object[] values) => SeasonBook.Filled(hall.Word("passMain", key), values);

            void Claim(Award one = null)
            {
                var all = All();
                hall.Do(one != null ? "pass" : "passAll", one != null ? Kind(one.type) : null, one?.stage.level ?? 0, null, true, given =>
                {
                    var granted = (given.stocks ?? Array.Empty<int>()).ToList();
                    receipt = one != null ? new[] { one } : all.Where(award => granted.Remove(award.reward.stockId)).ToArray();
                    if (receipt.Length == 0 || one == null && granted.Count > 0) { hall.Tell(given.message); return; }
                    (row, modal) = (0, one != null ? "reward" : "list");
                });
            }

            void Upgrade(int level, long spend, bool most)
            {
                if (spend <= 0) { hall.Tell(most ? "已达到最高等级" : "没有通行证升级券。"); return; }
                hall.Do("level", "normal", (int)spend, $"使用 {spend} 张通行证升级券，增加 {spend} 积分？", true, _ =>
                {
                    if (Normal.Level(State.passPoints) > level) modal = "up"; else hall.Tell("已使用通行证升级券");
                    Locate();
                });
            }

            void Buy(int type)
            {
                bool most = Normal.Level(State.passPoints) == Normal.stages.Length;
                if (type == 5 && !(most && State.premium)) { hall.Tell(SeasonBook.Plain(Said(!State.premium && !most ? "disableType5_1" : !most ? "disableType5_2" : "disableType5_3"))); return; }
                (buying, modal) = (type, "buy");
                hall.Again();
            }

            void Slot(SeasonHall u, int type, int column, Rect box)
            {
                bool last = column == 4;
                var track = Track(type);
                var stage = last ? track.stages[^1] : track.stages[(type == 5 ? firstSpecial : first) + column];
                bool own = Claimed(type, stage), ready = Available(type, stage), locked = !Unlocked(type), now = track.Level(type == 5 ? State.specialPoints : State.passPoints) == stage.level;
                var award = Of(type, stage);
                var item = award.reward.items[0];
                string words = award.reward.items.Told();
                void Receive() { if (ready) Claim(award); else if (locked && type != 0) Buy(type); }
                u.Draw((last ? "passLast" : "passSlot") + type, new Easel.Hooks
                {
                    visible = (name, _) => name switch { "rewardStockItem" => true, "checked" => own, "closed" => !Earned(type, stage) || locked, "rewardCountStr" => item.count > 1, "effect" => ready, "locked" => locked, "now" => now, "btn_reward" => ready, _ => null },
                    label = name => name switch { "step" => last ? Said("kartPassLastLvFormat", stage.level) : Said($"kartPassLvFormat_{(now ? "now_" : "")}{type}", stage.level), "rewardCountStr" => "x" + item.count, "btn_reward" => "领取", "rewardInfo" => "", _ => null },
                    after = (name, at) =>
                    {
                        if (name == "rewardStockItem") { int size = ready ? 93 : 116; u.Item(item, new Rect(at.x + (at.width - size) / 2, at.y + (at.height - size) / 2 - (ready ? 9 : 0), size, size), words); }
                        if (name == "stepInfo") u.Note(at, words);
                    },
                    button = name => name switch { "btn_reward" => (Receive, Busy, false, $"领取 {Title(type)} {stage.level}"), "reward" => (Receive, Busy, ready, $"{Title(type)} {stage.level}"), _ => null },
                }, box.x, box.y);
            }

            public override void Paint(SeasonHall u)
            {
                var s = State;
                bool active = Pass.Open(Now);
                int level = Normal.Level(s.passPoints);
                bool most = level == Normal.stages.Length, extra = most && s.premium;
                var current = extra && s.special ? Special : Normal;
                long points = current == Special ? s.specialPoints : s.passPoints;
                int at = current.Level(points);
                var next = at < current.stages.Length ? current.stages[at] : null;
                long since = at > 0 ? current.stages[at - 1].points : 0;
                float fraction = next != null ? (points - since) / (float)Math.Max(1, next.points - since) : 1;
                long tickets = Desk.Held(23, 96), spend = Math.Min(tickets, (level < Normal.stages.Length ? Normal.stages[level].points : s.passPoints) - s.passPoints);
                long day = (Now - Pass.from) / SeasonBook.Day;
                int done = day >= 0 && day < Pass.days.Length && Now >= Pass.from ? Enumerable.Range(0, Pass.days[day].Length).Count(i => s.Has($"dailyPass.{day}.{i}")) : 0;
                var all = All();
                var prize = Of(3, Track(3).stages[^1]);

                void Board(Rect box)
                {
                    u.Draw("passBoard", new Easel.Hooks
                    {
                        visible = (name, _) => name switch
                        {
                            "pointWnd" => true, "lastRewardStockItem" => false, "lastRewardKarttem" => true, "disableType3" => !s.premium, "ableType3" => s.premium, "disableType5" => !s.special, "ableType5" => s.special,
                            "btn_buyPopup3" or "btn_buyPopup5" => false, _ => null,
                        },
                        label = name => name switch
                        {
                            "lastRewardStockName" => prize.reward.items[0].name, "userPoint" => points.ToString(), "levelPoint" => $"/ {next?.points ?? since}", _ => null,
                        },
                        draw = (name, _, place) =>
                        {
                            if (name.Length != 6 || !name.StartsWith("slot") || name[4] is not ('0' or '3' or '5')) return false;
                            Slot(u, name[4] - '0', name[5] - '0', place);
                            return true;
                        },
                        after = (name, place) =>
                        {
                            if (name == "lastRewardKarttem")
                            {
                                u.Rider(place);
                                if (!wearing) { wearing = true; u.Wear(prize.reward.items[0]); }
                            }
                            if (name == "btn_buyItem") u.Note(place, $"通行证升级券 ×{tickets}");
                        },
                        button = name => name switch
                        {
                            "btn_buyItem" => (() => Upgrade(level, spend, most), !active || Busy || most, false, "通行证升级券"), "btn_rewardAll0" => (() => Claim(), all.Length == 0 || Busy, false, "领取所有奖励"),
                            "disableType5" => (() => Buy(5), Busy, false, "特殊通行证"), _ => null,
                        },
                    }, box.x, box.y);
                    if (s.premium && (s.special || !most)) return;
                    // The button that buys lies over its row, which is drawn with it.
                    int type = s.premium ? 5 : 3;
                    WebNode button = u.Named("passBoard", "btn_buyPopup" + type), row = u.Named("passBoard", "disableType" + type);
                    float dx = box.x - row.at[0] + (type == 5 ? -150 : 0), dy = box.y - row.at[1] + (type == 5 ? 183 : 0);
                    u.Draw("passBoard", new Easel.Hooks { visible = (_, _) => true, button = _ => (() => Buy(type), !active || Busy, false, Said("buy_passType" + type)) }, dx, dy, button);
                }

                u.Draw("passMain", new Easel.Hooks
                {
                    visible = (name, _) => name switch { "passType1" => false, "nextLv" or "helpProgressBar" or "progressBar" => next != null, "userLvSpecialTag" or "nextLvSpecialTag" => current == Special, "promotionSpecialPass" => true, _ => null },
                    label = name => name switch
                    {
                        "kartPassSeasonTitle" => Pass.name, "questCount" => Said("questCountFormat", done, Pass.days[0].Length), "dDay" => Math.Max(0, (Pass.until - Now + SeasonBook.Day - 1) / SeasonBook.Day).ToString(), "openPeriod" => Pass.Dates, _ => null,
                    },
                    draw = (name, _, place) =>
                    {
                        if (name == "typeWnd") Board(place);
                        else if (name == "progressBar") u.Cut("kartPass_common_levelGuage", place, new Rect(place.x, place.y, place.width * fraction, place.height));
                        else return false;
                        return true;
                    },
                    picture = name => name switch { "userLv" => "kartPass_main_levelNum_" + at, "nextLv" => "kartPass_main_levelNum_" + (at + 1), "promotionSpecialPass" => SpecialBanner, _ => null },
                    after = (name, place) => { if (name == "kartPassCtn") u.Draw("passClose", new Easel.Hooks { button = _ => (Leave, false, false, "关闭") }, place.x, place.y + 71); },
                    button = name => name switch
                    {
                        "questCount" => (() => hall.Go("season"), false, false, Said("kartPassQuestStr")), "passType0" => (Locate, false, true, Said("kartPass")),
                        "promotionSpecialPass" when !s.special => (() => Buy(5), !active || Busy, false, "特殊通行证广告"), _ => null,
                    },
                });
                if (modal == null) return;
                u.Modal();
                (Action, bool, bool, string)? yes = (Leave, Busy, false, "确定");
                switch (modal)
                {
                    case "up": case "confirm":
                        bool up = modal == "up";
                        u.Draw(up ? "passUp" : "passConfirm", new Easel.Hooks
                        {
                            label = name => name switch
                            {
                                "confirmLabel" => Title(buying) + "已激活！|请领取奖励！",
                                "labelWnd" => SeasonBook.Filled(u.Word("passUp", "kartPassLevelUpType0"), Pass.name.Split("跑跑")[0], level) + u.Word("passUp", "kartPassLevelUpStr"), _ => null,
                            },
                            button = name => name == (up ? "okButton" : "closeButton") ? yes : null,
                        });
                        break;
                    case "buy": Offer(u); break;
                    case "reward":
                        u.Draw("passReward", new Easel.Hooks
                        {
                            visible = (name, _) => name == "rewardItem" ? true : null, after = (name, place) => { if (name == "rewardItem") u.Item(receipt[0].reward.items[0], place); },
                            label = name => name == "rewardStr" ? SeasonBook.Filled(u.Word("passReward", "rewardStrFormat"), receipt[0].reward.name) : null, button = name => name == "ok" ? yes : null,
                        });
                        break;
                    default:
                        u.Draw("passList", new Easel.Hooks
                        {
                            label = name => name == "rewardListStr" ? SeasonBook.Filled(u.Word("passList", "rewardListStrFormat"), receipt.Length) : null, button = name => name == "ok" ? yes : null,
                            draw = (name, _, place) =>
                            {
                                if (name != "rewardList") return false;
                                foreach (var (award, i) in receipt.Skip(row).Take(12).Select((award, i) => (award, i)))
                                {
                                    var line = new Rect(place.x, place.y + i * 35, place.width - 9, 32);
                                    u.Art("kartPass_popup_rewardAllSlot", line);
                                    u.Draw("passRow", new Easel.Hooks
                                    {
                                        picture = part => part == "passType" ? $"kartpassPopup_listTag_{award.type}@zz" : null,
                                        label = part => part switch { "step" => SeasonBook.Filled(u.Word("passRow", "rewardStepFormat" + award.type), award.stage.level), "reward" => award.reward.name, _ => null },
                                    }, line.x, line.y);
                                }
                                u.Bar(new Rect(place.xMax - 6, place.y, 6, place.height), row, receipt.Length - 12, 12, to => { row = to; u.Again(); }, "Mix");
                                return true;
                            },
                        });
                        break;
                }
            }

            const string SpecialBanner = "스페셜패스배너";

            void Offer(SeasonHall u)
            {
                var track = Track(buying);
                bool held = Desk.Held(23, track.item) > 0;
                void Purchase() => hall.Do("activate", track.kind, 0, $"确定使用{(held ? GameLanguage.Translate(Title(buying)) + "兑换券" : track.price + " 电池")}兑换{GameLanguage.Translate(Title(buying))}吗？", true, _ => modal = "confirm", new() { ["price"] = held ? 0 : track.price });
                u.Draw("passBuy", new Easel.Hooks
                {
                    visible = (name, _) => name.StartsWith("btn_Banner") ? name is "btn_Banner0" or "btn_Banner11" : null,
                    label = name => name switch
                    {
                        "descLabel" => buying == 3 ? "兑换豪华通行证，可领取豪华通行证阶段奖励。" : "只有跑跑通行证达到满级，且激活豪华通行证才可兑换特殊通行证。",
                        "addDescLabel" => $"[color:255 255 105 105]{(buying == 3 ? "豪华通行证，豪华通行证礼包，奢豪礼包中仅限兑换1个商品。" : "特殊通行证等级只有在已持有特殊通行证状态下进行升级。")}[/color]", _ => null,
                    },
                    draw = (name, _, place) =>
                    {
                        if (name != "imageWnd") return false;
                        if (buying == 5) { float ratio = Mathf.Min(1, place.width / 386); u.Art(SpecialBanner, new Rect(place.x + (place.width - 386 * ratio) / 2, place.y + (place.height - 141 * ratio) / 2, 386 * ratio, 141 * ratio)); }
                        else u.Art(place.width > 500 ? "kartPass_shop_infoMain1_1@cn" : "kartPass_shop_infoBannerLong1_1@cn", place);
                        return true;
                    },
                    button = name => name switch { "closeButton" => (Leave, false, false, "关闭"), "okButton" => (Purchase, Busy, false, "兑换"), _ => null },
                });
            }
        }
    }
}
