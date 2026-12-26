using System;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in from season/season.json (tools/webui_solo.py)
    /// <summary>From and until in milliseconds since 1970; an end of 0 is none.</summary>
    public sealed class SeasonRow { public long from, until; public string picture; }
#pragma warning restore 0649

    /// <summary>The pictures of the season by the schedule of the web client (client/src/ui/season-art.json).</summary>
    static class SeasonArt
    {
#pragma warning disable 0649
        sealed class Schedule { public SeasonRow[] backdrops, promotions, loading; public string[] others; }
#pragma warning restore 0649
        static Schedule schedule;
        static Schedule Plan => schedule ??= JsonConvert.DeserializeObject<Schedule>(File.ReadAllText(Path.Combine(WebUi.Folder, "season/season.json")));

        static bool Now(SeasonRow row)
        {
            long now = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            return row.from <= now && (row.until == 0 || now < row.until);
        }

        /// <summary>Behind the pages and while a race loads, 1600 x 900.</summary>
        public static string Backdrop => Plan.backdrops.First(Now).picture;

        /// <summary>While the game starts, 1600 x 900.</summary>
        public static string Loading => Plan.loading.First(Now).picture;

        /// <summary>The promotions of today for the strip of 单人游戏; without any the four old ones.</summary>
        public static string[] Promotions
        {
            get
            {
                var today = Plan.promotions.Where(Now).Select(row => row.picture).ToArray();
                return today.Length > 0 ? today : Plan.others;
            }
        }

        /// <summary>Today's backdrop over the page's 1600 x 834, cut above and below as on the web.</summary>
        public static void Draw(Transform page)
        {
            WebUi.Fill(page, 0, 0, 1600, 834, WebUi.Hex(0x0b1426), true);
            WebUi.Draw(page, Backdrop, 0, 0, 1600, 834, false).uvRect = new Rect(0, 33 / 900f, 1, 834 / 900f);
        }
    }
}
