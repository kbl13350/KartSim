using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using Key = UnityEngine.InputSystem.Key;

namespace KartClient
{
    /// <summary>The shop, as client/src/shop/shop-view.ts and shop-buy-dialog.ts of the web client have it.</summary>
    sealed partial class DesktopPages
    {
        const float CardsX = 748, CardsY = 242, CardStepX = 195, CardStepY = 165, BarHeight = 486.67f;
        const int Grey = 0x586981, Blue = 0x486aa3;
        static readonly string[] money = { "coupon", "lucci", "koin" };
        static readonly int[] shownOnDriver = { 1, 2, Server.KartSlot, 4, RiderWear.UniformSlot, 27, 70 };  // 4 and 27, plates and skid marks, only get their sign

        readonly Dictionary<int, ShopItem> tried = new();
        readonly Dictionary<string, ShopItem[]> lists = new();
        /// <summary>The goods as they were read for this visit; null until then.</summary>
        ShopCatalog stock;
        ShopCatalog listed;
        ShopItem[] goods = Array.Empty<ShopItem>(), order;
        /// <summary>The card whose sign i was pressed, and the one that was last pointed at: the first of them that is there has its words shown.</summary>
        ShopItem pinned, active, told;
        RectTransform tabRow, shelfBox, finder, purse, bar, noBar, preview;
        Skin freeButton;
        WebField findField;
        Image thumb;
        /// <summary>What Escape does first in a window of the shop.</summary>
        Action escape;
        FreeCoupon grant;
        string lost;
        int line;
        bool claiming, hovered, fromGarage, escaped;
        float clickedAt, newsUntil;
        Vector2 clickedOn;

        private protected override void OpenShop()
        {
            if (NeedsStarter()) return;
            fromGarage = within == "garage";
            (tab, sub, search, line, pinned, trial) = ("recommand", "new", "", 0, null, null);
            (stock, grant, active, focus, byKey, escaped) = (null, null, null, "tab:" + tab, fromGarage ? escaped : onPage.shown, false);
            tried.Clear();
            ShowShop();
            Redress();
            LoadShop();
        }

        private protected override void ShowShop()
        {
            escape = null;
            Open(LeaveShop, "shop", false);
            Heard.Of(page, false, false);
            ShowRoom(false);
            Count();
            var kart = KartStage.Show(page, 20.83f, 204.17f, 616.67f, 533.33f, 28.65f, 18.33f, 3.787f, 1.3f, true, 17.41f);
            kart.Loosen();
            kart.turn = 1.375f / page.lossyScale.x;
            kart.gameObject.AddComponent<StageIntro>();
            preview = (RectTransform)kart.transform;
            WebUi.Draw(page, "ui/shop-items.png", 728, 166, 628, 580, false).raycastTarget = true;
            var ground = page.GetChild(page.childCount - 1);
            freeButton = Skin.Make(page, "点击获取点券", "shop-free", 241, 166, 228, 58, ClaimFree);
            void Coupon() => News("兑奖券暂未开放");
            void Gacha() => News("精品道具全服记录暂未开放");
            void Reset() { tried.Clear(); Wear(); Shelve(); }
            Skin.Make(page, "输入兑奖券", "shop-coupon", 473, 166, 228, 58, Coupon);
            Titled.Add(Skin.Make(page, "精品道具全服记录", "shop-gacha", 1219, 124, 137, 36, Gacha), menus.Safe, () => "精品道具全服记录");
            Titled.Add(Skin.Make(page, "初始状态", "shop-reset", 419, 702, 137, 44, Reset), menus.Safe, () => "试穿的道具恢复为当前装备");
            Titled.Add(freeButton, menus.Safe, () => grant == null ? null : "每次 " + Given(grant.coupon, grant.lucci, grant.koin));
            around.Clear();
            around.AddRange(new[] { At("coupon", 473.3f, 166.7f, 226.7f, 56.7f, Coupon), At("free", 241.7f, 166.7f, 226.7f, 56.7f, ClaimFree), At("reset", 420, 703.3f, 135, 41.7f, Reset), At("gacha", 1220, 125, 135, 33.3f, Gacha) });
            ShowFree(grant);
            tabRow = WebUi.Box("Tabs", page, 0, 0, 1600, 900);
            shelfBox = WebUi.Box("Shelf", page, 0, 0, 1600, 900);
            foreach (var part in new[] { ground, shelfBox }) part.gameObject.AddComponent<Wheel>().turned = steps => { int from = line; Scroll(line + steps); return line != from; };
            BuildBar();
            finder = WebUi.Box("Finder", page, 0, 0, 1600, 900);
            ShowFinder(search != "");
            page.gameObject.AddComponent<ShopKeys>().pages = this;
            Fill();
            if (toast) toast.SetAsLastSibling();
        }

        void LeaveShop()
        {
            if (findField && focus == "field")
            {
                if (findField.text == "" && search == "") { ShowFinder(false); Focus("search"); return; }
                ClearFind();
                Fill();
                findField.ActivateInputField();
            }
            else if (pinned != null) { pinned = null; Activate(active); }
            else
            {
                escaped = true;
                if (!fromGarage) { Go(view); return; }
                trial = null;
                ShowGarage();
                Redress();
            }
        }

        /// <summary>The money on top, anew.</summary>
        void Count()
        {
            int at = purse ? purse.GetSiblingIndex() : page.childCount;
            if (purse) UnityEngine.Object.Destroy(purse.gameObject);
            int from = page.childCount;
            Purse();
            purse = WebUi.Box("Purse", page, 0, 0, 1600, 900);
            while (page.childCount - 1 > from) page.GetChild(from).SetParent(purse, false);
            purse.SetSiblingIndex(at);
        }

        /// <summary>Reads the catalog, what is owned and the free coupons; the page is up meanwhile.</summary>
        async void LoadShop()
        {
            var mine = page;
            lost = null;
            if (stock == null) Fill();
            LoadFree();
            try
            {
                var vehicles = server.LoadVehicles();
                var fresh = await server.FreshCatalog();
                await vehicles;
                await server.Refresh();
                await server.LoadOwned();
                if (page != mine) return;
                bool changed = stock != null && stock != fresh;
                stock = fresh;
                if (changed) { tried.Clear(); Wear(); News("商城目录已更新"); }
                Count();
                Fill();
                if (focus == null && !dialog) Focus("tab:" + tab);
            }
            catch (ServerException refused)
            {
                if (refused.EndsLogin) { home(); Tell(refused.Message); return; }
                if (page != mine) return;
                if (stock != null) { News(ShopWords(refused)); return; }
                lost = ShopWords(refused);
                Fill();
                Focus("again");
            }
        }

