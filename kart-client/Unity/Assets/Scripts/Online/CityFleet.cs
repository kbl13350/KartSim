using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Everybody else on the line (city-fleet.ts): their karts come and go, are fetched beside the game and are drawn where their
    /// motion frames say, like those of a race. Of the far ones only a dot is known.
    /// </summary>
    sealed class CityFleet
    {
        const int FreshFor = 1000, ShownFor = 5000;

        public sealed class Peer
        {
            public CityMember member;
            public RoomEquipment look;
            public CityKart kart;
            public KartView view;
            public MotionFrame? frame;
            public CityDot? dot;
            public Vector3 scale = Vector3.one * CityData.Scale;
            /// <summary>On foot or on somebody's back seat: the kart is not drawn here.</summary>
            public bool hidden;
            public readonly MultiRaceRules.Slipstream slipstream = new();
            internal RemoteMotion motion;
            internal readonly RemoteSmoother smoother = new();
            internal Func<RemotePose, RemotePose> ground;
            internal long? receivedAt;
            internal int generation;
            internal Vector3 before, now;
            internal Quaternion turnBefore = Quaternion.identity, turnNow = Quaternion.identity;
            /// <summary>In this picture.</summary>
            internal Vector3 shown;
            internal Quaternion turnShown = Quaternion.identity;
            internal bool placed;

            public int Seat => member.id % 8;
            public Vector3 Velocity => motion is { HasPose: true } ? new Spot(motion.Velocity).Web.Unity : Vector3.zero;
            public Vector3 Position => now;
            public Quaternion Rotation => turnNow;
            public bool Fresh(double at) => motion != null && receivedAt is { } heard && at - heard <= FreshFor;

            /// <summary>Its kart stands or drives here for all to see.</summary>
            public bool Visible(double at) => view && !hidden && (receivedAt is { } heard ? at - heard < ShownFor || member.state == "parked" : member.state != "afk" && member.pose != null);

            /// <summary>Where it is known to be: by its frames, by the radar, by what the node said first.</summary>
            internal (Vector3 position, Quaternion rotation)? Pose()
            {
                if (motion is { HasPose: true })
                {
                    var pose = smoother.Shown ?? new RemotePose { position = new Spot(motion.Position), rotation = motion.Rotation };
                    return (pose.position.Web.Unity, pose.rotation.Unity);
                }
                if (dot is { } seen) return (CityData.World(seen.x, member.pose?.y ?? 0, seen.z), CityData.Turn(0));
                return member.pose is { } first ? (CityData.World(first), CityData.Turn(first.heading)) : null;
            }
        }

        readonly Dictionary<int, Peer> peers = new();
        readonly string instance, server, me;
        readonly RoadRay road;
        readonly Func<double> clock;
        readonly VehicleRoad around;
        bool closed;

        public delegate bool VehicleRoad(Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal);

        public int Count => peers.Count;
        public IEnumerable<Peer> All => peers.Values;
        public Peer Of(int id) => peers.GetValueOrDefault(id);
        public Peer Of(string playerId)
        {
            foreach (var peer in peers.Values) if (peer.member.playerId == playerId) return peer;
            return null;
        }

        /// <summary>`clock`: what the node's clock is ahead of this client's.</summary>
        public CityFleet(string instance, string server, string me, Func<double> clock, RacePhysics physics)
        {
            (this.instance, this.server, this.me, this.clock, road, around) = (instance, server, me, clock, physics.Road, physics.Road);
        }

        public Peer Add(CityMember member)
        {
            if (closed || member.playerId == me) return null;
            if (Of(member.playerId) is { } known)
            {
                peers.Remove(known.member.id);
                known.member = member;
                return peers[member.id] = known;
            }
            var peer = peers[member.id] = new Peer { member = member, look = member.equipment };
            peer.ground = pose => peer.motion.Frame is { } anchor && peer.kart != null ? RemoteGround.Constrain(road, pose, anchor,
                peer.kart.Parameters.halfWidth * peer.scale.x, peer.kart.Parameters.halfLength * peer.scale.z) : pose;
            Fetch(peer);
            return peer;
        }

        /// <summary>Other gear: the new kart takes the place of the old one when it is here.</summary>
        public void Wear(int id, RoomEquipment equipment)
        {
            if (Of(id) is not { } peer) return;
            peer.member.equipment = equipment;
            Look(peer, equipment);
        }

        /// <summary>What he is seen in: his own gear, or somebody else's kart with him in it.</summary>
        public void Look(Peer peer, RoomEquipment equipment)
        {
            if (JToken.DeepEquals(Equipment.Json(peer.look), Equipment.Json(equipment))) return;
            peer.look = equipment;
            Fetch(peer);
        }

        /// <summary>Before a kart goes.</summary>
        public event Action<Peer> Dropping;

        async void Fetch(Peer peer)
        {
            int mine = ++peer.generation;
            try
            {
                var kart = await CityKart.Fetch(peer.look, server);
                await Awaitable.NextFrameAsync();
                if (closed || mine != peer.generation || Of(peer.member.id) != peer) return;
                var view = kart.Build(instance, peer.Seat);
                view.Around.Road = (Vector3 from, Vector3 movement, out Vector3 point, out Vector3 normal) => around(from, movement, out point, out normal);
                view.Around.Others = true;
                if (view.Effects != null) (view.Effects.Others, view.Effects.Blurs) = (true, false);
                view.gameObject.SetActive(false);
                Drop(peer);
                (peer.view, peer.kart) = (view, kart);
                peer.motion ??= new RemoteMotion(kart.Parameters.mass);
            }
            catch (Exception error) when (error is not OperationCanceledException) { Debug.LogWarning($"city: the kart of {peer.member.name}: {error.Message}"); }
        }

        void Drop(Peer peer)
        {
            if (!peer.view) return;
            Dropping?.Invoke(peer);
            peer.view.Effects?.Reset();
            UnityEngine.Object.Destroy(peer.view.gameObject);
            peer.view = null;
        }

        public void Remove(int id)
        {
            if (!peers.Remove(id, out var peer)) return;
            peer.generation++;
            Drop(peer);
        }

        /// <summary>A time of the wire (32 bits of the node's milliseconds) on this client's clock.</summary>
        long Local(uint tick, double now)
        {
            double wire = tick + Math.Round((now + clock() - tick) / 4294967296.0) * 4294967296.0;
            return (long)Math.Truncate(wire - clock());
        }

        public void Receive(int id, in MotionFrame frame, double at)
        {
            if (Of(id) is not { } peer || peer.frame is { } before && unchecked(frame.sequence - before.sequence) is 0 or >= 0x80000000) return;
            long now = (long)at, sampled = Local(frame.tick, now);
            if (sampled <= 0 || now <= 0) return;
            peer.frame = frame;
            if ((frame.parts & MotionPart.Scale) != 0) peer.scale = frame.visualScale;
            if (peer.motion != null && peer.motion.Receive(frame, sampled, now)) peer.receivedAt = now;
        }

        public void Radar(CityDot[] dots) { foreach (var dot in dots) if (Of(dot.id) is { } peer) peer.dot = dot; }

        /// <summary>Put somewhere else: what was known of its way is worth nothing any more.</summary>
        public void Respawn(int id, in CityPose pose)
        {
            if (Of(id) is not { } peer) return;
            peer.member.pose = pose;
            if (peer.motion != null) peer.motion = new RemoteMotion(peer.kart.Parameters.mass);
            (peer.receivedAt, peer.dot, peer.placed) = (null, null, false);
            peer.smoother.Reset();
        }

        public void Tick(double at)
        {
            long now = (long)at;
            foreach (var peer in peers.Values)
            {
                if (peer.motion != null)
                {
                    bool anchored = peer.motion.Anchored;
                    peer.motion.Update(now, false);
                    peer.smoother.Observe(peer.motion, now, anchored, false, peer.ground);
                }
                (peer.before, peer.turnBefore) = (peer.now, peer.turnNow);
                if (peer.Pose() is not { } pose) continue;
                (peer.now, peer.turnNow) = pose;
                if (!peer.placed) (peer.before, peer.turnBefore, peer.placed) = (peer.now, peer.turnNow, true);
            }
        }

        public void Draw(float at, float seconds, double now)
        {
            foreach (var peer in peers.Values)
            {
                (peer.shown, peer.turnShown) = (Vector3.Lerp(peer.before, peer.now, at), Quaternion.Slerp(peer.turnBefore, peer.turnNow, at));
                if (!peer.view) continue;
                bool seen = peer.placed && peer.Visible(now);
                if (peer.view.gameObject.activeSelf != seen) peer.view.gameObject.SetActive(seen);
                if (seen) peer.view.Show(Picture(peer, out float lean), lean, seconds);
            }
        }

        static KartState Picture(Peer peer, out float lean)
        {
            var turn = peer.turnShown;
            var picture = new KartState
            {
                position = peer.shown, right = turn * Vector3.right, up = turn * Vector3.up, forward = turn * Vector3.forward,
                visualScale = peer.scale, wheelCompression = Vector4.one * 0.5f, eventScaleSecondary = Vector3.one,
            };
            lean = 0;
            if (peer.frame is not { } frame) return picture;
            (picture.velocity, picture.speedKmh, picture.physicsState) = (peer.Velocity, frame.displaySpeedKmh, frame.physicsState);
            (picture.dualBoosterMode, picture.dualBoosterState, picture.motionMode) = (frame.dualMode, frame.dualBoosterState, frame.motionMode);
            (picture.landingSequence, picture.collisionSequence, picture.collisionStrength) = (frame.landingSequence, frame.collisionSequence, frame.collisionStrength);
            (picture.visualScaleMode, picture.tireTransient, picture.forwardSpeed) = (frame.visualScaleMode, frame.tireTransient, frame.forwardSpeed);
            (picture.exceedActive, picture.motorcycleType) = (frame.instantAcceleration ? 1 : 0, frame.motorcycle ? 1 : 0);
            picture.chargerActive = frame.chargerActive ? 1 : 0;
            if (peer.view.Effects is { } effects)
            {
                effects.DualTeam = frame.dualTeam;
                (effects.Draft, effects.DraftBurst) = (peer.slipstream.Gathering, peer.slipstream.Pushed);
            }
            lean = Math.Sign(frame.rawSteer);
            (peer.view.Around.Forward, peer.view.Around.Reverse) = (frame.frontLamp, frame.rearLamp);
            return picture;
        }

        public void Dispose()
        {
            closed = true;
            foreach (var peer in peers.Values) Drop(peer);
            peers.Clear();
        }
    }
}
