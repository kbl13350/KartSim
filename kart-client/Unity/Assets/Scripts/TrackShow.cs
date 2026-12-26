using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    // What tools/export/trackshow.js writes; the models and sounds are those of PackDocument, by their numbers from 1 on.
#pragma warning disable 0649
    [Serializable] public class PackWarpCamera { public int node; public float fov, near, far; }  // far is 0 when the track has none
    [Serializable] public class PackEvent { public int model, sound; public float ms; }

    public partial class PackDocument
    {
        public PackWarpCamera warpCamera;
        public PackEvent[] events;
        /// <summary>How many carriers of the track hold an item.</summary>
        public int carried;
    }
#pragma warning restore 0649

    /// <summary>
    /// What a track does to the own kart, as it is seen and heard: warps (warp-next-controller.ts) with their camera, black bars
    /// and blinking kart, what events put on the kart (track-event-effect-pool.ts), the items of the carriers and what they do
    /// (TrackTraps), the blinking of a reset. The physics tells after each tick what happened. Times are the scene clock's.
    /// </summary>
    sealed class TrackShow : IDisposable
    {
        const float BarHeight = 0.09375f;
        const double BarsMoveMs = 375, BarsStayMs = 4000;

        readonly TrackView track;
        readonly Camera camera;
        readonly DriveCamera follow;
        readonly RaceHud hud;
        readonly PackEvent[] events;
        readonly ItemModel[] models;
        readonly PackSounds sounds;
        readonly AudioSource[] playing;
        readonly ItemPlayer player;
        readonly ItemDraws draws;
        readonly List<(PackEvent what, double start)> effects = new();
        readonly RectTransform[] bars = new RectTransform[2];
        GameObject canvas;
        TrackTraps traps;
        TrackState state = TrackState.Quiet;
        double heardAt;
        float near, far;
        bool watching, cameraAnew, veiled;

        TrackShow(TrackView track, Camera camera, DriveCamera follow, RaceHud hud, PackSounds sounds)
        {
            (this.track, this.camera, this.follow, this.hud, this.sounds) = (track, camera, follow, hud, sounds);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevCurrent = this;
#endif
            var document = track.Pack.Document;
            events = document.events ?? Array.Empty<PackEvent>();
            models = Array.ConvertAll(document.models ?? Array.Empty<PackModel>(), model => new ItemModel(track.Pack, model));
            if (models.Length > 0) draws = new ItemDraws();
            playing = new AudioSource[sounds.clips.Length];
            if (playing.Length > 0) player = new ItemPlayer(playing.Length);
        }

        /// <summary>
        /// Loads what the track needs beside its pack. `race` is null for a race of one's own; one with items shows what the
        /// carriers hold itself. What cannot be had is not seen, the race goes on without.
        /// </summary>
        public static async Awaitable<TrackShow> Create(TrackView track, Camera camera, DriveCamera follow, RaceHud hud, string server, IRaceView race = null, Action<float> progress = null)
        {
            var document = track.Pack.Document;
            var sounds = new PackSounds(track.Pack.Data);
            try { await sounds.Open(); }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException) { Debug.LogWarning($"sounds of {document.id}: {error.Message}"); }
            if (!track) { sounds.Dispose(); throw new OperationCanceledException(); }
            var show = new TrackShow(track, camera, follow, hud, sounds);
            if (document.carried == 0 || race is { Items: true }) return show;
            try { show.traps = await TrackTraps.Load(document.id, track, race, camera, server, progress); }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"traps of {document.id}: {error.Message}"); }
            return show;
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static TrackShow DevCurrent;
        internal TrackState DevState => state;
