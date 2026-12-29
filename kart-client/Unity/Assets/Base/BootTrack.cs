using UnityEngine;
using static KartBase.BootEffects;

namespace KartBase
{
    // Orthographic view of the progress race. Distance along the horizontal
    // axis comes only from received bytes; steering leads each apex.
    internal sealed class BootTrack
    {
        const float Turns = Mathf.PI * 4;
        const float Amplitude = 18;
        static readonly Color Cyan = new Color32(52, 223, 255, 255);
        static readonly Color Asphalt = new Color32(10, 29, 70, 255);
        static readonly Color Heat = new Color32(255, 186, 17, 255);
        float start, length, level, distance, previous, yaw, motion, idle;
        bool known;
        Vector2 car;

        float Height(float u) => level + Amplitude * Mathf.Sin(u * Turns);
        float X(float u) => start + u * length;

        internal void Step(float left, float right, float y, long received, long total, float dt,
            UnityEngine.UI.RawImage kart, bool prompt)
        {
            start = left + 38;
            length = Mathf.Max(1, right - left - 76);
            level = y;
            known = total > 0;
            float goal = known ? (float)((double)received / total) : 0;
            // Smooth network bursts within the wheelbase. Never lead the byte count,
            // and synchronize immediately on completion, retry or cache fallback.
            float lag = Mathf.Clamp(goal - distance, 0, .02f) * Mathf.Exp(-dt * 18);
            distance = goal == 1 || lag < .0001f ? goal : goal - lag;
            idle = goal > previous ? 0 : idle + dt;
            previous = goal;
            motion = known && goal > 0 && goal < 1 ? Mathf.MoveTowards(motion, idle < .32f ? 1 : 0, dt * 6) : 0;

            float phase = distance * Turns;
            float heading = Mathf.Atan(Amplitude * Turns * Mathf.Cos(phase) / (length * .545f)) * Mathf.Rad2Deg;
            float slide = -Mathf.Sin(phase) * motion;
            yaw = heading + 39 * slide;
            car = new Vector2(X(distance), Height(distance) - 7 * slide);
            kart.enabled = !prompt && kart.texture;
            kart.rectTransform.anchoredPosition = car + new Vector2(0, 25);
            kart.rectTransform.sizeDelta = new Vector2(124, 124);
            // 32 equally spaced views, from 55° towards the camera to 55° away.
            int view = Mathf.RoundToInt(Mathf.InverseLerp(-55, 55, yaw) * 31);
            kart.uvRect = new Rect((view % 8) / 8f, (3 - view / 8) / 4f, 1 / 8f, 1 / 4f);
        }

