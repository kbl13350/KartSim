using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;
using static KartClient.InventoryTabs;

namespace KartClient
{
    /// <summary>The window 我的物品 as the web client draws it (client/src/ui/garage-selection-view.ts).</summary>
    sealed partial class DesktopPages
    {
        const int Boxes = 24, Cards = 12;

        int shelf, part, sheet, finding;
        string find = "";
        bool hint;
        Easel board;
        InputField itemFinder;
        KartStage seat;
        LiveCards living;
        /// <summary>What was put on in the picture and not yet for good; an empty place in it is a thing taken off.</summary>
        readonly Dictionary<int, OwnedItem> changes = new();

        private protected override void ShowInventory()
        {
            changes.Clear();
            (shelf, part, sheet, find, finding, hint) = (0, 0, 0, "", 0, false);
            Run(async () => { await server.LoadHidden(); if (board) board.Again(); });
            Open(LeaveThings, backdrop: false);
            house?.Stage(page, false);
            page.gameObject.AddComponent<ThingKeys>().pages = this;
            Easel.On(page, "Below", under =>
            {
                under.Press("Shade", 0, 0, 1600, 900, null);
                under.Fill(0, 0, 1600, 900, 0, 0.392f);
                under.Frame("BigCaptionDialog", 0, 115, 39, 1370, 822);
                under.Say("我的物品", 115, 38, 1370, 52, 20, 0xffffff, 0);
                under.Art("img_playerBG2", 122, 90, 403, 608);
            }).Now();
            seat = KartStage.Show(page, 126, 130, 392, 570, 15.71f, -5.16f, 5.469f, 1.2f, true, 64.457f);
            (seat.turn, seat.rest, seat.floats, seat.upon) = (1.146f, 15.71f, true, true);
            seat.Anew();
            living = page.gameObject.AddComponent<LiveCards>();
            (living.character, living.dye) = (Outfit.character, Outfit.dye);
            (living.address, living.changed) = (server.Address, () => { if (board) board.Again(); });
            board = Easel.On(page, "Things", DrawThings).Now();
            board.wheel = (mouse, by) => { if (mouse.x >= 524 && mouse.x <= 1478 && mouse.y >= 168 && mouse.y <= 777) (sheet, hint) = (Mathf.Clamp(sheet + by, 0, Sheets() - 1), false); board.Again(); };
            itemFinder = WebUi.Type(page, "搜索物品", 1320, 135, 148, 28, 16, 0xdfdfdf, limit: 30);
            itemFinder.textComponent.rectTransform.anchoredPosition -= new Vector2(6, 0);
            itemFinder.gameObject.AddComponent<PressSound>().early = true;
            Heard.Of(itemFinder, false, true);
            itemFinder.gameObject.AddComponent<Hover>().over = inside => { hint = inside && finding == 1; board.Again(); };
            if (WebFocus.typed) Outline(page, itemFinder);
            if (toast) toast.SetAsLastSibling();
            if (Things().Length == 0) Note("没有登记在星标道具中的道具。");
        }

        void LeaveThings() { trial = null; changes.Clear(); home(); }
        internal override void DropThings() { base.DropThings(); trial = null; changes.Clear(); }

        /// <summary>F1 goes to the field for the search and back, F5 searches.</summary>
        sealed class ThingKeys : MonoBehaviour
        {
            public DesktopPages pages;
            bool was;
            void Update()
            {
                var keys = Keyboard.current;
                if (keys == null || !pages.itemFinder || DesktopPages.Writing || City.OverPages) return;
                bool now = pages.itemFinder.isFocused;
                if (Mouse.current?.leftButton.wasPressedThisFrame == true)
                {
                    var mouse = ShopUi.Pointer(pages.page);
                    if (new Rect(1320, 135, 148, 28).Contains(mouse)) (pages.finding, pages.hint) = (1, true);
                    else if (!new Rect(1290, 135, 30, 28).Contains(mouse)) (pages.finding, pages.hint) = (0, false);
                    pages.board.Again();
                }
                if (now && !was) { pages.finding = 1; pages.board.Again(); }
                if (keys.f1Key.wasPressedThisFrame) { if (now) pages.itemFinder.DeactivateInputField(); else pages.itemFinder.Select(); pages.finding = now ? 0 : 1; pages.board.Again(); }
                bool enter = (was || now) && (keys.enterKey.wasPressedThisFrame || keys.numpadEnterKey.wasPressedThisFrame);
                if (enter) PageSounds.Play(PageSounds.Kind.click);
                if (keys.f5Key.wasPressedThisFrame || enter) pages.Search();
                was = now;
            }
        }

