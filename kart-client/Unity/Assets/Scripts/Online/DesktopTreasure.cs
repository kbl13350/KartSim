using System;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    sealed partial class DesktopPages
    {
        /// <summary>寻宝活动 (treasure-hunt-view.ts): nine rewards and the cube on the board, at the left what comes for certain, in the middle what was found.</summary>
        sealed class Treasure : Lottery
        {
            const int Slots = HuntPlay.Slots;

            readonly WebNode tree = Lots["hunt"];
            readonly HuntPlay play;

            public Treasure(DesktopPages of) : base(of, "寻宝活动") => play = new HuntPlay(server, this);

            protected override void Leaving() => play.Leave();
            public override void Load() { board.Now(); Quietly(play.Load); }

            string Word(string key) => Lots.Word("hunt", key);

            // ---- the picture

            protected override void Draw(Easel b)
            {
                int slot = 0, card = 0;
                var (state, found, auto, off) = (play.state, play.found, play.auto, play.busy || play.auto);
                var sure = state?.Sure.ToArray();
                HuntSlot On(int number) => state?.slots.FirstOrDefault(one => one.slot == number);
                HuntSlot Sure() => sure?.ElementAtOrDefault(card - 1);
                bool open = state?.activity.open == true;
                float now = Time.unscaledTime;
                LotteryStage.Show(b, tree, new LotteryStage.Hooks
                {
                    visible = (name, owner, node) =>
                    {
                        if (name.StartsWith("summarySlot")) slot = int.Parse(name[11..]);
                        else if (name.StartsWith("rewardStockCard")) { card = name[^1] - '0'; return state == null ? null : Sure() != null; }
                        else if (owner.StartsWith("summarySlot") && node.picture != null) return state == null ? null : name == (slot == Slots ? "normal" : On(slot)?.rarity ?? "normal");
                        else if (owner == "rewardStockBg") return state == null ? null : name == Sure()?.rarity;
                        return name switch
                        {
                            "rewardBg" when owner == "" => found != null, "singleReward" or "multiReward" or "fixedReward" => found?.kind == name, "stopAutoButton" => false, "buyButton" => true, _ => null,
                        };
                    },
                    label = (name, owner) => name switch
                    {
                        "stockName" when owner.StartsWith("rewardStockCard") && state != null => Sure()?.items.FirstOrDefault()?.name ?? "", "chanceCount" when state != null => LotteryWords.Fill(Word("chanceCount"), Sure()?.Left ?? 0),
                        "materialCount" when state != null => LotteryWords.Fill(Word("count"), state.Magnifiers), "needOtherCount" when state != null => LotteryWords.Fill(Word("count"), state.materials.other.owned),
                        "availableCount" when state != null => LotteryWords.Fill(Word("availableCount"), state.Uses), "rouletteGuide" when state != null => LotteryWords.Fill(Word("rouletteGuide_1"), state.materials.material.name, state.materials.other.name),
                        "chanceCount" or "materialCount" or "needOtherCount" or "availableCount" or "rouletteGuide" => LotteryWords.Fill(WebWindows.Find(tree, name).text, "%s", "%s").Replace("%s", name == "rouletteGuide" ? "%s" : "%d"), _ => null,
                    },
                    picture = name => name == "animationSkipButton" ? "" : null,
                    button = name => name switch
                    {
                        "quitButton" => (Close, false, false, null), "oneUse" => (async () => await play.Hunt(1), off, !open, "1个使用"), "multiUse" => (async () => await play.Hunt(10), off, !open, "10个使用"),
                        "multiAutoUse" => (play.HuntOn, off, !open, "10个使用（连续）"), "buyButton" => (play.OpenPacks, false, false, "兑换"), "itemInfo" => (null, false, false, Word("requiredItemDesc").Replace('|', '\n')),
                        "fixedRewardConfirmButton" => (play.Dismiss, false, false, "确定"), "animationSkipButton" => (play.TurnSkip, false, false, null), _ => null,
                    },
                    draw = (name, _, _, at) =>
                    {
                        if (name is not ("singleReward" or "multiReward" or "fixedReward")) return false;
                        b.Press("Ground", at.x, at.y, at.width, at.height, play.Dismiss);
                        return false;
                    },
                    after = (name, owner, at) =>
                    {
                        if (name == "animationSkipButton") { var check = Lots.Art(play.Skip ? "newgacha_check_02" : "newgacha_check_01"); b.Draw(check, at.x, at.y + (at.height - check.height) / 2f, check.width, check.height); }
                        else if (name.StartsWith("summarySlot")) Slot(b, at, slot, On(slot));
                        else if (name.StartsWith("rewardStockCard") && Sure()?.items.FirstOrDefault() is { } item) LotteryStage.Thing(b, item, new Rect(at.x + 62, at.y + 34, 90, 90));
                        else if (name is "singleReward" or "multiReward" or "fixedReward") Got(b, at, now);
                    },
                });
                if (auto)
                {
                    var at = WebWindows.Find(tree, "multiAutoUse").at;
                    var series = WebWindows.Find(tree, "stopAutoButton").series;
                    float x = at[0] + (at[2] - 180) / 2, y = at[1] + (at[3] - 58) / 2;
                    b.Art(series[b.StateOf("stopAutoButton")], x, y, 180, 58);
                    b.Press("stopAutoButton", x, y, 180, 58, play.Stop).title = "停止连抽";
                }
                if (state is { activity: { open: false } })
                {
                    b.Frame("BlackEdit", 0, 770, 502, 380, 76);
                    LotteryStage.Say(b, "活动当前未开放", 770, 502, 380, 76, 24, 0xffffff, 0, 0, 1, 1.5f);
                }
                b.beat = play.Moves ? 0.001f : 0;
            }

            void Slot(Easel b, Rect at, int number, HuntSlot reward)
            {
                float shine = play.Shine(number - 1);
                // The light reaches 56 pixels beyond the round place it lies around, which is 12 % larger than the slot.
                if (shine > 0) b.Art("light", at.center.x - at.width * 0.56f - 56, at.center.y - at.height * 0.56f - 56, at.width * 1.12f + 112, at.height * 1.12f + 112, null, shine);
                var place = new Rect(at.x + at.width * 0.24f, at.y + at.height * 0.2f, at.width * 0.52f, at.height * 0.52f);
                if (play.state == null) return;
                if (number == Slots)
                {
                    var cube = Lots.Art("~d655~c815~ac00~cc60~af5d~c544~c774~d15c");
                    float side = place.width * 0.72f, wide = cube.width / 2.909f, high = cube.height / 1.455f;
                    b.Draw(cube, place.x + place.width * 0.14f, place.y + place.height * 0.14f, side, side, new Rect((cube.width - wide) * 0.28f, (cube.height - high) * 0.04f, wide, high));
                    LotteryStage.Name(b, Word("treasureHuntMysticCube"), at.x, at.y + 150, at.width);
                }
                else if (reward?.items.FirstOrDefault() is { } item)
                {
                    LotteryStage.Thing(b, item, place);
                    LotteryStage.Name(b, item.name, at.x, at.y + 150, at.width);
                }
            }

            /// <summary>What was found: one with its light, the ten of a round, or what was due.</summary>
            void Got(Easel b, Rect whole, float now)
            {
                var found = play.found;
                static Rect Large(Rect at, float grow) => new(at.center.x - at.width * grow / 2, at.center.y - at.height * grow / 2, at.width * grow, at.height * grow);
                void Glow(LotteryDraw draw, Rect at, float part)
                {
                    at = Large(at, 0.3f + 0.7f * part);
                    b.Fit(Lots.Art("glow-" + (draw.rarity ?? "normal") + (draw.pity && found.kind == "multiReward" ? "-sure" : "")), at.x, at.y, at.width, at.height, 99, part);
                }
                var first = found.draws[0];
                if (found.kind == "singleReward")
                {
                    var at = new Rect(835, 415, 250, 250);
                    Glow(first, new Rect(at.x - 90, at.y - 90, 430, 430), play.Pop(0, 0.4f));
                    if (first.items.Length > 0) LotteryStage.Thing(b, first.items[0], new Rect(at.x + 45, at.y + 45, 160, 160));
                    LotteryStage.Name(b, LotteryWords.Lines(first.items), at.x, at.y + 270, 250);
                }
                else if (found.kind == "fixedReward")
                {
                    var at = new Rect(whole.width / 2 - 125, whole.height / 2 - 185, 250, 250);
                    var around = new Rect(at.x - 56, at.y - 56, 362, 362);
                    b.Fit(Lots.Art("~d655~c815~c544~c774~d15c~d68d~b4dd_bg"), around.x, around.y, around.width, around.height, 99);
                    var ring = Lots.Art("~d655~c815~c544~c774~d15c~d68d~b4dd_~b9c1");
                    float scale = Mathf.Min(362f / ring.width, 362f / ring.height), wide = ring.width * scale, high = ring.height * scale;
                    b.Draw(ring, around.center.x - wide / 2, around.center.y - high / 2, wide, high, null, 1, 0xffffff, play.Skip ? 0 : (now - found.since) % 6 * 60);
                    if (first.items.Length > 0) LotteryStage.Thing(b, first.items[0], new Rect(at.x + 40, at.y + 40, 170, 170));
                    LotteryStage.Name(b, $"保底获得：{LotteryWords.Lines(first.items)}", at.x, at.y + 300, 250);
                }
                else
                {
                    int row = Mathf.Min(found.draws.Length, 10);
                    float left = Mathf.Round(whole.width / 2 - (row * 140 - 20) / 2f), top = whole.height / 2 - 75;
                    for (int i = 0; i < found.draws.Length; i++)
                    {
                        var draw = found.draws[i];
                        float x = left + i % row * 140, y = top + i / row * 170, part = play.Pop(i * 0.06f, 0.35f);
                        Glow(draw, new Rect(x - 40, y - 40, 200, 200), part);
                        if (draw.items.Length == 0) continue;
                        LotteryStage.Thing(b, draw.items[0], new Rect(x + 13, y + 13, 94, 94), part, 0.3f + 0.7f * part);
                        LotteryStage.Name(b, LotteryWords.Line(draw.items[0]), x, y + 118, 120);
                    }
                }
            }
        }
    }
}
