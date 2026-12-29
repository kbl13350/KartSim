using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>A point of the wire's frame (z up) or, in RemoteGround and the item race, of the web client's (y up).</summary>
    public struct Spot
    {
        public double x, y, z;
        public Spot(double x, double y, double z) => (this.x, this.y, this.z) = (x, y, z);
        public Spot(Vector3 v) : this(v.x, v.y, v.z) { }
        public static Spot operator +(Spot a, Spot b) => new(a.x + b.x, a.y + b.y, a.z + b.z);
        public static Spot operator -(Spot a, Spot b) => new(a.x - b.x, a.y - b.y, a.z - b.z);
        public static Spot operator *(Spot a, double f) => new(a.x * f, a.y * f, a.z * f);
        public static double Dot(Spot a, Spot b) => a.x * b.x + a.y * b.y + a.z * b.z;
        public static Spot Cross(Spot a, Spot b) => new(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
        public readonly double Length => Math.Sqrt(x * x + y * y + z * z);
        public readonly bool Finite => double.IsFinite(x) && double.IsFinite(y) && double.IsFinite(z);
        /// <summary>From the wire's frame to the web's.</summary>
        public readonly Spot Web => new(x, z, -y);
        /// <summary>From Unity's frame to the web's, and back.</summary>
        public static Spot Of(Vector3 v) => new(-v.x, v.y, v.z);
        public readonly Vector3 Unity => new(-(float)x, (float)y, (float)z);
    }

    /// <summary>A quaternion with the arithmetic of remote-pose-smoothing.ts.</summary>
    public struct Turn
    {
        public double w, x, y, z;
        public static readonly Turn None = new() { w = 1 };

        public static Turn operator *(Turn a, Turn b) => new()
        {
            w = a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z,
            x = a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
            y = a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x,
            z = a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w,
        };
        public readonly Turn Back => new() { w = w, x = -x, y = -y, z = -z };
        public readonly double Angle => 2 * Math.Acos(Math.Clamp(w, -1, 1));

        public readonly Turn Normal
        {
            get
            {
                double norm = Math.Sqrt(w * w + x * x + y * y + z * z);
                if (!(norm > 0) || !double.IsFinite(norm)) return None;
                if (w < 0) norm = -norm;
                return new Turn { w = w / norm, x = x / norm, y = y / norm, z = z / norm };
            }
        }

        /// <summary>About the same axis, by a part of the angle.</summary>
        public readonly Turn Part(double part)
        {
            double angle = Angle, sine = Math.Sin(angle / 2);
            if (angle < 1e-6 || sine < 1e-9) return None;
            double half = angle * part / 2, factor = Math.Sin(half) / sine;
            return new Turn { w = Math.Cos(half), x = x * factor, y = y * factor, z = z * factor };
        }
    }

    /// <summary>A kart's turn as three rows in the wire's frame (orientation-math.ts, its float32 steps).</summary>
    public struct Rows
    {
        public Vector3 a, b, c;

        public readonly Spot Right => new(a.x, c.x, -b.x);
        public readonly Spot Up => new(a.z, c.z, -b.z);
        public readonly Spot Forward => new(-a.y, -c.y, b.y);
        public readonly Quaternion Unity => Quaternion.LookRotation(Forward.Unity, Up.Unity);

        public static Rows Of(in Turn q)
        {
            float xx = (float)(q.x * q.x), yy = (float)(q.y * q.y), zz = (float)(q.z * q.z);
            float xy = (float)(q.x * q.y), xz = (float)(q.x * q.z), yz = (float)(q.y * q.z);
            float wx = (float)(q.w * q.x), wy = (float)(q.w * q.y), wz = (float)(q.w * q.z);
            return new Rows
            {
                a = new Vector3(1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)),
                b = new Vector3(2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)),
                c = new Vector3(2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)),
            };
        }

        public readonly Turn Turn
        {
            get
            {
                float trace = a.x + b.y + c.z;
                if (trace > 0)
                {
                    float root = (float)Math.Sqrt(trace + 1), over = 0.5f / root;
                    return new Turn { w = root * 0.5f, x = (c.y - b.z) * over, y = (a.z - c.x) * over, z = (b.x - a.y) * over };
                }
                if (a.x >= b.y && a.x >= c.z)
                {
                    float root = (float)Math.Sqrt(a.x - b.y - c.z + 1), over = 0.5f / root;
                    return new Turn { w = (c.y - b.z) * over, x = root * 0.5f, y = (b.x + a.y) * over, z = (c.x + a.z) * over };
                }
                if (b.y >= c.z)
                {
                    float root = (float)Math.Sqrt(b.y - c.z - a.x + 1), over = 0.5f / root;
                    return new Turn { w = (a.z - c.x) * over, y = root * 0.5f, z = (c.y + b.z) * over, x = (a.y + b.x) * over };
                }
                else
                {
                    float root = (float)Math.Sqrt(c.z - a.x - b.y + 1), over = 0.5f / root;
                    return new Turn { w = (b.x - a.y) * over, z = root * 0.5f, x = (a.z + c.x) * over, y = (b.z + c.y) * over };
                }
            }
        }

        /// <summary>Turned on for a while at this angular velocity.</summary>
        public readonly Rows After(Vector3 angular, float seconds)
        {
            var from = Turn;
            float w = (float)from.w, x = (float)from.x, y = (float)from.y, z = (float)from.z, half = seconds * 0.5f;
            float w2 = w + (0f - x * angular.x - y * angular.y - z * angular.z) * half;
            float x2 = x + (w * angular.x + y * angular.z - z * angular.y) * half;
            float y2 = y + (w * angular.y + z * angular.x - x * angular.z) * half;
            float z2 = z + (w * angular.z + x * angular.y - y * angular.x) * half;
            float length = (float)Math.Sqrt(w2 * w2 + x2 * x2 + y2 * y2 + z2 * z2);
            return Of(new Turn { w = w2 / length, x = x2 / length, y = y2 / length, z = z2 / length });
        }

        public readonly bool Finite => new Spot(a).Finite && new Spot(b).Finite && new Spot(c).Finite;
    }

    public struct RemotePose { public Spot position; public Rows rotation; }

    /// <summary>Where another racer's kart is between two motion frames: driven on by the last one's forces (remote-motion.ts).</summary>
    public sealed class RemoteMotion
    {
        // Far karts of an older client send only every 512 ms, and a lost packet must not let an old fall go on for ever.
        internal const int LongestGuess = 600;
        const int LongestIntegration = 200, StaleAfter = 5000;
        // A frame of the very step of a hit has that step's torque, up to hundreds of times what steering makes: held on, it spins the kart round.
        const float FastestSpinUp = 20;
        // The transmitted velocity already includes the impact. Don't keep applying that impulse,
        // and coast after a short prediction even with an ordinary driving force.
        const double FastestAcceleration = 150, MaxSpeedChange = 12;

        readonly float mass, inertia;
        Vector3 acceleration;
        int forceDuration;
        long? advancedTo;
        bool futureTick, active = true;
        long age;

        public MotionFrame? Frame { get; private set; }
        public long FrameTick { get; private set; }
        public Vector3 Position { get; private set; }
        public Vector3 Velocity { get; private set; }
        public Vector3 Angular { get; private set; }
        public Rows Rotation { get; private set; }
        /// <summary>How old the frame before was when the newest one came: as long could a wrong guess go on.</summary>
        public long ReplacedAge { get; private set; }

        public RemoteMotion(float mass)
        {
            if (!(mass > 0)) throw new ArgumentException("Invalid remote motion parameters");
            this.mass = mass;
            inertia = 12 / mass;
        }

        public bool Active => active;
        public bool HasPose => advancedTo != null;
        /// <summary>It starts again from its newest frame at the next Update.</summary>
        public bool Anchored => advancedTo == null && Frame != null;
        /// <summary>No news for longer than 5 seconds.</summary>
        public bool Silent => age == 0;
        /// <summary>It can be hit.</summary>
        public bool Collides => active && HasPose && Frame is { } frame && (frame.parts & MotionPart.Collision) != 0;

        /// <summary>Takes a frame of this time; false: older than what is there.</summary>
        public bool Receive(in MotionFrame frame, long sampled, long now)
        {
            var q = frame.rotation;
            float norm = q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z;
            if (!float.IsFinite(norm) || norm <= 0 || !new Spot(frame.position).Finite || !new Spot(frame.linearVelocity).Finite
                || !new Spot(frame.angularVelocity).Finite || !new Spot(frame.force).Finite || !new Spot(frame.torque).Finite) return false;
            futureTick = now - sampled < -2000;
            active = (frame.parts & MotionPart.Collision) != 0 && frame.collisionActive;
            long accepted = Math.Min(sampled, now);
            if (Frame != null && accepted <= FrameTick) return false;
            if (Frame != null && advancedTo != null) ReplacedAge = now - FrameTick;
            (Frame, FrameTick, age, advancedTo) = (frame, accepted, 0, null);
            acceleration = frame.force / mass;
            double strength = new Spot(acceleration).Length;
            forceDuration = strength > FastestAcceleration ? 0 : strength == 0 ? LongestGuess
                : (int)Math.Min(LongestGuess, Math.Floor(MaxSpeedChange * 1000 / strength));
            return true;
        }

        void Judge(long now, bool locked)
        {
            if (Frame == null)
            {
                age = 0;
                if (!locked) active = false;
                return;
            }
            long gone = now - FrameTick;
            if (age != 0) { if (gone is > StaleAfter or < 0) age = 0; }
            else if (gone <= 0) age = 1;
            else if (gone <= StaleAfter) age = gone;
            active = gone is >= 0 and <= StaleAfter && !futureTick && active || locked;
        }

        public void Update(long now, bool locked)
        {
            Judge(now, locked);
            if (Frame is not { } frame) return;
            now = Math.Max(now, advancedTo ?? FrameTick);
            bool anchored = advancedTo == null;
            if (anchored)
            {
                (Position, Velocity, Angular, advancedTo) = (frame.position, frame.linearVelocity, frame.angularVelocity, FrameTick);
                Restore(frame);
            }
            if (locked)
            {
                Position = frame.position;
                Restore(frame);
            }
            else
            {
                long elapsed = Math.Max(0, Math.Min(now, FrameTick + LongestGuess) - advancedTo.Value);
                long left = Math.Min(elapsed, LongestIntegration);
                // A late packet must not rewind a moving kart to the 200 ms integration limit.
                // Cover the excess at the reported velocity, without extending the force or spin.
                if (anchored && ReplacedAge > 0 && elapsed > left) Position += Velocity * ((elapsed - left) * 0.001f);
                long forceMs = Math.Max(0, forceDuration - (advancedTo.Value - FrameTick));
                var torque = Vector3.ClampMagnitude(frame.torque, FastestSpinUp / inertia);
                while (left > 0)
                {
                    long slice = Math.Min(left, 10);
                    left -= slice;
                    float seconds = slice * 0.001f;
                    if (forceMs > 0)
                    {
                        long applied = Math.Min(forceMs, slice);
                        Velocity += acceleration * (applied * 0.001f);
                        forceMs -= applied;
                    }
                    Angular += (torque - Vector3.Cross(Angular, Angular * inertia)) * inertia * seconds;
                    Position += Velocity * seconds;
                    Rotation = Rotation.After(Angular, seconds);
                    if (new Spot(Position).Finite && new Spot(Velocity).Finite && new Spot(Angular).Finite && Rotation.Finite) continue;
                    Clear();
                    return;
                }
            }
            advancedTo = now;
        }

        void Restore(in MotionFrame frame) =>
            Rotation = Rows.Of(new Turn { w = frame.rotation.w, x = frame.rotation.x, y = frame.rotation.y, z = frame.rotation.z });

        void Clear() { (Frame, FrameTick, advancedTo, active, futureTick, age, ReplacedAge) = (null, 0, null, true, false, 0, 0); }
    }

    /// <summary>
    /// Smooths what is drawn of another racer's kart: at every new frame the guess jumps, and the difference
    /// usually fades within 100 to 300 ms (remote-pose-smoothing.ts). Collisions read the guess itself.
    /// Compare the samples before prediction to distinguish warps from a wrong guess during a crash.
    /// </summary>
    public sealed class RemoteSmoother
    {
        const double Teleport = 8, TurnAround = Math.PI / 2, ShortestBlend = 100, LongestBlend = 300, BlendSpeed = 40, MaxBlendSpeed = 60, LongestDrive = 1000;
        const double CoastMs = 2400, CoastEnd = RemoteMotion.LongestGuess + CoastMs;

        Spot offset, lastVelocity;
        Turn twist = Turn.None;
        double remaining;
        long? lastTick, anchoredAt, lastSampleTick;
        RemotePose? last;
        MotionFrame? lastSample;

        public RemotePose? Shown { get; private set; }
        internal bool Snapped { get; private set; }

        /// <summary>`guessed`: age of the frame replaced by this one. Only racers supply a sample.</summary>
        public void Observe(RemoteMotion motion, long now, bool anchored, bool direct, Func<RemotePose, RemotePose> constrain,
            double guessed = 0, MotionFrame? sample = null)
        {
            Snapped = false;
            var raw = new RemotePose { position = new Spot(motion.Position), rotation = motion.Rotation };
            if (!motion.HasPose || direct)
            {
                Reset();
                if (motion.HasPose) Shown = constrain(raw);
                return;
            }
            var velocity = new Spot(motion.Velocity);
            long age = now - motion.FrameTick;
            if (sample.HasValue && age > RemoteMotion.LongestGuess && ResetTime(sample) == null)
            {
                // Only the picture coasts. Integrate horizontal speed times (1-u)^2
                // from the frozen position. At most 800 ms of extra travel, no fall or spin.
                double left = Math.Max(0, (CoastEnd - age) / CoastMs);
                velocity.z = 0;
                raw.position += velocity * (CoastMs / 3000 * (1 - left * left * left));
                velocity *= left * left;
            }
            double passed = lastTick is { } before ? Math.Max(0, now - before) : 0;
            // Even at a low frame rate, when every picture has a new packet, the previous blend must advance.
            double keep = remaining > 0 ? Math.Max(0, 1 - passed / remaining) : 1;
            if (anchored)
            {
                if (last is { } drawn)
                {
                    // Never take another step into the wall once the target and
                    // velocity both indicate a rebound. Discard the old blend too.
                    bool rebound = sample.HasValue && Spot.Dot(lastVelocity, lastVelocity) > 0 &&
                        Spot.Dot(lastVelocity, velocity) <= 0 && Spot.Dot(lastVelocity, raw.position - drawn.position) <= 0;
                    var away = drawn.position + (rebound ? velocity : lastVelocity) * (passed / 1000) - raw.position;
                    var turned = (drawn.rotation.Turn * raw.rotation.Turn.Back).Normal;
                    double moved = sample is { } current && lastSample is { } previous
                        ? (new Spot(current.position) - new Spot(previous.position)).Length : (away - offset).Length;
                    // The car can still travel after the picture stops. Use the
                    // actual sample interval, independent of rendering or delivery.
                    double travelMs = sample.HasValue && lastSample.HasValue && lastSampleTick is { } tick
                        ? Math.Max(0, motion.FrameTick - tick) : Math.Min(guessed, LongestDrive);
                    double reach = Teleport + travelMs / 1000 * Math.Max(
                        lastSample is { } old ? new Spot(old.linearVelocity).Length : lastVelocity.Length,
                        new Spot(sample?.linearVelocity ?? motion.Velocity).Length);
                    // A reset stays marked for two seconds, including when driving has already resumed.
                    bool reset = ResetTime(sample) is { } start && (ResetTime(lastSample) != start || moved > Teleport);
                    // Never carry the old speed through a local pause.
                    if (passed > LongestBlend || reset || moved > reach || !away.Finite)
                    {
                        Settle();
                        Snapped = true;
                    }
                    else
                    {
                        offset = rebound ? away : away - offset * (1 - keep);
                        // A spin can change the heading at once without snapping the position.
                        twist = turned.Angle > TurnAround ? Turn.None : (twist.Part(1 - keep).Back * turned).Normal;
                        double distance = offset.Length;
                        remaining = Math.Max(distance / MaxBlendSpeed * 1000, Math.Clamp(
                            Math.Max(now - (anchoredAt ?? now), distance / BlendSpeed * 1000), ShortestBlend, LongestBlend));
                    }
                }
                anchoredAt = now;
                lastSampleTick = motion.FrameTick;
                lastSample = sample;
            }
            else if (remaining > 0 && passed > 0)
            {
                remaining = Math.Max(0, remaining - passed);
                if (remaining == 0 || keep == 0) Settle();
                else (offset, twist) = (offset * keep, twist.Part(keep));
            }
            lastTick = now;
            var shown = constrain(remaining > 0
                ? new RemotePose { position = raw.position + offset, rotation = Rows.Of((twist * raw.rotation.Turn).Normal) } : raw);
            // What the road corrected must not come back as an offset under the ground.
            if (remaining > 0) (offset, twist) = (shown.position - raw.position, (shown.rotation.Turn * raw.rotation.Turn.Back).Normal);
            (Shown, last, lastVelocity) = (shown, shown, velocity);
        }

        static uint? ResetTime(in MotionFrame? sample) =>
            sample is { } frame && (frame.parts & MotionPart.Reset) != 0 ? frame.resetStartedAt : null;

        void Settle() => (offset, twist, remaining) = (default, Turn.None, 0);

        public void Reset()
        {
            Settle();
            Snapped = false;
            lastSample = null;
            lastSampleTick = null;
            (lastTick, anchoredAt, last, Shown) = (null, null, null, null);
        }
    }

    /// <summary>The first road that a movement meets, walls left out, in the web client's frame.</summary>
    public delegate bool RoadRay(Spot from, Spot movement, out Spot point, out Spot normal);

    /// <summary>Keeps what is drawn of another racer's kart above its own road and along it (remote-pose-grounding.ts).</summary>
    public static class RemoteGround
    {
        const double Steepest = 0.65f, Above = 0.35, Below = 0.65, NearRoad = 0.12, Epsilon = 0.002;

        struct Road
        {
            public Spot point, normal;
            public readonly double Height(double x, double z) => point.y - (normal.x * (x - point.x) + normal.z * (z - point.z)) / normal.y;
        }

        static Spot? Unit(Spot v)
        {
            double length = v.Length;
            return length > 1e-6 && double.IsFinite(length) ? new Spot(v.x / length, v.y / length, v.z / length) : null;
        }

        /// <summary>The road between two heights; the undersides of bridges are passed through.</summary>
        static Road? Floor(RoadRay ray, double x, double z, double top, double bottom, double? facingDownAt)
        {
            Road? downward = null;
            for (int count = 0; count < 8 && top >= bottom; count++)
            {
                if (!ray(new Spot(x, top, z), new Spot(0, bottom - top, 0), out var point, out var across)
                    || !double.IsFinite(point.y) || point.y > top + Epsilon || point.y < bottom - Epsilon) return downward;
                if (Unit(across) is { } normal)
                {
                    if (normal.y >= Steepest)
                        return downward is { } below && facingDownAt is { } at && Math.Abs(below.point.y - at) + 0.05 < Math.Abs(point.y - at)
                            ? below : new Road { point = point, normal = normal };
                    if (downward == null && normal.y <= -Steepest && facingDownAt is { } wanted && Math.Abs(point.y - wanted) <= 0.3)
                        downward = new Road { point = point, normal = normal * -1 };
                }
                top = point.y - 0.01;
            }
            return downward;
        }

        /// <summary>The road a movement runs into, which finds the foot of a ramp.</summary>
        static Road? Sweep(RoadRay ray, Spot from, Spot to)
        {
            var movement = to - from;
            if (movement.Length < 1e-6 || !ray(new Spot(from.x, from.y + Above, from.z), movement, out var point, out var across)) return null;
            return Unit(across) is { } normal && normal.y >= Steepest && Spot.Dot(normal, movement) < -1e-6 ? new Road { point = point, normal = normal } : null;
        }

        /// <summary>Along the road, with the heading kept.</summary>
        static Rows? Along(in Rows rotation, Spot normal)
        {
            var forward = rotation.Forward;
            if (Unit(new Spot(forward.x, -(normal.x * forward.x + normal.z * forward.z) / normal.y, forward.z)) is not { } ahead
                || Unit(Spot.Cross(normal, ahead)) is not { } right) return null;
            return new Rows
            {
                a = new Vector3((float)right.x, -(float)ahead.x, (float)normal.x),
                b = new Vector3(-(float)right.z, (float)ahead.z, -(float)normal.z),
                c = new Vector3((float)right.y, -(float)ahead.y, (float)normal.y),
            };
        }

        public static RemotePose Constrain(RoadRay ray, in RemotePose drawn, in MotionFrame anchor, double halfWidth, double halfLength)
        {
            Spot position = drawn.position.Web, source = new Spot(anchor.position).Web;
            if (!position.Finite || !source.Finite) return drawn;
            var support = Sweep(ray, source, position) ?? Floor(ray, source.x, source.z, source.y + Above, source.y - Below, source.y);
            double distance = Math.Sqrt((position.x - source.x) * (position.x - source.x) + (position.z - source.z) * (position.z - source.z));
            // A steep road is followed in short steps: its plane drawn on over a crest could lead onto a bridge above.
            if (support is { } start && Math.Sqrt(start.normal.x * start.normal.x + start.normal.z * start.normal.z) > 0.1 && distance > 2)
            {
                int steps = Math.Min(12, (int)Math.Ceiling(distance / 2));
                for (int step = 1; step < steps && support is { } road; step++)
                {
                    double t = (double)step / steps, x = source.x + (position.x - source.x) * t, z = source.z + (position.z - source.z) * t;
                    double at = road.Height(x, z);
                    if (Sweep(ray, road.point, new Spot(x, at, z)) is { } ramp) at = ramp.Height(x, z);
                    support = Floor(ray, x, z, at + Above, Math.Min(position.y - Epsilon, at - Below), at);
                }
            }
            double reference = support?.Height(position.x, position.z) ?? source.y;
            if (Floor(ray, position.x, position.z, reference + Above, Math.Min(position.y - Epsilon, reference - Below),
                support != null ? reference : null) is not { } ground) return drawn;
            bool near = position.y <= ground.point.y + NearRoad;
            // Off a jump the kart keeps its pitch; speed along a slope is no jump.
            bool jumps = Spot.Dot(new Spot(anchor.linearVelocity).Web, ground.normal) > 1;
            var rotation = near && !jumps && drawn.rotation.c.z > 0.2f ? Along(drawn.rotation, ground.normal) ?? drawn.rotation : drawn.rotation;
            double height = position.y + Math.Max(0, ground.point.y - position.y);
            if (near && halfWidth is > 0 and <= 30 && halfLength is > 0 and <= 30)
            {
                Spot right = rotation.Right, forward = rotation.Forward;
                for (int side = -1; side <= 1; side += 2)
                    for (int end = -1; end <= 1; end += 2)
                    {
                        var offset = right * (halfWidth * side) + forward * (halfLength * end);
                        double x = position.x + offset.x, z = position.z + offset.z;
                        var ramp = Sweep(ray, new Spot(position.x, height, position.z), new Spot(x, height + offset.y, z));
                        double expected = (ramp ?? ground).Height(x, z);
                        if (Floor(ray, x, z, expected + Above, expected - Below, expected) is { } corner) height = Math.Max(height, corner.point.y - offset.y);
                    }
            }
            return new RemotePose { position = new Spot(drawn.position.x, drawn.position.y, height), rotation = rotation };
        }
    }
}
