// The little of Unity that the item race uses, so that it runs without the engine. Formulas as in Unity's C# reference source.
using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;

namespace UnityEngine
{
    public struct Vector2 { public float x, y; public Vector2(float x, float y) { this.x = x; this.y = y; } public float magnitude => (float)Math.Sqrt(x * x + y * y); }

    public struct Vector3
    {
        public float x, y, z;
        public Vector3(float x, float y, float z) { this.x = x; this.y = y; this.z = z; }
        public static Vector3 forward => new(0, 0, 1);
        public static Vector3 up => new(0, 1, 0);
        public static Vector3 ClampMagnitude(Vector3 v, float most) => v.sqrMagnitude > most * most ? v.normalized * most : v;
        public static Vector3 left => new(-1, 0, 0);
        public float sqrMagnitude => x * x + y * y + z * z;
        public float magnitude => (float)Math.Sqrt(sqrMagnitude);
        public Vector3 normalized => magnitude > 1e-5f ? this / magnitude : default;
        public static Vector3 operator +(Vector3 a, Vector3 b) => new(a.x + b.x, a.y + b.y, a.z + b.z);
        public static Vector3 operator -(Vector3 a) => new(-a.x, -a.y, -a.z);
        public static Vector3 operator -(Vector3 a, Vector3 b) => new(a.x - b.x, a.y - b.y, a.z - b.z);
        public static Vector3 operator *(Vector3 a, float by) => new(a.x * by, a.y * by, a.z * by);
        public static Vector3 operator /(Vector3 a, float by) => new(a.x / by, a.y / by, a.z / by);
        public static float Dot(Vector3 a, Vector3 b) => a.x * b.x + a.y * b.y + a.z * b.z;
        public static Vector3 Cross(Vector3 a, Vector3 b) => new(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x);
        public static float Distance(Vector3 a, Vector3 b) => (a - b).magnitude;
        public static Vector3 LerpUnclamped(Vector3 a, Vector3 b, float t) => a + (b - a) * t;
        public static Vector3 ProjectOnPlane(Vector3 a, Vector3 normal) => Dot(normal, normal) < 1.17549435e-38f ? a : a - normal * (Dot(a, normal) / Dot(normal, normal));
    }

    public struct Quaternion
    {
        public float x, y, z, w;
        public Quaternion(float x, float y, float z, float w) { this.x = x; this.y = y; this.z = z; this.w = w; }
        public static Quaternion identity => new(0, 0, 0, 1);
        public static Vector3 operator *(Quaternion q, Vector3 v)
        {
            var axis = new Vector3(q.x, q.y, q.z);
            var t = Vector3.Cross(axis, v) * 2;
            return v + t * q.w + Vector3.Cross(axis, t);
        }
        public static Quaternion LookRotation(Vector3 forward, Vector3 up)
        {
            Vector3 f = forward.normalized, r = Vector3.Cross(up, f).normalized, u = Vector3.Cross(f, r);
            float trace = r.x + u.y + f.z, s;
            if (trace > 0) { s = (float)Math.Sqrt(trace + 1) * 2; return new((u.z - f.y) / s, (f.x - r.z) / s, (r.y - u.x) / s, s / 4); }
            if (r.x > u.y && r.x > f.z) { s = (float)Math.Sqrt(1 + r.x - u.y - f.z) * 2; return new(s / 4, (r.y + u.x) / s, (f.x + r.z) / s, (u.z - f.y) / s); }
            if (u.y > f.z) { s = (float)Math.Sqrt(1 + u.y - r.x - f.z) * 2; return new((r.y + u.x) / s, s / 4, (u.z + f.y) / s, (f.x - r.z) / s); }
            s = (float)Math.Sqrt(1 + f.z - r.x - u.y) * 2;
            return new((f.x + r.z) / s, (u.z + f.y) / s, s / 4, (r.y - u.x) / s);
        }
    }

    public static class Mathf
    {
        public const float Deg2Rad = (float)Math.PI / 180;
        public static float Abs(float a) => Math.Abs(a);
        public static float Cos(float a) => (float)Math.Cos(a);
        public static float Clamp01(float a) => a < 0 ? 0 : a > 1 ? 1 : a;
    }

    public struct Vector4 { public float x, y, z, w; }
    public sealed class Transform { public Vector3 forward, right, up; }

    /// <summary>Made from the web's camera matrices (three.js, column by column).</summary>
    public sealed class Camera
    {
        public readonly Transform transform = new();
        readonly double[] view, projection;
        public Camera(double[] view, double[] projection)
        {
            (this.view, this.projection) = (view, projection);
            transform.forward = new((float)view[2], -(float)view[6], -(float)view[10]);
        }
        /// <summary>Everything is seen at one point.</summary>
        public Camera(float x, float y) => (all, transform.forward) = (new Vector3(x, y, 1), Vector3.forward);
        readonly Vector3? all;
        public Vector3 WorldToViewportPoint(Vector3 at)
        {
            if (all is { } point) return point;
            double[] Turn(double[] m, double[] v) { var to = new double[4]; for (int i = 0; i < 4; i++) for (int j = 0; j < 4; j++) to[i] += m[i + 4 * j] * v[j]; return to; }
            var clip = Turn(projection, Turn(view, new double[] { -at.x, at.y, at.z, 1 }));
            return new((float)((clip[0] / clip[3] + 1) / 2), (float)((clip[1] / clip[3] + 1) / 2), (float)clip[3]);
        }
    }

    public static class Debug { public static int warnings; public static void LogWarning(object what) => warnings++; public static void LogException(Exception error) => throw error; }
    public enum RuntimeInitializeLoadType { BeforeSceneLoad }
    [AttributeUsage(AttributeTargets.Method)] public sealed class RuntimeInitializeOnLoadMethodAttribute : Attribute { public RuntimeInitializeOnLoadMethodAttribute(RuntimeInitializeLoadType when) { } }

    [AsyncMethodBuilder(typeof(object))] public sealed class Awaitable { }
    public sealed class Awaitable<T> : INotifyCompletion
    {
        T value; Exception error; Action then;
        public Awaitable<T> GetAwaiter() => this;
        public bool IsCompleted { get; private set; }
        public T GetResult() => error != null ? throw error : value;
        public void OnCompleted(Action go) => then = go;
        public void Finish(T with, Exception fault = null) { (value, error, IsCompleted) = (with, fault, true); then?.Invoke(); }
    }
}

namespace KartClient
{
    public sealed class TrackView { public const double SceneAtGo = 7000; }
    static class GamePack { public static UnityEngine.Awaitable<byte[]> Read(string path) => throw new NotSupportedException(path); }
}

namespace KartClient
{
    // Asked for by the race's physics, which is compiled along for its types.
    static class RoomGames { public static bool Items(string gameplay) => gameplay == "item"; }
    public sealed class RaceRules { }
}