        async void LoadFree()
        {
            var mine = page;
            FreeCoupon found;
            try { found = await server.FreeCoupons(); }
            catch (ServerException) { return; }  // then there are none
            if (page == mine) ShowFree(found);
        }

        void ShowFree(FreeCoupon found)
        {
            grant = found;
            around[1].off = found?.enabled != true;
            freeButton.gameObject.SetActive(!around[1].off);
        }

        /// <summary>What the player has, anew.</summary>
        async void Recount()
        {
            var mine = page;
            try { await server.Refresh(); await server.LoadOwned(); }
            catch (ServerException) { return; }  // the next answer tells
            if (page != mine) return;
            Count();
            if (!dialog) Shelve();
        }

        /// <summary>The second click of a double one does nothing.</summary>
        Action Once(Action done) => () =>
        {
            var at = ShopUi.Pointer(page);
            bool twice = Time.unscaledTime - clickedAt < 0.5f && (at - clickedOn).sqrMagnitude < 16;
            (clickedAt, clickedOn) = (Time.unscaledTime, at);
            if (!twice) done();
        };

        static string ShopWords(ServerException refused) => refused.Code switch
        {
            "INSUFFICIENT_FUNDS" => "余额不足，无法购买该道具。", "ALREADY_OWNED" => "你已永久拥有该道具，无需重复购买。", "EXP_REQUIRED" => "经验不足，暂时无法购买该道具。",
            "VEHICLE_DISABLED" => "该车辆已关闭，请刷新商店后选择其他车辆。", "OFFER_NOT_FOUND" => "该商品已下架或价格已变更，请刷新商店后重试。", "PRICE_CHANGED" => "价格已变化，请刷新商店后重试。",
            "QUANTITY_LIMIT" => "该道具的数量已达上限，无法继续购买。", "REQUEST_ID_CONFLICT" => "购买请求冲突，请重新选择后再试。", "INVALID_REQUEST_ID" or "INVALID_REQUEST" => "购买请求无效，请刷新商店后重试。",
            "SHOP_CLAIM_CLOSED" => "领取已关闭。", "BALANCE_LIMIT" => "余额已达上限，无法继续领取。", "LOGIN_REQUIRED" => "登录已失效，请重新登录。", "TOO_MANY_ATTEMPTS" => "操作过于频繁，请稍后再试。",
            "DATA_SERVICE_UNAVAILABLE" => "数据服务暂时不可用，请稍后再试。", "NETWORK_ERROR" => "网络连接失败，请检查网络后重试。", "INVALID_RESPONSE" => "服务器返回的数据无效，请稍后再试。",
            "INTERNAL_ERROR" => "服务器内部错误，请稍后再试。", _ => refused.EndsLogin ? refused.Message : $"操作失败（{refused.Code}），请稍后再试。",
        };

        /// <summary>The shop's own line of news, over the middle of the goods.</summary>
        async void News(string text)
        {
            newsUntil = Time.unscaledTime + 2.8f;
            if (toast && toast.name == "News") { toast.GetComponentInChildren<Text>().text = text; return; }
            if (toast) UnityEngine.Object.Destroy(toast.gameObject);
            var mine = toast = WebUi.Draw(menus.Safe, "ui/shop-toast", 824, 433, 436, 46).rectTransform;
            mine.name = "News";
            WebUi.Say(mine, text, 1, 1, 434, 44, 13.33f, 0xffffff, TextAnchor.MiddleCenter);
            mine.Sharpen();
            var seen = mine.gameObject.AddComponent<CanvasGroup>();
            (seen.alpha, seen.blocksRaycasts) = (0, false);
            for (float since = Time.unscaledTime; Time.unscaledTime < newsUntil;)
            {
                seen.alpha = Mathf.Min(Time.unscaledTime - since, newsUntil - Time.unscaledTime) / 0.2f;
                await Awaitable.NextFrameAsync();
                if (!mine) return;
            }
            UnityEngine.Object.Destroy(mine.gameObject);
        }

        // ---- the lists

        /// <summary>A tab's or sub-tab's goods: its cards in their order, then the rest with new, popular and cheaper ones first (indexMall).</summary>
        ShopItem[] Goods(string tab, string sub)
        {
            var catalog = stock;
            if (listed != catalog)
            {
                (listed, pinned) = (catalog, null);
                lists.Clear();
                static int Rank(ShopItem item) => item.marks?.Contains("new") == true ? 0 : item.marks?.Contains("hot") == true ? 1 : item.marks?.Contains("discount") == true ? 2 : item.recommend is { Length: > 0 } ? 3 : 4;
                order = catalog.items.Where(item => item.offers is { Length: > 0 }).OrderBy(Rank).ThenBy(item => item.name == $"{item.internalId} ({item.itemId})")
                    .ThenBy(item => !item.offers.Any(offer => offer.source == "original")).ThenByDescending(item => item.itemId).ThenBy(item => item.category).ToArray();
            }
            if (lists.TryGetValue(tab + "/" + sub, out var known)) return known;
            var shown = catalog.shopTabs.First(t => t.id == tab);
            var parts = shown.subTabs ?? Array.Empty<ShopSubTab>();
            var cards = parts.Length == 0 ? shown.cardItems : parts.Where(part => sub == "" || part.id == sub).SelectMany(part => part.cardItems ?? Array.Empty<string>());
            var first = (cards ?? Array.Empty<string>()).Where(server.Items.ContainsKey).Select(key => server.Items[key]).Where(item => item.offers is { Length: > 0 });
            var rest = tab == "recommand" ? Array.Empty<ShopItem>() : order.Where(item => item.shopCategory == tab && (sub == "" || (item.shopSubCategories is { Length: > 0 } many ? many.Contains(sub) : item.shopSubCategory == sub)));
            return lists[tab + "/" + sub] = first.Concat(rest).Distinct().ToArray();
        }

