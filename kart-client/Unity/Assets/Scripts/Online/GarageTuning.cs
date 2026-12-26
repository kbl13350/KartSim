using System;
using System.Collections.Generic;
using System.Globalization;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What the garage has done to a kart, in the numbers it drives with (e6 of the web client's generated/library.js).</summary>
    public sealed class GarageTuning
    {
        /// <summary>What the parts of the four slots are for, as in Garage.Slots.</summary>
        static readonly string[] made = { "transAccelFactor", "steerConstraint", "driftEscapeForce", "normalBoosterTime" };
        static readonly string[] exceedFields =
        {
            "chargeInstAccelGaugeByBoost", "chargeInstAccelGaugeByGrip", "chargeInstAccelGaugeByWall", "instAccelFactor", "instAccelGaugeLength", "instAccelGaugeMinUsable", "instAccelGaugeCooldownTime",
            "useExtendedAfterBoosterMore", "wallCollGaugeMinVelBound", "chargeInstAccelGaugeByWallAdded", "chargeInstAccelGaugeByBoostAdded", "chargerSystemBoosterUseCount", "chargerSystemUseTime",
            "chargeBoostBySpeedAdded", "driftGaugeFactor", "chargeAntiCollideBalance",
        };
        /// <summary>The kinds of 超负荷 from 1 on.</summary>
        static readonly double[][] exceeds =
        {
            new[] { 0.016, 0.06, 0.15, 1.3, 1000, 300, 3000, 1, 160, 0, 0, 0, 0, 0, 0, 0 },
            new[] { 0.02, 0.07, 0.15, 1.29, 1040, 208, 3000, 0, 200, 0.09, 0.03, 4, 3000, 350, 2, 0.8 },
            new[] { 0.02, 0.07, 0.15, 1.19, 2000, 400, 3000, 0, 200, 0.09, 0.03, 5, 3750, 350, 2, 0.8 },
            new[] { 0.02, 0.07, 0.15, 1.16, 2500, 500, 3000, 0, 200, 0.09, 0.03, 6, 4500, 350, 2, 0.8 },
            new[] { 0.016, 0.06, 0.15, 1.3, 1000, 300, 3000, 0, 200, 0, 0, 0, 0, 0, 0, 0 },
            new[] { 0.017, 0.07, 0.15, 1.16, 3000, 600, 3000, 0, 200, 0.09, 0.02, 6, 4500, 350, 2, 0.8 },
            new[] { 0.02, 0.07, 0.15, 1.16, 2500, 500, 3000, 0, 200, 0.1, 0.04, 5, 4750, 350, 2, 0.8 },
            new[] { 0.02, 0.07, 0.15, 1.32, 1040, 260, 3000, 0, 200, 0.09, 0.03, 4, 2700, 350, 2, 0.8 },
            new[] { 0.02, 0.07, 0.18, 1.19, 2000, 400, 2100, 0, 200, 0.11, 0.03, 5, 3750, 350, 2, 0.6 },
            new[] { 0.03, 0.07, 0.15, 1.1425, 2000, 400, 3000, 0, 200, 0.09, 0.03, 5, 3750, 350, 2, 0.8 },
        };
        static readonly (string field, double value)[] exceedAlways = { ("instAccelGaugeMinVelBound", 0), ("instAccelGaugeMinVelLoss", 50), ("wallCollGaugeCooldownTime", 3000), ("wallCollGaugeMaxVelLoss", 200), ("wallCollGaugeMinVelLoss", 50) };
        static readonly (string field, int point)[] pointFields = { ("dragFactor", 0), ("forwardAccel", 0), ("cornerDrawFactor", 1), ("steerConstraint", 1), ("driftEscapeForce", 2), ("transAccelFactor", 3), ("startBoosterTimeSpeed", 3) };

        readonly GarageKart kart;
        readonly GarageBuild build;
        GarageTuning(GarageKart kart, GarageBuild build) => (this.kart, this.build) = (kart, build);

        /// <summary>`kept`: what stands of the kart in its owner's profile. Null when nothing was done to it.</summary>
        internal static async Awaitable<GarageTuning> Load(int kart, JToken kept)
        {
            if (kart == 0 || kept is not JObject { Count: > 0 } its) return null;
            await Garage.Read();
            return Of(kart, its);
        }

        internal static GarageTuning Of(int kart, JObject kept) => Garage.Kart(kart) is { } about ? new GarageTuning(about, GarageBuild.Of(kept, about)) : null;

        /// <summary>Endless boosters and the gauge of endless races stay as they are.</summary>
        static void Set(KartNumbers numbers, string field, double value)
        {
            if (!numbers.Has(field) || field == "driftMaxGauge" && numbers[field] == 1 || field is "normalBoosterTime" or "teamBoosterTime" && numbers[field] == PetDriving.Endless) return;
            numbers[field] = value;
        }

        static void Add(KartNumbers numbers, string field, double by) { if (numbers.Has(field)) Set(numbers, field, numbers[field] + by); }

        /// <summary>What a part of 迅 adds to its value.</summary>
        static float Made(int slot, int item)
        {
            int level = 201 + (item - 1) / 10 * 23 + new[] { 0, 2, 4, 7, 10, 13, 17, 21, 25, 30 }[(item - 1) % 10];
            return (float)(slot switch { 0 => (level - 800) / 25e3 + 0.4765, 1 => (level - 800) / 250.0 + 2.7, 2 => level * 2, _ => level - 260 });
        }

        /// <summary>The kind of 超负荷 and the parts; a flying pet's numbers come after them.</summary>
        internal void Parts(KartNumbers numbers)
        {
            if (kart.Xun && build.exceed > 0 && build.exceed <= exceeds.Length && build.exceed != kart.exceed)
            {
                for (int i = 0; i < exceedFields.Length; i++) numbers[exceedFields[i]] = exceeds[build.exceed - 1][i];
                foreach (var (field, value) in exceedAlways) numbers[field] = value;
            }
            for (int slot = 0; slot < 4; slot++)
            {
                if (build.parts[slot] is not { } part || part.family != kart.Family || kart.Locked(slot)) continue;
                switch (part.family)
                {
                    case "legacy":
                        foreach (var (field, by) in part.legacySpec ?? new Dictionary<string, float>()) Add(numbers, field, by);
                        foreach (var (field, text) in part.legacySetSpec ?? new Dictionary<string, string>())
                            if (double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out double value)) Set(numbers, field, value);
                        break;
                    case "xun":
                        if (part.itemId != 1 && part.itemId != kart.defaults[slot]) Set(numbers, made[slot], (float)(numbers[made[slot]] - Made(slot, kart.defaults[slot])) + (double)Made(slot, part.itemId));
                        break;
                    default:
                        Set(numbers, made[slot], slot switch
                        {
                            0 => (float)((part.value - 800) / 25e3 + 1.645) + (double)0.2005f, 1 => (float)((part.value - 800) / 250.0 + 22.4) + (double)1.95f,
                            2 => part.value * 2 + 2600, _ => part.value + 2060,
                        });
                        break;
                }
            }
        }

        /// <summary>The cube of 车辆改装 and the points of 升级. The speed level 4 of each version leaves the gauge alone.</summary>
        internal void Raise(KartNumbers numbers, int speed)
        {
            void Add(string field, double by) { if (speed != SoloMode.Endless || field != "driftMaxGauge") GarageTuning.Add(numbers, field, by); }
            if (build.active)
                foreach (int id in build.abilities)
                    if (Array.Find(Garage.Book.abilities, one => one.id == id) is { } ability) Add(ability.field, ability.delta);
            if (!build.Raised || !kart.Upgradable) return;
            if (!kart.Xun) { foreach (var (field, point) in pointFields) Add(field, Garage.Points[field][build.points[point]]); return; }
            foreach (var (id, points) in build.Skills)
                if (points > 0 && Array.Find(Garage.Book.skills, one => one.id == id) is { } skill) Add(skill.field, skill.values[points]);
        }
    }
}
