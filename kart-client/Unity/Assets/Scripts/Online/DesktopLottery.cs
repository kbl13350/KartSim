using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>寻宝活动, 精品道具 and BINGO2 of the lobby's activities: what the three have in common, and the windows 兑换 and 选择扭蛋 (lottery-shell.ts, lottery-windows.ts).</summary>
    sealed partial class DesktopPages
    {
        static WebWindows Lots => WebWindows.Of("lottery");

        /// <summary>Opens the activity of that name in the lobby; false if it is none of these.</summary>
        bool OpenLottery(string id, int itemId = 0)
        {
            if (id is not ("treasureHunt" or "gacha" or "bingo")) return false;
            Lottery made = id switch { "treasureHunt" => new Treasure(this), "gacha" => new GachaHall(this, itemId), _ => new Bingo(this) };
            made.Load();
            return true;
        }

        abstract class Lottery : ILotteryView
        {
            protected readonly DesktopPages of;
            protected readonly Server server;
            protected readonly RectTransform window;
            protected readonly Easel board;
            readonly FocusOn focused = new();
            int asking;
            (long, long, long) shown;

            protected Lottery(DesktopPages of, string name)
            {
                (this.of, server) = (of, of.server);
                window = of.Raise(name, Close);
                Heard.Of(window, true, true);
                of.StageFocus(window, focused, Close);
                board = Stage(window, "Stage", Draw);
                board.keep = 40;
                shown = Money;
            }

            protected Easel Stage(Transform on, string name, Action<Easel> draw, Rect? clip = null)
            {
                var at = clip ?? new Rect(0, 0, LotteryStage.Wide, LotteryStage.High);
                var made = Easel.On(on, name, b => { draw(b); Tell(b); }, clip != null, at.x, at.y, at.width, at.height, LotteryStage.Zoom);
                made.from = Lots;
                return made;
            }

            /// <summary>What a browser tells after a moment over a place.</summary>
            void Tell(Easel b)
            {
                foreach (var zone in b.GetComponentsInChildren<Easel.Zone>()) if (zone.title != null && !zone.GetComponent<Titled>()) Titled.Add(zone, of.menus.Safe, () => zone.title);
            }

            public bool Here => window;
            public bool Asking => asking > 0;
            public virtual void Again()
            {
                if (!Here) return;
                board.Again();
                // The bar of the lobby behind, too.
                if (Money != shown) { shown = Money; of.Renew(); }
            }
            (long, long, long) Money => server.Me?.wallet is { } all ? (all.coupon, all.lucci, all.koin) : default;
            public void Quietly(Func<Awaitable> work) => of.Quietly(work);
            public virtual Awaitable<int> Dialog(BingoAsk ask) => throw new NotSupportedException();
            public abstract void Load();
            protected abstract void Draw(Easel b);
            protected virtual void Leaving() { }

            protected void Close()
            {
                if (!window) return;
                Leaving();
                of.Lower(window, true);
                of.Renew();
                of.Quietly(server.LoadOwned);
            }

            public void Notice(string text, float seconds) { if (Here) of.Tell(text, seconds); }
            protected void Notice(string text) => Notice(text, 3.2f);
            public void Refused(ServerException refused, string before, float seconds) { if (!refused.EndsLogin) Notice(before + LotteryWords.Refusal(refused), seconds); else if (server.Ended != null) of.ShowTitle(); }

            /// <summary>What is done while a window over the stage waits for an answer.</summary>
            protected async Awaitable<T> Over<T>(Func<Awaitable<T>> ask)
            {
                asking++;
                try { return await ask(); }
                finally { asking--; focused.name = null; Again(); }
            }

            public Awaitable<bool> Ask(string title, string words, string yes) => Over(() =>
            {
                var asked = of.Asked(title, words, yes, "取消", 0);
                if (of.stack.Count > 0) Heard.Of(of.stack[^1], false, false);
                return asked;
            });

            // ---- 兑换

            async Awaitable<bool> Buy(LotteryPack pack)
            {
                if (server.Me?.wallet is not { } wallet || LotteryWords.Of(wallet, pack.currency) < pack.price) { Notice(LotteryWords.Refusal("INSUFFICIENT_FUNDS")); return false; }
                try
                {
                    var items = await server.BuyPack(pack);
                    of.Quietly(server.Refresh);
                    Again();
                    string got = LotteryWords.List(items.Where(item => !item.owned));
                    Notice($"兑换成功！获得 {(got == "" ? pack.name : got)}");
                    return true;
                }
                catch (ServerException refused) { Refused(refused, "", 3.2f); return false; }
            }

            /// <summary>The original's packs with their prices; whether something was bought.</summary>
            public Awaitable<bool> Packs(LotteryPack[] packs, Action bought) => Over(async () =>
            {
                const int rows = 6, Sub = 0x586981;
                int pages = Mathf.Max(1, (packs.Length + rows - 1) / rows), sheet = 0, row = 0;
                bool any = false, shut = false;
                var buying = new System.Collections.Generic.HashSet<int>();
                var tree = Lots["packs" + (pages > 1 ? 7 : Mathf.Max(1, packs.Length))];
                void No() => shut = true;
                var over = of.Raise("兑换", No);
                Heard.Of(over, false, true);
                of.WindowFocus(over, "关闭", () => { PageSounds.Play(PageSounds.Kind.click); No(); });
                Easel list = null;
                async void Get(LotteryPack pack)
                {
                    if (!buying.Add(pack.stockId)) return;
                    if (await Buy(pack)) { any = true; bought?.Invoke(); }
                    buying.Remove(pack.stockId);
                    if (list) list.Again();
                }
                LotteryPack One() => packs.ElementAtOrDefault(sheet * rows + row);
                list = Easel.On(over, "Packs", b => b.Tree(tree, new Easel.Hooks
                {
                    common = true,
                    visible = (name, _) =>
                    {
                        if (name.StartsWith("packRow")) { row = name[^1] - '0'; return One() != null; }
                        return name == "packEmpty" ? packs.Length == 0 : null;
                    },
                    label = name => name switch { "packDialog" => "兑换", "pageText" => $"{sheet + 1}/{pages}", "packBuy" => "兑换", "cancelButton" => "关闭", _ => null },
                    button = name => name switch
                    {
                        "packBuy" when One() is { } pack => (() => Get(pack), buying.Contains(pack.stockId), false, "兑换 " + pack.name),
                        "prevPage" => (() => sheet--, sheet == 0, false, "上一页"), "nextPage" => (() => sheet++, sheet == pages - 1, false, "下一页"),
                        "cancelButton" => (No, false, false, "关闭"), "closeButton" => (No, false, false, "收起"), _ => null,
                    },
                    draw = (name, _, at) =>
                    {
                        if (name == "packEmpty") { b.Mid("暂时没有可兑换的礼包。", at.center.x, at.center.y, 16, Sub); return true; }
                        if (name == "walletText") { Wallet(b, at); return true; }
                        if (!name.StartsWith("pack") || One() is not { } pack) return false;
                        if (name == "packPicture") { if (pack.items.Length > 0) LotteryStage.InWindow(b, pack.items[0].category, pack.items[0].itemId, at); }
                        else if (name == "packName") Told(b, pack.name, at, 16, Ink, 21, 1);
                        else if (name == "packItems") Told(b, LotteryWords.Lines(pack.items), at, 13, Sub, 19, 2);
                        else if (name == "packPrice") Amount(b, at, pack.price, pack.currency, true, pack.currency switch { "coupon" => 0xd66800, "lucci" => 0x1e73c8, _ => 0x2a9a3c }, 16);
                        else return false;
                        return true;
                    },
                }));
                list.from = Lots;
                list.keep = 24;
                list.Now();
                while (over && Here && !shut) await Awaitable.NextFrameAsync();
                of.Lower(over);
                return any;
            });

            /// <summary>Lines cut off with dots after `most` of them.</summary>
            static void Told(Easel b, string text, Rect at, int px, int color, float step, int most, int side = -1, bool middle = false)
            {
                var lines = b.Lines(text, px, at.width);
                if (lines.Count > most) { lines[most - 1] = b.Short(lines[most - 1] + string.Concat(lines.Skip(most)), px, at.width); lines.RemoveRange(most, lines.Count - most); }
                float top = middle ? at.y + (at.height - lines.Count * step) / 2 : at.y;
                for (int i = 0; i < lines.Count; i++)
                {
                    float y = top + (i + 0.5f) * step;
                    if (side < 0) b.From(lines[i], at.x, y, px, color); else if (side == 0) b.Mid(lines[i], at.center.x, y, px, color); else b.Upto(lines[i], at.xMax, y, px, color);
                }
            }

            static void Amount(Easel b, Rect at, long amount, string currency, bool right, int color, int px)
            {
                string text = LotteryWords.Amount(amount, currency);
                float x = right ? at.xMax - b.Wide(text, px) - 24 : at.x;
                b.Fit(Lots.Art("coin-" + (currency == "coupon" ? "cash" : currency)), x, at.center.y - 10, 20, 20);
                b.From(text, x + 24, at.center.y + 1, px, color);
            }

            void Wallet(Easel b, Rect at)
            {
                if (server.Me?.wallet is not { } wallet) return;
                b.From("持有：", at.x, at.center.y + 1, 14, 0x586981);
                float start = at.x + b.Wide("持有：", 14) + 10, slot = (at.xMax - start) / 3;
                string[] all = { "coupon", "lucci", "koin" };
                for (int i = 0; i < 3; i++) Amount(b, new Rect(start + i * slot, at.y, slot, at.height), LotteryWords.Of(wallet, all[i]), all[i], false, Ink, 14);
            }

            // ---- 选择扭蛋

            /// <summary>The number of the lottery that was chosen, or 0.</summary>
            protected Awaitable<int> Pick(GachaEntry[] entries, int current) => Over(async () =>
            {
                const int most = 10;
                int pages = Mathf.Max(1, (entries.Length + most - 1) / most), sheet = Mathf.Max(0, Array.FindIndex(entries, one => one.itemId == current)) / most, cell = 0, chosen = 0;
                bool shut = false;
                void No() => shut = true;
                var over = of.Raise("选择扭蛋", No);
                Heard.Of(over, false, true);
                of.WindowFocus(over, "收起", () => { PageSounds.Play(PageSounds.Kind.click); No(); });
                GachaEntry One() => entries.ElementAtOrDefault(sheet * most + cell);
                var list = Easel.On(over, "Gachas", b => b.Tree(Lots["picker"], new Easel.Hooks
                {
                    common = true,
                    visible = (name, _) =>
                    {
                        if (name.StartsWith("gachaCell")) { cell = name[^1] - '0'; return One() != null; }
                        return name switch { "gachaMark" => One().itemId == current, "prevPage" or "nextPage" or "pageText" => pages > 1, _ => null };
                    },
                    label = name => name switch { "pageText" => $"{sheet + 1}/{pages}", "itemPeriod" => !One().open ? "未开放" : One().owned > 0 ? "可使用" : "可兑换", "gachaButton" => "", _ => null },
                    button = name =>
                    {
                        if (name == "gachaButton" && One() is { } one) return (() => (chosen, shut) = (one.itemId, true), false, false, "≡" + sheet + cell + " " + one.name);
                        return name switch { "prevPage" => (() => sheet--, sheet == 0, false, "上一页"), "nextPage" => (() => sheet++, sheet == pages - 1, false, "下一页"), "closeButton" => (No, false, false, "收起"), _ => null };
                    },
                    draw = (name, _, at) =>
                    {
                        if (name == "itemName") Told(b, One().name, at, 16, Ink, 21, 1, 0, true);
                        else if (name == "itemCount") Told(b, $"持有 {One().owned} 个", new Rect(at.x, at.y, at.width - 16, at.height), 14, 0x586981, 19, 1, 1);
                        else if (name == "itemPanel") LotteryStage.InWindow(b, 24, One().itemId, new Rect(at.center.x - 64, at.y + 52, 128, 128));
                        else if (name == "itemInfo") { if (One().key is { } key) Told(b, $"需同时使用 {key.name}（持有 {key.owned} 个）", at, 14, 0x404b5f, 18, 2, 0, true); }
                        else return false;
                        return true;
                    },
                }));
                list.from = Lots;
                list.keep = 24;
                list.Now();
                while (over && Here && !shut) await Awaitable.NextFrameAsync();
                of.Lower(over);
                return chosen;
            });
        }
    }
}
