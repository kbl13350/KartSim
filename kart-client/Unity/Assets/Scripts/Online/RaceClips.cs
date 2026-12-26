using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    // What tools/sound_content.py writes.
#pragma warning disable 0649
    /// <summary>The sound of a road; it is silent below volume0 and full from volume100 on, both speeds in m/s. `spacing`: single strokes instead of a loop.</summary>
    [Serializable] public class PackRoadSound { public string name, path; public bool spacing; public float volume0, volume100; }
    [Serializable] public class PackPetSound { public int pet; public string path; }
    [Serializable] public class PackEngine { public string id; public int[] karts, grades; }
    /// <summary>A sound beside the track: full up to maxRadius, minVolume at minRadius, silent beyond. In the game's frame.</summary>
    [Serializable] public class PackPlaceSound { public string pack; public float[] at; public float maxVolume, maxRadius, minVolume, minRadius; public int spacing; public bool panning; public int[] timeLine; }
    [Serializable] public class PackTrackSounds { public string id; public PackPlaceSound[] around, events; }

    public partial class PackDocument
    {
        public PackRoadSound[] roadSounds;
        public PackEngine[] engines;
        public PackTrackSounds[] trackSounds;
        public PackPetSound[] petSounds;
    }
#pragma warning restore 0649

    /// <summary>
    /// The sound files of a race: those of all karts, those of the own kart's engine and those beside the track, kept until other ones are needed.
    /// They come by themselves; a race does not wait long for them, and what cannot be had is not heard until it is there.
    /// </summary>
    sealed class RaceClips
    {
        const float Patience = 4;
        const int AtOnce = 6;
        const string Common = "common", AllKarts = "engine-common", Pets = "pets";
        static readonly Dictionary<string, Dictionary<string, Sound>> open = new();
        static readonly HashSet<string> coming = new();
        static PackDocument engines, tracks, common, pets;
        static int fetching;
        static RaceClips latest;

        readonly int kart, pet;
        readonly string track;
        readonly HashSet<string> wanted = new() { Common, AllKarts };
        string engine = AllKarts;
        bool dual, told;

        /// <summary>`pet`: the item of the flying pet that is worn, or 0.</summary>
        public RaceClips(int kart, int pet, string track, string address)
        {
            (this.kart, this.pet, this.track, latest) = (kart, pet, track, this);
            if (pet != 0) wanted.Add(Pets);
            Load(address);
        }

        PackTrackSounds Places => tracks == null ? null : Array.Find(tracks.trackSounds, one => one.id == track);
        public PackPlaceSound[] Around => Places?.around ?? Array.Empty<PackPlaceSound>();
        public PackPlaceSound[] Events => Places?.events ?? Array.Empty<PackPlaceSound>();

        async void Load(string address)
        {
            foreach (string id in wanted) Fetch(id, address);
            var (rows, places) = (engines == null ? Get("karts", address) : null, tracks == null ? Get("tracks", address) : null);
            if (rows != null) engines = await rows ?? engines;
            if (places != null) tracks = await places ?? tracks;
            foreach (var one in engines?.engines ?? Array.Empty<PackEngine>())
                if (Array.IndexOf(one.karts, kart) is >= 0 and var at) (engine, dual) = (one.id, one.grades[at] > 6);
            wanted.UnionWith(Around.Concat(Events).Select(place => place.pack).Append(engine));
            told = true;
            if (latest != this) return;
            foreach (string old in open.Keys.Except(wanted).ToArray())
            {
                foreach (var sound in open[old].Values) sound.Dispose();
                open.Remove(old);
            }
            foreach (string id in wanted) Fetch(id, address);
        }

        /// <summary>None is on its way any more.</summary>
        public bool AllHere => told && !wanted.Overlaps(coming);

        /// <summary>When all are there, or it has taken too long.</summary>
        public async Awaitable Here()
        {
            for (float end = Time.realtimeSinceStartup + Patience; !AllHere && Time.realtimeSinceStartup < end;) await Awaitable.NextFrameAsync();
        }

        static async Awaitable<PackDocument> Get(string id, string address) => (await Data(id, address))?.Document;

        static async Awaitable<PackData> Data(string id, string address)
        {
            try { return await Content.Get("sounds", Content.Sound(id) ?? throw new InvalidDataException("not in the catalogue"), address); }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"sounds/{id}: {error.Message}"); return null; }
        }

        static async void Fetch(string id, string address)
        {
            if (open.ContainsKey(id) || !coming.Add(id)) return;
            // What is on this device does not wait for a server that is slow.
            while (fetching >= AtOnce && !(Content.Sound(id) is { } entry && Content.Here(entry))) await Awaitable.NextFrameAsync();
            fetching++;
            try
            {
                if (await Data(id, address) is not { } pack) return;
                if (id == Common) common = pack.Document;
                if (id == Pets) pets = pack.Document;
                var sounds = (await ItemSounds.Open(pack, false)).Where(clip => clip).ToDictionary(clip => clip.name, clip => new Sound(clip));
                // Made now and not when it is first heard in the race.
                if (!id.StartsWith("around-")) foreach (var sound in sounds.Values) _ = sound.Wide;
                open[id] = sounds;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException) { Debug.LogWarning($"sounds/{id}: {error.Message}"); }
            finally { fetching--; coming.Remove(id); }
        }

        static Sound Find(string pack, string file)
        {
            if (open.TryGetValue(pack, out var sounds)) foreach (var (path, sound) in sounds) if (path == file || Path.GetFileNameWithoutExtension(path) == file) return sound;
            return null;
        }

        /// <summary>By the file's path or its name; the own engine's, else what all have.</summary>
        public Sound this[string name] => Find(engine, name) ?? Find(AllKarts, name) ?? Find(Common, name);
        /// <summary>Sounds that only the newer generations of karts make.</summary>
        public Sound Dual(string name) => dual ? this[name] : null;
        public Sound Beside(PackPlaceSound place) => open.TryGetValue(place.pack, out var sounds) ? sounds.Values.FirstOrDefault() : null;
        /// <summary>What the pet says when it comes; most say nothing.</summary>
        public Sound Pet => pets != null && Array.Find(pets.petSounds, one => one.pet == pet) is { } says ? Find(Pets, says.path) : null;
        public PackRoadSound Road(string name) => common == null ? null : Array.Find(common.roadSounds, road => road.name == name);
    }
}