        /// <summary>The rows of tabs and the goods of the chosen one.</summary>
        void Fill()
        {
            for (int i = tabRow.childCount; i-- > 0;) UnityEngine.Object.Destroy(tabRow.GetChild(i).gameObject);
            rows.Clear();
            string wanted = search.Trim().ToLowerInvariant();
            bool ready = stock != null;
            bar.gameObject.SetActive(ready);
            noBar.gameObject.SetActive(!ready);
            var all = !ready ? Array.Empty<ShopItem>() : Goods(tab, sub);
            if (ready && wanted != "") all = order.Where(item => $"{item.name}\n{item.internalId}".ToLowerInvariant().Contains(wanted)).ToArray();
            goods = all.Where(server.Offered).ToArray();
            if (!goods.Contains(pinned)) pinned = null;
            string[] ids = { "recommand", "kartBody", "character", "package", "equip", "useful" }, names = { "推荐", "卡丁车", "角色", "礼包", "装备", "使用" };
            for (int i = 0; i < ids.Length; i++)
            {
                string id = ids[i], name = names[i];
                var one = stock?.shopTabs.FirstOrDefault(t => t.id == id);
                bool any = one != null && Goods(id, "").Length > 0;
                Choice("tab:" + id, name, "shop-tab", 730 + i * 69.17f, 170, 71, 30, ready && wanted == "" && id == tab, ready && !any, new[] { 0x8792a7, 0x1088c7, 0x2a3750, 0x2a3750 }, () =>
                {
                    if (!ready) return;
                    if (!any) { News(name + "暂未开放"); return; }
                    if (id == tab && search == "") return;
                    var parts = one.subTabs ?? Array.Empty<ShopSubTab>();
                    (tab, sub, line) = (id, !string.IsNullOrEmpty(one.allSubTab) || parts.Length == 0 ? "" : parts.Any(p => p.id == one.defaultSubTab) ? one.defaultSubTab : parts[0].id, 0);
                    ClearFind();
                    Fill();
                });
            }
            if (ready && wanted != "")
            {
                string found = $"搜索结果 {goods.Length:N0}";
                float width = (found.Sum(c => c < 0x2e80 ? 9 : 16) + 14) / 1.2f;
                Choice("sub:search", found, "shop-sub", 730, 200, width, 31, true, false, subInks, () => { ClearFind(); ShowFinder(false); Fill(); });
            }
            else if (ready)
            {
                var shown = stock.shopTabs.First(t => t.id == tab);
                var parts = (shown.subTabs ?? Array.Empty<ShopSubTab>()).Select(s => (s.id, s.name)).ToList();
                if (parts.Count > 0 && !string.IsNullOrEmpty(shown.allSubTab)) parts.Insert(0, ("", shown.allSubTab));
                for (int i = 0; i < parts.Count; i++)
                {
                    var (id, name) = parts[i];
                    bool any = id == "" || Goods(tab, id).Length > 0;
                    Choice("sub:" + id, name, "shop-sub", i == 0 ? 730 : 728.33f + i * 70, 200, 71, 31, id == sub, !any, subInks, () => { if (!any || id == sub) return; (sub, line) = (id, 0); Fill(); });
                }
            }
            Shelve();
        }

        static readonly int[] subInks = { 0x1e1e1e, 0xffffff, 0, 0xffffff };

        /// <summary>A tab, with its colours at rest, under the mouse, pressed and chosen.</summary>
        void Choice(string id, string name, string look, float x, float y, float width, float height, bool on, bool empty, int[] inks, Action pressed)
        {
            rows.Add(new Spot { name = id, at = new Rect(x, y, width - 0.2f, look == "shop-tab" ? 30 : 30.8f), press = pressed, off = empty, stepped = !on });
            Component button;
            if (on)
            {
                ShopUi.Frame(tabRow, look + "-on", x, y, width, height, 6, 6, 6, 6);
                var press = WebUi.Press(tabRow, name, x, y, width, height, pressed);
                var words = WebUi.Say(press, name, 0, look == "shop-sub" ? 0.46f : 0, width, height, 13.33f, inks[3], TextAnchor.MiddleCenter);
                press.gameObject.AddComponent<Hover>().over = inside => words.color = WebUi.Hex(inks[inside ? 1 : 3]);
                press.gameObject.AddComponent<Hold>().held = held => { if (held) words.color = WebUi.Hex(inks[2]); };
                button = press;
            }
            else
            {
                var skin = Skin.Make(tabRow, name, look, Mathf.Floor(x), y, 72, height, pressed).Say(name, 13.33f, x - Mathf.Floor(x) - 0.58f, look == "shop-sub" ? 0.46f : 0, inks);
                if (empty) skin.Faint();
                button = skin;
            }
            if (look == "shop-sub") Titled.Add(button, menus.Safe, () => empty ? name + "（暂无道具）" : name);
        }

        void Scroll(int to)
        {
            to = Mathf.Clamp(to, 0, Lines - 1);
            if (to == line) return;
            line = to;
            Shelve();
        }

        int Lines => Mathf.Max(1, (goods.Length + 2) / 3 - 2);

        void BuildBar()
        {
            noBar = WebUi.Fill(page, 1335, 245, 6, 489, WebUi.Hex(0xd2dae7)).rectTransform;  // its line is in the picture of the page
            bar = WebUi.Press(page, "Track", 1333.33f, 245.83f, 10, BarHeight, () => { });
            bar.gameObject.AddComponent<Hold>().held = held => { if (held) Scroll(line + (ShopUi.Pointer(page).y < 245.83f - thumb.rectTransform.anchoredPosition.y ? -3 : 3)); };
            thumb = Thumb.Make(bar, 10, 25, 1 / 1.2f);
            var hold = thumb.gameObject.AddComponent<Thumb>();
            int from = 0;
            hold.face = thumb;
            hold.taken = () => from = line;
            hold.dragged = by => { float space = BarHeight - thumb.rectTransform.sizeDelta.y; if (Lines > 1 && space > 0) Scroll(Mathf.RoundToInt(from + by / space * (Lines - 1))); };
        }

        /// <summary>The nine cards in sight.</summary>
        void Shelve()
        {
            Hide();
            (told, relight) = (null, null);
            cells.Clear();
            if (hovered) active = null;  // the card that is now under the mouse tells of itself
            for (int i = shelfBox.childCount; i-- > 0;) UnityEngine.Object.Destroy(shelfBox.GetChild(i).gameObject);
            line = Mathf.Clamp(line, 0, Lines - 1);
            float height = Mathf.Min(BarHeight, Mathf.Max(20.83f, BarHeight * 3 / (Lines + 2)));
            thumb.rectTransform.sizeDelta = new Vector2(10, height);
            thumb.rectTransform.anchoredPosition = new Vector2(0, Lines > 1 ? -(BarHeight - height) * line / (Lines - 1) : 0);
            if (goods.Length == 0) Status();
            for (int i = 0; i < 9 && line * 3 + i < goods.Length; i++) Card(goods[line * 3 + i], CardsX + i % 3 * CardStepX, CardsY + i / 3 * CardStepY);
            if (!dialog && focus != null && focus != "field" && Focused == null)
                // A tab that is gone hands the focus to the chosen one, a card that is gone keeps it from all.
                focus = focus.StartsWith("sub:") ? rows.FirstOrDefault(one => !one.stepped && one.name.StartsWith("sub:"))?.name : focus.StartsWith("tab:") ? focus : null;
            Activate(active);
            Ring();
            shelfBox.Sharpen();
            tabRow.Sharpen();
        }

