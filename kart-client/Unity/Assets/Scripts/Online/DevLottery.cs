#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    static partial class LotteryStage
    {
        static object watched;
        static partial void Watched(object play) => watched = play;

        /// <summary>The step "watch:seconds" of -dev-online "steps …": when the lights of 寻宝, its results, what comes out of a 扭蛋 and the rings of BINGO2 come and go, in ms.</summary>
        internal static async void Watch(float seconds)
        {
            var (seen, before, started, step) = (new List<string>(), "", Time.realtimeSinceStartupAsDouble, Time.captureFramerate);
            Time.captureFramerate = 0;  // in real time
            for (double now = 0; now < seconds; now = Time.realtimeSinceStartupAsDouble - started)
            {
                string look = watched switch
                {
                    HuntPlay hunt => $"{Array.FindIndex(hunt.lights, light => light.on)} {(hunt.found != null ? 1 : 0)} 0 0",
                    GachaPlay gacha => $"-1 0 {(gacha.last is { } last && Time.unscaledTime - last.since < GachaPlay.Popping ? 1 : 0)} 0",
                    BingoPlay bingo => $"-1 0 0 {(bingo.rings is { } rings ? rings.cell >= 0 ? 2 : 1 : 0)}", _ => "",
                };
                if (look != before) seen.Add($"[{now * 1000:0},\"{before = look}\"]");
                await Awaitable.NextFrameAsync();
            }
            Time.captureFramerate = step;
            Debug.Log("Dev test: watched [" + string.Join(",", seen) + "]");
        }
    }
}
#endif
