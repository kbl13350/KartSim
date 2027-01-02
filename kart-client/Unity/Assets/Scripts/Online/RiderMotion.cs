using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>What the rider reacts to in one picture. The two counts are of all landings and hits so far.</summary>
    public struct RiderFrame
    {
        public float steer, forwardSpeed, tireTransient, hitStrength;
        public int boosterState, scaleMode, landings, hits;
        /// <summary>What LinkedShow asks for.</summary>
        public int begin;
        public bool exceeding, motorcycle;
        /// <summary>Shown in a page, not driving.</summary>
        public bool parade;
    }

    /// <summary>
    /// Chooses and blends a rider's movements as the web client does (motion-sequencer.ts, animation-selectors.ts); the states are the original's numbers.
    /// </summary>
    public sealed class RiderMotion
    {
        internal const int Win = 12, Lose = 13;
        const int Standing = 0, Straight = 3, StrongHit = 10, Landing = 11, Boost = 14, Riding = 18, BikeBoost = 19, Award = 20;

        internal struct Track<T> { public float[] times; public T[] values; }
        internal sealed class Clip
        {
            public bool loop;
            public uint span, anchor;
            public Track<Vector3>[] moves;
            public Track<Quaternion>[] turns;
            public Track<int> faces;
        }
        struct Motion { public Clip clip; public uint blend, back, span; public bool returns; }

        readonly Dictionary<int, Motion> motions = new();
        readonly GamePack roomPack;
        readonly bool bike, linked, always, reverse;
        readonly Clip source;
        readonly Vector3[] fromPlaces, toPlaces;
        readonly Quaternion[] fromTurns, toTurns;

        public readonly Vector3[] Places;
        public readonly Quaternion[] Turns;
        public int Face { get; private set; }

        Clip target, returnTo;
        uint blend, elapsed, previous, returnBlend, returnAfter, returnFrom, hitAt;
        bool begun, waiting, awarded;
        int state, shown, landings, hits, asked, acted;
        double clock;

        /// <summary>`always`: a kart's own character that never turns into the kart.</summary>
        public RiderMotion(GamePack pack, PackRider rider, bool reverse, bool always, bool room = false, bool onFoot = false)
        {
            (this.reverse, this.always) = (reverse, always);
            (bike, linked) = (rider.pose == 1, rider.pose == 2);
            int bones = rider.bones.Length;
            (Places, fromPlaces, toPlaces) = (new Vector3[bones], new Vector3[bones], new Vector3[bones]);
            (Turns, fromTurns, toTurns) = (new Quaternion[bones], new Quaternion[bones], new Quaternion[bones]);
            // Room actions share numbers with driving states. A seat uses only its own set.
            if (room && rider.pose == 0 && rider.roomClips != null && Array.Find(rider.roomClips, clip => clip.name == "f00") is { } idle)
            {
                roomPack = pack;
                source = Load(pack, idle, bones);
                motions[Standing] = new Motion { clip = source, blend = 250 };
                return;
            }
            var clips = new Dictionary<string, Clip>();
            foreach (var clip in rider.clips) clips[clip.name] = Load(pack, clip, bones);
            // The bike pack carries both the seated starting pose and the driver's standing loop.
            // On foot begin in the loop so the lobby and previews never flash the seated pose.
            source = clips[onFoot && bike ? "f10" : "f00"];
            // Those with a way back are played once, then the one before goes on.
            void Add(int number, string name, uint blend, uint? back = null, uint span = 0)
            {
                if (clips.TryGetValue(name, out var clip))
                    motions[number] = new Motion { clip = clip, blend = blend, returns = back != null, back = back ?? 0, span = span > 0 ? span : clip.span };
            }
            if (bike)
            {
                foreach (int number in new[] { 25, 26, 27, 30, 31, 32, 33, 36 }) Add(number, "f10", 250);
                // Restart the bike loop on the same frame as the web client when a result gesture is absent.
                Add(34, clips.ContainsKey("f22") ? "f22" : "f10", 300, 300, 6000);
                Add(35, clips.ContainsKey("f23") ? "f23" : "f10", 300, 300, 6000);
            }
            else
            {
                if (linked)
                {
                    Add(Standing, "f08", 250);
                    Add(Riding, "f11", 250);
                    Add(Straight, clips.ContainsKey("f40") ? "f40" : "f11", 250);  // the same movement for all but eleven of them
                }
                else
                {
                    Add(Straight, "f40", 250);
                    Add(4, "f41", 400);
                    Add(5, "f42", 400);
                }
                Add(8, "f45", 250);
                Add(9, "f46", 250);
                Add(StrongHit, "f47", 50, 150);
                Add(Landing, "f48", 50, 150);
                Add(Boost, "f51", 100);
                Add(Win, "f49", 250, 250, 5000);
                Add(Lose, "f50", 250, 250, 5000);
            }
            Add(BikeBoost, "f54", 100);
        }

        /// <summary>One more movement, begun by RiderFrame.begin.</summary>
        internal void Learn(int number, GamePack pack, PackRiderClip clip, uint blend) => motions[number] = new Motion { clip = Load(pack, clip, Places.Length), blend = blend };

        internal static Clip Load(GamePack pack, PackRiderClip from, int bones)
        {
            var keys = pack.Array<float>(from.keys);
            int at = 0;
            Track<T> Read<T>(int channel, int size, Func<int, T> value)
            {
                // Some seated pets omit the trailing static bones. Sample gives empty tracks their rest pose.
                int count = channel < from.counts.Length ? from.counts[channel] : 0;
                if (count == 0) return new Track<T> { times = Array.Empty<float>(), values = Array.Empty<T>() };
                var track = new Track<T> { times = new float[count], values = new T[count] };
                for (int i = 0; i < count; i++, at += size) (track.times[i], track.values[i]) = (keys[at], value(at + 1));
                return track;
            }
            var clip = new Clip { loop = from.loop, span = (uint)from.span, moves = new Track<Vector3>[bones], turns = new Track<Quaternion>[bones],
                faces = new Track<int> { times = from.faceTimes, values = from.faces } };
            for (int bone = 0; bone < bones; bone++)
            {
                clip.moves[bone] = Read(bone * 2, 4, i => new Vector3(-keys[i], keys[i + 1], keys[i + 2]));
                clip.turns[bone] = Read(bone * 2 + 1, 5, i => new Quaternion(keys[i], -keys[i + 1], -keys[i + 2], keys[i + 3]));
            }
            return clip;
        }

        public void Reset()
        {
            state = linked || roomPack != null ? Standing : Straight;
            shown = Shown(state);
            // Far enough from zero for a hard hit in the first second.
            (clock, hitAt, asked, waiting, awarded, acted) = (1000, 0, 0, false, false, 0);
            source.anchor = 0;
            Sample(source, 0, Places, Turns);
            Begin(motions[shown].clip, motions[shown].blend);
        }

        public void Celebrate(bool won) => asked = won ? Win : Lose;

        /// <summary>On the award stand, where only Act moves the rider (ResultMotionController). On a bike all goes on as while driving.</summary>
        public void Stand()
        {
            Reset();
            if (bike) return;
            (awarded, state, shown) = (true, Award, Award);
            Begin(source, 250);
        }

        /// <summary>A room expression or, on the award stand, 3 straight, 4 left, 5 right, 12 cheers.</summary>
        public void Act(int motion)
        {
            if (roomPack != null)
            {
                // Decode only actions actually used in this seat, especially in a 50-player room.
                if (!motions.TryGetValue(motion, out var action))
                {
                    string name = $"f{motion:00}";
                    var clip = Array.Find(roomPack.Document.rider.roomClips, one => one.name == name);
                    if (clip == null) return;
                    uint fade = motion == 21 ? 250u : 300u;
                    motions[motion] = action = new Motion { clip = Load(roomPack, clip, Places.Length), blend = fade, back = fade, span = (uint)clip.span, returns = true };
                }
                Begin(action);  // A second message can restart even the same expression.
                return;
            }
            if (!awarded || motion == acted) return;
            if (!waiting) Submit(motion);
            acted = motion;
        }

        public void Update(in RiderFrame frame, float deltaTime)
        {
            clock += deltaTime * 1000.0;
            uint now = (uint)clock;
            if (!awarded && roomPack == null)
            {
                if (asked != 0) Submit(asked);
                asked = 0;
                Submit(Choose(frame, now));
                (landings, hits) = (frame.landings, frame.hits);
            }
            Play(now);
        }

        int Choose(in RiderFrame frame, uint now)
        {
            if (frame.begin != 0) return frame.begin;
            if (now - hitAt < 1000) return state;
            // A count starts anew with the race.
            if (frame.landings != landings && frame.landings != 0) return Landing;
            if (frame.hits != hits && frame.hits != 0)
            {
                if (frame.hitStrength <= 30) return frame.hitStrength > 15 ? Landing : state;
                hitAt = now;
                return StrongHit;
            }
            bool boosting = frame.exceeding || frame.boosterState is >= 1 and < 12 or >= 13 and < 17;
            if (frame.scaleMode != 0 || boosting && !linked) return frame.motorcycle ? BikeBoost : Boost;
            if (linked && (boosting || frame.boosterState == 18)) return always ? Boost : Riding;
            if (frame.forwardSpeed <= -0.3f) return reverse ? state : frame.steer < 0 ? 9 : 8;
            if (always && linked && frame.parade) return Straight;
            if (linked) return frame.forwardSpeed < 0.3f ? Standing : Riding;
            if (frame.tireTransient != 0 || frame.steer == 0) return Straight;
            return frame.steer > 0 != reverse ? 4 : 5;
        }

        // On a bike most states show the same clip, begun anew.
        int Shown(int number) => !bike ? number : number switch
        {
            Straight => 25, 4 => 26, 5 => 27, 8 => 30, 9 => 31, StrongHit => 32, Landing => 33, Win => 34, Lose => 35, Boost => 36, _ => number,
        };

        void Submit(int number)
        {
            int next = Shown(number);
            // Nothing but the next hit breaks into a hit or a cheer; a kart's own character goes on at once.
            if (next == shown || !motions.TryGetValue(next, out var motion) || waiting && !motion.returns && !linked) return;
            (state, shown) = (number, next);
            Begin(motion);
        }

        void Begin(Motion motion)
        {
            if (!motion.returns) waiting = false;
            else
            {
                if (!waiting) (returnTo, returnBlend) = (target, motion.back);
                (waiting, returnAfter, returnFrom) = (true, motion.blend + motion.span, 0);
            }
            Begin(motion.clip, motion.blend);
        }

        void Begin(Clip clip, uint milliseconds)
        {
            Array.Copy(Places, fromPlaces, Places.Length);
            Array.Copy(Turns, fromTurns, Turns.Length);
            target = clip;
            clip.anchor = 0;
            Sample(clip, 0, toPlaces, toTurns);
            Face = clip.faces.values[Key(clip, clip.faces.times, 0, out _)];
            (blend, elapsed, begun) = (milliseconds, 0, true);
        }

        void Play(uint now)
        {
            if (waiting && returnFrom == 0) returnFrom = now;
            else if (waiting && now - returnFrom >= returnAfter)
            {
                waiting = false;
                Begin(returnTo, returnBlend);
            }
            elapsed += begun ? 1 : now - previous;
            (previous, begun) = (now, false);
            if (elapsed > blend)
            {
                Sample(target, elapsed - blend, Places, Turns);
                Face = target.faces.values[Key(target, target.faces.times, elapsed - blend, out _)];
                return;
            }
            float share = (float)elapsed / blend;
            for (int i = 0; i < Places.Length; i++)
            {
                Places[i] = Vector3.LerpUnclamped(fromPlaces[i], toPlaces[i], share);
                var to = toTurns[i];
                Turns[i] = Turn(fromTurns[i], Quaternion.Dot(fromTurns[i], to) < 0 ? new Quaternion(-to.x, -to.y, -to.z, -to.w) : to, share);
            }
        }

        internal static void Sample(Clip clip, uint time, Vector3[] places, Quaternion[] turns)
        {
            // A clip runs from the moment it is first asked for.
            if (clip.anchor == 0) clip.anchor = time;
            for (int i = 0; i < places.Length; i++)
            {
                var (move, turn) = (clip.moves[i], clip.turns[i]);
                places[i] = Vector3.zero;
                turns[i] = Quaternion.identity;
                if (move.times.Length > 0)
                {
                    int key = Key(clip, move.times, time, out float share);
                    places[i] = share > 0 ? Vector3.LerpUnclamped(move.values[key], move.values[key + 1], share) : move.values[key];
                }
                if (turn.times.Length > 0)
                {
                    int key = Key(clip, turn.times, time, out float share);
                    turns[i] = share > 0 ? Turn(turn.values[key], turn.values[key + 1], share) : turn.values[key];
                }
            }
        }

        /// <summary>The original's quick slerp: a little off the exact one, and between two keys not always the shorter way.</summary>
        internal static Quaternion Turn(Quaternion a, Quaternion b, float share)
        {
            float bend = 1 - Quaternion.Dot(a, b) * 0.82279688f, near = Mathf.Min(share, 1 - share);
            bend *= bend * 0.58549219f;
            float part = ((near + near - 3) * bend * near + 1 + bend) * near;
            if (share > 0.5f) part = 1 - part;
            return new Quaternion(a.x + (b.x - a.x) * part, a.y + (b.y - a.y) * part, a.z + (b.z - a.z) * part, a.w + (b.w - a.w) * part).normalized;
        }

        /// <summary>The key before a time, and how far it is on the way to the next.</summary>
        internal static int Key(Clip clip, float[] times, uint time, out float share)
        {
            share = 0;
            if (times.Length < 2) return 0;
            float at = time - clip.anchor, first = times[0], length = times[^1] - first;
            if (length > 0) at = clip.loop ? at % length + first : Mathf.Clamp(at, first, times[^1]);
            int key = 0;
            while (key + 1 < times.Length && at > times[key + 1]) key++;
            if (key + 1 < times.Length && times[key + 1] > times[key]) share = Mathf.Max(0, at - times[key]) / (times[key + 1] - times[key]);
            return key;
        }
    }
}
