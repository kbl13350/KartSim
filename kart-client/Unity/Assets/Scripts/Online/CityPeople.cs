using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>Who stands on the pavements of 卡丁城 (city-npcs.ts), greets the drivers that stop and has something to be carried.</summary>
    sealed class CityPeople
    {
        const double Load = 220, Drawn = 200, Unload = 300, Greets = 12, GreetsBelow = 6, GreetsAgain = 12000;
        const int AtOnce = 2;
        const float Turns = 2.5f;
        /// <summary>A standing head against the one in a kart, above the feet.</summary>
        const float HeadOver = (1.6f - 1.9f) * CityData.Scale;

        public sealed class Person
        {
            public string id, name;
            public double x, z, heading;
            /// <summary>In the scene, on the ground once the figure stands.</summary>
            public Vector3 feet;
            internal string[] lines;
            internal RoomEquipment worn;
            internal CityWalker figure;
            internal float home, turn;
            internal double greetedAt = double.NegativeInfinity;
            internal int line;
            internal bool grounded, loading;
            internal bool Stands => figure is { Ready: true } && grounded;
        }

        readonly string server;
        readonly Func<double, double, double, double?> groundAt;
        readonly Dictionary<string, Person> byId = new();
        /// <summary>Those who ride in somebody's back seat now.</summary>
        public readonly HashSet<string> away = new();

        public CityPeople(string server, Func<double, double, double, double?> groundAt)
        {
            (this.server, this.groundAt) = (server, groundAt);
            foreach (var one in CityData.People)
            {
                double x = (double)one["x"], y = (double)one["y"], z = (double)one["z"], heading = (double)one["heading"];
                float yaw = (float)(Math.PI - heading * Math.PI / 180);
                byId[(string)one["id"]] = new Person
                {
                    id = (string)one["id"], name = (string)one["name"], x = x, z = z, heading = heading, feet = CityData.World(x, y, z), home = yaw, turn = yaw,
                    lines = one["lines"].Select(line => (string)line).ToArray(),
                    worn = new RoomEquipment { itemIds = new Dictionary<int, int> { [1] = (int)one["character"], [70] = (int)one["dye"] } },
                };
            }
        }

        public Person Of(string id) => byId.GetValueOrDefault(id);
        /// <summary>His feet, once he stands there.</summary>
        public Vector3? Feet(string id) => Of(id) is { Stands: true } one && !away.Contains(id) ? one.feet : null;

        /// <summary>`near`: the player on his feet or in his kart, with his speed; nobody greets one on a back seat.</summary>
        public void Frame(double now, float seconds, (Vector3 at, float speed)? near, Action<string, string> say)
        {
            int loading = byId.Values.Count(one => one.loading);
            foreach (var one in byId.Values)
            {
                double far = near is { } who && !away.Contains(one.id) ? new Vector2(who.at.x - one.feet.x, who.at.z - one.feet.z).magnitude : double.PositiveInfinity;
                if (one.figure == null && far < Load && loading < AtOnce) { loading++; Fetch(one); }
                if (one.figure is { Ready: true } && far > Unload) { one.figure.Dispose(); (one.figure, one.grounded) = (null, false); }
                if (one.figure is not { Ready: true } figure) continue;
                if (!one.grounded)
                {
                    var (x, z) = CityData.Design(one.feet);
                    if (groundAt(x, z, one.feet.y) is { } ground) one.feet.y = (float)ground;
                    one.grounded = true;
                }
                float want = one.home;
                if (near is { } close && far < Greets)
                {
                    want = Mathf.Atan2(-(close.at.x - one.feet.x), close.at.z - one.feet.z);
                    if (close.speed < GreetsBelow && now - one.greetedAt > GreetsAgain)
                    {
                        one.greetedAt = now;
                        say(Label(one.id), one.lines[one.line++ % one.lines.Length]);
                    }
                }
                if (far >= Drawn) { figure.Hide(); continue; }
                float turn = Mathf.Atan2(Mathf.Sin(want - one.turn), Mathf.Cos(want - one.turn));
                one.turn += Mathf.Clamp(turn, -Turns * seconds, Turns * seconds);
                figure.Show(one.feet, one.turn, seconds, false, false);
            }
        }

        /// <summary>Under which his words are kept.</summary>
        public static string Label(string id) => $"npc-task:{id}";

        async void Fetch(Person one)
        {
            one.loading = true;
            var figure = one.figure = new CityWalker(one.worn, server);
            while (!figure.Failed && !figure.Ready && one.figure == figure) await Awaitable.NextFrameAsync();
            one.loading = false;
        }

        /// <summary>Whoever stands there and is drawn, his name over him.</summary>
        public void Heads(Action<string, string, Vector3> add)
        {
            foreach (var one in byId.Values)
                if (one.Stands && one.figure.Seen && !away.Contains(one.id)) add(Label(one.id), one.name, one.feet + Vector3.up * HeadOver);
        }

        public void Dispose() { foreach (var one in byId.Values) { one.figure?.Dispose(); one.figure = null; } }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal string DevStanding => string.Join(" ", byId.Values.Where(one => one.Stands).Select(one => $"{one.name}@{one.x:0},{one.z:0}"));
#endif
    }

    /// <summary>The cars of the node, the lights of its junctions and who stands at the side of the road.</summary>
    sealed partial class City
    {
        const double HonkMs = 3200;
        static readonly string[] honks = { "嘀嘀～请让一让", "嘀嘀！前面的车手借过一下～", "嘀嘀～我从旁边绕过去啦" };

        CityStreets streets;
        CityCars cars;
        CityLamps lamps;
        CityPeople people;
        readonly Dictionary<int, int> announced = new();

        internal CityStreets Net => streets;
        internal CityCars Cars => cars;
        internal CityPeople People => people;

        void SettleStreets()
        {
            streets = new CityStreets(CityData.Network);
            lamps = new CityLamps(streets, transform);
            cars = new CityCars(streets, Instance, Address, () => NodeNow, GroundAt, physics.Road);
            people = new CityPeople(Address, GroundAt);
            link.Cars += cars.Receive;
        }

        void Streets(double now, float seconds)
        {
            lamps.Frame(now, NodeNow);
            cars.Frame(now, seconds, game.Camera.transform.position);
            foreach (var (id, _, count, _) in cars.Honking(now, HonkMs))
                if (announced.GetValueOrDefault(id) != count) { announced[id] = count; Said($"npc-car:{id}", honks[count % honks.Length]); }
            (Vector3, float)? near = seat == CitySeat.Foot ? (FootAt, 0) : Seated ? (state.position, new Vector2(state.velocity.x, state.velocity.z).magnitude) : null;
            people.Frame(now, seconds, near, Said);
        }

        void StreetHeads(Action<string, string, Vector3> add)
        {
            foreach (var (id, driver, _, at) in cars.Honking(MultiRace.Now, HonkMs)) add($"npc-car:{id}", driver, at);
            people.Heads(add);
        }

        void CloseStreets()
        {
            if (cars != null) link.Cars -= cars.Receive;
            cars?.Dispose();
            lamps?.Dispose();
            people?.Dispose();
        }
    }
}
