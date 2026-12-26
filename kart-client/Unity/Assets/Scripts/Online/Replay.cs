using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// 回放: a recording is watched on its track (timeattack/replay-observe.ts and replay-session.ts of the web client). It has a clock of its own,
    /// which stands, runs slower or is set; the cameras are around the kart that is watched.
    /// </summary>
    sealed class Replay
    {
        /// <summary>The cameras by their keys, with the string each is called by.</summary>
        public static readonly (char key, string name)[] Cameras =
        {
            ('A', "第3人称视角"), ('Q', "第1人称视角"), ('S', "俯视视角"), ('D', "正面视角"), ('E', "正面旋转视角"), ('F', "左侧注视视角"),
            ('R', "右侧注视视角"), ('V', "低角度注视视角"), ('G', "低角度固定视角"), ('T', "高角度固定视角"), ('H', "左侧面视角"), ('Y', "右侧面视角"),
        };

        public readonly TrackEntry track;
        public readonly SoloMode mode;
        public readonly string rider;
        /// <summary>The time that was driven, and how long the recording is, countdown and all.</summary>
        public readonly int recordMs, lastMs;
        readonly Ksv run;

        /// <summary>The time of the recording, from the countdown on.</summary>
        public double Ms { get; private set; }
        public float Rate { get; private set; } = 1;
        public bool Stands { get; private set; }
        public bool Facts = true;
        public char Camera { get; private set; } = 'A';
        public float SpeedKmh { get; private set; }
        public SoloGhost Ghost { get; private set; }
        public Action Leave;
        public string Countdown { get; private set; }

        double natural, seenMs = -1;
        float zoom = 1, turn, lift;
        Vector3 seenAt, velocity;
        (char camera, Vector3 eye, int side)? stand;
        IReplayView view;

        public Replay(Ksv run, TrackEntry track, SoloMode mode, string rider, int recordMs)
        {
            (this.run, this.track, this.mode, this.rider, this.recordMs) = (run, track, mode, rider, recordMs);
            lastMs = Math.Max(recordMs, run.records[0][^1].Ms);
        }

        /// <summary>The race it is watched in.</summary>
        public SoloTask Task(Action back) => new()
        {
            track = track, mode = mode, Watch = this, Back = _ => back(),
            Rivals = async address =>
            {
                run.players[0].name = rider;
                var all = await SoloGhost.Of(run, address, most: 1);
                Ghost = all[0];
                return all;
            },
        };

        public void Begin(RaceHud hud)
        {
            (Ms, natural, seenMs, Rate, Stands) = (0, 0, -1, 1, false);
            Look('A');
            view = WebUi.Wanted ? new ReplayConsole(hud.Over, this) : new MobileReplay(this);
        }

        public void End() { view?.Remove(); view = null; }

        // ---- the clock

        public void Play(float rate) { if (Ms >= lastMs) Set(0); (Rate, Stands) = (rate, false); }
        public void Stand() => Stands = true;
        public void Set(double ms) { Ms = Math.Clamp(ms, 0, lastMs); seenMs = -1; stand = null; }

        // ---- the cameras

        public void Look(char camera) { (Camera, zoom, turn, lift, stand) = (camera, 1, 0, 0, null); seenMs = -1; }

        /// <summary>What the arrow keys do to a camera while they are held, and the one that goes round by itself.</summary>
        public void Adjust(float right, float down, float seconds)
        {
            void Zoom(float by) => zoom = Mathf.Clamp(zoom * Mathf.Exp(by * 0.9f * seconds), 0.4f, 3);
            switch (Camera)
            {
                case 'A' or 'D': Zoom(down); break;
                case 'E': Zoom(down); turn += 0.6f * seconds; break;
                case 'S': Zoom(down); turn += right * 1.6f * seconds; break;
                case 'H' or 'Y': lift = Mathf.Clamp(lift - down * 3 * seconds, -1, 12); Zoom(right); break;
            }
        }

        /// <summary>One frame of it.</summary>
        public void Show(Camera camera, DriveCamera chase, TrackView road, RaceHud hud, float seconds)
        {
            natural += seconds * 1000;
            double before = Ms;
            if (!Stands) Ms = Math.Min(lastMs, Ms + seconds * 1000 * Rate);
            if (Ms >= lastMs) Stands = true;
            double toGo = Ksv.GoMs - natural;
            hud.SetCountdown(Countdown = toGo > 3000 || toGo < -800 ? "" : toGo > 0 ? Mathf.CeilToInt((float)toGo / 1000).ToString() : "GO!");

            Ghost.Show(Ms - Ksv.GoMs, seenMs < 0 ? 0 : seconds);
            var state = Ghost.Now;
            Measure(state.position);
            state.velocity = velocity;
            view.Show(seconds);
            Place(camera, chase, state, road, seconds);
            double scene = TrackView.SceneAtGo - Ksv.GoMs + natural;
            camera.farClipPlane = Camera == 'A' ? 250 : 2000;
            road.Show(scene, camera.transform);
            road.Arrange(Ghost.View, camera.transform);
            KartDriving.Show(camera, road);
            road.ShowWeather(scene, 0, camera);
        }

        /// <summary>How fast it is, over its own time: while that stands, so does this; and it begins anew after a jump.</summary>
        void Measure(Vector3 position)
        {
            double passed = seenMs < 0 ? -1 : Ms - seenMs;
            if (passed == 0) return;
            if (passed is > 0 and <= 500)
            {
                velocity = (position - seenAt) / (float)(passed / 1000);
                SpeedKmh += (velocity.magnitude * 3.6f - SpeedKmh) * Mathf.Min(1, (float)passed / 200);
            }
            else velocity = Vector3.zero;
            (seenMs, seenAt) = (Ms, position);
        }

        void Place(Camera camera, DriveCamera chase, KartState state, TrackView road, float seconds)
        {
            // The web client's poses have the kart's left as "right".
            Vector3 p = state.position, f = state.forward, r = -state.right, u = state.up, kart = p + u * 0.8f;
            void See(Vector3 eye, Vector3 at, Vector3 up, float angle)
            {
                camera.transform.SetPositionAndRotation(eye, Quaternion.LookRotation(at - eye, up));
                (camera.fieldOfView, camera.nearClipPlane) = (angle, 0.5f);
            }
            switch (Camera)
            {
                case 'A':
                    (state.physicsState, state.exceedActive) = (0, 0);
                    camera.nearClipPlane = 1.5f;
                    chase.Follow(state, seconds, road.Effects);
                    camera.transform.position -= camera.transform.forward * (Vector3.Distance(camera.transform.position, kart) * (zoom - 1));
                    break;
                case 'Q': See(p + u * 0.9f + f * 0.6f, p + f * 12 + u * 0.6f, u, 75); break;
                case 'S':
                    var heading = f * Mathf.Cos(turn) - r * Mathf.Sin(turn);
                    See(p + Vector3.up * (18 * zoom), p, new Vector3(heading.x, 0, heading.z), 60);
                    break;
                case 'D': See(p + f * (8 * zoom) + Vector3.up * (2 * zoom), kart, Vector3.up, 60); break;
                case 'E': See(p + (f * Mathf.Cos(turn) + r * Mathf.Sin(turn)) * (8 * zoom) + Vector3.up * (2 * zoom), kart, Vector3.up, 60); break;
                case 'F': See(p + f * 5 - r * 5 + Vector3.up * 3, kart, Vector3.up, 60); break;
                case 'R': See(p + f * 5 + r * 5 + Vector3.up * 3, kart, Vector3.up, 60); break;
                case 'V': See(p + f * 6 + Vector3.up * 0.35f, kart, Vector3.up, 65); break;
                case 'G' or 'T': See(Beside(p, f, r), kart, Vector3.up, Camera == 'G' ? 55 : 45); break;
                case 'H' or 'Y': See(p + r * ((Camera == 'H' ? -7 : 7) * zoom) + Vector3.up * (1.6f + lift), kart, Vector3.up, 60); break;
            }
        }

        /// <summary>A place beside the road ahead, low or high, until the kart is well past it; then the next, at the other side.</summary>
        Vector3 Beside(Vector3 p, Vector3 f, Vector3 r)
        {
            bool high = Camera == 'T';
            if (stand is { } there && there.camera == Camera && (Vector3.Dot(there.eye - p, f) >= 0 || Vector3.Distance(there.eye, p) < (high ? 40 : 22))) return there.eye;
            int side = stand is { } last ? -last.side : 1;
            // The first stamp that is not before a time, of which there is one each 0.1 s.
            var stamps = run.records[0];
            Vector3 At(double ms) { int i = Array.FindIndex(stamps, one => one.Ms >= ms); return stamps[i < 0 ? stamps.Length - 1 : i].Point; }
            var move = At(Ms + (high ? 4000 : 2500)) - At(Ms);
            var ahead = p + (new Vector2(move.x, move.z).magnitude > 5 ? move : f * (high ? 60 : 30));
            var eye = ahead + r * (side * (high ? 2.5f : 3.5f)) + Vector3.up * (high ? 9 : 0.6f);
            stand = (Camera, eye, side);
            return eye;
        }
    }

    /// <summary>What is over the picture while a recording is watched.</summary>
    interface IReplayView
    {
        void Show(float seconds);
        void Remove();
    }
}