        internal void Draw(BootEffects fx, float t)
        {
            const int sections = 112;
            float scan = Mathf.Repeat(t * .72f, 1.24f) - .12f;
            for (int i = -3; i < sections + 3; ++i)
            {
                float a = (float)i / sections, b = (float)(i + 1) / sections;
                Strip(fx, a, b, -40, -28, Fade(Cyan, 0), Fade(Cyan, .65f));
                Strip(fx, a, b, 28, 40, Fade(Cyan, .72f), Fade(Cyan, 0));
                Strip(fx, a, b, -29, 29, Asphalt, new Color32(28, 67, 117, 255));
                Color curb = (i & 3) < 2 ? new Color32(166, 241, 255, 255) : new Color32(18, 112, 191, 255);
                Stripe(fx, a, b, -27, 3.5f, curb);
                Stripe(fx, a, b, 27, 3.5f, curb);
                if (i % 4 is 0 or 1)
                    Stripe(fx, a, b, 0, 2.4f, Fade(Color.white, .8f));

                if (a >= 0 && a < distance)
                {
                    float end = Mathf.Min(distance, b);
                    Color amber = new Color32(255, 109, 6, 255);
                    Color edge = new Color32(255, 253, 144, 255);
                    Strip(fx, a, end, -23, -17, Fade(amber, 0), amber);
                    Strip(fx, a, end, -17, 18, Heat, new Color32(255, 232, 65, 255));
                    Strip(fx, a, end, 18, 22, edge, Fade(edge, 0));
                    float alpha = .5f * Mathf.Clamp01(1 - (distance - a) * 3);
                    for (int side = -1; side <= 1; side += 2)
                    {
                        float offset = side * 9 + 7 * Mathf.Sin(a * Turns + .32f);
                        Stripe(fx, a, end, offset, 3.8f, Fade(Asphalt, alpha));
                    }
                }
                else if (!known)
                {
                    float pulse = Mathf.Clamp01(1 - Mathf.Abs(a - scan) * 8);
                    Strip(fx, a, b, -22, 22, Fade(Cyan, .45f * pulse), Fade(Cyan, .08f * pulse));
                }
            }

            // The finish is exactly at 100%, with a short runoff beyond it.
            for (int col = -1; col <= 1; ++col)
                for (int row = -3; row < 3; ++row)
                {
                    Color tile = (row + col) % 2 == 0 ? Color.white : Asphalt;
                    float a = 1 + (col - .5f) * 8 / length;
                    Strip(fx, a, a + 8 / length, row * 8, row * 8 + 8, tile, tile);
                }

            FinishFlag(fx, t);
            fx.Glow(car, 68, 24, Color.black);
            fx.Glow(car, 52, 15, Color.black);
            if (motion <= 0) return;
            float turn = Mathf.Abs(Mathf.Sin(distance * Turns));
            // Project the twin exhausts and back wheels at the atlas camera's 33° elevation.
            float sin = Mathf.Sin(yaw * Mathf.Deg2Rad), cos = Mathf.Cos(yaw * Mathf.Deg2Rad);
            var forward = new Vector2(cos, .545f * sin);
            var across = new Vector2(-sin, .545f * cos);
            float flame = motion * (1 - .83f * turn);
            float reach = (122 + 14 * Mathf.Sin(44 * t)) * flame;
            for (int side = -1; side <= 1; side += 2)
            {
                Vector2 nozzle = car - forward * 51 + across * (side * 10) + Vector2.up * 13;
                fx.Glow(nozzle, 70, 22, Fade(Cyan, flame));
                fx.Ray(nozzle, nozzle - forward * reach, 20 * flame, Cyan);
                fx.Ray(nozzle, nozzle - forward * (.78f * reach), 9 * flame, Color.white);
            }
            for (int i = 0; i < 16; ++i)
            {
                float age = Mathf.Repeat(t * 2.35f + i * .618f, 1);
                float alpha = motion * turn * (1 - age);
                var wheel = car - forward * 29 + across * (i % 2 == 0 ? 26 : -26);
                var puff = wheel + new Vector2(-age * 118, age * (26 + 7 * (i % 4)));
                fx.Glow(puff, 14 + 26 * age, 12 + 23 * age, Fade(Color.white, alpha));
                fx.Ray(puff, puff - new Vector2(18, 7), 4, Fade(Heat, alpha));
            }
        }

        void FinishFlag(BootEffects fx, float t)
        {
            float x = X(1) + 27;
            fx.Band(x - 2, level + 24, 4, 69, Cyan, Color.white);
            for (int col = 0; col < 6; ++col)
            {
                float a = 4 * Mathf.Sin(1.1f * col - 6 * t);
                float b = 4 * Mathf.Sin(1.1f * (col + 1) - 6 * t);
                for (int row = 0; row < 4; ++row)
                {
                    Color c = (row + col) % 2 == 0 ? Color.white : Asphalt;
                    var p = new Vector2(x + col * 8, level + 58 + row * 8 + a);
                    var q = p + new Vector2(8, b - a);
                    fx.Quad(p, p + Vector2.up * 8, q + Vector2.up * 8, q, c, c);
                }
            }
        }

        void Stripe(BootEffects fx, float a, float b, float y, float width, Color c)
        {
            Strip(fx, a, b, y - width, y, Fade(c, 0), c);
            Strip(fx, a, b, y, y + width, c, Fade(c, 0));
        }

        void Strip(BootEffects fx, float a, float b, float low, float high, Color bottom, Color top)
        {
            var p = new Vector2(X(a), Height(a));
            var q = new Vector2(X(b), Height(b));
            var lo = Vector2.up * low;
            var hi = Vector2.up * high;
            fx.Quad(p + lo, p + hi, q + hi, q + lo, bottom, top);
        }
    }
}
