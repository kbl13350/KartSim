using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace KartClient
{
    /// <summary>What a driver wears, as rooms and races need it (server-go/internal/shared/equipment).</summary>
    public static class Equipment
    {
        static readonly int[] Slots = { 1, 2, 3, 4, 8, 9, 10, 11, 12, 16, 17, 18, 20, 21, 52, 26, 27, 30, 31, 32, 36, 43, 45, 44, 46, 58, 59, 61, 70, 68, 69, 71, 76, 77, 78 };
        const int Kart = 3, TailLamp = 69, XunTailLamp = 77;

        static JToken BuildOf(JToken garage, int kart, int serial) => kart == 0 ? null : garage["builds"]?[$"{kart}:{serial}"];

        /// <summary>From the account's profile. The service has already put starter gear in the place of what is no longer owned.</summary>
        public static RoomEquipment Of(JObject profile)
        {
            var worn = Read(profile["equipment"]);
            foreach (int slot in Slots) worn.itemIds.TryAdd(slot, 0);
            // The tail lamp is chosen in the garage, for each kart.
            if (profile["garage"] is JObject garage)
            {
                var chosen = BuildOf(garage, worn.itemIds[Kart], worn.kartSerial)?["cosmetics"];
                string family = (string)chosen?["family"];
                int lamp = (int?)chosen?["tailLamp"] ?? 0;
                worn.itemIds[TailLamp] = family == "classic" ? lamp : 0;
                worn.itemIds[XunTailLamp] = family == "xun" ? lamp : 0;
            }
            return worn;
        }

        /// <summary>By slot what is worn, and the flame and the coating of the garage too, which are no business of the rooms: the others do not see them.</summary>
        public static Dictionary<int, int> Seen(JObject profile)
        {
            var chosen = Build(profile)?["cosmetics"];
            int Its(string family, string part) => (string)chosen?["family"] == family ? (int?)chosen[part] ?? 0 : 0;
            return new Dictionary<int, int>(Of(profile).itemIds)
                { [KartDriving.FlameSlot] = Its("xun", "boosterEffect"), [KartDriving.CoatSlot] = Its("classic", "coating"), [KartDriving.XunCoatSlot] = Its("xun", "coating") };
        }

        /// <summary>All that the garage has done to the kart that is worn, or null.</summary>
        public static JToken Build(JObject profile)
        {
            var worn = Read(profile?["equipment"]);
            return worn != null && profile["garage"] is JObject garage ? BuildOf(garage, worn.itemIds.GetValueOrDefault(Kart), worn.kartSerial) : null;
        }

        public static RoomEquipment Read(JToken from)
        {
            if (from is not JObject) return null;
            return new RoomEquipment
            {
                itemIds = ((JObject)from["itemIds"]).Properties().ToDictionary(slot => int.Parse(slot.Name), slot => (int)slot.Value),
                kartSerial = (int?)from["kartSerial"] ?? 0, valueAt3E = (int?)from["valueAt3E"] ?? 0, exceedType = (int?)from["exceedType"] ?? 0,
                systemKart = (string)from["systemKart"], systemKartVariant = (string)from["systemKartVariant"],
            };
        }

        public static JObject Json(RoomEquipment worn)
        {
            var items = new JObject();
            foreach (int slot in Slots) items[slot.ToString()] = worn.itemIds.GetValueOrDefault(slot);
            var to = new JObject { ["itemIds"] = items, ["kartSerial"] = worn.kartSerial, ["valueAt3E"] = worn.valueAt3E, ["exceedType"] = worn.exceedType };
            if (worn.itemIds.GetValueOrDefault(Kart) != 0) return to;
            to["systemKart"] = worn.systemKart;
            if (worn.systemKartVariant != null) to["systemKartVariant"] = worn.systemKartVariant;
            return to;
        }
    }
}
