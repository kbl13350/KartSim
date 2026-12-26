using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What the radio of 卡丁城 needs: songs one after another.</summary>
    sealed partial class Music
    {
        /// <summary>Waits until a song can start at once; false when it cannot be had.</summary>
        internal static async Awaitable<bool> Bring(SongEntry song)
        {
            One.Fetch(song);
            while (one && one.clips.TryGetValue(song, out var clip) && !clip) await Awaitable.NextFrameAsync();
            return one && one.clips.ContainsKey(song);
        }
        /// <summary>To its end and no further.</summary>
        internal static void Once(SongEntry song) => One.Change(song, false, true);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static string DevNow => one && one.current != null ? one.current.song.id + (one.current.source.isPlaying ? "" : " (ended)") : "nothing";
#endif
        internal static bool Has(SongEntry song) => One.current?.song == song;
        /// <summary>It was begun and has come to its end.</summary>
        internal static bool Ended(SongEntry song) => Has(song) && !One.current.source.isPlaying;
    }

    /// <summary>The radio of 卡丁城 (city-radio.ts): the songs of 光线飞车, in the place of the city's own music while it is on.</summary>
    sealed class CityRadio
    {
        public sealed class Song { public string file, title, singer; public SongEntry entry; }
        sealed class Kept { public bool on = true, shuffle = true; public string song; }

        const string Key = "city.radio";
        const int Failures = 3;

        readonly City city;
        readonly Kept kept;
        readonly System.Random dice = new();
        int[] order;
        int at, ticket, failures;
        SongEntry playing;
        bool gone;

        public Song[] Songs { get; }
        public bool On { get; private set; }
        public bool Shuffled { get; private set; }
        public bool Loading { get; private set; }
        public int Index => order[at];
        public string Words => !On ? "收音机已关闭 · 正在放城市音乐" : Loading ? "正在调频…" : "正在播放";

        public CityRadio(City city)
        {
            this.city = city;
            Songs = CityData.Songs.ToObject<Song[]>();
            foreach (var song in Songs) song.entry = Content.SongNamed("radio-" + song.file);
            try { kept = JsonConvert.DeserializeObject<Kept>(PlayerPrefs.GetString(Key)); }
            catch (JsonException) { }  // it begins anew
            kept ??= new Kept();
            (On, Shuffled) = (kept.on, kept.shuffle);
            int last = Array.FindIndex(Songs, song => song.file == kept.song);
            // In any order each stay begins with another song; else it goes on where it was.
            Deal(Shuffled || last < 0 ? dice.Next(Songs.Length) : last);
        }

        // ---- the order

        int[] Mixed()
        {
            var all = Enumerable.Range(0, Songs.Length).ToArray();
            for (int i = all.Length - 1; i > 0; i--) { int j = dice.Next(i + 1); (all[i], all[j]) = (all[j], all[i]); }
            return all;
        }

        void Deal(int first) => (order, at) = Shuffled ? (Mixed().Where(one => one != first).Prepend(first).ToArray(), 0) : (Enumerable.Range(0, Songs.Length).ToArray(), first);

        void Step()
        {
            if (at + 1 < order.Length) at++;
            else if (!Shuffled) at = 0;
            else
            {
                int last = Index;
                (order, at) = (Mixed(), 0);
                // The song that just ended does not begin the next round.
                if (order[0] == last) (order[0], order[1]) = (order[1], order[0]);
            }
        }

        // ---- what can be pressed

        public void Next() { Step(); Tune(); }
        public void Previous() { at = (at + order.Length - 1) % order.Length; Tune(); }
        public void Select(int song)
        {
            if (Shuffled) Deal(song); else at = song;
            Tune();
        }
        public void Toggle() { if (On) TurnOff(); else Tune(); }
        public void Shuffle(bool on)
        {
            if (on == Shuffled) return;
            int now = Index;
            Shuffled = on;
            Deal(now);
            Keep();
        }

        void Tune() { (failures, On) = (0, true); Keep(); Play(); }

        void TurnOff()
        {
            (On, Loading, playing) = (false, false, null);
            ticket++;
            Keep();
            Music.Race(CityData.Track);
        }

        // ---- the songs

        /// <summary>The music of the city begins.</summary>
        public void Begin() { if (On) Play(); else Music.Race(CityData.Track); }

        /// <summary>The same after another part of the game may have had music of its own.</summary>
        public void Resume()
        {
            if (Loading || (On ? playing != null && Music.Has(playing) : Array.Exists(Content.SongsOn(CityData.Track), Music.Has))) return;
            Begin();
        }

        async void Play()
        {
            int mine = ++ticket;
            Loading = true;
            var song = Songs[Index];
            bool here = song.entry != null && await Music.Bring(song.entry);
            if (mine != ticket || gone) return;
            if (here)
            {
                Music.Once(playing = song.entry);
                (Loading, failures) = (false, 0);
                Keep();
                if (city.Window != "radio") city.Toast($"♪ {song.title} — {song.singer}");
                if (at + 1 < order.Length || !Shuffled) Bring(Songs[order[(at + 1) % order.Length]].entry);
                return;
            }
            Loading = false;
            if (++failures >= Failures)
            {
                failures = 0;
                city.Notice("收音机没有信号：歌曲文件下载失败，换回城市音乐。");
                TurnOff();
                return;
            }
            await Awaitable.WaitForSecondsAsync(0.3f);
            if (mine != ticket || gone) return;
            Step();
            Play();
        }

        /// <summary>The next one comes meanwhile.</summary>
        static async void Bring(SongEntry song) { if (song != null) await Music.Bring(song); }

        public void Frame()
        {
            if (!On || Loading || playing == null || !Music.Ended(playing)) return;
            playing = null;
            Step();
            Play();
        }

        void Keep()
        {
            (kept.on, kept.shuffle, kept.song) = (On, Shuffled, Songs[Index].file);
            PlayerPrefs.SetString(Key, JsonConvert.SerializeObject(kept));
        }

        public void Dispose() { gone = true; ticket++; }
    }

    sealed partial class City
    {
        CityRadio radio;
        internal CityRadio Radio => radio;
        internal void Toast(string text) => face?.Toast(text);
    }
}
