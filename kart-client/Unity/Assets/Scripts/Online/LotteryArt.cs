using System.Collections.Generic;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>What both interfaces show of the lotteries, out of Resources/lottery (tools/webui_lottery.py).</summary>
    static class LotteryArt
    {
#pragma warning disable 0649
        sealed class Book { public Cover ground; public Dictionary<string, string> words; }
#pragma warning restore 0649
        static Book book;
        static Book Data => book ??= JsonConvert.DeserializeObject<Book>(KartBase.Art.Load<TextAsset>("lottery/lottery").text);

        /// <summary>The scene behind the 精品道具场, that runs round and round.</summary>
        public static Cover Ground { get { var ground = Data.ground; ground.home = "lottery"; return ground; } }
        /// <summary>The paper that flies for a second when the points' prize is given: which piece of which picture shows after `since` seconds, or null.</summary>
        public static (Texture2D sheet, Rect piece)? Burst(float since)
        {
            int frame = Mathf.FloorToInt(since / 0.04f), at = frame % 16;
            return frame is >= 0 and < 25 ? (KartBase.Art.Load<Texture2D>("lottery/confetti-" + frame / 16), new Rect(at % 4 * 512, at / 4 * 372, 512, 372)) : null;
        }
        public static string Word(string key) => Data.words[key];
    }
}