        void Search()
        {
            (find, sheet) = (itemFinder.text, 0);
            seat.Rest(15.71f);
            board.Again();
        }

        bool Worn(OwnedItem one) => changes.TryGetValue(one.category, out var other) ? other != null && other.itemId == one.itemId && other.systemKey == one.systemKey : Wearing(one);

        static int Order(OwnedItem one) => one.category == Server.KartSlot ? 0 : one.category == 1 ? 1 : 2;

        /// <summary>What the chosen tab lists: karts from the newest on, then drivers, then the rest.</summary>
        OwnedItem[] Things()
        {
            long now = Now;
            var (_, category, type) = Shelves[shelf].parts[part];
            bool In(OwnedItem one) => shelf switch
            {
                0 => !IsCounted(one.category) && server.IsFavorite(one),
                Used => Shelf(one.category) >= 0 && Worn(one),
                Counted => IsCounted(one.category) && one.quantity > 0 && (one.category != 23 || one.itemId is 4 or 5),
                _ => Shelf(one.category) == shelf,
            };
            var words = find.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            bool MatchesName(OwnedItem one)
            {
                string name = NameOf(Named(one)), shown = GameLanguage.Translate(name);
                return words.All(word => Matches(name, word) || Matches(shown, word));
            }
            return server.Owned.Where(one => In(one) && (one.expiresAt == 0 || one.expiresAt > now) && !server.Hidden(one) && (category == 0 || one.category == category && (type == 0 || Named(one).kartType == type))
                    && (words.Length == 0 || MatchesName(one)))
                .OrderBy(Order).ThenBy(one => one.category).ThenBy(one => one.category == Server.KartSlot ? -one.itemId : one.itemId).ToArray();
        }

        int Sheets() => Mathf.Max(1, (Things().Length + Cards - 1) / Cards);

