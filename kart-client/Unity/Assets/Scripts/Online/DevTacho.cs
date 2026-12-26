#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// Development builds only: every kind of gauge in the made-up race of tools/tacho_steps.json on a plain ground, to be held
    /// against the web client's own (tools/tacho_check.py), then quits.
    /// KartClient -screen-width 1720 -screen-height 940 -dev-tacho tacho_steps.json -dev-out folder [-dev-only XGenTacho-dual,…]
    /// </summary>
    static class DevTacho
    {
#pragma warning disable 0649
        sealed class Race { public int tickMs; public int[] crop; public Dictionary<string, float> set; public Step[] steps; }
        sealed class Step { public string name; public string[] only; public float ms, boost; public Dictionary<string, float> set, to; public bool wall, refill; public int[] shots; }
#pragma warning restore 0649

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static async void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            string Value(string name) { int at = Array.IndexOf(arguments, name); return at >= 0 && at + 1 < arguments.Length ? arguments[at + 1] : null; }
            if (Value("-dev-tacho") is not { } file) return;
            try
            {
                Application.runInBackground = true;
                var race = JsonConvert.DeserializeObject<Race>(File.ReadAllText(file));
                var only = Value("-dev-only")?.Split(',');
                var canvas = new GameObject("Gauges", typeof(Canvas), typeof(CanvasScaler)).GetComponent<Canvas>();
                (canvas.renderMode, canvas.sortingOrder) = (RenderMode.ScreenSpaceOverlay, 30000);
                WebUi.Fill(canvas.transform, 0, 0, 1600, 900, WebUi.Hex(0x4f6f8f));
                foreach (var tacho in WebUi.Data.tachos.Values)
                {
                    string key = $"{tacho.type}-{string.Concat(tacho.folder.Select(letter => letter is >= 'A' and <= 'Z' ? char.ToLower(letter) + "_" : letter.ToString()))}".Normalize();  // xun and Xun are two gauges
                    if (only != null && !only.Contains(key)) continue;
                    Directory.CreateDirectory(Path.Combine(Value("-dev-out"), key));
                    var stage = WebUi.Box("Stage", canvas.transform, 0, 0, 1600, 900);
                    await Show(new Tachometer(tacho, stage), tacho.type, race, Path.Combine(Value("-dev-out"), key));
                    UnityEngine.Object.Destroy(stage.gameObject);
                }
                Application.Quit();
            }
            catch (Exception error) { Debug.LogException(error); Application.Quit(1); }
        }

        static async Awaitable Show(Tachometer gauge, string type, Race race, string folder)
        {
            var values = new Dictionary<string, float>(race.set);
            float Of(string name) => values.TryGetValue(name, out float value) ? value : 0;
            float now = 0, wallAt = -1, refillAt = -1, boostUntil = -1;
            int shot = 0;
            foreach (var step in race.steps)
            {
                if (step.only != null && !step.only.Contains(type)) continue;
                foreach (var (name, value) in step.set ?? new()) values[name] = value;
                var from = new Dictionary<string, float>(values);
                float begin = now;
                if (!step.wall) wallAt = -1; else if (wallAt < 0) wallAt = now + race.tickMs;
                if (step.refill) { if (refillAt < 0) refillAt = now + race.tickMs; } else if (!step.wall) refillAt = -1;
                if (step.boost > 0) boostUntil = now + race.tickMs + step.boost;
                while (now - begin < step.ms)
                {
                    now += race.tickMs;
                    float at = now - begin;
                    foreach (var (name, value) in step.to ?? new()) values[name] = from[name] + (value - from[name]) * Mathf.Min(1, at / step.ms);
                    if (boostUntil >= 0 && now >= boostUntil) { boostUntil = -1; values["physicsState"] = 0; }
                    var state = new KartState
                    {
                        speedKmh = Of("speedKmh"), gaugeRatio = Of("gaugeRatio"), instantGaugeRatio = Of("instantGaugeRatio"), boostRemainingMs = Mathf.Max(0, boostUntil - now), slotCapacity = 2,
                        boosterSlots = (int)Of("boosterSlots"), physicsState = (int)Of("physicsState"), dualBoosterState = (int)Of("dualBoosterState"), dualBoosterMode = (int)Of("dualBoosterMode"),
                        exceedActive = (int)Of("exceedActive"), chargeSpeedKmh = Of("chargeSpeedKmh"), wallSpeedKmh = Of("wallSpeedKmh"), instantUsableRatio = Of("instantUsableRatio"),
                        wallCooldownMs = (int)Of("wallCooldownMs"), wallAgeMs = wallAt < 0 ? -1 : (int)(now - wallAt), refillAgeMs = refillAt < 0 ? -1 : (int)(now - refillAt), refilling = step.refill ? 1 : 0,
                        speedGauge = (int)Of("speedGauge"), chargerCount = (int)Of("chargerCount"), chargerCapacity = (int)Of("chargerCapacity"), chargerActive = (int)Of("chargerActive"), chargerLastsMs = (int)Of("chargerLastsMs"),
                        gaugeFullSequence = (int)Of("gaugeFullSequence"), gaugePreserveSequence = (int)Of("gaugePreserveSequence"), normalBoosterSequence = (int)Of("normalBoosterSequence"),
                    };
                    (gauge.Team, gauge.TeamGauge, gauge.Draft, gauge.ManualAlarm, gauge.TransformMs) = (Of("team") > 0, Of("teamGauge"), Of("draft") > 0, Of("manual") > 0, Of("transformMs"));
                    gauge.Show(state, race.tickMs / 1000f);
                    foreach (int ms in step.shots)
                    {
                        if (ms <= at - race.tickMs || ms > at) continue;
                        await Awaitable.EndOfFrameAsync();
                        var part = new Texture2D(race.crop[2], race.crop[3], TextureFormat.RGB24, false);
                        part.ReadPixels(new Rect(race.crop[0], Screen.height - race.crop[1] - race.crop[3], race.crop[2], race.crop[3]), 0, 0);
                        File.WriteAllBytes(Path.Combine(folder, $"{shot++:000}-{step.name}-{ms}.png"), part.EncodeToPNG());
                        UnityEngine.Object.Destroy(part);
                        await Awaitable.NextFrameAsync();
                    }
                }
            }
        }
    }
}
#endif
