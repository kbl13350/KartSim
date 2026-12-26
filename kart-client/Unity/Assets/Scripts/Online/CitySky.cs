using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The hour and the weather of 卡丁城, which the node's clock tells, and what they make of the light, the fog and the sky
    /// (city-clock.ts, city-atmosphere.ts, city-material-lighting.ts).
    /// </summary>
    sealed class CitySky : IDisposable
    {
        const double WeatherFade = 8000, Every = 250;

        static readonly Vector3 daySky = new(0.5f, 0.83f, 0.76f), duskSky = new(0.88f, 0.62f, 0.36f), nightSky = new(0.07f, 0.09f, 0.16f), rainSky = new(0.43f, 0.58f, 0.55f);
        static readonly Vector3 dayFog = new(0.77f, 0.74f, 0.55f), duskFog = new(0.73f, 0.52f, 0.34f), nightFog = new(0.1f, 0.12f, 0.2f), rainFog = new(0.51f, 0.57f, 0.51f);
        static readonly Vector3 dayLight = new(1.13f, 0.98f, 0.68f), warmLight = new(1.18f, 0.9f, 0.59f), nightLight = new(0.72f, 0.83f, 1.06f), rainLight = new(0.92f, 0.96f, 0.88f);
        static readonly Vector3 dayHorizon = new(0.94f, 0.91f, 0.66f), duskHorizon = new(1, 0.72f, 0.4f), nightHorizon = new(0.12f, 0.16f, 0.23f), rainHorizon = new(0.66f, 0.72f, 0.68f);

        readonly TrackView track;
        readonly Texture2D flakes;
        Texture2D dusk, night;
        CityClock clock;
        double applied = double.NegativeInfinity;
        int kind;

        public double TimeOfDay { get; private set; }
        public float Daylight { get; private set; }
        public float Precipitation { get; private set; }
        public string Weather => clock?.weather;
        public bool Raining => Weather == "rain" && Precipitation > 0.05f;
        public bool Snowing => Weather == "snow" && Precipitation > 0.05f;
        /// <summary>06:30</summary>
        public string Hour { get { int minutes = (int)Math.Floor((TimeOfDay % 1 + 1) % 1 * 24 * 60); return $"{minutes / 60:00}:{minutes % 60:00}"; } }

        public CitySky(TrackView track)
        {
            this.track = track;
            Shader.EnableKeyword("KART_CITY");
            flakes = CityData.Picture(CityData.Parts.snow);
            flakes.wrapModeU = TextureWrapMode.Repeat;
            track.Whiten(flakes);
        }

        public void Set(CityClock next) => (clock, applied) = (next, double.NegativeInfinity);

        static float Smooth(double from, double to, double x)
        {
            double t = Math.Clamp((x - from) / (to - from), 0, 1);
            return (float)(t * t * (3 - 2 * t));
        }

        static Vector4 Whole(Vector3 color, float w = 0) => new(color.x, color.y, color.z, w);

        /// <summary>`now`: this client's milliseconds; `tick`: the node's.</summary>
        public void Update(double now, double tick)
        {
            if (clock == null || now - applied < Every) return;
            applied = now;
            double hour = TimeOfDay = ((clock.timeOfDay + (tick - clock.tick) / clock.dayMs) % 1 + 1) % 1;
            float day = Daylight = Smooth(0.21, 0.29, hour) * (1 - Smooth(0.71, 0.79, hour));
            double angle = (hour - 0.25) * Math.PI * 2, high = Math.Sin(angle);
            var sun = new Vector3((float)(Math.Cos(angle) * Math.Cos(0.3)), (float)high, (float)(Math.Cos(angle) * Math.Sin(0.3)));
            float low = Mathf.Max(Smooth(0.17, 0.24, hour) * (1 - Smooth(0.26, 0.33, hour)), Smooth(0.67, 0.74, hour) * (1 - Smooth(0.76, 0.83, hour)));
            float afternoon = Smooth(0.5, 0.67, hour) * (1 - Smooth(0.7, 0.79, hour));
            Vector3 Mix(Vector3 a, Vector3 b, float t) => a + (b - a) * t;
            var sky = Mix(Mix(nightSky, daySky, day), duskSky, low * 0.8f);
            var fog = Mix(Mix(nightFog, dayFog, day), duskFog, low * 0.6f);
            var horizon = Mix(Mix(nightHorizon, dayHorizon, day), duskHorizon, low * 0.6f);
            var light = Mix(Mix(nightLight, dayLight, day), warmLight, Mathf.Max(low * 0.75f, afternoon * 0.35f));
            float wet = Precipitation = clock.weather == "clear" ? 0 : (float)Math.Clamp(Math.Min((tick - clock.tick + WeatherFade) / WeatherFade, (clock.weatherUntil - tick) / WeatherFade), 0, 1);
            if (wet > 0)
            {
                sky = Mix(sky, Mix(nightSky, rainSky, day), wet * 0.75f);
                fog = Mix(fog, Mix(nightFog, rainFog, day), wet * 0.7f);
                horizon = Mix(horizon, Mix(nightHorizon, rainHorizon, day), wet * 0.7f);
                light = Mix(light, Mix(nightLight, rainLight, day), wet * 0.7f);
            }
            float strength = 0.22f * day * Smooth(0, 0.3, high) * (1 - 0.78f * wet);
            float near = 80 + 40 * day, far = 850 + 250 * day, factor = 0.42f + 0.58f * day - 0.15f * wet * day;
            Shader.SetGlobalVector("_KartFog", new Vector4(3, near + (70 - near) * wet, far + (700 - far) * wet, 0));
            Shader.SetGlobalVector("_KartFogColor", Whole(fog));
            Shader.SetGlobalVector("_CityLight", Whole(light, factor));
            Shader.SetGlobalVector("_CitySun", new Vector4(-sun.x, sun.y, sun.z, strength));
            Shader.SetGlobalVector("_CitySky", Whole(sky, Mathf.Max(0.35f, factor)));
            Shader.SetGlobalVector("_CityHorizon", Whole(horizon, day));
            track.Falling(Raining, Snowing);
            int next = day > 0.7f ? 0 : day > 0.15f ? 1 : 2;
            if (next == kind) return;
            kind = next;
            track.SetSky(kind == 0 ? null : kind == 1 ? dusk ? dusk : dusk = Sky(CityData.Parts.dusk) : night ? night : night = Sky(CityData.Parts.night));
        }

        static Texture2D Sky(PackBlob part)
        {
            var picture = CityData.Picture(part, true);
            picture.wrapMode = TextureWrapMode.Repeat;
            return picture;
        }

        public void Dispose()
        {
            Shader.DisableKeyword("KART_CITY");
            UnityEngine.Object.Destroy(flakes);
            UnityEngine.Object.Destroy(dusk);
            UnityEngine.Object.Destroy(night);
        }
    }
}