        void DrawThings(Easel b)
        {
            b.Press("Shade", 524, 168, 954, 609, null);  // the wheel is heard between the cards, too
            b.Art("img_playerBgFrame", 122, 90, 403, 608);
            b.Fill(524, 91, 954, 687, 0xa0aab8);
            b.Fill(524, 130, 954, 38, 0xffffff);
            b.Frame("TabBoxLarge", 0, 524, 90, 954, 79);
            float x = 522;
            for (int i = 0; i < Shelves.Length; i++)
            {
                int index = i;
                float width = b.Wide(GameLanguage.Translate(Shelves[i].name), 16) + 40;
                ThingTab(b, "tab", Shelves[i].name, x, 91, width, 39, i == shelf, () => { (shelf, part) = (index, 0); Turned(); if (index == 0 && Things().Length == 0) Note("没有登记在星标道具中的道具。"); });
                x += width;
            }
            // Leave the search button at x=1290 free, including in English and Korean.
            x = 524;
            var parts = Shelves[shelf].parts;
            float total = 0;
            foreach (var tab in parts) total += b.Wide(GameLanguage.Translate(tab.name), 16);
            float available = 1290 - x;
            float padding = Mathf.Clamp((available - total) / parts.Length, 8, 38);
            float scale = Mathf.Min(1, available / (total + padding * parts.Length));
            for (int i = 0; i < parts.Length; i++)
            {
                int index = i;
                float width = (b.Wide(GameLanguage.Translate(parts[i].name), 16) + padding) * scale;
                ThingTab(b, "subTab", parts[i].name, x, 129, width, 39, i == part, () => { part = index; Turned(); });
                x += width;
            }
            var things = Things();
            int sheets = Sheets();
            sheet = Mathf.Clamp(sheet, 0, sheets - 1);
            b.beat = 0;
            living.Begin();
            for (int i = 0; i < Cards && sheet * Cards + i < things.Length; i++) DrawThing(b, things[sheet * Cards + i], 532 + i % 4 * 232, 176 + i / 4 * 198);
            living.End();
            b.Bar("Bar", 1460, 178, 14, 588, sheets, sheet, to => { sheet = to; b.Again(); });
            if (shelf == Karts && server.Owned.Any(one => one.category == Server.KartSlot) && server.Owned.All(one => one.category != Server.KartSlot || server.Hidden(one)))
                b.Say("暂无已开启的车辆，当前装备仍会保留。", 529, 173, 435, 420, 16, 0xffffff, 0);
            var glass = b.Press("搜索", 1290, 135, 30, 28, () => { if (finding == 1) Search(); else finding = 1; itemFinder.Select(); });
            Heard.Of(glass, false, true);
            b.Art("btn_search_" + (glass.held ? finding == 1 ? 4 : 3 : finding == 1 ? 2 : 1), 1290, 135);
            if (hint)
            {
                float width = b.Wide("请输入道具名称", 14) + 16;
                b.Frame("DefaultTooltipNew", 0, 1292, 97, width, 36);
                b.Say("请输入道具名称", 1300, 103, width, 22, 14, 0xffffff);
            }
            ThingButton(b, "确定", "ok", 648, KeepThings);
            ThingButton(b, "取消", "cancel", 806, LeaveThings);
            var close = b.Press("Close", 1437, 49, 32, 32, KeepThings);
            b.Art("close_" + (close.State + 1), 1437, 49);
        }

        void Turned()
        {
            (sheet, find, finding, hint, itemFinder.text) = (0, "", 0, false, "");
            itemFinder.DeactivateInputField();
            seat.Rest(15.71f);
        }

        static void ThingTab(Easel b, string style, string name, float x, float y, float width, float height, bool on, Action pressed)
        {
            var look = Garage.Book.styles[style][on ? 3 : b.StateOf(name)];
            b.Frame(look.frame, x, y, width, height);
            b.Sheet.Write(name, x, y, width, height + 1, 16, look.color, align: 0);
            if (!on) b.Press(name, x, y, width, height, pressed);
        }

        static void ThingButton(Easel b, string name, string style, float x, Action pressed, float y = 795, float width = 146, float height = 48)
        {
            var look = Garage.Book.styles[style][b.StateOf(name)];
            b.Frame(look.frame, x, y, width, height);
            b.Say(name, x, y + 1, width, height, 20, look.color, 0);
            b.Press(name, x, y, width, height, pressed);
        }

