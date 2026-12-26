using System;
using System.IO;
using UnityEngine;

namespace KartClient
{
    /// <summary>The models and sounds of the rooms' other games (tools/export/arena.js), fetched once and kept.</summary>
    static class ArenaFiles
    {
        public enum Sound { Scale, Press, Burst, Threat, Eaten, Drop, TimeWarn, Box, Lucky, Unlucky }

        static PackData pack;
        static AudioClip[] sounds;

        public static bool Here => pack != null;

        /// <summary>Without it the games go on, only not to be seen whole.</summary>
        public static async Awaitable Load(string server)
        {
            if (Here || Content.Item("arena") is not { } entry) return;
            try
            {
                var data = await Content.Get("items", entry, server);
                sounds = await ItemSounds.Open(data);
                pack = data;
            }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"the games' models cannot be had: {error.Message}"); }
        }

        public static ItemModels Models() => Here ? new ItemModels(pack) : null;

        public static void Play(ItemPlayer player, Sound sound) { if (Clip(sound) is { } clip) player.Play(clip, 1, 0, false); }
        public static AudioClip Clip(Sound sound) => sounds?[(int)sound];
    }
}
