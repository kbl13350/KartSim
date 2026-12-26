// The C# side of motion_codec.mjs, built against Unity's own assemblies but run without Unity.
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.Json;
using KartClient;
using UnityEngine;

static class MotionCodecCheck
{
    static readonly System.Random random = new(20261224);

    static void Main(string[] arguments)
    {
        string folder = arguments[0];
        Read(Path.Combine(folder, "web.bin"), Path.Combine(folder, "web-again.bin"), Path.Combine(folder, "web-fields.jsonl"));
        Read(Path.Combine(folder, "broken.bin"), null, Path.Combine(folder, "broken-fields.jsonl"));
        Write(Path.Combine(folder, "unity.bin"), Path.Combine(folder, "unity-fields.jsonl"), int.Parse(arguments[1]));
        Turn(folder);
    }

    static object Fields(object of) => of.GetType().GetFields(BindingFlags.Public | BindingFlags.Instance).ToDictionary(field => field.Name, field => field.GetValue(of) switch
    {
        Vector3 v => new object[] { v.x, v.y, v.z },
        Quaternion q => new object[] { q.w, q.x, q.y, q.z },
        MotionPart parts => (int)parts,
        var value => value,
    });

    static void Read(string from, string again, string fields)
    {
        using var input = new BinaryReader(File.OpenRead(from));
        using var output = again == null ? null : new BinaryWriter(File.Create(again));
        using var lines = new StreamWriter(fields);
        while (input.BaseStream.Position < input.BaseStream.Length)
        {
            var data = input.ReadBytes(input.ReadInt32());
            byte tag = data.Length > 3 ? data[3] : (byte)0;
            object found = null;
            byte[] back = null;
            if (data.Length > 8 && data[0] == 1)
            {
                if (MotionCodec.Decode(data, out DrivingMotion driving))
                    (found, back) = (driving, MotionCodec.Encode(driving, data[2], tag, BitConverter.ToUInt32(data, 4), data[1]));
                if (MotionCodec.Decode(data, tag, out MotionFrame _) != (found != null)) throw new Exception("kind 1 is judged in two ways");
            }
            else if (MotionCodec.Decode(data, tag, out MotionFrame frame)) (found, back) = (frame, MotionCodec.Encode(frame, tag));
            if (MotionCodec.Decode(data, (byte)(tag + 1), out _)) throw new Exception("a frame of another race was taken");
            lines.WriteLine(found == null ? "null" : JsonSerializer.Serialize(Fields(found)));
            if (output == null) continue;
            output.Write(back?.Length ?? 0);
            if (back != null) output.Write(back);
        }
    }

    static float Real() => random.Next(8) switch { 0 => 0, 1 => -0f, 2 => float.Epsilon, 3 => float.MaxValue, _ => (float)((random.NextDouble() - 0.5) * Math.Pow(10, random.Next(-3, 7))) };
    static Vector3 Point() => new(Real(), Real(), Real());
    static uint Whole() => (uint)random.NextInt64(1L << 32);

