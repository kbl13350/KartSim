using System;

namespace KartClient
{
    /// <summary>A flick lands on a whole row, or the actual end of a short last page.</summary>
    internal struct ShopGlide
    {
        float from, to, elapsed, duration, tangent;
        public bool Active { get; private set; }

        public void Stop()
        {
            if (Active) to = Advance(0);
            Active = false;
        }

        public void Start(float position, float speed, float step, float limit)
        {
            from = position;
            elapsed = 0;
            limit = Math.Max(0, limit);
            // Project about a quarter second of travel. A short list has an extra
            // stop where the last row is completely in view.
            speed = Math.Clamp(speed, -36 * step, 36 * step);
            float projected = Math.Clamp(position + speed * 0.24f, 0, limit);
            float row = (float)Math.Round(projected / step) * step;
            to = Math.Abs(projected - row) < limit - projected ? row : limit;
            if (position < 0 || position > limit) to = Math.Clamp(position, 0, limit);

            float distance = to - from;
            duration = 0.2f + 0.58f * Math.Min(1, Math.Abs(distance) / (3 * step));
            // Match the finger's release velocity where possible. Bounding the
            // slope keeps this curve monotone even for a hard flick at the edge.
            tangent = Math.Sign(distance) * Math.Clamp(speed * duration * Math.Sign(distance), 0, 4 * Math.Abs(distance));
            Active = distance != 0;
        }

        public float Advance(float deltaTime)
        {
            if (!Active) return to;
            elapsed += deltaTime;
            if (elapsed >= duration) { Active = false; return to; }
            float t = elapsed / duration, remaining = 1 - t;
            // Evaluate from absolute elapsed time. Velocity and acceleration both
            // reach zero at the stop, independent of how many frames were drawn.
            return to + remaining * remaining * remaining * ((from - to) * (1 + 3 * t) + tangent * t);
        }
    }
}
