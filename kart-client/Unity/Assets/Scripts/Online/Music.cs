using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649  // filled in from music/songs.json (tools/music.py)
    /// <summary>A song; unlike the packs it lies on the server as the sound file it is.</summary>
    public sealed class SongEntry : PackEntry { public string title; }
#pragma warning restore 0649

    public static partial class Content
    {
        sealed class SongList { public SongEntry[] songs; public Dictionary<string, string[]> themes; public Dictionary<string, string> tracks, choices, pages, voices, names; }

        static SongList music;
        static Dictionary<string, SongEntry> songs;

        /// <summary>The list may be missing: the game is silent then.</summary>
        static async Awaitable OpenMusic()
        {
            try
            {
                music = JsonConvert.DeserializeObject<SongList>(Encoding.UTF8.GetString(await GamePack.Read("music/songs.json")));
                songs = music.songs.ToDictionary(song => song.id);
            }
            catch (Exception missing) when (missing is IOException or JsonException) { Debug.LogWarning($"no music: {missing.Message}"); }
        }

        internal static bool PageSong(SongEntry song) => music?.pages.ContainsValue(song.id) == true;
        internal static IEnumerable<PackEntry> Songs => songs?.Values ?? Enumerable.Empty<PackEntry>();
        /// <summary>Those that can be chosen as 主界面音乐, by their names in that list.</summary>
        internal static IEnumerable<string> SongChoices => music?.choices.Keys ?? Enumerable.Empty<string>();
        internal static SongEntry SongOf(string page, string choice = "") =>
            music != null && songs.TryGetValue(music.choices.GetValueOrDefault(choice) ?? music.pages[page], out var song) ? song : null;
        /// <summary>By the folder and name of its file in the original, as myroom.json calls it.</summary>
        internal static SongEntry SongNamed(string name) => songs != null && songs.TryGetValue(music.names?.GetValueOrDefault(name) ?? name, out var song) ? song : null;
        internal static SongEntry[] SongsOn(string track) =>
            music != null && music.tracks.TryGetValue(track, out string theme) ? music.themes[theme].Select(id => songs[id]).ToArray() : Array.Empty<SongEntry>();

        /// <summary>What a character says with an expression, null when it has nothing to say.</summary>
        static SongEntry VoiceOf(int character, int motion)
        {
            if (music?.voices == null || !music.voices.TryGetValue($"{character}-{motion}", out string row)) return null;
            var part = row.Split(' ');
            return new SongEntry { id = "voice-" + part[1], hash = part[1], bytes = int.Parse(part[0]) };
        }

        /// <summary>Lets a driver in a room speak (multiplayer/lobby-emotion-audio.ts), as soon as the sound is there.</summary>
        internal static async void Speak(int character, int motion, string server)
        {
            if (!PageSounds.On || VoiceOf(character, motion) is not { } voice) return;
            try
            {
                var clip = ItemSounds.Wide(await Open(voice, server, false), true);
                Mixed.Once(voice.id, clip);
                UnityEngine.Object.Destroy(clip, clip.length + 2);
            }
            catch (Exception missing) when (missing is IOException or UnauthorizedAccessException) { Debug.LogWarning($"no {voice.id}: {missing.Message}"); }
        }

        /// <summary>
        /// A song that stays packed in memory and is decoded while it plays, so that only one source at a time can play this clip;
        /// it comes from the server when it is not here. A short one is decoded at once.
        /// </summary>
        internal static async Awaitable<AudioClip> Open(SongEntry song, string server, bool packed = true)
        {
            await Bring("music", song);
            string place = Cached(song);
            using var request = UnityWebRequestMultimedia.GetAudioClip(place.Contains("://") ? place : new Uri(place).AbsoluteUri, AudioType.OGGVORBIS);
            ((DownloadHandlerAudioClip)request.downloadHandler).streamAudio = packed;
            await request.SendWebRequest();
            if (request.result != UnityWebRequest.Result.Success) throw new IOException($"{song.id}: {request.error}");
            var clip = DownloadHandlerAudioClip.GetContent(request);
            clip.name = song.id;
            return clip;
        }
    }

    /// <summary>
    /// The one song that plays, whatever page or race it is of: a new one comes in while the one before goes out, as in the web client's
    /// timeattack/race-bgm-playback.ts. A song that is late starts when it is there, unless another was asked for meanwhile.
    /// </summary>
    sealed partial class Music : MonoBehaviour
    {
        const float Step = 0.1f;
        const int Steps = 16;

        /// <summary>`at`: how far it was in the last picture; `opened`: how often it had to be opened anew.</summary>
        sealed class Playing { public SongEntry song; public AudioSource source; public float volume = 1, at; public int opened; }

        static Music one;
        static Music One => one ? one : one = new GameObject("Music").AddComponent<Music>();

        /// <summary>Those that can start at once, null while they come. Who starts one takes it out.</summary>
        readonly Dictionary<SongEntry, AudioClip> clips = new();
        Playing current, retiring;
        SongEntry asked, next, house;
        string server, theme;
        int step = -1;
        float stepAt;

        /// <summary>What was played and how loud, for DevSound.</summary>
        internal static Action<string, string, float> Told;

        /// <summary>The songs of the pages are opened as soon as somebody may enter; the server is where the others come from.</summary>
        public static void Open(string server)
        {
            One.server = server;
            MyRoomBook.Sings = House;
            foreach (string page in new[] { "ready", "garage", "win", "lose" }) One.Fetch(Content.SongOf(page));
        }

        const string PhoneMusicKey = "phoneLobbySong";
        internal static string PhoneChoice
        {
            get
            {
                string title = PlayerPrefs.GetString(PhoneMusicKey, "");
                return title != "" && Content.SongChoices.Contains(title) ? title : "";
            }
            set
            {
                if (value == "") PlayerPrefs.DeleteKey(PhoneMusicKey);
                else PlayerPrefs.SetString(PhoneMusicKey, value);
                PlayerPrefs.Save();
            }
        }
        internal static void PreviewPhone(string choice) => One.Ask(Content.SongOf("ready", choice));
        public static void Ready() => One.Ask(Content.SongOf("ready", WebUi.Wanted ? "" : PhoneChoice));
        public static void Garage() => One.Ask(Content.SongOf("garage"));
        public static void Lobby()
        {
            foreach (string page in new[] { "room", "finish", "podium" }) One.Fetch(Content.SongOf(page));
            One.Ask(Content.SongOf("lobby", WebUi.Wanted ? GameOptions.Current.music : PhoneChoice));
        }
        public static void Room() => One.Ask(Content.SongOf("room"));
        /// <summary>A player's room sings; with null it is left, and what plays on the home page comes back (myroom/my-room-music.ts).</summary>
        static void House(string song)
        {
            var left = One.house;
            One.house = song == null ? null : Content.SongNamed(song);
            if (song != null) One.Ask(One.house);
            else if (left != null && (One.asked ?? One.current?.song) == left) Ready();
        }
        public static void Podium() => One.Ask(Content.SongOf("podium"), false, false);
        public static void Result(bool won) => One.Change(Content.SongOf(won ? "win" : "lose"), false, false);
        /// <summary>The own finish in a race with others.</summary>
        public static void Finish(bool first) => One.Change(Content.SongOf(first ? "win" : "finish"), false, false);

        public static void Silence()
        {
            One.asked = null;
            One.EndFade();
            One.Stop(ref One.retiring);
            One.Stop(ref One.current);
        }

        /// <summary>Chooses the song of the next race on this track, so that it can come while the race is loaded.</summary>
        public static void Prepare(string track) => One.Choose(track);

        /// <summary>A race begins, again with any of its theme's songs. Returns the song's title.</summary>
        public static string Race(string track)
        {
            One.Choose(track);
            var song = One.next;
            One.Change(song, true, true);
            One.next = null;
            One.Choose(track);
            return song?.title ?? "";
        }

        void Choose(string track)
        {
            var choice = Content.SongsOn(track);
            if (choice.Contains(next)) return;
            next = choice.Length > 0 ? choice[UnityEngine.Random.Range(0, choice.Length)] : null;
            Fetch(next);
        }

        async void Fetch(SongEntry song)
        {
            if (song == null || clips.ContainsKey(song)) return;
            clips[song] = null;
            try { clips[song] = await Content.Open(song, server); }
            catch (Exception missing) when (missing is IOException or UnauthorizedAccessException)
            {
                Debug.LogWarning($"no song {song.id}: {missing.Message}");
                clips.Remove(song);
                if (asked == song) asked = null;
            }
            if (asked == song) Begin(song, late.loop, late.fade);
        }

        (bool loop, bool fade) late;

        /// <summary>Goes on when it plays already.</summary>
        void Ask(SongEntry song, bool loop = true, bool fade = true)
        {
            if (song != null && current?.song == song) asked = null;  // another one that is not there yet is not wanted any more
            else if (asked != song) Change(song, loop, fade);
        }

        void Change(SongEntry song, bool loop, bool fade)
        {
            asked = null;
            if (song == null) return;
            if (clips.TryGetValue(song, out var clip) && clip) { Begin(song, loop, fade); return; }
            (asked, late) = (song, (loop, fade));
            Fetch(song);
        }

        void Begin(SongEntry song, bool loop, bool fade)
        {
            asked = null;
            EndFade();
            Stop(ref retiring);
            if (fade) retiring = current; else Stop(ref current);
            var source = gameObject.AddComponent<AudioSource>();
            (source.clip, source.loop, source.playOnAwake, source.ignoreListenerPause, source.priority) = (clips[song], loop, false, true, 0);
            clips.Remove(song);
            current = new Playing { song = song, source = source, volume = fade ? 0 : 1 };
            source.volume = SoundMix.BgmAt(current.volume);
            source.Play();
            Told?.Invoke("start", song.id, loop ? 1 : 0);
            if (fade) (step, stepAt) = (0, Time.unscaledTime + Step);
            if (Content.PageSong(song)) Fetch(song);
            foreach (var old in clips.Where(pair => pair.Value && !Content.PageSong(pair.Key) && pair.Key != next).ToArray()) { Destroy(old.Value); clips.Remove(old.Key); }
        }

        void Stop(ref Playing playing)
        {
            if (playing == null) return;
            if (playing.source.isPlaying) Told?.Invoke("stop", playing.song.id, 0);
            Destroy(playing.source.clip);
            Destroy(playing.source);
            playing = null;
        }

        void EndFade()
        {
            step = -1;
            if (current != null) current.volume = 1;
            if (retiring != null) retiring.volume = 1;
        }

        void Awake() => AudioSettings.OnAudioConfigurationChanged += GoOn;
        void OnDestroy() => AudioSettings.OnAudioConfigurationChanged -= GoOn;

        /// <summary>With another loudspeaker Unity stops all sounds, and the opened songs are of no more use; the web's go on.</summary>
        void GoOn(bool device)
        {
            foreach (var (song, clip) in clips.ToArray())
            {
                if (!clip) continue;
                Destroy(clip);
                clips.Remove(song);
                Fetch(song);
            }
            GoOn(current);
            GoOn(retiring);
        }

        async void GoOn(Playing playing)
        {
            if (playing == null) return;
            int opened = ++playing.opened;
            AudioClip clip;
            try { clip = await Content.Open(playing.song, server); }
            catch (Exception missing) when (missing is IOException or UnauthorizedAccessException) { Debug.LogWarning($"no song {playing.song.id}: {missing.Message}"); return; }
            var source = playing.source;
            if (!source || playing.opened != opened) { Destroy(clip); return; }
            Destroy(source.clip);
            source.clip = clip;
            if (!source.loop && playing.at > clip.length - 0.1f) return;  // it had ended
            source.Play();
            source.time = Mathf.Min(playing.at, clip.length - 0.1f);
        }

        void Update()
        {
            if (step >= 0 && Time.unscaledTime >= stepAt)
            {
                do stepAt += Step; while (stepAt <= Time.unscaledTime);
                if (step == Steps) { Stop(ref retiring); EndFade(); }
                else
                {
                    current.volume = step / (float)Steps;
                    if (retiring != null) retiring.volume = (Steps - 1 - step) / (float)Steps;
                    step++;
                }
            }
            foreach (var playing in new[] { current, retiring })
            {
                if (playing == null) continue;
                if (playing.source.isPlaying) playing.at = playing.source.time;
                float volume = SoundMix.BgmAt(playing.volume);
                if (playing.source.volume == volume) continue;
                playing.source.volume = volume;
                Told?.Invoke("gain", playing.song.id, volume);
            }
        }

        /// <summary>The songs do not go on behind another app.</summary>
        void OnApplicationPause(bool away)
        {
            if (!Application.isMobilePlatform) return;
            foreach (var playing in new[] { current, retiring }) if (playing != null) { if (away) playing.source.Pause(); else playing.source.UnPause(); }
        }
    }
}
