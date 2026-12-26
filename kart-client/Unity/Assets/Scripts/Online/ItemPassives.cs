using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Newtonsoft.Json.Linq;

namespace KartClient
{
    /// <summary>
    /// The item abilities of what a racer wears (item-passives.ts). Whether one works is not chance: both the victim's client and the
    /// game server work the same number out of race, use, victim and kind (item-roll.ts), so the server can check what is reported.
    /// </summary>
    public sealed class ItemPassives
    {
        /// <summary>One hit to decide about.</summary>
        public struct Roll
        {
            public string raceId, victim, track;
            public long useId;
            public int hazard, item;
        }

        /// <summary>A hit fended off: by "kart", "pet" or "eat"; bonus: an eaten mine paid lucci.</summary>
        public struct Block { public string by; public bool bonus; }

        static readonly HashSet<int> Rockets = new() { 7, 15, 30, 32, 102, 107, 126 }, GoldRockets = new() { 32, 102, 107, 126 }, Flies = new() { 4, 118, 119, 120 },
            Bombs = new() { 9, 13, 19, 20, 21, 22, 27, 28, 29, 34, 35, 44, 47 }, QuickTraps = new() { 4, 9, 19, 20, 22, 37 },
            Devils = new() { 2, 23, 38 }, SnowBombs = new() { 34, 35 }, Bananas = new() { 8, 85 }, Mines = new() { 17, 129, 130 }, EggMines = new() { 45, 82, 83 },
            Sirens = new() { 24, 106 }, BalloonMissiles = new() { 7, 15, 33, 127, 30 };

        readonly JObject kart, character, pet, goggle, balloon, headBand, flyingPet;
        public int Kart { get; }

        public ItemPassives(ItemCatalog catalog, IReadOnlyDictionary<int, int> itemIds)
        {
            JObject Of(string holder, int slot, out int id) => (id = itemIds != null && itemIds.TryGetValue(slot, out int worn) && worn > 0 ? worn : 0) > 0 ? catalog.Abilities(holder, id) : null;
            kart = Of("kart", 3, out int own);
            Kart = own;
            character = Of("character", 1, out _);
            pet = Of("pet", 21, out _);
            goggle = Of("goggle", 8, out _);
            balloon = Of("balloon", 9, out _);
            headBand = Of("headBand", 11, out _);
            flyingPet = Of("flyingPet", 52, out _);
        }

        /// <summary>Flying pets of group 204 make the booster item last longer.</summary>
        internal int BoosterBonus => (string)flyingPet?["tuneGroupId"] == "204" ? 250 : 0;
        /// <summary>The same for the race's physics, which wants to know it at the start.</summary>
        public static int BoosterBonusMs(RoomEquipment worn) => new ItemPassives(ItemCatalog.Current, worn?.itemIds).BoosterBonus;

        /// <summary>What a goggle or a kart leaves of a cloud: its darkness and its time.</summary>
        public (double opacity, double duration) Cloud => (1 - Math.Max(Fraction(goggle, "trans", 0), Fraction(kart, "trans", 0)), Fraction(goggle, "cloudTime", 1));

