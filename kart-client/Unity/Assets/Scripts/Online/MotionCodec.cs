using System;
using System.Buffers.Binary;
using UnityEngine;

namespace KartClient
{
    /// <summary>Between the wire's frame (z up, right-handed) and Unity's.</summary>
    public static class Wire
    {
        public static Vector3 Point(Vector3 wire) => new(-wire.x, wire.z, -wire.y);
        public static Quaternion Turn(Quaternion wire) => new(wire.x, -wire.z, wire.y, wire.w);
        /// <summary>For what turns: angular velocity, torque.</summary>
        public static Vector3 Spin(Vector3 wire) => new(wire.x, -wire.z, wire.y);
        public static Vector3 FromPoint(Vector3 unity) => new(-unity.x, -unity.z, unity.y);
        public static Quaternion FromTurn(Quaternion unity) => new(unity.x, unity.z, -unity.y, unity.w);
        public static Vector3 FromSpin(Vector3 unity) => new(unity.x, unity.z, -unity.y);
    }

    /// <summary>The older frame, kind 1. The web client can read it but no client sends it; the names are payload.ts's.</summary>
    public struct DrivingMotion
    {
        public uint tick, word80, word84, word94, word9C;
        public int flags0, flags1, flags2, word7C, byte7E, byte90, byte98, byteA0;
        public Vector3 position, linearVelocity, angularVelocity, vector5C, vector68;
        public Quaternion rotation, secondaryRotation;
        public float scalar74, scalar78, scalar88, scalar8C;
    }

    /// <summary>
    /// Motion frames as bytes (motion.ts and payload.ts of the web client): 8 bytes that name the sender's slot and the race, then the
    /// parts, more with each kind. Reading and writing walk through the same fields.
    /// </summary>
    public static class MotionCodec
    {
        const int Header = 8, MostSlot = 49;
        const uint NoFinish = 0xffffffff;
        static readonly int[] Lengths = { 0, 0, 80, 108, 124, 128, 137, 149, 151, 161, 163 };

        struct Cursor
        {
            public byte[] data;
            public int at;
            public bool reading, bad;

            public void Byte(ref int value, int most = 255)
            {
                if (reading) value = data[at]; else data[at] = (byte)value;
                bad |= value < 0 || value > most;
                at++;
            }

            public void Word(ref int value)
            {
                if (reading) value = BinaryPrimitives.ReadUInt16LittleEndian(data.AsSpan(at)); else BinaryPrimitives.WriteUInt16LittleEndian(data.AsSpan(at), (ushort)value);
                bad |= value is < 0 or > 65535;
                at += 2;
            }

            public void Whole(ref uint value)
            {
                if (reading) value = BinaryPrimitives.ReadUInt32LittleEndian(data.AsSpan(at)); else BinaryPrimitives.WriteUInt32LittleEndian(data.AsSpan(at), value);
                at += 4;
            }

            public void Whole(ref int value)
            {
                uint bits = unchecked((uint)value);
                Whole(ref bits);
                value = unchecked((int)bits);
            }

            public void Real(ref float value)
            {
                int bits = BitConverter.SingleToInt32Bits(value);
                Whole(ref bits);
                value = BitConverter.Int32BitsToSingle(bits);
                bad |= !float.IsFinite(value);
            }

            public void Real(ref double value)
            {
                if (reading) value = BitConverter.Int64BitsToDouble(BinaryPrimitives.ReadInt64LittleEndian(data.AsSpan(at)));
                else BinaryPrimitives.WriteInt64LittleEndian(data.AsSpan(at), BitConverter.DoubleToInt64Bits(value));
                bad |= !double.IsFinite(value);
                at += 8;
            }

            public void Vector(ref Vector3 value) { Real(ref value.x); Real(ref value.y); Real(ref value.z); }
            public void Turn(ref Quaternion value) { Real(ref value.w); Real(ref value.x); Real(ref value.y); Real(ref value.z); }
        }

        static bool Bit(int flags, int bit) => (flags & bit) != 0;

