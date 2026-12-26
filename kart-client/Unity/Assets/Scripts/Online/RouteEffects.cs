using System.Globalization;
using UnityEngine;
using Random = UnityEngine.Random;

namespace KartClient
{
    /// <summary>
    /// What some sections of a course do to the view: a shaking ground, the swell under water, a wider or narrower view and
    /// lightning (nP, iP, sP in the web client's world.js and consumeRouteSurface in drive-camera.ts).
    /// </summary>
    public sealed class RouteEffects
    {
        static readonly int flash = Shader.PropertyToID("_KartFlash");

        static readonly char[] letters = "abcdefghijklmnopqrstuvwxyzOI".ToCharArray();

        readonly string[] surfaces;
        string surface = "";
        Vector3 shake;
        float shakeAge, shakeTurn, waveAge, frames;
        // Lightning: some pulses, each bright at once and fading, with pauses by chance.
        bool lightning, pulsing, bright;
        int pulses, done;
        float level, goal, rate;

        internal RouteEffects(string[] surfaces) { this.surfaces = surfaces ?? System.Array.Empty<string>(); Shader.SetGlobalFloat(flash, 0); }

        float Number(int index)
        {
            var parts = surface.TrimStart(letters).Split(',');
            return index < parts.Length && float.TryParse(parts[index], NumberStyles.Float, CultureInfo.InvariantCulture, out float value) ? value : 0;
        }

        /// <summary>zoomOut15,300: 15 degrees wider, in 300 pictures.</summary>
        public bool Zoom(out float degrees, out float step)
        {
            degrees = step = 0;
            if (!surface.StartsWith("zoom")) return false;
            float target = Number(0), pictures = Number(1);
            if (pictures > 0) (degrees, step) = (surface.StartsWith("zoomOut") ? target : -target, target / pictures);
            return true;
        }

        /// <summary>巨人模式: how much a giant near by shakes the view, the less the larger the number; 0 not at all, null without giants.</summary>
        internal float? Giant;

        /// <summary>How far the camera's kart seems to be from where it is.</summary>
        public Vector3 Sway(int section, Quaternion kart, float deltaTime)
        {
            string now = section >= 0 && section < surfaces.Length ? surfaces[section] ?? "" : "";
            if (now != surface)
            {
                if (now == "flash" || surface == "flash") lightning = true;
                (surface, shakeTurn, waveAge) = (now, 1, 0);
            }
            if (lightning) for (frames += deltaTime * 60; frames >= 1; frames--) Flash();
            float ms = deltaTime * 1000;
            if (Giant == 0) return Vector3.zero;
            if (surface.StartsWith("shake") || Giant != null)
            {
                bool shaken = surface.StartsWith("shake");
                float lasts = shaken ? Number(1) : 2100;
                if ((shakeTurn += ms) > 33) { shakeTurn = 0; shake = new Vector3(Random.Range(-500, 500), Random.Range(-500, 500), Random.Range(-500, 500)) / (shaken ? 10000 - 90 * Number(0) : Giant.Value); }
                if ((shakeAge += ms) > lasts) shakeAge = 0;
                return shake * (lasts > 0 ? 1 - shakeAge / lasts : 1);
            }
            if (!surface.StartsWith("wave")) return Vector3.zero;
            float length = Number(3), fade = length > 0 ? 1 - waveAge / length : 1, kind = Number(0);
            float swing = Mathf.Sin(2 * Mathf.PI * waveAge / 1000 * Number(2)) * Number(1) / 1000 * 3 * fade;
            if ((waveAge += ms) >= length && length > 0) waveAge = 0;
            return kart * new Vector3(kind <= 1 ? swing : 0, kind is 0 or 2 ? swing : 0, kind == 0 ? -swing : 0);
        }

        /// <summary>A picture of the web client's sixty a second.</summary>
        void Flash()
        {
            if (pulsing)
            {
                level += (goal - level) * rate;
                if (level < 0.5f) bright = true;
                if (level <= 0.2f || level >= 1)
                {
                    pulsing = false;
                    if (pulses >= done) done++;
                    else { lightning = false; pulses = done = 0; }
                }
            }
            else if (Random.Range(0, 100) >= 5) bright = false;
            else
            {
                bright = pulsing = true;
                goal = level <= 0 ? 0 : 1;
                level = 1;
                if (pulses == 0) { pulses = Random.Range(2, 6); done = 0; }
                int chance = Random.Range(0, 100);
                rate = goal > 0 || chance == 0 ? 0.01f : 0.01f * chance + 0.003f;
            }
            Shader.SetGlobalFloat(flash, lightning && bright ? 1 : 0);
        }
    }
}