        /// <summary>A card is pointed at, or the keyboard is on it.</summary>
        void Activate(ShopItem item)
        {
            active = item;
            relight?.Invoke();
            var shown = pinned ?? active;
            if (shown != null && shown == told && tip) return;
            Hide();
            told = shown;
            int at = shown == null || dialog ? -1 : Array.IndexOf(goods, shown) - line * 3;
            if (at is >= 0 and < 9) Describe(shown, CardsX + at % 3 * CardStepX, CardsY + at / 3 * CardStepY);
        }

        /// <summary>Reading, failed or nothing there, in place of the goods.</summary>
        void Status()
        {
            string text = lost ?? (stock == null ? "正在加载商城…" : search.Trim() != "" ? "没有找到符合条件的道具，请换个名称试试。" : "暂无道具。");
            WebUi.Say(shelfBox, text, 729, stock != null ? 480.8f : lost != null ? 459 : 501, 614, 17, 13.33f, 0xdfe6f0, TextAnchor.MiddleCenter);
            if (lost != null)
            {
                Skin.Make(shelfBox, "重试", "shop-ok", 981.1f, 497.3f, 112, 37, LoadShop).Say("重试", 10, 0, 0, 0xffffff);
                cells.Add(At("again", 981.6f, 498.4f, 110, 35, LoadShop));
            }
            else if (stock == null) WebUi.Middle(WebUi.Draw(shelfBox, "ui/shop-spinner", 1021, 448, 30, 30).rectTransform).gameObject.AddComponent<Spin>();
        }

        sealed class Spin : MonoBehaviour { void Update() => transform.Rotate(0, 0, -360 * Time.deltaTime); }

        // ---- a card

        bool Forever(ShopItem item) => !item.isAdditional && server.Own(item.category, item.itemId) is { expiresAt: 0 };

        void Card(ShopItem item, float x, float y)
        {
            var offer = item.Shown;
            bool forever = Forever(item);
            var card = WebUi.Draw(shelfBox, "ui/shop-card-" + offer.currency, x, y, 193, 163);
            var face = WebUi.Press(card.transform, item.name, 0, 0, 193, 163, Once(() => TryOn(item)));
            WebUi.Say(card.transform, item.name, 5.33f, 10.33f, 181.67f, 17, 13.33f, Navy, TextAnchor.MiddleCenter).Short();
            float width = 150, height = 95.83f, small = item.kind == "kart" ? 0.82f : 1;
            if (!ItemPicture.Square(card.transform, 21.17f + width * (1 - small) / 2, 33.83f + height * (1 - small) / 2, width * small, height * small, width * small, item.category, item.itemId, item.kind))
                WebUi.Say(card.transform, Kind(item), 21.17f, 114.8f, width, 13, 10, 0x7c8aa0, TextAnchor.MiddleCenter).Plain();
            Mark(card.transform, item, offer);
            var price = WebUi.Box("Price", card.transform, 0, 0, 193, 163);
            Price(price, offer);
            var acts = WebUi.Box("Acts", card.transform, 0, 0, 193, 163);
            var buy = Skin.Make(acts, "兑换", "shop-buy", 6, 128, 90, 30, Once(() => ShowBuying(item)));
            if (buy.Off = forever) Titled.Add(buy, menus.Safe, () => "已永久拥有");
            var give = Skin.Make(acts, "赠送", "shop-gift", 96, 128, 90, 30, Once(() => OpenGift(item, offer)));
            if (give.Off = item.offers.All(one => one.currency != "coupon")) Titled.Add(give, menus.Safe, () => "赠送功能仅可使用付费电池。");
            Titled.Add(face, menus.Safe, () => string.Join("\n", Ordered(item).Select(one => OfferLine(one, item)).Prepend(item.name)));
            if (tried.TryGetValue(item.category, out var worn) && worn == item) WebUi.Draw(card.transform, "ui/shop-check", 157, 32, 36, 34);
            bool on = false, held = false;
            void Show()
            {
                bool lit = on || Keyed == item || (pinned ?? active) == item;
                card.texture = WebUi.Picture($"ui/shop-card-{offer.currency}{(forever ? lit ? "-owned-over" : "-owned" : held ? "-down" : lit ? "-over" : "")}");
                price.gameObject.SetActive(!lit);
                acts.gameObject.SetActive(lit);
            }
            void Pin() { pinned = pinned == item ? null : item; Activate(pinned ?? active); }
            string key = $"{item.category}:{item.itemId}";
            void Place(string part, float left, float top, float wide, float high, Action press, bool off = false) =>
                cells.Add(new Spot { name = part + key, at = new Rect(x + left, y + top, wide, high), press = press, item = item, off = off });
            Place("card:", 0.33f, 0.5f, 191.7f, 161.7f, () => TryOn(item));
            Place("buy:", 7, 128.8f, 88.3f, 28.3f, () => ShowBuying(item), forever);
            Place("give:", 97, 128.8f, 88.3f, 28.3f, () => OpenGift(item, offer), give.Off);
            if (item.kind == "kart" && offer.currency == "coupon")
            {
                Skin.Make(card.transform, "道具详情", "shop-i", 166, 10, 17, 17, Pin);
                Place("i:", 167, 11.3f, 15, 15, Pin);
            }
            card.gameObject.AddComponent<Hover>().over = inside =>
            {
                on = inside;
                if (inside) { hovered = true; Activate(item); }
                else if (active == item && Keyed != item) Activate(null);
                Show();
            };
            face.gameObject.AddComponent<Hold>().held = to => { held = to; Show(); };
            relight += Show;
            Show();
        }

        static Text Figure(Transform parent, string text, float x, float y, float width, float px, int color, TextAnchor anchor = TextAnchor.MiddleCenter)
        {
            var label = WebUi.Say(parent, text, x, y, width, px * 1.25f, px, color, anchor);
            var letters = label.gameObject.AddComponent<Lettering>();
            letters.step = 1.25f;
            return label;
        }

        static void Price(RectTransform row, Offer offer)
        {
            if (offer.originalPrice <= offer.price) { Figure(row, offer.price.ToString(), 72.19f, 132.2f, 46.67f, 13.33f, 0xffffff); return; }
            Figure(row, offer.originalPrice.ToString(), 62, 133, 58.33f, 13.33f, 0xcbcbcb);
            WebUi.Draw(row, "ui/mark-arrow", 62, 138, 58.33f, 11.67f);
            Figure(row, offer.price.ToString(), 124.3f, 134.4f, 46.67f, 13.33f, 0xff684f, TextAnchor.MiddleLeft).GetComponent<Lettering>().edge = WebUi.Hex(0x7c200b);
        }

