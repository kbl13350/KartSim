using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    // What the city's node says (city-protocol.ts).

    public enum CitySeat { Driver, Passenger, Foot }

    sealed class CityMember
    {
        public int id, vehicle;
        public string playerId, name, state;
        public RoomEquipment equipment;
        public CityPose? pose;
        public CitySeat seat;
        /// <summary>At a phone.</summary>
        public bool phone;
    }

    sealed class CityVehicle
    {
        /// <summary>Its owner's member number; who sits in it, 0 for nobody.</summary>
        public int id, owner, driver, passenger;
        public string playerId, ownerName;
        public RoomEquipment equipment;
        public CityPose pose;
        public bool locked;
        /// <summary>Somebody of a quest in the back seat.</summary>
        public string rider;
    }

    sealed class CityClock { public double tick, timeOfDay, dayMs, weatherUntil; public string weather; }

    sealed class CityTank
    {
        public string kart, size;
        public double capacity, fuel, usePerKm, price, rescueFee, lucci;
        public bool empty;
    }

    sealed class CitySnapshot
    {
        public string instance, name;
        public int line, capacity, me;
        public CityClock clock;
        public CityPose spawn;
        public CityTank tank;
        public CityMember[] members;
        public CityVehicle[] vehicles;
    }

    struct CityDot { public int id; public double x, z, heading; }

    struct CityCar { public int id, path, flags, model; public double distance, speed, lateral; }

    static class CityRead
    {
        static double Number(JToken from) => from is { Type: JTokenType.Integer or JTokenType.Float } ? (double)from : throw new InvalidDataException("城市数据无效。");
        static int Whole(JToken from) => from is { Type: JTokenType.Integer } ? (int)from : 0;

        public static CityPose? Pose(JToken from) => from is JObject of ? new CityPose { x = Number(of["x"]), y = Number(of["y"]), z = Number(of["z"]), heading = Number(of["heading"]) } : null;
        public static JObject Json(in CityPose pose) => new() { ["x"] = pose.x, ["y"] = pose.y, ["z"] = pose.z, ["heading"] = pose.heading };
        public static CitySeat Seat(JToken from) => (string)from switch { "passenger" => CitySeat.Passenger, "foot" => CitySeat.Foot, _ => CitySeat.Driver };

        public static CityMember Member(JToken from) => new()
        {
            id = Whole(from["id"]), playerId = (string)from["playerId"], name = (string)from["name"], equipment = Equipment.Read(from["equipment"]),
            state = (string)from["state"] ?? "driving", pose = Pose(from["pose"]), seat = Seat(from["seat"]), vehicle = Whole(from["vehicle"]),
            phone = PhoneMark.Of(from),
        };

        public static CityVehicle Vehicle(JToken from) => new()
        {
            id = Whole(from["id"]), owner = Whole(from["owner"]), playerId = (string)from["playerId"] ?? "", ownerName = (string)from["ownerName"] ?? "",
            equipment = Equipment.Read(from["equipment"]), pose = Pose(from["pose"]) ?? throw new InvalidDataException("城市车辆数据无效。"),
            locked = (bool?)from["locked"] == true, driver = Whole(from["driver"]), passenger = Whole(from["passenger"]), rider = (string)from["npcPassenger"],
        };

        public static CityClock Clock(JToken from) => new()
        {
            tick = Number(from["serverTick"]), timeOfDay = (Number(from["timeOfDay"]) % 1 + 1) % 1, dayMs = Number(from["dayLengthMs"]),
            weather = (string)from["weather"] is "rain" or "snow" ? (string)from["weather"] : "clear", weatherUntil = (double?)from["weatherUntilTick"] ?? (double)from["serverTick"],
        };

        public static CityTank Tank(JToken from)
        {
            if (from is not JObject of) return null;
            var tank = new CityTank
            {
                kart = (string)of["kartName"] ?? "卡丁车", size = (string)of["sizeClass"] ?? "medium", capacity = Number(of["capacityMl"]), usePerKm = Number(of["useMlPerKm"]),
                price = Number(of["pricePerLiter"]), rescueFee = Number(of["rescueFee"]), lucci = Number(of["lucci"]),
            };
            tank.fuel = Math.Min(Number(of["fuelMl"]), tank.capacity);
            tank.empty = (bool?)of["empty"] == true || tank.fuel <= 0;
            return tank;
        }

        public static CitySnapshot Snapshot(JToken from) => new()
        {
            instance = (string)from["instanceId"], name = (string)from["name"], line = Whole(from["line"]), capacity = Whole(from["capacity"]), me = Whole(from["you"]?["id"]),
            clock = Clock(from["clock"]), spawn = Pose(from["you"]?["spawn"]) ?? throw new InvalidDataException("城市快照缺少本人信息。"), tank = Tank(from["you"]["fuel"]),
            members = from["members"].Select(Member).ToArray(), vehicles = from["vehicles"] is JArray list ? list.Select(Vehicle).ToArray() : Array.Empty<CityVehicle>(),
        };
    }

    /// <summary>The connection to the game server that runs a line of 卡丁城 (city-connection.ts). Whoever holds it pumps it.</summary>
    sealed class CityLink : IDisposable
    {
        const byte Motion = 0xc1, Radar = 0xc2, Traffic = 0xc3, Tag = 0;
        const int MostBacklog = 8192;

        readonly RoomSocket socket;
        uint sequence;
        bool ended;

        /// <summary>What happens on the line (not the answers to requests).</summary>
        public event Action<string, JObject> Event;
        /// <summary>Of the member with this number.</summary>
        public event Action<int, MotionFrame> Moved;
        public event Action<CityDot[]> Dots;
        /// <summary>The node's time of it (32 bits), which network its paths are of, and the cars.</summary>
        public event Action<uint, uint, CityCar[]> Cars;
        public event Action Lost;

        public double ServerNow => socket.ServerNow;
        public bool Open => socket.Open;

        internal CityLink(RoomSocket socket)
        {
            this.socket = socket;
            socket.Message += Heard;
            socket.Frame += Take;
            socket.Lost += () => { if (!ended) Lost?.Invoke(); };
        }

        public void Pump() => socket.Pump();
        public Awaitable<JObject> Ask(string type, JObject fields = null)
        {
            var message = fields ?? new JObject();
            message["type"] = type;
            return socket.Request(message);
        }

        /// <summary>An order whose refusal nobody has to know.</summary>
        public async void Tell(string type, JObject fields = null)
        {
            try { await Ask(type, fields); }
            catch (LobbyException) { }
        }

        void Heard(JObject message)
        {
            if (message["requestId"] != null || (string)message["type"] is not { } type) return;
            if (type.StartsWith("city-")) Event?.Invoke(type, message);
        }

        /// <summary>The city's frames are those of a race with the member's number in place of seat and race.</summary>
        public void Send(in MotionFrame frame)
        {
            if (!Open || socket.Backlog > MostBacklog) return;
            var sent = frame;
            sent.sequence = sequence + 1;
            if ((sent.parts & MotionPart.Reset) != 0) sent.resetStartedAt = unchecked(sent.tick - (uint)Math.Clamp((int)(sent.tick - sent.resetStartedAt), 0, 2000));
            if (MotionCodec.Encode(sent, Tag) is not { } data) return;
            sequence++;
            (data[1], data[0], data[2], data[3]) = (data[0], Motion, 0, 0);
            socket.Send(data);
        }

        internal void Take(byte[] data)
        {
            if (data.Length < 4) return;
            int count = BitConverter.ToUInt16(data, 2);
            if (data[0] == Motion && data.Length > 8)
            {
                (data[0], data[1], data[2], data[3]) = (data[1], 0, 0, Tag);
                if (MotionCodec.Decode(data, Tag, out var frame)) Moved?.Invoke(count, frame);
            }
            else if (data[0] == Radar && data.Length >= 4 + count * 7)
            {
                var dots = new CityDot[count];
                for (int i = 0, at = 4; i < count; i++, at += 7)
                    dots[i] = new CityDot { id = BitConverter.ToUInt16(data, at), x = BitConverter.ToInt16(data, at + 2) / 4.0, z = BitConverter.ToInt16(data, at + 4) / 4.0, heading = data[at + 6] / 256.0 * 360 };
                Dots?.Invoke(dots);
            }
            else if (data[0] == Traffic && data[1] == 1 && data.Length == 12 + count * 10)
            {
                var cars = new CityCar[count];
                for (int i = 0, at = 12; i < count; i++, at += 10)
                    cars[i] = new CityCar
                    {
                        id = BitConverter.ToUInt16(data, at), path = BitConverter.ToUInt16(data, at + 2), distance = BitConverter.ToUInt16(data, at + 4) / 16.0,
                        speed = data[at + 6] / 4.0, flags = data[at + 7], model = data[at + 8], lateral = (sbyte)data[at + 9] / 10.0,
                    };
                Cars?.Invoke(BitConverter.ToUInt32(data, 4), BitConverter.ToUInt32(data, 8), cars);
            }
        }

        public void Dispose()
        {
            ended = true;
            socket.Close();
        }
    }

    public sealed partial class Lobby
    {
        /// <summary>The lobby names the game server that runs 卡丁城; from there on everything goes over that one (race-host.ts enterCityOnNode).</summary>
        internal async Awaitable<CityLink> City(Action<string> stage, Func<bool> wanted)
        {
            stage("正在分配卡丁城服务器…");
            var host = await Ask(new JObject { ["type"] = "city-host" });
            if (!wanted()) throw new OperationCanceledException();
            stage($"正在连接卡丁城服务器「{(string)host["name"]}」…");
            string at = (string)host["origin"] ?? origin;
            if (origin.StartsWith("https:") && !at.StartsWith("https:")) throw new LobbyException("WebSocket connection failed");
            var socket = new RoomSocket();
            var pumped = Pumped(socket);
            try
            {
                var welcome = await socket.Connect(at, "/multiplayer/ws", Hello((string)host["ticket"]));
                if ((string)welcome["playerId"] != PlayerId) throw new LobbyException("比赛服务器身份未确认");
                if (!wanted()) throw new OperationCanceledException();
                return new CityLink(socket);
            }
            catch (Exception) { socket.Close(); throw; }
            finally { pumped.enabled = false; UnityEngine.Object.Destroy(pumped); }
        }

        /// <summary>While it connects nobody else pumps it.</summary>
        Pumping Pumped(RoomSocket socket)
        {
            var pumping = pump.gameObject.AddComponent<Pumping>();
            pumping.socket = socket;
            return pumping;
        }

        sealed class Pumping : MonoBehaviour { public RoomSocket socket; void Update() => socket.Pump(); }
    }
}
