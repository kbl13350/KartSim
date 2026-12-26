using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>车库 on the phone: what the computer's garage does (GarageBench.cs), with the kart in the view at the left and what is chosen at the right.</summary>
    partial class OnlinePages
    {
        static readonly (string id, string name)[] garageParts =
            { (Server.KartSlot.ToString(), "卡丁车"), ("1", "角色"), ("2", "喷漆"), ("70", "染色剂"), ("parts", "部件"), ("disassemble", "分解"), ("level", "升级"), ("factory", "车辆改装") };
        string garagePart = garageParts[0].id;
        PhoneBench bench;

        /// <summary>`at`: parts, level, disassemble (karts) or disassembleParts, as the tasks and wishes have it (SeasonBook.Way).</summary>
        void OpenGarage(string at) { garagePart = at; OpenGarage(); }

        void GarageFrame(Menus.Behind behind)
        {
            dialog = null;
            page = menus.Begin("车库", WindowFirst(() => { if (bench is { Fixed: true }) return; home(); Garage.Close(); }), behind);
            if (toast) toast.SetAsLastSibling();
            menus.Sidebar(garageParts, garagePart == "disassembleParts" ? "disassemble" : garagePart, id => { if (bench is { Fixed: true }) return; garagePart = id; ShowGarage(); });
            Canvas.ForceUpdateCanvases();
        }

        static readonly Color[] qualityColors = { new(0.42f, 0.55f, 0.72f), new(0.93f, 0.36f, 0.22f), new(0.92f, 0.65f, 0.08f), new(0.78f, 0.36f, 0.88f), new(0.5f, 0.56f, 0.67f) };
        static readonly Color GlassTop = new(0.06f, 0.1f, 0.26f, 0.72f), GlassBelow = new(0.08f, 0.16f, 0.38f, 0.72f), Up = new(0.51f, 1, 0.12f), Down = new(1, 0.45f, 0.28f);

        /// <summary>A picture as large as its place allows, but not more than `most` times its size.</summary>
        static RawImage Pictured(Transform on, Vector2 corner, Vector2 at, Vector2 size, Texture2D picture, float most = 99, float alpha = 1)
        {
            if (!picture) return null;
            var image = At(picture.name, on, corner, at, new Vector2(picture.width, picture.height) * Mathf.Min(size.x / picture.width, size.y / picture.height, most)).gameObject.AddComponent<RawImage>();
            (image.texture, image.raycastTarget, image.color) = (picture, false, new Color(1, 1, 1, alpha));
            return image;
        }

        /// <summary>One of the garage's films, whose pictures stand in rows of eight.</summary>
        sealed class FilmShow : MonoBehaviour
        {
            GarageFilm film;
            Vector2 cell;
            RawImage image;

            public static void Of(Transform on, Vector2 corner, Vector2 at, Vector2 size, GarageFilm film, int wide, int high, float alpha = 1)
            {
                var sheet = Garage.Art($"{film.name}-{wide}");
                if (!sheet) return;
                var show = At(film.name, on, corner, at, new Vector2(wide, high) * Mathf.Min(size.x / wide, size.y / high)).gameObject.AddComponent<FilmShow>();
                show.image = show.gameObject.AddComponent<RawImage>();
                (show.image.texture, show.image.raycastTarget, show.image.color) = (sheet, false, new Color(1, 1, 1, alpha));
                (show.film, show.cell) = (film, new Vector2((float)wide / sheet.width, (float)high / sheet.height));
                show.Update();
            }

            void Update()
            {
                int at = (int)(Time.unscaledTime * 1000 % film.ms / film.ms * film.frames) % film.frames;
                image.uvRect = new Rect(at % 8 * cell.x, 1 - (at / 8 + 1) * cell.y, cell.x, cell.y);
            }
        }

        static void PartPicture(Transform on, Vector2 corner, Vector2 at, Vector2 size, GaragePart part, float alpha = 1)
        {
            if (Garage.Film(part) is { } film) FilmShow.Of(on, corner, at, size, film, 180, 103, alpha);
            else Pictured(on, corner, at, size, Garage.Art(Garage.Icon(part)), alpha: alpha);
        }

        sealed partial class PhoneBench : Bench
        {
            const float Foot = 84, Gap = 10;

            readonly OnlinePages of;
            RectTransform body;
            KartBooth booth;
            /// <summary>Where the right half begins, how wide it is and how high from the bar down.</summary>
            float left, wide, high;
            /// <summary>What the karts and pages need is there.</summary>
            bool ready;

            public PhoneBench(OnlinePages of) : base(of) => this.of = of;

            /// <summary>It lasts as long as its page: who comes back, or logs in as somebody else, begins anew.</summary>
            public bool Here => body;

            /// <summary>The page must not be left now: the server is asked to take something to pieces.</summary>
            public bool Fixed => bay == Bay.Scrap && yard is { Busy: true };

            public void Show(string part)
            {
                bool scrap = part.StartsWith("disassemble"), first = !ready;
                (bay, remark, choosing) = (scrap ? Bay.Scrap : part switch { "level" => Bay.Level, "factory" => Bay.Factory, _ => Bay.Parts }, "", false);
                yard = null;
                Frame();
                if (!first && !scrap) { Arrive(); return; }
                var told = Label("正在读取车库…", body, TopLeft, new Vector2(left, -84 - high / 2 + 30), new Vector2(wide, 60), 30, TextAnchor.MiddleCenter, Soft);
                var here = of.page;
                After(() => of.Run(async () =>
                {
                    await of.Kept();
                    await Garage.Open();
                    if (!ready) { await server.LoadHidden(); Take(Driven); }
                    ready = true;
                    Yard next = scrap ? new(this, part == "disassembleParts") : null;
                    try { if (next != null) await next.Load(); }
                    catch (ServerException refused) when (!refused.EndsLogin)
                    {
                        if (!told) return;
                        told.text = refused.Message;
                        Button(body, "重试", TopLeft, new Vector2(left + wide / 2 - 130, -84 - high / 2 - 40), new Vector2(260, Foot), Look.Main, 32, () => { if (!of.Busy) Show(part); });
                        return;
                    }
                    if (of.page != here) return;
                    yard = next;
                    Arrive();
                }));
            }

            void Arrive()
            {
                (tried, look, opened, empty) = (null, null, false, false);
                Draw();
                if (bay == Bay.Level) After(() => { TakeUpgradable(); if (empty) Draw(); });
            }

            /// <summary>What needs the server waits for what it is asked now, unless the page goes.</summary>
            async void After(Action work)
            {
                var here = of.page;
                while (of.Busy) await Awaitable.NextFrameAsync();
                if (of.page == here && here) work();
            }

            void Frame()
            {
                of.GarageFrame(bay == Bay.Scrap ? Menus.Behind.Page : Menus.Behind.Lobby);
                var page = of.page;
                float width = page.rect.width;
                (left, high) = (bay == Bay.Scrap ? Inner : Mathf.Max(Inner + 380, width * 0.5f), page.rect.height - 84);
                wide = width - 18 - left;
                body = null;
                if (bay != Bay.Scrap)
                {
                    var place = At("Booth", page, TopLeft, new Vector2(Menus.SideWidth, -84), new Vector2(left - 16 - Menus.SideWidth, high));
                    Shape(place, Color.clear, Color.clear).raycastTarget = true;
                    booth = place.gameObject.AddComponent<KartBooth>();
                    var mine = booth;
                    booth.gone = () => { if (booth == mine || !booth) Dropped(); };
                    of.menus.Booth = booth;
                    float down = 156 + 0.19f * (left - 620);  // nearer where there is more room
                    of.menus.KartSpot = new Vector2(640 + (Menus.SideWidth + (left - 16 - Menus.SideWidth) / 2 - width / 2) / (1.25f * of.menus.LobbyScale), 360 + down / (1.25f * of.menus.LobbyScale));
                    var panel = Stretch("Panel", page);
                    (panel.offsetMin, panel.offsetMax) = (new Vector2(left - 16, -200), new Vector2(400, -84));
                    Shape(panel, new Color(0.08f, 0.14f, 0.34f, 0.72f), new Color(0.1f, 0.24f, 0.5f, 0.8f)).raycastTarget = true;
                }
                body = Stretch("Body", page);
            }

            /// <summary>What was only tried on comes off with the page.</summary>
            void Dropped()
            {
                if (of.trial == null) return;
                of.trial = null;
                if (of.menus.Safe) of.Redress();
            }

            protected override bool Shown => body;
            protected override void Again() { if (body) Draw(); }
            protected override void Undone() { remark = ""; if (result) of.Close(); Again(); }
            protected override void Open(bool on, bool turns = true) { opened = on; if (booth) booth.Open(on); }
            protected override void Ask(string title, string words, string yes, string no, Action then) => of.Ask(title, Parted(words), yes, then, no);

            /// <summary>All but the kart and its place anew; the cards stay where they were scrolled to.</summary>
            void Draw()
            {
                of.Again(() =>
                {
                    var down = PressSound.Down(body);
                    of.grid = null;
                    UnityEngine.Object.Destroy(body.gameObject);
                    body = Stretch("Body", of.page);
                    if (of.dialog) of.dialog.SetAsLastSibling();
                    if (of.toast) of.toast.SetAsLastSibling();
                    switch (bay)
                    {
                        case Bay.Parts: DrawParts(); break;
                        case Bay.Level: DrawLevel(); break;
                        case Bay.Scrap: yard.Draw(); break;
                        default: DrawFactory(); break;
                    }
                    PressSound.Carry(down, body);
                });
            }

            // ---- small parts

            /// <summary>The buttons at the foot of a half, side by side: name, look and what it does.</summary>
            void Row(float x, float width, float up, params (string name, Look look, Action pressed)[] buttons)
            {
                float each = (width - (buttons.Length - 1) * Gap) / buttons.Length;
                int size = Mathf.Min(32, (int)((each - 16) / buttons.Max(one => one.name.Length)));
                for (int i = 0; i < buttons.Length; i++)
                {
                    var (name, look, pressed) = buttons[i];
                    Button(body, name, BottomLeft, new Vector2(x + i * (each + Gap), up), new Vector2(each, Foot), look, size, pressed);
                }
            }

            /// <summary>What is off does nothing and is not heard.</summary>
            static RectTransform Button(Transform on, string name, Vector2 corner, Vector2 at, Vector2 size, Look look, int px, Action pressed)
            {
                var button = Push(on, name, corner, at, size, look, px, () => { if (look != Look.Off) pressed(); });
                if (look == Look.Off) Heard.Of(button, false, false);
                return button;
            }

            static Look On(bool can, Look look = Look.Second) => can ? look : Look.Off;

            /// <summary>The words of the middle where there is nothing to choose.</summary>
            void Nothing(string words) => Label(words, body, TopLeft, new Vector2(left, -84 - high / 2 + 60), new Vector2(wide, 120), 30, TextAnchor.MiddleCenter, Color.white).horizontalOverflow = HorizontalWrapMode.Wrap;

            void Grid(int count, float top, float foot, float height, float least, Action<RectTransform, int> fill, string none = "暂无车辆") => of.Grid(count, none, top, height, fill, left, least, body, foot, true);

            // ---- the kart at the left

            float Aside => left - 16 - Inner - 12;

            /// <summary>Its name, what it is and its values; returns how far down that goes.</summary>
            float DrawKart(bool values)
            {
                float width = Aside;
                int level = Practice ? 0 : build.Level;
                var name = Label(Title, body, TopLeft, new Vector2(Inner, -96), new Vector2(width - (level > 0 ? 60 : 0), 54), 40, TextAnchor.MiddleLeft, Color.white, true).Fitted().Outlined(Ground, 2.5f);
                if (level > 0)
                {
                    float at = Inner + Mathf.Min(name.preferredWidth, width - 60) + 12;
                    if (about.Xun) Pictured(body, TopLeft, new Vector2(at, -100), new Vector2(46, 46), Garage.Art("tuning_mark_" + level));
                    else Label("+" + level, body, TopLeft, new Vector2(at, -96), new Vector2(60, 54), 34, TextAnchor.MiddleLeft, Gold, true).Outlined(Ground, 2);
                }
                float y = -152;
                Label((item.kartType == 1 ? "道具" : "竞速") + (Practice ? "" : "　" + FamilyName), body, TopLeft, new Vector2(Inner, y), new Vector2(width, 34), 24, TextAnchor.MiddleLeft, Color.white).Outlined(Ground, 1.5f);
                y -= 40;
                if (!values || Practice || about.input == null) return y;
                var (now, then, without) = Compared();
                const float line = 36;
                float broad = Mathf.Min(width, 400);
                var panel = At("Values", body, TopLeft, new Vector2(Inner, y), new Vector2(broad, 5 * line + 16));
                Round(panel, GlassTop, GlassBelow, 8);
                for (int i = 0; i < 5; i++)
                {
                    bool other = now[i] != then[i];
                    if (other) Round(At("Lit", panel, TopLeft, new Vector2(4, -8 - i * line), new Vector2(broad - 8, line)), new Color(0.2f, 0.45f, 0.85f, 0.6f), new Color(0.2f, 0.45f, 0.85f, 0.6f), 4);
                    Label(valueNames[i], panel, TopLeft, new Vector2(16, -8 - i * line), new Vector2(110, line), 24, TextAnchor.MiddleLeft, Soft);
                    string Told(int value, int bare) => other && about.Xun ? $"{value} {Added(value - bare)}" : value.ToString();
                    float half = (broad - 128 - 24) / 2;
                    Label(Told(now[i], without[i]), panel, TopLeft, new Vector2(126, -8 - i * line), new Vector2(half, line), 25, TextAnchor.MiddleLeft, Color.white).Fitted();
                    if (!other) continue;
                    var color = then[i] > now[i] ? Up : Down;
                    Label("→", panel, TopLeft, new Vector2(126 + half - 4, -8 - i * line), new Vector2(24, line), 22, TextAnchor.MiddleCenter, color);
                    Label(Told(then[i], without[i]), panel, TopLeft, new Vector2(126 + half + 22, -8 - i * line), new Vector2(half, line), 25, TextAnchor.MiddleLeft, color).Fitted();
                }
                y -= 5 * line + 16 + 8;
                if (tried?.legacyEffect != null)
                {
                    string[] lines = tried.legacyEffect.Split('|');
                    var told = At("Effect", body, TopLeft, new Vector2(Inner, y), new Vector2(broad, lines.Length * 32 + 12));
                    Round(told, GlassTop, GlassBelow, 8);
                    for (int i = 0; i < lines.Length; i++) Label(lines[i], told, TopLeft, new Vector2(16, -6 - i * 32), new Vector2(broad - 32, 32), 23, TextAnchor.MiddleLeft, Up).Fitted();
                    return y - told.sizeDelta.y - 8;
                }
                if (!about.Xun || about.functions.Length == 0) return y;
                float step = Mathf.Min(54, (broad - 12) / about.functions.Length);
                var strip = At("车辆功能", body, TopLeft, new Vector2(Inner, y), new Vector2(about.functions.Length * step + 12, 80));
                Clickable(Round(strip, GlassTop, GlassBelow, 8), ShowFunctions);
                for (int i = 0; i < about.functions.Length; i++) Pictured(strip, new Vector2(0, 0.5f), new Vector2(6 + i * step + (step - 44) / 2, 0), new Vector2(44, 44), Garage.Art(FunctionSign(about.functions[i]) + "_b"));
                return y - 88;
            }

            void ShowFunctions()
            {
                float line = Mathf.Min(110, 700f / about.functions.Length);
                var card = of.Window("车辆功能", of.Over(shade, shade), new Vector2(Mathf.Min(1100, of.page.rect.width - 60), 90 + about.functions.Length * line + 10));
                for (int i = 0; i < about.functions.Length; i++)
                {
                    string key = about.functions[i];
                    float y = -84 - i * line;
                    var sign = At("Sign", card, TopLeft, new Vector2(30, y - (line - 64) / 2), new Vector2(64, 64));
                    Round(sign, new Color(0.2f, 0.3f, 0.6f), Navy, 10);
                    Pictured(sign, Center, Vector2.zero, new Vector2(52, 52), Garage.Art(FunctionSign(key) + "_b"));
                    Label(Garage.Word(key), card, TopLeft, new Vector2(112, y), new Vector2(card.sizeDelta.x - 140, 38), 27, TextAnchor.MiddleLeft, Ink).Fitted();
                    Label(Lines(Garage.Word(key + "Desc")), card, TopLeft, new Vector2(112, y - 38), new Vector2(card.sizeDelta.x - 140, line - 42), 21, TextAnchor.UpperLeft, Dim).Fitted();
                }
            }

            /// <summary>Its sentences each in a line of its own.</summary>
            static string Parted(string text) => System.Text.RegularExpressions.Regex.Replace(text, "([？；])(?=[^\n])", "$1\n");

            /// <summary>Without places where the line may break before it is full.</summary>
            static string Whole(string text) => text.Replace(' ', '\u00a0');

            /// <summary>What was said last, over the buttons at the left.</summary>
            void DrawRemark(float up)
            {
                if (remark == "") return;
                float width = Aside;
                string words = Whole(remark.TrimEnd('。'));  // which would often stand in a line of its own
                // Rather a little smaller than a second line for a few letters.
                float full = words.Length * 22f / (width - 28);
                int lines = full < 1.2f ? 1 : Mathf.CeilToInt(full + 0.05f);
                var place = At("Remark", body, BottomLeft, new Vector2(Inner, up), new Vector2(width, 16 + lines * 28));
                Round(place, GlassTop, GlassBelow, 8);
                var text = Label(words, place, Center, Vector2.zero, place.sizeDelta - new Vector2(24, 8), 22, TextAnchor.MiddleLeft, Color.white);
                if (lines == 1) text.Fitted(); else text.horizontalOverflow = HorizontalWrapMode.Wrap;
            }

            /// <summary>The buttons below the kart, on all pages the same first one.</summary>
            void DrawBelow(params (string name, Look look, Action pressed)[] more)
            {
                Row(Inner, Aside, 18, new (string, Look, Action)[] { ("更换车辆", Look.Second, ChooseKart) }.Concat(more).ToArray());
                DrawRemark(18 + Foot + Gap);
            }

            /// <summary>Another kart, out of those that the page is for.</summary>
            void ChooseKart()
            {
                var stage = of.Over(shade, shade);
                var card = of.Window("更换车辆", stage, new Vector2(of.page.rect.width - 60, of.page.rect.height - 70));
                var field = Stretch("Field", card);
                (field.offsetMin, field.offsetMax) = (new Vector2(18, 12), new Vector2(-6, -84));
                RectTransform kinds = null, list = null;
                if (bay != Bay.Factory)
                {
                    kinds = At("Kinds", field, TopLeft, Vector2.zero, Vector2.zero);
                    var find = Field(field, TopRight, new Vector2(-14, -4), new Vector2(300, 80), "搜索车辆", limit: 14);
                    find.text = sought;
                    find.onValueChanged.AddListener(text => { sought = text; Fill(); });
                }
                // Only the list, so that the field keeps what is being typed.
                void Fill()
                {
                    float x = 6;
                    if (kinds)
                    {
                        foreach (Transform old in kinds) UnityEngine.Object.Destroy(old.gameObject);
                        foreach (var (name, kind) in new[] { ("全部", 0), ("竞速", 2), ("道具", 1) }) x = Pick(kinds, name, x, filter == kind, () => { filter = kind; Fill(); });
                    }
                    if (list) UnityEngine.Object.Destroy(list.gameObject);
                    list = Stretch("List", field);
                    var karts = Karts();
                    if (karts.Length == 0) Label("暂无车辆", list, Center, Vector2.zero, new Vector2(700, 60), 32, TextAnchor.MiddleCenter, Dim);
                    of.Grid(karts.Length, "", bay != Bay.Factory ? 92 : 0, 226, (place, i) =>
                    {
                        var one = karts[i];
                        var shape = ItemCard(place, Named(one), 42, NameOf(Named(one)));
                        Clickable(shape, () => { of.Close(); remark = ""; Ride(one); });
                        if (LevelOf(one) is > 0 and var level) Raise(place, one, level);
                        if (one.itemId == kart.itemId) InUse(place);
                        Tag(place, Content.Kart(one.itemId) == null ? "还不能用" : one.expiresAt > 0 ? Remaining(one.expiresAt) : "永久");
                    }, 0, 234, list);
                }
                Fill();
            }

            static float Pick(Transform on, string name, float x, bool lit, Action pressed)
            {
                Push(on, name, TopLeft, new Vector2(x, -4), new Vector2(128, 80), lit ? Look.Main : Look.Second, 29, pressed);
                return x + 138;
            }

            /// <summary>How far a kart was raised, on its card.</summary>
            static void Raise(RectTransform card, OwnedItem one, int level)
            {
                if (Garage.Kart(one.itemId).Xun) Pictured(card, TopRight, new Vector2(-10, -50), new Vector2(40, 40), Garage.Art("tuning_mark_" + level));
                else Label("+" + level, card, TopRight, new Vector2(-12, -48), new Vector2(60, 40), 32, TextAnchor.MiddleRight, Gold, true).Outlined(Ground, 2);
            }

            // ---- 部件

            void DrawParts()
            {
                DrawKart(true);
                var below = new List<(string, Look, Action)> { ("恢复原装", On(!Practice), AskReset) };
                if (about.Xun && !Practice) below.Add(("变形预览", opened ? Look.Main : Look.Second, () => { Open(!opened); Again(); }));
                if (about.Family == "v1" && !Practice) below.Add(("车灯预览", opened ? Look.Main : Look.Second, () => { LampPreview(); Again(); }));
                DrawBelow(below.ToArray());
                if (Practice) { Nothing(NoChange); return; }
                if (about.Family == null) { Nothing("该代暂无可用的四槽部件目录。"); return; }

                var spots = Spots;
                int columns = wide >= 112 * spots.Length ? spots.Length : (spots.Length + 1) / 2, rows = (spots.Length + columns - 1) / columns;
                float each = (wide - (columns - 1) * 8) / columns;
                for (int i = 0; i < spots.Length; i++) Slot(spots[i], new Vector2(left + i % columns * (each + 8), -96 - i / columns * 108), each);
                float top = 96 + rows * 108 + 4;
                bool locked = Locked(spot);
                if (spot < Coating)
                {
                    var parts = Stock();
                    var worn = Garage.In(about, build, spot);
                    Grid(parts.Length, top, 18 + Foot + 6, 178, 176, (card, i) => PartCard(card, parts[i], worn, locked));
                }
                else
                {
                    var looks = Looks(spot);
                    Grid(looks.Length, top, 18 + Foot + 6, 178, spot == Effect ? 236 : 176, (card, i) => LookCard(card, looks[i], locked));
                }
                if (tried != null || look != null)
                {
                    bool on = tried != null ? tried.Same(Garage.In(about, build, spot)) : Worn(spot) == look.id;
                    Row(left, wide, 18, ("取消预览", Look.Second, () => { Drop(); Again(); }), (on ? "已装备" : "装备", On(!on, Look.Main), () => { if (tried != null) AskPart(tried); else AskLook(spot, look); }));
                }
                else if (about.Xun && spot < Coating)
                {
                    var next = Better;
                    Row(left, wide, 18, ("拆除", On(!Bare), AskOff), ("部件初始化", On(!Bare && !locked), AskOff), ("部件强化", On(next != null && !locked, Look.Main), () => Fit(next)));
                }
                else Row(left, wide, 18, ("拆除", On(!Bare), AskOff));
            }

            /// <summary>One of the kart's slots with what sits in it.</summary>
            void Slot(int at, Vector2 corner, float width)
            {
                var place = At("已装" + SpotName(at), body, TopLeft, corner, new Vector2(width, 100));
                bool on = at == spot;
                var part = at < Coating ? Garage.In(about, build, at) : null;
                var one = at >= Coating ? WornLook(at) : null;
                var color = at < Coating ? qualityColors[part?.Quality ?? 0] : one != null ? new Color(0.2f, 0.75f, 0.75f) : qualityColors[0];
                Framed(place, on ? Yellow : Pale, Color.Lerp(color, Color.white, 0.1f), Color.Lerp(color, new Color(0.12f, 0.18f, 0.42f), 0.75f), 8, on ? 5 : 2);
                Clickable(place.GetComponent<Slant>(), () => { (of.grid, remark) = (null, ""); Choose(at); });
                var size = new Vector2(width - 14, 58);
                if (part != null)
                {
                    PartPicture(place, new Vector2(0.5f, 1), new Vector2(0, -8), size, part);
                    if (about.Xun) Label("Lv." + Garage.NameOf(part).Split(' ').Last(), place, TopRight, new Vector2(-9, -42), new Vector2(80, 26), 20, TextAnchor.MiddleRight, Color.white).Outlined(Ground, 1.5f);
                }
                else if (one?.icon != null) Pictured(place, new Vector2(0.5f, 1), new Vector2(0, -8), size, Garage.Art(LookIcon(one)));
                else if (one?.previewModel != null) Preview(place, new Vector2(0.5f, 1), new Vector2(0, -8), size, one);
                else if (at == Lamp) Pictured(place, new Vector2(0.5f, 1), new Vector2(0, -8), size, Garage.Art(DefaultLamp));
                Label(SpotName(at), place, Bottom, new Vector2(0, 5), new Vector2(width - 12, 28), 22, TextAnchor.MiddleCenter, Color.white).Fitted();
                if (Locked(at)) Icon("home_lock", place, TopLeft, new Vector2(7, -7), 30).preserveAspect = true;
            }

            static void Preview(Transform on, Vector2 corner, Vector2 at, Vector2 size, GarageLook one, float alpha = 1)
            {
                if (Book.films.TryGetValue(one.previewModel, out var film) && film.error == null) FilmShow.Of(on, corner, at, size, film, 136, 100, alpha);
            }

            void PartCard(RectTransform card, GaragePart part, GaragePart worn, bool locked)
            {
                string name = Garage.NameOf(part);
                card.name = name;
                Goods(card, name, qualityColors[part.Quality is >= 1 and <= 4 ? part.Quality.Value : 4], part.Same(tried), locked, () => { tried = part.Same(tried) ? null : part; Again(); });
                PartPicture(card, Center, new Vector2(0, -18), card.sizeDelta - new Vector2(16, 58), part, locked ? 0.45f : 1);
                if (part.Same(worn)) Tag(card, "已装备");
            }

            void LookCard(RectTransform card, GarageLook one, bool locked)
            {
                card.name = one.title;
                Goods(card, one.title, new Color(0.2f, 0.68f, 0.72f), one == look, locked, () => { if (one == look) { Drop(); Again(); } else TryLook(one); });
                var size = card.sizeDelta - new Vector2(16, 58);
                if (one.icon != null) Pictured(card, Center, new Vector2(0, -18), size, Garage.Art(LookIcon(one)), alpha: locked ? 0.45f : 1);
                else if (one.previewModel != null) Preview(card, Center, new Vector2(0, -18), size, one, locked ? 0.45f : 1);
                else Label("点击预览", card, Center, new Vector2(0, -18), size, 24, TextAnchor.MiddleCenter, Soft);
                if (Worn(spot) == one.id) Tag(card, "已装备");
            }

            /// <summary>The ground of such a card. As on the computer it is not heard; what is locked cannot be pressed.</summary>
            static void Goods(RectTransform card, string name, Color head, bool on, bool locked, Action pressed)
            {
                var shape = Body(card, on ? Yellow : Pale, head);
                CardName(card, Whole(name), 22);
                if (on) Round(At("Edge", card, BottomLeft, new Vector2(2, 2), new Vector2(card.sizeDelta.x - 4, 7)), Yellow, YellowDeep, 3);
                Heard.Of(card, false, false);
                if (locked) Icon("home_lock", card, BottomLeft, new Vector2(8, 8), 34).preserveAspect = true; else Clickable(shape, pressed);
            }
        }
    }
}
