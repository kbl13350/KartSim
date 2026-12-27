#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only, for tests/kart_sounds/run.py, which compares it with the web client's own sound owners:
    /// KartClient -dev-sounds folder    replays the races of its .keys files with the sounds of the game, unseen, and writes what is heard in every
    ///                                  tick into .heard; then opens all sounds there are (clips.txt) and measures the loudspeaker (levels.txt)
    /// … -dev-sound-log file            writes the same of the race that is driven, and into file.wake what a race with others tells the sounds of the wake and of the last seconds
    /// … -dev-sound-wav file            records what comes out of the loudspeaker, until the game ends
    /// </summary>
    static class DevSounds
    {
        static StreamWriter log, wake;
        static bool live;

        static string Value(string name) { var arguments = Environment.GetCommandLineArgs(); int at = Array.IndexOf(arguments, name); return at >= 0 ? arguments[at + 1] : null; }

        static unsafe void kc_step_events(IntPtr race, int[] pairs, int count)
        {
            fixed (int* pPairs = pairs)
                Native.Call("kc_step_events", race, Cell.In(pPairs, checked(pairs.Length * sizeof(int))), count);
        }
        static void kc_set_scene_phase(IntPtr race, int ms) => Native.Call("kc_set_scene_phase", race, ms);

        internal static async void Run()
        {
            if (Value("-dev-sound-log") is { } file) (log, wake, live) = (new StreamWriter(file) { AutoFlush = true }, new StreamWriter(file + ".wake") { AutoFlush = true }, true);
            if (Value("-dev-sound-wav") is { } wav) UnityEngine.Object.FindAnyObjectByType<AudioListener>().gameObject.AddComponent<DevRecorder>().File = wav;
            if (Value("-dev-sounds") is not { } folder) return;
            Server.Place = $"dev{System.Diagnostics.Process.GetCurrentProcess().Id}";  // never the player's own login
            try
            {
                Application.runInBackground = true;
                await Content.Open();
                string address = Value("-dev-address");
                if (File.Exists(Path.Combine(folder, "levels"))) await Levels(Path.Combine(folder, "levels.txt"));
                foreach (string keys in Directory.GetFiles(folder, "*.keys").OrderBy(name => name)) await Replay(keys, address);
                if (File.Exists(Path.Combine(folder, "clips"))) await Clips(Path.Combine(folder, "clips.txt"), address);
                File.WriteAllText(Path.Combine(folder, "done.txt"), "done\n");
            }
            catch (Exception error) { Debug.LogException(error); }
            Application.Quit();
        }

        static void Loud(float volume) { var options = GameOptions.Current.Copy(); (options.on["fxEnabled"], options.volume["fxVolume"]) = (true, volume); SoundMix.Try(options); }

        static string Number(double value, string form = "0.000000") => value.ToString(form, CultureInfo.InvariantCulture);

        internal static void Note(RaceSounds sounds, in SoundState heard, in KartState state) { if (live) Write(sounds, heard, state); }

        internal static void Wake(double at, in KartState state, List<MultiRaceRules.Ahead> others, in KartParameters own, bool suspended, double? end)
        {
            string Point(Vector3 one) => $"{Number(one.x)} {Number(one.y)} {Number(one.z)}";
            if (live) wake.WriteLine($"{Number((at - TrackView.SceneAtGo) / 16)}|{Number(at)} {(end is { } over ? Number(over) : "-")} {Number(own.draftTickMs)} {Number(own.draftFactor)} {(suspended ? 1 : 0)} {Number(state.velocity.magnitude * 3.6f)} {Point(state.position)}|"
                + string.Join(";", others.Select(one => $"{one.playerId} {Point(one.position)} {Point(one.forward)}")));
        }

        static void Write(RaceSounds sounds, in SoundState heard, in KartState state)
        {
            string One(Voice voice) => $"{Path.GetFileNameWithoutExtension(voice.sound.Name).Replace(' ', '_')}:{Math.Round(voice.sound.Ms)} {(voice.end > 1e300 ? 1 : 0)} {Number(voice.Gain)} {Number(voice.rate)} {(voice.pan is { } pan ? Number(pan) : "-")}";
            log.WriteLine($"{Number((sounds.DevVoices.Now - TrackView.SceneAtGo) / 16)} {Number(-state.position.x)} {Number(state.position.y)} {Number(state.position.z)} {Number(heard.speed)}|"
                + string.Join(";", sounds.DevVoices.DevPlaying.Select(One).OrderBy(text => text, StringComparer.Ordinal)));
        }

        static async Awaitable Replay(string file, string address)
        {
            // The actions of the web client's driving-input.ts.
            KartKeys Key(int action) => action switch { 0 => KartKeys.Left, 1 => KartKeys.Right, 2 => KartKeys.Forward, 3 => KartKeys.Reverse, 4 => KartKeys.Drift, 5 => KartKeys.Boost, 6 => KartKeys.Swap, 8 => KartKeys.Exceed, _ => 0 };
            var lines = File.ReadAllLines(file);
            var head = lines[0].Split(' ');
            bool recorded = head[2] == "recorded";
            var (track, kart) = (Content.Track(head[0]), Content.Kart(int.Parse(head[1])));
            var (scenery, chassis) = (await Content.Get("tracks", track, address), await Content.Get("karts", kart, address));
            using var physics = new KartPhysics(Content.WriteScene(scenery, chassis, new SoloMode(SoloMode.Standard, false)));
            kc_set_scene_phase(physics.Handle, 17000);  // web.ts has its GO there
            physics.AutoDualBoost(!recorded);
            physics.Reset();
            float begun = Time.realtimeSinceStartup;
            using var sounds = new RaceSounds(kart.id, 0, track.id, scenery.Document, address);
            await sounds.Here();
            Debug.Log($"Dev sounds: {Path.GetFileName(file)} loaded in {Time.realtimeSinceStartup - begun:0.00} s");
            Loud(float.Parse(head[3], CultureInfo.InvariantCulture));
            var ear = new GameObject("Ear").transform;
            KartKeys held = 0;
            double now = 0;
            bool began = false;
            var play = new PlayBooster();
            using (log = new StreamWriter(Path.ChangeExtension(file, ".heard")))
                foreach (string line in lines.Skip(1))
                {
                    var numbers = line.Split(' ').Skip(1).Select(int.Parse).ToArray();
                    var heard = SoundState.Waiting(physics.Handle);
                    var state = physics.State;
                    now = line[0] == 'C' ? TrackView.SceneAtGo - numbers[0] : now + 16;
                    if (!began) sounds.Begin(now);
                    began = true;
                    if (line[0] == 'C')
                    {
                        if (numbers[0] <= 3000) sounds.Count(Mathf.CeilToInt(numbers[0] / 1000f), now);
                        held = (KartKeys)numbers[1];
                        state = play.Over(state, held, true, 0.016f);
                    }
                    else
                    {
                        if (recorded) kc_step_events(physics.Handle, numbers, numbers.Length / 2);
                        else
                        {
                            for (int i = 0; i < numbers.Length; i += 2)
                                if (numbers[i] == 11) { if (numbers[i + 1] != 0) physics.Rescue(); }
                                else held = numbers[i + 1] != 0 ? held | Key(numbers[i]) : held & ~Key(numbers[i]);
                            physics.Step(held);
                        }
                        (heard, state) = (SoundState.Of(physics.Handle), play.Over(physics.State, held, false, 0.016f));
                    }
                    sounds.Tick(now, physics.Handle, heard, state, 0.016f, physics.Track);
                    ear.SetPositionAndRotation(state.position, Quaternion.LookRotation(state.forward, Vector3.up));
                    sounds.Show(ear);
                    Write(sounds, heard, state);
                }
            log = null;
            UnityEngine.Object.Destroy(ear.gameObject);
            await Awaitable.NextFrameAsync();
        }

        /// <summary>Does the game open every file, and how long is it then?</summary>
        static async Awaitable Clips(string file, string address)
        {
            using var output = new StreamWriter(file);
            foreach (var entry in Content.DevSoundPacks)
            {
                var pack = await Content.Get("sounds", entry, address);
                if (!(pack.Document.sounds?.Length > 0)) continue;
                foreach (var clip in await ItemSounds.Open(pack, false))
                {
                    if (!clip) { output.WriteLine($"{entry.id}|?"); continue; }
                    var samples = new float[clip.samples * clip.channels];
                    clip.GetData(samples, 0);
                    // As the web's decoder of the motors writes them: whole 16 bit steps.
                    uint sum = 2166136261;
                    foreach (float sample in samples) sum = unchecked((sum ^ (uint)Mathf.RoundToInt(sample * 32768)) * 16777619);
                    output.WriteLine($"{entry.id}|{clip.name}|{clip.samples}|{clip.channels}|{clip.frequency}|{Number(samples.Max(Mathf.Abs))}|{sum}");
                    if (Path.GetFileName(clip.name) == "motor.ogg") File.WriteAllBytes(Path.Combine(Path.GetDirectoryName(file), entry.id + ".pcm"), samples.SelectMany(BitConverter.GetBytes).ToArray());
                    UnityEngine.Object.Destroy(clip);
                }
            }
        }

        /// <summary>What a tone of level 0.5 makes at both sides of the loudspeaker: one of one channel, then one that is only left, one that is only right.</summary>
        static async Awaitable Levels(string file)
        {
            using var output = new StreamWriter(file);
            using var voices = new Voices();
            await Awaitable.WaitForSecondsAsync(1);
            Loud(1);
            for (int kind = 0; kind < 3; kind++)
            {
                int channels = kind == 0 ? 1 : 2;
                var samples = new float[48000 * channels];
                for (int i = 0; i < 48000; i++) samples[i * channels + (kind == 2 ? 1 : 0)] = 0.5f * Mathf.Sin(i * 2 * Mathf.PI * 440 / 48000);
                var clip = AudioClip.Create("tone", 48000, channels, 48000, false);
                clip.SetData(samples, 0);
                using var sound = new Sound(clip);
                foreach (float? pan in new float?[] { -1, -0.75f, -0.5f, -0.25f, 0, 0.25f, 0.5f, 0.75f, 1, null })
                {
                    var voice = voices.Play(sound, true, 0.5f, 1, pan);
                    voices.Show();
                    for (float end = Time.realtimeSinceStartup + 0.4f; Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
                    float Level(int channel) { var heard = new float[4096]; AudioListener.GetOutputData(heard, channel); return Mathf.Sqrt(heard.Sum(one => one * one) / heard.Length * 2) / 0.25f; }
                    output.WriteLine($"{kind} {(pan is { } at ? Number(at, "0.00") : "-")} {Number(Level(0), "0.0000")} {Number(Level(1), "0.0000")}");
                    voices.Stop(ref voice);
                }
            }
        }
    }

    sealed class DevRecorder : MonoBehaviour
    {
        public string File;
        readonly List<float[]> pieces = new();
        int channels, rate;

        void Awake() => rate = AudioSettings.outputSampleRate;
        void OnAudioFilterRead(float[] data, int channels) { this.channels = channels; lock (pieces) pieces.Add((float[])data.Clone()); }

        void OnApplicationQuit()
        {
            lock (pieces)
            {
                int bytes = pieces.Sum(piece => piece.Length) * 4;
                using var output = new BinaryWriter(System.IO.File.Create(File));
                output.Write("RIFF".ToCharArray()); output.Write(36 + bytes); output.Write("WAVEfmt ".ToCharArray()); output.Write(16);
                output.Write((short)3); output.Write((short)channels); output.Write(rate); output.Write(rate * channels * 4); output.Write((short)(channels * 4)); output.Write((short)32);
                output.Write("data".ToCharArray()); output.Write(bytes);
                foreach (var piece in pieces) foreach (float sample in piece) output.Write(sample);
            }
        }
    }
}
#endif
