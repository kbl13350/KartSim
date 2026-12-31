using System;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>
    /// Title, login, creating the driver, and the start screen. The last two follow the mobile game's screenshots
    /// (interfaceingame.com/games/kartrider-rush: main menu, create character) spot by spot: their positions below are
    /// the pixels of those pictures at 1280 × 720.
    /// </summary>
    public partial class OnlinePages
    {
        const float Px = 1.25f;  // 720 pixels are the interface's 900 units
        static readonly Color Ground = new(0.08f, 0.14f, 0.32f, 0.9f), LabelBlue = new(0.72f, 0.9f, 1), Edge = new(0.13f, 0.32f, 0.68f, 0.95f);

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Development only: tests of the driving need no server.</summary>
        internal static bool DevGuest;
        internal static Outfit DevOutfit = new(1587, 2, 0, 1);
#endif

        /// <summary>Someone is logged in, so there is something to set up for them.</summary>
        public bool Entered =>
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevGuest ||
#endif
            server.LoggedIn;

        /// <summary>Whether the start screen may be shown. Otherwise what is missing is: the login or the driver.</summary>
        public bool MayEnter()
        {
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevGuest) return true;
#endif
            if (server.LoggedIn && server.Me.onboarded) return true;
            ForgetRooms();
            StopCounting();
            if (server.LoggedIn) ShowCreate(); else ShowTitle();
            return false;
        }

        /// <summary>The middle of a spot in the screenshot, held to the nearer side and to the top or bottom of the screen.</summary>
        static RectTransform Spot(string name, Transform parent, float x, float y, float width, float height, bool right = false, bool low = false) =>
            At(name, parent, new Vector2(right ? 1 : 0, low ? 0 : 1),
                new Vector2(right ? x + width / 2 - 1280 : x - width / 2, low ? 720 - y - height / 2 : height / 2 - y) * Px, new Vector2(width, height) * Px);

        static Image Drawn(string icon, Transform parent, float size, float x = 0, float y = 0)
        {
            var image = Icon("home_" + icon, parent, Center, new Vector2(x, y) * Px, size * Px);
            image.rectTransform.sizeDelta = new Vector2(size * 4 / 3, size) * Px;
            image.preserveAspect = true;
            return image;
        }

        static Text Words(string text, RectTransform parent, float pixels, Color color, float y = 0, TextAnchor anchor = TextAnchor.MiddleCenter) =>
            Label(text, parent, Center, new Vector2(0, y * Px), parent.sizeDelta, Mathf.RoundToInt(pixels * Px), anchor, color);

        static void Press(RectTransform rect, Action pressed) => Clickable(Shape(rect, Color.clear, Color.clear), pressed);

        private protected void NotYet(string what) => Tell($"“{what}”还没有开放");

        // ---- title and login

        /// <summary>As on the web nothing is heard before somebody is logged in.</summary>
        private protected static void Mute()
        {
            Music.Silence();
            PageSounds.On = false;
        }

        private protected virtual void ShowTitle()
        {
            Mute();
            dialog = null;
            page = menus.Begin(null, null, Menus.Behind.Art);
            if (toast) toast.SetAsLastSibling();
            var logo = Icon("ui_logo", page, new Vector2(0.5f, 1), new Vector2(0, -36), 0);
            logo.rectTransform.sizeDelta = new Vector2(402, 180);
            PhoneLanguages(page, Bottom, new Vector2(0, 232), ShowTitle);
            bool known = server.HasToken;  // but the server could not be reached
            Push(page, known ? "重新连接" : "登录", Bottom, new Vector2(-170, 96), new Vector2(303, 100), Look.Main, 48, () =>
            {
                if (known) Run(async () => { Tell("正在连接…"); await Arrive(); home(); });
                else ShowLogin(false);
            }, true);
            Push(page, known ? "换个账号" : "注册", Bottom, new Vector2(170, 96), new Vector2(303, 100), Look.Second, 48, () => ShowLogin(!known), true);
            Label("请先登录，再进入游戏", page, Bottom, new Vector2(0, 34), new Vector2(1100, 40), 25, TextAnchor.MiddleCenter, Color.white)
                .Outlined(Ground, 1.5f);
        }

        private protected virtual void ShowLogin(bool register, string username = "")
        {
            var shade = new Color(0.04f, 0.07f, 0.18f, 0.55f);
            var stage = Over(shade, shade, false);  // the keyboard's own buttons lie beside the sheet
            var size = new Vector2(820, register ? 604 : 430);
            var card = Menus.Sheet(stage, register ? "注册账号" : "登录账号", Center, Vector2.zero, size);
            card.GetComponent<Slant>().raycastTarget = true;
            var cross = At("Close", card, TopRight, Vector2.zero, new Vector2(90, 72));
            Clickable(Shape(cross, Color.clear, Color.clear), Close);
            Label("×", cross, Center, new Vector2(0, 3), cross.sizeDelta, 56, TextAnchor.MiddleCenter, Ink);
            int row = 0;
            InputField Line(string caption, string hint, string value, bool secret = false, int limit = 0)
            {
                float y = -84 - row++ * 86;
                Label(caption, card, TopLeft, new Vector2(40, y), new Vector2(130, 68), 28, TextAnchor.MiddleLeft, Ink);
                var line = Field(card, TopLeft, new Vector2(170, y), new Vector2(610, 68), hint, secret, limit);
                line.text = value;
                return line;
            }
            var name = Line("账号名", "3–24 位字母、数字或下划线", username, limit: 24);
            name.keyboardType = TouchScreenKeyboardType.ASCIICapable;
            var nickname = register ? Line("昵称", "最多 16 个字", "", limit: 16) : null;
            var password = Line("密码", "至少 8 位", "", true, 128);
            var invite = register ? Line("邀请码", "没有就留空", "") : null;
            Push(card, register ? "已有账号" : "没有账号", BottomLeft, new Vector2(40, 34), new Vector2(330, 96), Look.Second, 38, () => ShowLogin(!register, name.text), true);
            Push(card, register ? "注册" : "登录", BottomRight, new Vector2(-40, 34), new Vector2(330, 96), Look.Main, 44, () => Run(async () =>
            {
                if (name.text.Trim() == "" || password.text.Length < 8) { Tell("请填写账号名和至少 8 位的密码"); return; }
                if (register && nickname.text.Trim() == "") { Tell("请填写昵称"); return; }
                Tell("正在连接…");
                await server.Enter(name.text.Trim(), password.text, register ? nickname.text.Trim() : null, invite ? invite.text.Trim() : null);
                if (server.Me.onboarded) await server.LoadOwned();
                home();
                Tell($"欢迎，{server.Me.account.nickname}");
            }), true);
        }

        // ---- a new driver

        private protected void LeaveCreation() => Run(async () => { await server.Leave(); home(); });

        private protected virtual void ShowCreate()
        {
            dialog = null;
            making = null;
            page = Fit(menus.Begin(null, LeaveCreation, Menus.Behind.Lobby));
            menus.KartShown = false;
            menus.Drivers = new[] { new DriverSpot(new Outfit(0, 2, 0, 0), 490, 590, -6), new DriverSpot(new Outfit(0, 3, 0, 0), 790, 590, 6) };
            if (toast) toast.SetAsLastSibling();
            var back = Spot("Back", page, 75, 42, 100, 60);
            Press(back, LeaveCreation);
            Icon("ui_back", back, Center, Vector2.zero, 110);
            Heading("创建角色", 55);

            void Driver(int id, string name, float x, float feet, float tagX, float tagY, bool tagLeft, Color color)
            {
                Press(At("Driver " + id, page, Center, new Vector2(x - 640, 360 - feet + 170) * Px, new Vector2(250, 340) * Px), () => ShowColors(id, 4, id == 2 ? 6 : 4));
                // The name on a plate that fades away from the sign with the face.
                var tag = At("Tag", page, Center, new Vector2(tagX - 640, 360 - tagY) * Px, new Vector2(120, 34) * Px);
                var plate = At("Plate", tag, new Vector2(tagLeft ? 1 : 0, 0.5f), new Vector2(tagLeft ? -28 : 28, 0) * Px, new Vector2(92, 32) * Px);
                Shape(plate, color, color);
                Label(name, plate, Center, new Vector2(tagLeft ? -8 : 8, 0) * Px, plate.sizeDelta, 27, TextAnchor.MiddleCenter, Color.white);
                var sign = At("Sign", tag, new Vector2(tagLeft ? 1 : 0, 0.5f), Vector2.zero, new Vector2(56, 60) * Px);
                Drawn("hexagon", sign, 62);
                Drawn("hexagon", sign, 54).color = color;
                ItemPicture.Show(sign, Center, Vector2.zero, new Vector2(34, 34) * Px, 1, id, "person");
            }
            Driver(2, "皮蛋", 490, 590, 318, 390, true, new Color(0.2f, 0.56f, 0.95f));
            Driver(3, "黑妞", 790, 590, 982, 300, false, new Color(0.93f, 0.4f, 0.8f));

            var hint = At("Hint", page, Bottom, new Vector2(0, 24) * Px, new Vector2(480, 36) * Px);
            Shape(hint, new Color(0.05f, 0.08f, 0.16f, 0.5f), new Color(0.05f, 0.08f, 0.16f, 0.5f));
            Words("点击 <color=#5fb4ff>皮蛋</color> 或 <color=#ff8fe0>黑妞</color> 创建角色", hint, 25, Color.white).supportRichText = true;
        }

        void Heading(string text, float y)
        {
            for (int side = -1; side <= 1; side += 2)
            {
                var half = At("Band", page, new Vector2(0.5f, 1), new Vector2(side * 105, 30 - y) * Px, new Vector2(210, 60) * Px);
                half.localScale = new Vector3(side, 1, 1);
                Shape(half, new Color(0.15f, 0.3f, 0.55f, 0.55f), new Color(0.15f, 0.3f, 0.55f, 0.55f)).fade = true;
            }
            Label(text, page, new Vector2(0.5f, 1), new Vector2(0, 30 - y) * Px, new Vector2(500, 60) * Px, 52, TextAnchor.MiddleCenter, Color.white, true).Outlined(new Color(0.2f, 0.45f, 0.9f), 3);
        }

        void ShowColors(int character, int paint, int dye)
        {
            dialog = null;
            making = new Outfit(0, character, paint, dye);
            page = Fit(menus.Begin(null, ShowCreate, Menus.Behind.Lobby));
            menus.KartSpot = new Vector2(480, 565);
            menus.Drivers = new[] { new DriverSpot(making.Value, 205, 590, -12) };
            Redress();
            if (toast) toast.SetAsLastSibling();
            var back = Spot("Back", page, 75, 42, 100, 60);
            Press(back, ShowCreate);
            Icon("ui_back", back, Center, Vector2.zero, 110);
            Heading("选择颜色", 55);

            var colors = new[] { (4, "绿"), (5, "青绿"), (6, "蓝"), (7, "紫") };
            var sheet = Menus.Sheet(page, null, Center, new Vector2(425, 10), new Vector2(690, 550));
            void Choices(int row, string caption, int category, string kind, int chosen, Action<int> choose)
            {
                float y = -16 - row * 262;
                Label(caption, sheet, TopLeft, new Vector2(24, y), new Vector2(300, 44), 28, TextAnchor.MiddleLeft, Ink);
                for (int i = 0; i < colors.Length; i++)
                {
                    var (id, name) = colors[i];
                    var card = At(caption + name, sheet, TopLeft, new Vector2(24 + i * 163, y - 46), new Vector2(153, 196));
                    bool on = id == chosen;
                    Clickable(Body(card, on ? Yellow : Pale, on ? new Color(0.98f, 0.7f, 0.1f) : new Color(0.3f, 0.5f, 0.9f)), () => choose(id));
                    ItemPicture.Show(card, Center, new Vector2(0, -14), new Vector2(130, 124), category, id, kind);
                    Label(name, card, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(145, 36), 25, TextAnchor.MiddleCenter, on ? Brown : Color.white);
                }
            }
            Choices(0, "赛车喷漆", 2, "color", paint, id => ShowColors(character, id, dye));
            Choices(1, "车手颜色", 70, "dye", dye, id => ShowColors(character, paint, id));
            Label("全部永久拥有，另送练习用卡丁车", page, BottomRight, new Vector2(-350, 60), new Vector2(600, 40), 25, TextAnchor.MiddleRight, Color.white).Outlined(Ground, 1.5f);
            Push(page, "创建", BottomRight, new Vector2(-24, 28), new Vector2(303, 100), Look.Main, 48, () => Run(async () =>
            {
                await server.TakeStarter(character, paint, dye);
                await server.LoadOwned();
                making = null;
                home();
                Tell("礼包已放进仓库");
            }), true);
        }

        /// <summary>All of such a page is laid out at least 1600 wide and shrinks on narrower screens; the view behind it does the same.</summary>
        RectTransform Fit(RectTransform screen)
        {
            var rect = Stretch("Page", screen);
            rect.anchorMin = rect.anchorMax = Center;
            rect.gameObject.AddComponent<LobbyFit>().Fit(menus);
            return rect;
        }

        bool dressing, anew;

        /// <summary>Paints the kart as it is chosen now, one after the other: the last choice must not be overtaken by what was fetched longer.</summary>
        private protected async void Redress()
        {
            anew = true;
            if (dressing || menus.Dress == null) return;
            dressing = true;
            try { while (anew) { anew = false; await menus.Dress(); } }
            catch (Exception error) { Debug.LogException(error); }
            finally { dressing = false; }
        }

        // ---- the start screen

        private protected virtual void StartScreen(RectTransform screen, RaceEntry race, int best)
        {
            if (multi) { ShowRooms(); return; }
            if (house != null && server.LoggedIn) { menus.AtHome = false; ShowHouse(); return; }
            LeaveHouse();
            Music.Ready();
            page = Fit(screen);
            if (toast) toast.SetAsLastSibling();
            var me = server.Me;

            menus.Drivers = new[] { new DriverSpot(Outfit, 545, 580, -8) };
            Press(At("Driver", page, Center, new Vector2(545 - 640, 360 - 580 + 190) * Px, new Vector2(250, 380) * Px), OpenGarage);
            Press(At("Kart", page, Center, new Vector2(860 - 640, 360 - 470) * Px, new Vector2(330, 210) * Px), OpenGarage);

            var dusk = At("Dusk", page, new Vector2(0.5f, 1), Vector2.zero, new Vector2(800, 58 * Px));
            dusk.anchorMin = new Vector2(0, 1); dusk.anchorMax = Vector2.one;  // and past the notch
            Shape(dusk, new Color(0.06f, 0.16f, 0.4f, 0.55f), new Color(0.06f, 0.16f, 0.4f, 0));

            // The driver, top left.
            var driver = Spot("Driver", page, 118, 45, 236, 84);
            Press(driver, ShowAccount);
            var frame = Spot("Frame", page, 45, 46, 76, 76);
            var face = At("Face", Framed(frame, new Color(0.75f, 0.92f, 1), new Color(0.35f, 0.75f, 1), new Color(0.12f, 0.45f, 0.9f), 8, 4), Center, Vector2.zero, new Vector2(66, 66) * Px);
            ItemPicture.Show(face, Center, Vector2.zero, new Vector2(66, 66) * Px, 1, Worn(1) > 0 ? Worn(1) : 2, "person");
            FacePicture.Show(face, 66 * Px, Outfit, server.Address);
            var name = Spot("Name", page, 183, 18, 184, 26);
            Words(me?.account.nickname ?? "测试", name, 20, Color.white, 0, TextAnchor.MiddleLeft).Outlined(Ground, 1.5f);
            var bar = Spot("Exp", page, 161, 35, 134, 6);
            Round(bar, new Color(0.08f, 0.14f, 0.32f, 0.85f), new Color(0.08f, 0.14f, 0.32f, 0.85f), 3);
            long from = me?.progress.levelExp ?? 0, to = me?.progress.nextLevelExp ?? 0;
            float done = to > from ? Mathf.Clamp01((float)(me.progress.exp - from) / (to - from)) : 1;
            if (done > 0) Round(At("Fill", bar, TopLeft, Vector2.zero, new Vector2(Mathf.Max(6, 134 * done), 6) * Px), Yellow, YellowDeep, 3);
            Words($"Lv. {me?.progress.level ?? 1}", Spot("Level", page, 137, 51, 80, 24), 18, Color.white, 0, TextAnchor.MiddleLeft).Outlined(Ground, 1.5f);

            // The top row.
            void Small(string text, string icon, float x, bool right, Color color, Action pressed)
            {
                var one = Spot(text, page, x, 28, 56, 54, right);
                Press(one, pressed);
                Drawn(icon, one, 34, 0, 8);
                Words(text, one, 17, color, -14).Outlined(Edge, 1.5f);
            }
            Small("教学", "video", 311, false, LabelBlue, menus.ShowControls);
            Small("更多", "grid", 367, false, LabelBlue, ShowAccount);
            Small("概率", "board", 424, false, LabelBlue, () => OpenLuck("odds"));
            Small("领点券", "charge", 562, true, new Color(1, 0.75f, 0.35f), ClaimFree);
            Small("福利", "perks", 613, true, new Color(1, 0.72f, 0.88f), OpenPerks);
            for (int i = 0; i < 3 && me != null; i++)
            {
                string id = new[] { "lucci", "koin", "coupon" }[i];
                var one = Spot(Currency(id).name, page, new[] { 713, 822, 936 }[i], 28, i == 2 ? 100 : 112, 40, true);
                Coin(one, new Vector2(0, 0.5f), Vector2.zero, 30 * Px, id);
                Label(Amount(id).ToString("N0"), one, TopLeft, new Vector2(36 * Px, 0), one.sizeDelta - new Vector2(37 * Px, 0), 27, TextAnchor.MiddleLeft, Color.white).Fitted().Outlined(Ground, 1.5f);
            }
            void Tool(string icon, float x, float size, Action pressed)
            {
                var one = Spot(icon, page, x, 27, 52, 48, true);
                if (pressed != null) Press(one, pressed);
                Drawn(icon, one, size);
            }
            Tool("plus", 1006, 30, ClaimFree);
            Tool("top", 1066, 34, () => NotYet("排行榜"));
            Tool("mail", 1124, 34, OpenPost);
            Tool("gear", 1180, 38, ShowPhoneSettings);
            Tool("wifi", 1248, 22, null);
            foreach (float x in new[] { 1037f, 1213f }) Shape(Spot("Line", page, x, 27, 1, 34, true), new Color(1, 1, 1, 0.25f), new Color(1, 1, 1, 0.25f));

            // The row of events.
            void Event(string text, string icon, float x, Action pressed)
            {
                var one = Spot(text, page, x, 138, 78, 88);
                Press(one, pressed);
                var disc = At("Disc", one, new Vector2(0.5f, 1), new Vector2(0, -2), new Vector2(62, 62) * Px);
                Round(disc, new Color(0.55f, 0.85f, 1, 0.5f), new Color(0.25f, 0.5f, 0.95f, 0.5f), 31 * Px);
                Drawn(icon, disc, 52);
                Words(text, one, 17, Color.white, -30).Outlined(Edge, 2);
            }
            Event("挑战赛", "castle", 72, OpenBattle);
            Event("赛道对决", "versus", 153, () => OpenEvents("duel"));
            Event("签到任务", "letter", 234, () => OpenEvents("attend"));
            Event("在线有礼", "bell", 316, () => OpenEvents("online"));
            Event("天降财神", "banquet", 397, () => OpenEvents("jackpot"));

            Event("开放世界", "house", 478, () => OpenCity(true));

            // An equipped ground pet has a portrait but no flying animation. Keep all three
            // visible here even when a model or chassis has no mount for the equipped item.
            int shown = 0;
            void Badge(int slot, string name, string kind)
            {
                int id = Worn(slot);
                if (id <= 0) return;
                var badge = Spot(name, page, 118 + shown++ * 92, 313, 86, 94);
                Clickable(Round(badge, new Color(0.12f, 0.3f, 0.6f, 0.66f), new Color(0.06f, 0.18f, 0.46f, 0.76f), 14), () => { this.kind = slot; OpenInventory(); });
                ItemPicture.Show(badge, Center, new Vector2(0, 10) * Px, new Vector2(76, 60) * Px, slot, id, kind);
                Words(name, badge, 16, Color.white, -33).Fitted();
            }
            Badge(KartPlate.Slot, "车牌", "plate");
            Badge(21, "宠物", "pet");
            Badge(RiderWear.PetSlot, "飞行宠物", "flyingPet");

            // The task under it.
            var task = Spot("Task", page, 193, 229, 374, 50);
            Round(task, new Color(0.12f, 0.16f, 0.26f, 0.62f), new Color(0.12f, 0.16f, 0.26f, 0.62f), 4);
            var told = Label($"完成一场计时赛   {(best > 0 ? 1 : 0)}/1", task, TopLeft, new Vector2(20, 0), new Vector2(330, 50 * Px), 26, TextAnchor.MiddleLeft, Color.white).Fitted();
            var go = At("Go", task, new Vector2(1, 0.5f), new Vector2(-8, 0), new Vector2(94, 30) * Px);
            Clickable(Round(go, Sky, SkyDeep, 4), () => menus.StartRace?.Invoke());
            go.GetComponent<PressSound>().kind = PageSounds.Kind.start;
            Words(best > 0 ? "再跑一场" : "去完成", go, 19, Color.white);
            CountOnline();
            MarkGifts();
            NameTask(task, told, go);

            // The tab at the left edge.
            var tab = Spot("Tab", page, 13, 338, 80, 154);
            Clickable(Round(tab, new Color(0.3f, 0.65f, 1, 0.92f), new Color(0.15f, 0.42f, 0.9f, 0.92f), 24), ShowAccount);
            Cover(tab, Pattern.Kind.Checker, 60, new Color(1, 1, 1, 0.14f), Pattern.Fade.None, 0, 6);
            Drawn("star", tab, 38, 10);

            // The column at the right, and today's track where the mobile game has its headline.
            var parts = race.trackTitle.Split(' ', 2);
            var headline = Spot("Headline", page, 1122, 121, 162, 58, true);
            Clickable(Shape(headline, new Color(0.9f, 0.32f, 0.36f, 0.95f), new Color(0.68f, 0.13f, 0.22f, 0.95f), 22, -16), OpenTracks);
            if (parts.Length == 2) { Words(parts[0], headline, 19, Color.white, 12); Words(parts[1], headline, 19, Color.white, -12); }
            else Words(race.trackTitle, headline, 20, Color.white).Fitted();
            void Side(string text, string icon, float y, float size, Color color, Color edge, Action pressed)
            {
                var one = Spot(text, page, 1235, y, 84, 86, true);
                Press(one, pressed);
                Drawn(icon, one, size, 0, 10);
                Words(text, one, 21, color, -30).Outlined(edge, 2);
            }
            Side("幸运城", "lucky", 116, 58, new Color(0.95f, 0.85f, 1), new Color(0.42f, 0.14f, 0.7f, 0.95f), () => OpenLuck("treasureHunt"));
            Side("商城", "cart", 197, 50, new Color(1, 0.86f, 0.35f), new Color(0.45f, 0.24f, 0.02f, 0.95f), OpenShop);
            Side("活动", "gift", 285, 50, Color.white, Edge, () => OpenEvents());
            Side("通行证", "lock", 373, 42, Color.white, Edge, OpenPass);

            // What the mobile game's players say here is about the race in this one.
            var news = Spot("News", page, 192, 605, 350, 54, false, true);
            var ground = Shape(news, new Color(0.1f, 0.14f, 0.22f, 0.72f), new Color(0.1f, 0.14f, 0.22f, 0.72f));
            ground.fade = true;
            Icon("home_chat", news, new Vector2(0, 0.5f), new Vector2(10, 0), 44).preserveAspect = true;
            Shape(At("Line", news, new Vector2(0, 0.5f), new Vector2(68, 0), new Vector2(1.5f, 50)), new Color(1, 1, 1, 0.25f), new Color(1, 1, 1, 0.25f));
            var sign = At("Sign", news, TopLeft, new Vector2(84, -8), new Vector2(66, 26));
            Round(sign, Sky, SkyDeep, 4);
            Label("赛事", sign, Center, Vector2.zero, sign.sizeDelta, 21, TextAnchor.MiddleCenter, Color.white);
            Label($"{race.trackTitle}   {race.laps} 圈", news, TopLeft, new Vector2(160, -4), new Vector2(290, 34), 23, TextAnchor.MiddleLeft, LabelBlue);
            Label(best > 0 ? $"{race.kartTitle}   最好 {RaceHud.Exact(best)}" : $"{race.kartTitle}   还没有成绩", news, TopLeft, new Vector2(84, -34), new Vector2(360, 32), 23, TextAnchor.MiddleLeft, Color.white);

            Navigation(best == 0);
            var many = Spot("Multi", page, 1140, 592, 242, 54, true, true);
            Clickable(Round(many, Sky, SkyDeep, 8), () => OpenRooms());
            Cover(many, Pattern.Kind.Checker, 54, new Color(1, 1, 1, 0.1f), Pattern.Fade.ToLeft, 0.5f, 3);
            Label("多人游戏", many, Center, Vector2.zero, many.sizeDelta, 40, TextAnchor.MiddleCenter, Color.white, true);
            var start = Spot("Start", page, 1140, 667, 242, 80, true, true);
            Clickable(Round(start, new Color(1, 0.86f, 0.24f), new Color(1, 0.79f, 0.16f), 8), OpenTracks);
            start.gameObject.AddComponent<RectMask2D>();
            for (int i = 0; i < 3; i++)
                // Faint arrows run along the button: each of an upper and a lower half.
                for (int half = 0; half < 2; half++)
                {
                    var color = new Color(1, 0.95f, 0.55f, 0.42f);
                    float lean = half == 0 ? -36 : 36;
                    Shape(At("Arrow", start, new Vector2(0, half == 0 ? 1 : 0), new Vector2(14 + i * 100, 0), new Vector2(86, 50)), color, color, -lean, -lean);
                }
            Label("开始游戏", start, Center, Vector2.zero, start.sizeDelta, 56, TextAnchor.MiddleCenter, Brown, true);
        }

        void Navigation(bool taskOpen)
        {
            var nav = At("Nav", page, BottomLeft, Vector2.zero, new Vector2(0, 67 * Px));
            nav.anchorMax = new Vector2(1, 0);
            nav.offsetMin = new Vector2(17, 15) * Px; nav.offsetMax = new Vector2(-283, 82) * Px;
            Shape(nav, new Color(0.11f, 0.22f, 0.36f, 0.93f), new Color(0.09f, 0.2f, 0.34f, 0.93f));
            foreach (var (corner, x) in new[] { (BottomLeft, -10f), (BottomRight, 10f) })
                Shape(At("End", nav, corner, new Vector2(x, 14) * Px, new Vector2(5, 42) * Px), new Color(0.5f, 0.97f, 1), new Color(0.3f, 0.85f, 1));
            foreach (float y in new[] { 0f, 1f })
            {
                var line = At("Line", nav, new Vector2(0, y), Vector2.zero, new Vector2(0, 2.5f));
                line.anchorMax = new Vector2(1, y);
                Shape(line, new Color(0.3f, 0.7f, 0.95f, y == 0 ? 1 : 0.35f), new Color(0.3f, 0.7f, 0.95f, y == 0 ? 1 : 0.35f));
            }
            var ways = new (string name, string icon, Action pressed)[]
            {
                ("潜能", "lock", null), ("练习", "cards", () => menus.StartRace?.Invoke()), ("功勋", "lock", null), ("社交", "people", () => OpenSocial()),
                ("俱乐部", "hexagon", OpenClubs), ("家园", "house", () => OpenHouse()), ("任务", "bulb", OpenTasks), ("仓库", "wheel", OpenInventory),
            };
            for (int i = 0; i < ways.Length; i++)
            {
                var (name, icon, pressed) = ways[i];
                var way = Stretch(name, nav);
                way.anchorMin = new Vector2((float)i / ways.Length, 0); way.anchorMax = new Vector2((i + 1f) / ways.Length, 1);
                way.offsetMin = new Vector2(2, 4); way.offsetMax = new Vector2(-2, -4);
                Clickable(Shape(way, new Color(1, 1, 1, 0.03f), new Color(0.2f, 0.45f, 0.7f, 0.2f)), pressed ?? (() => NotYet(name)));
                Icon("home_" + icon, way, new Vector2(0, 0.5f), new Vector2(4, 0), 56).preserveAspect = true;
                Label(name, way, new Vector2(0, 0.5f), new Vector2(58, 0), new Vector2(92, 76), 28, TextAnchor.MiddleCenter, Color.white);
                if (name == "任务" && taskOpen) Icon("home_badge", way, TopRight, new Vector2(-2, 14), 34).preserveAspect = true;
                if (name == "社交") { talkMark = Icon("home_badge", way, TopRight, new Vector2(-2, 14), 34); (talkMark.preserveAspect, talkMark.enabled) = (true, News); }
            }
        }
    }

    /// <summary>Keeps the start screen's measure when a window is resized or a phone unfolded.</summary>
    public sealed class LobbyFit : MonoBehaviour
    {
        Menus menus;

        public void Fit(Menus value) { menus = value; Update(); }

        void Update()
        {
            float scale = menus.LobbyScale;
            transform.localScale = new Vector3(scale, scale, 1);
            ((RectTransform)transform).sizeDelta = menus.Safe.rect.size / scale;
        }
    }
}
