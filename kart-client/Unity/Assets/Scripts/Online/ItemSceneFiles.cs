using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    // What tools/item_content.py writes for item races (tools/export/itemfx.js, itemtrack.js). A model or a sound is its number
    // from 1 on; 0 is none.
#pragma warning disable 0649
    [Serializable] public class PackModel { public string key; public bool placed; public int scene, objects, nodes, curves, objectCount, nodeCount, curveCount; }
    [Serializable] public class FxModel { public int model; public float lifeMs, scale; }
    [Serializable] public class FxLook { public FxModel model; public int sound; }
    [Serializable] public class FxEaten { public FxModel model, bonus; public int sound; }
    /// <summary>What a kart effect shows on the kart, and what comes after it.</summary>
    [Serializable] public class FxKart { public string kind; public FxModel model, after; public int sound, afterSound; public bool pulse; }
    [Serializable] public class FxMotion { public string kind; public int motion; }
    /// <summary>A bomb that sticks to its victim: it ticks, then bursts.</summary>
    [Serializable] public class FxAttached { public float countdownMs; public FxModel carried, burst; public int burstSound; }
    /// <summary>A field that opens where the victim is.</summary>
    [Serializable] public class FxField { public float countdownMs; public FxModel model; public int countdownSound, sound; }
    /// <summary>How one item is staged (the web client's ItemFx); `kind` says which of the fields it has.</summary>
    [Serializable]
    public class ItemFx
    {
        public int idx;
        public string kind, effect;
        public FxLook block, special, small, bonus, defend;
        public FxEaten eat;
        public FxKart[] kart, headband;
        public FxMotion[] motions;
        public FxAttached attach;
        public FxField field;
        public FxModel flight, launch, impact, itemImpact, set, burst, carried, magnet, depart, approach, warning, strike, affect, rise, active, end, born, stand, remove, intro, model;
        public int launchSound, impactSound, setSound, hitSound, burstSound, departSound, arriveSound, warningSound, strikeSound, affectSound, riseSound, endSound,
            bornSound, removeSound, useSound, startSound, introSound;
        public float speed, arcM, fallbackDistanceM, delayMs, durationMs;
        public bool consumed, breaks, onTargets, fromUse;
    }
    [Serializable] public class FxBalloon { public float popMs, rebornMs; public int popSound, rebornSound, eatenSound; public FxModel reborn; }
    [Serializable] public class FxShared { public FxModel trap, escapeShield; public FxBalloon balloon; public int chargerSound; }
    [Serializable] public class FxTuning
    {
        public float projectileLiftM, projectileHoldMs, trapCauseWindowMs, secondShotDelayMs, timeBombLiftM, timeBombPulseScale, timeBombPulseStartMs, timeBombPulseEndMs,
            ghostOpacity, soundNearM, soundFarM, soundPan, soundLateMs, useLifetimeMs;
        public int maxSounds, maxInstances, placedMaxInstances;
    }
    /// <summary>How a hit moves the kart: the way of one node of the hit's model.</summary>
    [Serializable] public class PackKartMotion { public string path; public float[] back; public PackSceneNode[] nodes; }
    [Serializable] public class PackSoundName { public int item, sound; public string stem; }
    [Serializable] public class PackEaten { public int model, sound; }
    [Serializable] public class PackSound { public string path, name; public bool ogg; public PackBlob data; }
    [Serializable] public class PackBox { public int id, node; public float[] place; }
    [Serializable] public class PackHazard { public int id, item, node; public float radius; public float[] place; public string model; public bool carried, bare; }

    public partial class PackDocument
    {
        public string theme;
        public PackModel[] models;
        public ItemFx[] items;
        public FxShared shared;
        public FxTuning tuning;
        public PackKartMotion[] motions;
        public PackSoundName[] names;
        public PackEaten eaten;
        public PackSound[] sounds;
        public float boxRadius, boxEatenMs;
        public PackBox[] boxes;
        public PackHazard[] hazards;
    }
#pragma warning restore 0649

    /// <summary>The packs of an item race, fetched before it begins.</summary>
    public sealed class ItemFiles
    {
        internal static ItemFiles Current;

        internal PackData models, box, track;
        /// <summary>For a race without items (TrackTraps): only what the track's carriers hold, which moves by the scene's clock.</summary>
        internal bool carried;

        /// <summary>
        /// For a race on this track: while it loads, before the scene is made (Parts.NewItemScene). What cannot be had is left
        /// out: the race can be run without seeing it, but not without its boxes.
        /// </summary>
        public static async Awaitable Load(string track, string server, Action<float> progress = null)
        {
            int mine = ++loads;
            var files = await Fetch(track, server, progress);
            if (mine == loads) Current = files;
        }
        static int loads;

        /// <summary>The race they were for is not run, or over; what of them is still on its way comes too late.</summary>
        internal static void Forget()
        {
            loads++;
            Current = null;
        }

        internal static async Awaitable<ItemFiles> Fetch(string track, string server, Action<float> progress = null, bool carried = false)
        {
            var files = new ItemFiles { carried = carried };
            var wanted = new List<PackEntry> { Content.Item("fx"), Content.Item("sounds"), Content.ItemTrack(track) };
            float whole = 1, before = 0;
            foreach (var entry in wanted) whole += entry != null && !Content.Here(entry) ? entry.bytes : 0;
            async Awaitable<PackData> Get(string folder, PackEntry entry)
            {
                if (entry == null) return null;
                bool here = Content.Here(entry);
                var data = await Content.Get(folder, entry, server, part => progress?.Invoke((before + part * entry.bytes) / whole));
                if (!here) progress?.Invoke((before += entry.bytes) / whole);
                return data;
            }
            files.track = await Get("items/tracks", wanted[2]);
            if (carried && files.track is { Document: var held }) (held.boxes, held.hazards) = (Array.Empty<PackBox>(), Array.FindAll(held.hazards, hazard => hazard.carried));
            if (carried && files.track != null) foreach (var hazard in files.track.Document.hazards) if (hazard.bare) hazard.model = "";
            if (files.track is { Document: { boxes: { Length: > 0 } } } boxed) files.box = await Get("items", Content.Item("box-" + boxed.Document.theme));
            try { files.models = await Get("items", wanted[0]); }
            catch (Exception error) when (error is not OperationCanceledException) { UnityEngine.Debug.LogWarning($"the items cannot be seen: {error.Message}"); }
            try { if (!ItemSounds.Here && wanted[1] != null) await ItemSounds.Load(await Get("items", wanted[1])); }
            catch (Exception error) when (error is not OperationCanceledException) { UnityEngine.Debug.LogWarning($"the items cannot be heard: {error.Message}"); }
            return files;
        }
    }
}