        /// <summary>The equipment's full defence, if it works this time. Kart and pet share one roll for each kind, so the better one decides.</summary>
        public Block? Defence(in Roll roll)
        {
            int item = roll.item;
            if (Rockets.Contains(item)) return Either(roll, "rocket", Percent(kart, "rocket"), GoldRockets.Contains(item) ? 0 : Percent(pet, "rocket"));
            if (Flies.Contains(item))
                return Either(roll, "waterfly", Percent(kart, "waterfly"), Percent(pet, "waterfly"))
                    ?? (Has(kart, "allflyToAllBomb") || Has(kart, "waterflyToWaterBomb") && item == 4 ? Either(roll, "waterBomb", Percent(kart, "onlyWaterBomb"), 0) : null);
            if (SnowBombs.Contains(item) && Works(roll, "snowBomb", Percent(pet, "snowBomb"))) return new Block { by = "pet" };
            if (Bombs.Contains(item)) return Either(roll, "waterBomb", item == 9 ? Percent(kart, "onlyWaterBomb") : 0, Percent(pet, "waterBomb"));
            if (Devils.Contains(item)) return Either(roll, "devil", Percent(kart, "devil"), Percent(pet, "devil"));
            if (Bananas.Contains(item))
            {
                double onIce = roll.track != null && roll.track.StartsWith("ice_", StringComparison.Ordinal) ? Percent(kart, "iceBanana") : 0;
                return Works(roll, "banana", Math.Max(Percent(kart, "banana"), onIce)) ? new Block { by = "eat" } : null;
            }
            if (Mines.Contains(item) || EggMines.Contains(item) && (Has(kart, "mineWithEggMine") || Has(kart, "mineWithKindOfEgg"))) return Eaten(roll, "mine", "eatMine", "lucciMine");
            if (item == ItemIdx.ForceZone) return Eaten(roll, "forceZone", "eatForceZone", "lucciForceZone");
            if (item == ItemIdx.WaterMine) return Either(roll, "waterMine", Percent(kart, "waterMine"), 0);
            if (Sirens.Contains(item)) return Either(roll, "siren", Percent(kart, "siren"), 0);
            return null;
        }

        /// <summary>What softens a hit that nothing stopped: "balloon", "headband", "bonus" or null.</summary>
        public string Softened(in Roll roll, bool balloonSpent)
        {
            if (BalloonMissiles.Contains(roll.item) && !balloonSpent && Works(roll, "balloon", Percent(balloon, "prob"))) return "balloon";
            if (roll.item != ItemIdx.Ufo) return null;
            return Works(roll, "headband", Percent(headBand, "probability")) ? "headband" : Works(roll, "lucciUfo", Percent(character, "lucciUfo")) ? "bonus" : null;
        }

        /// <summary>A kart with waterAngel leaves a bubble at once.</summary>
        public bool QuickEscape(in Roll roll) => QuickTraps.Contains(roll.item) && Works(roll, "waterAngel", Percent(kart, "waterAngel"));

        static Block? Either(in Roll roll, string kind, double ofKart, double ofPet) =>
            Works(roll, kind, ofKart) ? new Block { by = "kart" } : Works(roll, kind, ofPet) ? new Block { by = "pet" } : null;

        Block? Eaten(in Roll roll, string kind, string eats, string pays)
        {
            if (!Works(roll, kind, Percent(kart, kind))) return null;
            return Has(kart, eats) ? new Block { by = "eat", bonus = Works(roll, pays, Percent(character, pays)) } : new Block { by = "kart" };
        }

        static bool Works(in Roll roll, string kind, double percent) => percent > 0 && Number(roll.raceId, roll.useId, roll.hazard, roll.victim, kind) < percent;

        /// <summary>0 to 99.</summary>
        internal static uint Number(string raceId, long useId, long hazard, string victim, string kind) =>
            Hash(string.Format(CultureInfo.InvariantCulture, "{0}|{1}|{2}|{3}|{4}", raceId, useId, hazard, victim, kind)) % 100;

        /// <summary>32-bit FNV-1a over the text's UTF-8.</summary>
        internal static uint Hash(string text)
        {
            uint hash = 0x811c9dc5;
            foreach (byte one in Encoding.UTF8.GetBytes(text)) hash = unchecked((hash ^ one) * 0x01000193);
            return hash;
        }

        static bool Has(JObject row, string name) => Percent(row, name) > 0;

        /// <summary>"p" or "p for players,p for computers"; -1 is none.</summary>
        static double Percent(JObject row, string name) =>
            row?[name] is { } value && double.TryParse(((string)value).Split(',')[0], NumberStyles.Float, CultureInfo.InvariantCulture, out double percent) && percent > 0 ? Math.Min(100, percent) : 0;

        static double Fraction(JObject row, string name, double otherwise) =>
            row?[name] is { } value && double.TryParse((string)value, NumberStyles.Float, CultureInfo.InvariantCulture, out double part) ? Math.Min(1, Math.Max(0, part)) : otherwise;
    }
}
