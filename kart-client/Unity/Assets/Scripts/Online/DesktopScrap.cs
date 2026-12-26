using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The garage's page 分解 (client/src/season/garage.ts): karts and parts are taken to pieces, and fragments buy parts.</summary>
    sealed partial class DesktopPages
    {
        sealed partial class Workshop
        {
            Breaker scrap;
            /// <summary>Whether its tab has opened it.</summary>
            bool tabbed;

            void EnterScrap()
            {
                tabbed = true;
                of.Run(() => EnterScrap(false));
            }

            async Awaitable EnterScrap(bool ofParts)
            {
                while (keeping) await Awaitable.NextFrameAsync();
                var next = new Breaker(this, ofParts);
                await next.Load();
                scrap = next;
                next.Show();
            }

            sealed class Breaker : Scrapyard
            {
                static readonly string[] rows = { "normal", "rare", "legend", "unique" };

                readonly Workshop of;
                int leaf;
                RectTransform page;
                Easel board, window;

                public Breaker(Workshop of, bool parts) : base(of, parts) => this.of = of;

                protected override bool Shown => page;
                protected override void Settled(bool bought)
                {
                    if (!bought && !parts) { of.leaf = 0; if (of.spot == Coating) of.look = null; of.Hint(); }  // a kart is gone
                    if (bought) of.of.Shut();
                }

                public void Show()
                {
                    page = of.page = of.of.Open(Leave, "garage", false);
                    board = Easel.On(page, "Scrap", Paint, true, 0, 0, 1600, 834).Now();
                    board.wheel = (_, by) => Turn(by);
                    board.gameObject.AddComponent<Tip>().of = this;
                    Heard.Of(board, false, true);
                    if (of.of.toast) of.of.toast.SetAsLastSibling();
                }

                public override void Again()
                {
                    leaf = Mathf.Min(leaf, Leaves - 1);
                    if (board) board.Again();
                    if (window) window.Again();
                }

                void Leave() { if (!busy) of.Return(); }
                void Go(Bay to) { if (!busy) of.Enter(to); }

                int Leaves => Mathf.Max(1, (Items().Length + Most - 1) / Most);

                void Turn(int by) { if (busy || of.of.dialog) return; leaf = Mathf.Clamp(leaf + by, 0, Leaves - 1); board.Again(); }

                protected override void Side(bool to)
                {
                    if (to == parts) return;
                    leaf = 0;
                    base.Side(to);
                }

                // ---- the page

                static readonly Dictionary<string, (string name, Bay to)> tabs = new() { ["partsInstall"] = ("部件", Bay.Parts), ["partsDisassemble"] = ("分解", Bay.Scrap), ["kartLevelUp"] = ("升级", Bay.Level), ["partsFactory"] = ("车辆改装", Bay.Factory) };

                /// <summary>What the mouse is on: its place and its words.</summary>
                string tip;

                sealed class Tip : MonoBehaviour
                {
                    public Breaker of;
                    Vector2 last;
                    void Update() { var now = ShopUi.Pointer(of.of.page); if (now != last) of.board.Again(); last = now; }
                }

                void Paint(Easel b)
                {
                    tip = null;
                    var mouse = ShopUi.Pointer(of.page);
                    b.Tree(Book.trees["scrap"], new Easel.Hooks
                    {
                        draw = (name, node, at) =>
                        {
                            if (name is not ("itemSelector" or "resultItemList")) return false;
                            Cards(b, node, at, mouse);
                            return true;
                        },
                        picture = name => name.StartsWith("select_") ? "check_" + (filter.Contains(name[^1] - '0') ? 4 : 1) : null,
                        label = name => name switch { "pageInfo" => $"{leaf + 1}/{Leaves}", "feeInfo" => "0", "partsComposite" => "", _ => tabs.ContainsKey(name) ? "" : null },
                        button = name =>
                        {
                            if (tabs.TryGetValue(name, out var tab)) return tab.to == Bay.Scrap ? (null, false, true, tab.name) : (() => Go(tab.to), busy, false, tab.name);
                            if (name.StartsWith("select_")) { int quality = name[^1] - '0'; return (() => { if (!filter.Remove(quality)) filter.Add(quality); leaf = 0; }, busy, false, qualities[quality]); }
                            return name switch
                            {
                                "partsComposite" => (null, true, false, "合成"),
                                "kartView" => (() => Side(false), busy, !parts, "车辆列表"),
                                "partsView" => (() => Side(true), busy, parts, "部件列表"),
                                "partsChange" => (Exchange, busy, false, "兑换部件碎片"),
                                "disassembleStart" => (Start, busy || chosen.Count == 0, false, "开始分解"),
                                "leftKartPage" => (() => Turn(-1), busy || leaf == 0, false, "上一页"),
                                "rightKartPage" => (() => Turn(1), busy || leaf + 1 == Leaves, false, "下一页"),
                                _ => null,
                            };
                        },
                        after = (name, at) =>
                        {
                            // The tabs' words stand at places of their own, and are not bright on what is only switched off for a moment.
                            string word = name == "partsComposite" ? "合成" : tabs.TryGetValue(name, out var tab) ? tab.name : null;
                            if (word == null) return;
                            int state = name == "partsDisassemble" ? 2 : name == "partsComposite" ? 3 : b.StateOf(word);
                            b.From(word, at.x + (name == "partsFactory" ? 50 : 60), at.center.y, 16, state == 0 ? 0x878d92 : state == 1 ? Workshop.Over : 0xffffff);
                        },
                    });
                    if (tip == null || of.of.dialog) return;
                    float width = Mathf.Ceil(b.Wide(tip, 14)) + 24, x = Mathf.Min(1595 - width, mouse.x + 14), y = Mathf.Min(857, mouse.y + 16);
                    b.Frame("DefaultTooltip", 0, x, y, width, 38);
                    b.Rich(tip, x + 12, y, width - 24, 38, 14, 0xffffff, -1, true);
                }

                void Cards(Easel b, WebNode list, Rect at, Vector2 mouse)
                {
                    bool out_ = list.name == "resultItemList";
                    var cards = out_ ? gains.Select(one => (one.category, one.itemId, one.name, one.count, quality: one.quality ?? 0, engine: one.engine ?? 0, item: (ScrapItem)null)).ToArray()
                        : Items().Skip(leaf * Most).Take(Most).Select(one => (one.category, one.itemId, one.name, one.count, one.quality, one.engine, item: one)).ToArray();
                    for (int i = 0; i < cards.Length; i++)
                    {
                        var card = cards[i];
                        var tree = Book.trees[(out_ ? "result" : "card") + (card.engine == 9 ? "12" : "")];
                        float width = tree.at[2], height = tree.at[3], x = at.x + i % list.columns.Value * (width + list.margin[0]), y = at.y + i / list.columns.Value * (height + list.margin[1]);
                        bool on = !out_ && chosen.ContainsKey(Key(card.item));
                        bool near = !out_ && b.StateOf(card.name) is 1 or 2;
                        b.Art(out_ ? $"unique{card.quality}_x" : "disassemble_img_kartSelectBG", x, y, width, height, new Rect(near || on ? 0 : width, 0, width, height));
                        b.Tree(tree, new Easel.Hooks
                        {
                            visible = (name, _) => name switch { "selected" => on, "leftCount" => card.count > 1, "growthKartIcon" or "riderOn" or "effect" => false, _ => null },
                            picture = name => name switch { "uniqueLevel" => $"disassemble_img_itemGrade{card.quality}@zz", "disassembleItemCard" or "disassembleResultCard" => "", _ => null },
                            label = name => name switch { "itemNameLabel" => "", "leftCount" => (on ? card.item.chosen + " / " : "") + card.count, _ => null },
                            after = (name, place) =>
                            {
                                if (name == "shopItemContainer") Look(b, card.category, card.itemId, card.engine, card.quality, place);
                                if (name == "itemNameLabel" && out_) b.Mid(card.name, place.center.x, place.center.y, 16, 0x1e1e1e);
                            },
                        }, x, y);
                        if (new Rect(x, y, width, height).Contains(mouse)) tip = card.name + (card.count > 1 ? " × " + card.count : "");
                        if (!out_) b.Press(card.name, x, y, width, height, () => Toggle(card.item), busy);
                    }
                }

                void Look(Easel b, int category, int itemId, int engine, int quality, Rect at)
                {
                    if (Picture(category, itemId, engine, quality) is { } picture) b.Fit(picture, at.x, at.y, at.width, at.height, 1.4f);
                    else if (XunPart(category, itemId) is { } part)
                    {
                        float width = Mathf.Min(at.width, at.height * 180 / 103), height = width * 103 / 180;
                        of.DrawPart(b, part, at.center.x - width / 2, at.center.y - height / 2, width, height, 180);
                    }
                    else { float side = Mathf.Min(at.width, at.height); b.Thing(category, itemId, at.center.x - side / 2, at.center.y - side / 2 - (category == Server.KartSlot ? 3 : 2), side, side); }
                }

                protected override async Awaitable<bool> Sure(string title, string words)
                {
                    bool? answer = null;
                    void Say(bool given) { answer = given; board.Rest(); }
                    var asked = of.Question(title, words, () => Say(true), () => Say(false), of.of.dialog, 0.45f);
                    while (answer == null && asked) await Awaitable.NextFrameAsync();
                    return answer == true;
                }

                // ---- windows

                protected override void HowMany(ScrapItem one)
                {
                    var over = of.of.Over();
                    WebField count = null;
                    void Close() { of.of.Shut(); Again(); }
                    void Done()
                    {
                        if (Pick(one, count.text)) Close();
                    }
                    void Add(int by) { int.TryParse(count.text, out int many); count.text = Mathf.Clamp(many + by, 1, one.count).ToString(); }
                    over.gameObject.AddComponent<HomeKeys>().Set(Close, Done);
                    window = Easel.On(over, "Quantity", b =>
                    {
                        b.Press("Shade", 0, 0, 1600, 834, null);
                        b.Tree(Book.trees["quantity"], new Easel.Hooks
                        {
                            label = name => name switch { "partsPieceExchangeDlgFrame" => "分解数量", "partsPieceText" => $"{one.name}|{one.count}", _ => null },
                            button = name => name switch { "okButton" => (Done, false, false, "确定"), "cancelButton" => (Close, false, false, "取消"), "addCountBtn" => (() => Add(1), false, false, "+"), "subCountBtn" => (() => Add(-1), false, false, "-"), _ => null },
                        });
                    }, true, 0, 0, 1600, 834).Now();
                    count = WebUi.Type(over, "分解数量", 721, 447, 110, 24, 14, Navy, limit: 10);
                    count.contentType = InputField.ContentType.IntegerNumber;
                    count.text = "1";
                    count.whole = true;
                    count.ActivateInputField();
                }

                void Exchange()
                {
                    var over = of.of.Over();
                    void Close() { if (!busy) of.of.Shut(); }
                    over.gameObject.AddComponent<HomeKeys>();
                    of.of.WindowFocus(over, null, Close);
                    window = Easel.On(over, "Exchange", b =>
                    {
                        b.Press("Shade", 0, 0, 1600, 834, null);
                        b.Tree(Book.trees["exchange"], new Easel.Hooks
                        {
                            label = name => name.StartsWith("partsPieceCount_") ? Pieces(name.EndsWith("_X") ? 7 : 8).ToString() : null,
                            button = name =>
                            {
                                if (name == "ok") return (Close, false, false, "Close");
                                int row = Array.FindIndex(rows, one => name.StartsWith(one + "ChangeButton_"));
                                if (row < 0) return null;
                                bool x = name.EndsWith("_X");
                                return (() => Buy(x ? 7 : 8, 4 - row), busy, false, Changing[$"partsTitle{row + 1}_{(x ? "X" : "V1")}"]);
                            },
                        });
                    }, true, 0, 0, 1600, 834).Now();
                }
            }
        }
    }
}
