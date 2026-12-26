using System;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>What is over a recording on a phone: its time and speed, the bar, and the buttons for the cameras.</summary>
    sealed class MobileReplay : IReplayView
    {
        static readonly Color dark = new(0.08f, 0.12f, 0.26f, 0.78f);
        readonly Replay run;
        readonly RectTransform root, bar, played, knob, cameras, facts;
        readonly Text time, speed, seen, count;
        readonly RectTransform buttons;
        bool choosing;

        sealed class Drag : MonoBehaviour, IPointerDownHandler, IDragHandler
        {
            public Action<float> to;
            public void OnPointerDown(PointerEventData data) => OnDrag(data);
            public void OnDrag(PointerEventData data)
            {
                var rect = (RectTransform)transform;
                RectTransformUtility.ScreenPointToLocalPointInRectangle(rect, data.position, data.pressEventCamera, out var at);
                to(Mathf.InverseLerp(rect.rect.xMin, rect.rect.xMax, at.x));
            }
        }

        public MobileReplay(Replay run)
        {
            this.run = run;
            root = Stretch("Replay", RaceHud.Current.Safe);
            facts = At("Facts", root, TopLeft, new Vector2(48, -24), new Vector2(560, 104));
            Round(facts, dark, dark, 12);
            Label(run.rider, facts, TopLeft, new Vector2(20, -8), new Vector2(330, 44), 30, TextAnchor.MiddleLeft, Color.white).Fitted();
            seen = Label("", facts, TopLeft, new Vector2(20, -54), new Vector2(330, 40), 24, TextAnchor.MiddleLeft, Soft);
            speed = Label("", facts, TopRight, new Vector2(-20, -8), new Vector2(200, 88), 34, TextAnchor.MiddleRight, Gold, true);
            Push(root, "退出", TopRight, new Vector2(-24, -24), new Vector2(150, 72), Look.Second, 30, () => run.Leave());
            Push(root, "比赛资料", TopRight, new Vector2(-190, -24), new Vector2(170, 72), Look.Second, 28, () => run.Facts = !run.Facts);

            count = Label("", root, new Vector2(0.5f, 0.64f), Vector2.zero, new Vector2(900, 240), 200, TextAnchor.MiddleCenter, Yellow, true).Outlined(new Color(0.12f, 0.25f, 0.75f), 6);
            time = Label("", root, BottomLeft, new Vector2(48, 112), new Vector2(520, 44), 30, TextAnchor.MiddleLeft, Color.white, true).Outlined(new Color(0.05f, 0.1f, 0.25f, 0.9f), 2);
            bar = Stretch("Bar", root);
            (bar.anchorMax, bar.pivot, bar.offsetMin, bar.offsetMax) = (BottomRight, Bottom, new Vector2(48, 152), new Vector2(-48, 196));
            Shape(bar, Color.clear, Color.clear).raycastTarget = true;
            var line = Stretch("Line", bar);
            (line.offsetMin, line.offsetMax) = (new Vector2(0, 18), new Vector2(0, -18));
            Round(line, new Color(1, 1, 1, 0.35f), new Color(1, 1, 1, 0.35f), 4);
            played = Stretch("Played", line);
            Round(played, Yellow, YellowDeep, 4);
            knob = At("Knob", bar, Center, Vector2.zero, new Vector2(30, 30));
            Round(knob, Color.white, Pale, 15);
            bar.gameObject.AddComponent<Drag>().to = part => run.Set(part * run.lastMs);

            buttons = Stretch("Buttons", root);
            cameras = Stretch("Cameras", root);
            Lay();
        }

        void Lay()
        {
            foreach (Transform old in buttons) UnityEngine.Object.Destroy(old.gameObject);
            foreach (Transform old in cameras) UnityEngine.Object.Destroy(old.gameObject);
            float x = 48;
            void Button(string name, bool on, Action act)
            {
                Push(buttons, name, BottomLeft, new Vector2(x, 24), new Vector2(150, 76), on ? Look.Main : Look.Second, 30, () => { act(); Lay(); });
                x += 162;
            }
            stood = run.Stands;
            Button(run.Stands ? "播放" : "暂停", false, () => { if (run.Stands) run.Play(run.Rate); else run.Stand(); });
            foreach (float rate in new[] { 1, 0.5f, 0.25f }) Button($"{rate}×", !run.Stands && run.Rate == rate, () => run.Play(rate));
            Push(cameras, "切换视角", BottomRight, new Vector2(-24, 24), new Vector2(210, 76), choosing ? Look.Main : Look.Second, 30, () => { choosing = !choosing; Lay(); });
            if (!choosing) return;
            var card = At("Card", cameras, BottomRight, new Vector2(-24, 212), new Vector2(560, 6 * 66 + 24));
            Round(card, dark, dark, 12).raycastTarget = true;
            for (int i = 0; i < Replay.Cameras.Length; i++)
            {
                var (key, name) = Replay.Cameras[i];
                Push(card, name, TopLeft, new Vector2(14 + i % 2 * 270, -14 - i / 2 * 66), new Vector2(262, 58), run.Camera == key ? Look.Main : Look.Second, 25, () => { run.Look(key); Lay(); });
            }
        }

        bool stood;

        public void Show(float seconds)
        {
            if (DriveInput.PausePressed()) { run.Leave(); return; }
            run.Adjust(0, 0, seconds);
            if (stood != run.Stands) Lay();
            facts.gameObject.SetActive(run.Facts);
            count.text = run.Countdown;
            seen.text = Array.Find(Replay.Cameras, one => one.key == run.Camera).name;
            speed.text = $"{Mathf.RoundToInt(run.SpeedKmh)} km/h";
            int race = Mathf.Max(0, (int)run.Ms - Ksv.GoMs);
            time.text = $"{RaceNews.Clock(run.recordMs > 0 ? Mathf.Min(race, run.recordMs) : race)} / {RaceNews.Clock(run.recordMs)}";
            float part = Mathf.Clamp01((float)(run.Ms / run.lastMs));
            played.anchorMax = new Vector2(part, 1);
            knob.anchorMin = knob.anchorMax = new Vector2(part, 0.5f);
        }

        public void Remove() => UnityEngine.Object.Destroy(root.gameObject);
    }
}
