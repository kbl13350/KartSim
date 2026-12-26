using System;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>
    /// How loud the player wants the two groups of sounds of the web client's mixer (generated/library.js S9), as factors for
    /// AudioSource.volume. They follow the settings, also while these are only tried out: a sound that goes on takes them in every picture.
    /// </summary>
    static class SoundMix
    {
        const string PhoneFx = "fxVolume", PhoneBgm = "bgmVolume";

        public static float Fx, Bgm;
        public static bool Road;
        static float fx, bgm;

        static SoundMix() => Take();

        /// <summary>The settings as they are kept.</summary>
        public static void Take()
        {
            if (WebUi.Wanted) { Try(GameOptions.Current); Road = GameOptions.Current.on["enableRoadSound"]; }
            else { Set(PlayerPrefs.GetFloat(PhoneFx, 1), PlayerPrefs.GetFloat(PhoneBgm, 1)); Road = true; }
        }

        static readonly (Key key, string option)[] keys = { (Key.F6, "enableRoadSound"), (Key.F7, "fxEnabled"), (Key.F8, "bgmEnabled") };

        /// <summary>The keys that switch the sounds beside the settings (app/application-controls.ts); the road's is only kept with the next thing that is.</summary>
        public static void Keys()
        {
            if (Keyboard.current is not { } board) return;
            foreach (var (key, option) in keys)
            {
                if (!board[key].wasPressedThisFrame) continue;
                var options = GameOptions.Current;
                options.on[option] = !options.on[option];
                if (key != Key.F6) options.Keep();
                Take();
            }
        }

        /// <summary>What stands in the open settings is heard at once, but for the road's sound (timeattack/ready-settings.ts previewReadySettings).</summary>
        public static void Try(GameOptions draft) =>
            Set(draft.on["fxEnabled"] ? draft.volume["fxVolume"] : 0, draft.on["bgmEnabled"] ? draft.volume["bgmVolume"] : 0);

        /// <summary>The two of the phone's interface, which has no more settings of sound.</summary>
        public static (float fx, float bgm) Phone
        {
            get => (fx, bgm);
            set { PlayerPrefs.SetFloat(PhoneFx, value.fx); PlayerPrefs.SetFloat(PhoneBgm, value.bgm); Set(value.fx, value.bgm); }
        }

        static void Set(float fx, float bgm) => (SoundMix.fx, SoundMix.bgm, Fx, Bgm) = (fx, bgm, Law(fx), Law(bgm));

        /// <summary>For a sound with a volume of its own that the web sets with `he`: the law holds for the product of both.</summary>
        public static float FxAt(float volume) => Law(volume * fx);
        public static float BgmAt(float volume) => Law(volume * bgm);

        /// <summary>The web's volumes count as DirectSound's: hundredths of a decibel, here of the natural logarithm. The web rounds each step to a float, Mono only where it is told to.</summary>
        public static float Law(float volume)
        {
            double cut = volume > 0 ? Math.Truncate(-(double)((float)Math.Log((float)(1 / volume)) * 1000f)) : double.NegativeInfinity;
            return cut < -10000 ? 0 : (float)Math.Pow(10, cut / 2000);
        }
    }
}