        /// <summary>The card's one mark (cardMark): two pictures side by side that take turns.</summary>
        static void Mark(Transform card, ShopItem item, Offer offer)
        {
            bool Has(string mark) => item.marks?.Contains(mark) == true;
            if (offer.originalPrice <= offer.price) offer = item.offers.FirstOrDefault(other => other.originalPrice > other.price);
            if (Has("discount") && offer != null)
            {
                int percent = offer.discountPercent > 0 ? offer.discountPercent : (int)Math.Round(100 - 100.0 * offer.price / offer.originalPrice);
                string label = string.IsNullOrEmpty(offer.discountLabel) ? $"{Mathf.Round(100 - percent) / 10f:0.#}折" : offer.discountLabel;
                float width = label.Length > 2 ? 70.83f : 55.83f;
                WebUi.Draw(card, $"ui/mark-discount{(percent >= 60 ? 60 : percent >= 30 ? 30 : 10)}{(label.Length > 2 ? "-long" : "")}", -4.67f, 33, width, 26.67f).gameObject.AddComponent<Blink>();
                WebUi.Say(card, label, -5.5f, 36.6f, width - 19.17f, 17, 13.33f, 0xffffff, TextAnchor.MiddleCenter).gameObject.AddComponent<Crisp>().step = 1.67f;
                return;
            }
            foreach (var (mark, width, height) in new[] { ("new", 33.33f, 25), ("hot", 30, 28.33f), ("limited", 28.33f, 28.33f) })
            {
                if (!Has(mark)) continue;
                WebUi.Draw(card, "ui/mark-" + mark, 7, 35.5f, width, height).gameObject.AddComponent<Blink>();
                return;
            }
        }

        sealed class Blink : MonoBehaviour
        {
            void Update() => GetComponent<RawImage>().uvRect = new Rect(Time.time % 0.8f < 0.4f ? 0 : 0.5f, 0, 0.5f, 1);
        }

        // ---- words

        static string Term(Offer offer, ShopItem item) => Term(offer.days, offer.count, item?.isAdditional == true);
        static string Term(int days, int count, bool counted = false)
        {
            string time = days == 0 ? "永久" : $"{days}天";
            return count > 1 || counted ? days == 0 ? $"{count}个" : $"{count}个·{time}" : time;
        }

        static string Coin(string currency) => currency switch { "coupon" => "点券", "lucci" => "金币", _ => "K币" };
        static string OfferLine(Offer offer, ShopItem item) => GameLanguage.Index == 0
            ? $"{Term(offer, item)} {offer.price:N0}{Coin(offer.currency)}"
            : $"{GameLanguage.Translate(Term(offer, item))} {offer.price:N0} {GameLanguage.Translate(Coin(offer.currency))}";
        static string Moment(long ms) => DateTimeOffset.FromUnixTimeMilliseconds(ms).LocalDateTime.ToString("yyyy-MM-dd HH:mm");

        static string Left(long expiresAt)
        {
            long left = expiresAt - Now;
            return left <= 0 ? "已过期" : left >= 86400000 ? $"剩余 {left / 86400000} 天" : left >= 3600000 ? $"剩余 {left / 3600000} 小时" : $"剩余 {Math.Max(1, (left + 59999) / 60000)} 分钟";
        }

        static readonly Dictionary<string, string> kindNames = new()
        {
            ["kart"] = "卡丁车", ["character"] = "角色", ["pet"] = "宠物", ["flyingPet"] = "飞行宠物", ["balloon"] = "气球", ["headBand"] = "头饰", ["goggle"] = "眼镜", ["handGearL"] = "手套",
            ["color"] = "喷漆", ["dye"] = "染色", ["aura"] = "光环", ["skidMark"] = "轨迹", ["plate"] = "车牌", ["uniform"] = "服装", ["decal"] = "贴花", ["ridColor"] = "车手颜色", ["slotBg"] = "车手栏背景",
            ["headPhone"] = "耳机", ["rpLucciBonus"] = "经验金币加成卡", ["goItemSkinCard"] = "道具皮肤卡", ["tachometer"] = "仪表盘",
        };
        static readonly string[] engines = { null, "PRO引擎以下", "SR引擎", "Z7引擎", "HT引擎", "HT+引擎", "JIU引擎", "X引擎", "V1引擎", "迅引擎" };

        static string Kind(ShopItem item)
        {
            if (item.kind != "kart") return kindNames.TryGetValue(item.kind ?? "", out string name) ? name : "道具";
            string kind = item.kartType == 1 ? "道具车" : item.kartType == 2 ? "竞速车" : "卡丁车";
            return item.engineGrade is > 0 and < 10 ? $"{kind} · {engines[item.engineGrade]}" : kind;
        }

        string Ownership(ShopItem item)
        {
            var own = server.Own(item.category, item.itemId);
            if (own == null || own.expiresAt > 0 && own.expiresAt <= Now) return null;
            if (item.isAdditional && own.quantity > 0) return $"已拥有 {own.quantity:N0}个" + (own.expiresAt > 0 ? "·" + GameLanguage.Translate(Left(own.expiresAt)) : "");
            return own.expiresAt > 0 ? Left(own.expiresAt) : "已永久拥有";
        }

        static Offer[] Ordered(ShopItem item) => item.offers.OrderBy(offer => Array.IndexOf(money, offer.currency)).ThenBy(offer => offer.days == 0 ? int.MaxValue : offer.days)
            .ThenBy(offer => offer.count).ThenBy(offer => offer.price).ToArray();

        // ---- what a card has to tell (shopCardTip)

        void Describe(ShopItem item, float cardX, float cardY)
        {
            Hide();
            const float line = 12.5f;
            tip = WebUi.Box("Tip", page, 0, 0, 252, 222);
            var frame = ShopUi.Frame(tip, "shop-tip", 0, 0, 252, 222, 126, 137, 125, 12);
            frame.raycastTarget = false;
            WebUi.Say(tip, item.name, 0.33f, 6.1f, 250, line, 10, 0xffffff, TextAnchor.MiddleCenter).Plain(true).Short();
            ItemPicture.Square(tip, 10.1f, 28.2f, 104.17f, 104.17f, 104.17f, item.category, item.itemId, item.kind, ItemPicture.Seen.InTip);
            var offers = WebUi.Say(tip, string.Join("\n", Ordered(item).Select(one => OfferLine(one, item) + (one.minExp > 0 ? $"（需要经验 {one.minExp:N0}）" : ""))), 122.83f, 50.5f, 124.5f, 1, 10, 0xffffff, TextAnchor.UpperLeft);
            float y = Mathf.Max(140.5f, 48.3f + offers.Wrapped(line) + 9.67f) + 0.5f;
            void Part(string text, int color, bool heavy)
            {
                if (string.IsNullOrEmpty(text)) return;
                var words = WebUi.Say(tip, text, 10.3f, heavy ? y - 0.55f : y + 1.17f, 229.2f, 1, 10, color, TextAnchor.UpperLeft);
                y += (heavy ? words : words.Plain(true)).Wrapped(line) + 4.17f;
            }
            Part(GameLanguage.Translate(item.desc ?? "").Replace("|", "\n"), 0xc8c8c8, false);
            y += 4.17f;
            Part(Kind(item), 0xffff00, false);
            Part(Ownership(item), 0x8be28b, true);
            tip.Sharpen();
            float height = Mathf.Max(y - 4.67f + 10, 150);
            frame.rectTransform.sizeDelta = new Vector2(252, height + 1);
            float x = cardX + 0.33f - 255;
            if (x < 3.3f) x = cardX + 0.33f + 191.67f + 5;
            tip.anchoredPosition = new Vector2(x - 0.33f, -(Mathf.Max(41.67f, Mathf.Min(cardY + 0.5f, 830.7f - height)) - 0.5f));
        }

