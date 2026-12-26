using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// A sound file in the forms that are played. Unity plays a file of one channel 3 dB lower than the web client does, but for one that is laid to
    /// a side: so without a side it gets two channels, and with one each channel is a sound of its own.
    /// </summary>
    sealed class Sound : IDisposable
    {
        readonly AudioClip file;
        AudioClip wide, left, right;

        public Sound(AudioClip file) => this.file = file;

        public string Name => file.name;
        public double Ms => file.samples * 1000.0 / file.frequency;
        public AudioClip Wide => wide ??= file.channels == 2 ? file : Made(2, 0);
        public AudioClip Left => left ??= file.channels == 1 ? file : Made(1, 0);
        /// <summary>None in a file of one channel.</summary>
        public AudioClip Right => file.channels == 1 ? null : right ??= Made(1, 1);

        AudioClip Made(int channels, int from)
        {
            float[] all = new float[file.samples * file.channels], some = new float[file.samples * channels];
            file.GetData(all, 0);
            for (int i = 0; i < some.Length; i++) some[i] = all[i / channels * file.channels + from];
            var made = AudioClip.Create(file.name, file.samples, channels, file.frequency, false);
            made.SetData(some, 0);
            return made;
        }

        public void Dispose() { foreach (var clip in new[] { wide, left, right, file }) if (clip) UnityEngine.Object.Destroy(clip); }
    }

    /// <summary>One sound that was begun, as the web's AudioBufferSourceNode with its GainNode and StereoPannerNode.</summary>
    sealed class Voice
    {
        /// <summary>None until the picture after it was begun. `right`: the right channel of a file of two that is laid to a side.</summary>
        public AudioSource source, right;
        public Sound sound;
        /// <summary>On the clock of <see cref="Voices"/>; a loop has no end.</summary>
        public double begun, end;
        public float volume, rate;
        public float? pan;
        public bool stopped;
        float? gain;

        /// <summary>The volume with the player's on top. One too small for the law, but not 0, leaves the gain as it was, in the web too: at first that without the player's, or a full 1.</summary>
        public float Gain
        {
            get
            {
                float now = SoundMix.FxAt(volume);
                gain ??= SoundMix.Law(volume) is > 0 and var alone ? alone : 1;
                if (now > 0 || volume == 0 || SoundMix.Fx == 0) gain = now;
                return gain.Value;
            }
        }
    }

    /// <summary>
    /// Plays the sounds of a race. Whether one still plays is asked of the race's clock, not of the loudspeaker: what follows from it is then the
    /// same at every frame rate. The loudspeaker follows once a picture: when a race with others makes up for the time the program stood still, what
    /// was over meanwhile is not heard any more, and what still plays is heard from where it is by now.
    /// The volumes are the web's own; the player's come on top (SoundMix), in every picture.
    /// </summary>
    sealed class Voices : IDisposable
    {
        /// <summary>A sound that comes later than this many ms to the loudspeaker has been going on without it; one that is still heard so long after its end had stood still.</summary>
        const double Late = 100, Left = 1000;
        readonly Transform root = new GameObject("Race sounds").transform;
        readonly List<Voice> playing = new();
        readonly List<AudioSource> free = new();
        /// <summary>The race's clock in ms.</summary>
        public double Now;

        public Voice Play(Sound sound, bool loop = false, float volume = 1, float rate = 1, float? pan = null)
        {
            if (sound == null) return null;
            var voice = new Voice { sound = sound, volume = volume, rate = rate, pan = pan, begun = Now, end = loop ? double.PositiveInfinity : Now + sound.Ms };
            _ = voice.Gain;  // the later ones go by the first
            playing.Add(voice);
            return voice;
        }

        void Begin(Voice voice)
        {
            bool loop = double.IsPositiveInfinity(voice.end), late = !loop && Now - voice.begun > Late;
            AudioSource Of(AudioClip clip)
            {
                var source = Source(clip, loop);
                if (late) source.timeSamples = (int)((Now - voice.begun) / 1000 * clip.frequency);
                return source;
            }
            voice.source = Of(voice.pan == null ? voice.sound.Wide : voice.sound.Left);
            if (voice.pan != null && voice.sound.Right is { } right) voice.right = Of(right);
            Set(voice);
            voice.source.Play();
            if (voice.right) voice.right.Play();
        }

        AudioSource Source(AudioClip clip, bool loop)
        {
            AudioSource source;
            if (free.Count > 0) { source = free[^1]; free.RemoveAt(free.Count - 1); }
            else
            {
                source = new GameObject("Voice").AddComponent<AudioSource>();
                source.transform.SetParent(root, false);
                source.playOnAwake = false;
            }
            (source.clip, source.loop) = (clip, loop);
            return source;
        }

        public bool Plays(Voice voice) => voice is { stopped: false } && Now < voice.end;

        public void Stop(ref Voice voice)
        {
            if (voice != null) Stop(voice);
            voice = null;
        }

        public void Stop(List<Voice> voices)
        {
            foreach (var voice in voices) Stop(voice);
            voices.Clear();
        }

        /// <summary>Adds a sound to those of its kind, of which several may play at once.</summary>
        public void Add(List<Voice> voices, Sound sound, float volume = 1)
        {
            voices.RemoveAll(voice => !Plays(voice));
            if (Play(sound, volume: volume) is { } voice) voices.Add(voice);
        }

        void Stop(Voice voice)
        {
            voice.stopped = true;
            if (playing.Remove(voice)) Free(voice);
        }

        void Free(Voice voice)
        {
            foreach (var source in new[] { voice.source, voice.right })
            {
                if (!source) continue;
                source.Stop();
                source.clip = null;
                free.Add(source);
            }
        }

        public void StopAll() { while (playing.Count > 0) Stop(playing[^1]); }

        /// <summary>Once a picture: what was begun is heard, with the new volumes, the player's among them, and what has ended is free again.</summary>
        public void Show()
        {
            for (int i = playing.Count - 1; i >= 0; i--)
            {
                var voice = playing[i];
                if (!Plays(voice) && (!voice.source || !AudioListener.pause && (!voice.source.isPlaying || Now > voice.end + Left))) { playing.RemoveAt(i); Free(voice); }
                else if (!voice.source) Begin(voice);
                else Set(voice);
            }
        }

        static void Set(Voice voice)
        {
            float volume = voice.Gain, pan = voice.pan ?? 0;
            if (voice.pan is null || !voice.right) Set(voice.source, voice, volume, pan);
            else
            {
                // The web's panner takes the channel of the far side over to the near one and leaves that where it is.
                Set(voice.source, voice, volume, pan <= 0 ? -1 : 2 * pan - 1);
                Set(voice.right, voice, volume, pan <= 0 ? 2 * pan + 1 : 1);
            }
        }

        /// <summary>The web lays a sound to the side by an angle, Unity by the share of the power.</summary>
        static void Set(AudioSource source, Voice voice, float volume, float pan) =>
            (source.volume, source.pitch, source.panStereo) = (volume, voice.rate, Mathf.Sin(pan * Mathf.PI / 2));

        public void Dispose()
        {
            StopAll();
            if (root) UnityEngine.Object.Destroy(root.gameObject);
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal IEnumerable<Voice> DevPlaying => playing.FindAll(Plays);
#endif
    }
}
