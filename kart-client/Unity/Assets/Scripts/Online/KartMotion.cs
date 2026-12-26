using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// A kart's transform animation out of the original's keys, evaluated as the web client's class `vh` (library.js) does.
    /// States: 0 rest, 1 opening, 2 open, 3 closing, 4 and 6 to and from the dual booster, 5 dual booster.
    /// </summary>
    public sealed class KartMotion
    {
        sealed class Track { public PackTrack source; public Transform node; public bool enabled; public int first; }
        sealed class Clip { public PackClip source; public Track[] tracks; public float[] keys; }
        /// <summary>A node's place, turn and size; what a clip does not tell stays as the one before left it.</summary>
        struct Pose { public Vector3 position, scale; public Quaternion rotation; }
        sealed class Part { public PackObject source; public MeshRenderer renderer; public bool mirrored; }

        const int DualUse = 10;
        readonly Clip[] clips = new Clip[8];
        readonly Pose[] poses, start;
        /// <summary>Of a kart whose animation turns parts inside out by a negative size; Unity would show the wrong side of them.</summary>
        readonly Part[] parts = Array.Empty<Part>();
        readonly GamePack pack;
        readonly float transformTime;
        double clock;
        uint entered;
        /// <summary>The state's clock starts when it is first shown.</summary>
        bool begins;
        float duration;

        public int State { get; private set; }
        /// <summary>It opens, passes into its dual booster and closes by itself, as the web client's previews do (`nF` in its ui.js).</summary>
        public bool Parade { get; set; }
        /// <summary>The same once, as in the web client's garage (`o80`), and whether its flames burn meanwhile.</summary>
        bool once, burns;

        public KartMotion(GamePack pack, Transform[] nodes)
        {
            this.pack = pack;
            var document = pack.Document;
            transformTime = document.transformTime;
            poses = new Pose[nodes.Length];
            start = new Pose[nodes.Length];
            bool mirrors = false;
            foreach (var source in document.clips)
            {
                var clip = clips[source.state] = new Clip { source = source, tracks = new Track[source.tracks.Length], keys = pack.Array<float>(source.keys) };
                int first = 0;
                for (int i = 0; i < clip.tracks.Length; i++)
                {
                    var track = source.tracks[i];
                    clip.tracks[i] = new Track { source = track, node = nodes[track.node], enabled = document.nodes[track.node].visible, first = first };
                    int sizes = first + track.counts[0] + track.counts[1] + track.counts[2] + track.counts[3];
                    for (int key = sizes; key < sizes + track.counts[4]; key++) mirrors |= clip.keys[key * 4 + 1] * clip.keys[key * 4 + 2] * clip.keys[key * 4 + 3] < 0;
                    foreach (int count in track.counts) first += count;
                    var node = nodes[track.node];
                    start[track.node] = new Pose { position = node.localPosition, rotation = node.localRotation, scale = node.localScale };
                }
            }
            if (mirrors) parts = Array.ConvertAll(document.objects, item => new Part { source = item, renderer = nodes[item.node].GetComponent<MeshRenderer>() });
        }

        /// <summary>The parts got new materials, for the side they had at first.</summary>
        public void Renew() { foreach (var part in parts) part.mirrored = false; }

        public void Reset()
        {
            Array.Copy(start, poses, start.Length);
            clock = 1000;
            Parade = once = burns = false;
            Enter(0, 0);
            Advance();
        }

        /// <summary>A kart that has just come shows its rest from the end on, as in the web client.</summary>
        public void Settle()
        {
            clock += 1000000;
            Advance();
        }

        /// <summary>After Reset it opens once. When that is called off the flames go out, and what is open closes in its time.</summary>
        public void Perform(bool on) => (once, burns) = (on || once && State != 0, on);

        /// <summary>What the flames are told while it opens (`ZP`): the state of the physics and of the dual booster.</summary>
        public (int state, int dual)? Flames => !once ? null : !burns || clock - 1000 > 6000 ? (0, 0) : State is 4 or 5 ? (DualUse, 3) : State is 1 or 2 ? (3, 0) : (0, 0);

        /// <summary>`dualMode`: 1 and 2 while a dual booster runs.</summary>
        public void Update(float deltaTime, bool charging, int dualMode, int physicsState)
        {
            clock += deltaTime * 1000.0;
            if (Parade || once)
            {
                double since = clock - 1000;
                once &= since <= 6000 || State != 0;
                if (since > 6000) { if (State is 1 or 2) Enter(3, 0); }
                else if (since > 1000 && State is 0 or 3) Enter(1, 0);
                if (since > (once ? 6000 : 5000)) { if (State is 4 or 5) Enter(6, 0); }
                else if (since > 2000 && State == 2) Enter(4, 0);
                Advance();
                return;
            }
            if (dualMode is 1 or 2)
            {
                if (charging && State == 2) Enter(4, transformTime);
            }
            else if (physicsState != DualUse && State is 4 or 5) Enter(6, 0);
            if (charging && State is 0 or 3) Enter(1, transformTime);
            else if (!charging && State is 1 or 2) Enter(3, 0);
            Advance();
        }

        /// <summary>The flames of a dual booster begin: a kart that did not get ready for them is ready in the next picture but one.</summary>
        public void EnterDualUse()
        {
            if (State >= 4 || clips[4] == null) return;
            Enter(4, 1);
            begins = true;
        }

        /// <summary>`length` in milliseconds stretches the clip; 0 leaves it as it is.</summary>
        void Enter(int state, float length)
        {
            if (clips[state] == null) return;
            State = state;
            entered = (uint)clock;
            duration = length;
            begins = false;
        }

        void Advance()
        {
            var clip = clips[State];
            if (clip == null) return;
            uint now = (uint)clock;
            if (begins) (entered, begins) = (now, false);
            int next = State switch { 1 or 6 => 2, 3 => 0, 4 => 5, _ => -1 };
            if (next >= 0 && clips[next] != null && now - entered >= (duration > 0 ? duration : clip.source.duration))
            {
                Enter(next, 0);
                clip = clips[State];
            }
            float rate = duration > 0 ? clip.source.span / duration : 1;
            foreach (var track in clip.tracks) Place(clip.keys, track, now, rate);
            foreach (var part in parts)
            {
                bool mirrored = part.renderer.localToWorldMatrix.determinant < 0;
                if (mirrored != part.mirrored) part.renderer.sharedMaterials = pack.Materials(part.source, part.mirrored = mirrored);
            }
        }

        void Place(float[] keys, Track track, uint now, float rate)
        {
            var source = track.source;
            var (counts, spans) = (source.counts, source.spans);
            ref var pose = ref poses[source.node];
            int at = track.first;
            if (counts[0] > 0) pose.position = Vector(keys, at, counts[0], Time(now, source.phase, source.cycle, rate, spans[0], spans[1]), -1);
            at += counts[0];
            if (counts[1] > 0)
            {
                float time = Time(now, source.phase, source.cycle, rate, spans[2], spans[3]);
                float x = Angle(keys, at, counts[1], time, source.steps[0]), y = Angle(keys, at + counts[1], counts[2], time, source.steps[1]);
                float z = Angle(keys, at + counts[1] + counts[2], counts[3], time, source.steps[2]);
                pose.rotation = Quaternion.AngleAxis(-z, Vector3.forward) * Quaternion.AngleAxis(-y, Vector3.up) * Quaternion.AngleAxis(x, Vector3.right);
            }
            at += counts[1] + counts[2] + counts[3];
            if (counts[4] > 0) pose.scale = Vector(keys, at, counts[4], Time(now, source.phase, source.cycle, rate, spans[4], spans[5]), 1);
            at += counts[4];
            track.node.SetLocalPositionAndRotation(pose.position, pose.rotation);
            track.node.localScale = pose.scale;

            int last = counts[5] - 1;
            uint seenAt = Time(now, source.seenPhase, source.seenCycle, rate, last > 0 ? (int)keys[at * 4] : 0, last > 0 ? (int)keys[(at + last) * 4] : 0);
            bool seen = track.enabled && keys[(at + Before(keys, at, counts[5], seenAt)) * 4 + 1] != 0;
            if (track.node.gameObject.activeSelf != seen) track.node.gameObject.SetActive(seen);
        }

        /// <summary>Where a channel stands: `cycle` 0 repeats, 1 goes back and forth, 2 stops at the end.</summary>
        uint Time(uint now, int phase, int cycle, float rate, int start, int stop)
        {
            uint begin = entered + (uint)phase, time = now < begin ? 0 : now + (uint)phase - entered;
            if (rate != 1) time = (uint)(time * rate);
            uint length = (uint)((stop - start) * rate);
            if (length == 0) return time;
            // On the way back from the dual booster everything stops at its end.
            return (State == 6 ? 2 : cycle) switch
            {
                0 => time % length + (uint)start,
                1 => (time / length & 1) != 0 ? length - time % length : time % length,
                2 => (uint)Mathf.Clamp(time, start, stop),
                _ => now,
            };
        }

        static int Before(float[] keys, int first, int count, float time)
        {
            int at = 0;
            while (at + 1 < count && time > keys[(first + at + 1) * 4]) at++;
            return at;
        }

        /// <summary>The key before `time`, the one after it and how far between them.</summary>
        static (int from, int to, float share) Between(float[] keys, int first, int count, float time)
        {
            int before = Before(keys, first, count, time), from = (first + before) * 4, to = (first + Mathf.Min(before + 1, count - 1)) * 4;
            return (from, to, keys[to] == keys[from] ? 0 : (time - keys[from]) / (keys[to] - keys[from]));
        }

        static Vector3 Vector(float[] keys, int first, int count, float time, float mirror)
        {
            var (from, to, share) = Between(keys, first, count, time);
            return Vector3.LerpUnclamped(new Vector3(mirror * keys[from + 1], keys[from + 2], keys[from + 3]),
                new Vector3(mirror * keys[to + 1], keys[to + 2], keys[to + 3]), share);
        }

        static float Angle(float[] keys, int first, int count, float time, bool step)
        {
            var (from, to, share) = Between(keys, first, count, time);
            float value = keys[from + 1];
            if (from == to || step) return value * Mathf.Rad2Deg;
            float rise = keys[to + 1] - value, leaving = keys[from + 3], arriving = keys[to + 2];
            return (((leaving + arriving - 2 * rise) * share + 3 * rise - 2 * leaving - arriving) * share * share + leaving * share + value) * Mathf.Rad2Deg;
        }
    }
}
