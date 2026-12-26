using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649
    /// <summary>A part of a kart that takes a coating, and its first corner: what it mirrors is seen from there.</summary>
    [Serializable] public class DrivingCoat { public int node; public float[] origin; }
    /// <summary>A coating of the garage and the pack with its picture.</summary>
    [Serializable] public class DrivingCoating { public int id, picture; public bool xun; }
#pragma warning restore 0649

    /// <summary>
    /// The coating of a kart of the eighth or ninth grade: its parts take no light but mirror a picture (coating-stage.ts of the web
    /// client). The pictures are twice as wide as what is seen of them, and that wanders to and fro, on all karts at once.
    /// </summary>
    sealed class KartCoat
    {
        const int Size = 128, Last = 120, Wait = 30;
        static readonly int ramp = Shader.PropertyToID("_RampMap"), origin = Shader.PropertyToID("_CoatOrigin");

        sealed class Picture { public Texture2D whole, seen; public int column = -1; }

        static readonly Dictionary<int, Picture> pictures = new();
        static long deadline;
        static int column, way = 1;

        readonly Picture picture;
        readonly Dictionary<int, Vector4> origins = new();
        readonly Dictionary<(int, Material), Material> made = new();

        KartCoat(DrivingKart kart, Picture picture)
        {
            this.picture = picture;
            foreach (var part in kart.coats) origins[part.node] = new Vector4(-part.origin[0], part.origin[1], part.origin[2]);
        }

        internal static bool Has(int number) => pictures.ContainsKey(number);

        internal static void Take(int number, PackData data)
        {
            var whole = new GamePack(data).Picture(data.Document.pictures[0].texture);
            var seen = new Texture2D(Size, Size, TextureFormat.RGBA32, false, true) { name = $"coating {number}", wrapMode = TextureWrapMode.Repeat, filterMode = FilterMode.Bilinear };
            seen.Apply(false, true);
            pictures[number] = new Picture { whole = whole, seen = seen };
        }

        /// <summary>What a kart gets from the coating that is worn, or null: without one, if it takes none, or if KartDriving did not fetch it.</summary>
        public static KartCoat For(string kart, IReadOnlyDictionary<int, int> worn) =>
            KartDriving.Row(kart) is { } row && pictures.TryGetValue(KartDriving.Coating(row, worn), out var picture) ? new KartCoat(row, picture) : null;

        /// <summary>The materials of a part, coated if it is one that takes it.</summary>
        public Material[] Over(int node, Material[] own)
        {
            if (!origins.TryGetValue(node, out var from)) return own;
            for (int i = 0; i < own.Length; i++)
            {
                if (!made.TryGetValue((node, own[i]), out var coated))
                {
                    made[(node, own[i])] = coated = new Material(own[i]);
                    coated.EnableKeyword("COATED");
                    coated.SetTexture(ramp, picture.seen);
                    coated.SetVector(origin, from);
                }
                own[i] = coated;
            }
            return own;
        }

        /// <summary>Once in a picture for every kart that is seen.</summary>
        public void Show()
        {
            long now = (long)(Time.timeAsDouble * 1000);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (DevNow >= 0) now = DevNow;
#endif
            if (now > deadline)
            {
                (deadline, column) = (now + Wait, column + way);
                if (column is 0 or Last) way = -way;
            }
            if (picture.column == column) return;
            picture.column = column;
            Graphics.CopyTexture(picture.whole, 0, 0, column, 0, Size, Size, picture.seen, 0, 0, 0, 0);
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static long DevNow = -1;
        internal static void DevStart() => (deadline, column, way) = (0, 0, 1);
#endif

        public void Dispose() { foreach (var coated in made.Values) UnityEngine.Object.Destroy(coated); }
    }
}
