using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
    /// <summary>The sounds of the items, by their numbers in the plan; kept from race to race.</summary>
    static class ItemSounds
    {
        static PackSounds held;
        public static bool Here => held != null;
        /// <summary>`wide`: for one that is laid to no side.</summary>
        public static AudioClip Clip(int number, bool wide = false) =>
            held == null || number <= 0 || number > held.clips.Length ? null : wide ? held.Wide(number - 1) : held.clips[number - 1];

        public static async Awaitable Load(PackData pack)
        {
            var sounds = new PackSounds(pack);
            await sounds.Open();
            held = sounds;
        }

        /// <summary>Unity plays a sound of one channel 3 dB lower than the web client does where no panner is. `instead`: the given one is of no more use.</summary>
        public static AudioClip Wide(AudioClip clip, bool instead = false)
        {
            if (!clip || clip.channels != 1) return clip;
            float[] one = new float[clip.samples], two = new float[clip.samples * 2];
            clip.GetData(one, 0);
            for (int i = 0; i < two.Length; i++) two[i] = one[i / 2];
            var wide = AudioClip.Create(clip.name, clip.samples, 2, clip.frequency, false);
            wide.SetData(two, 0);
            if (instead) Object.Destroy(clip);
            return wide;
        }

        /// <summary>The sounds of any pack. Unity opens sound files only by an address, so they are laid down for a moment. `packed`: they are unpacked while they play.</summary>
        public static async Awaitable<AudioClip[]> Open(PackData pack, bool packed = true)
        {
            var sounds = pack.Document.sounds;
            var opened = new AudioClip[sounds.Length];
            string folder = Path.Combine(Application.temporaryCachePath, "sounds-" + System.Guid.NewGuid());  // other windows of the game have theirs
            Directory.CreateDirectory(folder);
            var requests = new List<UnityWebRequest>();
            for (int i = 0; i < sounds.Length; i++)
            {
                string path = Path.Combine(folder, i + (sounds[i].ogg ? ".ogg" : ".wav"));
                File.WriteAllBytes(path, pack.Bytes(sounds[i].data).ToArray());
                var request = UnityWebRequestMultimedia.GetAudioClip("file://" + path, sounds[i].ogg ? AudioType.OGGVORBIS : AudioType.WAV);
                ((DownloadHandlerAudioClip)request.downloadHandler).compressed = packed && sounds[i].ogg;
                request.SendWebRequest();
                requests.Add(request);
            }
            for (int i = 0; i < requests.Count; i++)
            {
                using var request = requests[i];
                while (!request.isDone) await Awaitable.NextFrameAsync();
                if (request.result == UnityWebRequest.Result.Success) opened[i] = DownloadHandlerAudioClip.GetContent(request);
                if (!opened[i]) Debug.LogWarning($"{sounds[i].path}: {request.error}");
                else opened[i].name = sounds[i].path;
            }
            Directory.Delete(folder, true);
            return opened;
        }
    }

    /// <summary>The opened sounds of a pack. Another loudspeaker takes away whatever is open, so they are opened anew into the same places.</summary>
    sealed class PackSounds : System.IDisposable
    {
        readonly PackData pack;
        readonly AudioClip[] wides;
        bool over;
        public readonly AudioClip[] clips;

        public PackSounds(PackData pack)
        {
            this.pack = pack;
            (clips, wides) = (new AudioClip[pack.Document.sounds?.Length ?? 0], new AudioClip[pack.Document.sounds?.Length ?? 0]);
            if (clips.Length > 0) AudioSettings.OnAudioConfigurationChanged += Again;
        }

        public AudioClip Wide(int number) => wides[number] ? wides[number] : wides[number] = ItemSounds.Wide(clips[number]);

        public async Awaitable Open()
        {
            if (clips.Length == 0) return;
            var opened = await ItemSounds.Open(pack);
            Clear();
            opened.CopyTo(clips, 0);
            if (over) Clear();
        }

        async void Again(bool device)
        {
            Clear();
            try { await Open(); }
            catch (System.Exception error) when (error is IOException or System.UnauthorizedAccessException) { Debug.LogWarning($"sounds are gone: {error.Message}"); }
        }

        void Clear()
        {
            foreach (var set in new[] { clips, wides })
                for (int i = 0; i < set.Length; i++) { Object.Destroy(set[i]); set[i] = null; }
        }

        public void Dispose()
        {
            over = true;
            AudioSettings.OnAudioConfigurationChanged -= Again;
            Clear();
        }
    }

    /// <summary>One sound that goes with the player's settings while it plays.</summary>
    sealed class Mixed : MonoBehaviour
    {
        /// <summary>Its own, without the settings.</summary>
        public float volume = 1;
        AudioSource source;
        public static AudioSource New(string name, Transform parent = null)
        {
            var mixed = new GameObject(name).AddComponent<Mixed>();
            mixed.transform.SetParent(parent, false);
            (mixed.source = mixed.gameObject.AddComponent<AudioSource>()).playOnAwake = false;
            Set(mixed.source, 1);
            return mixed.source;
        }
        /// <summary>For DevSound.</summary>
        internal static System.Action<AudioClip> Told;

        public static void Once(string name, AudioClip clip)
        {
            var source = New(name);
            source.clip = clip;
            source.Play();
            Destroy(source.gameObject, clip.length + 1);
            Told?.Invoke(clip);
        }

        public static void Set(AudioSource source, float volume)
        {
            source.GetComponent<Mixed>().volume = volume;
            source.volume = SoundMix.FxAt(volume);
        }
        void Update() { if (source.isPlaying) source.volume = SoundMix.FxAt(volume); }
    }

    /// <summary>Plays them: so many at once, the oldest gives way (item-fx-assets.ts FxSoundBank).</summary>
    sealed class ItemPlayer
    {
        readonly Transform root = new GameObject("Item sounds").transform;
        readonly List<AudioSource> playing = new(), free = new();
        readonly int most;

        public ItemPlayer(int most) => this.most = most;

        public int Count => playing.Count;

        public AudioSource Play(AudioClip clip, float volume, float pan, bool loop)
        {
            Collect();
            if (playing.Count >= most && playing.Find(one => !one.loop) is { } oldest) Stop(oldest);
            AudioSource source;
            if (free.Count > 0) { source = free[^1]; free.RemoveAt(free.Count - 1); }
            else source = Mixed.New("Sound", root);
            (source.clip, source.panStereo, source.loop) = (clip, Side(pan), loop);
            Mixed.Set(source, volume);
            source.Play();
            playing.Add(source);
            return source;
        }

        /// <summary>The web lays a sound to the side by an angle, Unity by the share of the power.</summary>
        public static float Side(float pan) => Mathf.Sin(pan * Mathf.PI / 2);

        /// <summary>What has ended is free again; nothing has while the whole game is paused.</summary>
        public void Collect()
        {
            if (AudioListener.pause) return;
            for (int i = playing.Count - 1; i >= 0; i--) if (!playing[i].isPlaying && !playing[i].loop) Stop(playing[i]);
        }

        public bool Plays(AudioSource source) => playing.Contains(source);

        public void Stop(AudioSource source)
        {
            if (!playing.Remove(source)) return;
            source.Stop();
            source.clip = null;
            free.Add(source);
        }

        public void StopAll() { while (playing.Count > 0) Stop(playing[^1]); }
        public void Dispose() { if (root) Object.Destroy(root.gameObject); }
    }
}
