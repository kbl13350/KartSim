using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>分解 of the phone's garage.</summary>
    partial class OnlinePages
    {
        sealed partial class PhoneBench
        {
            Yard yard;

            sealed class Yard : Scrapyard
            {
                readonly PhoneBench of;
                OnlinePages Pages => of.of;
                public Yard(PhoneBench of, bool parts) : base(of, parts) => this.of = of;

                public bool Busy => busy;
                protected override bool Shown => of.body && of.yard == this;
                public override void Again() { if (Shown) of.Draw(); }

                /// <summary>`busy`: nothing can be pressed while the server is asked.</summary>
                public void Draw()
                {
                    var on = of.body;
                    float left = of.left, wide = of.wide;
                    // Two lists and four grades in one row, closer together on narrow screens.
                    float side = Mathf.Min(210, (wide - 5 * Gap) * 0.19f), grade = Mathf.Min(150, (wide - 2 * side - 6 * Gap) / 4), x = left;
                    foreach (var (name, to) in new[] { ("车辆列表", false), ("部件列表", true) })
                    {
                        Button(on, name, TopLeft, new Vector2(x, -96), new Vector2(side, 80), to == parts ? Look.Main : busy ? Look.Off : Look.Second, 29, () => { if (to == parts) return; Side(to); Again(); });
                        x += side + Gap;
                    }
                    x = left + wide - 4 * grade - 3 * Gap;
                    for (int i = 1; i <= 4; i++)
                    {
                        int quality = i;
                        bool lit = filter.Contains(i);
                        var button = At(qualities[i], on, TopLeft, new Vector2(x, -96), new Vector2(grade, 80));
                        var color = qualityColors[i];
                        if (lit) Round(button, Color.Lerp(color, Color.white, 0.15f), color, 10); else Round(button, new Color(0.1f, 0.16f, 0.36f, 0.75f), new Color(0.1f, 0.16f, 0.36f, 0.75f), 10);
                        Clickable(button.GetComponent<Slant>(), () => { if (busy) return; if (!filter.Remove(quality)) filter.Add(quality); Again(); });
                        Label((lit ? "✓ " : "") + qualities[i], button, Center, Vector2.zero, button.sizeDelta - new Vector2(8, 0), 28, TextAnchor.MiddleCenter, lit ? Color.white : Soft).Fitted();
                        x += grade + Gap;
                    }
                    for (int i = 1; i <= 2; i++) Label(Words["disassembleTip" + i], on, TopLeft, new Vector2(left, -156 - i * 26), new Vector2(wide, 26), 20, TextAnchor.MiddleLeft, Soft).Fitted();
                    var items = Items();
                    of.Grid(items.Length, 240, 18 + Foot + 6, 206, 196, (card, i) => Card(card, items[i]), parts ? "暂无部件" : "暂无车辆");
                    float third = (wide - 2 * Gap) / 3;
                    Label($"已选择 {chosen.Count} / {Most}", on, BottomLeft, new Vector2(left + 8, 18), new Vector2(third - 8, Foot), 30, TextAnchor.MiddleLeft, Color.white);
                    Button(on, "兑换部件碎片", BottomLeft, new Vector2(left + third + Gap, 18), new Vector2(third, Foot), On(!busy), 32, Exchange);
                    Button(on, "开始分解", BottomLeft, new Vector2(left + 2 * (third + Gap), 18), new Vector2(third, Foot), On(!busy && chosen.Count > 0, Look.Main), 34, Start);
                }

                void Card(RectTransform card, ScrapItem one)
                {
                    card.name = one.name;
                    bool on = chosen.ContainsKey(Key(one));
                    var shape = Body(card, on ? Yellow : Pale, qualityColors[one.quality is >= 1 and <= 4 ? one.quality : 0]);
                    CardName(card, one.name, 22);
                    Drawn(card, Center, new Vector2(0, -18), card.sizeDelta - new Vector2(16, 58), one.category, one.itemId, one.engine, one.quality);
                    if (one.count > 1) Tag(card, (on ? one.chosen + " / " : "") + one.count);
                    if (on)
                    {
                        Round(At("Edge", card, BottomLeft, new Vector2(2, 2), new Vector2(card.sizeDelta.x - 4, 8)), Yellow, YellowDeep, 3);
                        var tick = At("Tick", card, TopLeft, new Vector2(6, -48), new Vector2(44, 44));
                        Round(tick, Yellow, YellowDeep, 22);
                        Label("✓", tick, Center, Vector2.zero, tick.sizeDelta, 32, TextAnchor.MiddleCenter, Brown);
                    }
                    Clickable(shape, () => { if (busy) return; Toggle(one); Again(); });
                }

                static void Drawn(Transform on, Vector2 corner, Vector2 at, Vector2 size, int category, int itemId, int engine, int quality)
                {
                    if (Picture(category, itemId, engine, quality) is { } picture) Pictured(on, corner, at, size, picture, 1.6f);
                    else if (XunPart(category, itemId) is { } part) PartPicture(on, corner, at, size, part);
                    else ItemPicture.Show(on, corner, at, size, category, itemId, category == Server.KartSlot ? "kart" : "etc");
                }

                // ---- windows

                protected override async Awaitable<bool> Sure(string title, string words)
                {
                    bool agreed = await of.Sure(title, words);
                    if (!agreed && title == "兑换部件碎片" && Shown && !Pages.dialog) Exchange();
                    return agreed;
                }

                protected override void HowMany(ScrapItem one)
                {
                    var card = Pages.Window("分解数量", Pages.Over(shade, shade, false), new Vector2(780, 470));
                    Label(one.name, card, TopLeft, new Vector2(40, -92), new Vector2(700, 50), 32, TextAnchor.MiddleCenter, Ink).Fitted();
                    Label("持有数量 " + one.count, card, TopLeft, new Vector2(40, -142), new Vector2(700, 40), 26, TextAnchor.MiddleCenter, Dim);
                    var count = Field(card, new Vector2(0.5f, 1), new Vector2(0, -206), new Vector2(240, 84), "数量", limit: 10);
                    count.contentType = InputField.ContentType.IntegerNumber;
                    count.textComponent.alignment = TextAnchor.MiddleCenter;
                    count.text = "1";
                    void Add(int by) { int.TryParse(count.text, out int many); count.text = Mathf.Clamp(many + by, 1, one.count).ToString(); }
                    Push(card, "−", new Vector2(0.5f, 1), new Vector2(-180, -206), new Vector2(84, 84), Look.Second, 50, () => Add(-1));
                    Push(card, "+", new Vector2(0.5f, 1), new Vector2(180, -206), new Vector2(84, 84), Look.Second, 50, () => Add(1));
                    Push(card, "确定", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, () => { if (Pick(one, count.text)) Pages.Close(); });
                    Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, Pages.Close);
                }

                void Exchange()
                {
                    var card = Pages.Window(Changing["changeTitle"], Pages.Over(shade, shade), new Vector2(Mathf.Min(1400, Pages.page.rect.width - 40), 800));
                    float half = (card.sizeDelta.x - 60) / 2;
                    foreach (var (engine, kind, x) in new[] { (8, "V1", 20f), (7, "X", half + 40) })
                    {
                        Drawn(card, TopLeft, new Vector2(x + 4, -84), new Vector2(56, 56), 67, engine - 6, 0, 0);
                        Label($"{kind}代部件碎片", card, TopLeft, new Vector2(x + 70, -84), new Vector2(half - 270, 56), 28, TextAnchor.MiddleLeft, Ink).Fitted();
                        Label($"{Changing["partsPieceTotalCount"]} {Pieces(engine):N0}", card, TopLeft, new Vector2(x + half - 204, -84), new Vector2(200, 56), 26, TextAnchor.MiddleRight, SkyDeep).Fitted();
                        for (int i = 1; i <= 4; i++)
                        {
                            int grade = 5 - i;
                            string title = Changing[$"partsTitle{i}_{kind}"];
                            var row = At(title, card, TopLeft, new Vector2(x, -148 - (i - 1) * 160), new Vector2(half, 150));
                            CardGround(row);
                            var sign = At("Sign", row, new Vector2(0, 0.5f), new Vector2(12, 0), new Vector2(116, 116));
                            Framed(sign, Pale, qualityColors[grade], Color.Lerp(qualityColors[grade], Navy, 0.6f), 8);
                            Drawn(sign, Center, Vector2.zero, new Vector2(100, 100), 63, 0, engine, grade);
                            float room = half - 140 - 150;
                            Label(title, row, TopLeft, new Vector2(140, -10), new Vector2(room, 44), 28, TextAnchor.MiddleLeft, Ink).Fitted();
                            Label(Changing[$"partsChangeDesc{i}_{kind}"].Replace("随机", "\n随机"), row, TopLeft, new Vector2(140, -56), new Vector2(room, 84), 21, TextAnchor.UpperLeft, Dim).Fitted();
                            Button(row, Changing["changeButtonText"], new Vector2(1, 0.5f), new Vector2(-12, 0), new Vector2(130, 84), Pieces(engine) >= Price(engine, grade) ? Look.Main : Look.Second, 32, () => Buy(engine, grade)).name = "兑换" + title;
                        }
                    }
                }

                /// <summary>The window 分解结果; the part that fragments gave is shown in it, too.</summary>
                protected override void Settled(bool bought)
                {
                    if (gains.Length == 0) return;
                    int columns = Mathf.Min(gains.Length, 5), rows = Mathf.Min(2, (gains.Length + 4) / 5);
                    var card = Pages.Window(bought ? Changing["changeTitle"] : Words["disassembleResult"], Pages.Over(shade, shade), new Vector2(Mathf.Clamp(columns * 200 + 60, 560, Pages.page.rect.width - 40), 84 + rows * 206 + 136));
                    var field = Stretch("Field", card);
                    float beside = (card.sizeDelta.x - columns * 200) / 2;
                    (field.offsetMin, field.offsetMax) = (new Vector2(beside + 4, 126), new Vector2(22 - beside, -84));
                    var shown = gains;
                    Pages.Grid(shown.Length, "", 0, 206, (place, i) =>
                    {
                        var one = shown[i];
                        Body(place, Pale, qualityColors[one.quality is >= 1 and <= 4 and var quality ? quality : 0]);
                        CardName(place, one.name, 22);
                        Drawn(place, Center, new Vector2(0, -18), place.sizeDelta - new Vector2(16, 58), one.category, one.itemId, one.engine ?? 0, one.quality ?? 0);
                        if (one.count > 1) Tag(place, "×" + one.count);
                    }, 0, 190, field);
                    Push(card, "确认", Bottom, new Vector2(0, 24), new Vector2(310, 88), Look.Main, 36, Pages.Close);
                }
            }
        }
    }
}