        void DrawThing(Easel b, OwnedItem one, float x, float y)
        {
            var item = Named(one);
            string name = NameOf(item);
            bool many = IsCounted(one.category), on = !many && Worn(one);
            var kart = one.category == Server.KartSlot ? Garage.Kart(one.itemId, one.systemKey) : null;
            bool over = b.StateOf(name) > 0;
            Heard.Of(b.PressEarly(name, x, y, 232, 198, () => { if (many) Use(one, name); else Try(one, on); }), false, true);
            b.Slice(kart?.rarity is { } rarity ? "quality" + rarity : on ? "selectedCard" : "unique4@zz", x, y, 232, 198, new Rect(over ? 0 : 232, 0, 232, 198));
            b.Sheet.Write(name, x + 5, y + 5, 222, 34, 16, kart?.rarity == 6 ? 0xffde00 : 0x4b4444, align: 0);
            if (many)
            {
                b.Sign(one.category, one.itemId, x + 5, y + 42, 222, 153, 1.6f);
                b.Say($"×{one.quantity}", x + 9, y + 170, 213, 20, 14, 0xffffff, 1, 0x2a3750, 0.35f, apart: 2);
                Left(b, one, x, y, 198);
                return;
            }
            if (!living.Lay(b, one, x + 5, y + 42, 222, 153))
            {
                var lower = Garage.Lower(one.category);
                if (lower != null) b.beat = 0.03f;
                if (!b.Thing(one.category, one.itemId, x + 5, y + 40, 222, 153, lower: lower ?? 0))
                    b.Draw(LocaleArt.Touch(ItemPicture.KindIcon(item.kind)), x + 68, y + 80, 96, 72, tint: 0x62738c);
            }
            if (kart is { Upgradable: true } && server.Build(one.itemId) is { Level: > 0 } build)
            {
                if (kart.Xun) b.Art("level" + build.Level, x + 190, y + 47);
                else { b.Art("level", x + 196, y + 46); b.Say("+" + build.Level, x + 196, y + 46, 26, 18, 12, 0xffffff, 0, 0x710000, 0.55f, apart: 2); }
            }
            if (on) b.Frame("GreenBorderLinePanel", 0, x, y, 232, 198);
            bool starred = server.IsFavorite(one);
            b.Art(starred ? "favoriteItem_2" : "favoriteItem_1", x + 9, y + 167, 22, 22);
            Heard.Of(b.Press("★", x + 9, y + 167, 22, 22, () => Star(one, name, !starred)), false, true);
            Left(b, one, x + 32, y, 198);  // keep the star visible on rentals
        }

        /// <summary>What is left of a hired thing's time, at the foot of its card. In the garage's strip the figures are `plain`: from the browser's own font, with more room.</summary>
        static void Left(Easel b, OwnedItem one, float x, float y, float height, bool plain = false)
        {
            if (one.expiresAt == 0) return;
            long left = one.expiresAt - Now;
            string words = left <= 0 ? "已过期" : left >= 86400000 ? $"剩余 {left / 86400000} 天" : left >= 3600000 ? $"剩余 {left / 3600000} 小时" : $"剩余 {Math.Max(1, (left + 59999) / 60000)} 分钟";
            string[] pieces = plain ? words.Split(' ') : new[] { words };
            float Step(int at) => at == 1 ? pieces[1].Length * 8 : b.Wide(pieces[at], 13);
            b.Fill(x + 4, y + height - 23, Enumerable.Range(0, pieces.Length).Sum(Step) + (pieces.Length - 1) * 4.15f + 10, 19, 0x0a1428, 0.78f);
            x += 9;
            for (int i = 0; i < pieces.Length; i++)
            {
                b.Say(pieces[i], x, y + height - 23, 200, 19, 13, 0xffde00, -1, 0, 0.55f, apart: i == 1 ? 8 - b.Wide("0", 13) : 0);
                x += Step(i) + 4.15f;
            }
        }

        /// <summary>The picker's small window; here the web client keeps its sentence on one line, however long.</summary>
        void Note(string words)
        {
            Told("");
            var text = toast.GetComponentsInChildren<Text>()[^1];  // under the title
            (text.text, text.horizontalOverflow) = (words, HorizontalWrapMode.Overflow);
        }

        void Star(OwnedItem one, string name, bool on) => Run(async () =>
        {
            try { await server.Favorite(one, on); }
            catch (ServerException refused) when (refused.Code == "FAVORITES_FULL") { Note("星标道具中最多可以登记100个道具。"); return; }
            Note(on ? $"[{name}]已在星标道具中添加。" : $"[{name}]已从星标道具中删除。");
            if (board) board.Again();
        });

