using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The web client's words: as full as the browser draws them, and at every size of the window as wide. Unity sets letters
    /// only in whole pixels of height; the rest is stretched here, about the end they are lined up with.
    /// </summary>
    sealed class WebInk : BaseMeshEffect
    {
        static Material ink;
        public static Material Material => ink ? ink : ink = new Material(GamePack.LoadShader("KartWord"));
        readonly List<UIVertex> all = new();

        /// <summary>How much the letters are stretched.</summary>
        public static float More(Text text)
        {
            float wanted = text.fontSize * text.pixelsPerUnit;
            return wanted / Mathf.Max(1, Mathf.Floor(wanted + 0.001f));
        }

        /// <summary>How long the word is on the page.</summary>
        public static float Long(Text text) => text.preferredWidth * More(text);

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive() || !TryGetComponent<Text>(out var text) || text.resizeTextForBestFit) return;
            float more = More(text);
            if (more < 1.001f) return;
            var rect = text.rectTransform.rect;
            var from = rect.min + Vector2.Scale(rect.size, Text.GetTextAnchorPivot(text.alignment));
            all.Clear();
            helper.GetUIVertexStream(all);
            for (int i = 0; i < all.Count; i++)
            {
                var vertex = all[i];
                vertex.position = new Vector3(from.x + (vertex.position.x - from.x) * more, from.y + (vertex.position.y - from.y) * more, vertex.position.z);
                all[i] = vertex;
            }
            helper.Clear();
            helper.AddUIVertexTriangleStream(all);
        }
    }
}