        // ---- trying on

        void TryOn(ShopItem item)
        {
            if (tried.TryGetValue(item.category, out var worn) && worn == item) tried.Remove(item.category);
            else if (!shownOnDriver.Contains(item.category) && !RiderWear.Has(item.category, item.itemId) || item.category == Server.KartSlot && Content.Kart(item.itemId) == null || item.category == 1 && Content.Rider(item.itemId, 0) == null)
            {
                News("该道具暂时无法试穿预览");
                return;
            }
            else tried[item.category] = item;
            Wear(item.category == RiderWear.UniformSlot);
            Shelve();
        }

        void Wear(bool tryingUniform = false)
        {
            var now = Dressed;
            var next = tried.Values.Aggregate(now, (outfit, item) => outfit.With(item.category, item.itemId));
            if (tryingUniform && tried.ContainsKey(RiderWear.UniformSlot))
            {
                next = PreviewUniform(next, out string notice);
                if (notice != null) News(notice);
            }
            if (next.Equals(trial ?? now)) return;
            trial = tried.Count > 0 ? next : null;
            Redress();
        }

        /// <summary>The camera's way to its place when the shop opens (camIntroAni).</summary>
        sealed class StageIntro : MonoBehaviour
        {
            static readonly Vector3[] keys = { new(-285.7f, -14.3f, 1.094f), new(-174.3f, -14.3f, 1.094f), new(0, 0, 1) };
            RectTransform rect;
            Vector2 place;
            float since = -1;

            void Update()
            {
                if (!rect)
                {
                    rect = (RectTransform)transform;
                    rect.pivot = new Vector2(0.5f, 0.4f);
                    place = rect.anchoredPosition += new Vector2(rect.sizeDelta.x * 0.5f, -rect.sizeDelta.y * 0.6f);
                }
                if (since < 0) since = Time.time;
                float at = Mathf.Min(2, Time.time - since);
                var now = Vector3.Lerp(keys[(int)Mathf.Min(at, 1)], keys[(int)Mathf.Min(at, 1) + 1], at < 1 ? at : at - 1);
                rect.anchoredPosition = place + (Vector2)now;
                rect.localScale = new Vector3(now.z, now.z, 1);
                if (at >= 2) Destroy(this);
            }
        }

        // ---- search

        void ShowFinder(bool open)
        {
            for (int i = finder.childCount; i-- > 0;) UnityEngine.Object.Destroy(finder.GetChild(i).gameObject);
            findField = null;
            void Search()
            {
                if (!open) ShowFinder(true);
                else if (findField.text.Trim() != "") Look();
                else { ClearFind(); ShowFinder(false); Fill(); }
            }
            Skin.Make(finder, "Search", "shop-search", 1295, 200, 53, 22, Search);
            finds.Clear();
            finds.Add(At("search", 1296.7f, 201.7f, 50, 18.3f, Search));
            if (!open) return;
            finds.Add(At("field", 1221, 219, 127, 21, () => { }));
            WebUi.Draw(finder, "ui/shop-field", 1221, 219, 127, 21).raycastTarget = true;
            var field = findField = WebUi.Type(finder, "搜索商品", 1220.7f, 219.3f, 126, 18.33f, 10, Navy, limit: 10);
            // Unity sets these letters itself; they stand as high as the browser's.
            var letters = field.textComponent.Plain();
            letters.rectTransform.anchoredPosition -= new Vector2(0, (0.36f - (letters.font.ascent - letters.font.lineHeight / 2f) / letters.font.fontSize) * letters.fontSize);
            field.text = search;
            var hint = WebUi.Draw(finder, "ui/shop-hint", 1150, 184, 127, 35);
            hint.gameObject.SetActive(false);
            var typed = finder.gameObject.GetComponent<Typing>() ?? finder.gameObject.AddComponent<Typing>();
            (typed.field, typed.hint, typed.settled) = (field, hint.gameObject, Look);
            field.onSubmit.AddListener(_ => Look());
            if (Application.isBatchMode) return;
            field.Select();
            Focus("field");
        }

        /// <summary>Searches when nothing was typed for 0.15 s, and shows the balloon over an empty field. The letters stand on whole pixels.</summary>
        sealed class Typing : MonoBehaviour
        {
            public InputField field;
            public GameObject hint;
            public Action settled;
            string seen;
            float since;

            void Update()
            {
                if (!field) return;
                if (hint) hint.SetActive(field.isFocused && field.text == "");
                if (seen != field.text)
                {
                    (seen, since) = (field.text, Time.unscaledTime);
                    field.textComponent.material = seen.Any(one => one is >= '一' and <= '鿿') ? WebInk.Material : null;  // only the Chinese letters are thinner than the browser's
                }
                else if (since > 0 && Time.unscaledTime - since > 0.15f) { since = 0; settled(); }
            }

            void LateUpdate()
            {
                var letters = field.textComponent;
                if (letters.cachedTextGenerator.verts is not { Count: > 0 } corners) return;
                var at = letters.transform.TransformPoint(corners[0].position / letters.pixelsPerUnit);
                letters.transform.position += new Vector3(Mathf.Round(at.x) - at.x, Mathf.Round(at.y) - at.y);
            }
        }

        void Look()
        {
            if (!findField || findField.text == search || stock == null) return;
            (search, line) = (findField.text, 0);
            Fill();
        }

        void ClearFind() { search = ""; if (findField) findField.text = ""; line = 0; }

        // ---- free coupons

        static string Given(long coupon, long lucci, long koin)
        {
            string given = string.Join(GameLanguage.Translate("、"), new[] { (coupon, "点券"), (lucci, "金币"), (koin, "K币") }.Where(one => one.Item1 > 0).Select(one => $"{one.Item1:N0} {GameLanguage.Translate(one.Item2)}"));
            return given == "" ? "0 点券" : given;
        }

