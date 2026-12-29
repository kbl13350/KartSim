using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The garage as the web client draws it (client/src/ui/garage-*.ts and season/garage.ts).</summary>
    sealed partial class DesktopPages
    {
        Workshop workshop;

        private protected override void ShowGarage()
        {
            (workshop = new Workshop(this)).Begin(garageAt);
            garageAt = null;
            Music.Garage();
        }

        /// <summary>The page of the garage that is asked for: parts, level, disassemble (karts) or disassembleParts.</summary>
        string garageAt;
        void OpenGarage(string at) { garageAt = at; OpenGarage(); }

        /// <summary>What the browser says after a moment about the thing under the mouse.</summary>
        sealed class Titles : MonoBehaviour
        {
            Easel.Zone at;
            float since;
            RectTransform box;
            void Update()
            {
                var now = Easel.Zone.Under;
                if (now != at || now && now.held) { (at, since) = (now, now && now.held ? float.PositiveInfinity : Time.unscaledTime); if (box) Destroy(box.gameObject); return; }
                if (!at || at.title == null || box || Time.unscaledTime - since < 0.7f) return;
                RectTransformUtility.ScreenPointToLocalPointInRectangle((RectTransform)transform, UnityEngine.InputSystem.Pointer.current?.position.ReadValue() ?? Vector2.zero, GetComponentInParent<Canvas>().rootCanvas.worldCamera, out var place);
                var rect = ((RectTransform)transform).rect;
                string[] lines = at.title.Split('\n', '|');
                box = WebUi.Box("Title", transform, 0, 0, 10, 10);
                var words = lines.Select((line, i) => WebUi.Say(box, line, 5, 3 + i * 16, 900, 16, 12, 0x262626)).ToArray();
                float width = words.Max(word => word.preferredWidth) + 10, height = lines.Length * 16 + 6;
                WebUi.Fill(box, 0, 0, width, height, WebUi.Hex(0xf2f2f2)).transform.SetAsFirstSibling();
                WebUi.Fill(box, -1, -1, width + 2, height + 2, WebUi.Hex(0xb5b5b5)).transform.SetAsFirstSibling();
                box.anchoredPosition = new Vector2(Mathf.Min(place.x - rect.xMin + 4, 1596 - width), -Mathf.Min(rect.yMax - place.y + 20, 896 - height));
            }
            void OnDisable() { if (box) Destroy(box.gameObject); at = null; }
        }

        sealed partial class Workshop : Bench
        {
            /// <summary>The angle at which a kart stands.</summary>
            const float Front = -45;
            const int Soft = 0xeff5fa, Dim = 0x878d92, Over = 0x06acff;

            readonly DesktopPages of;
            /// <summary>The page of the list of karts.</summary>
            int leaf;
            /// <summary>By how many rows the parts are scrolled.</summary>
            float row;
            /// <summary>The part whose look Escape has ended although the mouse is still on it.</summary>
            GaragePart ended;

            RectTransform page;
            Easel below, front, stock;
            KartStage stand;
            LiveCards living;
            WebField finder;

            public Workshop(DesktopPages of) : base(of) => this.of = of;

            public void Begin(string at)
            {
                Take(Driven);
                Enter(at == "level" ? Bay.Level : Bay.Parts);
                if (at?.StartsWith("disassemble") == true) of.Quietly(() => EnterScrap(at == "disassembleParts"));
                finder.Select();
                of.Run(async () => { await server.LoadHidden(); Again(); });
            }

            protected override void Take(OwnedItem one)
            {
                base.Take(one);
                row = 0;
            }

            protected override bool Shown => below;
            protected override void Upwards() => row = 0;
            protected override void Ridden(bool lent) { if (bay == Bay.Factory && lent != about.factory) Draw(); }

            protected override void Again()
            {
                foreach (var one in new[] { below, front, stock }) if (one) one.Again();
                if (scrap != null) scrap.Again();
            }

            /// <summary>Escape ends a look at something, never the page.</summary>
            void Leave()
            {
                if (listed) listed = false;
                else if (look != null)
                {
                    if (spot != Coating) { Open(false, false); Easel.Last = null; }  // the parts are listed anew
                    look = null;
                    Wear();
                }
                else (ended, tried) = (tried, null);
                escaped = Easel.Last;
                if (escaped && framed.Contains(escaped.name)) Easel.Mark(escaped);
                Again();
            }
            /// <summary>What had the focus when Escape was pressed.</summary>
            Easel.Zone escaped;

            /// <summary>Back from the page 分解 to the one before, as that was left.</summary>
            void Return()
            {
                scrap = null;
                Draw();
                if (look != null) Wear();
                if (tabbed) Easel.Back(front.Find("分解")); else finder?.Select();
            }

            /// <summary>Another page, or the open one from its beginning; there 变形预览 stays open unless it showed a lamp or a flame.</summary>
            void Enter(Bay to)
            {
                if (to == Bay.Scrap) { EnterScrap(); return; }
                bool same = to == bay && page, drawn = same && scrap == null, open = same && opened && (look == null || spot == Coating), worn = look != null;
                (bay, leaf, tried, look, empty, scrap) = (to, 0, null, null, false, null);
                if (!same) row = 0;
                if (to == Bay.Level) TakeUpgradable();
                Hint();
                if (!drawn) { opened = open; Draw(); return; }
                if (open != opened) Open(open, false);
                if (worn) Wear();
                Again();
            }

            void Draw()
            {
                page = of.Open(Leave, "garage", false);
                page.gameObject.AddComponent<Titles>();
                below = Easel.On(page, "Below", bay switch { Bay.Parts => DrawPartsBelow, Bay.Level => DrawLevelBelow, _ => DrawFactoryBelow }, true, 0, 0, 1600, 834).Now();
                var (x, y, width, height) = bay switch { Bay.Parts => (85, 100, 1250, 500), Bay.Level => (470, 110, 480, 480), _ => (102, 164, 485, 268) };
                const float half = 0.1525f;
                float rest = opened ? Front - 90 : Front;
                stand = null;
                if (!empty && (bay != Bay.Factory || about.factory && !Practice))
                {
                    stand = KartStage.Show(page, x, y, width, height, rest, 5.553f, 2 * 12.367f * half, 1.3f, false, 2 * Mathf.Atan(half) * Mathf.Rad2Deg);
                    (stand.turn, stand.rest, stand.still, stand.floats, stand.upon) = (1.146f, rest, true, true, true);
                }
                living = page.gameObject.AddComponent<LiveCards>();
                (living.address, living.changed) = (server.Address, Again);
                Action<Easel> draw = bay switch { Bay.Parts => DrawParts, Bay.Level => DrawLevel, _ => DrawFactory };
                front = Easel.On(page, "Front", b => { living.Begin(); draw(b); living.End(); }, true, 0, 0, 1600, 834);
                front.beat = 0.08f;
                front.wheel = (mouse, by) => { if (stock && mouse.x >= 1018 && mouse.x < 1570 && mouse.y >= 180 && mouse.y < 632) stock.wheel(mouse, by); };
                stock = null;
                if (bay == Bay.Parts)
                {
                    stock = Easel.On(page, "Stock", DrawStock, true, 1026, 182, 534, 447);
                    stock.beat = 0.08f;
                    Heard.Of(stock, false, false);  // but for the buttons 装备
                    stock.wheel = (_, by) => { row = Mathf.Clamp(row + by * 3, 0, Beyond); Again(); };
                }
                finder = null;
                if (bay != Bay.Factory)
                {
                    finder = WebUi.Type(page, "搜索车辆", 1345, 666, 100, 22, 14, 0xffffff, limit: 14);
                    finder.textComponent.rectTransform.anchoredPosition -= new Vector2(6, 0);
                    finder.placeholder = WebUi.Say(finder.transform, "搜索车辆", 0, 0, 100, 22, 14, 0x757575);
                    (finder.text, finder.stays) = (sought, true);
                    Heard.Of(finder, false, true);
                    finder.onValueChanged.AddListener(text => { (sought, leaf) = (text, 0); Again(); });
                }
                front.Now();
                if (stock) stock.Now();
                if (of.toast) of.toast.SetAsLastSibling();
            }

            /// <summary>The kart turns its back and opens; the parts make room for it. A kart that is loaded anew instead of closed keeps its back to the front.</summary>
            protected override void Open(bool on, bool turns = true)
            {
                opened = on;
                if (!stand) return;
                stand.Open(on);
                if (turns) stand.Rest(on ? Front - 90 : Front);
            }

            // ---- the head and the list at the foot

            /// <summary>One that is chosen is not heard when the mouse comes there.</summary>
            Easel.Zone Skin(Easel b, string name, string art, float x, float y, float width, float height, Action pressed, string words = null, float at = 0.5f, int px = 14, int color = 0xffffff, int over = Over, int down = 0xffffff, int on = 0xffffff,
                bool chosen = false, bool off = false, int offColor = 0xffffff, float fade = 0.45f, string end = "", string title = null, float line = 0)
            {
                int state = off ? 3 : chosen ? 3 : b.StateOf(name);
                b.Art($"{art}{state + 1}{end}", x, y, width, height, alpha: off ? fade : 1);
                if (words != null) b.Mid(words, x + width * at, y + height / 2 + line, px, off ? offColor : chosen ? on : state == 0 ? color : state == 1 ? over : down, alpha: off ? fade : 1);
                var zone = b.Press(name, x, y, width, height, pressed, off);
                zone.title = title;
                Heard.Of(zone, !chosen, true);
                return zone;
            }

            void DrawTabs(Easel b)
            {
                (string name, string art, Bay to, float x, string title)[] tabs = { ("部件", "1", Bay.Parts, 428, null), ("分解", "2", Bay.Scrap, 552, null), ("升级", "3", Bay.Level, 676, "车辆升级"), ("车辆改装", "5", Bay.Factory, 924, "车辆改装（本地测试）") };
                foreach (var (name, art, to, x, title) in tabs)
                    Skin(b, name, $"garage_btn_menuTab{art}_", x, 54, 124, 44, () => { Enter(to); if (to != Bay.Scrap) Easel.Last = front.Find(name); }, name, 79.5f / 124, 16, Dim, chosen: to == bay, title: title);
            }
            /// <summary>Those a browser frames when Escape is pressed after a click on them.</summary>
            static readonly string[] framed = { "部件", "升级", "车辆改装" };

            string Leaves(OwnedItem[] karts, int many)
            {
                int leaves = Mathf.Max(1, (karts.Length + many - 1) / many);
                leaf = Mathf.Clamp(leaf, 0, leaves - 1);
                return karts.Length == 0 && server.AnyHidden ? "暂无车辆" : $"{leaf + 1} / {leaves}";
            }

            void Turn(int by, int many) => leaf = Mathf.Clamp(leaf + by, 0, Mathf.Max(0, (Karts().Length - 1) / many));

            void DrawKarts(Easel b)
            {
                (string name, int kind)[] kinds = { ("全部", 0), ("竞速", 2), ("道具", 1) };
                for (int i = 0; i < 3; i++)
                {
                    var (name, kind) = kinds[i];
                    Skin(b, name, "garage_btn_listTab_", 20 + i * 104, 662, 104, 30, () => (filter, leaf) = (kind, 0), name, color: Dim, over: 0xffffff, down: 0x97acc5, on: 0x2a3750, chosen: filter == kind);
                }
                if (finder && finder.gameObject.activeSelf) b.Fill(1345, 666, 100, 22, 0x142231);
                Heard.Of(Skin(b, "清除搜索", "garage_btn_kartSearch_", 1446, 666, 22, 22, () => { finder.text = ""; leaf = 0; }), false, true);
                if (finder && finder.isFocused) b.Ring(1340, 661, 110, 32, 3, 0xa3edff);
                var karts = Karts();
                string leaves = Leaves(karts, 9);
                Skin(b, "上一页", "garage_btn_arrowLeft_", 1480, 663, 26, 26, () => Turn(-1, 9));
                Skin(b, "下一页", "garage_btn_arrowRight_", 1554, 663, 26, 26, () => Turn(1, 9));
                b.Mid(leaves, 1530, 676, 14, Soft);
                for (int i = 0; i < 9 && leaf * 9 + i < karts.Length; i++)
                {
                    var one = karts[leaf * 9 + i];
                    string name = NameOf(Named(one));
                    float x = 25 + i * 173;
                    const float y = 702;
                    bool on = one.itemId == kart.itemId;
                    b.Slice(on ? "garage_img_kartSelectBG2" : "garage_img_kartSelectBG", x, y, 166, 126, new Rect(b.StateOf(name) > 0 ? 0 : 166, 0, 166, 126));
                    if (!living.Lay(b, one, x, y, 166, 126, 3)) b.Thing(one.category, one.itemId, x, y, 166, 126, side: 135);
                    Mark(b, one, x, y, 166);
                    Left(b, one, x, y, 126, true);
                    var card = b.Press(name, x, y, 166, 126, () => Ride(one));
                    card.title = $"{GameLanguage.Translate(name)} (#{one.itemId})";
                    Heard.Of(card, false, true);
                }
                if (bay == Bay.Parts) DrawRemark(b, 641);
            }

            /// <summary>What was said last stays until something else is said.</summary>
            void DrawRemark(Easel b, float y) { if (remark != "") b.From(remark, 20, y, 13, 0x9faab7); }

            /// <summary>How far a kart was raised, in the corner of its card.</summary>
            void Mark(Easel b, OwnedItem one, float x, float y, float width)
            {
                int level = LevelOf(one);
                if (level == 0) return;
                if (Garage.Kart(one.itemId).Xun) b.Art("tuning_mark_s_" + level, x + width - 38, y + 8);
                else { b.Art("level", x + width - 36, y + 10); b.Say("+" + level, x + width - 36, y + 10, 26, 18, 12, 0xffffff, 0, 0x710000, 0.55f); }
            }

            // ---- the kart's own values at the left

            void DrawHead(Easel b, int level = 0)
            {
                b.Close = true;
                b.Say(Title, 19, 120.5f, 900, 40, 26, 0);
                b.Shaded(Title, 20, 140, 26, 0xffffff);
                if (level > 0) b.Art("tuning_mark_" + level, 28 + b.Wide(Title, 26), 127.5f, 26, 26);
            }

            void DrawValuesBelow(Easel b)
            {
                b.Art(about.Xun ? "garage_img_textPerformList_2@zz" : "garage_img_textPerformList@zz", 20, about.Xun ? 191 : 190);
                b.Art("garage_img_textCarType" + (item.kartType == 1 ? 1 : 2), 20, 155);
                if (tried == null || about.input == null) return;
                var (now, then, _) = Compared();
                for (int i = 0; i < 5; i++) if (now[i] != then[i]) b.Art(about.Xun ? $"garage_img_compareBG2_{i + 1}@zz" : $"garage_img_compareBG_{classicBars[i]}@zz", 20, (about.Xun ? 219 : 218) + i * 32);
            }

            static readonly int[] classicBars = { 2, 3, 1, 4, 5 };

            void DrawValues(Easel b)
            {
                if (about.input == null || Practice) return;
                var (now, then, without) = Compared();
                float[] xun = { 233, 265, 297, 329, 362 };
                for (int i = 0; i < 5; i++)
                {
                    if (!about.Xun)
                    {
                        b.Thin(now[i].ToString(), 296, 229 + i * 32, Soft, true);
                        if (now[i] != then[i]) b.Thin(then[i].ToString(), 361, 229 + i * 32, 0x10ebff, true);
                    }
                    else if (now[i] == then[i]) b.Shaded(now[i].ToString(), 134, xun[i], 16, Soft);
                    else
                    {
                        float after = 134 + b.Thin($"{now[i]} {Added(now[i] - without[i])}", 134, xun[i] - 4, 0xffffff) + 28;
                        b.Art("garage_img_compareBG2_arrow", after - 20, xun[i] - 7, 12, 14);
                        b.Shaded($"{then[i]} {Added(then[i] - without[i])}", after, xun[i], 16, then[i] > now[i] ? 0x83ff1f : 0xff5b32);
                    }
                }
            }

            void DrawPart(Easel b, GaragePart part, float x, float y, float width, float height, int film)
            {
                if (Garage.Film(part) is { } moving) b.Film(moving, film, x, y, width, height, film, film == 180 ? 103 : film);
                else b.Fit(Garage.Art(Garage.Icon(part)), x, y, width, height, 99);
            }

            /// <summary>What sits in the kart's slots; on the page 升级 they cannot be chosen.</summary>
            void DrawSlots(Easel b, bool live)
            {
                if (Practice) return;
                if (about.Xun)
                {
                    for (int at = 0; at < 7; at++)
                    {
                        int slot = at;
                        float x = 20 + at * 56, seen = live ? 1 : 0.45f;
                        const float y = 412;
                        string title = SpotName(at);
                        if (at < Coating)
                        {
                            var part = Garage.In(about, build, at);
                            b.Art($"uniqueLevel_{part?.Quality ?? 0}_50x50", x, y, alpha: seen);
                            if (part != null)
                            {
                                b.Alpha = seen;
                                DrawPart(b, part, x, y, 50, 50, 50);
                                if (Garage.Best(part) && Book.films.TryGetValue("best", out var glow)) b.Film(glow, 78, x - 14, y - 12, 78, 76, 78, 76);
                                string level = "Lv." + Garage.NameOf(part).Split(' ').Last();
                                b.Mid(level, x + 25, 453, 14, 0xffffff, 0, 0.75f);
                                b.Alpha = 1;
                                title += " · " + level;
                            }
                            if (Locked(at)) { b.Art("garage_img_partsBG1_lock2", x + 1, y + 1, 48, 48, alpha: seen); title += " · 锁定"; }
                        }
                        else
                        {
                            int worn = Worn(at);
                            b.Art("uniqueLevel_0_50x50", x, y, alpha: seen);
                            if (worn > 0) b.Art("uniqueLevel_5_50x50", x, y, alpha: seen);
                            var one = WornLook(at);
                            if (one?.icon != null) b.Fit(Garage.Art(LookIcon(one)), x, y, 50, 50, 99, seen);
                            else if (at == Lamp) b.Fit(Garage.Art(DefaultLamp), x, y, 50, 50, 99, seen);
                            if (one != null) title += " · " + one.title;
                        }
                        var place = b.Press(live ? "已装 " + SpotName(at) : "槽 " + SpotName(at), x + 4, y + 4, 50, 50, () => Choose(slot), !live);
                        place.title = title;
                        Heard.Of(place, at != spot, true);
                    }
                    return;
                }
                (int slot, float x, float y)[] places = { (0, 20, 429), (1, 248, 428), (2, 20, 483), (3, 248, 482), (Coating, 20, 537), (Lamp, 248, 537) };
                foreach (var (at, x, y) in places)
                {
                    if (at >= Coating && about.Family != "v1") break;
                    string name;
                    int color = 0xaaaaaa;
                    if (at < Coating)
                    {
                        var part = Garage.In(about, build, at);
                        name = part != null ? Garage.NameOf(part) : about.Family == "legacy" ? "未装备" : "原装";
                        b.Art("uniqueLevel_" + (part?.Quality ?? 0), x, y, 44, 44);
                        if (part != null) DrawPart(b, part, x + 5, y + 5, 34, 34, 50);
                        if (Locked(at)) b.Art("garage_img_partsBG1_lock", x, y, 44, 44);
                    }
                    else
                    {
                        var one = WornLook(at);
                        name = one?.title ?? (at == Lamp ? "基础车灯" : "未装备");
                        color = 0x969696;
                        b.Art(at == Lamp && one == null ? "uniqueLevel_4" : "uniqueLevel_0", x, y);
                        if (one != null) b.Art("uniqueLevel_5", x, y);
                        if (one?.icon != null) b.Fit(Garage.Art(LookIcon(one)), x + 5, y + 5, 34, 34, 99);
                        else if (at == Lamp) b.Fit(Garage.Art(DefaultLamp), x + 5, y + 5, 34, 34, 99);
                    }
                    int over = b.StateOf("已装 " + SpotName(at));
                    b.From(SpotName(at), x + 49, y + (at < Coating ? 14 : 12.5f), 14, 0xc8c8c8);
                    b.From(name, x + 49, y + (at < Coating ? 36 : 31.5f), 16, color);
                    var place = b.Press("已装 " + SpotName(at), x + 4, y + 4, 44, 44, () => Choose(at));
                    place.title = $"{GameLanguage.Translate(SpotName(at))} · {GameLanguage.Translate(name)}{(at < Coating && Locked(at) ? " · 锁定" : "")}";
                    Heard.Of(place, at != spot, true);
                }
                if (about.Family == "v1")
                {
                    Heard.Of(Skin(b, "车灯预览", "garage_btn_partsPreview_", 362, 541, 66, 18, () => { if (escaped && escaped == Easel.Last) Easel.Mark(escaped); LampPreview(); },
                        opened ? "取消" : "预览", color: 0xe1e6ef, over: 0xffffff, down: 0x999999, end: "@zz"), !opened, true);
                }
            }

            void DrawFunctions(Easel b)
            {
                if (!about.Xun || Practice) return;
                for (int i = 0; i < about.functions.Length; i++)
                {
                    float x = 31 + i * 51;
                    string key = about.functions[i], name = Garage.Word(key), sign = FunctionSign(key);
                    b.Art("garage_kartFuncSlotBg", x, 501);
                    b.Art(b.StateOf(name) > 0 ? sign + "_b" : sign, x + 2, 503, 40, 40);
                    var place = b.Press(name, x, 501, 44, 44, null);
                    place.title = $"{GameLanguage.Translate(name)}\n{GameLanguage.Translate(Garage.Word(key + "Desc"))}";
                    Heard.Of(place, false, false);
                }
            }

            // ---- parts

            void DrawPartsBelow(Easel b)
            {
                b.Fill(0, 0, 1600, 900, 0x151e28);
                b.Art("ground", 0, 0);
                b.Art(about.Xun ? "garage_img_baseBG_2_1600" : "garage_img_baseBG_1600", 0, 0);
                DrawValuesBelow(b);
            }

            int Rows => ((spot < Coating ? Stock().Length : Looks(spot).Length) + 2) / 3;
            int Beyond => Mathf.Max(0, Rows - 3);

            protected override void Choose(int at)
            {
                row = 0;
                base.Choose(at);
            }

            void DrawParts(Easel b)
            {
                DrawTabs(b);
                DrawHead(b);
                DrawValues(b);
                DrawSlots(b, true);
                DrawFunctions(b);
                if (!opened)
                {
                    b.Press("Shade", 1018, 180, 552, 452, null);  // the wheel is heard between the cards, too
                    b.Art("garage_img_baseBG_list", 1007, 98);
                    if (!Practice) b.Mid(FamilyName, 1293, 133, 16, Soft);
                    var spots = Spots;
                    for (int i = 0; i < spots.Length && !Practice; i++)
                    {
                        int at = spots[i];
                        var (x, width, art) = spots.Length < 7 ? (1022 + i * 91, 89, "garage_btn_partsTab2_") : (1022 + i * 74, i == 6 ? 102 : 72, i == 6 ? "garage_btn_partsTab4_" : "garage_btn_partsTab3_");
                        Skin(b, SpotName(at), art, x, 149, width, 28, () => Choose(at), SpotName(at), color: 0x7d7d7d, over: 0x387093, chosen: at == spot, title: at >= Coating ? SpotName(at) : null);
                    }
                    if (Beyond > 0) Heard.Of(b.Bar("Bar", 1558, 188, 12, 440, 436 / (436 + 149f * Beyond), row / Beyond, to => { row = Mathf.Round(to * Beyond * 149) / 149; Again(); }, 8), false, false);
                }
                if (about.Xun && !Practice)
                {
                    int state = b.StateOf("变形预览");
                    b.Art($"garage_check_0{(opened ? 5 : state + 1)}", 814, 546, 26, 26);
                    b.From("变形预览", 844, 556, 16, 0xffffff, 0x243041, 0.75f);
                    Heard.Of(b.Press("变形预览", 814, 546, 26, 26, () => Open(!opened)), !opened, true);
                }
                bool bare = Bare;
                b.Art("buttonRed_" + (bare ? 4 : b.StateOf("拆除") + 1), 70, 590, 100, 32, alpha: bare ? 0.45f : 1);
                b.Mid("拆除", 120, 607, 14, 0x65000b, alpha: bare ? 0.45f : 1);
                b.Mid("拆除", 120, 606, 14, bare && !b.Near("拆除") ? 0x8190a5 : 0xffffff, alpha: bare ? 0.45f : 1);
                b.Press("拆除", 70, 590, 100, 32, AskOff, bare);
                Skin(b, "恢复原装", "garage_btn_equip_", 185, 590, 100, 32, AskReset, "恢复原装", off: Practice, offColor: 0x8190a5);
                if (tried != null || look != null) Skin(b, "取消预览", "garage_btn_equip_", 300, 590, 110, 32, Drop, "取消预览");
                if (about.Xun && spot < Coating && !Practice)
                {
                    var next = Better;
                    Skin(b, "部件强化", "garage_btn_reinforce_0", 523, 583, 194, 64, () => Fit(next), off: next == null || Locked(spot), end: "@zz");
                    Skin(b, "部件初始化", "garage_btn_reset_0", 733, 583, 194, 64, () => AskPart(null), off: build.parts[spot] == null || Locked(spot), end: "@zz");
                }
                DrawKarts(b);
            }

            void DrawStock(Easel b)
            {
                if (opened) return;
                if (Practice) { b.Mid(NoChange, 1285, 405.8f, 16, 0xffffff, 0, 0.75f); return; }
                if (about.Family == null) { b.Shaded("该代暂无可用的四槽部件目录。", 1293, 226, 16, 0xffffff, 0); return; }
                row = Mathf.Clamp(row, 0, Beyond);
                if (spot < Coating) DrawPartCards(b); else DrawLookCards(b);
            }

            /// <summary>Whether a card of the list, or its button, was used last.</summary>
            bool Kept(string name, string equip) => Easel.Last is { } last && last && last.board == stock && !of.dialog && (last.name == name || last.name == equip);

            (float x, float y) Place(int i) => (1026 + i % 3 * 177, 182 + (i / 3 - row) * 149);

            void DrawPartCards(Easel b)
            {
                var parts = Stock();
                var worn = Garage.In(about, build, spot);
                bool locked = Locked(spot);
                GaragePart over = null;
                for (int i = (int)row * 3; i < Mathf.Min(parts.Length, (int)row * 3 + 12); i++)
                {
                    var part = parts[i];
                    string name = Garage.NameOf(part), equip = "装备 " + name;
                    var (x, y) = Place(i);
                    bool faced = b.Near(name), near = faced || b.Near(equip) || b.Near("已" + equip) || Kept(name, equip), on = part.Same(worn);
                    b.Art(part.Quality is >= 1 and <= 4 ? $"unique{part.Quality}_x" : "unique4_x", x, y, 180, 152, new Rect(near || on ? 0 : 180, 0, 180, 152));
                    if (part.family == "xun") DrawPart(b, part, x, y + 40, 180, 103, 180);
                    else DrawPart(b, part, x + 48, y + 48, 84, 84, 180);
                    b.Mid(name, x + 90, y + 22, 14, 0x111111);
                    b.Press(name, x, y, 180, 152, () => ended = null, locked).title = part.legacyEffect;
                    if (faced && !locked) over = part;  // its button is no longer the part
                    if ((near || on) && !locked) EquipButton(b, equip, on, x + 50, y + 110, 32, () => AskPart(part));
                }
                if (over != null && over.Same(ended)) over = null; else ended = null;
                if (over != tried && (over == null || !over.Same(tried))) { tried = over; below.Again(); front.Again(); }
            }

            void EquipButton(Easel b, string name, bool on, float x, float y, float height, Action pressed) =>
                Skin(b, on ? "已" + name : name, "garage_btn_equip_", x, y, 80, height, pressed, on ? "已装备" : "装备", off: on);

            void DrawLookCards(Easel b)
            {
                var looks = Looks(spot);
                bool locked = Locked(spot);
                for (int i = (int)row * 3; i < Mathf.Min(looks.Length, (int)row * 3 + 12); i++)
                {
                    var one = looks[i];
                    string equip = "装备 " + one.title;
                    var (x, y) = Place(i);
                    bool on = Worn(spot) == one.id, near = b.Near(one.title) || b.Near(equip) || b.Near("已" + equip);
                    float seen = locked ? 0.45f : 1;
                    b.Art("mqParts12Card~3aunique5_x", x, y, 180, 152, new Rect(near || on ? 0 : 180, 0, 180, 152));
                    if (one.icon != null) b.Fit(Garage.Art(LookIcon(one)), x + 48, about.Xun ? y + 49.5f : y + 48, 84, 84, 1, seen);
                    else if (one.previewModel != null && Book.films.TryGetValue(one.previewModel, out var film) && film.error == null) { b.Alpha = seen; b.Film(film, 136, x + 22, y + 40, 136, 100, 136, 100); b.Alpha = 1; }
                    else b.Mid("点击预览", x + 90, y + 73, 13, 0x23384b, alpha: seen);
                    b.Mid(one.title, x + 90, y + 21.5f, 14, 0x111111, alpha: seen);
                    b.Press(one.title, x, y, 180, 152, () => TryLook(one), locked).title = locked && spot == Coating ? "车型禁止安装车膜" : one.title;
                    if ((near || on || Kept(one.title, equip)) && !locked) EquipButton(b, equip, on, x + 50, y + 114, 28, () => AskLook(spot, one));
                }
            }

            /// <summary>A small window that asks; without `no` it only tells.</summary>
            protected override void Ask(string title, string words, string yes, string no, Action then)
            {
                void Close() { Shut(); Hold(true); }
                void Yes() { Close(); then?.Invoke(); }
                Hold(false);
                var window = Cover();
                Heard.Of(window, true, true);
                of.loose = true;
                Box(window, title, words, 10, 23, no != null ? "warning" : null, 0.4f, 834, yes, no, Yes, Close);
            }

            /// <summary>The window with which the web client asks on all pages, also over another window.</summary>
            RectTransform Question(string title, string words, Action yes, Action no, RectTransform above, float shade)
            {
                var window = above ? WebUi.Box("Ask", above, 0, 0, 1600, 900) : Cover();
                Heard.Of(window, false, false);
                void Close() { if (above) UnityEngine.Object.Destroy(window.gameObject); else of.Shut(); }
                Box(window, title, words, 12, 27, "information", shade, 900, "确定", "取消", () => { Close(); yes?.Invoke(); }, () => { Close(); no?.Invoke(); });
                return window;
            }

            /// <summary>A window that grows by twice `grow` with each line of its words, which are `step` apart.</summary>
            internal static void Box(RectTransform window, string title, string words, float grow, float step, string sign, float shade, float high, string yes, string no, Action accept, Action refuse)
            {
                bool own = grow == 10, lit = grow == 12, down = false;
                // The button that has the focus; the garage's own window has its keys only while one of them has it.
                int chosen = 0;
                window.gameObject.AddComponent<HomeKeys>().Set(() => { if (chosen >= 0 || !own) (no == null ? accept : refuse)(); },
                    () => { if (chosen >= 0 || !own && !Keyboard.current.spaceKey.wasPressedThisFrame) (chosen == 1 ? refuse : accept)(); });
                var mouse = Mouse.current?.position.ReadValue();
                Easel board = null;
                window.gameObject.AddComponent<NextKey>().next = () =>
                {
                    chosen = chosen == 0 && no != null ? 1 : 0;
                    (lit, mouse) = (!own, Mouse.current?.position.ReadValue());
                    board.Again();
                };
                board = Easel.On(window, "Ask", b =>
                {
                    lit &= mouse == Mouse.current?.position.ReadValue();  // the button with the focus is lit until the mouse moves
                    bool held = Mouse.current?.leftButton.isPressed == true;
                    if (held && !down) chosen = b.Near(yes) ? 0 : no != null && b.Near(no) ? 1 : -1;
                    down = held;
                    b.beat = lit || own ? 0.05f : 0;
                    var lines = b.Lines(words, 16, 408);
                    float more = (lines.Count - 1) * grow, top = 346 - more, foot = 498 + more, up = grow > 0 ? 1 : 0;
                    b.Press("Shade", 0, 0, 1600, high, null);
                    if (shade > 0) b.Fill(0, 0, 1600, high, 0, shade);
                    b.Frame("CaptionDialog", 0, 568, top - 6, 464, foot + 67 - top);
                    b.Mid(title, 800, top + 17 - up, 20, 0xffffff);
                    if (sign != null) b.Art(sign, 778, top + 47);
                    float first = own ? 455 - more : 453.2f - step * (lines.Count - 1) / 2;
                    for (int i = 0; i < lines.Count; i++) b.Mid(lines[i], 800, first + i * step, 16, Navy);
                    b.Fill(596, foot - 16, 408, 1, 0xb5bccb);
                    void Choice(string name, float x, int at, Action pressed)
                    {
                        bool on = own && no != null ? chosen == at : at == 0;
                        AskButton(b, name, x, foot, on ? "DefaultFocusedButton" : "TextButton", on ? new[] { 0xffffff, 0xffffff, own ? 0xffffff : 0x183768 } : new[] { 0x404b5f, 0x6a7893, 0x232934 }, pressed, lit && chosen == at, up);
                    }
                    Choice(yes, no == null ? 734 : 663, 0, accept);
                    if (no != null) Choice(no, 805, 1, refuse);
                }).Now();
            }

            /// <summary>Tab in a window that asks.</summary>
            sealed class NextKey : MonoBehaviour
            {
                public Action next;
                void Update() { if (Keyboard.current?.tabKey.wasPressedThisFrame == true) next(); }
            }

            static void AskButton(Easel b, string name, float x, float y, string frame, int[] colors, Action pressed, bool lit, float up)
            {
                int state = b.StateOf(name, false);
                if (lit && state == 0) state = 1;
                b.Frame(frame, state, x, y, 132, 42);
                b.Mid(name, x + 66, y + 21 - up, 16, colors[state]);
                b.Press(name, x, y, 132, 42, pressed);
            }

            Easel.Zone opener;
            RectTransform Cover() { opener = Easel.Last; return of.Over(); }
            void Shut() { of.Shut(); Easel.Back(opener); }

            /// <summary>The field for the search is gone while a window is open.</summary>
            void Hold(bool free) { if (finder) finder.gameObject.SetActive(free); }
        }
    }
}
