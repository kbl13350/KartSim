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

        // Unity rounds line spacing to screen pixels independently of the font size.
        // Keep wrapped chat rows on the same grid as their phone signs and scroll steps.
        float rowScale;
        public float FitRows(float step)
        {
            var text = (Text)graphic;
            var layout = text.cachedTextGeneratorForLayout;
            layout.Populate(text.text, text.GetGenerationSettings(text.GetPixelAdjustedRect().size));
            var lines = layout.lines;
            float pixels = lines.Count > 1 ? lines[0].topY - lines[1].topY : 0;
            rowScale = pixels > 0 ? step * text.pixelsPerUnit / pixels : 0;
            text.SetVerticesDirty();
            return lines.Count * step;
        }

        public override void ModifyMesh(VertexHelper helper)
        {
            if (!IsActive() || !TryGetComponent<Text>(out var text) || text.resizeTextForBestFit) return;
            float more = More(text);
            float vertical = rowScale > 0 ? rowScale : more;
            if (more < 1.001f && (rowScale == 0 || Mathf.Approximately(vertical, 1))) return;
            var rect = text.rectTransform.rect;
            var from = rect.min + Vector2.Scale(rect.size, Text.GetTextAnchorPivot(text.alignment));
            all.Clear();
            helper.GetUIVertexStream(all);
            for (int i = 0; i < all.Count; i++)
            {
                var vertex = all[i];
                vertex.position = new Vector3(from.x + (vertex.position.x - from.x) * more, from.y + (vertex.position.y - from.y) * vertical, vertex.position.z);
                all[i] = vertex;
            }
            helper.Clear();
            helper.AddUIVertexTriangleStream(all);
        }
    }
}
