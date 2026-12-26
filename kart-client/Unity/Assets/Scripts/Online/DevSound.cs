#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only, with DevReplay: -dev-sound &lt;folder&gt; writes down which song and which sound of the interface is played when
    /// and how loud, in the lines of tests/sounds/page.js (heard.txt), and keeps what comes out of the game (heard.wav).
    /// -dev-reset &lt;seconds&gt;: another loudspeaker so long after the start.
    /// </summary>
    sealed class DevSound : MonoBehaviour
    {
        static readonly List<object[]> list = new();
        static string folder;
        FileStream file;
        int rate, channels;
        long written;
        byte[] bytes = new byte[0];

        public static bool Wanted => Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-sound") >= 0;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Begin()
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, "-dev-sound");
            if (at < 0) return;
            Directory.CreateDirectory(folder = arguments[at + 1]);
            Music.Told = (what, song, value) =>
            {
                if (what == "start") Say("start", song, value > 0 ? "loop" : "once"); else if (what == "stop") Say("stop", song); else Say("gain", song, Math.Round(value, 4));
            };
            Mixed.Told = clip => Say("start", $"? {clip.length:0.000} s {clip.channels}", "once", Math.Round(SoundMix.Fx, 4));
            PageSounds.Told = sound => Say("start", sound, "once", Math.Round(sound == "countdown" ? 1 : SoundMix.Fx, 4));
            FindAnyObjectByType<AudioListener>().gameObject.AddComponent<DevSound>();
            if ((at = Array.IndexOf(arguments, "-dev-reset")) >= 0) Reset(float.Parse(arguments[at + 1]));
        }

        static async void Reset(float seconds)
        {
            await Awaitable.WaitForSecondsAsync(seconds);
            Say("mark", "reset");
            AudioSettings.Reset(AudioSettings.GetConfiguration());
        }

        internal static void Say(params object[] what)
        {
            var row = new object[what.Length + 1];
            row[0] = Mathf.RoundToInt(Time.realtimeSinceStartup * 1000);
            what.CopyTo(row, 1);
            list.Add(row);
        }

        void Awake()
        {
            rate = AudioSettings.outputSampleRate;
            file = File.Create(Path.Combine(folder, "heard.wav"));
            file.Write(new byte[44]);
            Say("mark", $"recording at {rate}");
        }

        void OnAudioFilterRead(float[] data, int count)
        {
            channels = count;
            if (bytes.Length < data.Length * 4) bytes = new byte[data.Length * 4];
            Buffer.BlockCopy(data, 0, bytes, 0, data.Length * 4);
            lock (list) { if (file == null) return; file.Write(bytes, 0, data.Length * 4); written += data.Length * 4; }
        }

        void OnDestroy()
        {
            lock (list)
            {
                file.Position = 0;
                using (var head = new BinaryWriter(file))
                {
                    head.Write(Encoding.ASCII.GetBytes("RIFF")); head.Write((uint)(36 + written)); head.Write(Encoding.ASCII.GetBytes("WAVEfmt ")); head.Write(16);
                    head.Write((short)3); head.Write((short)channels); head.Write(rate); head.Write(rate * channels * 4); head.Write((short)(channels * 4)); head.Write((short)32);
                    head.Write(Encoding.ASCII.GetBytes("data")); head.Write((uint)written);
                }
                file = null;
            }
            File.WriteAllText(Path.Combine(folder, "heard.txt"), JsonConvert.SerializeObject(list));
        }
    }
}
#endif
