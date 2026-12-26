using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
#pragma warning disable 0649  // filled in from webui.json (tools/webui_home.py)
    public sealed class WebShow { public long from, until; public string picture, name; }
    public sealed class WebButton { public string name, label; public float[] at, text; }
    public sealed class WebMenu { public float width, height; public WebButton[] rows; public string title; }
    public sealed class WebRoom { public int id, bytes; public bool standard; public string title, hash; public float[] camera, target, rider, kart; public float riderYaw, kartYaw, kartScale; }
    public sealed class WebHome { public WebShow[] promo, popup, still; public string[] gloves; public WebButton[] bar; public WebMenu menu; public int banners; public WebRoom room; public WebRoom[] rooms; }
#pragma warning restore 0649

    /// <summary>What is on every desktop page: the bar below with the start button's menu and the tips over it, and short notices.</summary>
    sealed partial class DesktopPages
    {
        const int TipBlue = 0x546481;
        const string QuickKey = ".quick";
        const int MostQuick = 7;

        /// <summary>The shortcuts of the lobby; `rooms` lead to a list of rooms.</summary>
        static readonly (string id, string title, bool rooms)[] quicks =
        {
            ("aiRanking", "AI 大赛", false), ("aiTraining", "AI 训练室", false), ("city", "卡丁城", true), ("speedIndi", "竞速个人赛", true), ("speedIndiInfinit", "无限加速个人赛", true),
            ("timeAttack", "计时挑战赛", false), ("mapEditor", "地图工坊", false), ("competitive", "竞争排位赛", false), ("trackDuel", "赛道对决", false), ("speedTeam", "竞速组队赛", true),
            ("speedTeamInfinit", "无限加速组队赛", true), ("itemIndi", "个人道具赛", true), ("itemTeam", "组队道具赛", true), ("grip", "抓地模式", true), ("shadow", "幽灵模式", true),
            ("brave", "勇者组队竞速赛", true), ("deathmatch", "死斗模式", true), ("roadblock", "挡人模式", true), ("giant", "巨人模式", true), ("tierSpeed", "个人竞速等级赛", true),
            ("tierItem", "个人道具等级赛", true), ("rpSpeed", "个人 RP 竞速", true), ("rpItem", "个人 RP 道具", true), ("rp", "RP竞速", true),
        };
        static readonly string[] firstQuicks = { "aiRanking", "aiTraining", "city", "speedIndi", "speedIndiInfinit", "timeAttack", "mapEditor" };
        static readonly Notice[] updates =
        {
            new() { title = "竞速与道具赛更新", message = "多人游戏新增个人等级赛|竞速和道具均可参加|单人游戏可挑战竞争排位赛" },
            new() { title = "跑跑通行证与活动", message = "大厅查看通行证和签到任务|繁荣兑换所和合成已开放|限时活动请查看开放时间" },
            new() { title = "故事模式更新", message = "登录后同步 53 章故事进度|首次通关可领取奖励|多人目标按比赛结算累计" },
            new() { title = "耀竹城更新", message = "新增 9 辆迅赛车、7 张地图|单人游戏 → 故事模式|《未知的尖端城市》共 20 关" },
        };

        RectTransform menu, tips;
        RawImage alert;
        Notice[] notices = Array.Empty<Notice>();
        string noticesSeen = "";
        int tipPage;
        bool tipsOpen, tipsMade;
        /// <summary>The page on which their button opened the tips for the first time: there they hide the box for the language.</summary>
        RectTransform tipsAt;

        // ---- the bar

        void Bar()
        {
            WebUi.Draw(page, "ui/home-bar", 0, 834, 1600, 66).raycastTarget = true;
            var buttons = WebUi.Data.home.bar;
            tray.Clear();
            for (int i = 0; i < buttons.Length; i++)
            {
                var button = buttons[i];
                RectTransform rect = null;
                rect = WebUi.Press(page, button.name switch { "gotoHome" => "大厅", "startButton" => "全部菜单", _ => button.label }, button.at[0], 834 + button.at[1], button.at[2], button.at[3], () =>
                {
                    WebFocus.typed &= onPage.name == rect.name && onPage.shown;
                    onPage.name = rect.name;
                    Tray(button.name);
                }, $"home-bar{i}");
                tray.Add(rect);
                Titled.Add(rect, menus.Safe, () => button.label);
                Heard.Of(rect, true, true);  // on the silent pages too
                if (button.name != "messengerButton") continue;
                alert = WebUi.Draw(page, "ui/home-alert", button.at[0] + 11, 834 + button.at[1] - 6, 20, 21);
                alert.enabled = talks?.Alert == true;  // something unread or a friend's request
            }
            ShowAsides();
            if (tipsOpen) DrawTips();
        }

        /// <summary>What was pressed while the shop closes, which takes a moment when its kart was tried on.</summary>
        Action after;
        void Follow() { var then = after; after = null; then?.Invoke(); }

        void Tray(string name)
        {
            // The shop lies over the page it was opened from: every other button closes it first.
            if (within == "shop" && name != "messengerButton") { if (name != "상점") { (after, onPage.name) = (() => Tray(name), null); Go(view); } return; }
            // 小屋 stays open only under the shop and the chats.
            if (house != null && name is not ("상점" or "messengerButton"))
            {
                if (name == "마이룸" && house.GoHome()) return;
                CloseHouse();
                if (name == "마이룸") return;
            }
            switch (name)
            {
                case "startButton": ToggleMenu(false); break;
                case "gotoHome": LeaveRooms(() => Go("lobby")); break;
                case "multiplay": if (!multi) OpenRooms(); else if (page != lobbyPage) home(); break;
                case "singleplay": if (within != "single" || view == "ready") LeaveRooms(() => Go("single")); break;
                case "마이룸": OpenHouse(); break;
                case "상점": Change(OpenShop); break;
                case "파츠": Change(OpenGarage); break;
                case "설정": ShowSettings(); break;
                case "noticer": ToggleTips(); break;
                case "선물함": OpenGifts(); break;
                case "endUpButton": if (multi) Tell("请先离开多人游戏"); else Question("结束", "退出游戏并返回登录界面？", LogOut); break;
                case "goRewardBox": OpenRewards(); break;
                case "toggle_gchat": ToggleChat(); break;
                case "messengerButton": ToggleFriends(); break;
                case "findRiderButton": FindRider(); break;
                case "club": OpenClub(); break;
                case "goKartPass": OpenSeason("pass"); break;
                case "questDialog": OpenQuests(); break;
                default: NotYet((WebUi.Data.home.bar.FirstOrDefault(one => one.name == name) ?? WebUi.Data.home.menu.rows.First(one => one.name == name)).label); break;
            }
        }

        // ---- the menu of the start button

        void ToggleMenu(bool languages)
        {
            bool shown = menu;
            CloseMenu();
            if (shown && !languages) return;
            var home = WebUi.Data.home;
            float wide = home.menu.width, high = home.menu.height;
            menu = WebUi.Box("Menu", page, 0, 0, 1600, 900);
            WebFocus.byKey = WebFocus.typed;
            Heard.Of(menu, false, true);
            WebUi.Press(menu, "Outside", 0, 0, 1600, 900, CloseMenu);
            var focused = new FocusOn { name = "Menu" };
            // The line lies under the menu.
            GameObject Around(RectTransform place) { var rim = Rim(place, 1 / place.lossyScale.x, 0x005fcc); rim.transform.SetSiblingIndex(1); return rim; }
            var focus = WebFocus.Add(menu, focused, () => menu.GetComponentsInChildren<Button>().Select(one => new Stop { name = one.transform.parent.name + one.name, place = (RectTransform)one.transform })
                .Prepend(new Stop { name = "Menu", place = menu, rim = Around }).Skip(focused.name == "Menu" ? 0 : 1));
            menu.gameObject.AddComponent<HomeKeys>().Set(CloseMenu, () => focus.Press(CloseMenu));
            int Icon(string name) => Array.FindIndex(home.menu.rows, row => row.name == name);
            // Heard are the rows that press a button of the bar, and the shortcuts.
            void Column(int number, string title, List<(int icon, string label, Action go, bool heard)> rows)
            {
                float height = rows.Count * high + 48;
                var box = WebUi.Box(title, menu, number * (wide + 16), 834 - height, wide + 16, height);
                WebUi.Draw(box, $"ui/home-menu-box{rows.Count}", 0, 0, wide + 16, height).raycastTarget = true;
                WebUi.Say(box, title, 0, 0, wide + 16, 40, 16, 0xffffff, TextAnchor.MiddleCenter);
                for (int i = 0; i < rows.Count; i++)
                {
                    var (icon, label, go, heard) = rows[i];
                    var row = WebUi.Press(box, "≡" + label, 8, 40 + i * high, wide, high, () => { if (go == null) return; if (label != "语言") CloseMenu(); go(); });
                    if (!heard) Heard.Of(row, false, false);
                    string look = $"ui/home-menu-row{icon}-";
                    var face = WebUi.Draw(row, look + (go == null ? 3 : 0), 0, 0, wide, high);
                    var at = home.menu.rows[icon].text;
                    int usual = label == "한국어" ? 0x79849a : 0x8792a7;
                    // The web has the Korean one from another font.
                    var words = Wide(WebUi.Say(row, label, at[0], at[1], wide - at[0], high, 16, usual, heavy: label != "한국어"), label == "한국어" ? 0.86f : 1);
                    if (go == null) continue;
                    row.gameObject.AddComponent<Touched>().show = state =>
                    {
                        face.texture = WebUi.Picture(look + state);
                        words.color = WebUi.Hex(state == 0 ? usual : 0x2481ff);
                    };
                }
            }
            var first = home.menu.rows.Select((row, i) => (i, row.label, (Action)(() => Tray(row.name)), row.name is not ("riderGuide" or "선물함" or "endUpButton"))).ToList();
            first.Insert(Icon("설정"), (Icon("선물함"), "跑跑通行证", () => Tray("goKartPass"), false));
            Column(0, home.menu.title, first);
            if (!AtLobby) return;
            var second = Quicks().Select(id => quicks.First(quick => quick.id == id)).Select(quick => (Icon(quick.rooms ? "multiplay" : "singleplay"), quick.title, (Action)(() => Quick(quick.id)), true)).ToList();
            second.Add((Icon("설정"), "快速进入设置", ShowQuickSettings, false));
            second.Add((Icon("설정"), "语言", () => { bool open = menu.Find("语言"); CloseMenu(); ToggleMenu(!open); }, false));
            Column(1, "快速进入", second);
            if (languages) Column(2, "语言", new() { (Icon("설정"), "中文", null, false), (Icon("설정"), "English", () => Language("English"), false), (Icon("설정"), "한국어", () => Language("한국어"), false) });
        }

        void CloseMenu()
        {
            if (menu) { menu.gameObject.SetActive(false); UnityEngine.Object.Destroy(menu.gameObject); onPage.shown = WebFocus.byKey; }
            menu = null;
        }

        /// <summary>This client has its words only in Chinese.</summary>
        void Language(string language) => NotYet(language);

        // ---- the shortcuts

        bool OwnServer => Uri.TryCreate(server.Address, UriKind.Absolute, out var place) && place.Host is "localhost" or "127.0.0.1" or "::1" or "[::1]";
        string[] Offered() => quicks.Select(quick => quick.id).Where(id => id != "aiTraining" || OwnServer).ToArray();

        string[] Quicks()
        {
            var offered = Offered();
            var saved = PlayerPrefs.GetString(Server.Place + QuickKey, "").Split(',').Where(offered.Contains).Take(MostQuick).ToArray();
            return saved.Length > 0 ? saved : offered.Where(firstQuicks.Contains).ToArray();
        }

        void Quick(string id)
        {
            if (id == "timeAttack") LeaveRooms(() => Go("ready"));
            else if (id == "trackDuel") LeaveRooms(() => { Go("ready"); dueling = true; ShowReady(false); });
            else if (id == "competitive") LeaveRooms(OpenContest);
            else if (RoomModes.All.Any(one => one.id == id && !one.elsewhere)) OpenRooms(id);
            else if (id is "speedIndiInfinit" or "speedTeamInfinit") OpenRooms("speedInfinit");
            else if (id == "city") OpenCity(true);
            else NotYet(quicks.First(quick => quick.id == id).title);
        }

        // ---- the tips

        void ToggleTips()
        {
            if (tipsOpen) { HideTips(); return; }
            tipPage = notices.Length;  // the client's own first page
            if (!tipsMade) tipsAt = page;
            tipsOpen = tipsMade = true;
            DrawTips();
        }

        void HideTips()
        {
            tipsOpen = false;
            if (tips) UnityEngine.Object.Destroy(tips.gameObject);
        }

        /// <summary>The server's reminders; new ones open the window by themselves.</summary>
        async Awaitable ReadNotices()
        {
            var found = await server.Notices();
            int own = tipPage - notices.Length;
            notices = found;
            tipPage = own >= 0 ? notices.Length + own : Mathf.Clamp(tipPage, 0, Mathf.Max(0, notices.Length - 1));
            string key = string.Join("\n", notices.Select(notice => $"{notice.title}\t{notice.message}"));
            if (key != noticesSeen && notices.Length > 0) (noticesSeen, tipPage, tipsOpen, tipsMade) = (key, 0, true, true);
            if (tipsOpen && page && server.LoggedIn) DrawTips();
        }

        void DrawTips()
        {
            if (tips) UnityEngine.Object.Destroy(tips.gameObject);
            var box = tips = WebUi.Box("Tips", page, 0, 0, 1600, 834);
            Heard.Of(box, false, true);
            box.gameObject.AddComponent<Front>().Set(() => preview ? preview : dialog ? dialog : menu ? menu : behind ? page : null);
            var strip = new Color(0.075f, 0.105f, 0.16f, 0.92f);
            WebUi.Fill(box, 58, 651, 84, 22, strip, true);
            int pages = notices.Length + updates.Length;
            void Arrow(string name, string picture, float x, int step)
            {
                WebUi.Draw(box, $"ui/home-{picture}", x + 2, 654, 13, 17);
                WebUi.Press(box, name, x, 653, 16, 18, () => { tipPage = (tipPage + step + pages) % pages; DrawTips(); }, "home-tip-" + picture[0]);
            }
            Arrow("上一条", "left", 62, -1);
            Arrow("下一条", "right", 121, 1);
            Thick(WebUi.Say(box, $"{tipPage + 1}/{pages}", 78, 651, 43, 22, 14, 0xffffff, TextAnchor.MiddleCenter));
            WebUi.Page(box, "home-tip");
            Smooth(box, "Point", 183.8f, 819, 14.4f, 11.5f, Color.white, (x, y) => (0.5f - Mathf.Abs(x - 0.5f)) * 2 - (1 - y));
            var notice = tipPage < notices.Length ? notices[tipPage] : updates[tipPage - notices.Length];
            var title = Thick(WebUi.Say(box, "", 58, 675, 258, 22, 14, TipBlue, TextAnchor.MiddleCenter));
            Wrap(title, notice.title, 257.4f);
            title.lineSpacing = 18.3f / (title.font.lineHeight * 14f / title.font.fontSize);
            var words = Thick(WebUi.Say(box, "", 58, 705, 257.4f, 113, 14, TipBlue, TextAnchor.MiddleCenter));
            Wrap(words, notice.message, 257.4f);
            words.lineSpacing = 19 / (words.font.lineHeight * 14f / words.font.fontSize);
            string leads = notice.kind switch { "rewardBox" => "奖励箱", "giftBox" => "礼物箱", "quest" => "任务", _ => null };
            if (leads != null) WebUi.Press(box, notice.title, 58, 706, 262, 113, () => { HideTips(); if (leads == "礼物箱") OpenGifts(); else if (leads == "奖励箱") OpenRewards(); else OpenQuests(); });
            Heard.Of(WebUi.Press(box, "关闭提示", 294, 678, 22, 22, HideTips, "home-tip-x"), false, false);
        }

        /// <summary>Breaks a text into lines as the web does: at |, between letters or whole Latin words; closing signs hang over the edge.</summary>
        static void Wrap(Text label, string text, float width)
        {
            float Long() => label.TryGetComponent<Spaced>(out var spaced) ? spaced.Length(label.text) : label.preferredWidth;
            var lines = new List<string>();
            foreach (string paragraph in text.Split('|', '\n'))
            {
                string line = "";
                foreach (Match piece in Regex.Matches(paragraph, @"[A-Za-z0-9_.\-/:%#+@&]+|."))
                {
                    label.text = line + piece.Value;
                    if (line == "" || "，。、；：？！）》」』】,.;:?!)%".Contains(piece.Value) || Long() <= width) { line = label.text; continue; }
                    lines.Add(line);
                    line = piece.Value.TrimStart();
                }
                lines.Add(line);
            }
            label.text = string.Join("\n", lines);
        }

        // ---- notices and questions

        /// <summary>The black plate at the upper middle.</summary>
        private protected override void Tell(string text) { if (server.Ended == null) Tell(text, AtLobby ? 2.6f : 3); }  // that one has a message of its own

        private protected override void Trouble(string text) { if (server.Ended == null) Tell(text, 5); }

        async void Tell(string text, float seconds)
        {
            if (toast) UnityEngine.Object.Destroy(toast.gameObject);
            var mine = toast = Plate(startup ? startup.Stage : menus.Safe, text);
            for (float end = Time.realtimeSinceStartup + seconds; mine && Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
            if (mine) UnityEngine.Object.Destroy(mine.gameObject);
        }

        /// <summary>The notice itself, on a stage of 1600 by 900.</summary>
        internal static RectTransform Plate(Transform stage, string text)
        {
            const float width = 640;
            var mine = WebUi.Box("Toast", stage, 800 - width / 2, 120, width, 62);
            var words = WebUi.Say(mine, text, 44, 5, width - 68, 62, 18, 0xffffff, TextAnchor.MiddleCenter);
            words.lineSpacing = 26 / (words.font.lineHeight * 18f / words.font.fontSize);
            Thick(words).Outlined(Color.black, 1);
            Wrap(words, text, width - 68);
            int lines = words.text.Split('\n').Length;
            float height = 36 + 26 * lines;
            if (lines <= 3) WebUi.Draw(mine, "ui/home-toast" + lines, 0, 0, width, height).transform.SetAsFirstSibling();
            else ShopUi.Frame(mine, "home-toast3", 0, 0, width, height, 24, 24, 24, 24).transform.SetAsFirstSibling();
            words.rectTransform.sizeDelta = new Vector2(width - 68, height);
            return mine;
        }

        /// <summary>The web client's message box: Enter is yes, Escape is no.</summary>
        void Question(string title, string question, Action yes)
        {
            bool start = desk.AtHome;
            desk.AtHome = false;  // Enter belongs to the box, not to the race
            var window = Dialog("Question", "home-ask");
            Heard.Of(window, false, false);
            WebUi.Say(window, title, 574, 346, 452, 32, 20, 0xffffff, TextAnchor.MiddleCenter);
            WebUi.Say(window, question, 594, 442, 412, 22, 16, Navy, TextAnchor.MiddleCenter);
            void No() { desk.AtHome = start; Shut(); }
            void Yes() { No(); yes(); }
            WebUi.Press(window, "确定", 663, 498, 132, 40, Yes, "home-ask-yes");
            WebUi.Press(window, "取消", 805, 498, 132, 40, No, "home-ask-no");
            WebUi.Say(window, "确定", 663, 498, 132, 40, 16, 0xffffff, TextAnchor.MiddleCenter);
            WebUi.Say(window, "取消", 805, 498, 132, 40, 16, 0x3c3c3c, TextAnchor.MiddleCenter);
            var focus = WebFocus.Add(window, new FocusOn { name = "确定", lit = true }, () => Named(window, "确定", "取消"));
            window.gameObject.AddComponent<HomeKeys>().Set(No, () => focus.Press(Yes));
        }

        static readonly Dictionary<string, Texture2D> smooths = new();

        /// <summary>A small shape without jagged edges: `inside` tells from 0 to 1 of each point, from the lower left, how far within it lies.</summary>
        static RawImage Smooth(Transform parent, string name, float x, float y, float width, float height, Color color, Func<float, float, float> inside)
        {
            if (!smooths.TryGetValue(name, out var shape))
            {
                const int size = 64;
                shape = smooths[name] = new Texture2D(size, size, TextureFormat.RGBA32, true) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Trilinear };
                for (int i = 0; i < size * size; i++) shape.SetPixel(i % size, i / size, new Color(1, 1, 1, Mathf.Clamp01(inside((i % size + 0.5f) / size, (i / size + 0.5f) / size) * size / 2 + 0.5f)));
                shape.Apply(true, true);
            }
            var image = WebUi.Box(name, parent, x, y, width, height).gameObject.AddComponent<RawImage>();
            (image.texture, image.color, image.raycastTarget) = (shape, color, false);
            return image;
        }

        static RawImage Disc(Transform parent, float x, float y, float size, Color color) =>
            Smooth(parent, "Disc", x - size / 2, y - size / 2, size, size, color, (u, v) => 1 - 2 * new Vector2(u - 0.5f, v - 0.5f).magnitude);

        /// <summary>Keeps something above what a page drew after it, but below its windows.</summary>
        sealed class Front : MonoBehaviour
        {
            Func<RectTransform> above;
            public void Set(Func<RectTransform> above) => this.above = above;
            void LateUpdate()
            {
                var other = above();
                int at = other && other.parent == transform.parent ? other.GetSiblingIndex() : transform.parent.childCount;
                if (transform.GetSiblingIndex() != at - 1) transform.SetSiblingIndex(at > transform.GetSiblingIndex() ? at - 1 : at);
            }
        }

        /// <summary>Tells the state of a place: 0 left alone, 1 with the mouse on it, 2 pressed.</summary>
        sealed class Touched : MonoBehaviour, ILit, IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler, IPointerUpHandler
        {
            public Action<int> show;
            bool on;
            public void Light(int? state) => show(state ?? (on ? 1 : 0));
            public void OnPointerEnter(PointerEventData _) { on = true; show(1); }
            public void OnPointerExit(PointerEventData _) { on = false; show(0); }
            public void OnPointerDown(PointerEventData _) => show(2);
            public void OnPointerUp(PointerEventData _) => show(on ? 1 : 0);
        }

        /// <summary>Does something again and again.</summary>
        sealed class Repeats : MonoBehaviour
        {
            float seconds, left;
            Action act;
            public static Repeats Add(Component on, float seconds, Action act)
            {
                var one = on.gameObject.AddComponent<Repeats>();
                (one.seconds, one.left, one.act) = (seconds, seconds, act);
                return one;
            }
            public void Again() => left = seconds;
            void Update() { if ((left -= Time.unscaledDeltaTime) > 0) return; left = seconds; act(); }
        }

        /// <summary>The small sign a browser shows beside the mouse after a moment.</summary>
        sealed class Titled : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler, IPointerDownHandler
        {
            const float Delay = 0.6f;
            static Titled shown;
            RectTransform stage, sign;
            Func<string> text;
            Vector2 place;
            float due;

            public static void Add(Component on, RectTransform stage, Func<string> text)
            {
                var one = on.gameObject.AddComponent<Titled>();
                (one.stage, one.text) = (stage, text);
            }

            public void OnPointerEnter(PointerEventData data)
            {
                // Of places within each other only the innermost tells.
                var hit = data.pointerCurrentRaycast.gameObject;
                if (!hit || hit.GetComponentInParent<Titled>() == this) (place, due) = (data.position, Time.unscaledTime + Delay);
            }
            public void OnPointerExit(PointerEventData data)
            {
                Hide();
                // Back in the place around it, that one tells again.
                if (transform.parent.GetComponentInParent<Titled>() is { } outer && RectTransformUtility.RectangleContainsScreenPoint((RectTransform)outer.transform, data.position)) (outer.place, outer.due) = (data.position, Time.unscaledTime + Delay);
            }
            public void OnPointerDown(PointerEventData _) => Hide();
            void OnDisable() => Hide();
            void Hide() { due = 0; if (sign) Destroy(sign.gameObject); }

            void Update()
            {
                if (due == 0 || Time.unscaledTime < due) return;
                due = 0;
                string words = text();
                if (string.IsNullOrEmpty(words)) return;
                if (shown) shown.Hide();
                shown = this;
                RectTransformUtility.ScreenPointToLocalPointInRectangle(stage, place, null, out var at);
                sign = WebUi.Box("Title", stage, 0, 0, 10, 10);
                UiKit.Round(sign, WebUi.Hex(0x8f939b), WebUi.Hex(0x8f939b), 4);
                var inside = WebUi.Box("Inside", sign, 1, 1, 8, 8);
                UiKit.Round(inside, WebUi.Hex(0xf7f7f8), WebUi.Hex(0xf7f7f8), 3);
                var label = WebUi.Say(sign, words, 8, 0, 10, 10, 12, 0x2b2f36, heavy: false);
                var size = new Vector2(label.preferredWidth + 16, label.preferredHeight + 8);
                (sign.sizeDelta, inside.sizeDelta, label.rectTransform.sizeDelta) = (size, size - Vector2.one * 2, size);
                float x = Mathf.Clamp(at.x - stage.rect.xMin + 8, 4, 1596 - size.x), y = stage.rect.yMax - at.y + 20;
                if (y + size.y > 896) y -= size.y + 28;
                sign.anchoredPosition = new Vector2(x, -y);
            }
        }
    }
}