        /// <summary>The frame's bytes, or null when a number is none or a part lacks the one it builds on.</summary>
        public static byte[] Encode(in MotionFrame frame, byte raceTag)
        {
            bool Has(MotionPart part, MotionPart parts) => (parts & part) != 0;
            var parts = frame.parts;
            bool progress = Has(MotionPart.Progress, parts), collision = Has(MotionPart.Collision, parts), animation = Has(MotionPart.Animation, parts);
            bool routing = Has(MotionPart.Routing, parts), scale = Has(MotionPart.Scale, parts), reset = Has(MotionPart.Reset, parts);
            if (progress && !Has(MotionPart.Presentation, parts) || (reset || collision) && !progress || animation && !collision || (routing || scale) && !animation) return null;
            int kind = scale ? routing ? 10 : 9 : routing ? 8 : animation ? 7 : collision ? 6 : reset ? 5 : progress ? 4 : Has(MotionPart.Presentation, parts) ? 3 : 2;
            var at = Start(kind, Lengths[kind], frame.recipientMask, frame.slot, raceTag, frame.sequence);
            var written = frame;
            Walk(ref at, ref written, kind);
            return at.bad ? null : at.data;
        }

        static Cursor Start(int kind, int length, int mask, int slot, byte raceTag, uint sequence)
        {
            var at = new Cursor { data = new byte[Header + length] };
            int tag = raceTag;
            at.Byte(ref kind);
            at.Byte(ref mask);
            at.Byte(ref slot, MostSlot);
            at.Byte(ref tag);
            at.Whole(ref sequence);
            return at;
        }

        /// <summary>False for a frame of another race and for one that breaks the format.</summary>
        public static bool Decode(byte[] data, byte raceTag, out MotionFrame frame)
        {
            frame = default;
            if (data.Length < Header || data[0] is 0 or > 10 || data[2] > MostSlot || data[3] != raceTag) return false;
            int kind = data[0];
            if (kind == 1)
            {
                if (!Decode(data, out DrivingMotion driving)) return false;
                frame = new MotionFrame
                {
                    tick = driving.tick, position = driving.position, rotation = driving.rotation, linearVelocity = driving.linearVelocity,
                    angularVelocity = driving.angularVelocity, force = driving.vector5C, torque = driving.vector68, collisionActive = Bit(driving.flags0, 1),
                };
            }
            else
            {
                if (data.Length != Header + Lengths[kind]) return false;
                var at = new Cursor { data = data, at = Header, reading = true };
                Walk(ref at, ref frame, kind);
                if (at.bad) return false;
            }
            (frame.recipientMask, frame.slot, frame.sequence) = (data[1], data[2], BinaryPrimitives.ReadUInt32LittleEndian(data.AsSpan(4)));
            return true;
        }

