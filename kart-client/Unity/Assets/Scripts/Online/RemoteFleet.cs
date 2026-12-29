using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The karts of the others in a race: takes their motion frames and tells every frame of the picture where each one is,
    /// how it is drawn, whether it can be hit, and who is sent this player's own frames (remote-fleet.ts, race-peer-cadence.ts).
    /// Times are this client's milliseconds; `clock` is what the server's clock is ahead of them.
    /// </summary>
    public sealed class RemoteFleet
    {
        const int FreshFor = 1000, ResetShows = 2000;

        public sealed class Kart
        {
            public readonly string playerId;
            public readonly int slot;
            public readonly KartParameters parameters;
            internal readonly RemoteMotion motion;
            internal readonly RemoteSmoother smoother = new();
            internal Func<RemotePose, RemotePose> ground;
            internal long? receivedAt, resetStartedAt;
            internal bool loaded;
            /// <summary>Drives by the service's hand: never a member of the room.</summary>
            internal readonly bool ai;
            /// <summary>How many of this racer's giant states have come.</summary>
            internal int Giants;
            internal long? progressAt;

            /// <summary>Left the room, or never came into the race.</summary>
            public bool Departed { get; internal set; }
            /// <summary>The newest frame, for what it tells of wheels, boosters and speed; null before the first.</summary>
            public MotionFrame? Frame { get; internal set; }
            /// <summary>Race progress of the newest frame that had some.</summary>
            public (double distance, int lap, uint? finishMs)? Progress { get; internal set; }
            public Vector3 VisualScale { get; internal set; } = Vector3.one;
            // The previous picture remains valid between Receive and Update.
            // Only the predictor decides whether a collision body is available.
            public bool HasPose => smoother.Shown.HasValue || motion.HasPose;
            internal bool Snapped => smoother.Snapped;
            /// <summary>Where it is drawn.</summary>
            public RemotePose Pose => smoother.Shown ?? new RemotePose { position = new Spot(motion.Position), rotation = motion.Rotation };
            public Vector3 Velocity => new Spot(motion.Velocity).Web.Unity;
            public float SpeedKmh => motion.Velocity.magnitude * 3.6f;
            /// <summary>Nothing has come for more than 5 seconds.</summary>
            public bool Silent => motion.Silent;

            internal Kart(string playerId, int slot, KartParameters parameters, bool ai)
            {
                (this.playerId, this.slot, this.parameters, this.ai) = (playerId, slot, parameters, ai);
                motion = new RemoteMotion(parameters.mass);
            }

            /// <summary>A kart without news blinks, and so does one that was put back onto the track.</summary>
            public bool Visible(double now)
            {
                if (Departed || !motion.Active && (long)now % 200 < 100) return false;
                double reset = now - (resetStartedAt ?? long.MinValue / 2);
                return reset > ResetShows || Math.Floor(Math.Max(0, reset) / 100) % 2 == 0;
            }

            /// <summary>It races and has told so within the last second.</summary>
            public bool Fresh(double now) => !Departed && motion.HasPose && receivedAt is { } at && now >= at && now - at <= FreshFor
                && Progress?.finishMs == null && resetStartedAt == null;
        }

        readonly RoadRay road;
        readonly double clock;
        readonly Kart[] karts;
        readonly bool crowd;
        long lastBeat;

        /// <summary>By race slot, the order in which contacts are resolved.</summary>
        public IReadOnlyList<Kart> Karts => karts;
        public Kart Of(string playerId) => Array.Find(karts, kart => kart.playerId == playerId);

        /// <summary>`crowd`: 50人乱斗, whose service sends the frames on by itself, those of the far ones seldom.</summary>
        public RemoteFleet(IEnumerable<(RoomMember member, int slot, KartParameters parameters)> others, bool crowd, double clock, RoadRay road)
        {
            (this.crowd, this.clock, this.road) = (crowd, clock, road);
            karts = others.OrderBy(other => other.member.slot).Select(other =>
                new Kart(other.member.playerId, other.slot, other.parameters, other.member.ai)).ToArray();
            foreach (var kart in karts)
                kart.ground = pose => kart.motion.Frame is { } anchor ? RemoteGround.Constrain(this.road, pose, anchor,
                    kart.parameters.halfWidth * kart.VisualScale.x, kart.parameters.halfLength * kart.VisualScale.z) : pose;
        }

        /// <summary>A time of the wire (32 bits of the server's milliseconds) on this client's clock.</summary>
        long Local(uint tick, double now)
        {
            double wire = tick + Math.Round((now + clock - tick) / 4294967296.0) * 4294967296.0;
            return (long)Math.Truncate(wire - clock);
        }

        /// <summary>False for a frame that is not looked at.</summary>
        public bool Receive(in MotionFrame frame, double at)
        {
            int slot = frame.slot;
            if (Array.Find(karts, one => one.slot == slot) is not { Departed: false } kart) return false;
            if (kart.Frame is { } before && unchecked(frame.sequence - before.sequence) is 0 or >= 0x80000000) return false;
            long now = (long)at, sampled = Local(frame.tick, now);
            if (sampled <= 0 || now <= 0) return false;
            bool accepted = kart.motion.Receive(frame, sampled, now);
            kart.Frame = frame;
            if ((frame.parts & MotionPart.Scale) != 0) kart.VisualScale = frame.visualScale;
            if (!accepted) return true;
            kart.receivedAt = now;
            kart.resetStartedAt = (frame.parts & MotionPart.Reset) != 0 ? Local(frame.resetStartedAt, now) : null;
            if ((frame.parts & MotionPart.Progress) != 0) (kart.Progress, kart.progressAt) = ((frame.distance, frame.lap, frame.finishElapsedMs), sampled);
            return true;
        }

        /// <summary>How far a racer is; in a crowd, whose far ones are seldom heard of, as far as their speed has taken them since.</summary>
        public double Distance(Kart kart, double now)
        {
            if (kart.Progress is not { } progress) return double.NegativeInfinity;
            if (!crowd || progress.finishMs != null || kart.progressAt is not { } at || kart.Frame is not { forwardSpeed: > 0 and var speed }) return progress.distance;
            return progress.distance + speed * Math.Clamp((now - at) / 1000, 0, 1);
        }

        /// <summary>Who is still in the race, from the room's newest snapshot.</summary>
        public void SetRoom(RoomSnapshot room)
        {
            if (room.race == null) return;
            foreach (var kart in karts)
            {
                kart.loaded = room.race.loadedIds.Contains(kart.playerId);
                // Past the loading a racer who has not loaded was dropped by the server and will never drive.
                if (!kart.ai && !room.members.Any(member => member.playerId == kart.playerId) || room.phase != "loading" && !kart.loaded) kart.Departed = true;
            }
        }

        /// <summary>`locked`: before the start and after the end the karts stand where their last frame put them.</summary>
        public void Update(double at, bool locked)
        {
            long now = (long)at;
            foreach (var kart in karts)
            {
                bool anchored = kart.motion.Anchored;
                kart.motion.Update(now, locked);
                kart.smoother.Observe(kart.motion, now, anchored, locked, kart.ground, kart.motion.ReplacedAge, kart.motion.Frame);
            }
        }

        /// <summary>The kart as the physics meets it; null when it cannot be hit.</summary>
        public RacePeer? PeerOf(Kart kart) => kart.Departed || !kart.motion.Collides || kart.motion.Frame is not { } frame ? null : new RacePeer
        {
            slot = kart.slot, position = kart.motion.Position, rotation = kart.motion.Rotation, velocity = kart.motion.Velocity, angularVelocity = kart.motion.Angular,
            mass = kart.parameters.mass, halfWidth = kart.parameters.halfWidth, halfLength = kart.parameters.halfLength,
            // The web weakens contacts with late frames only over its direct links, which this client does not have.
            scaleX = frame.collisionScaleX, scaleY = frame.collisionScaleY, collisionScale = 1,
        };

        /// <summary>
        /// Who gets a frame at this time, as bits of their slots: at most every 64 ms, then all. The original sent to those over 60 m away only
        /// every 256 or 512 ms; one that hit a wall meanwhile was seen driving on and then jumping back by tens of metres.
        /// Null: none is due.
        /// </summary>
        public int? Recipients(double at)
        {
            long beat = (long)at >> 6;
            if (beat == lastBeat) return null;
            lastBeat = beat;
            return crowd ? 0xff : karts.Where(kart => kart.loaded && !kart.Departed).Aggregate(0, (bits, kart) => bits | 1 << kart.slot);
        }
    }
}