        private protected override async void ClaimFree()
        {
            if (claiming) return;
            var (mine, button) = (page, freeButton);
            claiming = true;
            button.Off = true;
            try
            {
                var claim = await server.TakeFreeCoupons(Guid.NewGuid().ToString());
                if (page != mine) return;
                News(claim.duplicate ? "本次领取已经到账。" : "已获得 " + Given(claim.granted.coupon, claim.granted.lucci, claim.granted.koin));
                Count();
            }
            catch (ServerException refused)
            {
                if (refused.EndsLogin) { home(); Tell(refused.Message); }
                else if (page == mine)
                {
                    News(ShopWords(refused));
                    if (refused.Code == "SHOP_CLAIM_CLOSED") button.gameObject.SetActive(false);
                }
            }
            finally { claiming = false; if (button) button.Off = false; }
        }

        // ---- buying (shop-buy-dialog.ts)

        /// <summary>The kinds of batteries as "活动 1,200 / 付费 300", after a price is paid too.</summary>
        static string Kinds(Batteries held, long price = 0, bool gift = false) => held == null ? ""
            : $"活动 {(gift ? held.activity : Math.Max(0, held.activity - price)):N0} / 付费 {held.paid - (gift ? price : Math.Max(price - held.activity, 0)):N0}";

        /// <summary>Services from before the batteries do not tell them.</summary>
        Batteries Held => server.Me.batteries is { } held && held.paid + held.activity == server.Me.wallet.coupon ? held : null;

        /// <summary>Why an offer cannot be taken, or null.</summary>
        string Blocked(ShopItem item, Offer offer) => Forever(item) ? "已永久拥有该道具，无需重复兑换" : offer.minExp > server.Me.progress.exp ? $"经验不足，需要经验 {offer.minExp:N0}"
            : Amount(offer.currency) < offer.price ? Coin(offer.currency) + "不足" : null;

        /// <summary>The mouse was pressed in the buying window.</summary>
        Action<Vector2> pressedInWindow;

        void ShowBuying(ShopItem item)
        {
            var combo = new Rect(805, 393.3f, 190, 21.7f);
            pinned = null;
            hovered = true;
            Activate(null);
            var offers = Ordered(item);
            var free = offers.Where(one => Blocked(item, one) == null).OrderBy(one => one.price).ToArray();
            var offer = free.FirstOrDefault(one => one.currency == item.Shown.currency) ?? free.FirstOrDefault() ?? item.offers.Where(one => one.currency == item.Shown.currency).OrderBy(one => one.price).First();
            var requests = new Dictionary<string, string>();  // pressing again after a failure repeats the same request
            string phase = "choose", message = "";
            bool retry = false, stale = false, listed = false;
            int marked = 0;
            float since = Time.unscaledTime;
            var before = server.Own(item.category, item.itemId);
            Purchase bought = null;
            RectTransform inside = null, list = null;
            long mine = 0;
            Batteries held = null;
            var over = Over();
            WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, 160 / 255f), true);
            UiKit.Clickable(over.GetChild(0).GetComponent<Image>(), Click(Leave));
            WebUi.Draw(over, "ui/shop-box.png", 580, 254, 440, 391, false).raycastTarget = true;
            ItemPicture.Square(over, 605, 300.83f, 183.33f, 125, 183.33f, item.category, item.itemId, item.kind, ItemPicture.Seen.InWindow);
            WebUi.Say(over, item.name, 813.33f, 334, 173.33f, 17, 13.33f, Navy).Short();
            WebUi.Fill(over, 588, 632, 424, 1, WebUi.Hex(0xc1c2c3));
            escape = () => { if (listed) { Unlist(); Focus("combo"); } else Leave(); };
            windowKeys = Hear;
            pressedInWindow = at => { if (listed && !combo.Contains(at) && !new Rect(804, 414, 192, offers.Length * 18.33f + 13.33f).Contains(at)) Unlist(); };
            Paint();
            ToAnswer();

            // The rest of the click that opened the window is not one in it.
            bool Early() => Time.unscaledTime - since < 0.5f;
            Action Click(Action done) => () => { if (!Early()) done(); };
            bool Choosing() => phase is "choose" or "error";
            void ToAnswer() => Focus(inWindow[0].off ? "no" : "ok");
            void Unlist() { listed = false; if (list) UnityEngine.Object.Destroy(list.gameObject); }
            void Take(Offer one) { if (one == offer) return; (offer, phase, message, retry, stale) = (one, "choose", "", false, false); Paint(); }
            void Choose(Offer one) { Unlist(); Take(one); Focus("combo"); }

            void Hear(Key key)
            {
                int by = key == Key.UpArrow ? -1 : key == Key.DownArrow ? 1 : 0;
                if (key == Key.Tab) Step();
                else if (key is Key.Enter or Key.NumpadEnter) { if (focus is "no" or "x") Leave(); else if (listed) Choose(offers[marked]); else Confirm(); }
                else if (key == Key.Space) { if (focus != null) Focused?.press(); }
                else if (by == 0 || focus != "combo" || !Choosing() || Early()) return;
                else if (!listed) Take(offers[Mathf.Clamp(Array.IndexOf(offers, offer) + by, 0, offers.Length - 1)]);
                else Point(marked + by);
            }

            void Leave()
            {
                if (phase == "busy") return;
                (escape, windowKeys, pressedInWindow) = (null, null, null);
                inWindow.Clear();
                Shut();
                Shelve();
                if (stale) LoadShop();
                else if (phase == "error") Recount();
                // The browser cannot go back to the card's own button, which is hidden by now.
                Focus(Forever(item) ? $"card:{item.category}:{item.itemId}" : null);
            }

