using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>A part of a picture, in its pixels, and the place it fills, both from the upper left corner; `plain` takes the nearest pixel.</summary>
    readonly struct Slice : IEquatable<Slice>
    {
        public readonly Rect from, to;
        public readonly bool plain;
        public Slice(Rect from, Rect to, bool plain = false) => (this.from, this.to, this.plain) = (from, to, plain);
        public bool Equals(Slice other) => from == other.from && to == other.to && plain == other.plain;
    }

    /// <summary>Parts of one picture, drawn out as the web client does it (ui/atlas-slice.ts): none takes anything of what lies beside it in the picture. Sheet.Draw puts them on whole pixels of the screen.</summary>
    sealed class Slices : MaskableGraphic
    {
        static Material kind, soft;
        Texture picture;
        readonly List<Slice> slices = new();

        /// <summary>For a RawImage: its edges stay as light as they are when it is drawn smaller or larger, though the clear pixels beside them are black.</summary>
        internal static Material Soft
        {
            get
            {
                if (!soft) (soft = new Material(GamePack.LoadShader("KartSlice"))).SetFloat("_Whole", 1);
                return soft;
            }
        }

        public override Texture mainTexture => picture ? picture : s_WhiteTexture;

        internal static Slices On(Transform parent)
        {
            var made = UiKit.Stretch("Slices", parent).gameObject.AddComponent<Slices>();
            made.raycastTarget = false;
            made.material = kind ? kind : kind = new Material(GamePack.LoadShader("KartSlice"));
            return made;
        }

        /// <summary>Their places are told from the middle of the field.</summary>
        internal void Set(Texture picture, List<Slice> wanted)
        {
            if (this.picture != picture) { this.picture = picture; SetMaterialDirty(); }
            bool same = slices.Count == wanted.Count;
            for (int i = 0; same && i < slices.Count; i++) same = slices[i].Equals(wanted[i]);
            if (same) return;
            slices.Clear();
            slices.AddRange(wanted);
            SetVerticesDirty();
        }

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            foreach (var slice in slices)
            {
                Rect from = slice.from, to = slice.to;
                float across = Mathf.Floor(from.x) * 4096 + Mathf.Ceil(from.xMax) - 1, down = Mathf.Floor(from.y) * 4096 + Mathf.Ceil(from.yMax) - 1;
                if (slice.plain) across = -across - 1;
                int at = helper.currentVertCount;
                helper.AddVert(new Vector3(to.x, -to.y), color, new Vector4(from.x, from.y, across, down));
                helper.AddVert(new Vector3(to.xMax, -to.y), color, new Vector4(from.xMax, from.y, across, down));
                helper.AddVert(new Vector3(to.xMax, -to.yMax), color, new Vector4(from.xMax, from.yMax, across, down));
                helper.AddVert(new Vector3(to.x, -to.yMax), color, new Vector4(from.x, from.yMax, across, down));
                helper.AddTriangle(at, at + 1, at + 2);
                helper.AddTriangle(at, at + 2, at + 3);
            }
        }
    }
}
