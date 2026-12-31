using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>
    /// The frame of all screens, and the screens around a race: loading, lobby, pause and result. The look is that of the
    /// mobile game: a dark bar with a slanted title, a column at the left whose chosen entry is a bright blue check,
    /// light framed cards, yellow buttons for the main thing and light blue ones for the rest.
    /// </summary>
    public class Menus
    {
        internal const float Left = 48, SideWidth = 210;
        const float Beyond = 300;

        /// <summary>What lies behind a screen: the race course (clear in the lobby), a darkened race, a page of its own, or the title picture.</summary>
        internal enum Behind { Course, Lobby, Dimmed, Page, Art }

        readonly GameObject root, bar, back;
        readonly RectTransform backgrounds;
        readonly bool touch;
        readonly Text heading;
        RectTransform screen;
        GameObject background;
        RectTransform progress;
        DriftLoading loading;
        Text step, reward;
        string rewardText;
        Action goBack;
        string sidePage;
        float sideAt;

        public RectTransform Safe { get; }
        public Action StartRace, Resume, Restart, Home;
        /// <summary>The race that ended was for something that counts once.</summary>
        public bool Once;
        internal bool EditingTouch { get; private set; }
        /// <summary>The page whose task the race was, and whether it was met; null after any other race.</summary>
        public (string title, bool met)? Mission;
        /// <summary>Races on this track, once it is there; shows what is worn now on the kart in the view.</summary>
        public Action<TrackEntry> RaceOn;
        internal Action<SoloTask> RaceTask;
        public Func<Awaitable> Dress;
        /// <summary>The best time on a track in ms, or 0; and the track that is set up now.</summary>
        public Func<string, int> Best;
        public string Track;
        /// <summary>The garage is up: the kart with its driver in the view's left half.</summary>
        public bool Showcase { get; internal set; }
        /// <summary>Where the kart stands alone and is turned by hand, or null.</summary>
        internal KartBooth Booth { get; set; }
        /// <summary>Fills the start screen: the race it leads to, and its best time or 0.</summary>
        public Action<RectTransform, RaceEntry, int> Lobby;
        /// <summary>The lobby is up, where Enter starts the race.</summary>
        public bool AtHome { get; protected internal set; }
        /// <summary>The kart stands in the view behind the start screen.</summary>
        public bool KartShown { get; internal set; }
        /// <summary>Where its middle is on the page (1280 × 720 pixels), and the drivers who stand beside it.</summary>
        public Vector2 KartSpot { get; internal set; } = LobbyKart;
        public DriverSpot[] Drivers { get; internal set; }
        internal static readonly Vector2 LobbyKart = new(855, 558);
        /// <summary>What lies behind this page, as large as the screen.</summary>
        internal Transform Backdrop => background.transform;
        /// <summary>The middle of the pages, off the screen's where a notch takes something at one side, in the interface's units.</summary>
        public Vector2 Middle => (Vector2)Safe.parent.InverseTransformPoint(Safe.TransformPoint(Safe.rect.center)) - ((RectTransform)Safe.parent).rect.center;
        public float Height => ((RectTransform)Safe.parent).rect.height;
        /// <summary>The start screen, or the pages where the driver is made.</summary>
        public bool InLobby { get; private set; }
        /// <summary>The start screen is laid out 1600 wide; on narrower screens all of it shrinks by this.</summary>
        public float LobbyScale => Mathf.Min(1, Safe.rect.width / 1600);

        public Menus(Transform canvas, bool touch)
        {
            this.touch = touch;
            var rect = Stretch("Menus", canvas);
            root = rect.gameObject;
            backgrounds = Stretch("Backgrounds", rect);
            var top = At("Bar", rect, new Vector2(0.5f, 1), Vector2.zero, new Vector2(0, 84));
            top.anchorMin = new Vector2(0, 1); top.anchorMax = Vector2.one;
            Shape(top, new Color(0.09f, 0.13f, 0.28f, 0.95f), new Color(0.13f, 0.2f, 0.4f, 0.9f));
            bar = top.gameObject;
            Safe = Stretch("SafeArea", rect);
            var arrow = Icon("ui_back", Safe, TopLeft, new Vector2(Left - 14, 4), 92);
            arrow.enabled = true;
            Clickable(arrow, Back);
            arrow.raycastPadding = new Vector4(-30, -10, -20, 0);
            back = arrow.gameObject;
            heading = Label("", Safe, TopLeft, Vector2.zero, new Vector2(600, 80), 42, TextAnchor.MiddleLeft, Color.white, true)
                .Outlined(new Color(0.16f, 0.42f, 0.95f), 2.5f);
        }

        public void Back() { if (root.activeSelf) goBack?.Invoke(); }

        public virtual void Hide()
        {
            EditingTouch = false;
            root.SetActive(false);
            if (loading) UnityEngine.Object.Destroy(loading.gameObject);
            loading = null;
            progress = null;
            rewardText = null;
        }

        /// <summary>Clears the last screen. Without a title there is no bar, without `backTo` no arrow.</summary>
        internal RectTransform Begin(string title, Action backTo, Behind behind, bool literal = false)
        {
            EditingTouch = false;
            AtHome = false;
            KartShown = true;
            (KartSpot, Drivers, Booth) = (LobbyKart, null, null);
            Showcase = false;
            InLobby = behind == Behind.Lobby;
            progress = null;
            loading = null;
            root.SetActive(true);
            if (screen) UnityEngine.Object.Destroy(screen.gameObject);
            if (background) UnityEngine.Object.Destroy(background);
            screen = Stretch("Screen", Safe);
            var cover = Stretch("Cover", backgrounds);
            background = cover.gameObject;
            var (above, below) = behind switch
            {
                Behind.Course => (new Color(0.1f, 0.3f, 0.6f, 0.12f), new Color(0.05f, 0.1f, 0.25f, 0.45f)),
                Behind.Lobby => (Color.clear, Color.clear),
                Behind.Dimmed => (new Color(0.08f, 0.13f, 0.3f, 0.88f), new Color(0.12f, 0.25f, 0.5f, 0.88f)),
                _ => (new Color(0.15f, 0.21f, 0.47f), new Color(0.2f, 0.42f, 0.82f)),
            };
            Shape(cover, above, below).raycastTarget = true;
            if (behind == Behind.Page)
            {
                Cover(cover, Pattern.Kind.Checker, 220, new Color(1, 1, 1, 0.05f), Pattern.Fade.Up, 0.5f);
                foreach (var (x, width, light) in new[] { (120f, 420f, 0.05f), (640f, 150f, 0.04f) })
                    Shape(At("Beam", cover, BottomRight, new Vector2(-x, 0), new Vector2(width, 1000)), new Color(0.6f, 0.85f, 1, light), new Color(0.6f, 0.85f, 1, light * 1.6f), 300, 300);
            }
            if (behind == Behind.Art) Art(cover);
            goBack = backTo;
            bar.SetActive(title != null);
            back.SetActive(backTo != null && title != null);
            heading.Literal(literal).text = title ?? "";
            heading.rectTransform.anchoredPosition = new Vector2(backTo != null ? Left + 98 : Left, 0);
            return screen;
        }

        static void Art(RectTransform cover)
        {
            var texture = KartBase.Art.Load<Texture2D>("ui_loading");
            if (texture)
            {
                var art = At("Art", cover, Center, Vector2.zero, Vector2.zero).gameObject.AddComponent<RawImage>();
                art.texture = texture;
                var fill = art.gameObject.AddComponent<AspectRatioFitter>();
                fill.aspectRatio = (float)texture.width / texture.height;
                fill.aspectMode = AspectRatioFitter.AspectMode.EnvelopeParent;
            }
            var shade = At("Shade", cover, Bottom, Vector2.zero, new Vector2(0, 300));
            shade.anchorMin = Vector2.zero; shade.anchorMax = new Vector2(1, 0);
            Shape(shade, new Color(0.05f, 0.12f, 0.3f, 0), new Color(0.05f, 0.12f, 0.3f, 0.85f));
        }

        /// <summary>The column at the left, over the full height and past the notch.</summary>
        internal void Sidebar(IReadOnlyList<(string id, string name)> entries, string chosen, Action<string> choose, float free = 0)
        {
            var column = At("Side", screen, TopLeft, new Vector2(-Beyond, -84), new Vector2(SideWidth + Beyond, 0));
            column.anchorMin = Vector2.zero; column.anchorMax = new Vector2(0, 1);
            column.offsetMin = new Vector2(-Beyond, -200); column.offsetMax = new Vector2(SideWidth, -84);
            Shape(column, new Color(0.1f, 0.14f, 0.3f, 0.94f), new Color(0.16f, 0.42f, 0.68f, 0.94f));
            // Ten fit, fewer when some height below stays `free` for a button; more are scrolled, and stay where they were when one is chosen.
            bool scrolled = entries.Count * 72 > 780 - free;
            float height = scrolled ? 72 : Mathf.Min(88, (780 - free) / entries.Count);
            if (scrolled)
            {
                var content = At("Content", column, TopLeft, Vector2.zero, new Vector2(SideWidth + Beyond, entries.Count * height + 230 + free));  // 200 lie below the screen
                column.GetComponent<Slant>().raycastTarget = true;
                column.gameObject.AddComponent<RectMask2D>();
                var scroll = column.gameObject.AddComponent<ScrollRect>();
                scroll.content = content;
                scroll.viewport = column;
                scroll.horizontal = false;
                scroll.scrollSensitivity = 40;
                string page = heading.text;
                content.anchoredPosition = new Vector2(0, page == sidePage ? sideAt : 0);
                scroll.onValueChanged.AddListener(_ => (sidePage, sideAt) = (page, content.anchoredPosition.y));
                column = content;
            }
            for (int i = 0; i < entries.Count; i++)
            {
                var (id, name) = entries[i];
                var entry = At("Entry", column, TopLeft, new Vector2(0, -8 - i * height), new Vector2(SideWidth + Beyond, height));
                bool on = id == chosen;
                Clickable(on ? Shape(entry, new Color(0.13f, 0.47f, 0.98f), new Color(0.25f, 0.68f, 1)) : Shape(entry, Color.clear, Color.clear), () => choose(id));
                if (on) Cover(entry, Pattern.Kind.Checker, height * 1.1f, new Color(1, 1, 1, 0.2f), Pattern.Fade.ToLeft, 0.35f);
                else if (i + 1 < entries.Count && entries[i + 1].id != chosen)
                {
                    var line = At("Line", entry, BottomRight, new Vector2(-20, 0), new Vector2(SideWidth - 40, 1.5f));
                    Shape(line, new Color(1, 1, 1, 0.12f), new Color(1, 1, 1, 0.12f));
                }
                Label(name, entry, TopRight, Vector2.zero, new Vector2(SideWidth, height), height > 60 ? 28 : 24, TextAnchor.MiddleCenter, on ? Color.white : Soft);
            }
        }

        /// <summary>A light card with a blue head, like a sheet of the mobile game's settings.</summary>
        internal static RectTransform Sheet(Transform parent, string title, Vector2 corner, Vector2 position, Vector2 size)
        {
            var card = At("Sheet", parent, corner, position, size);
            Framed(card, new Color(0.55f, 0.75f, 1), Paper, PaperDeep, 10);
            Cover(card, Pattern.Kind.Checker, 90, new Color(0.3f, 0.5f, 0.9f, 0.05f), Pattern.Fade.Up, 0.4f, 4);
            if (title == null) return card;
            var head = At("Head", card, TopLeft, new Vector2(3, -3), new Vector2(Mathf.Min(size.x - 60, 330), 54));
            Shape(head, Sky, SkyDeep, 34);
            Label(title, head, TopLeft, new Vector2(24, 0), new Vector2(head.sizeDelta.x - 60, 54), 28, TextAnchor.MiddleLeft, Color.white);
            return card;
        }

        public virtual void ShowLoading(string text, float done)
        {
            if (!progress)
            {
                Begin(null, null, Behind.Art);
                var logo = Icon("ui_logo", screen, TopLeft, new Vector2(Left, -34), 0);
                logo.rectTransform.sizeDelta = new Vector2(268, 120);
                var frame = At("Progress", screen, Bottom, new Vector2(0, 62), new Vector2(-2 * Left, 10));
                frame.anchorMin = Vector2.zero; frame.anchorMax = new Vector2(1, 0);
                Round(frame, new Color(1, 1, 1, 0.35f), new Color(1, 1, 1, 0.35f), 5);
                progress = Stretch("Fill", frame);
                Round(progress, new Color(1, 0.95f, 0.5f), YellowDeep, 5);
                step = Label("", screen, Bottom, new Vector2(0, 14), new Vector2(1000, 40), 25, TextAnchor.MiddleCenter, Color.white).Outlined(new Color(0.05f, 0.12f, 0.3f, 0.8f), 1.5f);
            }
            // During initial startup Kart.Base still owns confirmation and retry.
            if (!loading && !DriftLoading.Starting) loading = DriftLoading.Attach(screen);
            if (loading) loading.Set(text, done);
            progress.anchorMax = new Vector2(Mathf.Max(0.02f, done), 1);
            step.text = text;
        }

        public virtual void ShowHome(RaceEntry race, int best)
        {
            Begin(null, null, Behind.Lobby);
            AtHome = true;
            Lobby(screen, race, best);
        }

        public virtual void ShowPause()
        {
            Begin("暂停", () => Resume?.Invoke(), Behind.Dimmed);
            Push(screen, "继续比赛", TopLeft, new Vector2(Left, -150), new Vector2(360, 104), Look.Main, 40, () => Resume?.Invoke());
            Push(screen, "重新开始", TopLeft, new Vector2(Left, -280), new Vector2(360, 88), Look.Second, 34, () => Restart?.Invoke());
            Push(screen, "返回大厅", TopLeft, new Vector2(Left, -392), new Vector2(360, 88), Look.Second, 34, () => Home?.Invoke());
            if (touch) Push(screen, "自定义按键", TopLeft, new Vector2(Left, -504), new Vector2(360, 88), Look.Second, 34, () => ShowTouchLayout(ShowPause));
            Controls(new Vector2(1, 1), new Vector2(-Left, -130));
        }

        /// <summary>Over a race with others, which goes on behind it.</summary>
        public virtual void ShowLeave(Action stay, Action leave)
        {
            Begin("比赛还在进行", stay, Behind.Dimmed);
            Push(screen, "继续比赛", TopLeft, new Vector2(Left, -150), new Vector2(360, 104), Look.Main, 40, stay);
            Push(screen, "退出比赛", TopLeft, new Vector2(Left, -280), new Vector2(360, 88), Look.Second, 34, leave);
            Controls(new Vector2(1, 1), new Vector2(-Left, -130));
        }

        internal void ShowTouchLayout(Action returnTo)
        {
            var page = Begin(null, returnTo, Behind.Page);
            EditingTouch = true;
            TouchLayoutEditor.Open(page, returnTo);
        }

        public void ShowControls()
        {
            Begin("操作说明", () => Home?.Invoke(), Behind.Page);
            Controls(Center, new Vector2(0, -40));
        }

        void Controls(Vector2 corner, Vector2 position)
        {
            var card = Sheet(screen, "操作说明", corner, position, new Vector2(640, 700));
            var keys = touch ? touchKeys : boardKeys;
            for (int i = 0; i < keys.Length; i++)
            {
                float y = -82 - i * 75;
                var plate = At("Key", card, TopLeft, new Vector2(28, y), new Vector2(170, 54));
                Round(plate, new Color(0.3f, 0.4f, 0.66f), Navy, 10);
                bool wheel = i == 0 && touch && TouchPad.WheelEnabled;
                Label(wheel ? "方向盘" : keys[i].Item1, plate, Center, Vector2.zero, plate.sizeDelta, 25, TextAnchor.MiddleCenter, Color.white);
                Label(wheel ? "拖动转向，松手回正" : keys[i].Item2, card, TopLeft, new Vector2(224, y), new Vector2(390, 54), 27, TextAnchor.MiddleLeft, Ink);
                if (i + 1 < keys.Length) Shape(At("Line", card, TopLeft, new Vector2(28, y - 64), new Vector2(584, 1.5f)), new Color(0.3f, 0.4f, 0.7f, 0.18f), new Color(0.3f, 0.4f, 0.7f, 0.18f));
            }
        }

        public virtual void ShowResult(RaceEntry race, int finishMs, int[] laps, int before, bool record, bool missed = false)
        {
            Begin(null, () => Home?.Invoke(), Behind.Course);
            const float width = 640, high = 74;
            var head = At("Race", screen, TopLeft, new Vector2(Left, -36), new Vector2(width, 96));
            Round(head, new Color(0.08f, 0.12f, 0.26f, 0.94f), new Color(0.1f, 0.16f, 0.34f, 0.94f), 12);
            var plate = At("Plate", head, TopLeft, new Vector2(8, -8), new Vector2(430, 80));
            Shape(plate, new Color(0.22f, 0.36f, 0.95f), new Color(0.15f, 0.25f, 0.75f), 40);
            Icon("ui_n2o", plate, new Vector2(0, 0.5f), new Vector2(12, 0), 62);
            Label(race.trackTitle, plate, TopLeft, new Vector2(88, -6), new Vector2(300, 38), 27, TextAnchor.MiddleLeft, Color.white).Fitted();
            Label($"{Mission?.title ?? "个人计时赛"}   {race.kartTitle}", plate, TopLeft, new Vector2(88, -42), new Vector2(300, 32), 21, TextAnchor.MiddleLeft, Soft).Fitted();
            Icon("ui_logo", head, new Vector2(1, 0.5f), new Vector2(-22, 0), 0).rectTransform.sizeDelta = new Vector2(152, 68);

            int fastest = laps.Length > 0 ? Mathf.Min(laps) : 0, shown = Mathf.Min(laps.Length, 5);
            var panel = At("Panel", screen, TopLeft, new Vector2(Left, -148), new Vector2(width, 40 + (shown + 2) * high));
            Framed(panel, new Color(0.45f, 0.75f, 1, 0.8f), new Color(0.2f, 0.42f, 0.78f, 0.93f), new Color(0.13f, 0.22f, 0.45f, 0.93f), 22);
            void Row(int index, string mark, string caption, string value, Color color, bool lit)
            {
                float y = -20 - index * high;
                if (lit) Shape(At("Lit", panel, TopLeft, new Vector2(3, y), new Vector2(width - 6, high)), new Color(0.06f, 0.12f, 0.3f, 0.45f), new Color(0.06f, 0.12f, 0.3f, 0.45f));
                Label(mark, panel, TopLeft, new Vector2(30, y), new Vector2(70, high), 36, TextAnchor.MiddleCenter, lit ? Gold : Color.white, true);
                Label(caption, panel, TopLeft, new Vector2(124, y), new Vector2(200, high), 29, TextAnchor.MiddleLeft, Color.white);
                Label(value, panel, TopRight, new Vector2(-36, y), new Vector2(280, high), 33, TextAnchor.MiddleRight, color, true);
            }
            Row(0, "★", "总成绩", RaceHud.Exact(finishMs), Gold, true);
            for (int i = 0; i < shown; i++)
                Row(i + 1, $"{i + 1}", laps[i] == fastest && laps.Length > 1 ? $"第 {i + 1} 圈  最快" : $"第 {i + 1} 圈", RaceHud.Exact(laps[i]), laps[i] == fastest ? Gold : Color.white, false);
            Row(shown + 1, "◆", "最好成绩", record || before <= 0 ? RaceHud.Exact(finishMs) : RaceHud.Exact(before), Color.white, false);

            Label(record ? "新纪录！" : Mission is { } task ? task.met ? "任务成功" : "任务失败" : missed ? "挑战失败" : "挑战完成", screen, TopRight, new Vector2(-50, -50), new Vector2(560, 110), 86, TextAnchor.MiddleRight, new Color(1, 0.93f, 0.4f), true)
                .Outlined(new Color(0.75f, 0.35f, 0.05f), 4);
            string gain = record && before > 0 ? $"比之前快 {(before - finishMs) / 1000f:0.000} 秒" : !record && !missed && before > 0 ? $"离最好成绩 {(finishMs - before) / 1000f:0.000} 秒" : "";
            Label(gain, screen, TopRight, new Vector2(-56, -160), new Vector2(560, 44), 30, TextAnchor.MiddleRight, Color.white).Outlined(new Color(0.1f, 0.15f, 0.35f, 0.8f), 1.5f);
            reward = Label(rewardText ?? "", screen, BottomRight, new Vector2(-50, 146), new Vector2(800, 44), 30, TextAnchor.MiddleRight, Color.white).Fitted().Outlined(new Color(0.1f, 0.15f, 0.35f, 0.8f), 1.5f);
            if (Once) { Push(screen, "继续", BottomRight, new Vector2(-48, 36), new Vector2(280, 92), Look.Main, 38, () => Home?.Invoke()); return; }
            Push(screen, "返回大厅", BottomRight, new Vector2(-346, 36), new Vector2(250, 92), Look.Second, 34, () => Home?.Invoke());
            Push(screen, "再来一次", BottomRight, new Vector2(-48, 36), new Vector2(280, 92), Look.Main, 38, () => Restart?.Invoke());
        }

        /// <summary>What the server gave for the race. It may answer before or after the result is up.</summary>
        public virtual void ShowReward(string text, long exp = 0, long lucci = 0)
        {
            rewardText = text;
            if (reward) reward.text = text;
        }

        /// <summary>The server gave nothing: why, or null where that needs no word.</summary>
        internal virtual void ShowUnpaid(string why) => ShowReward(why == null ? "" : "计时赛奖励结算失败：" + why);

        public virtual void ShowError(string text, bool canRetry)
        {
            progress = null;
            Begin(canRetry ? "比赛中止" : "无法开始", canRetry ? () => Home?.Invoke() : null, canRetry ? Behind.Dimmed : Behind.Page);
            var card = Sheet(screen, "提示", Center, new Vector2(0, 20), new Vector2(860, 380));
            var message = Label(text, card, Center, new Vector2(0, -10), new Vector2(780, 220), 32, TextAnchor.MiddleCenter, Ink);
            message.horizontalOverflow = HorizontalWrapMode.Wrap;
            if (!canRetry) return;
            Push(screen, "返回大厅", BottomRight, new Vector2(-346, 36), new Vector2(250, 92), Look.Second, 34, () => Home?.Invoke());
            Push(screen, "再来一次", BottomRight, new Vector2(-48, 36), new Vector2(280, 92), Look.Main, 38, () => Restart?.Invoke());
        }

        /// <summary>The web's box for a race that broke off by itself; the only way leads out.</summary>
        public virtual void ShowStopped()
        {
            progress = null;
            Begin("运行已停止", () => Home?.Invoke(), Behind.Dimmed);
            var card = Sheet(screen, "提示", Center, new Vector2(0, 20), new Vector2(860, 380));
            Label(StoppedText, card, Center, new Vector2(0, -10), new Vector2(780, 220), 32, TextAnchor.MiddleCenter, Ink);
            Push(screen, "返回大厅", BottomRight, new Vector2(-48, 36), new Vector2(280, 92), Look.Main, 38, () => Home?.Invoke());
        }

        protected const string StoppedText = "游戏运行出错，已经停止。\n请返回大厅后重新开始。";

        static readonly (string, string)[]
            touchKeys = { ("方向键", "左右转向，车会自动加速"), ("DRIFT", "漂移"), ("N₂O", "使用氮气"), ("火苗", "漂移结束时按出小喷"),
                ("火苗", "倒数到 GO 时按，起步加速"), ("三横线", "刹车和倒车"), ("闪电", "爆发，有能量时出现"), ("双箭头", "回到赛道") },
            boardKeys = { ("方向键", "驾驶，也可以用 WASD"), ("Shift", "漂移"), ("空格", "使用氮气，也可以用 Ctrl"), ("X", "爆发"),
                ("R", "回到赛道"), ("Esc", "暂停"), ("回车", "重新开始"), ("↑", "倒数到 GO 时按，起步加速") };
    }
}
