using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649
    // tools/export/pet.js
    [Serializable] public class PetNumbers { public int id; public double dragFactor, forwardAccel, driftEscapeForce, cornerDrawFactor, normalBoosterTime, itemBoosterTime, teamBoosterTime, startForwardAccelItem, startForwardAccelSpeed; }
    /// <summary>What a kart's start forces are worked out with; `added`: the pet's are only added.</summary>
    [Serializable] public class KartStart { public int id; public double startItem, startSpeed; public bool added; }
    [Serializable] public class PackPetDriving { public PetNumbers[] pets; public KartStart[] karts; }
    public partial class PackDocument { public PackPetDriving petDriving; }
#pragma warning restore 0649

    /// <summary>What a flying pet does to how its owner's kart drives, seen or not (LI in the web client's library.js).</summary>
    public static class PetDriving
    {
        internal const double Endless = 2_000_000;
        static readonly Dictionary<double, double> tuned = new() { [1.65] = -158.679, [1.7] = -171.212, [1.8] = -191.644, [1.85] = -204.276, [1.9] = -211.547, [2.1] = -240.324 };
        static PackPetDriving table;

        /// <summary>Before a pet's owner drives. Without the table he drives as without a pet.</summary>
        public static async Awaitable Load(string server)
        {
            if (table != null || Content.Wear("petDriving") is not { } entry) return;
            try { table = (await Content.Get("wear", entry, server)).Document.petDriving; }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"flying pets change nothing: {error.Message}"); }
        }

        /// <summary>What a pet adds, and what the start forces of its owner's kart are worked out with; the pet is null when there is nothing to add.</summary>
        public static (PetNumbers adds, KartStart start) Of(int pet, int kart)
        {
            var start = table == null ? null : Array.Find(table.karts, one => one.id == kart);
            return (pet == 0 || start == null ? null : Array.Find(table.pets, one => one.id == pet), start);
        }

        internal static void Add(KartNumbers numbers, PetNumbers adds)
        {
            numbers["dragFactor"] += adds.dragFactor;
            numbers["forwardAccel"] += adds.forwardAccel;
            numbers["driftEscapeForce"] += adds.driftEscapeForce;
            numbers["cornerDrawFactor"] += adds.cornerDrawFactor;
            numbers["itemBoosterTime"] += adds.itemBoosterTime;
            if (numbers["normalBoosterTime"] != Endless) numbers["normalBoosterTime"] += adds.normalBoosterTime;
            if (numbers["teamBoosterTime"] != Endless) numbers["teamBoosterTime"] += adds.teamBoosterTime;
        }

        /// <summary>The two forces of the start, once all else is added; `added`: they are not worked out anew.</summary>
        internal static void Start(KartNumbers numbers, KartStart start, PetNumbers adds, bool added)
        {
            double force = numbers["forwardAccel"], rounded = Math.Round(force * 1000, MidpointRounding.AwayFromZero) / 1000;  // seven digits, as the original writes it down
            void Set(string name, double factor, double by)
            {
                double own = added ? numbers[name] : factor == 0 ? force : (float)(rounded * factor + (tuned.TryGetValue(factor, out double less) ? less : -58.8 * factor * factor));
                numbers[name] = own + by;
            }
            Set("startForwardAccelItem", start.startItem, adds.startForwardAccelItem);
            Set("startForwardAccelSpeed", start.startSpeed, adds.startForwardAccelSpeed);
        }
    }
}