        static void Walk(ref Cursor at, ref MotionFrame frame, int kind)
        {
            at.Whole(ref frame.tick);
            at.Vector(ref frame.position);
            at.Turn(ref frame.rotation);
            at.Vector(ref frame.linearVelocity);
            at.Vector(ref frame.angularVelocity);
            at.Vector(ref frame.force);
            at.Vector(ref frame.torque);
            bool reset = (frame.parts & MotionPart.Reset) != 0;
            if (at.reading) frame.parts = MotionPart.None;
            if (kind < 3) return;

            if (at.reading) frame.parts |= MotionPart.Presentation;
            at.Real(ref frame.forwardSpeed);
            at.Real(ref frame.rawSteer);
            at.Real(ref frame.tireTransient);
            at.Real(ref frame.collisionStrength);
            at.Byte(ref frame.boosterState);
            at.Byte(ref frame.visualScaleMode, 3);
            int flags = (frame.frontLamp ? 1 : 0) | (frame.rearLamp ? 2 : 0) | (frame.motorcycle ? 4 : 0) | (frame.instantAcceleration ? 8 : 0), none = 0;
            at.Byte(ref flags, 15);
            at.Byte(ref none, 0);
            (frame.frontLamp, frame.rearLamp, frame.motorcycle, frame.instantAcceleration) = (Bit(flags, 1), Bit(flags, 2), Bit(flags, 4), Bit(flags, 8));
            at.Whole(ref frame.landingSequence);
            at.Whole(ref frame.collisionSequence);
            if (kind < 4) return;

            if (at.reading) frame.parts |= MotionPart.Progress;
            at.Real(ref frame.distance);
            at.Whole(ref frame.lap);
            at.bad |= frame.lap is < 0 or > 65535;
            uint finish = frame.finishElapsedMs ?? NoFinish;
            at.Whole(ref finish);
            frame.finishElapsedMs = finish == NoFinish ? null : finish;
            if (kind < 5) return;

            uint started = reset ? frame.resetStartedAt : 0;
            at.Whole(ref started);
            if (kind == 5) reset = true;
            else
            {
                at.Real(ref frame.collisionScaleX);
                at.Real(ref frame.collisionScaleY);
                at.bad |= !(frame.collisionScaleX > 0 && frame.collisionScaleY > 0);
                flags = (frame.collisionActive ? 1 : 0) | (reset ? 2 : 0);
                at.Byte(ref flags, 3);
                (frame.collisionActive, reset) = (Bit(flags, 1), Bit(flags, 2));
                if (at.reading) frame.parts |= MotionPart.Collision;
            }
            if (reset && at.reading) (frame.parts, frame.resetStartedAt) = (frame.parts | MotionPart.Reset, started);
            at.bad |= reset ? unchecked(frame.tick - started) > 2000 : started != 0;
            if (kind < 7) return;

            if (at.reading) frame.parts |= MotionPart.Animation;
            at.Byte(ref frame.physicsState);
            at.Byte(ref frame.dualMode, 3);
            at.bad |= frame.dualMode == 2;
            at.Byte(ref frame.dualBoosterState);
            flags = (frame.dualTeam ? 1 : 0) | (frame.chargerActive ? 2 : 0);
            at.Byte(ref flags, 3);
            (frame.dualTeam, frame.chargerActive) = (Bit(flags, 1), Bit(flags, 2));
            at.Real(ref frame.displaySpeedKmh);
            at.Real(ref frame.dualReadyRemainingMs);
            at.bad |= frame.displaySpeedKmh < 0 || frame.dualReadyRemainingMs < 0;

            if (kind is 8 or 10)
            {
                if (at.reading) frame.parts |= MotionPart.Routing;
                at.Byte(ref frame.motionMode, 6);
                at.bad |= frame.motionMode == 4;
                at.Byte(ref frame.observedSlot, MostSlot);
            }
            if (kind < 9) return;
            if (at.reading) frame.parts |= MotionPart.Scale;
            at.Vector(ref frame.visualScale);
        }

        // ---- kind 1

        static int DrivingLength(int flags0, int flags1) => 113 + (Bit(flags1, 7) ? 16 : 0) + (Bit(flags0, 4) ? 4 : 0) + (Bit(flags0, 8) ? 4 : 0);

        public static byte[] Encode(in DrivingMotion motion, int slot, byte raceTag, uint sequence, int recipientMask)
        {
            var at = Start(1, DrivingLength(motion.flags0, motion.flags1), recipientMask, slot, raceTag, sequence);
            var written = motion;
            Walk(ref at, ref written);
            return at.bad ? null : at.data;
        }

        public static bool Decode(byte[] data, out DrivingMotion motion)
        {
            motion = default;
            if (data.Length < Header + 113 || data[0] != 1 || data[2] > MostSlot || data.Length != Header + DrivingLength(data[12], data[13])) return false;
            var at = new Cursor { data = data, at = Header, reading = true };
            Walk(ref at, ref motion);
            return !at.bad;
        }

        static void Walk(ref Cursor at, ref DrivingMotion motion)
        {
            at.Whole(ref motion.tick);
            at.Byte(ref motion.flags0);
            at.Byte(ref motion.flags1);
            at.Byte(ref motion.flags2);
            at.Vector(ref motion.position);
            at.Turn(ref motion.rotation);
            if (Bit(motion.flags1, 7)) at.Turn(ref motion.secondaryRotation);
            at.Vector(ref motion.linearVelocity);
            at.Vector(ref motion.angularVelocity);
            at.Vector(ref motion.vector5C);
            at.Vector(ref motion.vector68);
            if (Bit(motion.flags0, 4)) at.Real(ref motion.scalar74);
            if (Bit(motion.flags0, 8)) at.Real(ref motion.scalar78);
            at.Word(ref motion.word7C);
            at.Byte(ref motion.byte7E);
            at.Whole(ref motion.word80);
            at.Whole(ref motion.word84);
            at.Real(ref motion.scalar88);
            at.Real(ref motion.scalar8C);
            at.Byte(ref motion.byte90);
            at.Whole(ref motion.word94);
            at.Byte(ref motion.byte98);
            at.Whole(ref motion.word9C);
            at.Byte(ref motion.byteA0);
        }
    }
}
