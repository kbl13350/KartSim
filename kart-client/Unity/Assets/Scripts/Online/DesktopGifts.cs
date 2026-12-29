using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>Sending a gift and the gift box, as client/src/shop/gift-dialog.ts and gift-box.ts of the web client have them.</summary>
    sealed partial class DesktopPages
    {
        // The words of a button at rest, under the mouse, pressed and switched off.
        static readonly int[] plain = { 0x404b5f, 0x6a7893, 0x232934, 0x838383 }, strong = { 0xffffff, 0xffffff, 0x183768, 0xdcdcdc };
        const float Dim = 160 / 255f;

        RectTransform giftBox;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal Server DevServer => server;
#endif
        Action leaveGifts;

        /// <summary>One line of text by the place of its foot, as the web client's canvas has it.</summary>
        static Text Line(Transform parent, string text, float x, float foot, float width, float px, int color, TextAnchor anchor = TextAnchor.MiddleLeft) =>
            WebUi.Say(parent, text, x, foot - 0.436f * px - 12, width, 24, px, color, anchor, false);

        /// <summary>The game's own notice, over everything (showGameToast).</summary>
        void Banner(string text) => Tell(text, 2.9f);

        static string GiftWords(ServerException refused) => refused.Code switch
        {
            "PAID_BATTERY_REQUIRED" => "赠送功能仅可使用付费电池。", "DUPLICATE_GIFT" => "对方车手的车库或礼品盒中已拥有此商品", "SELF_GIFT" => "不能自己给自己送礼物", "PLAYER_NOT_FOUND" => "不存在或已删除的车手",
            "GIFT_NOT_FOUND" => "未找到该礼物，请刷新礼物箱。", "GIFT_RESOLVED" => "该礼物已经处理过了。", "BLOCKED_TARGET" => "无法向该车手赠送礼物。", "QUANTITY_LIMIT" => "道具数量已达上限。",
            "EXP_REQUIRED" => "经验不足，无法赠送。", "PRICE_CHANGED" => "价格已变化，请刷新商店后重试。", "VEHICLE_DISABLED" => "当前车辆已下架。", "OFFER_NOT_FOUND" => "当前商品已下架。",
            "REQUEST_ID_CONFLICT" => "本次操作的内容已经变更，请重新确认。", "LOGIN_REQUIRED" => "请重新登录。", _ => "暂时无法确认操作结果，请重试。",
        };

        // ---- sending

        void OpenGift(ShopItem item, Offer wish)
        {
            pinned = null;
            Focus(null);
            Activate(null);
            var offers = Ordered(item).Where(one => one.currency == "coupon").ToArray();
            var offer = offers.FirstOrDefault(one => one.offerId == wish.offerId) ?? offers[0];
            string[] friends = Array.Empty<string>();
            (string key, string id) request = default;  // the same gift again after a failure repeats its request
            bool busy = false;
            RectTransform list = null, sure = null;
            Skin send = null, back = null;
            int first = 0, rows = 0;
            Action<int> choose = null;
            var over = Over();
            WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, Dim), true);
            var form = WebUi.Draw(over, "ui/shop-give.png", 540, 92, 520, 716, false).rectTransform;
            form.GetComponent<RawImage>().raycastTarget = true;
            var ground = WebUi.Box("Form", form, -540, -92, 1600, 900);
            void Words(string text, float x, float foot, float px = 16, int color = Navy) => Line(ground, text, x, foot, 400, px, color);
            Line(ground, "赠送礼物", 600, 117, 400, 20, 0xffffff, TextAnchor.MiddleCenter);
            Picture(ground, 147);
            Words("道具名称", 818, 175);
            Line(ground, item.name, 806, 202, 230, 16, Navy).Short();
            Words("道具价格", 818, 249);
            Words("我的电池/金币", 578, 328);
            foreach (var (text, foot) in new[] { ("持有", 358), ("剩余", 386), ("持有", 419), ("剩余", 447) }) Words(text, 578, foot, 16, Grey);
            foreach (var (text, x, foot) in new[] { ("个电池", 974, 358), ("个电池", 974, 386), ("金币", 992, 419), ("金币", 992, 447) }) Words(text, x, foot);
            Words("接收人", 578, 488);
            Words("寄语", 578, 581);
            foreach (var (text, foot) in new[] { ("赠送所选道具吗？", 647), ("请在阅读并同意用户协议后进行兑换。", 667), ("适当娱乐，理性消费。", 687), ("赠送功能仅可使用付费电池。", 713) })
                Line(ground, text, 566, foot, 468, 14, Blue, TextAnchor.MiddleCenter);
            Text price = null, held = null, left = null, kinds = null, kindsLeft = null, lucci = null, lucciLeft = null;
            Text Sum(float right, float foot) => Line(ground, "", right - 200, foot, 200, 16, Navy, TextAnchor.MiddleRight);
            (held, left, lucci, lucciLeft) = (Sum(968.4f, 359), Sum(968.4f, 387), Sum(986.4f, 420), Sum(986.4f, 448));
            (kinds, kindsLeft) = (Line(ground, "", 630, 358, 280, 14, Grey), Line(ground, "", 630, 386, 280, 14, Grey));
            var rider = WebUi.Type(ground, "接收人", 566, 497, 468, 26, 16, Navy, limit: 12);
            var message = WebUi.Type(ground, "寄语", 566, 591, 468, 26, 16, Navy, limit: 16);
            foreach (var field in new[] { rider, message }) { field.textComponent.fontStyle = FontStyle.Normal; field.textComponent.rectTransform.anchoredPosition += Vector2.right; }
            var terms = Skin.Make(ground, "选择期限", "shop-pick", 806, 258, 228, 26, () => List(offers.Select(Cost).ToArray(), 806, 284, 228, 4, i => { offer = offers[i]; Count(); }));
            price = Line(terms.transform, "", 8, 19, 196, 14, Navy);
            var friend = Skin.Make(ground, "赠送给好友", "shop-friend", 566, 527, 468, 26, () =>
            {
                if (friends.Length == 0) Banner("好友列表为空，请输入接收人。");
                else List(friends, 566, 553, 468, 6, i => rider.text = friends[i]);
            });
            Line(friend.transform, "在好友列表中添加", 8, 19, 430, 14, Navy);
            var stops = new Component[]
            {
                rider, message, terms, Skin.Make(ground, "电池兑换", "shop-give-no", 592, 745, 132, 42, () => Banner("赠送功能仅可使用付费电池。")).Say("电池兑换", 16, 0, 0, plain),
                Skin.Make(ground, "赠送礼物", "shop-give-ok", 734, 745, 132, 42, Ask).Say("赠送礼物", 16, 0, 0, strong), Skin.Make(ground, "取消", "shop-give-no", 876, 745, 132, 42, Leave).Say("取消", 16, 0, 0, plain),
                friend, Skin.Make(ground, "Close", "shop-give-close", 1026, 102, 26, 26, Leave),
            };
            over.gameObject.AddComponent<TabKey>().stops = () => sure ? sure.GetComponentsInChildren<Skin>() : stops;
            var keys = over.gameObject.AddComponent<Keys>();
            keys.enter = () =>
            {
                if (list) { var pick = choose; int at = first; Unlist(); Rest(); pick(at); }
                else if (sure) Send();
                else if (EventSystem.current.currentSelectedGameObject == rider.gameObject) Next();
                else Ask();
            };
            escape = Leave;
            Count();
            over.Sharpen();
            rider.Select();
            LoadFriends();

            async void Next() { await Awaitable.NextFrameAsync(); if (message) message.Select(); }  // this Enter is not the message's
            void Picture(RectTransform on, float y)
            {
                ItemPicture.Square(on, 566, y, 220, 150, 150, item.category, item.itemId, item.kind, ItemPicture.Seen.AsGift);
                WebUi.Press(on, "Picture", 566, y, 220, 150, () => { }).gameObject.AddComponent<Hover>().over = inside =>
                {
                    if (!inside) { Hide(); return; }
                    var words = Line(tip = WebUi.Box("Tip", over, 0, 0, 1, 38), SeasonBook.ItemLabel(item.name, offer.days, offer.count), 12, 25, 340, 14, 0xffffff);
                    float width = Mathf.Ceil(words.Wide(words.text)) + 24;
                    ShopUi.Frame(tip, "shop-named", 0, 0, width, 38, 6, 6, 6, 6).transform.SetAsFirstSibling();
                    tip.gameObject.AddComponent<BesideMouse>().place = at => new Vector2(Mathf.Min(1595 - width, at.x + 14), Mathf.Min(857, at.y + 16));
                };
            }

            string Cost(Offer one) => $"{GameLanguage.Translate(Term(one, item))}  {one.price:N0}电池";

            async void LoadFriends()
            {
                try { await server.Refresh(); if (over) Count(); friends = await server.FriendNames(); }
                catch (ServerException) { }  // the name can be typed all the same
            }

            void Count()
            {
                var me = server.Me;
                price.text = Cost(offer);
                (held.text, left.text) = (me.wallet.coupon.ToString("N0"), (me.wallet.coupon - offer.price).ToString("N0"));
                lucci.text = lucciLeft.text = me.wallet.lucci.ToString("N0");
                (kinds.text, kindsLeft.text) = (Kinds(me.batteries), Kinds(me.batteries, offer.price, true));
            }

            void Unlist() { if (!list) return; UnityEngine.Object.Destroy(list.gameObject); list = null; Sink(-1); }
            // Under an open list the page writes the words of the fields itself, at another place.
            void Sink(int by) { foreach (var field in new[] { rider, message }) field.textComponent.rectTransform.anchoredPosition -= new Vector2(1, 4) * by; }
            void Rest() { terms.Rest(); friend.Rest(); }

            void Leave()
            {
                if (busy) return;
                if (list) { Unlist(); Rest(); return; }
                if (sure) { Unsure(); return; }
                escape = null;
                Shut();
            }

            void Unsure() { UnityEngine.Object.Destroy(sure.gameObject); sure = null; form.gameObject.SetActive(true); }

            // An opened list: the names in sight, a bar when there are more. A click elsewhere closes it.
            void List(string[] all, float x, float y, float width, int most, Action<int> chosen)
            {
                (rows, choose) = (Mathf.Min(all.Length, most), chosen);
                Unlist();
                Sink(1);
                list = WebUi.Press(ground, "收起", 0, 0, 1600, 900, Unlist);
                var box = ShopUi.Frame(list, "shop-list-give", x, y, width, 12 + rows * 22, 6, 6, 6, 6).rectTransform;
                RectTransform inside = null, thumb = null;
                int more = all.Length - rows;
                float tall = 4 + rows * 22, size = Mathf.Max(16, Mathf.Floor(tall * rows / all.Length));
                var wheel = box.gameObject.AddComponent<Wheel>();
                (wheel.each, wheel.turned) = (true, by => { Rows(first + by); return true; });
                if (more > 0)
                {
                    var bar = WebUi.Press(box, "滚动", width - 16, 4, 12, tall, () => Rows(Mathf.RoundToInt((ShopUi.Pointer(ground).y - y - 4 - size / 2) * more / (tall - size))));
                    ShopUi.Frame(bar, "shop-bar", 0, 0, 12, tall, 6, 5, 5, 5);
                    var face = Thumb.Make(bar, 12, size, 1);
                    bar.gameObject.AddComponent<Thumb>().face = face;
                    thumb = face.rectTransform;
                }
                Rows(0);

                void Rows(int to)
                {
                    first = Mathf.Clamp(to, 0, more);
                    if (thumb) thumb.anchoredPosition = new Vector2(0, -Mathf.Floor(first * (tall - size) / more));
                    if (inside) UnityEngine.Object.Destroy(inside.gameObject);
                    inside = WebUi.Box("Rows", box, 0, 0, width, 12 + rows * 22);
                    for (int row = 0; row < rows; row++)
                    {
                        int at = first + row;
                        var one = Skin.Make(inside, all[at], "shop-row", 6, 6 + row * 22, width - (more > 0 ? 24 : 12), 22, () => { Unlist(); chosen(at); });
                        Line(one.transform, all[at], 6, 17, width - 36, 14, Navy).Literal(all == friends);
                    }
                    inside.Sharpen();
                }
            }

            // First whether the name can be right, then whether it is meant.
            void Ask()
            {
                string name = rider.text.Trim();
                if (name == "") { rider.Select(); Banner("不存在或已删除的车手"); return; }
                if (name == server.Me.account.nickname) { Banner("不能自己给自己送礼物"); return; }
                if (server.Me.batteries == null || server.Me.batteries.paid < offer.price) { Banner("赠送功能仅可使用付费电池。"); return; }
                form.gameObject.SetActive(false);
                sure = WebUi.Draw(over, "ui/shop-sure.png", 540, 190, 520, 520, false).rectTransform;
                sure.GetComponent<RawImage>().raycastTarget = true;
                var place = WebUi.Box("Sure", sure, -540, -190, 1600, 900);
                Line(place, "确认要赠送的礼物", 600, 226, 400, 20, 0xffffff, TextAnchor.MiddleCenter);
                Picture(place, 253);
                Line(place, "商品名称", 818, 279, 200, 16, Navy);
                Line(place, item.name, 806, 308, 230, 16, 0x2481ff).Short();
                Line(place, "道具价格", 818, 353, 200, 16, Navy);
                Line(place, Cost(offer), 806, 383, 230, 16, 0xff4545);
                Line(place, $"{GameLanguage.Translate(item.name)}   {GameLanguage.Translate(Term(offer, item))}", 576, 431, 440, 14, Navy).Short();
                Line(place, "赠送后不能取消或拿回", 566, 547, 468, 14, 0x506981, TextAnchor.MiddleCenter);
                Line(place, $"要给[{name}]赠送礼物吗？", 566, 604, 468, 14, Blue, TextAnchor.MiddleCenter);
                send = Skin.Make(place, "确定", "shop-give-ok", 663, 639, 132, 42, Send).Say("确定", 16, 0, 0, strong);
                back = Skin.Make(place, "取消", "shop-give-no", 805, 639, 132, 42, Leave).Say("取消", 16, 0, 0, plain);
                Skin.Make(place, "Close", "shop-give-close", 1026, 208, 26, 26, Leave);
                place.Sharpen();
            }

            async void Send()
            {
                if (busy) return;
                busy = send.Off = back.Off = true;
                string to = rider.text.Trim(), text = message.text.Trim(), key = $"{offer.offerId}\n{offer.price}\n{to}\n{text}";
                if (request.key != key) request = (key, Guid.NewGuid().ToString());
                try
                {
                    var gift = await server.SendGift(offer, to, text, request.id);
                    if (!over) return;
                    escape = null;
                    Shut();
                    this.Count();
                    News($"[{gift.recipient}] 的礼物 [{GameLanguage.Translate(gift.name)}] 已经送出");
                }
                catch (ServerException refused)
                {
                    if (refused.EndsLogin) { home(); Tell(refused.Message); return; }
                    if (!over) return;
                    busy = false;
                    Unsure();
                    Banner(GiftWords(refused));
                    try { await server.Refresh(); if (over) Count(); } catch (ServerException) { }
                }
            }
        }

        // ---- the gift box

        /// <summary>The box of received gifts, over the page that is open.</summary>
        internal async void OpenGifts()
        {
            if (NeedsStarter()) return;
            GiftBox box;
            var at = page;
            try { box = await server.Gifts(0); }
            catch (ServerException refused)
            {
                if (refused.EndsLogin) { home(); Tell(refused.Message); } else Banner("礼物箱：" + refused.Code);
                return;
            }
            if (page != at || giftBox) return;
            bool log = false, busy = false, asking = false, start = desk.AtHome;
            Vector2? still = null;  // where the mouse answered a question: the gift there waits until it moves
            desk.AtHome = false;  // Enter belongs to the box now
            if (languageBox) languageBox.gameObject.SetActive(false);
            var stops = new List<Component>();
            Action<bool> asked = null;
            RectTransform inside = null, details = null;
            var over = giftBox = WebUi.Fill(page, 0, 0, 1600, 900, Color.clear, true).rectTransform;
            over.name = "Gifts";
            Heard.Of(over, false, true);
            var around = over.gameObject.AddComponent<TabKey>();
            var wheel = over.gameObject.AddComponent<Wheel>();
            (wheel.each, wheel.turned) = (true, by => { Turn(box.page + by); return true; });
            var window = WebUi.Draw(over, "ui/shop-gifts.png", 300, 157, 1000, 588, false);
            window.raycastTarget = true;
            Line(over, "礼物盒", 600, 181, 400, 20, 0xffffff, TextAnchor.MiddleCenter);
            foreach (var (text, x, foot) in new[] { ("收到的礼物可以在车库进行确认.", 403, 216), ("要想接收礼物，请先在车库中丢掉重复的道具.", 408.5f, 236), ("已接收列表只能显示最近接收的10个礼物.", 408, 256) })
            {
                var help = Line(over, text, x, foot, 600, 14, 0xcfddf0, TextAnchor.MiddleCenter);
                var edge = help.gameObject.AddComponent<Lettering>();
                (edge.edge, edge.width, edge.step) = (WebUi.Hex(Navy), 1, 2);
            }
            var close = Skin.Make(over, "Close", "shop-gifts-close", 1268, 163, 26, 26, Close);
            (around.enter, around.stops) = (true, () => asking ? Array.Empty<Component>() : stops.Append(close).ToArray());
            var keys = over.gameObject.AddComponent<Keys>();
            keys.leaf = to => Turn(box.page + to);
            keys.side = to => { if (!asking) Show(to > 0); };
            leaveGifts = () => { if (asking) asked(false); else Close(); };
            over.Sharpen();
            Paint();
            if (server.Catalog == null) _ = Known();

            async Awaitable Known() { try { await server.LoadCatalog(); } catch (ServerException) { return; } if (over && !busy && !asking) Paint(); }
            int Pages() => (box.total + 7) / 8;
            void Show(bool received) { if (busy) return; log = received; Paint(); }

            void Close()
            {
                if (busy) return;
                UnityEngine.Object.Destroy(over.gameObject);
                (giftBox, desk.AtHome) = (null, start);
                if (languageBox) languageBox.gameObject.SetActive(true);
            }

            void Paint()
            {
                foreach (var old in new[] { inside, details }) if (old) UnityEngine.Object.Destroy(old.gameObject);
                details = null;
                stops.Clear();
                (around.on, around.at) = (null, -1);
                inside = WebUi.Box("Inside", over, 0, 0, 1600, 900);
                void Side(string name, string words, float x, bool on, Action pressed)
                {
                    if (!on && !busy) { stops.Add(Skin.Make(inside, name, "shop-gifts-tab", x, 286, 483, 30, pressed).Say(words, 16, -1, 0, 0x5f6773, 0x6a99b1, 0x7d7d7d)); return; }
                    stops.Add(WebUi.Draw(inside, on && !busy ? "ui/shop-gifts-tab-on" : "ui/shop-gifts-tab-off", x, 286, 483, 30));
                    Line(inside, words, x - 1, 308, 483, 16, busy ? 0xffffff : 0x7d7d7d, TextAnchor.MiddleCenter);
                }
                Side("接收的礼物", "接收的礼物", 318, !log, () => Show(false));
                Side("已接受礼物", "已接受礼物\u00a0", 801, log, () => Show(true));
                var gifts = (log ? box.history : box.incoming) ?? Array.Empty<Gift>();
                for (int i = 0; i < gifts.Length; i++) Card(gifts[i], 318 + i % 2 * 484, 321 + i / 2 * (log ? 82 : 92));
                if (!log)
                {
                    Line(inside, $"{(Pages() > 0 ? box.page + 1 : 0)} / {Pages()}", 744, 717, 120, 16, Navy, TextAnchor.MiddleCenter);
                    var back = Skin.Make(inside, "上一页", "shop-page-prev", 447, 700, 294, 24, () => Turn(box.page - 1));
                    var next = Skin.Make(inside, "下一页", "shop-page-next", 857, 700, 294, 24, () => Turn(box.page + 1));
                    (back.Off, next.Off) = (busy || box.page == 0, busy || box.page + 1 >= Pages());
                    stops.AddRange(new[] { back, next });
                }
                inside.Sharpen();
            }

            void Card(Gift gift, float x, float y)
            {
                string term = Term(gift.days, gift.count);
                string title = $"{GameLanguage.Translate(gift.name)} ({GameLanguage.Translate(term)})";
                var card = WebUi.Draw(inside, log ? "ui/shop-log-card" : "ui/shop-gift-card", x, y, 478, log ? 76 : 86);
                card.raycastTarget = true;
                card.name = $"{gift.name} ({term})";
                var item = server.Items.TryGetValue($"{gift.category}:{gift.itemId}", out var known) ? known : null;
                ItemPicture.Square(card.transform, 7, 7, 80, log ? 62 : 72, log ? 62 : 72, gift.category, gift.itemId, item?.kind, ItemPicture.Seen.AsGift);
                Line(card.transform, title, 95, 28, log ? 340 : 283, 16, Navy).Short();
                Line(card.transform, "赠送人", 95, log ? 61 : 74, 80, log ? 14 : 16, 0x8792a7);
                Line(card.transform, gift.sender, 200, log ? 61 : 74, log ? 256.3f : 175.4f, log ? 14 : 16, 0x2481ff, TextAnchor.MiddleRight).Literal();
                void Act(Skin button) { button.Off = busy; stops.Add(button); }
                if (log) Act(Skin.Make(card.transform, "删除记录", "shop-unlog", 449, 7, 22, 24, () => Handle(gift, "hide")));
                else
                {
                    Act(Skin.Make(card.transform, "丢弃", "shop-bin", 442, 9, 26, 26, () => Handle(gift, "drop")));
                    Act(Skin.Make(card.transform, "接收", "shop-take", 390, 35, 78, 46, () => Handle(gift, "receive")).Say("接收", 14, 0, 0, plain));
                }
                card.gameObject.AddComponent<Hover>().over = on =>
                {
                    if (details) UnityEngine.Object.Destroy(details.gameObject);
                    details = null;
                    if (on && !asking) Details(gift, title, item);
                };
            }

            // Who hovers over a gift sees the rest of it beside the mouse.
            void Details(Gift gift, string title, ShopItem item)
            {
                details = WebUi.Box("Details", over, 0, 0, 482, 312);
                details.gameObject.AddComponent<BesideMouse>().place = at =>
                {
                    if (still == at) return new Vector2(0, 2000);
                    still = null;
                    return new Vector2(at.x > 1090 ? at.x - 497 : at.x + 15, Mathf.Clamp(at.y + 14, -2, 573));
                };
                ShopUi.Frame(details, "shop-dark", 1, 2, 478, 308, 2, 2, 2, 2).raycastTarget = false;
                WebUi.Fill(details, 2, 3, 476, 30, WebUi.Hex(0xcacaca));
                foreach (float y in new[] { 39f, 99f, 169f }) WebUi.Draw(details, "ui/shop-strip", 7, y, 134, 26);
                Line(details, title, 12, 29, 456, 20, Navy).Short();
                foreach (var (name, text, y) in new[] { ("接收日期", Moment(gift.resolvedAt > 0 ? gift.resolvedAt : gift.createdAt), 0), ("短信息", string.IsNullOrEmpty(gift.message) ? "-" : gift.message, 60) })
                {
                    Line(details, name, 12, 54 + y, 120, 14, 0xd2dce8);
                    Line(details, text, 11, 80 + y, 460, 14, 0xffffff).Literal().Short();
                }
                Line(details, "道具说明", 12, 184, 120, 14, 0xd2dce8);
                WebUi.Say(details, GameLanguage.Translate(item?.desc ?? gift.name).Replace("|", "\n"), 11, 194, 461, 96, 14, 0xffffff, TextAnchor.UpperLeft, false).Wrapped(20);
                details.Sharpen();
            }

            async void Turn(int to)
            {
                if (busy || asking || log || to < 0 || to >= Pages()) return;
                busy = true;
                Wait();
                try { box = await server.Gifts(to); }
                catch (ServerException refused) { Banner(GiftWords(refused)); }
                busy = false;
                if (over) Paint();
            }

            // While a page turns, the web client shows its buttons switched off only from the next move of the mouse on.
            async void Wait()
            {
                Vector2 Mouse() => UnityEngine.InputSystem.Pointer.current?.position.ReadValue() ?? default;
                var from = Mouse();
                while (over && busy && Mouse() == from) await Awaitable.NextFrameAsync();
                if (over && busy) Paint();
            }

            async void Handle(Gift gift, string action)
            {
                if (busy) return;
                busy = true;
                Paint();
                try
                {
                    if (action == "drop" && !await Sure()) { busy = false; Paint(); return; }
                    await server.Resolve(gift, action);
                    if (action != "hide") Banner(action == "receive" ? "接收礼物成功" : "礼物丢弃成功");
                    if (action == "receive") { await server.Refresh(); await server.LoadOwned(); }
                }
                catch (ServerException refused)
                {
                    if (refused.EndsLogin) { busy = false; Close(); home(); Tell(refused.Message); return; }
                    Banner(GiftWords(refused));
                }
                try { box = await server.Gifts(box.page); }
                catch (ServerException refused) { Banner(GiftWords(refused)); }
                busy = false;
                if (over) Paint();
            }

            async Awaitable<bool> Sure()
            {
                bool? answer = null;
                asking = true;
                var ask = WebUi.Fill(over, 0, 0, 1600, 900, new Color(0, 0, 0, 0.45f), true).rectTransform;
                WebUi.Draw(ask, "ui/shop-ask", 572, 319, 456, 262).raycastTarget = true;
                Line(ask, "丢弃礼物", 600, 346, 400, 20, 0xffffff, TextAnchor.MiddleCenter);
                foreach (var (text, foot) in new[] { ("要丢弃礼物吗？", 433), ("丢弃礼物也不能把电池或金币返还给赠送人。真的要继续", 460), ("吗？", 487) })
                    Line(ask, text, 580, foot, 440, 16, Navy, TextAnchor.MiddleCenter);
                var both = new[]
                {
                    Skin.Make(ask, "确定", "shop-give-ok", 663, 522, 132, 42, () => asked(true)).Say("确定", 16, 0, -1, strong),
                    Skin.Make(ask, "取消", "shop-give-no", 805, 522, 132, 42, () => asked(false)).Say("取消", 16, 0, -1, plain),
                };
                asked = yes => answer = yes;
                var two = ask.gameObject.AddComponent<TabKey>();
                (two.stops, two.on, two.at) = (() => both, both[0], 0);
                both[0].Lit = true;
                ask.gameObject.AddComponent<Keys>().enter = () => asked(two.at != 1);
                ask.Sharpen();
                while (answer == null && ask) await Awaitable.NextFrameAsync();
                (asking, still) = (false, ShopUi.Pointer(page));
                if (ask) UnityEngine.Object.Destroy(ask.gameObject);
                return answer == true;
            }
        }

        /// <summary>Follows the mouse, beside which it stands.</summary>
        sealed class BesideMouse : MonoBehaviour
        {
            public Func<Vector2, Vector2> place;
            void Start() => LateUpdate();
            void LateUpdate()
            {
                var at = place(ShopUi.Pointer((RectTransform)transform.parent));
                ((RectTransform)transform).anchoredPosition = new Vector2(at.x, -at.y);
            }
        }
    }
}