        /// <summary>Puts a thing on in the picture at the left; 确定 makes it so.</summary>
        void Try(OwnedItem one, bool on)
        {
            bool always = one.category is 1 or 2 or Server.KartSlot or 70;
            if (!on || !always)
            {
                if (one.category == Server.KartSlot && Content.Kart(one.itemId) == null || one.category == 1 && Content.Rider(one.itemId, 0) == null)
                    Tell($"{NameOf(Named(one))} 的模型还不能在这里显示");
                changes[one.category] = on ? null : one;
                var next = Dressed;
                foreach (var (category, thing) in changes) next = next.With(category, thing?.itemId ?? 0);
                if (one.category == RiderWear.UniformSlot && !on)
                {
                    next = PreviewUniform(next, out string notice);
                    if (notice != null) Tell(notice);
                }
                trial = next;
                Redress();
            }
            seat.Rest(one.category == 4 ? 195.71f : 15.71f);  // a plate is looked at from behind
            board.Again();
        }

        void KeepThings() => Run(async () =>
        {
            await server.Equip(changes);
            LeaveThings();
        });

        // ---- boxes

        void Use(OwnedItem one, string name)
        {
            if (one.category == 23) { var on = page; var pair = new CoupleWindows(this, () => page == on); if (one.itemId == 5) pair.Break(() => { if (board) board.Again(); }); else pair.Take(null, null); return; }
            if (one.category != Boxes) return;
            BoxReward[] rewards = null;
            string message = "确定开启吗？|开启时将消耗一个相应道具。", request = Guid.NewGuid().ToString();
            int step = 0;  // 1 while the server is asked, 2 with an answer
            var window = Over();
            void Leave()
            {
                if (step == 1) return;
                Shut();
                if (rewards != null) Run(async () => { await server.LoadOwned(); if (board) board.Again(); });
            }
            async void Open()
            {
                if (step == 2) { Leave(); return; }
                if (step == 1) return;
                step = 1;
                try { rewards = await server.OpenBox(one.itemId, request); message = $"恭喜你！获得了 {string.Join("、", rewards.Select(reward => reward.Text))}道具"; }
                catch (ServerException refused)
                {
                    message = refused.Code switch { "LOTTERY_NOT_IN_PERIOD" => "不在使用期之内", "ITEM_NOT_ENOUGH" or "NEED_OTHER_ITEM" => $"{name}的数量不足，无法使用", _ => "发生了未知错误" };
                }
                step = 2;
                if (window) window.GetComponentInChildren<Easel>().Again();
            }
            window.gameObject.AddComponent<HomeKeys>().Set(Leave, Open);
            Easel.On(window, "Box", b =>
            {
                b.Press("Shade", 0, 0, 1600, 900, null);
                b.Tree(Garage.Book.trees["box"], new Easel.Hooks
                {
                    visible = (control, _) => control == "cancel" && step == 2 || control is "itemPreview2" or "item1" ? false : null,
                    label = control => control switch { "captionWindow" => name, "description" => "", "ok" => step == 2 ? "确定" : "开启", _ => null },
                    button = control => control switch { "ok" => (Open, step == 1, false, null), "cancel" => (Leave, step == 1, false, null), "close" => (Leave, step == 1, false, "Close"), _ => null },
                    after = (control, at) =>
                    {
                        if (control == "description")
                        {
                            string[] lines = message.Split('|');
                            for (int i = 0; i < lines.Length; i++) b.Say(lines[i], at.center.x - 250, at.y + i * 24, 500, 22, 16, Navy, 0);
                        }
                        if (control != "itemPreview") return;
                        float x = at.x - 60, y = at.y + 40, width = at.width + 120, height = at.height - 50;
                        if (rewards is { Length: > 0 }) for (int i = 0; i < rewards.Length; i++) Gain(b, rewards[i].category, rewards[i].itemId, rewards[i].name, x + i * width / rewards.Length, y, width / rewards.Length, height);
                        else Gain(b, Boxes, one.itemId, name, x, y, width, height);
                    },
                });
            }).Now();
        }

        static void Gain(Easel b, int category, int itemId, string name, float x, float y, float width, float height)
        {
            if (b.Sign(category, itemId, x, y, width, height, 2)) return;
            if (!b.Thing(category, itemId, x, y, width, height)) b.Say(name, x, y, width, height, 18, Navy, 0);
        }
    }
}
