using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    // What tools/wear.py writes.
#pragma warning disable 0649
    [Serializable] public class PackWornModel { public string key; public int scene, objects, nodes, curves, objectCount, nodeCount, curveCount, lengthMs; }
    /// <summary>`head`: the node on its head, or -1.</summary>
    [Serializable] public class PackPet { public int head; public PackRider figure; }
    [Serializable]
    public class PackWear
    {
        public int slot;
        public PackWornModel[] models;
        /// <summary>A balloon's: where it rests, how far its wire stretches, how it flies. Empty or 0: as most do.</summary>
        public float[] place;
        public float wireLimit, lift, drag;
        /// <summary>Pet models for waiting and racing, including the seated model for slot 21.</summary>
        public PackPet waiting, flying;
        public bool glows;
    }
    public partial class PackDocument { public PackWear wear; }
#pragma warning restore 0649

    /// <summary>The packs of what somebody wears besides character and dye.</summary>
    public sealed class WornItems
    {
        internal readonly Dictionary<int, PackData> packs = new();
        internal IReadOnlyDictionary<int, int> worn;
        internal PackData petFx;
        internal int paint;
        /// <summary>For a ghost: see GamePack.Through.</summary>
        internal bool through;
    }

    /// <summary>
    /// What a driver wears besides character and dye: goggles, headband, hand item, aura, balloon, pet and flying pet, each in the
    /// place and with the movements the web client gives it (hr, Jw and S4 in its vehicle.js and world.js).
    /// </summary>
    public sealed class RiderWear
    {
        internal const int GoggleSlot = 8, BalloonSlot = 9, HeadBandSlot = 11, HandSlot = 16;
        const int Paint = 2, AuraSlot = 26;
        internal const int UniformSlot = 18, GroundPetSlot = 21;
        internal static int Uniform(IReadOnlyDictionary<int, int> worn) => worn?.GetValueOrDefault(UniformSlot) ?? 0;
        internal const int PetSlot = 52, SkidSlot = 27;
        static readonly (int slot, string kind)[] kinds = { (GoggleSlot, "goggle"), (BalloonSlot, "balloon"), (HeadBandSlot, "headBand"), (HandSlot, "handGearL"), (AuraSlot, "aura"), (GroundPetSlot, "pet"), (PetSlot, "flyingPet") };
        internal static readonly int[] Slots = Array.ConvertAll(kinds, one => one.slot);
        /// <summary>A ghost has neither aura nor pet (loadGhostDecorations).</summary>
        internal static readonly int[] OnGhosts = { GoggleSlot, BalloonSlot, HeadBandSlot, HandSlot };
        static readonly List<RiderWear> all = new();

        /// <summary>局内显示自己的飞行宠物 of the desktop's settings or the phone's account page, on by default on mobile. Set by that page and by tests.</summary>
        internal static bool PetInRace
        {
            get => petInRace ?? (WebUi.Wanted ? GameOptions.Current.on.GetValueOrDefault("inGameFlyingPetVisible") : (petInRace = PlayerPrefs.GetInt(PetKey, 1) != 0).Value);
            set => petInRace = value;
        }
        static bool? petInRace;
        internal const string PetKey = "flyingPetInRace";

        readonly List<GamePack> packs = new();
        readonly RiderWearOrder order;
        readonly Transform body;
        readonly WornModel[] goggles, bands, aura;
        readonly WornModel hand, single;
        readonly WornBalloon balloon;
        readonly WornPet pet;
        readonly GroundPet groundPet;
        internal BoneFigure PetFigure => groundPet?.Figure;
        readonly string type;
        double clock;
        int band, auraPhase, auraShown;
        double auraSince;
        bool racing;

        internal static string Kind(int slot) => Array.Find(kinds, one => one.slot == slot).kind;

        /// <summary>Whether there is a pack of it: it can be tried on.</summary>
        public static bool Has(int slot, int item) => Array.Find(kinds, one => one.slot == slot).kind is { } kind && Content.Wear($"{kind}-{item}") != null;

        internal static bool Same(IReadOnlyDictionary<int, int> one, IReadOnlyDictionary<int, int> other)
        {
            foreach (var (slot, _) in kinds) if ((one?.GetValueOrDefault(slot) ?? 0) != (other?.GetValueOrDefault(slot) ?? 0)) return false;
            return true;
        }

        /// <summary>Fetches what there is a pack for. `own`: the flying pets of others are not shown in a race.</summary>
        public static async Awaitable<WornItems> Fetch(IReadOnlyDictionary<int, int> worn, string address, bool own = true)
        {
            if (worn.GetValueOrDefault(KartPlate.Slot) > 0) await KartPlate.Prepare();
            var items = new WornItems { worn = worn, paint = worn.GetValueOrDefault(Paint) };
            async Awaitable<PackData> Get(string id)
            {
                var entry = Content.Wear(id);
                if (entry == null) return null;
                try { return await Content.Get("wear", entry, address); }
                catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"{id}: {error.Message}"); return null; }
            }
            foreach (var (slot, kind) in kinds)
                if (worn.GetValueOrDefault(slot) is not 0 and var id && (own || slot != PetSlot) && await Get($"{kind}-{id}") is { } data) items.packs[slot] = data;
            if (items.packs.ContainsKey(PetSlot)) items.petFx = await Get("petFx");
            if (own && worn.GetValueOrDefault(PetSlot) != 0) await PetDriving.Load(address);
            return items;
        }

        /// <summary>One thing by itself, as on its card; null if its pack cannot be had. `own`: that pack, if it is not one of the catalogue's.</summary>
        internal static async Awaitable<RiderWear> Alone(int slot, int item, Transform place, string address, PackData own = null)
        {
            var items = own == null ? await Fetch(new Dictionary<int, int> { [slot] = item }, address) : new WornItems();
            if (own != null) items.packs[slot] = own;
            return items.packs.ContainsKey(slot) && place ? new RiderWear(items, null, place, alone: true) : null;
        }

        internal RiderWear(WornItems items, RiderView rider, Transform kartRoot = null, Transform mount = null, Transform marker = null,
            bool alone = false, float lift = 0, bool transforming = false)
        {
            GamePack Open(int slot, ColorEntry paint = null)
            {
                if (!items.packs.TryGetValue(slot, out var data)) return null;
                packs.Add(new GamePack(data, paint) { Through = items.through, Upon = alone });
                return packs[^1];
            }
            WornModel[] Models(int slot, Transform place) => Open(slot) is { } pack ? Array.ConvertAll(pack.Document.wear.models, model => new WornModel(pack, model, place, order)) : null;
            body = kartRoot ? kartRoot : rider.Body;
            order = new RiderWearOrder(body);
            if (rider != null)
            {
                type = Content.Goggles(rider.Id);
                goggles = Models(GoggleSlot, rider.Socket(3, 0));
                bands = Models(HeadBandSlot, rider.Socket(3, 3));
                hand = Models(HandSlot, rider.Socket(4, 0))?[0];
            }
            if (rider != null || alone)
            {
                var bearer = alone ? kartRoot : rider.Body;
                aura = Models(AuraSlot, bearer);
                // An aura stands where the kart stands, but as the driver sits.
                if (aura != null && kartRoot) foreach (var model in aura) model.Root.localPosition = bearer.InverseTransformPoint(kartRoot.position);
                if (Open(PetSlot, alone ? new ColorEntry { primary = new int[3], high = new int[3] } : Content.Paint(items.paint == 0 ? 1 : items.paint)) is { } pack)
                {
                    GamePack fx = null;
                    if (items.petFx != null) packs.Add(fx = new GamePack(items.petFx));
                    pet = new WornPet(pack, fx, rider, mount, order, alone ? bearer : null);
                }
            }
            if (Open(GroundPetSlot) is { } companion) groundPet = new GroundPet(companion, body, order, alone, !kartRoot, lift, transforming);
            if (marker && Open(BalloonSlot) is { } flying) balloon = new WornBalloon(flying, marker, items.paint, order);
            if (alone) foreach (int slot in new[] { GoggleSlot, BalloonSlot, HeadBandSlot, HandSlot, SkidSlot }) if (Open(slot) is { } worn) single = new WornModel(worn, worn.Document.wear.models[0], kartRoot, order);
            Reset();
            if (all.Count == 0) RenderPipelineManager.beginCameraRendering += Face;
            all.Add(this);
        }

        /// <summary>
        /// In a race the headband answers the boosters and the pet flies; elsewhere the goggles fit the shape of the head and
        /// the pet waits.
        /// </summary>
        public bool Racing { set { if (racing != value) { racing = value; Reset(); } } }

        /// <summary>See GamePack.Upon.</summary>
        internal bool Upon { set { foreach (var pack in packs) pack.Upon = value; } }

        internal bool BalloonShown { set => balloon?.Hide(!value); }
        internal bool PetShown { set { pet?.Hide(!value); groundPet?.Hide(!value); } }
        internal void SitBehind(Transform seat) => groundPet?.SitBehind(seat);
        internal void EndPet() => pet?.End();
        internal bool PetCame => pet is { Came: true };

        public void Reset()
        {
            clock = 1000;
            if (goggles != null)
            {
                var worn = racing ? null : Array.Find(goggles, model => model.Key == type);
                foreach (var model in goggles) { model.Visible = model == (worn ?? goggles[0]); model.Reset(clock); }
            }
            if (bands != null) foreach (var model in bands) model.Reset(clock);
            band = 0;
            for (int i = 0; i < bands?.Length; i++) bands[i].Visible = i == 0;
            hand?.Reset(clock);
            single?.Reset(clock);
            (auraPhase, auraSince) = (1, clock);
            ShowAura(0);
            balloon?.Reset(clock, racing);
            pet?.Reset(racing);
            groundPet?.Reset(racing);
        }

        /// <summary>The countdown of a race: how many seconds are left.</summary>
        public void Count(float untilGo)
        {
            if (untilGo <= 2) pet?.Launch();
            if (untilGo <= 1 && auraPhase is 1 or 2 or 3) auraPhase = 4;
        }

        /// <summary>After the rider and the kart have moved.</summary>
        public void Show(in RiderFrame frame, float deltaTime)
        {
            clock += deltaTime * 1000.0;
            double now = Math.Floor(clock);
            if (goggles != null) foreach (var model in goggles) model.Show(now);
            if (bands != null)
            {
                if (racing) Answer(frame.boosterState, now);
                bands[band].Show(now);
            }
            hand?.Show(now);
            single?.Show(now);
            if (aura != null) PassAura(now);
            balloon?.Show(now);
            pet?.Show(now, frame.scaleMode);
            groundPet?.Show(now);
        }

        // Standing 0, driving 1, during a nitro 2, after a short boost 3; the other boosters keep what is there (head-band-state.ts).
        void Answer(int booster, double now)
        {
            int next = booster switch { 1 or 13 or 14 or 18 => band, 2 => 3, 3 or 4 or 5 or 6 or 7 or 8 or 10 => 2, _ => 1 };
            if (next == band || next >= bands.Length) return;
            bands[band].Visible = false;
            bands[band = next].Visible = true;
            bands[band].Reset(now);
        }

        // An aura comes, stays, and goes when the race begins, each with a model of its own (oe0 in vehicle.js).
        void PassAura(double now)
        {
            void Next(int phase, int model) { (auraPhase, auraSince) = (phase, now); ShowAura(model); aura[model].Reset(now); }
            switch (auraPhase)
            {
                case 1: Next(2, 0); break;
                case 2: if (now - auraSince > aura[0].LengthMs) Next(3, 1); break;
                case 4: auraPhase = 5; break;
                case 5: if (aura.Length > 2) Next(6, 2); else { ShowAura(-1); auraPhase = 0; } break;
                case 6: if (aura[2].LengthMs == 0 || now - auraSince >= aura[2].LengthMs) { ShowAura(-1); auraPhase = 0; } break;
            }
            if (auraShown >= 0) aura[auraShown].Show(now);
        }

        void ShowAura(int shown)
        {
            auraShown = shown;
            for (int i = 0; i < aura?.Length; i++) aura[i].Visible = i == shown;
        }

        static void Face(ScriptableRenderContext _, Camera camera) { foreach (var wear in all) wear.Face(camera); }

        /// <summary>In a SortingGroup: before the camera sees it.</summary>
        internal void Group(Transform view) { order.Group(); Face(view); }

        internal void Leave(bool room) => order.Leave(room);

        /// <summary>Exclude accessories when aligning the wheels with the floor.</summary>
        internal bool Floats(Transform part) => groundPet?.Has(part) == true || balloon?.Has(part) == true || aura != null && Array.Exists(aura, model => part.IsChildOf(model.Root));

        /// <summary>The solid parts of the kart, its driver and what he wears are seen through from now on.</summary>
        internal void SeeThrough(HashSet<Transform> without) => order.AddSolid(new[] { goggles, bands, hand == null ? null : new[] { hand }, balloon == null ? null : new[] { balloon.Model } }
            .Where(models => models != null).SelectMany(models => models).Select(model => model.Root).ToHashSet(), without);

        /// <summary>The only camera that sees it.</summary>
        internal Camera seenBy;
        void Face(Camera camera) { if (body && (!seenBy || camera == seenBy) && (camera.cullingMask & 1 << body.gameObject.layer) != 0) Face(camera.transform); }

        void Face(Transform view)
        {
            var now = (Time.frameCount, view.localToWorldMatrix, body.localToWorldMatrix);
            if (now.Equals(faced)) return;
            faced = now;
            void Each(WornModel[] models) { if (models != null) foreach (var model in models) model.Face(view); }
            Each(goggles);
            Each(bands);
            Each(aura);
            hand?.Face(view);
            single?.Face(view);
            balloon?.Model.Face(view);
            if (pet != null) Each(pet.Effects);
            order.Show(view);
        }

        (int frame, Matrix4x4 view, Matrix4x4 body) faced;

        public void Dispose()
        {
            if (!all.Remove(this)) return;
            if (all.Count == 0) RenderPipelineManager.beginCameraRendering -= Face;
            void Drop(WornModel model) { if (model != null && model.Root) UnityEngine.Object.Destroy(model.Root.gameObject); }
            foreach (var models in new[] { goggles, bands, aura, pet?.Effects }) if (models != null) foreach (var model in models) Drop(model);
            Drop(hand);
            Drop(single);
            balloon?.Dispose();
            pet?.Dispose();
            groundPet?.Dispose();
            foreach (var pack in packs) pack.Dispose();
        }
    }
}
