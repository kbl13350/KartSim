using System;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>
    /// The mobile game's speed display with the drift gauge over it, at the lower edge. Places are measured on a picture of that
    /// game, from the middle and the lower edge of the screen; the pictures come from tools/race_dash.py.
    /// </summary>
    public sealed class RaceDash : MonoBehaviour
    {
        const float Length = 252, FigureWidth = 1 / 11f;

        readonly RawImage[] figures = new RawImage[5];  // hundreds, tens, ones, the point, tenths
        RawImage dial, boost, frame, fill, spark;
        RectTransform burst;
        GameObject gauge, bursts;
        float lit, run, before;

        internal static RaceDash Create(Transform parent)
        {
            var dash = At("Dash", parent, Bottom, Vector2.zero, new Vector2(362, 128)).gameObject.AddComponent<RaceDash>();
            dash.Build();
            return dash;
        }

        static RawImage Draw(string picture, Transform parent, float x, float y, float width, float height)
        {
            var image = At(picture, parent, Bottom, new Vector2(x, y), new Vector2(width, height)).gameObject.AddComponent<RawImage>();
            image.texture = KartBase.Art.Load<Texture2D>("dash_" + picture);
            image.raycastTarget = false;
            image.enabled = image.texture;
            return image;
        }

        void Build()
        {
            dial = Draw("dial", transform, 0, 0, 460, 100);
            boost = Draw("dial_boost", transform, 0, 0, 460, 100);
            for (int i = 0; i < figures.Length; i++)
            {
                // The feet of the figures are 8.5 above the picture's edge; the tenths are smaller.
                float size = i == 4 ? 0.76f : 1, x = i switch { 0 => -70, 1 => -39, 2 => -8, 3 => 14, _ => 30 };
                figures[i] = Draw("figures", transform, x, 14 - 8.5f * size, 40 * size, 58 * size);
            }
            Label("km/h", transform, Bottom, new Vector2(71, 8), new Vector2(56, 26), 20, TextAnchor.MiddleLeft, Color.white, true).Outlined(new Color(0.05f, 0.1f, 0.2f, 0.75f), 1);

            var row = At("Gauge", transform, Bottom, new Vector2(0, 84.5f), new Vector2(255, 21));
            gauge = row.gameObject;
            Draw("name", row, -159, -2, 56, 25);
            frame = Draw("frame", row, 0, -20, 300, 61);
            fill = Draw("fill", row, 0, 1.7f, 0, 17.6f);
            fill.rectTransform.anchorMin = fill.rectTransform.anchorMax = fill.rectTransform.pivot = Vector2.zero;
            fill.rectTransform.anchoredPosition = new Vector2(1.7f, 1.7f);
            fill.uvRect = new Rect(0, 0, 0, 1);
            spark = Draw("spark", row, 0, 0, 32, 96);
            spark.rectTransform.anchorMin = spark.rectTransform.anchorMax = Vector2.zero;
            spark.rectTransform.pivot = Center;

            // The burst of karts that have one: a thin bar right under the gauge.
            var under = At("Burst", row, Bottom, new Vector2(0, -7), new Vector2(255, 6));
            bursts = under.gameObject;
            Shape(under, new Color(0.1f, 0.14f, 0.2f, 0.7f), new Color(0.1f, 0.14f, 0.2f, 0.7f));
            burst = At("Fill", under, new Vector2(0, 0.5f), Vector2.zero, new Vector2(0, 6));
            Shape(burst, new Color(0.55f, 1, 1), new Color(0.2f, 0.72f, 0.95f));
            bursts.SetActive(false);
        }

        /// <summary>A race with items has no gauge.</summary>
        internal bool Gauge { set => gauge.SetActive(value); }

        internal void Show(in KartState state)
        {
            int tenths = Mathf.Clamp(Mathf.RoundToInt(state.speedKmh * 10), 0, 9999);
            for (int i = 0; i < figures.Length; i++)
            {
                int figure = i switch { 0 => tenths / 1000, 1 => tenths / 100 % 10, 2 => tenths / 10 % 10, 3 => 10, _ => tenths % 10 };
                bool shown = figures[i].texture && !(i == 0 && tenths < 1000 || i == 1 && tenths < 100);
                if (figures[i].enabled != shown) figures[i].enabled = shown;
                var place = new Rect(figure * FigureWidth, 0, FigureWidth, 1);
                if (figures[i].uvRect != place) figures[i].uvRect = place;
            }
            // The dial turns golden while a booster burns.
            lit = Mathf.MoveTowards(lit, state.Boosting || state.exceedActive != 0 ? 1 : 0, Time.deltaTime * 8);
            dial.canvasRenderer.SetAlpha(1 - lit);
            boost.canvasRenderer.SetAlpha(lit);

            float full = Mathf.Clamp01(state.gaugeRatio), length = Length * full;
            bool grows = state.gaugeRatio > before + 1e-5f;
            before = state.gaugeRatio;
            run = Mathf.Repeat(run + Time.deltaTime * 0.12f, 1);
            fill.rectTransform.sizeDelta = new Vector2(length, 17.6f);
            fill.uvRect = new Rect(-run, 0, full * 1.8f, 1);
            spark.rectTransform.anchoredPosition = new Vector2(1.7f + length, 10.5f);
            float glow = full <= 0 ? 0 : grows || state.drifting != 0 ? 1 : 0.55f;
            spark.canvasRenderer.SetAlpha(Mathf.MoveTowards(spark.canvasRenderer.GetAlpha(), glow, Time.deltaTime * 6));
            frame.canvasRenderer.SetAlpha(full > 0 ? 1 : 0.7f);

            bool bursting = state.instantGaugeRatio > 0 || state.exceedActive != 0;
            if (bursts.activeSelf != bursting) bursts.SetActive(bursting);
            if (bursting) burst.sizeDelta = new Vector2(255 * Mathf.Clamp01(state.instantGaugeRatio), 6);
        }
    }
}
