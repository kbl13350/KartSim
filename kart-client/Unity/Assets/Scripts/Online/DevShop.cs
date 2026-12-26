#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>Development builds only: the shop and the gifts, by a mouse and keys of its own.</summary>
    static partial class DevOnline
    {
        static Mouse hand;
        static readonly Vector2 Aside = new(20, 100);

        static async Awaitable Frames(int count) { for (int i = 0; i < count; i++) await Awaitable.NextFrameAsync(); }
        static async Awaitable Seconds(float seconds) { for (float end = Time.realtimeSinceStartup + seconds; Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync(); }

        /// <summary>Puts the mouse on a place of the page of 1600 x 900.</summary>
        static async Awaitable Point(float x, float y, float turn = 0, bool pressed = false, bool menu = false)
        {
            if (hand == null)
            {
                hand = InputSystem.AddDevice<Mouse>("Dev");
                InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
                Application.runInBackground = true;
                foreach (var other in InputSystem.devices.OfType<Mouse>().Where(mouse => mouse != hand).ToArray()) InputSystem.DisableDevice(other);
            }
            if (!hand.enabled) InputSystem.EnableDevice(hand);  // off when another window came to the front
            var state = new MouseState { position = OnScreen(x, y), scroll = new Vector2(0, turn) };
            InputSystem.QueueStateEvent(hand, state.WithButton(MouseButton.Left, pressed).WithButton(MouseButton.Right, menu));
            await Frames(3);
        }

        /// <summary>A pixel of the page, which stands in the middle of a window of another shape.</summary>
        static Vector2 OnScreen(float x, float y)
        {
            float scale = Mathf.Min(Screen.width / 1600f, Screen.height / 900f);
            return new Vector2(Screen.width / 2f + (x - 800) * scale, Screen.height / 2f - (y - 450) * scale);
        }

        static async Awaitable Click(float x, float y)
        {
            await Point(x, y);
            await Point(x, y, 0, true);
            await Point(x, y);
        }

        static async Awaitable Tap(Key key)
        {
            if (!Keyboard.current.enabled) InputSystem.EnableDevice(Keyboard.current);  // off while another window is in front
            InputSystem.QueueStateEvent(Keyboard.current, new KeyboardState(key));
            await Frames(2);
            InputSystem.QueueStateEvent(Keyboard.current, new KeyboardState());
            await Frames(2);
        }

        static void Must(bool met, string what) { if (!met) throw new Exception("Dev test: " + what); }
        static bool There(string button) => UnityEngine.Object.FindObjectsByType<Button>().Any(b => b.isActiveAndEnabled && b.name == button);
        static bool Ready(string button) => UnityEngine.Object.FindObjectsByType<Button>().Any(b => b.isActiveAndEnabled && b.name == button && b.interactable);
        static void Write(string field, string text) => UnityEngine.Object.FindObjectsByType<InputField>().First(f => f.name == field).text = text;

        /// <summary>From any page with the task bar: looks through the shop, tries on, buys and lengthens a kart, takes coupons, and is refused a gift.</summary>
        static async Awaitable WalkShop(Func<string, Awaitable> picture)
        {
            await PressName("商店", 0);
            await Until(() => Sees("新商品") && There("道具详情") && There("点击获取点券"), "the shop");
            await Point(Aside.x, Aside.y);
            await Seconds(2.5f);  // the camera's way
            await picture("shop.png");
            await Point(844, 330);
            await Until(() => There("兑换"), "the buttons of a card under the mouse");
            await picture("shop-over.png");
            await Click(844, 330);
            await Point(Aside.x, Aside.y);
            await Seconds(1);
            await picture("shop-tried.png");
            await PressName("初始状态", 0);
            await Click(1040, 330);
            await Click(1040, 330);
            await Point(Aside.x, Aside.y);
            await Seconds(1);
            Must(Shown("ui/shop-check") == 1, "a double click that takes the kart off again");
            await picture("shop-twice.png");
            await PressName("初始状态", 0);
            await Until(() => Shown("ui/shop-check") == 0, "the look without what was tried on");
            await PressName("礼包", 0);
            await picture("shop-toast.png");
            Must(Sees("礼包暂未开放"), "an empty tab without its news");
            await PressName("点击获取点券", 0);
            await Until(() => Sees("已获得"), "the free coupons");
            await picture("shop-coupons.png");
            await PressName("卡丁车", 0);
            await Point(1040, 500);
            for (int i = 0; i < 4; i++) await Point(1040, 500, -1);
            float low = Thumbed.y;
            Must(low > 1, "goods that the wheel does not move");
            await Point(1040, 500, 1);
            Must(Thumbed.y < low - 0.01f, "the first notch back of the wheel is lost");
            var thumb = (Vector2)UnityEngine.Object.FindAnyObjectByType<Thumb>().transform.position;
            float at = 12 - (thumb.y - OnScreen(0, 0).y) / (OnScreen(1, 0).x - OnScreen(0, 0).x);
            await Point(1338, at);
            await Point(1338, at, 0, true);
            await Point(1338, at + 100, 0, true);
            await Frames(3);
            var held = Thumbed;
            Must(held.y > low + 1, "goods that the bar does not move");
            await Point(1338, at + 100);
            await Seconds(0.3f);
            Must(Thumbed == held, $"the bar jumps from {held} to {Thumbed} when it is let go");
            await Point(Aside.x, Aside.y);
            await Seconds(3);
            await picture("shop-karts.png");
            await Click(922, 260);
            await Point(Aside.x, Aside.y);
            Must(There("兑换"), "a card that is not held");
            await picture("shop-pinned.png");
            await Click(922, 260);
            await Point(Aside.x, Aside.y);
            Must(!There("兑换"), "a card still held");
            await PressName("Search", 0);
            await Seconds(0.3f);
            await picture("shop-search.png");
            Write("搜索商品", "皮蛋");
            await Until(() => Sees("搜索结果"), "the search");
            await picture("shop-found.png");
            Write("搜索商品", "没有这个道具");
            await Until(() => Sees("没有找到符合条件的道具"), "the search without a result");
            await picture("shop-none.png");
            Write("搜索商品", "疾影 迅");
            await Until(() => Sees("搜索结果 1"), "the kart");
            await Click(844, 330);
            await Point(Aside.x, Aside.y);
            await Seconds(3);
            Must(!Sees("该道具暂时无法试穿预览"), "a kart that cannot be tried on");
            await picture("shop-worn.png");
            await Click(844, 330);
            await Buy("30天", "已获得 疾影 迅（30天）", picture, "buy");
            await Point(844, 330);
            await Until(() => Sees("剩余 29 天") || Sees("剩余 30 天"), "the days left");
            await picture("shop-rented.png");
            await Buy("永久", "疾影 迅 已变为永久", picture, "renew");
            await Point(844, 330);
            await Until(() => Sees("已永久拥有"), "the kart for ever");
            await picture("shop-owned.png");
            Must(UnityEngine.Object.FindObjectsByType<Button>().Any(b => b.name == "兑换" && !b.interactable), "a second purchase of what is owned");
            // A gift needs paid batteries, which a new account has not.
            await PressName("赠送", 0);
            await Until(() => Sees("我的电池/金币"), "the gift window");
            await Seconds(1);
            await picture("gift.png");
            await PressName("选择期限", 0);
            await picture("gift-terms.png");
            await PressName("30天  198电池", 0);
            await PressName("赠送给好友", 0);
            Must(Sees("好友列表为空"), "the friends without a word");
            await picture("gift-friends.png");
            await PressName("赠送礼物", 0);
            Must(Sees("不存在或已删除的车手"), "a gift for nobody");
            Write("接收人", "送礼的人"); Write("寄语", "新年快乐");
            await PressName("赠送礼物", 0);
            Must(Sees("赠送功能仅可使用付费电池。"), "a gift from free batteries");
            UnityEngine.Object.FindObjectsByType<InputField>().First(f => f.name == "接收人").Select();
            await Tap(Key.Tab);
            Must(UnityEngine.Object.FindObjectsByType<InputField>().Any(f => f.name == "寄语" && f.isFocused), "the message by Tab");
            await Tap(Key.Tab);
            await Tap(Key.Space);
            await Until(() => There("30天  198电池"), "the terms by Tab and Space");
            await PressName("30天  198电池", 0);
            await Tap(Key.Escape);
            await Until(() => !Sees("我的电池/金币"), "the end of the gift window");
            // In the search field Escape empties it, then closes it; anywhere else it leaves the shop.
            await Click(1284, 229);
            await Tap(Key.Escape);
            await Until(() => Sees("迅 引擎") && Searching, "the goods without the search");
            await Tap(Key.Escape);
            Must(!Searching && There("初始状态"), "the search field after Escape");
            await Tap(Key.Escape);
            await Until(() => !There("初始状态"), "the end of the shop");
            // Escape goes back to where the shop was opened.
            await PressName("车库", 0);
            await Until(() => Sees("部件、强化") || Sees("练习车不支持"), "the garage");
            await PressName("商店", 0);
            await Until(() => Sees("新商品") && There("道具详情"), "the shop over the garage");
            await Tap(Key.Escape);
            await Until(() => !There("初始状态") && (Sees("部件、强化") || Sees("练习车不支持")), "the garage after the shop");
            await picture("shop-left.png");
            await PressName("大厅", 0);
            await PressName("商店", 0);
            await Until(() => Sees("新商品") && There("道具详情"), "the shop again");
            await WalkShopPreview(picture);
            await WalkShopKeys(picture);
            await Seconds(3);
        }

        static int Shown(string picture) => UnityEngine.Object.FindObjectsByType<RawImage>().Count(image => image.isActiveAndEnabled && image.name == picture);
        /// <summary>How far the goods are down.</summary>
        static Vector2 Thumbed => ((RectTransform)UnityEngine.Object.FindAnyObjectByType<Thumb>().transform).anchoredPosition * -1;
        static bool Searching => UnityEngine.Object.FindObjectsByType<InputField>().Any(f => f.isActiveAndEnabled && f.name == "搜索商品");
        /// <summary>The yellow line of the keyboard, in pixels of the page.</summary>
        static Vector2 Ringed => GameObject.Find("Focus") is { } ring ? ((RectTransform)ring.transform).anchoredPosition * new Vector2(1, -1) : Vector2.zero;

        /// <summary>What stands at the left: it turns with the mouse, the practice kart changes by itself, and equipment can be tried on.</summary>
        static async Awaitable WalkShopPreview(Func<string, Awaitable> picture)
        {
            float Turned() => GameObject.Find("KartCamera").transform.eulerAngles.y;
            bool Changed() => UnityEngine.Object.FindObjectsByType<KartView>().Any(kart => kart.DevShape is 4 or 5);
            await Until(Changed, "the practice kart that changes by itself");
            await picture("shop-changed.png");
            await Until(() => UnityEngine.Object.FindObjectsByType<KartView>().All(kart => kart.DevShape == 0), "the practice kart as it was");
            float before = Turned();
            await Point(330, 500, 0, true);
            await Point(430, 500, 0, true);
            await Point(430, 500);
            Must(Mathf.Abs(Mathf.DeltaAngle(before, Turned()) - 137.5f) < 5, $"the driver turned from {before} to {Turned()}");
            await Point(Aside.x, Aside.y);
            await picture("shop-turned.png");
            await PressName("初始状态", 0);
            await PressName("装备", 0);
            foreach (var (tab, name) in new[] { ("气球", "balloon"), ("电磁波头带", "band"), ("防尘眼镜", "goggles") })
            {
                await PressName(tab, 0);
                await Seconds(0.5f);
                await Click(844, 330);
                await Point(Aside.x, Aside.y);
                await Seconds(2);
                Must(!Sees("该道具暂时无法试穿预览"), tab + " that cannot be tried on");
                await picture($"shop-{name}.png");
            }
            await PressName("初始状态", 0);
        }

        /// <summary>The keyboard, the lists and the words of the mouse.</summary>
        static async Awaitable WalkShopKeys(Func<string, Awaitable> picture)
        {
            await PressName("推荐", 0);
            await Click(765, 185);
            await Tap(Key.RightArrow);
            await Until(() => Sees("迅 引擎") && Ringed.x is > 790 and < 800, "the tab beside it by an arrow key");
            await picture("keys-tab.png");
            await Tap(Key.LeftArrow);
            await Until(() => Sees("新商品"), "the first tab by an arrow key");
            await Tap(Key.PageDown);
            Must(Ringed.y is > 230 and < 245 && There("兑换"), "the first card by PageDown");
            await Tap(Key.RightArrow);
            await Tap(Key.DownArrow);
            Must(Ringed.x is > 930 and < 950 && Ringed.y is > 400 and < 420, $"the card in the middle by the arrow keys: {Ringed}");
            await picture("keys-card.png");
            await Tap(Key.PageUp);
            await Tap(Key.Tab);
            Must(Ringed.x is > 740 and < 760 && Ringed.y is > 360 and < 375, $"the card's button by Tab: {Ringed}");
            await Tap(Key.Enter);
            await Until(() => Sees("我的电池"), "the buying window by Enter");
            await Seconds(0.6f);
            await picture("keys-buy.png");
            // Tab goes from 确定 over 取消 to the prices.
            await Tap(Key.Tab);
            await Tap(Key.Tab);
            await Tap(Key.DownArrow);
            Must(There("价格") && Sees("永久 599点券"), "the next price by an arrow key");
            await Tap(Key.Space);
            Must(GameObject.Find("Mark 1"), "the prices by Space");
            await picture("keys-list.png");
            await Tap(Key.UpArrow);
            await Tap(Key.Enter);
            await Until(() => !GameObject.Find("Mark 0") && Sees("30天 198点券"), "the first price by Enter");
            await Click(900, 404);
            Must(GameObject.Find("Mark 0"), "the prices by the mouse");
            await Click(690, 360);
            await Until(() => !GameObject.Find("Mark 0") && Sees("我的电池"), "the prices closed by a click elsewhere");
            await Tap(Key.Escape);
            await Until(() => !Sees("我的电池"), "the end of the buying window");
            Must(!There("兑换"), "a card still marked after the buying window");
            await Click(922, 260);
            await Point(1040, 495);
            Must(UnityEngine.Object.FindObjectsByType<Button>().Count(b => b.isActiveAndEnabled && b.name == "兑换") == 2, "a held card and the one under the mouse");
            await Seconds(0.8f);
            await picture("keys-held.png");
            Must(Sees("摇摇木马 迅\n"), "the words of the mouse on a card");
            await Click(922, 260);
            await Point(487, 724);
            await Until(() => Sees("试穿的道具恢复为当前装备"), "the words of the mouse on a button");
            await Point(Aside.x, Aside.y);
        }

        /// <summary>Buys the card at the upper left with the mouse, for this long.</summary>
        static async Awaitable Buy(string term, string got, Func<string, Awaitable> picture, string name)
        {
            await Point(844, 330);
            await Until(() => There("兑换"), "the buttons of a card under the mouse");
            await Click(799, 384);
            await Until(() => Sees("我的电池"), "the buying window");
            await Seconds(0.6f);
            await Point(Aside.x, Aside.y);
            await picture(name + ".png");
            await Click(900, 404);
            await picture(name + "-list.png");
            await PressName(UnityEngine.Object.FindObjectsByType<Button>().Select(b => b.name).First(b => b.StartsWith(term + " ")), 0);
            await Point(760, 450);
            await picture(name + "-tip.png");
            await Click(737, 601);
            await Until(() => Sees("兑换成功，已放入车库"), "the purchase");
            Must(Sees(got), "the words after the purchase");
            await picture(name + "-done.png");
            await Tap(Key.Enter);
            await Until(() => !Sees("兑换成功"), "the end of the buying window");
        }

        /// <summary>
        /// -dev-online "gifts address name password" of an account with paid batteries: sends a gift from the shop and more behind its back to a new account,
        /// which then receives and drops them.
        /// </summary>
        internal static async Awaitable WalkGifts(string[] parts, Func<string, Awaitable> picture, RaceGame game)
        {
            string name = "gift" + Guid.NewGuid().ToString("N")[..8], pass = Guid.NewGuid().ToString("N");
            var other = new Server();
            await other.DevGo(parts[0]).Enter(name, pass, name);
            await other.TakeStarter(2, 4, 4);
            await LogIn(parts[0], parts[1], parts[2]);
            var pages = (DesktopPages)game.DevOnlinePages;
            await Until(() => game.DevAtHome, "the home page");
            pages.OpenGifts();
            await Until(() => Sees("0 / 0"), "the empty gift box");
            await Point(Aside.x, Aside.y);
            await picture("box-empty.png");
            await Tap(Key.Escape);
            await Until(() => !Sees("礼物盒"), "the end of the empty box");
            await PressName("商店", 0);
            await Until(() => Sees("新商品") && There("道具详情"), "the shop");
            // Sales, which the test server has none of.
            var cards = pages.DevServer.Catalog.shopTabs[0].subTabs[0].cardItems;
            foreach (var (place, percent) in new[] { (0, 15), (1, 44), (2, 70) })
            {
                var item = pages.DevServer.Items[cards[place]];
                item.marks = new[] { "discount" };
                foreach (var offer in item.offers) (offer.originalPrice, offer.discountPercent) = ((long)Math.Round(offer.price * 100.0 / (100 - percent)), percent);
            }
            await PressName("卡丁车", 0);
            await PressName("推荐", 0);
            await Point(Aside.x, Aside.y);
            await Seconds(2.5f);
            await picture("sale.png");
            await Point(844, 330);
            await Until(() => There("兑换"), "the buttons of a card under the mouse");
            await picture("sale-over.png");
            await PressName("Search", 0);
            Write("搜索商品", "海盗船长");
            await Until(() => Sees("搜索结果 11"), "the captain");
            await Point(1234, 495);
            await Until(() => There("赠送"), "the buttons of a card under the mouse");
            await Click(1279, 549);
            await Until(() => Sees("我的电池/金币"), "the gift window");
            await Seconds(1);
            await Click(900, 271);
            await Point(1024, 300);
            await picture("send-five.png");
            await Point(900, 320, -1);
            Must(!Sees("1天  25电池"), "a list that the wheel does not move");
            await picture("send-five-down.png");
            await Tap(Key.Escape);
            await Tap(Key.Escape);
            await Until(() => !Sees("我的电池/金币"), "the end of the gift window");
            Write("搜索商品", "红羊车 迅");
            await Until(() => Sees("搜索结果 1") && !Sees("搜索结果 11"), "the kart");
            await Point(844, 330);
            await Until(() => There("赠送"), "the buttons of a card under the mouse");
            await Click(889, 384);
            await Until(() => Sees("我的电池/金币"), "the gift window");
            await Seconds(1);
            await picture("send.png");
            await Point(640, 200);
            await picture("send-tip.png");
            await Click(690, 510);
            Write("接收人", "nobody" + name[4..]); Write("寄语", "新年快乐");
            await Click(800, 766);
            await Until(() => Sees("赠送后不能取消或拿回"), "the question");
            await picture("send-sure.png");
            await Click(729, 660);
            await Until(() => Sees("不存在或已删除的车手"), "the refusal of an unknown driver");
            await picture("send-refused.png");
            Write("接收人", name);
            await Click(800, 766);
            await Until(() => Sees("赠送后不能取消或拿回"), "the question");
            await Click(729, 660);
            await Until(() => Sees($"[{name}] 的礼物 [红羊车 迅] 已经送出"), "the gift");
            await picture("send-done.png");
            var sender = pages.DevServer;
            var cheap = sender.Catalog.items.Where(item => item.Shown?.currency == "coupon" && item.Shown.minExp == 0).OrderBy(item => item.Shown.price).Take(9).ToArray();
            foreach (var item in cheap) await sender.SendGift(item.Shown, name, "一起来跑", Guid.NewGuid().ToString());
            await PressName("Account", 0);
            await PressName("退出登录", 0);
            await LogIn(parts[0], name, pass);
            pages.OpenGifts();
            await Until(() => Sees("1 / 2"), "the gift box");
            await Point(Aside.x, Aside.y);
            await picture("box.png");
            await Point(500, 360);
            await Until(() => Sees("道具说明"), "what a gift has to tell");
            await picture("box-tip.png");
            await Point(1040, 500, -1);
            await Until(() => Sees("2 / 2") && Sees("红羊车 迅"), "the second page");
            await Point(Aside.x, Aside.y);
            await picture("box-2.png");
            await PressName("接收", UnityEngine.Object.FindObjectsByType<Button>().Count(b => b.name == "接收") - 1);
            await Until(() => Sees("接收礼物成功"), "the first gift");
            await picture("box-received.png");
            await Until(() => Ready("丢弃"), "the box after a gift was taken");
            await PressName("丢弃", 0);
            await Until(() => Sees("要丢弃礼物吗？"), "the question before a gift is thrown away");
            await picture("box-drop.png");
            await Tap(Key.Tab);
            await picture("box-keep.png");
            await Tap(Key.Enter);
            await Until(() => !Sees("要丢弃礼物吗？"), "the end of the question");
            await Seconds(0.5f);
            Must(There("丢弃") && !Sees("礼物丢弃成功"), "a gift thrown away by 取消");
            await PressName("丢弃", 0);
            await Click(729, 543);
            await Until(() => Sees("礼物丢弃成功") && Ready("已接受礼物"), "the dropped gift");
            await PressName("已接受礼物", 0);
            await Until(() => There("删除记录"), "the received gifts");
            await Point(500, 350);
            await picture("box-log.png");
            await PressName("删除记录", 0);
            await Until(() => !There("删除记录"), "the emptied list");
            await Tap(Key.LeftArrow);
            await Until(() => There("接收"), "the waiting gifts again");
            await Tap(Key.Escape);
            await Until(() => !Sees("礼物盒"), "the end of the gift box");
            await other.DevGo(parts[0]).Enter(name, pass);
            await other.LoadOwned();
            Must(other.Own(Server.KartSlot, 1647) != null || other.Own(cheap[0].category, cheap[0].itemId) != null, "a received gift is not owned");
            Debug.Log("Dev test: gifts passed");
        }

        static async Awaitable LogIn(string address, string name, string pass)
        {
            if (WebUi.Wanted)
            {
                await Until(() => UnityEngine.Object.FindObjectsByType<InputField>().Any(f => f.name == "账号名"), "the login page");
                Type("账号名", name); Type("密码", pass);
                await PressName("登录", 0);
            }
            else
            {
                await Until(() => There("登录"), "the title");
                await Press("登录");
                Type("3–24", name); Type("至少", pass);
                await Press("登录");
            }
            await Until(() => Sees("Lv."), "the login");
            // The announcement of the day and the tips lie over the home page, when there are any.
            foreach (string over in new[] { "确认", "关闭提示" })
            {
                await Seconds(2);
                if (There(over)) await PressName(over, 0);
            }
        }
    }
}
#endif