#endif

        /// <summary>For the next race on the same track.</summary>
        public void Reset()
        {
            state = TrackState.Quiet;
            effects.Clear();
            player?.StopAll();
            traps?.Reset();
            (cameraAnew, follow.FovFactor) = (false, 0);
            Watch(false);
            Veil(false);
            ShowBars(0);
        }

        /// <summary>Not while the kart blinks.</summary>
        public bool KartShown => state.resetVisible != 0 && (state.warpPhase != 1 || state.warpAgeMs >= 500 || state.warpAgeMs / 100 % 2 == 0);

        /// <summary>
        /// After a tick, which ended at `at` of the scene's clock. True when the kart was put somewhere else in it: that is no way
        /// it went, and is not drawn as one.
        /// </summary>
        public bool Hear(in TrackState now, in RaceItems items, double at)
        {
            var before = state;
            (state, heardAt) = (now, at);
            bool moved = state.teleports != before.teleports;
            if (state.events != before.events && state.lastEvent >= 0 && state.lastEvent < events.Length) Begin(events[state.lastEvent], at - state.lastEventAgeMs);
            // The camera starts anew one tick after a fairy's warp, and goes on from where it was after another.
            if (cameraAnew) follow.Restart();
            cameraAnew = moved && state.warpFairy != 0;
            follow.FovFactor = state.warpPhase == 6 ? state.warpFov : 0;
            traps?.Hear(before, state, items, at - TrackView.SceneAtGo);
            return moved || before.resetPhase == 1 && state.resetPhase != 1;
        }

        void Begin(PackEvent what, double start)
        {
            if (what.model == 0) return;
            effects.Add((what, start));
            // A sound that still plays is not begun again.
            if (what.sound == 0 || sounds.Wide(what.sound - 1) is not { } clip || playing[what.sound - 1] is { } old && player.Plays(old) && old.clip == clip && old.isPlaying) return;
            playing[what.sound - 1] = player.Play(clip, 1, 0, false);
        }

        /// <summary>Places the camera of the frame: behind the kart, or where the warp has it.</summary>
        public void Look(KartState shown, float seconds, double sceneMs)
        {
            Watch(state.warpPhase is 2 or 3 && track.Pack.Document.warpCamera is { far: > 0 });
            if (watching)
            {
                track.PlaceWarpCamera(camera, sceneMs);
                follow.Miss(seconds);
                return;
            }
            traps?.Steady(ref shown, sceneMs - TrackView.SceneAtGo);
            follow.Follow(shown, seconds, track.Effects);
        }

        void Watch(bool on)
        {
            if (watching == on) return;
            watching = on;
            if (on) (near, far) = (camera.nearClipPlane, camera.farClipPlane);
            else (camera.nearClipPlane, camera.farClipPlane) = (near, far);
        }

        void Veil(bool on)
        {
            if (veiled != on) hud.Veil(veiled = on);
        }

        /// <summary>After the kart, the camera and the track stand for this frame. `kart`: the drawn one.</summary>
        public void Show(in KartState shown, Transform kart, double sceneMs)
        {
            Veil(state.Warping);
            ShowBars(state.Warping ? Bars(state.warpAgeMs + sceneMs - heardAt) : 0);
            effects.RemoveAll(effect => sceneMs > effect.start + effect.what.ms);
            if (effects.Count > 0 && KartShown)
            {
                var mount = Matrix4x4.TRS(shown.position, shown.Rotation, shown.visualScale);
                foreach (var (what, start) in effects) models[what.model - 1].Draw(Math.Max(0, sceneMs - start), mount, camera.transform, draws);
            }
            draws?.Show(camera.transform, camera.farClipPlane, track);
            player?.Collect();
            traps?.Show(kart, sceneMs - TrackView.SceneAtGo);
        }

        static float Bars(double ms) => (float)(ms < 0 ? 0 : ms < BarsMoveMs ? ms / BarsMoveMs : ms < BarsStayMs ? 1 : ms < BarsStayMs + BarsMoveMs ? 1 - (ms - BarsStayMs) / BarsMoveMs : 0);

        void ShowBars(float ratio)
        {
            if (!canvas)
            {
                if (ratio <= 0) return;
                canvas = new GameObject("Warp bars", typeof(Canvas));
                canvas.GetComponent<Canvas>().renderMode = RenderMode.ScreenSpaceOverlay;
                canvas.GetComponent<Canvas>().sortingOrder = -1;  // menus stay above them
                for (int i = 0; i < 2; i++)
                {
                    bars[i] = UiKit.At("Bar", canvas.transform, Vector2.zero, Vector2.zero, Vector2.zero);
                    bars[i].gameObject.AddComponent<Image>().color = Color.black;
                }
            }
            if (canvas.activeSelf != ratio > 0) canvas.SetActive(ratio > 0);
            if (ratio <= 0) return;
            var view = camera.pixelRect;
            float height = Mathf.Floor(Mathf.Floor(view.height * BarHeight + 0.5f) * ratio + 0.5f);
            bars[0].sizeDelta = bars[1].sizeDelta = new Vector2(view.width, height);
            bars[0].anchoredPosition = view.min;
            bars[1].anchoredPosition = new Vector2(view.xMin, view.yMax - height);
        }

        public void Dispose()
        {
            Reset();
            traps?.Dispose();
            player?.Dispose();
            foreach (var model in models) model.Dispose();
            draws?.Dispose();
            sounds.Dispose();
            UnityEngine.Object.Destroy(canvas);
        }
    }
}
