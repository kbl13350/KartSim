using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What items lay over the whole picture: clouds, paws, honey … Each comes in, holds and goes, on its own clock.</summary>
    sealed class ItemCovers
    {
        sealed class Phase { public CoverPlayer player; public bool on, leaving; public double start, released; public float strength; }

        static readonly string[] Clouds = { "cloud0", "cloud1", "cloud2" };
        readonly (string name, Phase phase)[] all;
        readonly Dictionary<string, float> wanted = new();

        public ItemCovers(Transform parent) =>
            all = RaceArt.Data.covers.Where(cover => cover.name is not ("flash" or "wrongway")).Select(cover => (cover.name, new Phase { player = new CoverPlayer(cover.name, parent) })).ToArray();

        public void Fit(float width, float height) { foreach (var (_, phase) in all) phase.player.Fit(width, height); }
        public void Clear() { foreach (var (_, phase) in all) { phase.on = false; phase.player.Hide(); } }

        static double Hold(Cover cover, float strength) => strength >= 1 ? Math.Min(cover.holdMs, cover.durationMs) : Math.Max(0, Math.Round(cover.fadeInMs * strength));

        static double At(Cover cover, Phase phase, double now)
        {
            double hold = Hold(cover, phase.strength);
            return phase.leaving ? hold + Math.Max(0, now - phase.released) : Math.Min(now - phase.start, hold);
        }

        void Want(string name, float strength)
        {
            if (strength > 0) wanted[name] = Mathf.Max(wanted.TryGetValue(name, out float known) ? known : 0, Mathf.Min(1, strength));
        }

        public void Show(ItemFeed feed)
        {
            wanted.Clear();
            Want(Clouds[Mathf.Clamp(feed.cloudVariant, 0, 2)], feed.cloud);
            if (feed.overlay != null && feed.now < feed.overlayUntil) Want(feed.overlay == "darkCloud" ? Clouds[1] : feed.overlay, feed.overlayOpacity);
            bool clouded = Clouds.Any(wanted.ContainsKey);
            foreach (var (name, phase) in all)
            {
                var cover = RaceArt.Cover(name);
                if (wanted.TryGetValue(name, out float strength))
                {
                    if (!phase.on || phase.leaving) (phase.on, phase.leaving, phase.start) = (true, false, feed.now);
                    phase.strength = strength;
                }
                // Another cloud takes the screen at once.
                else if (phase.on && clouded && Clouds.Contains(name)) phase.on = false;
                else if (phase.on && !phase.leaving) (phase.leaving, phase.released) = (true, Math.Max(feed.now, phase.start));
                if (phase.on && phase.leaving && At(cover, phase, feed.now) >= cover.durationMs) phase.on = false;
                if (phase.on) phase.player.Show(name, At(cover, phase, feed.now), 1); else phase.player.Hide();
            }
        }
    }

    /// <summary>What both item displays reckon alike (item-hud-commands.ts of the web client).</summary>
    static class ItemShow
    {
        public const float LogMs = 3000, NoticeMs = 2000;

        public static float NoticeAlpha(double age) => age is < 0 or >= NoticeMs ? 0 : age <= 1000 ? 1 : (float)(1 - (age - 1000) / 1000);
        public static float LogAlpha(double age) => age is < 0 or >= LogMs ? 0 : Mathf.Min(1, (float)(LogMs - age) / 500);
        public static float WarningAlpha(double now) => (96 + 159 * (1 - Mathf.Abs((float)(now % 500) / 500 * 2 - 1))) / 255;

        /// <summary>The newest first, at most three.</summary>
        public static IEnumerable<T> Live<T>(IEnumerable<T> all, Func<T, double> at, double now, float life) => all.Where(one => now >= at(one) && now - at(one) < life).OrderByDescending(at).Take(3);

        /// <summary>The seconds on the slot: of the bomb first, else of the lock; null without either.</summary>
        public static string Seconds(ItemFeed feed) => (feed.timeBombLeftMs > 0 ? feed.timeBombLeftMs : feed.lockLeftMs) is { } left && left > 0 ? Math.Min(99, Math.Ceiling(left / 1000)).ToString() : null;

        /// <summary>The missiles left in a launcher of five; null without one, and where the seconds stand.</summary>
        public static string Rounds(ItemFeed feed, int slot) => slot < feed.slotRounds?.Length && feed.slotRounds[slot] is > 0 and var left && (slot > 0 || Seconds(feed) == null) ? left.ToString() : null;

        public static Texture2D Slot(ItemFeed feed, int slot)
        {
            int item = feed.slots[slot];
            if (item < 0) return null;
            return feed.slotIcons != null && slot < feed.slotIcons.Length && feed.slotIcons[slot] is { } animal && RaceArt.Picture($"animal/{animal}") is { } own ? own : RaceArt.Picture($"icon/{item}");
        }

        public static Texture2D Notice(int item) => RaceArt.Picture($"notice/{item}") ?? RaceArt.Picture("notice/none");
        public static int Team(int team, int solo, int red, int blue) => team == 1 ? red : team == 2 ? blue : solo;
        public static string Board(int team) => team == 1 ? "itemInfo_BG_teamRed" : team == 2 ? "itemInfo_BG_teamBlue" : "itemInfo_BG_solo";
    }
}