    static void Write(string to, string fields, int count)
    {
        using var output = new BinaryWriter(File.Create(to));
        using var lines = new StreamWriter(fields);
        const MotionPart P = MotionPart.Presentation, G = P | MotionPart.Progress, C = G | MotionPart.Collision, A = C | MotionPart.Animation;
        var kinds = new[] { MotionPart.None, P, G, G | MotionPart.Reset, C, A, A | MotionPart.Routing, A | MotionPart.Scale, A | MotionPart.Routing | MotionPart.Scale };
        for (int i = 0; i < count; i++)
        {
            var parts = kinds[i % kinds.Length];
            if ((parts & MotionPart.Collision) != 0 && random.Next(2) == 0) parts |= MotionPart.Reset;
            uint tick = Whole();
            var frame = new MotionFrame
            {
                slot = random.Next(50), recipientMask = random.Next(256), sequence = Whole(), tick = tick, parts = parts,
                position = Point(), linearVelocity = Point(), angularVelocity = Point(), force = Point(), torque = Point(), rotation = new Quaternion(Real(), Real(), Real(), Real()),
                forwardSpeed = Real(), rawSteer = Real(), tireTransient = Real(), collisionStrength = Real(), boosterState = random.Next(256), visualScaleMode = random.Next(4),
                landingSequence = unchecked((int)Whole()), collisionSequence = unchecked((int)Whole()), frontLamp = random.Next(2) == 0, rearLamp = random.Next(2) == 0,
                motorcycle = random.Next(2) == 0, instantAcceleration = random.Next(2) == 0, distance = random.NextDouble() * 1e6 - 100, lap = random.Next(65536),
                finishElapsedMs = random.Next(2) == 0 ? null : (uint)random.NextInt64(0xffffffff), resetStartedAt = unchecked(tick - (uint)random.Next(2001)),
                collisionActive = random.Next(2) == 0, collisionScaleX = Math.Abs(Real()) + 1e-6f, collisionScaleY = Math.Abs(Real()) + 1e-6f,
                physicsState = random.Next(256), dualMode = new[] { 0, 1, 3 }[random.Next(3)], dualBoosterState = random.Next(256), dualTeam = random.Next(2) == 0, chargerActive = random.Next(2) == 0,
                displaySpeedKmh = Math.Abs(Real()), dualReadyRemainingMs = Math.Abs(Real()), motionMode = new[] { 0, 1, 2, 3, 5, 6 }[random.Next(6)], observedSlot = random.Next(50), visualScale = Point(),
            };
            var data = MotionCodec.Encode(frame, (byte)random.Next(256)) ?? throw new Exception("not written: " + JsonSerializer.Serialize(Fields(frame)));
            output.Write(data.Length);
            output.Write(data);
            lines.WriteLine(JsonSerializer.Serialize(Fields(frame)));
        }
        // What must not go out.
        var good = new MotionFrame { parts = kinds[8], collisionScaleX = 1, collisionScaleY = 1 };
        MotionFrame With(Func<MotionFrame, MotionFrame> change) => change(good);
        foreach (var bad in new[]
        {
            With(f => { f.position.y = float.NaN; return f; }), With(f => { f.distance = double.PositiveInfinity; return f; }), With(f => { f.collisionScaleX = 0; return f; }),
            With(f => { f.dualMode = 2; return f; }), With(f => { f.motionMode = 4; return f; }), With(f => { f.lap = 65536; return f; }), With(f => { f.lap = -1; return f; }),
            With(f => { f.displaySpeedKmh = -1; return f; }), With(f => { f.boosterState = 256; return f; }), With(f => { f.parts |= MotionPart.Reset; f.tick = 5000; f.resetStartedAt = 1; return f; }),
            With(f => { f.parts = MotionPart.Progress; return f; }), With(f => { f.parts = A & ~MotionPart.Collision; return f; }), With(f => { f.parts = C | MotionPart.Routing; return f; }),
        })
            if (MotionCodec.Encode(bad, 0) != null) throw new Exception("written though wrong: " + JsonSerializer.Serialize(Fields(bad)));
        if (MotionCodec.Encode(good, 0) == null) throw new Exception("the plain frame was not written");
    }

    /// <summary>turns.json: turns on the wire, each with the web's forward and up for it (three.js frame).</summary>
    static void Turn(string folder)
    {
        double worst = 0;
        using var file = JsonDocument.Parse(File.ReadAllText(Path.Combine(folder, "turns.json")));
        foreach (var one in file.RootElement.EnumerateArray())
        {
            float[] All(string name) => one.GetProperty(name).EnumerateArray().Select(value => value.GetSingle()).ToArray();
            float[] q = All("turn"), forward = All("forward"), up = All("up"), at = All("point"), web = All("web");
            var wire = new Quaternion(q[1], q[2], q[3], q[0]);
            var turn = Wire.Turn(wire);
            void Same(Vector3 found, Vector3 wanted) => worst = Math.Max(worst, Math.Max(Math.Abs(found.x - wanted.x), Math.Max(Math.Abs(found.y - wanted.y), Math.Abs(found.z - wanted.z))));
            Same(turn * Vector3.forward, new Vector3(-forward[0], forward[1], forward[2]));  // KartState.Mirror
            Same(turn * Vector3.up, new Vector3(-up[0], up[1], up[2]));
            var point = new Vector3(at[0], at[1], at[2]);
            if (Wire.Point(point) != new Vector3(-web[0], web[1], web[2])) throw new Exception("a point lands elsewhere");
            if (!Wire.FromPoint(Wire.Point(point)).Equals(point) || !Wire.FromSpin(Wire.Spin(point)).Equals(point) || !Wire.FromTurn(turn).Equals(wire)) throw new Exception("not the same after both ways");
            // A spin must carry a point the same way in both frames.
            var arm = new Vector3(0.3f, -0.7f, 0.5f);
            var spin = point / Mathf.Max(1, Mathf.Sqrt(point.x * point.x + point.y * point.y + point.z * point.z));
            Same(Wire.Point(Cross(spin, arm)), Cross(Wire.Spin(spin), Wire.Point(arm)));
        }
        Console.WriteLine($"turns and points: largest difference {worst:R}");
        if (worst > 1e-5) throw new Exception("turned wrongly");
    }

    static Vector3 Cross(Vector3 a, Vector3 b) => new(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
}
