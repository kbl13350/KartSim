using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The numbers of the items that the code asks for by name (ItemIdx of item-catalog.ts).</summary>
    public static class ItemIdx
    {
        public const int DarkCloud = 1, Devil = 2, Ufo = 3, WaterFly = 4, Magnet = 5, Booster = 6, Rocket = 7, Banana = 8, WaterBomb = 9, Shield = 10,
            Angel = 11, Emp = 12, TimeBomb = 13, TeamBooster = 14, Rocket5 = 15, Mine = 17, ForceZone = 25, AnimalBooster = 31, GuideRocket = 33,
            WaterMine = 37, SuperMagnet = 103, Scanning = 109, SlotLock = 110, Thunderbolt = 111, Snowman = 112, Barricade = 113, RandomRocket = 127, Talisman = 137;
    }

    /// <summary>A state of an item.bml: how long it lasts, its size, its models and sounds (stems in the item's folder).</summary>
    public sealed class ItemState
    {
        public string name, item, firing, fired, itemFx, firingFx, firedFx;
        public double life;
        public float? size, itemSize;
        public string[] auxFx;
    }

    /// <summary>
    /// What an item does, all from item-catalog.ts, where each field is explained. Times count from the service's startAt: the warning
    /// begins delayMs after it (a missile takes its etaMs instead, at most maxEtaMs), the effect warningMs later.
    /// </summary>
    public sealed class ItemBehaviour
    {
        /// <summary>A blast, field or touch around a kart that moves on.</summary>
        public sealed class Around { public double delayMs, lifetimeMs, effectMs, radius; public string effect; }

        public string family, use, target, effect, overlay, reverseMode, boosterKind;
        public double delayMs, warningMs, effectMs;
        public double? maxEtaMs, escapeShieldMs, burstMs, lifetimeMs, riseMs, overlayMs, postLockMs, lockMs, shieldMs;
        public double? radius, triggerRadius;
        /// <summary>How many metres a second it flies.</summary>
        public double? speed;
        public float? distance;
        public bool shieldBlocks, angelBlocks, hitsTeammates, noWarning, rolling;
        /// <summary>For the physics as they are: whether a bubble's end opens the escape boost, true, false or "extended"; how short shaking makes it, false: not at all, null: as usual.</summary>
        public JToken afterBoost, escapeMinimumMs;
        public Around field, blast, touch;

        /// <summary>The same item with another effect: what a siren's touch or a field does.</summary>
        internal ItemBehaviour With(Around other)
        {
            var copy = (ItemBehaviour)MemberwiseClone();
            (copy.effect, copy.effectMs) = (other.effect, other.effectMs);
            return copy;
        }
    }

    public sealed class ItemInfo
    {
        public int idx, variant;
        public string name, folder, title, description;   // the description's lines are split by |
        public ItemBehaviour behaviour;
        public IReadOnlyList<ItemState> states;

        public ItemState State(string wanted)
        {
            foreach (var state in states) if (state.name == wanted) return state;
            return null;
        }
        public double? Life(string state) => State(state)?.life;
    }

    /// <summary>The item race's tables: Game/items/catalog.json, written by tools/items.py from the original game files.</summary>
    public sealed class ItemCatalog
    {
        readonly Dictionary<int, ItemInfo> items = new();
        readonly Dictionary<string, Dictionary<int, JObject>> abilities = new();
        readonly Dictionary<int, int> animals = new();
        public IEnumerable<ItemInfo> Items => items.Values;
        /// <summary>The states of the item box.</summary>
        public IReadOnlyList<ItemState> Box { get; }

        static ItemCatalog current;
        /// <summary>The app's catalogue. It is read when the app starts, long before a race.</summary>
        public static ItemCatalog Current => current ?? throw new InvalidOperationException("道具目录尚未载入。");

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static async void Load()
        {
            try { current = new ItemCatalog(JObject.Parse(Encoding.UTF8.GetString(await GamePack.Read("items/catalog.json")))); }
            catch (Exception error) { Debug.LogException(error); }
        }

        public ItemCatalog(JObject from)
        {
            foreach (var row in from["items"])
                items[(int)row["idx"]] = new ItemInfo { idx = (int)row["idx"], variant = (int)row["base"], name = (string)row["name"], folder = (string)row["folder"],
                    title = (string)row["title"], description = (string)row["description"], behaviour = Behaviour(row["behaviour"]), states = States(row["states"]) };
            Box = States(from["cube"]);
            foreach (var table in (JObject)from["passives"])
            {
                var rows = abilities[table.Key] = new Dictionary<int, JObject>();
                foreach (var row in (JObject)table.Value) rows[int.Parse(row.Key)] = (JObject)row.Value;
            }
            foreach (var row in (JObject)from["animals"]) animals[int.Parse(row.Key)] = (int)row.Value;
        }

        public ItemInfo Get(int idx) => items.TryGetValue(idx, out var item) ? item : null;
        public ItemInfo Named(string name) => items.Values.FirstOrDefault(item => item.name == name);
        /// <summary>The item abilities of a piece of equipment: kart, character, pet, goggle, balloon, headBand or flyingPet.</summary>
        internal JObject Abilities(string holder, int id) => abilities.TryGetValue(holder, out var rows) && rows.TryGetValue(id, out var row) ? row : null;
        /// <summary>The picture of a kart's own special booster, animal(number).png.</summary>
        public int? AnimalIcon(int kart) => animals.TryGetValue(kart, out int icon) ? icon : null;

        static ItemState[] States(JToken rows)
        {
            var states = new List<ItemState>();
            foreach (var row in rows)
                states.Add(new ItemState { name = (string)row["name"], life = (double)row["life"], size = (float?)row["size"], itemSize = (float?)row["itemSize"],
                    item = (string)row["item"], firing = (string)row["firing"], fired = (string)row["fired"], itemFx = (string)row["itemFx"],
                    firingFx = (string)row["firingFx"], firedFx = (string)row["firedFx"], auxFx = Texts(row["auxFx"]) });
            return states.ToArray();
        }

        static string[] Texts(JToken rows)
        {
            if (rows == null) return null;
            var texts = new List<string>();
            foreach (var row in rows) texts.Add((string)row);
            return texts.ToArray();
        }

        static ItemBehaviour Behaviour(JToken row) => new()
        {
            family = (string)row["family"], use = (string)row["use"], target = (string)row["target"], effect = (string)row["effect"], overlay = (string)row["overlay"],
            reverseMode = (string)row["reverseMode"], boosterKind = (string)row["boosterKind"],
            delayMs = (double)row["delayMs"], warningMs = (double)row["warningMs"], effectMs = (double)row["effectMs"],
            maxEtaMs = (double?)row["maxEtaMs"], escapeShieldMs = (double?)row["escapeShieldMs"], burstMs = (double?)row["burstMs"], lifetimeMs = (double?)row["lifetimeMs"],
            riseMs = (double?)row["riseMs"], overlayMs = (double?)row["overlayMs"], postLockMs = (double?)row["postLockMs"], lockMs = (double?)row["lockMs"],
            shieldMs = (double?)row["shieldMs"], radius = (double?)row["radius"], triggerRadius = (double?)row["triggerRadius"], speed = (double?)row["speed"], distance = (float?)row["distance"],
            shieldBlocks = (bool)row["shieldBlocks"], angelBlocks = (bool)row["angelBlocks"], hitsTeammates = (bool)row["hitsTeammates"],
            noWarning = (bool?)row["noWarning"] ?? false, rolling = (bool?)row["rolling"] ?? false,
            afterBoost = row["afterBoost"] ?? true, escapeMinimumMs = row["escapeMinimumMs"],
            field = Around(row["field"]), blast = Around(row["blast"]), touch = Around(row["touch"]),
        };

        static ItemBehaviour.Around Around(JToken row) => row == null ? null : new ItemBehaviour.Around
        {
            delayMs = (double)row["delayMs"], radius = (double)row["radius"], lifetimeMs = (double?)row["lifetimeMs"] ?? 0,
            effect = (string)row["effect"], effectMs = (double?)row["effectMs"] ?? 0,
        };
    }
}
