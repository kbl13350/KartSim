using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649
    // tools/solo/speeds.ts
    [Serializable] public class NumberChange { public string name; public double by; }
    /// <summary>What a speed level changes in the numbers of the standard one; `variants`: in those of the Taiwanese variants.</summary>
    [Serializable] public class SpeedLevel { public string version; public int speed; public bool gauge, endless; public NumberChange[] changes, variants; }
    /// <summary>What a Taiwanese variant drives with at the levels of the old versions: the numbers of the kart it is of.</summary>
    [Serializable] public class VariantNumbers { public int id; public NumberChange[] numbers; }
    [Serializable] public class PackSpeeds { public SpeedLevel[] levels; public VariantNumbers[] variants; }
    public partial class PackDocument { public PackSpeeds speeds; }
#pragma warning restore 0649

    /// <summary>
    /// How a race of one's own is driven: the speed level, and alone or with the team gauge (ReadyOptions of the web client).
    /// Each way has records, a ghost and goals of its own.
    /// </summary>
    public readonly struct SoloMode : IEquatable<SoloMode>
    {
        public const string Now = "国服", Old = "韩服复古";
        public const int Standard = 7, Endless = 4;

        public readonly string version;
        public readonly int speed;
        /// <summary>`direct`: with the switch at 无限 a team race has team boosters from the beginning and no gauge.</summary>
        public readonly bool team, direct;

        public SoloMode(int speed, bool team, string version = Now, bool? direct = null) =>
            (this.speed, this.team, this.version, this.direct) = (speed, team, version, direct ?? speed == Endless);

        /// <summary>Under what its records are kept. The first way there was has the track's plain name.</summary>
        public string Key(string track) => speed == Standard && !team && version == Now ? track : $"{track}@{speed}{(team ? "t" : "")}{(version == Now ? "" : "r")}";

        /// <summary>The track and the way that `Key` made it of.</summary>
        public static (string track, SoloMode mode) Of(string key)
        {
            int at = key.LastIndexOf('@');
            return at < 0 ? (key, new(Standard, false)) : (key[..at], new(key[at + 1] - '0', key.IndexOf('t', at) > 0, key.EndsWith('r') ? Old : Now));
        }

        public string Label => $"{Name(speed)} [{(team ? "组队赛" : "个人赛")}]";
        /// <summary>speedS0 and on of the original's words; the old versions' levels are called like the new one's.</summary>
        static readonly string[] names = { "普通", "快速", "高速", "普通", "无限", "CGS", "真·无限", "标准速度", "标准速度" };
        public static string Name(int speed) => speed >= 0 && speed < names.Length ? names[speed] : speed.ToString();

        public bool Equals(SoloMode other) => (speed, team, version, direct) == (other.speed, other.team, other.version, other.direct);
        public override bool Equals(object other) => other is SoloMode mode && Equals(mode);
        public override int GetHashCode() => (speed, team, version, direct).GetHashCode();

        // ---- what the player has chosen, until the game is closed

        /// <summary>The switch 标准速度/无限 of the ready page; it counts only at the first choice of the settings.</summary>
        public static int Switch = Standard;
        public static bool Team;
        public static string Version = Now;
        public static int Setting = Standard;
        public static bool Switches => Version == Now && Setting == Standard;
        public static SoloMode Ready => new(Switches ? Switch : Setting, Team, Version, Switch == Endless);
    }

    /// <summary>The numbers a kart drives with at a speed level (h6 of the web client's generated/vehicle.js).</summary>
    static class SpeedLevels
    {
        static PackSpeeds table;

        public static async Awaitable Load(SoloMode mode, string server)
        {
            if (table != null || mode.version == SoloMode.Now && mode.speed is SoloMode.Standard or SoloMode.Endless) return;
            await PetDriving.Load(server);  // it knows the karts' start forces
            table = (await Content.Get("solo", Content.Solo("speeds") ?? throw new InvalidDataException("资源目录里没有速度参数"), server)).Document.speeds;
        }

        /// <summary>The kart's part of the driving data for this way of racing, with what its owner's garage has done to it and his flying pet adds.
        /// `room`: the speed of the room, whose name may ask for another level: without a gauge it stays without.</summary>
        public static byte[] Part(PackData kart, SoloMode mode, int pet, GarageTuning tuning = null, int? room = null)
        {
            int id = int.Parse(kart.Document.id);
            bool old = mode.version != SoloMode.Now, endless = !old && mode.speed == SoloMode.Endless;
            var level = endless || !old && mode.speed == SoloMode.Standard ? null : table.levels.First(one => one.version == mode.version && one.speed == mode.speed);
            var numbers = new KartNumbers(kart.Bytes(endless ? kart.Document.physicsKart4 : kart.Document.physicsKart));
            if (old) foreach (var number in Array.Find(table.variants, one => one.id == id)?.numbers ?? Array.Empty<NumberChange>()) numbers[number.name] = number.by;
            var (adds, start) = PetDriving.Of(pet, id);
            bool own = start?.added == true && !old;
            var (item, speed) = (numbers["startForwardAccelItem"], numbers["startForwardAccelSpeed"]);
            tuning?.Parts(numbers);
            if (adds != null) PetDriving.Add(numbers, adds);
            tuning?.Raise(numbers, room ?? mode.speed);
            (item, speed) = (numbers["startForwardAccelItem"] - item, numbers["startForwardAccelSpeed"] - speed);
            if (level != null)
            {
                foreach (var change in own ? level.variants : level.changes) numbers[change.name] += change.by;
                if (level.gauge) numbers["driftMaxGauge"] = 1;
                if (level.endless) numbers["normalBoosterTime"] = numbers["teamBoosterTime"] = PetDriving.Endless;
            }
            if (adds != null)
            {
                PetDriving.Start(numbers, start, adds, own);
                if (!own) { numbers["startForwardAccelItem"] += (float)item; numbers["startForwardAccelSpeed"] += (float)speed; }
            }
            else if (level != null && !old && !own && start != null && Array.Find(level.changes, change => change.name == "forwardAccel") is { } ahead)
            {
                // The start boost follows the level's force (speedLevelStartForces).
                void Follow(string name, double factor) => numbers[name] += (float)((factor == 0 ? 1 : factor) * ahead.by);
                Follow("startForwardAccelItem", start.startItem);
                Follow("startForwardAccelSpeed", start.startSpeed);
            }
            if (room == SoloMode.Endless) numbers["driftMaxGauge"] = 1;
            numbers.Boosters(mode.team, mode.direct);
            return numbers.Bytes;
        }
    }

    /// <summary>The numbers in a kart's part of the driving data (tools/content.py), where they lie.</summary>
    sealed class KartNumbers
    {
        readonly Dictionary<string, int> places = new();
        readonly int flags;
        public byte[] Bytes { get; }

        public KartNumbers(ReadOnlySpan<byte> part)
        {
            Bytes = part.ToArray();
            // The end of the track's part, then VEHI, how many numbers, and for each its name in UTF-16 with its length before it.
            flags = Read("VEHI", 0) + 5 * 8;  // behind the box
            Read("MULT", flags);  // what counts among others
        }

        int Read(string block, int from)
        {
            int at = from + Bytes.AsSpan(from).IndexOf(Encoding.ASCII.GetBytes(block)) + 8;
            for (int left = BitConverter.ToInt32(Bytes, at - 4); left > 0; left--)
            {
                int length = BitConverter.ToInt32(Bytes, at) * 2;
                places[Encoding.Unicode.GetString(Bytes, at + 4, length)] = at += 4 + length;
                at += 8;
            }
            return at;
        }

        public bool Has(string name) => places.ContainsKey(name);
        public double this[string name]
        {
            get => BitConverter.ToDouble(Bytes, places[name]);
            set => BitConverter.TryWriteBytes(Bytes.AsSpan(places[name]), (double)(float)value);
        }

        public void Boosters(bool team, bool direct)
        {
            BitConverter.TryWriteBytes(Bytes.AsSpan(flags), team ? 1 : 0);
            BitConverter.TryWriteBytes(Bytes.AsSpan(flags + 4), direct ? 1 : 0);
        }
    }
}
