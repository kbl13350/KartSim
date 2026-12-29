using System;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The web client's screens around a race: loading, pause, result. The pages are in DesktopPages.cs.</summary>
    public sealed class DesktopMenus : Menus
    {
        RectTransform page;
        Figures exp, lucci;
        /// <summary>What is loaded is for a race; the web client's window for that has only a picture.</summary>
        internal bool ToRace;
        /// <summary>The screen of the start (Online/DesktopEntry.cs): how far it is, and whether it tells a failure.</summary>
        internal Action<string, float> Starting;
        internal Func<string, bool> Broken;
        RectTransform waiting;
        Text ready;
        float waitingSince;
        DriftLoading waitingDrift;

        public DesktopMenus(Transform stage) : base(stage, false) { }

        internal RectTransform Open(Action back)
        {
            exp = lucci = null;
            if (waiting) UnityEngine.Object.Destroy(waiting.gameObject);  // no race came of it
            return page = Begin(null, back, Behind.Lobby);
        }

        /// <summary>The web client's window: a blue head with a title, white below.</summary>
        internal static RectTransform Window(Transform parent, string title, float width, float height)
        {
            WebUi.Fill(parent, 0, 0, 1600, 900, new Color(0, 0, 0, 0.5f), true);
            float x = Mathf.Round((1600 - width) / 2), y = Mathf.Round((900 - height) / 2);
            WebUi.Fill(parent, x - 1, y - 1, width + 2, height + 2, WebUi.Hex(0x0d1a35));
            var window = WebUi.Fill(parent, x, y, width, height, Color.white, true).rectTransform;
            UiKit.Shape(WebUi.Box("Head", window, 0, 0, width, 34), WebUi.Hex(0x1553ab), WebUi.Hex(0x0b3f8a));
            WebUi.Say(window, title, 0, 0, width, 34, 17, 0xffffff, TextAnchor.MiddleCenter);
            return window;
        }

        internal static void Push(Transform parent, string text, float x, float y, bool main, Action pressed, float width = 110, float height = 34)
        {
            var button = WebUi.Press(parent, text, x, y, width, height, pressed);
            WebUi.Fill(button, 0, 0, width, height, main ? WebUi.Hex(0x0c6fe0) : WebUi.Hex(0xa4a7ad));
            UiKit.Shape(WebUi.Box("Face", button, 1, 1, width - 2, height - 2), main ? WebUi.Hex(0x2e8dff) : WebUi.Hex(0xf0f0f0), main ? WebUi.Hex(0x16a0ff) : WebUi.Hex(0xe2e2e2));
            WebUi.Say(button, text, 0, 0, width, height, 15, main ? 0xffffff : 0x333842, TextAnchor.MiddleCenter);
        }

        /// <summary>The same for a race with others, with the line that says how many are ready.</summary>
        RectTransform RoomWindow()
        {
            var window = Open(null);
            WebUi.Draw(page, SeasonArt.Backdrop, 0, 0, 1600, 900, false).raycastTarget = true;
            WebUi.Draw(page, "solo/loading.png", 0, 2, 240, 60, false).Cut(0, 0, 480, 120);
            ready = WebParts.Word(page, "", 1559, 883, 17, 0xffff00, TextAnchor.MiddleRight).Rimmed(1);
            return window;
        }

        /// <summary>The web client's window before a race: over the whole window, as wide and high as that is.</summary>
        RectTransform RaceWindow()
        {
            var window = UiKit.Stretch("Race window", Safe.GetComponentInParent<Canvas>().rootCanvas.transform);
            void Spread(RectTransform picture, float[] at)
            {
                picture.anchorMin = new Vector2(at[0] / 1600, 1 - (at[1] + at[3]) / 900);
                picture.anchorMax = new Vector2((at[0] + at[2]) / 1600, 1 - at[1] / 900);
                picture.offsetMin = picture.offsetMax = Vector2.zero;
            }
            var backdrop = WebUi.Draw(window, SeasonArt.Backdrop, 0, 0, 1600, 900, false);
            backdrop.raycastTarget = true;
            Spread(backdrop.rectTransform, new float[] { 0, 0, 1600, 900 });
            Spread(Solo.Page(window, "loading"), Solo.Data.plates["loading"]);
            return window;
        }

        /// <summary>The race can begin: the window stays for a second at least, then it fades away over it.</summary>
        internal async Awaitable Loaded()
        {
            if (waiting && waitingDrift) waitingDrift.Set(DriftLoading.Local("赛道就绪", "Track ready", "트랙 준비 완료"), 1);
            while (waiting && Time.unscaledTime < waitingSince + 1) await Awaitable.NextFrameAsync();
            ToRace = false;
            if (waiting) Fade(waiting);
            waiting = null;
        }

        internal static async void Fade(RectTransform window)
        {
            const float Seconds = 0.42f;
            var veil = window.gameObject.AddComponent<CanvasGroup>();
            veil.blocksRaycasts = false;
            // The first picture of the page below may take longer than all of it.
            for (float left = Seconds; window && left > 0; left -= Mathf.Min(Time.unscaledDeltaTime, 0.05f))
            {
                veil.alpha = Mathf.SmoothStep(0, 1, left / Seconds);
                await Awaitable.NextFrameAsync();
            }
            if (window) UnityEngine.Object.Destroy(window.gameObject);
        }

        public override void ShowLoading(string text, float done)
        {
            bool others = text.StartsWith("游戏即将开始");  // and how many of a race with others are ready
            if (ToRace || others)
            {
                if (!waiting)
                {
                    (waiting, waitingSince) = (others ? RoomWindow() : RaceWindow(), Time.unscaledTime);
                    waitingDrift = DriftLoading.Attach(waiting);
                }
                if (waitingDrift) waitingDrift.Set(text, done);
                if (others && ready) ready.text = text;
                return;
            }
            Starting?.Invoke(text, Mathf.Clamp01(done));
        }

        public override void ShowHome(RaceEntry race, int best) => Lobby(null, race, best);

        public override void ShowPause()
        {
            Open(() => Resume?.Invoke());
            WebUi.Fill(page, 0, 0, 1600, 900, new Color(0, 0, 0, 100 / 255f), true);
            Solo.Page(page, "pause");
            WebParts.Button(page, "Again", state => "solo/pause-again" + state, 691, 415, 104, 106, () => Restart?.Invoke());
            WebParts.Button(page, "Menu", state => "solo/pause-menu" + state, 805, 415, 104, 106, () => Home?.Invoke());
            WebParts.Button(page, "Close", state => "solo/close" + state, 944, 369, 26, 26, () => Resume?.Invoke());
            DesktopPages.Outline(page);
        }

        public override void ShowLeave(Action stay, Action leave)
        {
            Open(stay);
            var window = Window(page, "比赛还在进行", 460, 200);
            WebUi.Say(window, "要退出比赛并离开房间吗？", 24, 50, 412, 70, 16, 0x2a3750, TextAnchor.MiddleCenter);
            Push(window, "继续比赛", 113, 142, true, stay);
            Push(window, "退出比赛", 237, 142, false, leave);
        }

        public override async void ShowResult(RaceEntry race, int finishMs, int[] laps, int before, bool record, bool missed = false)
        {
            Open(() => Home?.Invoke());
            var mine = page;
            if (ContestResult.Now is { } contest)
            {
                ContestResultPanel.Show(page, contest, finishMs, race.crashes, race.boosters);
                await Awaitable.WaitForSecondsAsync(5);
                if (mine && mine == page && page.gameObject.activeInHierarchy) Home?.Invoke();
                return;
            }
            var black = new Color(0, 0, 0, 150 / 255f);
            WebUi.Fill(page, 640.5f, 401.5f, 317, 58, black);
            WebUi.Fill(page, 640.5f, 462.5f, 317, 58, black);
            WebUi.Fill(page, 640.5f, 523.5f, 317, 34, black);
            void Time(string label, float y, int ms)
            {
                WebUi.Draw(page, label, 651, y, 84, 22);
                string text = $"{ms / 60000:00}:{ms / 1000 % 60:00}:{ms / 10 % 100:00}";
                float x = 842;
                foreach (char one in text)
                {
                    Figures.Create(page, "ui/race-digits", one == ':' ? x - 2 : x, y, 18, 22, 18, 22, 14).Text = one.ToString();
                    x += one == ':' ? 9 : 14;
                }
            }
            Time("ui/race-time", 408, finishMs);
            Time("ui/race-best", 431, laps.Length > 0 ? Mathf.Min(laps) : finishMs);
            Figures Number(string text, float right, float y, float width = 60) =>
                Set(Figures.Create(page, "ui/race-digits", right - width, y, width, 22, 18, 22, 14, anchor: TextAnchor.UpperRight), text);
            static Figures Set(Figures figures, string text) { figures.Text = text; return figures; }
            WebUi.Draw(page, "ui/result-crash", 651, 469, 58, 22);
            Number(race.crashes.ToString(), 926, 469);
            WebUi.Draw(page, "ui/result-times", 930, 469, 16, 22);
            WebUi.Draw(page, "ui/result-boost", 651, 492, 58, 22);
            Number(race.boosters.ToString(), 926, 492);
            WebUi.Draw(page, "ui/result-times", 930, 492, 16, 22);
            const string signs = "0123456789+";
            exp = Set(Figures.Create(page, "ui/result-digits", 654, 532, 32, 17, 15, 17, 11, signs, TextAnchor.UpperRight), "+0");
            WebUi.Draw(page, "ui/result-rp", 689, 530, 46, 22);
            lucci = Set(Figures.Create(page, "ui/result-digits", 850, 532, 58, 17, 15, 17, 11, signs, TextAnchor.UpperRight), "+0");
            WebUi.Draw(page, "ui/result-lucci", 912, 530, 46, 22);
            (exp.Text, lucci.Text) = given;
            await Awaitable.WaitForSecondsAsync(5);
            if (mine && mine == page && page.gameObject.activeInHierarchy) Home?.Invoke();
        }

        (string, string) given = ("+0", "+0");

        /// <summary>What the server gave may come before or after the result is up.</summary>
        public override void ShowReward(string text, long exp = 0, long lucci = 0)
        {
            given = ($"+{exp}", $"+{lucci}");
            if (this.exp) (this.exp.Text, this.lucci.Text) = given;
        }

        /// <summary>The web client's small line at the lower left (showDebugText of ui/hud-overlay.ts), also over the page after the race.</summary>
        internal override async void ShowUnpaid(string why)
        {
            if (why == null) return;
            var line = WebUi.Say(Safe, "计时赛奖励结算失败：" + why, 18, 865.5f, 620, 16.5f, 11, 0xffe8e5, heavy: false);
            line.gameObject.AddComponent<Shadow>().effectColor = Color.black;
            line.gameObject.AddComponent<Foremost>();
            for (float end = Time.realtimeSinceStartup + 6; line && Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
            if (line) UnityEngine.Object.Destroy(line.gameObject);
        }

        /// <summary>A race starts: nothing was given for it yet.</summary>
        internal void ForgetReward() => given = ("+0", "+0");

        public override void ShowError(string text, bool canRetry)
        {
            if (!canRetry && Broken?.Invoke(text) == true) return;
            Open(canRetry ? () => Home?.Invoke() : null);
            if (!canRetry) SeasonArt.Draw(page);
            var window = Window(page, canRetry ? "比赛中止" : "无法开始", 460, 230);
            var words = WebUi.Say(window, text, 24, 50, 412, 100, 16, 0x2a3750, TextAnchor.MiddleCenter);
            words.horizontalOverflow = HorizontalWrapMode.Wrap;
            if (!canRetry) return;
            Push(window, "重新开始", 113, 172, true, () => Restart?.Invoke());
            Push(window, "菜单", 237, 172, false, () => Home?.Invoke());
        }

        public override void ShowStopped()
        {
            Open(() => Home?.Invoke());
            var window = Window(page, "运行已停止", 460, 230);
            WebUi.Say(window, StoppedText, 24, 50, 412, 100, 16, 0x2a3750, TextAnchor.MiddleCenter);
            Push(window, "返回大厅", 175, 172, true, () => Home?.Invoke());
        }
    }
}