            void Paint()
            {
                if (inside) UnityEngine.Object.Destroy(inside.gameObject);
                inside = WebUi.Box("Inside", over, 0, 0, 1600, 900);
                bool choose = phase is "choose" or "error", batteries = offer.currency == "coupon";
                if (bought == null) (mine, held) = (Amount(offer.currency), batteries ? Held : null);
                long rest = bought == null ? mine - offer.price : Amount(offer.currency);
                string reason = phase == "success" ? null : Blocked(item, offer), coin = batteries ? "电池" : Coin(offer.currency);
                Action open = Click(() => { if (listed) Unlist(); else List(); });
                var price = Skin.Make(inside, "价格", "shop-combo", 804, 392, 192, 24, open);
                price.Off = !choose;
                WebUi.Say(price.transform, OfferLine(offer, item), 7.7f, 1.17f, 160, 17, 11.67f, Navy).Plain().Short();
                void Row(string name, long amount, string kinds, float y, bool red)
                {
                    WebUi.Say(inside, name, 615.8f, y, 83, 17, 13.33f, Grey);
                    WebUi.Say(inside, kinds, 685, y + 0.17f, 192, 17, 11.67f, Grey);
                    WebUi.Say(inside, amount.ToString("N0"), 855.83f, y, 100, 17, 13.33f, red ? 0xff4545 : Navy, TextAnchor.MiddleRight);
                    WebUi.Say(inside, batteries ? "个" : coin, 961.7f, y, 30, 17, 13.33f, Navy);
                }
                Row("我的" + coin, mine, batteries ? Kinds(held) : "", 440.7f, false);
                Row("剩余" + coin, rest, !batteries ? "" : bought != null ? Kinds(Held) : Kinds(held, offer.price), 465.7f, rest < 0);
                bool rented = before is { expiresAt: > 0 } && !item.isAdditional;
                string note = phase == "success"
                    ? rented ? bought.item.expiresAt == 0 ? $"{item.name} 已变为永久。" : $"已续期 {item.name}，到期 {Moment(bought.item.expiresAt)}。" : $"已获得 {item.name}（{GameLanguage.Translate(Term(offer, item))}）。"
                    : reason != null ? Forever(item) ? reason + "。" : GameLanguage.Translate(reason) + "，无法兑换。"
                    : rented ? $"当前{GameLanguage.Translate(Left(before.expiresAt))}，兑换后{(offer.days == 0 ? "变为永久" : "到期 " + Moment(Math.Max(Now, before.expiresAt) + offer.days * 86400000L))}。\n适当娱乐，理性消费。"
                    : "要兑换所选道具吗？\n兑换后道具将放入车库。适当娱乐，理性消费。";
                WebUi.Say(inside, note, 614.2f, 500.2f, 392, 40, 11.67f, reason != null ? 0xe0452b : Blue, TextAnchor.UpperLeft).Wrapped(14.58f);
                if (message != "") WebUi.Say(inside, message, 614.2f, 537.7f, 392, 30, 11.67f, phase == "error" ? 0xe0452b : phase == "success" ? 0x1a7f37 : Blue, TextAnchor.UpperLeft).Wrapped(14.58f);
                else if (batteries)
                {
                    WebUi.Say(inside, "*", 604.2f, 538.15f, 10, 17, 11.67f, Blue);
                    WebUi.Say(inside, "优先使用活动电池。", 614.2f, 536.5f, 390, 17, 11.67f, Blue);
                }
                var ok = Skin.Make(inside, "确定", "shop-ok", 682, 583, 112, 37, Click(Confirm));
                ok.Say(phase == "busy" ? "请稍候…" : phase == "error" && retry && !stale && reason == null ? "重试" : "确定", 13.33f, -0.5f, 0.17f, 0xffffff, 0xffffff, 0x183768, 0xdcdcdc);
                ok.Off = phase != "success" && (phase == "busy" || stale || reason != null);
                if (phase != "success") Skin.Make(inside, "取消", "shop-cancel", 807, 583, 112, 37, Click(Leave)).Off = phase == "busy";
                Skin.Make(inside, "Close", "shop-close", 987, 262, 24, 24, Click(Leave)).Off = phase == "busy";
                inWindow.Clear();
                inWindow.AddRange(new[] { At("ok", 682.5f, 584.2f, 110, 35, Click(Confirm)), At("no", 807.5f, 584.2f, 110, 35, Click(Leave)), At("combo", combo.x, combo.y, combo.width, combo.height, open), At("away", 0, 0, 0, 0, () => { }), At("x", 988.3f, 263.3f, 21.7f, 21.7f, Click(Leave)) });
                (inWindow[0].off, inWindow[1].off, inWindow[2].off, inWindow[4].off) = (ok.Off, phase is "busy" or "success", !choose, phase == "busy");
                (inWindow[3].way, inWindow[4].way) = (1, -1);  // forwards the browser leaves the window for a moment instead of coming to the cross
                over.Sharpen();
                Ring();
            }

            void Point(int row)
            {
                marked = Mathf.Clamp(row, 0, offers.Length - 1);
                for (int i = 0; i < offers.Length; i++) list.Find("Mark " + i).gameObject.SetActive(i == marked);
            }

            void List()
            {
                listed = true;
                list = ShopUi.Frame(over, "shop-list", 804, 414, 192, offers.Length * 18.33f + 13.33f, 6, 6, 6, 8).rectTransform;
                for (int i = 0; i < offers.Length; i++)
                {
                    var one = offers[i];
                    float y = 5.83f + i * 18.33f;
                    int at = i;
                    WebUi.Draw(list, "ui/shop-list-on", 5, y - 0.5f, 182, 20).name = "Mark " + i;
                    var row = WebUi.Press(list, OfferLine(one, item), 5.83f, y, 180, 18.33f, () => Choose(one));
                    row.gameObject.AddComponent<Hover>().over = on => { if (on) Point(at); };
                    Titled.Add(row, menus.Safe, () => Blocked(item, one));
                    WebUi.Say(row, OfferLine(one, item) + (one.minExp > 0 ? $"（需要经验 {one.minExp:N0}）" : ""), 5.17f, 0.15f, 175, 18.33f, 10.83f, Blocked(item, one) == null ? 0x3c3c3c : 0xc0392b, TextAnchor.MiddleCenter).Plain();
                }
                list.Sharpen();
                Point(Array.IndexOf(offers, offer));
            }

            async void Confirm()
            {
                if (phase == "success") { Leave(); return; }
                if (phase == "busy" || stale || Blocked(item, offer) != null) return;
                Unlist();
                (phase, message) = ("busy", "正在兑换…");
                Paint();
                if (!requests.TryGetValue(offer.offerId, out string request)) requests[offer.offerId] = request = Guid.NewGuid().ToString();
                try { bought = await server.Buy(offer, request); }
                catch (ServerException refused)
                {
                    if (refused.EndsLogin) { home(); Tell(refused.Message); return; }
                    if (!refused.Retry) requests.Remove(offer.offerId);
                    if (!over) return;
                    (phase, retry, stale) = ("error", refused.Retry, refused.Code is "VEHICLE_DISABLED" or "OFFER_NOT_FOUND" or "PRICE_CHANGED");
                    message = refused.Code == "INSUFFICIENT_FUNDS" ? GameLanguage.Translate(Coin(offer.currency)) + "不足，无法兑换该道具。" : refused.Code == "EXP_REQUIRED" && offer.minExp > 0 ? $"经验不足，需要经验 {offer.minExp:N0}。"
                        : refused.Retry && refused.Code != "TOO_MANY_ATTEMPTS" ? ShopWords(refused) + "重试不会重复扣费。" : ShopWords(refused);
                    Paint();
                    ToAnswer();
                    return;
                }
                try { await server.Refresh(); await server.LoadOwned(); }
                catch (ServerException) { }  // bought all the same; the next reading catches up
                if (!over) return;
                (phase, message) = ("success", "兑换成功，已放入车库");
                Count();
                Paint();
                ToAnswer();
            }
        }
    }
}
