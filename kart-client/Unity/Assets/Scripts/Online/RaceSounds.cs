using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// What is heard in a race beside the music and the items: the own kart, the countdown and the laps, the warning on the way back, the wake of
    /// others, the rain that ends and what stands beside the track. Everything in it moves on the race's clock, told with each tick.
    /// </summary>
    sealed class RaceSounds : IDisposable
    {
        const double ShowMs = 1000, HideMs = 300, BeepMs = 1000, AroundMs = 100;
        const int Numbers = 10;

        /// <summary>A sound beside the track (vehicle/track-surround-audio.ts).</summary>
        sealed class Place
        {
            public PackPlaceSound source;
            public Vector3 at;
            public Voice voice;
            public bool active;
            public uint triggered, elapsed;
            public int index = -1;
        }

        readonly Voices voices = new();
        readonly RaceClips clips;
        readonly KartVoice kart;
        Place[] around = Array.Empty<Place>(), events = Array.Empty<Place>();
        readonly string[] surfaces;
        readonly List<Voice> cues = new();
        readonly List<Voice> beeps = new();
        Voice changer, rain, wake, push;
        bool running;
        int counted, numbers, section = -1, road = -1, resetPhase;
        string roadName;
        double? deadline, wrongSince, signSince;
        bool backwards;
        uint? aroundAt, eventsAt;

        /// <summary>Its files come by themselves from now on. `pet`: the item of the flying pet that is worn, or 0.</summary>
        public RaceSounds(string kart, int pet, string track, PackDocument scenery, string address)
        {
            clips = new RaceClips(int.Parse(kart), pet, track, address);
            this.kart = new KartVoice(voices, clips, track);
            if (scenery.weather is { rain: true }) surfaces = scenery.surfaces;
        }

        /// <summary>A race waits for this before it begins; it does not take long, whatever the server does.</summary>
        public Awaitable Here() => clips.Here();
        public bool AllHere => clips.AllHere;

        /// <summary>A race begins: its motor idles, nothing of the one before is left. `now`: the race's clock.</summary>
        public void Begin(double now)
        {
            End();
            voices.Now = now;
            (running, counted, numbers, section, resetPhase, deadline, aroundAt, eventsAt) = (true, 4, 0, -1, 0, null, null, null);
            Place[] Stand(PackPlaceSound[] sources) => Array.ConvertAll(sources, source => new Place { source = source, at = new Vector3(-source.at[0], source.at[1], source.at[2]) });
            (around, events) = (Stand(clips.Around), Stand(clips.Events));
            kart.Start();
        }

        /// <summary>One tick, which ended at `now`. `course`: what the track does to the kart.</summary>
        public void Tick(double now, IntPtr physics, in SoundState heard, in KartState state, float seconds, in TrackState course)
        {
            if (!running) return;
            voices.Now = now;
            if (road != heard.road) (road, roadName) = (heard.road, SoundState.RoadName(physics, heard.road));
            var said = heard.events;
            bool Has(RaceEvent one) => (said & one) != 0;
            if (Has(RaceEvent.Three | RaceEvent.Two | RaceEvent.One)) Cue("count_n");
            if (Has(RaceEvent.Go)) Cue("count_go");
            if (Has(RaceEvent.Lap)) Cue("lab_count");
            if (Has(RaceEvent.FinalLap)) Cue("final_lab");
            if (Has(RaceEvent.Reset)) kart.Reset();
            if (Has(RaceEvent.SlotsSwapped) && !voices.Plays(changer)) changer = voices.Play(clips["slot_changer"]);
            if (surfaces != null) Enter(state.section, resetPhase == 1 && course.resetPhase != 1);
            resetPhase = course.resetPhase;
            WrongWay(heard.backwards == 1, heard.backwards >= 0 && !course.Warping);
            kart.Tick(heard, state, roadName, seconds);
            Events(state.position);
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            DevSounds.Note(this, heard, state);
#endif
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal Voices DevVoices => voices;
#endif

        /// <summary>The solo race's countdown, which the physics does not run: 3, 2, 1, 0 at GO.</summary>
        public void Count(int left, double now)
        {
            if (left >= counted) return;
            (counted, voices.Now) = (left, now);
            Cue(left > 0 ? "count_n" : "count_go");
        }

        void Cue(string name) => Cue(clips[name]);
        void Cue(Sound sound) => voices.Add(cues, sound);

        /// <summary>The last ten seconds of a race whose first is home. `end`: when they are over, as first told; null while it does not count.</summary>
        public void TimeLeft(double now, double? end)
        {
            if (end == null || !running) return;
            deadline ??= end;
            voices.Now = now;
            if (now >= deadline || numbers >= Numbers || now < deadline - Numbers * 1000 + numbers * 1000) return;
            numbers++;
            Cue("ro_count");
        }

        /// <summary>The wake of another kart (slipstream-effects.ts): it gathers speed in it, and it has the push.</summary>
        public void Wake(bool gathering, bool pushed)
        {
            if (!running) return;
            if (!gathering) voices.Stop(ref wake); else wake ??= voices.Play(clips["slipStream"], loop: true);
            if (pushed && !voices.Plays(push)) push = voices.Play(clips["draft"]);
        }

        /// <summary>The own flying pet comes back in its puff.</summary>
        public void PetComes() { if (running) Cue(clips.Pet); }

        /// <summary>Under a roof, or put back onto the road there, the rain is heard to end.</summary>
        void Enter(int place, bool again)
        {
            string Of(int at) => at >= 0 && at < surfaces.Length ? surfaces[at] : "";
            var (from, to) = (Of(section), Of(place));
            bool comes = section >= 0 && from != to;
            section = place;
            if (!(comes || again) || to is not ("norain" or "rail, norain")) return;
            voices.Stop(ref rain);
            rain = voices.Play(clips["비소리작아짐"]);
        }

        /// <summary>ui/wrong-way-warning.ts: the sign after a second of it, until 300 ms of the right way; a beep whenever its loop begins.</summary>
        void WrongWay(bool wrong, bool racing)
        {
            double now = voices.Now;
            if (!racing) (backwards, wrongSince) = (false, null);
            else if (wrong == backwards) wrongSince = null;
            else if (now - (wrongSince ??= now) >= (backwards ? HideMs : ShowMs)) (backwards, wrongSince) = (wrong, null);
            if (!backwards) signSince = null;
            else if (signSince == null || now - signSince >= BeepMs)
            {
                signSince = signSince == null ? now : signSince + Math.Floor((now - signSince.Value) / BeepMs) * BeepMs;
                voices.Add(beeps, clips["wrongway"]);
            }
            RaceHud.WrongWayMs = signSince is { } since ? (float)(now - since) : -1;
        }

        // ---- beside the track

        /// <summary>Once a picture, when the camera stands: what it hears, and the player's volumes.</summary>
        public void Show(Transform camera)
        {
            Hear(camera);
            voices.Show();
        }

        void Hear(Transform camera)
        {
            if (!running) return;
            uint now = (uint)(long)voices.Now, past = aroundAt is { } last ? unchecked(now - last) : (uint)AroundMs;
            if (past < AroundMs) return;
            aroundAt = now;
            foreach (var place in around) Around(place, camera.position, camera.right, now, past);
        }

        /// <summary>The player's volumes, also while the race stands still.</summary>
        public void Follow() => voices.Show();

        void Around(Place place, Vector3 ear, Vector3 right, uint now, uint past)
        {
            var source = place.source;
            // Rounded as the web client rounds: from the last bits depends whether something far away is heard at all (Voice.Gain).
            double x = (double)place.at.x - ear.x, y = (double)place.at.y - ear.y, z = (double)place.at.z - ear.z;
            float distance = (float)Math.Sqrt(x * x + y * y + z * z);
            bool scheduled = source.spacing != 0 || source.timeLine.Length > 0, due = false;
            if (source.timeLine.Length > 0)
            {
                place.elapsed += past;
                int index = source.timeLine.Length - 1;
                while (index >= 0 && place.elapsed < source.timeLine[index]) index--;
                due = index >= 0 && index != place.index;
                if (due) place.index = index;
                if (place.elapsed >= source.timeLine[^1] + source.spacing) (place.elapsed, place.index) = (0, -1);
            }
            if (distance > source.minRadius) { place.active = false; voices.Stop(ref place.voice); return; }
            float volume = distance <= source.maxRadius ? source.maxVolume
                : (float)(source.maxVolume - (float)((float)((float)(source.maxVolume - source.minVolume) / (float)(source.minRadius - source.maxRadius)) * (float)(distance - source.maxRadius)));
            float? pan = !source.panning ? null : distance > 0 ? (float)((right.x * x + right.y * y + right.z * z) / distance) : 0;
            if (!voices.Plays(place.voice)) place.voice = null;
            if (place.voice != null) (place.voice.volume, place.voice.pan) = (volume, pan);
            if (clips.Beside(place.source) is not { } sound) return;
            uint interval = (uint)(source.spacing + (source.spacing != 0 && source.timeLine.Length == 0 ? (int)sound.Ms : 0));
            if (place.active && !(scheduled && (unchecked(now - place.triggered) > interval || due))) return;
            voices.Stop(ref place.voice);
            place.voice = voices.Play(sound, !scheduled, volume, 1, pan);
            (place.active, place.triggered) = (true, now);
        }

        /// <summary>The sounds of the track's events, by the kart's distance.</summary>
        void Events(Vector3 ear)
        {
            uint now = (uint)(long)voices.Now;
            if (events.Length == 0 || eventsAt is { } last && unchecked(now - last) < AroundMs) return;
            eventsAt = now;
            foreach (var place in events)
            {
                var source = place.source;
                float x = (float)(place.at.x - ear.x), y = (float)(place.at.y - ear.y), z = (float)(place.at.z - ear.z);
                float distance = (float)Math.Sqrt((float)((float)(x * x) + (float)((float)(y * y) + (float)(z * z))));
                if (distance > source.minRadius) { voices.Stop(ref place.voice); continue; }
                float volume = distance <= source.maxRadius ? source.maxVolume
                    : (float)(source.maxVolume - (float)((float)(source.maxVolume - source.minVolume) * (float)((float)(distance - source.maxRadius) / (float)(source.minRadius - source.maxRadius))));
                if (place.voice != null) place.voice.volume = volume;
                else place.voice = voices.Play(clips.Beside(source), true, volume);
            }
        }

        // ---- pauses and ends

        /// <summary>The motor, the cues and what stands beside the track sound on, as in the web client.</summary>
        public void Pause() => kart.Hush();

        /// <summary>The results of a race with others are shown: only the cues sound to their end.</summary>
        public void Results()
        {
            running = false;
            kart.Stop();
            voices.Stop(ref wake);
            voices.Stop(ref push);
            foreach (var place in around) voices.Stop(ref place.voice);
            foreach (var place in events) voices.Stop(ref place.voice);
            RaceHud.WrongWayMs = -1;
        }

        /// <summary>The race is left or starts again.</summary>
        public void End()
        {
            Results();
            voices.StopAll();
            (changer, rain, backwards, wrongSince, signSince) = (null, null, false, null, null);
            cues.Clear();
            beeps.Clear();
        }

        public void Dispose()
        {
            End();
            voices.Dispose();
        }
    }
}
