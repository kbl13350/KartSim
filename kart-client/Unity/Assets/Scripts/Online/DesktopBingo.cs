using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    sealed partial class DesktopPages
    {
        /// <summary>BINGO2 (bingo-view.ts, bingo-dialogs.ts): gems draw numbers for a board of 25; every full line, the full board and enough points give something.</summary>
        sealed class Bingo : Lottery
        {
            const float Turning = 0.165f;
            const int Yes = BingoPlay.Yes, Change = BingoPlay.Change, Nothing = BingoPlay.Nothing;

            readonly WebNode tree = Lots["bingo"];
            readonly BingoPlay play;

            public Bingo(DesktopPages of) : base(of, "BINGO活动") => play = new BingoPlay(server, this);

            protected override void Leaving() => play.Leave();
            public override void Load() { board.Now(); play.Load(); }

            string Word(string key) => Lots.Word("bingo", key);

            // ---- the board

            static string Lamp(int index) => "~c870~ba85_0" + (1 + (Mathf.FloorToInt(Time.unscaledTime / Turning) + index) % 3);

            /// <summary>The server's lines are rows, columns and the two diagonals; the board has the second diagonal in the middle.</summary>
            static int Drawn(int line) => line < 5 ? line : line < 10 ? line + 1 : line == 10 ? 11 : 5;

            protected override void Draw(Easel b)
            {
                float now = Time.unscaledTime;
                var (state, rings, Gem) = (play.state, play.rings, play.Gem);
                var chosen = state?.Chosen;
                var lines = state?.board.lines.ToDictionary(line => Drawn(line.index));
                var cells = state?.board.cells.ToDictionary(cell => cell.index);
                BingoState.Line On(string name) => lines != null && name.StartsWith("line") && int.TryParse(name[(name.StartsWith("lineReward") ? 10 : 4)..], out int which) && lines.TryGetValue(which, out var line) ? line : null;
                LotteryStage.Show(b, tree, new LotteryStage.Hooks
                {
                    visible = (name, owner, node) =>
                    {
                        if (node.turn != null && name.StartsWith("line")) return On(name)?.complete == true;
                        if (owner.StartsWith("lineReward") && On(owner) is { } line) { if (name == "cover") return !line.rewarded; if (name == "recved") return line.rewarded; }
                        return name switch { "BtnStopMultiUseLottery" => play.running, "BtnMultiUseLottery" => !play.running, _ => null };
                    },
                    label = (name, owner) => name switch
                    {
                        "itemName" when owner == "BingoItemCont" => state == null ? null : chosen != null ? LotteryWords.Lines(chosen.rewards) : "请选择一个BINGO面板。",
                        "itemCount" when state != null => $"{Gem.owned}", "warning" => play.Told,
                        "lotteryMileageRewardName" when state != null => LotteryWords.Lines(chosen.rewards), "lotteryMileageCount" when state != null => $"{Mathf.Max(0, chosen.mileagePoints - state.points)}",
                        "progressText" when state != null => LotteryWords.Fill(Word("mileageProgressBarStr"), state.points, chosen.mileagePoints), "BtnUseLottery" => state == null && !play.busy ? "重试" : Word("useOneLottery"), _ => null,
                    },
                    picture = name => name.StartsWith("lamp") && int.TryParse(name[4..], out int lamp) ? Lamp(lamp) : name == "lastNum" && state?.board.lastNumber is { } last ? "Red_" + last
                        : name.StartsWith("pos") && cells != null && int.TryParse(name[3..], out int place) && cells.TryGetValue(place, out var cell) ? $"{(cell.marked ? "Red" : "White")}_{cell.number}" : null,
                    button = name => name switch
                    {
                        "ok" => (Close, false, false, null), "BtnUseLottery" => (() => { if (state != null) play.Take(1); else play.Load(); }, !play.CanDraw && !play.CanRetry, false, null), "BtnMultiUseLottery" => (() => play.Take(10), !play.CanDraw, false, null),
                        "BtnStopMultiUseLottery" => (play.Stop, false, false, null), "BtnChangeBingoGachaSet" => (play.OpenPicker, !play.CanChange, false, null), "lotteryMileagePrize" => (play.Claim, !play.CanClaim, false, null),
                        "lotteryMileageInfo" => (play.Rules, !play.CanTell, false, null), _ => null,
                    },
                    draw = (name, owner, node, at) =>
                    {
                        if (name.StartsWith("line") && node.turn is { } turn)
                        {
                            // The browser turns it about its upper left corner, the sheet about its middle.
                            float angle = (360 - turn) % 360 * Mathf.Deg2Rad, dx = at.width / 2, dy = at.height / 2;
                            var middle = new Vector2(at.x + dx * Mathf.Cos(angle) - dy * Mathf.Sin(angle), at.y + dx * Mathf.Sin(angle) + dy * Mathf.Cos(angle));
                            b.Draw(Lots.Art($"line-{at.width:0}"), middle.x - dx, middle.y - dy, at.width, at.height, null, 1, 0xffffff, 360 - turn);
                            return true;
                        }
                        if (name == "progressBar") { float part = state == null ? 1 : Mathf.Min(1, state.points / Mathf.Max(1f, chosen.mileagePoints)); if (part > 0) b.Art(node.picture, at.x, at.y, at.width * part, at.height); return true; }
                        if (name == "item" && On(owner)?.rewards.FirstOrDefault() is { } gift) { LotteryStage.Thing(b, gift, at); return true; }
                        if (state != null && chosen.rewards.FirstOrDefault() is { } prize && name is "BingoItemCont" or "LotteryMileageReward") LotteryStage.Thing(b, chosen.rewards[0], at);
                        if (name == "LotteryItemCont" && state != null) LotteryStage.Thing(b, Gem.category, Gem.itemId, new Rect(at.x + 100, at.y + 20, at.width - 200, at.height - 68));
                        return false;
                    },
                    after = (name, owner, at) =>
                    {
                        if (name == "LotteryItemCont")
                            b.Press(name, at.x, at.y, at.width, at.height, play.OpenPacks).title = state == null ? null : $"普通宝石 {state.materials.regular.owned} · 活动宝石 {state.materials.special.owned} · {state.materials.key.name} {state.materials.key.owned}\n兑换";
                        if (rings is not { } ring) return;
                        int frame = Mathf.Clamp(Mathf.FloorToInt((now - ring.since) / 0.04f), 0, 10);
                        if (name == "lastNum") Circle(b, "ring-last", at, frame);
                        else if (name == "numBoard" && ring.cell >= 0) { var there = WebWindows.Find(tree, "pos" + ring.cell).at; Circle(b, "ring-check", new Rect(there[0], there[1], there[2], there[3]), frame); }
                    },
                });
                b.beat = rings != null ? 0.04f : Turning;
            }

            static void Circle(Easel b, string name, Rect at, int frame) => b.Draw(Lots.Art(name), at.center.x - 100, at.center.y - 100, 200, 200, new Rect(frame * 200, 0, 200, 200));

            /// <summary>Words at the mouse (drawTip of season/original.ts).</summary>
            static void Tooltip(Easel b, string words)
            {
                var lines = b.Lines(words, 14, 340);
                float wide = Mathf.Ceil(lines.Max(line => b.Wide(line, 14))) + 24, high = 18 + lines.Count * 20;
                float x = Mathf.Min(1595 - wide, b.Mouse.x + 14), y = Mathf.Min(895 - high, b.Mouse.y + 16);
                b.Frame("DefaultTooltip", 0, x, y, wide, high);
                b.Rich(string.Join("|", lines), x + 12, y, wide - 24, high, 14, 0xffffff, -1, true);
            }

            // ---- the windows over it

            public override Awaitable<int> Dialog(BingoAsk ask) => Over(async () =>
            {
                var (state, kind, set, items, message, missing, next) = (play.state, ask.kind, ask.set, ask.items, ask.message, ask.missing, ask.next);
                if (!Here) return Nothing;
                int? answer = null;
                string name = "bingo-" + kind, tip = null;
                WebNode window = Lots[name], card = Lots["bingo-card"];
                var sets = state?.sets ?? Array.Empty<BingoState.Set>();
                string Say(string key) => Lots.Word(name, key);
                void No() => answer = Nothing;
                void Ok() => answer = Yes;
                var over = of.Raise(kind == "choose" ? "选择BINGO面板" : kind == "info" ? "BINGO规则" : "BINGO活动", No);
                Heard.Of(over, false, true);
                of.WindowFocus(over, null, No, kind == "choose" ? null : Ok);
                string Label(BingoState.Set one, string part) => part switch { "lastRewardStockName" => LotteryWords.Lines(one.rewards), "needMileage" => LotteryWords.Fill(Say("needMileage"), one.mileagePoints), _ => null };
                void Picture(Easel b, BingoState.Set one, Rect at)
                {
                    if (one.rewards.Length == 0) return;
                    var place = new Rect(at.x + 16, at.y + 36, at.width - 32, at.height - 72);
                    LotteryStage.InWindow(b, one.rewards[0].category, one.rewards[0].itemId, place, 1.8f);
                    if (place.Contains(b.Mouse)) tip = LotteryWords.Lines(one.rewards);
                }
                float since = Time.unscaledTime;
                var list = Easel.On(over, "Dialog", b =>
                {
                    tip = null;
                    b.Tree(window, new Easel.Hooks
                    {
                        picture = part => part.StartsWith("led_") ? Lamp(int.Parse(part[4..])) : null,
                        button = part => part switch
                        {
                            "ok" or "okButton" => (Ok, false, false, kind == "mileage" ? null : "确定"), "cancel" or "cancelButton" => (No, false, false, null), "changeBingoSet" => (() => answer = Change, false, false, "更换面板"), "closeButton" => (No, false, false, "关闭"), _ => null,
                        },
                        label = part => part switch
                        {
                            "myMileage" when kind is "choose" or "info" => $"{state.points}", "itemName" when items != null => LotteryWords.Lines(items), "rewardText" when items != null => Say(message),
                            "rewardStr1" when items != null => LotteryWords.Tinted(Say("mileagePrizeDlgMsg1"), LotteryWords.Lines(items)), "alertStr1" => LotteryWords.Tinted(Say("mileageAlertDlgMsg1"), missing), "alertStr2" => LotteryWords.Tinted(Say("mileageAlertDlgMsg2"), next),
                            _ => set != null ? Label(set, part) : null,
                        },
                        draw = (part, node, at) =>
                        {
                            if (node.kind == "Play1SPanel")
                            {
                                if (LotteryArt.Burst(Time.unscaledTime - since) is { } burst) b.Draw(burst.sheet, at.x, at.y, at.width, at.height, burst.piece);
                                return true;
                            }
                            // Long words of several lines are broken where the place ends (season/original.ts).
                            if (node.kind == "Label" && node.wrap && at.height > 30)
                            {
                                string words = part == "rewardText" ? Say(message) : part == "myMileage" ? $"{state.points}" : node.text;
                                b.Words(node, string.Join("|", b.Lines(words, node.size ?? 14, at.width)), at);
                                return true;
                            }
                            if (part == "itemSelector")
                            {
                                const float wide = 224, gap = 8;
                                int columns = Mathf.Min(5, sets.Length);
                                float left = at.x + (at.width - (wide * columns + gap * Mathf.Max(0, columns - 1))) / 2;
                                for (int i = 0; i < sets.Length; i++)
                                {
                                    var one = sets[i];
                                    b.Tree(card, new Easel.Hooks
                                    {
                                        label = name => Label(one, name),
                                        button = name => name == "bingoGachaSetSelectBtn" && kind == "choose" ? (() => answer = one.id, false, one.id == state.setId, "≡" + one.id) : null,
                                        draw = (name, _, place) => { if (name != "itemPanel") return false; Picture(b, one, place); return true; },
                                    }, left + i * (wide + gap), at.y);
                                }
                                return true;
                            }
                            if (part == "itemPanel" && set != null) { Picture(b, set, at); return true; }
                            if (part is "rewardItemPanel" or "item" && items is { Length: > 0 }) { LotteryStage.InWindow(b, items[0].category, items[0].itemId, at, 1.8f); if (at.Contains(b.Mouse)) tip = LotteryWords.Lines(items); return true; }
                            return false;
                        },
                    });
                    b.beat = kind is "start" or "reward" ? Turning : kind == "mileage" && Time.unscaledTime - since < 1.1f ? 0.02f : items != null || set != null || kind is "choose" or "info" ? 0.05f : 0;
                    if (tip != null) Tooltip(b, tip);
                });
                list.from = Lots;
                list.keep = 24;
                list.Now();
                while (over && Here && answer == null) await Awaitable.NextFrameAsync();
                of.Lower(over);
                return answer ?? Nothing;
            });
        }
    }
}
