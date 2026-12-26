using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// An item event or an answer of the game server, checked as strictly as the web client does (parseItemServerEvent in
    /// server-events.ts): one with anything missing or out of range is dropped whole.
    /// </summary>
    sealed class ItemEvent
    {
        public string action, player, user, reason, by, variant;
        public int useId, amount, count = 1, shot = -1;
        public int item = ItemSlots.Empty, hazard = -1;
        public int[] slots, slotIcons, slotRounds;
        public ItemChangers.Count? changers;
        public string[] targets = Array.Empty<string>();
        public double startAt, etaMs, until;
        public Spot? point;                     // the web's frame and precision, for the moment a kart gets there
        /// <summary>What else the use leaves on the road beside `point`, each with its own number: mines, a water mine, barricades.</summary>
        public (int useId, Spot point)[] objects = Array.Empty<(int, Spot)>();
        public bool blocked, removed;

        const int MaxItem = 255, MaxBox = 4096;

        /// <summary>null when it is not valid.</summary>
        public static ItemEvent Read(JObject from)
        {
            try
            {
                var read = new ItemEvent { action = Text(from, "action"), player = Text(from, "playerId", true), slots = Numbers(from, "slots", MaxItem, true), slotIcons = Numbers(from, "slotIcons", 65535, false) };
                if (read.slotIcons != null && read.slotIcons.Length != read.slots?.Length) return null;
                if (Given(from, "changers") is { } cards)
                    read.changers = new ItemChangers.Count { slot = Whole(cards, "slot", -1, 1000000), item = Whole(cards, "item", -1, 1000000), armed = Flag(cards, "itemArmed") };
                if (read.action is "grant" or "used" or "slots") read.slotRounds = Rounds(from["slotRounds"], read.slots);
                switch (read.action)
                {
                    case "grant":
                        Whole(from, "cubeId", 1, MaxBox);
                        read.reason = OneOf(from, "reason", "full", "abusing");
                        if (from["itemId"]?.Type != JTokenType.Null) read.item = Whole(from, "itemId", 0, MaxItem);
                        return read.slots == null || read.item >= 0 && read.reason != null ? null : read;
                    case "used":
                        read.useId = Whole(from, "useId", 1, int.MaxValue);
                        read.item = Whole(from, "itemId", 0, MaxItem);
                        read.targets = Targets(from["targets"]);
                        read.startAt = Clock(from, "startAt");
                        read.etaMs = Whole(from, "etaMs", 0, 60000);
                        read.point = Given(from, "point") is { } at ? Point(at) : null;
                        if (Given(from, "count") != null) read.count = Whole(from, "count", 2, 2);
                        read.objects = Objects(from["objects"], read, read.item switch { ItemIdx.Mine => 2, ItemIdx.WaterMine => 1, _ => 0 });
                        return read.player == null ? null : read;
                    case "placed":
                        read.useId = Whole(from, "useId", 1, int.MaxValue);
                        read.item = Whole(from, "itemId", 0, MaxItem);
                        read.point = Point(from["point"]);
                        read.objects = Objects(from["objects"], read, read.item == ItemIdx.Barricade ? 2 : 0);
                        return read.player == null ? null : read;
                    case "hit":
                        read.useId = Whole(from, "useId", 0, int.MaxValue);
                        read.item = Whole(from, "itemId", 0, MaxItem);
                        read.user = read.useId == 0 && from["userId"]?.Type == JTokenType.Null ? null : Text(from, "userId", read.useId == 0);
                        read.blocked = OneOf(from, "result", "hit", "blocked") switch { "hit" => false, "blocked" => true, _ => throw new FormatException() };
                        read.by = OneOf(from, "by", "shield", "angel", "emp", "escape", "kart", "pet", "eat");
                        read.variant = OneOf(from, "variant", "small", "headband", "bonus", "quick", "balloon");
                        if (Given(from, "shot") != null) read.shot = Whole(from, "shot", 0, 1);
                        if (Given(from, "removed") != null) read.removed = Flag(from, "removed");
                        if (Given(from, "hazardId") != null) read.hazard = Whole(from, "hazardId", 0, MaxBox);
                        return read.player == null || !Fits(read) ? null : read;
                    case "slots":
                        read.reason = OneOf(from, "reason", "gain", "start");
                        if (read.reason != null) read.item = Whole(from, "itemId", 0, MaxItem);
                        return read.slots == null || read.reason == null && Given(from, "itemId") != null ? null : read;
                    case "scan":
                        read.until = Clock(from, "until");
                        return read.player == null || read.slots == null ? null : read;
                    case "escaped":
                        read.useId = Whole(from, "useId", 0, int.MaxValue);
                        read.item = Whole(from, "itemId", 0, MaxItem);
                        if (read.useId == 0) read.hazard = Whole(from, "hazardId", 1, MaxBox);
                        return read.player == null || read.useId > 0 && Given(from, "hazardId") != null ? null : read;
                    case "lucci":
                        read.amount = Whole(from, "amount", 1, 200);
                        read.reason = (string)from["reason"];
                        return read.reason != null && Regex.IsMatch(read.reason, @"^[A-Za-z][A-Za-z0-9_-]{0,31}\z") ? read : null;
                    default: return null;
                }
            }
            catch (Exception error) when (error is FormatException or InvalidCastException or ArgumentException or InvalidOperationException or OverflowException) { return null; }
        }

        // validHitOutcome of protocol.ts: only the hits that can be.
        static bool Fits(ItemEvent hit) => (hit.by == null || hit.blocked) && (hit.variant == null || !hit.blocked || hit.by == "eat" && hit.variant == "bonus") && (hit.useId > 0 || hit.shot < 0);

        /// <summary>A field that is there; null for one left out.</summary>
        static JToken Given(JToken from, string name) => from[name];

        static string Text(JToken from, string name, bool optional = false)
        {
            if (from[name] is not { } value) return optional ? null : throw new FormatException();
            string text = value.Type == JTokenType.String ? (string)value : null;
            if (string.IsNullOrEmpty(text) || text.Length > 128) throw new FormatException();
            foreach (char one in text) if (one < 0x20 || one == 0x7f) throw new FormatException();
            return text;
        }

        static string OneOf(JToken from, string name, params string[] known) =>
            from[name] is not { } value ? null : Array.IndexOf(known, (string)value) >= 0 ? (string)value : throw new FormatException();

        static double Number(JToken value)
        {
            if (value?.Type is not (JTokenType.Integer or JTokenType.Float)) throw new FormatException();
            double number = (double)value;
            return double.IsNaN(number) || double.IsInfinity(number) ? throw new FormatException() : number;
        }

        static int Whole(JToken value, int least, int most)
        {
            double number = Number(value);
            return number == Math.Floor(number) && number >= least && number <= most ? (int)number : throw new FormatException();
        }
        static int Whole(JToken from, string name, int least, int most) => Whole(from[name], least, most);
        static double Clock(JToken from, string name) => Number(from[name]) is >= 0 and var clock ? clock : throw new FormatException();
        static bool Flag(JToken from, string name) => from[name]?.Type == JTokenType.Boolean ? (bool)from[name] : throw new FormatException();

        /// <summary>Two or three slots; null or -1 is an empty one.</summary>
        static int[] Numbers(JToken from, string name, int most, bool slots)
        {
            if (from[name] is not { } value) return null;
            if (value is not JArray { Count: 2 or 3 } rows) throw new FormatException();
            var numbers = new int[rows.Count];
            for (int i = 0; i < numbers.Length; i++) numbers[i] = slots && rows[i].Type == JTokenType.Null ? ItemSlots.Empty : Whole(rows[i], slots ? -1 : 0, most);
            return numbers;
        }

        /// <summary>The missiles left in each slot: 1 to 5 where the launcher of five is, 0 elsewhere.</summary>
        static int[] Rounds(JToken value, int[] slots)
        {
            if (value == null) return null;
            if (slots == null || value is not JArray rows || rows.Count != slots.Length) throw new FormatException();
            var rounds = new int[slots.Length];
            for (int i = 0; i < rounds.Length; i++) rounds[i] = slots[i] == ItemIdx.Rocket5 ? Whole(rows[i], 1, ItemSlots.Rocket5Rounds) : Whole(rows[i], 0, 0);
            return rounds;
        }

        static (int, Spot)[] Objects(JToken value, ItemEvent of, int most)
        {
            if (value == null) return of.objects;
            if (of.point == null || value is not JArray { Count: > 0 } rows || rows.Count > most) throw new FormatException();
            var objects = new (int useId, Spot point)[rows.Count];
            for (int i = 0; i < objects.Length; i++)
            {
                int id = Whole(rows[i]["useId"], 1, int.MaxValue);
                if (id == of.useId || Array.Exists(objects, one => one.useId == id)) throw new FormatException();
                objects[i] = (id, Point(rows[i]["point"]));
            }
            return objects;
        }

        static string[] Targets(JToken value)
        {
            if (value is not JArray { Count: <= 8 } rows) throw new FormatException();
            var targets = new List<string>();
            foreach (var row in rows)
                if (row.Type == JTokenType.String && (string)row != "" && !targets.Contains((string)row)) targets.Add((string)row);
                else throw new FormatException();
            return targets.ToArray();
        }

        static Spot Point(JToken at)
        {
            double Axis(string name) => Number(at?[name]) is >= -1000000 and <= 1000000 and var place ? place : throw new FormatException();
            return new Spot(Axis("x"), Axis("y"), Axis("z")).Web;
        }

        /// <summary>From Unity's frame; on the wire z is up and x runs the other way.</summary>
        public static JObject ToWire(Vector3 at) => new() { ["x"] = -at.x, ["y"] = -at.z, ["z"] = at.y };
    }
}
