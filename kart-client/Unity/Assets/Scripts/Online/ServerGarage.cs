using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by JsonUtility
    [Serializable] public class BoxReward
    {
        public int category, itemId, count, days;
        public string name;
        public string Text => name + (count > 1 ? $" ×{count}" : "") + (days > 0 ? $"（{days}天）" : "");
    }
    [Serializable] public class ScrapItem
    {
        public int category, itemId, engine, quality, count;
        public string name;
        public long updated;
        public bool alert;
        /// <summary>How many of it were chosen.</summary>
        [NonSerialized] public int chosen;
        public string Key => $"{category}:{itemId}:{updated}";
    }
#pragma warning restore 0649

    /// <summary>What was changed on the karts, as the web client keeps it in the profile, and what the garage asks the server for.</summary>
    public sealed partial class Server
    {
        [Serializable] class OpenBody { public int itemId; public string requestId; }
        [Serializable] class Opening { public BoxReward[] rewards; }
        [Serializable] class Shelf { public string[] disabledVehicleIds; }

        HashSet<string> hidden = new();
        /// <summary>Karts that the server's keeper has taken off all lists.</summary>
        internal bool Hidden(OwnedItem kart) => kart.category == KartSlot && hidden.Contains(kart.itemId == 0 ? "system:" + kart.systemKey : $"catalog:3:{kart.itemId}");
        internal bool AnyHidden => hidden.Count > 0;
        internal async Awaitable LoadHidden()
        {
            try { hidden = new HashSet<string>(Read<Shelf>(await Ask("/api/vehicle-settings")).disabledVehicleIds ?? Array.Empty<string>(), StringComparer.OrdinalIgnoreCase); }
            catch (ServerException error) when (!error.EndsLogin) { }  // the last known list holds, as on the web
        }

        internal int Serial(int kart) => Equipped.TryGetValue(KartSlot, out int worn) && worn == kart ? (int?)profile["equipment"]["kartSerial"] ?? 0 : 0;
        internal JObject Kept(int kart, int? serial = null) => profile?["garage"]?["builds"]?[$"{kart}:{serial ?? Serial(kart)}"] as JObject;
        internal GarageBuild Build(int kart) => Build(kart, Serial(kart));
        GarageBuild Build(int kart, int serial) => GarageBuild.Of(Kept(kart, serial), Garage.Kart(kart) ?? new GarageKart());

        /// <summary>The newest change of a kart until the server has it. It counts at once, as in the web client, whose profile changes before it is sent.</summary>
        (string login, int kart, GarageBuild build)? change;
        /// <summary>The profile as the server has it.</summary>
        string received;

        internal bool Changing => change?.login == token;
        internal void Change(int kart, GarageBuild build) { change = (token, kart, build); ReadProfile(received); }
        internal void TakeBack() { change = null; ReadProfile(received); }

        /// <summary>Sends the newest change. One that is made meanwhile is still there afterwards.</summary>
        internal async Awaitable Keep()
        {
            string login = token, text = await Ask("/api/account/profile");
            if (token != login) return;  // it was another player's kart
            ReadProfile(text);
            var sent = change;
            text = profile.ToString(Formatting.None);
            await Ask("/api/account/profile", text, "PUT");
            if (token != login) return;
            if (change == sent) change = null;
            ReadProfile(text);
        }

        void Write(JObject into)
        {
            var (_, kart, build) = change.Value;
            if (into["garage"] is not JObject garage) into["garage"] = garage = new JObject { ["version"] = 1, ["builds"] = new JObject() };
            if (garage["builds"] is not JObject builds) garage["builds"] = builds = new JObject();
            var equipment = (JObject)into["equipment"];
            bool worn = (int?)equipment["itemIds"][KartSlot.ToString()] == kart;
            string key = $"{kart}:{(worn ? (int?)equipment["kartSerial"] ?? 0 : 0)}";
            var about = Garage.Kart(kart);
            var kept = build.Write(builds[key] as JObject, about);
            if (kept.Count > 0) builds[key] = kept; else builds.Remove(key);
            if (worn) Fit(equipment, about, build);
        }

        /// <summary>What others see of a kart's changes stands with the equipment, too.</summary>
        static void Fit(JObject equipment, GarageKart kart, GarageBuild build)
        {
            var items = (JObject)equipment["itemIds"];
            items["69"] = kart is { Xun: false } ? build.lamp : 0;
            items["77"] = kart is { Xun: true } ? build.lamp : 0;
            equipment["exceedType"] = kart is { Xun: true } ? build.exceed > 0 ? build.exceed : kart.exceed : 0;
        }

        /// <summary>Puts on all that was chosen at once, as the window 我的物品 does.</summary>
        internal async Awaitable Equip(IReadOnlyDictionary<int, OwnedItem> chosen)
        {
            if (chosen.Count == 0) return;
            ReadProfile(await Ask("/api/account/profile"));
            var changed = (JObject)profile.DeepClone();
            var equipment = (JObject)changed["equipment"];
            foreach (var (category, one) in chosen)
            {
                if (category == KartSlot && one.itemId == Equipped[KartSlot] && one.itemId != 0) continue;
                equipment["itemIds"][category.ToString()] = one?.itemId ?? 0;
                if (category != KartSlot) continue;
                equipment["kartSerial"] = equipment["valueAt3E"] = 0;
                equipment.Remove("systemKart");
                equipment.Remove("systemKartVariant");
                if (one.itemId == 0) equipment["systemKart"] = one.systemKey;
                Fit(equipment, Garage.Kart(one.itemId), Build(one.itemId, 0));
            }
            string text = changed.ToString(Formatting.None);
            await Ask("/api/account/profile", text, "PUT");
            ReadProfile(text);
        }

        internal async Awaitable<BoxReward[]> OpenBox(int itemId, string requestId) =>
            Read<Opening>(await Ask("/api/inventory/open", new OpenBody { itemId = itemId, requestId = requestId })).rewards ?? Array.Empty<BoxReward>();

        // ---- taking karts and parts to pieces

        internal sealed class Scrap
        {
            public ScrapItem[] items;
            /// <summary>The fragments by the parts' generation (8: V1), and what a part of the four grades costs.</summary>
            public Dictionary<string, int> pieces = new();
            public Dictionary<string, int[]> costs = new();
        }

        static T Parsed<T>(string text) where T : class
        {
            try { if (JsonConvert.DeserializeObject<T>(text) is { } value) return value; }
            catch (JsonException) { }
            throw new ServerException("INVALID_RESPONSE", true);
        }

        internal async Awaitable<Scrap> LoadScrap() => Parsed<Scrap>(await Ask("/api/garage/disassemble"));

        internal sealed class ScrapGain { public int category, itemId, count; public int? engine, quality; public string name; }
        sealed class ScrapResult { public ScrapGain[] components; }

        internal async Awaitable<ScrapGain[]> TakeApart(IEnumerable<ScrapItem> chosen, string requestId) => await Season(new JObject
        {
            ["requestId"] = requestId, ["action"] = "disassemble",
            ["scrap"] = new JArray(chosen.Select(one => new JObject { ["category"] = one.category, ["itemId"] = one.itemId, ["updated"] = one.updated, ["count"] = one.chosen })),
        });

        internal async Awaitable<ScrapGain[]> Exchange(int engine, int grade, int price, string requestId) =>
            await Season(new JObject { ["requestId"] = requestId, ["action"] = "pieceExchange", ["index"] = engine, ["stock"] = grade, ["price"] = price });

        async Awaitable<ScrapGain[]> Season(JObject body)
        {
            string text = await Ask("/api/season/action", body.ToString(Formatting.None));
            await LoadOwned();
            return Parsed<ScrapResult>(text).components ?? Array.Empty<ScrapGain>();
        }
    }
}
