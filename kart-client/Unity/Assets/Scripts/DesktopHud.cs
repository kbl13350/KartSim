using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem.UI;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The race as the web client shows it on a computer: a stage of 1600 x 900 in the middle of the window, black around it,
    /// with the original's figures, small map, booster slots, tachometer and banners.
    /// </summary>
    public sealed class DesktopHud : RaceHud
    {
        RectTransform stage, racing;
        CanvasGroup veil;
        readonly RectTransform[] bars = new RectTransform[4];
        Camera view;
        Vector2 window;

        Figures lap, laps;
        readonly Figures[] now = new Figures[3], best = new Figures[3];
        GroundMap road;
        RectTransform near, figures, wheel;
        MapMarks others, arrow, flags;
        RankBoard board;
        StartCard card;
        readonly RawImage[] frames = new RawImage[3], icons = new RawImage[3];
        Texture2D booster, teamBooster;
        (int count, float scale) slotsLaid;  // for how many the slots stand, and at which size of the window
        Tachometer tachometer;
        /// <summary>The rows of a race of one's own: the driver, and the ghost if there is one.</summary>
        RankBoard.Row[] alone;
        SoloGhost[] aloneWith;
        string driver;

        Banner banner, record;
        string countdown = "";
        int bestLap, lapsDone, kartId;
        bool jumped, over, bare, raceShown, arrived;

        public override float ResultDelay => 3;
        internal override RectTransform Front => stage;

        /// <summary>A picture that pops up and fades away.</summary>
        sealed class Banner
        {
            readonly RawImage image;
            Text caption;
            float age = 99, show, fade;
            public Banner(Transform parent)
            {
                image = WebUi.Middle(WebUi.Box("Banner", parent, 0, 0, 1, 1)).gameObject.AddComponent<RawImage>();
                image.raycastTarget = false;
                Update(0);
            }

            void Caption(string name, int row = 0)
            {
                string text = GameLanguage.Index == 0 ? null : RaceNews.BannerText(name, row);
                if (text == null) { if (caption) caption.text = ""; return; }
                if (!caption) caption = UiKit.Label("", image.transform, UiKit.Center, Vector2.zero, new Vector2(640, 118), 76,
                    TextAnchor.MiddleCenter, Color.white, true).Outlined(WebUi.Hex(0x242d4a), 4);
                caption.text = text;
                caption.color = WebUi.Hex(name is "finish" or "newRecord" ? 0xffed88 : 0xffffff);
            }

            public void Play(string name, float show, float fade, int row = 0)
            {
                var of = WebUi.Data.banners[name];
                Caption(name, row);
                image.texture = WebUi.Picture("ui/" + of.texture);
                var rect = image.rectTransform;
                rect.sizeDelta = new Vector2(of.at[2], of.at[3]);
                // The web client draws them a pixel further up and to the left.
                rect.anchoredPosition = new Vector2(of.at[0] - 1 + of.at[2] / 2, 1 - of.at[1] - of.at[3] / 2);
                float high = of.uv.bottom - of.uv.top;
                image.uvRect = new Rect(of.uv.left, 1 - of.uv.bottom - row * high, of.uv.right - of.uv.left, high);
                (age, this.show, this.fade) = (0, show, fade);
                Update(0);
            }

            /// <summary>One of the banners that races with others have too; `part` counts from the picture's top.</summary>
            public void Play(string name, Texture2D sheet, float x, float y, Rect part, float show, float fade)
            {
                Caption(name);
                image.texture = sheet;
                image.rectTransform.sizeDelta = part.size;
                image.rectTransform.anchoredPosition = new Vector2(x + part.width / 2, -y - part.height / 2);
                image.uvRect = new Rect(part.x / sheet.width, 1 - part.yMax / sheet.height, part.width / sheet.width, part.height / sheet.height);
                (age, this.show, this.fade) = (0, show, fade);
                Update(0);
            }

            public void Stop() { age = 99; Update(0); }
            public void Leave() { if (age < 0.1f + show) age = 0.1f + show; }

            public void Update(float seconds)
            {
                age += seconds;
                float alpha = age < 0.1f ? age * 10 : age < 0.1f + show ? 1 : 1 - (age - 0.1f - show) / Mathf.Max(0.01f, fade);
                bool visible = age < 99 && alpha > 0;
                image.enabled = visible && (!caption || caption.text.Length == 0);
                if (caption) caption.enabled = visible && !image.enabled;
                if (!visible) return;
                if (image.enabled) image.color = new Color(1, 1, 1, alpha);
                else caption.color = new Color(caption.color.r, caption.color.g, caption.color.b, alpha);
                image.rectTransform.localScale = Vector3.one * Mathf.Clamp01(age * 10);
            }
        }

        protected override void Build()
        {
            GetComponent<Canvas>().renderMode = RenderMode.ScreenSpaceOverlay;
            var scaler = GetComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1600, 900);
            scaler.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;
            // Or the first picture is laid out for a window of 1600 x 900.
            scaler.enabled = false;
            scaler.enabled = true;
            if (!EventSystem.current) new GameObject("EventSystem", typeof(EventSystem), typeof(InputSystemUIInputModule));

            stage = UiKit.At("Stage", transform, UiKit.Center, Vector2.zero, new Vector2(1600, 900));
            Under = UiKit.Stretch("Under", stage);
            racing = UiKit.Stretch("Racing", stage);
            veil = racing.gameObject.AddComponent<CanvasGroup>();
            Build(racing);
            Over = UiKit.Stretch("Over", stage);
            WrongWay = new WrongWay(stage);
            banner = new Banner(stage);
            record = new Banner(stage);
            Menus = new DesktopMenus(stage);
            racing.gameObject.SetActive(false);
            for (int i = 0; i < 4; i++)
            {
                bars[i] = UiKit.At("Bar", transform, new Vector2(i == 1 ? 1 : 0, i == 3 ? 0 : 1), Vector2.zero, Vector2.zero);
                bars[i].gameObject.AddComponent<Image>().color = Color.black;
            }
        }

        void Build(RectTransform parent)
        {
            // The small map.
            var ground = WebUi.Box("Map", parent, 1333, 325, 250, 250);
            road = GroundMap.On(ground);

            // The original darkens the rim of every race.
            WebUi.Draw(parent, RaceArt.Picture("shadow"), -0.5f, -0.5f, 1600, 900);
            // The marks' nearer part stands before that.
            near = WebUi.Box("Near", parent, 1333, 443, 250, 132);
            near.gameObject.AddComponent<RectMask2D>();
            var whole = WebUi.Box("Whole", near, 0, -118, 250, 250);
            (others, arrow) = (MapMarks.Create(ground, whole, road, "mark-other"), MapMarks.Create(ground, whole, road, "mark-own"));
            flags = MapMarks.Create(ground, whole, road, "mark-flag");

            // Laps, times.
            var racing = parent;
            parent = figures = UiKit.Stretch("Figures", parent);
            Figures Large(float x, float y) => Figures.Create(parent, "ui/race-lap", x, y, 64, 80, 64, 80, 64, "0123456789", perRow: 8);
            Figures Small(float x, float y) => Figures.Create(parent, "ui/race-small", x, y, 52, 34, 26, 34, 26, "0123456789");
            lap = Large(1473, 24);
            WebUi.Draw(parent, "ui/race-diagonal", 1531, 70, 24, 34);
            laps = Small(1550, 70);
            WebUi.Draw(parent, "ui/race-time", 1351, 117, 84, 22);
            WebUi.Draw(parent, "ui/race-best", 1351, 142, 84, 22);
            for (int i = 0; i < 3; i++)
            {
                now[i] = Figures.Create(parent, "ui/race-digits", 1466 + i * 37, 117, 37, 22, 18, 22, 14);
                best[i] = Figures.Create(parent, "ui/race-digits", 1466 + i * 37, 142, 37, 22, 18, 22, 14);
                if (i == 2) continue;
                foreach (float y in new[] { 117f, 142f }) Figures.Create(parent, "ui/race-digits", 1492 + i * 37, y, 18, 22, 18, 22, 14).Text = ":";
            }

            parent = racing;
            board = new RankBoard(new Sheet("Board", parent) { Face = Startup.Bold });
            card = new StartCard(parent);
            wheel = UiKit.Stretch("Wheel", parent);
        }

        internal override void SetKind(bool others, bool items) { }
        protected override bool MapShown { set { if (!value) { road.transform.parent.gameObject.SetActive(false); near.gameObject.SetActive(false); } } }
        (WebMap map, Texture2D picture)? town;
        /// <summary>卡丁城 has a small map of its own, which covers what is behind it more than a race's, and neither a card nor a list of ranks.</summary>
        internal (WebMap map, Texture2D picture)? Town
        {
            set
            {
                town = value;
                board.Reset();
            }
        }
        /// <summary>The slots and the tachometer, which go away while nobody drives.</summary>
        internal bool Wheel { set { if (wheel.gameObject.activeSelf != value) wheel.gameObject.SetActive(value); } }
        internal GroundMap Road => road;

        internal override bool Laps { set => figures.gameObject.SetActive(value); }
        /// <summary>The rank list, which a race with others fills itself.</summary>
        internal RankBoard Board => board;
        /// <summary>The picture of the slots' frames, which goes with the kart.</summary>
        internal Texture2D Slots => WebUi.Picture(tachometer.Slots);
        /// <summary>The marks of the other karts on the small map.</summary>
        internal MapMarks Others => others;
        internal MapMarks Flags => flags;

        /// <summary>The figures of the kart, the map and the driver of the race that is set up.</summary>
        public override void SetRace(TrackEntry track, string kart, string name)
        {
            var data = WebUi.Data;
            if (int.TryParse(kart, out int id) && data.karts.TryGetValue(id, out int number) || data.karts.TryGetValue(0, out number))
            {
                tachometer?.Remove();
                foreach (var old in frames.Concat(icons)) if (old) Destroy(old.gameObject);
                tachometer = new Tachometer(data.tachos[number], wheel) { TransformMs = data.unfold.TryGetValue(id, out int ms) ? ms : float.MaxValue };
                (kartId, bare) = (id, Array.IndexOf(data.bare, id) >= 0);
                for (int i = 0; i < frames.Length; i++)
                {
                    var part = DesktopItemDisplay.Part(i);
                    frames[i] = WebUi.Draw(wheel, tachometer.Slots, 0, 0, part.width, part.height).Cut(part.x, part.y, part.width, part.height);
                }
                booster = WebUi.Picture("ui/item-boost");
                teamBooster = RaceArt.Picture($"icon/{ItemIdx.TeamBooster}");
                for (int i = 0; i < icons.Length; i++) icons[i] = WebUi.Draw(wheel, booster, 0, 0, i == 0 ? 84 : 64, i == 0 ? 84 : 64);
                Slots.filterMode = FilterMode.Point;
                slotsLaid = default;
            }
            var map = town?.map;
            bool pictured = map != null || data.maps.TryGetValue(track.id, out map);
            road.transform.parent.gameObject.SetActive(true);
            near.gameObject.SetActive(true);
            road.Set(map, town?.picture ? town?.picture : pictured ? WebUi.Picture($"map/{track.id}") : null, town == null ? 0.3f : 0.85f);
            others.Begin(); others.End();
            (alone, jumped) = (null, true);
            driver = name;
            board.Reset();
            if (town != null) { card.Hide(); return; }
            var race = Parts.Race;
            if (race == null) card.Set(track, Mode.speed, Mode.team ? "singleTeam" : "single", 0);
            else
            {
                string game = race.Race.gameplay ?? race.Link.Room.gameplay;
                card.Set(track, race.Link.Room.speed, RoomGames.Card(game, race.Items, race.Team), race.Team ? RoomGames.CardTeam(game, race.Own.Team) : 0);
            }
            card.Show();
        }

        protected override void Update()
        {
            if (UnityEngine.InputSystem.Keyboard.current?.f11Key.wasPressedThisFrame == true) SetFull(!Screen.fullScreen);
            banner.Update(Time.deltaTime);
            record.Update(Time.deltaTime);
            card.Update(Time.deltaTime);
            var size = ((RectTransform)transform).rect.size;
            if (size == window) return;
            window = size;
            float wide = Mathf.Max(0, (size.x - 1600) / 2), high = Mathf.Max(0, (size.y - 900) / 2);
            bars[0].sizeDelta = bars[1].sizeDelta = new Vector2(wide, size.y);
            bars[2].sizeDelta = bars[3].sizeDelta = new Vector2(size.x, high);
            if (!view) view = Camera.main;
            if (view) view.rect = new Rect(wide / size.x, high / size.y, 1 - 2 * wide / size.x, 1 - 2 * high / size.y);
        }

        public static void SetFull(bool on)
        {
            var screen = Screen.currentResolution;
            if (on) Screen.SetResolution(screen.width, screen.height, FullScreenMode.FullScreenWindow); else Screen.SetResolution(1600, 900, FullScreenMode.Windowed);
        }

        public override void SetRoute(Vector2[] route) { }
        public override void SetBestLap(int ms) => bestLap = ms;

        public override void ShowRace(bool shown, bool playing) => racing.gameObject.SetActive((raceShown = shown) && !arrived);

        /// <summary>Against others the figures go away as soon as the own race is over.</summary>
        internal bool Arrived
        {
            get => arrived;
            set { if (arrived != value) { arrived = value; ShowRace(raceShown, false); } }
        }

        public override void Veil(bool on) => veil.alpha = on ? 0 : 1;

        public override void SetCountdown(string text)
        {
            if (countdown == text) return;
            countdown = text;
            int row = Array.IndexOf(new[] { "3", "2", "1", "GO!" }, text);
            if (row == 0)
            {
                // A new race.
                (lapsDone, over) = (0, false);
                tachometer?.Reset();
                record.Stop();
                card.Show();
            }
            if (row == 3) card.Leave();
            if (row >= 0) banner.Play("start", 99, 0.3f, row); else if (!over) banner.Leave();
        }

        public override void ShowComplete(bool on, bool isRecord = false, bool missed = false)
        {
            if (!on) { banner.Stop(); return; }
            over = true;
            if (Parts.Race != null) return;  // others have their own banners

            if (missed) banner.Play("retire", RaceArt.Picture("banner"), 653, 314, new Rect(0, 106, 292, 110), 2.7f, 0.35f);
            else banner.Play("finish", 0.7f, 0.3f);
            if (isRecord) CelebrateSoon();
        }

        async void CelebrateSoon()
        {
            await Awaitable.WaitForSecondsAsync(1.2f);
            if (this && over && countdown == "") record.Play("newRecord", 5.2f, 0.4f);
        }


        static void Write(Figures[] figures, int ms)
        {
            ms = Mathf.Clamp(ms, 0, 5999990);
            (figures[0].Text, figures[1].Text, figures[2].Text) = ((ms / 60000).ToString("00"), (ms / 1000 % 60).ToString("00"), (ms / 10 % 100).ToString("00"));
        }

        void LaySlots(int count, float scale)
        {
            slotsLaid = (count, scale);
            for (int i = 0; i < frames.Length; i++)
            {
                Rect frame = DesktopItemDisplay.FrameAt(i, count), at = DesktopItemDisplay.SlotAt(i, count, scale);
                frames[i].rectTransform.anchoredPosition = new Vector2(frame.x, -frame.y);
                icons[i].rectTransform.anchoredPosition = new Vector2(at.x + 4, -at.y - 4);
            }
        }

        public override void Show(in KartState state, int bestMs)
        {
            if (!racing.gameObject.activeInHierarchy) return;
            int time = state.Finished ? state.finishMs : Mathf.Max(state.raceMs, 0);
            Write(now, time);
            Write(best, bestLap);
            lap.Text = Mathf.Clamp(state.lap, 1, state.laps).ToString();
            laps.Text = state.laps.ToString();
            var race = Parts.Race;
            bool items = race is { Items: true } || mission?.items != null;
            if (slotsLaid != (state.slotCapacity, wheel.lossyScale.y)) LaySlots(state.slotCapacity, wheel.lossyScale.y);
            for (int i = 0; i < frames.Length; i++)
            {
                frames[i].gameObject.SetActive(!items && i < state.slotCapacity);
                int item = items ? -1 : state.BoosterIcon(i);
                icons[i].gameObject.SetActive(item >= 0);
                if (item >= 0) icons[i].texture = item == ItemIdx.TeamBooster ? teamBooster : booster;
            }
            if (race == null && town == null)
            {
                // The ghost comes after the page of the race is made.
                if (alone?.Length != 1 + Running.Length || aloneWith != Running)
                {
                    aloneWith = Running;
                    alone = new RankBoard.Row[1 + Running.Length];
                    alone[0] = new RankBoard.Row { name = driver, rank = 1, color = DriverColor < 0 ? 0xffffff : DriverColor, own = true };
                    for (int i = 0; i < Running.Length; i++) alone[i + 1] = new RankBoard.Row { name = Running[i].Name, color = Running[i].Color < 0 ? 0xffffff : Running[i].Color };
                    board.Reset();
                }
                float own = FormulaRace.Current is { } formula ? -formula.Place(0) : state.lapDistance;
                float Distance(int which) => which == 0 ? own : Running[which - 1].Distance;
                for (int i = 0; i < alone.Length; i++)
                {
                    alone[i].rank = 1;
                    for (int j = 0; j < alone.Length; j++) if (Distance(j) > Distance(i) || j < i && Distance(j) == Distance(i)) alone[i].rank++;
                }
                board.Show(alone, alone.Length);
            }
            if (state.lapsDone > lapsDone && state.lapsDone < state.laps)
            {
                int next = state.lapsDone + 1;
                string name = next == state.laps ? "finalLap" : "lap" + next;
                if (WebUi.Data.banners.ContainsKey(name)) banner.Play(name, 0.7f, 0.3f);
            }
            lapsDone = state.lapsDone;
            float seconds = Mathf.Min(Time.deltaTime, 0.1f);
            WrongWay.Show(Warns && state.raceMs > 0 && !state.Finished && !arrived);
            // Unity's x is the game's mirrored; the map's axes are the game's x and minus z.
            Vector2 place = new(-state.position.x, -state.position.z), aim = new(-state.forward.x, -state.forward.z);
            road.Move(place, aim, seconds, jumped);
            arrow.Begin();
            arrow.Add(place, aim, race == null ? DriverColor : RaceNews.Color(race, race.Own));
            arrow.End();
            if (race == null && Running.Length > 0)
            {
                others.Begin();
                foreach (var ghost in Running) others.Add(new Vector2(-ghost.Now.position.x, -ghost.Now.position.z), new Vector2(-ghost.Now.forward.x, -ghost.Now.forward.z), ghost.Color);
                others.End();
            }
            jumped = false;
            if (tachometer == null) return;
            (tachometer.Bare, tachometer.Team, tachometer.TeamGauge, tachometer.Draft) = (bare || items, race is { Team: true } ? !items : race == null && TeamGauge != null, race?.TeamGauge ?? TeamGauge ?? 0, Draft);
            tachometer.ManualAlarm = kartId == 1097 || !AutoDualBoost && kartId is not (1096 or 1106);
            tachometer.Show(state, seconds);
        }
    }
}
