using System;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem.UI;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What is drawn over the race, laid out like the mobile game: times, map, speed, gauge, boosters, countdown, touch buttons.</summary>
    public class RaceHud : MonoBehaviour
    {
        /// <summary>The race is laid out at least this wide; on narrower screens all of it shrinks together, as the mobile game's does.</summary>
        const float Width = 1600;
        internal static float RaceScale(float safeWidth) => Mathf.Min(1, safeWidth / Width);

        Text time, lapTime, best, lap, big, completeText;
        RectTransform layer, safe, mapBox;
        RaceDash dash;
        Rect safeArea;
        readonly Image[] slots = new Image[3];
        readonly RawImage[] teamIcons = new RawImage[3];
        Sprite fullSlot, emptySlot;
        GameObject racing, complete, bestRow;
        TouchPad touch;
        CanvasGroup veil;
        RouteMap map;
        int bestLap;
        float countdownShown;

        /// <summary>What only the race knows: that a slipstream carries the kart, the colour of what the driver wears (-1 none),
        /// and whether the dual booster comes by itself.</summary>
        public static bool Draft, AutoDualBoost = true;
        /// <summary>How long the sign for the way back has been up, or -1 (RaceSounds).</summary>
        internal static float WrongWayMs = -1;
        public static int DriverColor = -1;
        public static int ColorOf(int dye, int character) => Content.Dye(dye, character)?.primary is { } color ? color[0] << 16 | color[1] << 8 | color[2] : -1;
        /// <summary>The name of a track's song, for the card at the start.</summary>
        public static string Song;
        /// <summary>How the race of one's own that is set up is driven, for the same card.</summary>
        public static SoloMode Mode;
        public static RaceHud Current { get; private set; }

        /// <summary>How full the team gauge of a race of one's own is, null without one.</summary>
        public static float? TeamGauge;
        /// <summary>The recorded karts that drive along in a race of one's own: the own best run, or whom it is against.</summary>
        public static SoloGhost[] Ghosts = Array.Empty<SoloGhost>();
        static SoloGhost[] running;
        /// <summary>Those of them that are not out (淘汰赛).</summary>
        public static SoloGhost[] Running
        {
            get
            {
                int left = 0;
                foreach (var ghost in Ghosts) if (!ghost.Out) left++;
                if (left == Ghosts.Length) running = Ghosts; else if (running.Length != left) running = Array.FindAll(Ghosts, ghost => !ghost.Out);
                return running;
            }
        }

        public Action Pause;
        public Menus Menus { get; protected set; }
        /// <summary>Under and over what every race shows, for what a race with others adds (Online/…RaceDisplay.cs, …ItemDisplay.cs).</summary>
        public RectTransform Under { get; protected set; }
        public RectTransform Over { get; protected set; }
        /// <summary>The phone's own parts, for the same: all that stays clear of the notches, a layer of the race in it, the speed, the map, the buttons.</summary>
        internal RectTransform Safe => safe;
        /// <summary>Over everything a race shows.</summary>
        internal virtual RectTransform Front => safe;
        internal RectTransform Layer { get; private set; }
        /// <summary>As large as that, under it, and there when the race goes for its results: for what one of the rooms' other games shows (GameShow).</summary>
        internal RectTransform Game { get; private set; }
        internal RectTransform Dash => (RectTransform)dash.transform;
        internal RectTransform MapBox => mapBox;
        internal TouchPad Touch => touch;
        internal Vector2[] Route { get; private set; }
        internal WrongWay WrongWay { get; private protected set; }
        /// <summary>There is a way to go, and a wrong one.</summary>
        internal bool Course = true;
        /// <summary>How long the finish is celebrated before the result is shown.</summary>
        public virtual float ResultDelay => 1.8f;

        public static RaceHud Create()
        {
            var canvas = new GameObject("Hud", typeof(Canvas), typeof(CanvasScaler), typeof(GraphicRaycaster));
            var hud = WebUi.Wanted ? canvas.AddComponent<DesktopHud>() : canvas.AddComponent<RaceHud>();
            hud.Build();
            return Current = hud;
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>What a phone's notches leave, as parts of the screen.</summary>
        internal static Rect? DevSafe;
#endif

        protected virtual void Update()
        {
            float age = Time.unscaledTime - countdownShown;
            big.rectTransform.localScale = Vector3.one * (1 + 0.6f * Mathf.Pow(Mathf.Clamp01(1 - age * 5), 2));
            var clear = Screen.safeArea;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            clear = DevSafe is { } part ? new Rect(part.x * Screen.width, part.y * Screen.height, part.width * Screen.width, part.height * Screen.height) : clear;
#endif
            if (safeArea == clear) return;
            // Everything but backgrounds stays clear of notches and rounded corners, also after the phone is turned round.
            safeArea = clear;
            foreach (var rect in new[] { safe, Menus.Safe })
            {
                rect.anchorMin = new Vector2(safeArea.xMin / Screen.width, safeArea.yMin / Screen.height);
                rect.anchorMax = new Vector2(safeArea.xMax / Screen.width, safeArea.yMax / Screen.height);
            }
            float unit = 900f / Screen.height, scale = RaceScale(safeArea.width * unit), wide = safeArea.width * unit / scale;
            foreach (var field in new[] { layer, Game })
            {
                field.anchorMin = field.anchorMax = Center;
                field.localScale = new Vector3(scale, scale, 1);
                field.sizeDelta = new Vector2(wide, safeArea.height * unit / scale);
            }
            // Under the kart, which is in the middle of the screen, as far as the buttons beside it leave room for that; and at the very edge.
            float aside = (Screen.width / 2f - safeArea.center.x) * unit / scale;
            if (touch) aside = Mathf.Clamp(aside, 792 - wide / 2, wide / 2 - 702);
            Dash.anchoredPosition = new Vector2(aside, -safeArea.yMin * unit / scale);
        }

        protected virtual void Build()
        {
            GetComponent<Canvas>().renderMode = RenderMode.ScreenSpaceOverlay;
            var scaler = GetComponent<CanvasScaler>();
            scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1600, 900);
            scaler.matchWidthOrHeight = 1;
            if (!EventSystem.current) new GameObject("EventSystem", typeof(EventSystem), typeof(InputSystemUIInputModule));

            Under = Stretch("Under", transform);
            safe = Stretch("SafeArea", transform);
            Game = Stretch("Game", safe);
            layer = Stretch("Racing", safe);
            racing = layer.gameObject;
            var shade = new Color(0.05f, 0.1f, 0.2f, 0.75f);

            time = Label("", layer, TopLeft, new Vector2(20, -10), new Vector2(270, 72), 60, TextAnchor.MiddleLeft, Color.white, true).Outlined(shade);
            lapTime = Label("", layer, TopLeft, new Vector2(300, -12), new Vector2(260, 44), 32, TextAnchor.MiddleLeft, Color.white, true).Outlined(shade);
            var row = At("Best", layer, TopLeft, new Vector2(0, -94), new Vector2(360, 54));
            bestRow = row.gameObject;
            var back = Shape(row, new Color(0.16f, 0.5f, 0.85f, 0.85f), new Color(0.1f, 0.36f, 0.7f, 0.85f));
            back.fade = true;
            Label("最好", row, TopLeft, new Vector2(20, 0), new Vector2(80, 54), 28, TextAnchor.MiddleLeft, Color.white, true);
            best = Label("", row, TopLeft, new Vector2(100, 0), new Vector2(240, 54), 30, TextAnchor.MiddleLeft, Gold);

            var gear = Icon("ui_gear", layer, TopRight, new Vector2(-14, 0), 70);
            gear.enabled = true;
            Clickable(gear, () => Pause?.Invoke());
            gear.raycastPadding = new Vector4(-24, -10, -14, -10);
            mapBox = At("Map", layer, TopRight, new Vector2(-16, -72), new Vector2(250, 222));
            Shape(mapBox, new Color(0.08f, 0.14f, 0.22f, 0.5f), new Color(0.08f, 0.14f, 0.22f, 0.5f));
            mapBox.gameObject.AddComponent<RectMask2D>();
            map = Stretch("Route", mapBox).gameObject.AddComponent<RouteMap>();
            map.follow = true;
            map.raycastTarget = false;
            lap = Label("", mapBox, TopLeft, new Vector2(8, -4), new Vector2(180, 48), 36, TextAnchor.MiddleLeft, Color.white, true).Outlined(shade);

            dash = RaceDash.Create(layer);

            big = Label("", layer, new Vector2(0.5f, 0.64f), Vector2.zero, new Vector2(900, 240), 200, TextAnchor.MiddleCenter, Yellow, true)
                .Outlined(new Color(0.12f, 0.25f, 0.75f), 6);

            Layer = Stretch("Others", layer);
            touch = DriveInput.HasTouch ? TouchPad.Create(layer) : null;
            fullSlot = Picture("touch_boost");
            emptySlot = Picture("touch_slot");
            if (!touch)
                for (int i = 0; i < slots.Length; i++)
                {
                    slots[i] = Icon("touch_slot", layer, BottomRight, i == 2 ? new Vector2(-104, 200) : new Vector2(-24 - i * 160, 30 + i * 8), i == 0 ? 170 : 150);
                    slots[i].enabled = true;
                    teamIcons[i] = TeamIcon(slots[i].rectTransform);
                }

            Over = Stretch("Over", transform);
            WrongWay = new WrongWay(transform);
            Menus = new Menus(transform, touch);
            racing.SetActive(false);

            var band = At("Complete", transform, new Vector2(0.5f, 0.74f), Vector2.zero, new Vector2(0, 200));
            band.anchorMin = new Vector2(0, 0.74f); band.anchorMax = new Vector2(1, 0.74f);
            Shape(band, new Color(0.95f, 0.6f, 0.2f, 0.88f), new Color(0.85f, 0.42f, 0.1f, 0.88f));
            Cover(band, Pattern.Kind.Checker, 200, new Color(1, 1, 1, 0.12f), Pattern.Fade.None, 0.5f);
            foreach (float y in new[] { 1f, 0f })
            {
                var edge = At("Edge", band, new Vector2(0.5f, y), Vector2.zero, new Vector2(0, 5));
                edge.anchorMin = new Vector2(0, y); edge.anchorMax = new Vector2(1, y);
                Shape(edge, new Color(1, 0.9f, 0.55f), new Color(1, 0.9f, 0.55f));
            }
            completeText = Label("", band, Center, Vector2.zero, new Vector2(1200, 200), 150, TextAnchor.MiddleCenter, new Color(1, 0.97f, 0.82f), true).Outlined(new Color(0.7f, 0.32f, 0.05f), 5);
            complete = band.gameObject;
            complete.SetActive(false);
        }

        // ---- what the race shows

        // The red icon is baked into touch_boost. Put the team icon on the matching empty button instead.
        internal static RawImage TeamIcon(RectTransform slot)
        {
            var icon = At("TeamBooster", slot, Center, Vector2.zero, slot.sizeDelta * 0.7f).gameObject.AddComponent<RawImage>();
            icon.texture = RaceArt.Picture($"icon/{ItemIdx.TeamBooster}");
            icon.raycastTarget = false;
            icon.enabled = false;
            return icon;
        }

        /// <summary>The race that is set up now.</summary>
        public virtual void SetRace(TrackEntry track, string kart, string driver) { }

        public virtual void ShowComplete(bool on, bool record = false, bool missed = false) => ShowBand(!on ? null : missed ? "未完成" : "COMPLETE");

        internal void ShowBand(string text)
        {
            complete.SetActive(text != null);
            completeText.text = text ?? "";
        }

        /// <summary>The clock, the shortest lap and the laps; a game of the rooms may have a clock of its own.</summary>
        internal virtual bool Laps { set { foreach (var part in new[] { time, lapTime, lap }) part.gameObject.SetActive(value); } }

        /// <summary>A race with others has no best time to beat, one with items no gauge.</summary>
        internal virtual void SetKind(bool others, bool items)
        {
            bestRow.SetActive(!others);
            dash.Gauge = !items;
        }

        /// <summary>The lesson, mission or 挑战赛 that is driven, or null.</summary>
        private protected SoloMission mission { get; private set; }
        protected bool Warns => Course && mission?.noWrongWay != true;

        /// <summary>After SetRace. A mission may do without the map and the clock, and with items there are no boosters to show.</summary>
        internal virtual void SetMission(SoloMission next)
        {
            if (next == null && mission == null) return;
            mission = next;
            SetKind(false, next?.items != null);
            Laps = next?.hideTime != true;
            MapShown = next?.hideMap != true;
        }
        protected virtual bool MapShown { set => map.gameObject.SetActive(value); }

        /// <summary>The mobile game's clock, in hundredths.</summary>
        static string Clock(int ms) => $"{ms / 60000:00}:{ms / 1000 % 60:00}:{ms / 10 % 100:00}";
        /// <summary>The exact time, in thousandths.</summary>
        public static string Exact(int ms) => $"{ms / 60000:00}:{ms / 1000 % 60:00}.{ms % 1000:000}";

        public virtual void SetRoute(Vector2[] route)
        {
            map.SetRoute(Route = route);
        }

        public virtual void SetCountdown(string text)
        {
            if (big.text == text) return;
            big.text = text;
            countdownShown = Time.unscaledTime;
        }

        /// <summary>The shortest lap so far, 0 before the first is done.</summary>
        public virtual void SetBestLap(int ms) => bestLap = ms;

        /// <summary>Shows the race itself or one of the menus; under the pause menu the race stays in sight.</summary>
        public virtual void ShowRace(bool shown, bool playing)
        {
            racing.SetActive(shown);
            if (touch) touch.Listening = playing;
        }

        /// <summary>While a warp is watched nothing is written over the picture; what the thumbs press stays.</summary>
        public virtual void Veil(bool on)
        {
            if (!veil)
            {
                veil = racing.AddComponent<CanvasGroup>();
                if (touch) touch.gameObject.AddComponent<CanvasGroup>().ignoreParentGroups = true;
            }
            veil.alpha = on ? 0 : 1;
        }

        public virtual void Show(in KartState state, int bestMs)
        {
            int now = state.Finished ? state.finishMs : Mathf.Max(state.raceMs, 0);
            time.text = Clock(now);
            lapTime.text = $"单圈 {Clock(bestLap > 0 ? bestLap : now)}";
            best.text = bestMs > 0 ? Clock(bestMs) : "--:--:--";
            lap.text = $"{Mathf.Clamp(state.lap, 1, state.laps)}/{state.laps} 圈";
            dash.Show(state);
            if (touch) touch.Show(state);
            else
                for (int i = 0; i < slots.Length; i++)
                {
                    slots[i].gameObject.SetActive(i < state.slotCapacity && mission?.items == null);
                    int item = state.BoosterIcon(i);
                    slots[i].sprite = item == ItemIdx.Booster ? fullSlot : emptySlot;
                    teamIcons[i].enabled = item == ItemIdx.TeamBooster;
                }
            WrongWay.Show(Warns && state.raceMs > 0 && !state.Finished);
            map.SetKart(new Vector2(state.position.x, state.position.z), new Vector2(state.forward.x, state.forward.z));
            MobileSoloDisplay.Show(this, state);
        }
    }
}
