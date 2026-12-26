using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The sounds of the interface (timeattack/interface-audio.ts): one of each kind at a time, another meanwhile is not heard. As on the web
    /// there are none before the player is logged in.
    /// </summary>
    sealed class PageSounds : MonoBehaviour
    {
        /// <summary>By the names in music/interface.kpk.</summary>
        public enum Kind { click, start, hover, slotChanger, missionSuccess, missionFail, countdown }

        static PageSounds one;
        readonly AudioSource[] sources = new AudioSource[Enum.GetValues(typeof(Kind)).Length];

        /// <summary>For DevSound.</summary>
        internal static Action<string> Told;
        /// <summary>False before a login.</summary>
        public static bool On;

        public static void Open()
        {
            On = true;
            if (one) return;
            (one = new GameObject("Page sounds").AddComponent<PageSounds>()).Load(false);
        }

        void Awake() => AudioSettings.OnAudioConfigurationChanged += Load;
        void OnDestroy() => AudioSettings.OnAudioConfigurationChanged -= Load;

        /// <summary>Again with another loudspeaker, which takes the opened sounds away.</summary>
        async void Load(bool device)
        {
            try
            {
                var pack = new PackData(await GamePack.Read("music/interface.kpk"));
                var clips = await ItemSounds.Open(pack);
                for (int i = 0; i < clips.Length; i++)
                {
                    int kind = (int)Enum.Parse<Kind>(pack.Document.sounds[i].name);
                    var source = sources[kind] ? sources[kind] : sources[kind] = gameObject.AddComponent<AudioSource>();
                    if (source.clip) Destroy(source.clip);
                    (source.clip, source.playOnAwake, source.ignoreListenerPause) = (ItemSounds.Wide(clips[i], true), false, true);
                }
            }
            catch (IOException missing) { Debug.LogWarning($"no sounds of the interface: {missing.Message}"); }
        }

        public static void Play(Kind kind)
        {
            // The web gives the tick of a room's countdown to the browser itself, which knows of no settings.
            bool plain = kind == Kind.countdown;
            if (!On || !one || one.sources[(int)kind] is not { } source || source.isPlaying && !plain) return;
            source.volume = plain && WebUi.Wanted ? 1 : SoundMix.Fx;
            source.Play();
            Told?.Invoke(kind.ToString());
        }

        public static void Stop(Kind kind) { if (one && one.sources[(int)kind] is { } source && source) source.Stop(); }

        void Update() { for (int i = 0; i < (int)Kind.countdown; i++) if (sources[i] && sources[i].isPlaying) sources[i].volume = SoundMix.Fx; }
    }

    /// <summary>What a page or window lets be heard of what is pressed on it; the nearest one around a button counts.</summary>
    sealed class Heard : MonoBehaviour
    {
        public bool hover, click, resting;
        /// <summary>Not resting: heard only when the mouse comes there, not when it comes up under the mouse.</summary>
        public static void Of(Component place, bool hover, bool click, bool resting = true)
        {
            var rule = place.TryGetComponent<Heard>(out var known) ? known : place.gameObject.AddComponent<Heard>();
            (rule.hover, rule.click, rule.resting) = (hover, click, resting);
        }
    }

    /// <summary>A place with buttons of its own on it: the web's canvas has the mouse there also when it comes back from one of them, and lets that be heard.</summary>
    [RequireComponent(typeof(PressSound))]
    sealed class HeardAround : MonoBehaviour, IPointerMoveHandler, IPointerExitHandler
    {
        /// <summary>Where the mouse is: a room that draws itself anew under it is not heard again.</summary>
        static Vector3? on;
        public void OnPointerMove(PointerEventData e)
        {
            var at = transform.position;
            bool here = e.pointerEnter && e.pointerEnter.GetComponentInParent<PressSound>().gameObject == gameObject;
            if (here && on != at) PageSounds.Play(PageSounds.Kind.hover);
            if (here) on = at; else if (on == at) on = null;
        }
        public void OnPointerExit(PointerEventData e) { if (on == transform.position) on = null; }
    }

    /// <summary>The button of a window that the web lays the focus on: the mouse counts as there already, and is heard only when it comes back to it.</summary>
    [RequireComponent(typeof(PressSound))]
    sealed class FirstLit : MonoBehaviour
    {
        Vector3 from;
        bool left;
        void Awake() { from = Input; GetComponent<PressSound>().tells = () => left; }
        void Update() => left |= Input != from && !RectTransformUtility.RectangleContainsScreenPoint((RectTransform)transform, Input);
        static Vector3 Input => UnityEngine.InputSystem.Mouse.current?.position.ReadValue() ?? default;
    }

    /// <summary>Is on everything that can be pressed (UiKit.Clickable).</summary>
    sealed class PressSound : MonoBehaviour, IPointerEnterHandler, IPointerMoveHandler, IPointerExitHandler, IPointerDownHandler, IPointerClickHandler
    {
        /// <summary>These only catch the clicks beside a window or between the parts of a page.</summary>
        static readonly HashSet<string> grounds = new() { "Ground", "Outside", "Rows", "Shade", "Beside", "Away", "Intro", "Track", "Titled", "Batteries", "LotteryItemCont" };
        /// <summary>What the mouse was last heard on: a page that draws itself anew under it is not heard again.</summary>
        static (string name, Vector3 at) last;

        public PageSounds.Kind kind = PageSounds.Kind.click;
        /// <summary>Is heard as soon as it is pressed.</summary>
        public bool early;
        /// <summary>Whether the mouse on it is heard now.</summary>
        public Func<bool> tells;
        Selectable place;
        bool waits;
        PointerEventData finger;

        bool Live => !grounds.Contains(name) && (place ? place : place = GetComponent<Selectable>()).IsInteractable();
        Heard Rule => GetComponentInParent<Heard>();

        public void OnPointerEnter(PointerEventData e)
        {
            if (!WebUi.Wanted || e.reentered || !Live) return;
            bool resting = Rule is not { resting: false };
            if (last.at == transform.position && (last.name == name || !resting)) return;
            if (waits = e.delta == Vector2.zero && !resting) return;
            Mouse();
        }

        public void OnPointerMove(PointerEventData e) { if (waits && e.delta != Vector2.zero) { waits = false; Mouse(); } }

        void Mouse()
        {
            last = (name, transform.position);
            if (Rule is not { hover: false } && tells?.Invoke() != false) PageSounds.Play(PageSounds.Kind.hover);
        }

        public void OnPointerExit(PointerEventData e) { waits = false; if (e.fullyExited && !grounds.Contains(name)) last = default; }
        public void OnPointerDown(PointerEventData e) { finger = e; if (early) Press(e); }
        public void OnPointerClick(PointerEventData e) { if (!early) Press(e); }
        void Press(PointerEventData e) { if (e.button == PointerEventData.InputButton.Left) Pressed(); }

        /// <summary>The fingers that are down on something in there now. A page that is drawn anew meanwhile gives them to what comes in its place (Carry): else quick presses are lost.</summary>
        public static (string name, Vector3 at, PointerEventData finger)[] Down(Component place) =>
            place.GetComponentsInChildren<PressSound>().Where(one => one.finger is { eligibleForClick: true } finger && finger.pointerClick == one.gameObject).Select(one => (one.name, one.transform.position, one.finger)).ToArray();

        public static void Carry((string name, Vector3 at, PointerEventData finger)[] down, Component place)
        {
            foreach (var (name, at, finger) in down)
            {
                var now = place.GetComponentsInChildren<PressSound>().Where(one => one.name == name).OrderBy(one => (one.transform.position - at).sqrMagnitude).FirstOrDefault();
                if (now) (now.finger, finger.pointerClick) = (finger, now.gameObject);
            }
        }

        /// <summary>Also by a key.</summary>
        public void Pressed() { if (Live && Rule is not { click: false }) PageSounds.Play(kind); }
    }
}
