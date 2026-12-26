using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>How a hit moves the drawn kart (item-kart-motion.ts): thrown into the air, carried by a bubble, turned around.</summary>
    sealed class KartMotionTrack
    {
        const float Gravity = 9.8f, ShortestFallMs = 150, LongestFallMs = 900, RestM = 0.02f, RestDegrees = 0.57f;

        // From the model's frame (nose along -y, up z) into the kart's, still the game's own.
        static readonly Matrix4x4 toKart = new(new Vector4(1, 0, 0, 0), new Vector4(0, 0, -1, 0), new Vector4(0, 1, 0, 0), new Vector4(0, 0, 0, 1));

        readonly (Matrix4x4 still, Motion.Curve move)[] chain;
        readonly Matrix4x4 back;

        public KartMotionTrack(GamePack pack, PackKartMotion source)
        {
            chain = Array.ConvertAll(source.nodes, node => (Motion.Raw(node.matrix), Motion.Curve.Of(pack, node.move)));
            back = Motion.Raw(source.back) * toKart.inverse;
        }

        /// <summary>Where the kart is by its own frame, this long after the hit.</summary>
        public Pose At(double time)
        {
            var matrix = toKart;
            foreach (var (still, move) in chain) matrix *= move?.Matrix(time) ?? still;
            GamePack.Split(GamePack.Mirrored(matrix * back), out var position, out var rotation, out _);
            return new Pose(position, rotation);
        }

        /// <summary>The way down from where a motion left the kart; null when it is back on the road.</summary>
        public static Pose? Falling(in Pose end, double sinceMs)
        {
            if (end.position.magnitude <= RestM && Quaternion.Angle(end.rotation, Quaternion.identity) <= RestDegrees) return null;
            float whole = Mathf.Clamp(Mathf.Sqrt(2 * Mathf.Max(0, end.position.y) / Gravity) * 1000, ShortestFallMs, LongestFallMs);
            if (sinceMs >= whole) return null;
            float done = Mathf.Max(0, (float)sinceMs) / whole;
            return new Pose(end.position * (1 - done * done), Quaternion.Slerp(end.rotation, Quaternion.identity, done));
        }
    }

    /// <summary>A kart that is half seen through, or not seen at all (item-kart-presentation.ts).</summary>
    sealed class KartGhost
    {
        static readonly int opacityName = Shader.PropertyToID("_Opacity"), sourceName = Shader.PropertyToID("_SrcBlend"), destinationName = Shader.PropertyToID("_DstBlend");

        readonly List<(Renderer renderer, Material[] own)> parts = new();
        readonly Dictionary<Material, Material> clear = new();
        readonly float opacity;
        public Transform View { get; }

        public KartGhost(Transform view, float opacity)
        {
            (View, this.opacity) = (view, opacity);
            foreach (var renderer in view.GetComponentsInChildren<Renderer>(true))
            {
                parts.Add((renderer, renderer.sharedMaterials));
                if (opacity > 0) renderer.sharedMaterials = Array.ConvertAll(renderer.sharedMaterials, Clear);
                else renderer.forceRenderingOff = true;
            }
        }

        public bool Is(Transform view, float value) => View == view && opacity == value;

        // What blends already keeps its own look, like glass, glows and the outline.
        Material Clear(Material own)
        {
            if (!own || !own.HasFloat(opacityName) || own.GetFloat(destinationName) != (float)BlendMode.Zero) return own;
            if (clear.TryGetValue(own, out var made)) return made;
            made = new Material(own) { renderQueue = (int)RenderQueue.GeometryLast };  // after all that is solid, before what is seen through
            made.SetFloat(opacityName, opacity);
            made.SetFloat(sourceName, (float)BlendMode.SrcAlpha);
            made.SetFloat(destinationName, (float)BlendMode.OneMinusSrcAlpha);
            return clear[own] = made;
        }

        public void End()
        {
            foreach (var (renderer, own) in parts)
            {
                if (!renderer) continue;
                renderer.forceRenderingOff = false;
                renderer.sharedMaterials = own;
            }
            foreach (var made in clear.Values) UnityEngine.Object.Destroy(made);
        }
    }
}
