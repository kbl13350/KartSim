using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    sealed partial class DesktopPages
    {
        /// <summary>精品道具 (gacha-view.ts): one lottery at a time with what it can give, what was won, and what is given for certain.</summary>
        sealed class GachaHall : Lottery
        {
            const string Ground = "~d1b5~d569~ac00~cc60BG_1920";

            readonly WebNode tree = Lots["gacha"];
            readonly GachaPlay play;
            readonly Easel summary, history;
            int near = -1;
            float summaryAt, historyAt;

            public GachaHall(DesktopPages of, int wanted) : base(of, "精品道具场")
            {
                play = new GachaPlay(server, this, wanted) { turned = () => summaryAt = 0 };
                var under = WebUi.Box("Scene", window, 0, 0, 1600, 900);
                under.SetSiblingIndex(board.transform.GetSiblingIndex());
                WebUi.Fill(under, 0, 0, 1600, 900, Color.black);
                WebUi.Draw(under, "lottery/" + Ground, 0, 0, 1600, 900);
                var ground = new CoverPlayer("Ground", under);
                float started = Time.unscaledTime;
                var scene = LotteryArt.Ground;
                under.gameObject.AddComponent<EveryFrame>().act = () =>
                {
                    ground.Show(scene, (Time.unscaledTime - started) * 1000 % scene.durationMs, 1);
                    play.Tick();
                };
                summary = Stage(window, "Summary", Prizes, new Rect(25, 350, 298, 270));
                history = Stage(window, "History", Won, new Rect(1615, 340, 300, 270));
                summary.rolled = (_, by) => { summaryAt = Mathf.Clamp(summaryAt + by, 0, Mathf.Max(0, Rows * Step - High)); summary.Again(); };
                history.rolled = (_, by) => { historyAt = Mathf.Clamp(historyAt + by, 0, Mathf.Max(0, play.won.Count * 27 + 1 - 270)); history.Again(); };
                summary.keep = history.keep = 0;
            }

            sealed class EveryFrame : MonoBehaviour { public Action act; void Update() => act(); }

            string Word(string key) => Lots.Word("gacha", key);
            GachaDetail.Stock Prize => near >= 0 && near < play.detail.limited.Length ? play.detail.limited[near] : play.First;
            int Rows => play.detail is not { } detail ? 0 : detail.summary.Length + (play.First != null ? detail.limited.Length : 0);
            float Step => play.First != null ? 26 : 24.8f;
            float High => play.First != null ? 260 : 270;

            public override void Load() { board.Now(); Quietly(play.Load); }
            public override void Again() { if (!Here) return; board.Again(); summary.Again(); history.Again(); }

            async void Choose()
            {
                if (play.busy || play.entries.Length == 0 || Asking) return;
                int chosen = await Pick(play.entries, play.current);
                if (chosen != 0 && chosen != play.current && Here) play.Look(chosen);
            }

            // ---- the picture

            static void Digits(Easel b, int value, float x, float y)
            {
                foreach (char digit in value.ToString()) { b.Art("num", x, y, 16, 28, new Rect((digit - '0') * 16, 0, 16, 28)); x += 16; }
            }

            protected override void Draw(Easel b)
            {
                var (detail, last, busy, next) = (play.detail, play.last, play.busy, play.Next);
                bool open = detail?.activity.open == true, limited = play.First != null, first = true;
                var lottery = detail?.lottery;
                var mileage = detail?.mileage;
                bool pair = mileage?.prizes.Length == 2;
                int many = detail?.Many ?? 1;
                string Due(string key) => mileage.special ? "[活动]道具不累计保底次数" : LotteryWords.Tinted(Word(key), next.points - mileage.points);
                LotteryStage.Show(b, tree, new LotteryStage.Hooks
                {
                    // The scene lies under the board.
                    draw = (name, owner, node, at) =>
                    {
                        if (name == "" && node.color != null && first) { first = false; return true; }
                        if (name == "oneNum") Digits(b, 1, 775, 938);
                        else if (name == "multiCountContain")
                        {
                            int wide = many.ToString().Length * 16;
                            float x = at.x + Mathf.Round((258 - wide - 84) / 2f);
                            Digits(b, many, x, 938);
                            b.Art("count@zz", x + wide + 4, 938, 26, 28);
                            b.Art("use@zz", x + wide + 34, 938, 50, 28);
                        }
                        else if (name == "mileageBar") { float full = next == null ? 0 : Mathf.Round(356 * Mathf.Min(1, (float)mileage.points / mileage.prizes[^1].points)); if (full > 0) b.Art("mileagebar", at.x, at.y, full, at.height); }
                        else return false;
                        return true;
                    },
                    visible = (name, owner, _) => name switch
                    {
                        "limitedFirstItemInfo" or "itemSummaryInfoVerLimitedGacha" => limited, "itemSummaryInfo" => !limited, "soldOut" => limited && Prize.left == 0,
                        "mileagePrizeItemInfo" => mileage != null && !pair, "mileagePrizeItemListInfo" or "prizeCountCont_2" => pair, "mileageBar" => next != null,
                        "PrizeCheckBg_0" => pair && mileage.points >= mileage.prizes[0].points, "PrizeCheckBg_1" => pair && mileage.points >= mileage.prizes[1].points,
                        "defaultItemWindow" => true, "itemGet" => last != null, "itemNotExist" => detail != null && detail.owned == 0 && last == null, "itemMileagePrizeConfirmed" => last?.sure != null,
                        "getItemDesc" => detail == null || detail.summary.Length < lottery.rewards, "buyButton" => detail == null || detail.packs.Length > 0, _ => null,
                    },
                    label = (name, owner) => detail == null ? null : name switch
                    {
                        "itemName" => lottery.caption is { Length: > 0 } caption ? caption : lottery.name, "itemUsePeriod" => LotteryWords.Schedule(detail), "itemUseful" => LotteryWords.Gives(detail),
                        "itemUseDesc" => detail.key != null ? LotteryWords.Fill(Word("itemUseDesc_needOther"), lottery.name, detail.key.name) : LotteryWords.Fill(Word("itemUseDesc"), lottery.name),
                        "itemBuyDesc" => detail.packs.Length > 0 ? LotteryWords.Fill(Word("itemBuyDesc"), lottery.name) : "", "getItemCount" => play.drawn ? LotteryWords.Fill(Word("getItemCount"), play.obtained) : "",
                        "itemGet" => last?.got, "itemMileagePrizeConfirmed" => last?.sure,
                        "firstItemName" when limited => LotteryWords.Lines(Prize.items), "firstItemCount" when limited => Prize.left > 0 ? LotteryWords.Tinted(Word("limitedCountUnit"), Prize.left) : LotteryWords.Fill(Word("limitedCountSoldOut")),
                        "prizeItemName" when next != null => LotteryWords.Lines(next.items), "prizeInfo" when next != null => Due(owner == "mileagePrizeItemInfo" ? "prizeInfoString" : "prizeInfoStringNew"),
                        "PrizeCount" when pair => mileage.prizes[owner[^1] - '0'].points.ToString(), _ => null,
                    },
                    button = name => name switch
                    {
                        "quitButton" => (Close, false, false, null), "oneUse" => (() => play.Use(1), busy, !open, "使用1个"), "multiUse" => (() => play.Use(many), busy, !open, $"使用{many}个"), "buyButton" => (play.OpenPacks, false, false, "兑换"), _ => null,
                    },
                    after = (name, owner, at) =>
                    {
                        if (name == "itemPreview1" && owner == "defaultItemWindow" && detail != null)
                        {
                            if (last is not { } got) { LotteryStage.Thing(b, 24, lottery.itemId, at); return; }
                            var (alpha, grow, turn) = play.Pop;
                            LotteryStage.Thing(b, got.item, at, alpha, grow, turn);
                        }
                        else if (name == "soldOut" || name == "firstItemCount" && limited && Prize.left > 0) { if (limited && Prize.items.Length > 0 && name != "soldOut") LotteryStage.Thing(b, Prize.items[0], new Rect(126, 138, 100, 100)); }
                        else if (name == "mileagePrizeItemInfo" && next?.items.Length > 0) LotteryStage.Thing(b, next.items[0], new Rect(at.x + 104, at.y + 40, 100, 100));
                        else if (name.StartsWith("PrizeBg_") && pair)
                        {
                            var items = mileage.prizes[name[^1] - '0'].items;
                            if (items.Length > 0) LotteryStage.Thing(b, items[0], new Rect(at.x + 3, at.y + 3, at.width - 6, at.height - 6));
                            b.Press("Ground", at.x, at.y, at.width, at.height, null).title = LotteryWords.Lines(items);
                        }
                    },
                });
                if (detail != null)
                {
                    string held = $"持有 {lottery.name} {detail.owned} 个" + (detail.key != null ? $"　{detail.key.name} {detail.key.owned} 个" : "");
                    LotteryStage.Say(b, held, 695, 836, 530, 20, 16, 0xcfe3ff, 0);
                }
                if (detail == null || play.entries.Length > 1)
                    foreach (var (name, title, x, by) in new[] { ("~c67c~cabd~d654~c0b4_01", "上一个扭蛋", 700f, -1), ("~c624~b978~d654~c0b4_01", "下一个扭蛋", 1190f, 1) })
                    {
                        b.Fit(Lots.Art(name + (b.StateOf(title) > 0 ? "~lit" : "")), x, 0, 30, 110, 99);
                        b.Press(title, x, 0, 30, 110, () => play.Turn(by));
                    }
                int state = b.StateOf("选择扭蛋");
                b.Frame("DefaultFocusedButton", state, 892, 129, 136, 36);
                LotteryStage.Say(b, "选择扭蛋", 892, 129, 136, 36, 16, whiteInks[state], 0);
                b.Press("选择扭蛋", 892, 129, 136, 36, Choose);
                b.beat = last is { } shown && Time.unscaledTime - shown.since < GachaPlay.Popping + 0.1f ? 0.001f : 0;
            }

            /// <summary>What it can give: the limited ones with what is left of them, and the rest.</summary>
            void Prizes(Easel b)
            {
                if (play.detail is not { } detail) return;
                ((RectTransform)b.transform).sizeDelta = new Vector2(298, High) * LotteryStage.Zoom;
                // The one that was pointed at stays until the mouse leaves the list.
                int before = near;
                if (play.First == null || !new Rect(25, 350, 298, High).Contains(b.Mouse)) near = -1;
                if (play.First != null) b.Press("Ground", 25, 350, 298, High, null);
                for (int i = Mathf.FloorToInt(summaryAt / Step); i < Rows && i * Step - summaryAt < High; i++)
                {
                    float y = 350 + i * Step - summaryAt;
                    if (play.First == null)
                    {
                        LotteryStage.Say(b, b.Short(LotteryWords.Lines(detail.summary[i].items), 16, 280), 25, y, 280, Step, 16, detail.summary[i].notice ? 0xffd84a : 0xedf1f7);
                        continue;
                    }
                    var stock = i < detail.limited.Length ? detail.limited[i] : null;
                    var items = stock?.items ?? detail.summary[i - detail.limited.Length].items;
                    LotteryStage.Say(b, b.Short(LotteryWords.Lines(items), 16, 243), 25, y, 243, 26, 16, 0xffff00);
                    LotteryStage.Say(b, LotteryWords.Fill(stock == null ? Word("unlimitedItemCount") : stock.left > 0 ? Word("limitedItemCount") : Word("limitedItemZeroCount"), stock?.left ?? 0), 25 + 243, y, 55, 26, 16, 0xffffff);
                    if (stock == null) continue;
                    if (b.Near("Rows")) near = i;
                    b.Press("Rows", 25, y, 298, 26, null).title = $"{LotteryWords.Lines(items)} · {stock.left}/{stock.count} · {(stock.weight / 100f).ToString("0.##", System.Globalization.CultureInfo.InvariantCulture)}%";
                }
                if (play.First == null) b.Press("Ground", 25, 350, 280, 270, null).title = $"共 {detail.lottery.rewards} 种道具" + (detail.lottery.sets > 1 ? $"，每次从 {detail.lottery.sets} 个奖池各获得 1 种" : "");
                if (before != near) board.Again();
            }

            /// <summary>What was won, the latest first.</summary>
            void Won(Easel b)
            {
                var won = play.won;
                for (int i = 0; i < won.Count; i++)
                {
                    float y = 341 + i * 27 - historyAt;
                    if (y < 314 || y > 610) continue;
                    if (won[i].marked) b.Art("labelbox_2", 1617, y, 274, 26);
                    LotteryStage.Say(b, won[i].text, 1617, y, 264, 26, 16, 0xffffff, 1);
                    b.Press("Rows", 1617, y, 274, 26, null).title = won[i].text;
                }
            }
        }
    }
}
