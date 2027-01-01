using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// A recording as the original keeps it, a .ksv file (game/ghost/ksv-codec.ts and timeattack/ghost-ksv-export.ts of the web
    /// client): who drove which kart, and ten times a second where it was. The clock of a recording begins with the countdown.
    /// </summary>
    public sealed class Ksv
    {
        /// <summary>From the start of a recording to GO.</summary>
        public const int GoMs = 7000;
        const int Every = 100;
        const uint Seed = 912888630;

        /// <summary>Where the kart was, in the numbers of the file: the wire's frame, metres times 10 (upwards 50, from 590 down) and turns times 10000.</summary>
        public struct Stamp
        {
            public int time, x, y, z, w, qx, qy, qz, status;
            public readonly int Ms => time * Every;
            public readonly Vector3 Point => Wire.Point(new Vector3(x / 10f, y / 10f, (float)(z / 50f) + 590));
            public readonly Quaternion Turn => Wire.Turn(new Quaternion(qx / 10000f, qy / 10000f, qz / 10000f, w / 10000f));
        }

        public sealed class Player
        {
            public string name = "", club = "", plateText = "";
            public int kart, character, paint, dye, startSlot;
            /// <summary>The apparel field of modern files, also used by story drivers.</summary>
            public int uniform;
            /// <summary>The other things worn, by the slot of the garage (RiderWear); what no slot of ours has is in `other`.</summary>
            public Dictionary<int, int> worn = new();
            public Dictionary<string, int> other = new();
        }

        public int version = 12, contest = 9, days, time, bestMs, speed = 7;
        public string title = "", account = "", recorder = "", description = "", track = "";
        public bool official;
        public List<Player> players = new();
        public List<Stamp[]> records = new();

        // ---- the file

        static readonly string[] newNames = { "character", "paint", "dye", "kart", "4", "8", "9", "equ2", "11", "replay", "16", "equ3", "apparel", "equ4" };
        static readonly string[] oldNames = { "character", "paint", "kart", "4", "8", "9", "equ2", "11", "replay", "16", "equ3", "apparel", "equ4" };

        /// <summary>The checksum of the files: Adler-32 whose sums begin at 0.</summary>
        static uint Sum(ReadOnlySpan<byte> bytes, uint low = 0)
        {
            uint high = 0;
            foreach (byte one in bytes) { low = (low + one) % 65521; high = (high + low) % 65521; }
            return high << 16 | low;
        }

        static uint Mark(int version, bool header) => Sum(Encoding.ASCII.GetBytes($"KartRecord{version}{(header ? "Header" : "")}"));

        static void Cipher(Span<byte> bytes, uint seed)
        {
            var key = new byte[64];
            uint word = seed ^ 2222193601;
            for (int i = 0; i < 16; i++, word = unchecked(word - 2072773695)) BitConverter.TryWriteBytes(key.AsSpan(i * 4), word);
            for (int i = 0; i < bytes.Length; i++) bytes[i] ^= key[i & 63];
        }

        /// <summary>Heights above this need four bytes on the tracks that are so high.</summary>
        static bool High(string track) => track.Equals("transformer_r02", StringComparison.OrdinalIgnoreCase);

        /// <summary>Reads a file; an InvalidDataException tells the player what is wrong with it.</summary>
        public static Ksv Read(byte[] file)
        {
            byte[] body = Plain(file);
            // Which of the two widths the heights have shows only in the track's name, which comes later: the wrong one leaves bytes over.
            try { return Body(body, false); }
            catch (InvalidDataException) { return Body(body, true); }
        }

        /// <summary>What such a file holds, deciphered and unpacked. The lines of the story's drivers (.kap) are kept in the same way.</summary>
        internal static byte[] Plain(byte[] file)
        {
            if (file.Length < 10 || BitConverter.ToUInt32(file, 0) != file.Length - 4 || file[4] != 83) throw new InvalidDataException("这不是有效的 .ksv 录像文件。");
            byte[] body;
            try
            {
                int at = 10, length = -1;
                bool packed = (file[5] & 1) != 0;
                var rest = file.ToArray();
                if ((file[5] & 2) != 0) { at += 4; Cipher(rest.AsSpan(at + (packed ? 4 : 0)), BitConverter.ToUInt32(file, 10)); }
                if (packed) { length = BitConverter.ToInt32(file, at); at += 4; }
                body = rest[at..];
                if (packed)
                {
                    using var inflated = new MemoryStream();
                    using (var deflate = new DeflateStream(new MemoryStream(rest, at + 2, rest.Length - at - 2), CompressionMode.Decompress)) deflate.CopyTo(inflated);
                    body = inflated.ToArray();
                }
                if (length >= 0 && body.Length != length || Sum(body) != BitConverter.ToUInt32(file, 6)) throw new InvalidDataException("录像文件的校验失败，文件可能已损坏。");
            }
            catch (Exception error) when (error is ArgumentException or IndexOutOfRangeException) { throw new InvalidDataException("录像文件不完整。", error); }
            return body;
        }

        static Ksv Body(byte[] bytes, bool wide)
        {
            using var file = new BinaryReader(new MemoryStream(bytes));
            string Words()
            {
                int length = file.ReadInt32();
                if (length < 0 || length * 2L > bytes.Length) throw new InvalidDataException("录像文件不完整。");
                return Encoding.Unicode.GetString(file.ReadBytes(length * 2));
            }
            try
            {
                uint mark = file.ReadUInt32();
                int version = Array.Find(new[] { 8, 9, 11, 12 }, one => Mark(one, true) == mark);
                if (version == 0) throw new InvalidDataException("不支持这个版本的录像文件。");
                var its = new Ksv { version = version, title = Words() };
                file.ReadInt16();
                file.ReadByte();
                its.contest = file.ReadByte();
                file.ReadUInt64();
                (its.account, its.recorder) = (Words(), Words());
                (its.days, its.time) = (file.ReadUInt16(), file.ReadUInt16());
                file.ReadUInt32();
                its.official = file.ReadByte() == 1;
                (its.description, its.track) = (Words(), Words());
                file.ReadInt32();
                its.bestMs = file.ReadInt32();
                Words();
                file.ReadBytes(version >= 12 ? checked((int)file.ReadUInt32()) : 8);
                file.ReadByte();
                its.speed = version >= 9 ? file.ReadByte() : 7;
                if (version >= 12) file.ReadByte();
                for (uint left = file.ReadUInt32(); left > 0; left--)
                {
                    var player = new Player { name = Words(), club = Words() };
                    var names = version <= 9 ? oldNames : newNames;
                    foreach (string name in names)
                    {
                        int value = file.ReadInt16();
                        if (name == "kart") player.kart = value & 0xffff;  // the numbers of new karts do not fit the sign
                        else if (name == "character") player.character = value;
                        else if (name == "paint") { player.paint = value; if (version <= 9) player.dye = value; }
                        else if (name == "dye") player.dye = value;
                        else if (name == "apparel" && version > 9) player.uniform = value;
                        else if (int.TryParse(name, out int slot)) { if (value > 0) player.worn[slot] = value; }
                        else if (value != 0 && version > 9) player.other[name] = value;
                    }
                    player.plateText = Words();
                    player.startSlot = file.ReadByte();
                    file.ReadBytes(1 + 2 * (version <= 9 ? 6 : 8));
                    its.players.Add(player);
                }
                if (file.ReadUInt32() != Mark(version, false)) throw new InvalidDataException("不支持这个版本的录像文件。");
                for (int left = file.ReadInt32(); left > 0; left--)
                {
                    int count = file.ReadInt32();
                    if (count < 0 || count * 18L > bytes.Length) throw new InvalidDataException("录像文件不完整。");
                    var stamps = new Stamp[count];
                    for (int i = 0; i < count; i++)
                        stamps[i] = new Stamp { time = file.ReadInt16(), x = file.ReadInt16(), y = file.ReadInt16(), z = wide ? file.ReadInt32() : file.ReadInt16(),
                            w = file.ReadInt16(), qx = file.ReadInt16(), qy = file.ReadInt16(), qz = file.ReadInt16(), status = file.ReadUInt16() };
                    its.records.Add(stamps);
                }
                if (file.BaseStream.Position != bytes.Length || High(its.track) != wide) throw new InvalidDataException("录像文件的内容对不上。");
                return its;
            }
            catch (Exception error) when (error is EndOfStreamException or OverflowException or ArgumentException) { throw new InvalidDataException("录像文件不完整。", error); }
        }

        /// <summary>As a file of version 12, the newest there is.</summary>
        public byte[] Write()
        {
            var stream = new MemoryStream();
            var file = new BinaryWriter(stream);
            void Words(string text) { file.Write(text.Length); file.Write(Encoding.Unicode.GetBytes(text)); }
            uint names = 0, odd = 0, even = 0;
            foreach (var player in players) unchecked { names += Sum(Encoding.Unicode.GetBytes(player.name)); }
            foreach (var record in records)
                for (int i = 0; i < record.Length; i++) if ((i & 1) == 1) odd += (uint)record[i].status; else even += (uint)record[i].status;
            file.Write(Mark(12, true));
            Words(title);
            file.Write((short)0); file.Write((byte)255); file.Write((byte)contest);
            file.Write(names); file.Write(0u);
            Words(account); Words(recorder);
            file.Write((ushort)days); file.Write((ushort)time);
            file.Write(unchecked((odd << 16) + even));
            file.Write(official);
            Words(description); Words(track);
            file.Write(0); file.Write(bestMs);
            Words("");
            file.Write(4u); file.Write(0u);
            file.Write((byte)0); file.Write((byte)speed); file.Write((byte)0);
            file.Write((uint)players.Count);
            foreach (var player in players)
            {
                Words(player.name); Words(player.club);
                foreach (string name in newNames)
                    file.Write(unchecked((short)(name switch { "character" => player.character, "paint" => player.paint, "dye" => player.dye, "kart" => player.kart, "apparel" => player.uniform,
                        _ => int.TryParse(name, out int slot) ? player.worn.GetValueOrDefault(slot) : player.other.GetValueOrDefault(name) })));
                Words(player.plateText);
                file.Write((byte)player.startSlot);
                file.Write(new byte[1 + 2 * 8]);
            }
            file.Write(Mark(12, false));
            file.Write(records.Count);
            bool wide = High(track);
            foreach (var record in records)
            {
                file.Write(record.Length);
                foreach (var one in record)
                {
                    file.Write((short)one.time); file.Write((short)one.x); file.Write((short)one.y);
                    if (wide) file.Write(one.z); else file.Write((short)one.z);
                    file.Write((short)one.w); file.Write((short)one.qx); file.Write((short)one.qy); file.Write((short)one.qz); file.Write((ushort)one.status);
                }
            }
            var body = stream.ToArray();
            var packed = new MemoryStream();
            packed.Write(new byte[] { 0x78, 0xda });
            using (var deflate = new DeflateStream(packed, System.IO.Compression.CompressionLevel.Optimal, true)) deflate.Write(body);
            uint check = Adler(body);
            packed.Write(new[] { (byte)(check >> 24), (byte)(check >> 16), (byte)(check >> 8), (byte)check });
            var content = packed.ToArray();
            Cipher(content, Seed);
            var whole = new MemoryStream();
            var outer = new BinaryWriter(whole);
            outer.Write((uint)(14 + content.Length));
            outer.Write((byte)83); outer.Write((byte)3);
            outer.Write(Sum(body)); outer.Write(Seed); outer.Write(body.Length);
            outer.Write(content);
            return whole.ToArray();
        }

        /// <summary>zlib's own checksum: its low sum begins at 1.</summary>
        static uint Adler(ReadOnlySpan<byte> bytes) => Sum(bytes, 1);

        /// <summary>The name of a file to hand out (ghost-records.ts).</summary>
        public string FileName
        {
            get
            {
                string name = $"{track}_{(players.Count > 0 ? players[0].name : "")}_{bestMs}.ksv";
                foreach (char bad in "\\/:*?\"<>|") name = name.Replace(bad, '_');
                return name;
            }
        }

        // ---- the bits of a stamp (GD, RD, ID in generated/timeattack.js)

        public static int Status(in KartState state)
        {
            int kind = state.physicsState switch { 1 => 7, 2 => 3, 4 => 2, 3 or 5 or 6 or 7 or 8 => 1, 13 => 5, 14 => 6, 18 => 4, _ => 0 };
            return kind | (state.drifting != 0 ? 128 : 0) | (state.physicsState == 10 ? 8192 : 0) | (state.exceedActive != 0 ? 32768 : 0);
        }

        /// <summary>The state of the kart that the flames and the driver go by.</summary>
        public static int Booster(int status) => (status & 0x3000) == 0x2000 ? 10 : (status & 7) switch { 1 => 3, 2 => 4, 3 => 2, 4 => 18, 5 => 13, 6 => 14, 7 => 1, _ => 0 };
        /// <summary>The second state of a dual booster: 0, 1 or 3.</summary>
        public static int Dual(int status) => (status & 0x3000) switch { 0x1000 => 1, 0x2000 => 3, _ => 0 };
        public static bool Drifts(int status) => (status & 128) != 0;
        public static bool Exceeds(int status) => (status & 32768) != 0;

        // ---- recording (GhostPoseRecorder of ghost-runtime.ts)

        /// <summary>Writes a run down: where the kart was at each tenth of a second, between the two ticks around it.</summary>
        public sealed class Recorder
        {
            const int LongestMs = 600_000;
            readonly List<Stamp> stamps = new();
            int grid, before;
            Vector3 place;
            Quaternion turn;
            bool ended;

            /// <summary>The countdown, through which the kart stands where it starts.</summary>
            public void Begin(in KartState start)
            {
                stamps.Clear();
                ended = false;
                (place, turn) = (Wire.FromPoint(start.position), Wire.FromTurn(start.Rotation));
                stamps.Add(Of(0, place, turn, 0));
                for (grid = 0; grid <= GoMs; grid += Every) stamps.Add(Of(grid, place, turn, Status(start)));
                grid = before = GoMs;
            }

            public void Note(in KartState state)
            {
                int now = GoMs + state.raceMs;
                if (ended || now <= before) return;
                if (now >= LongestMs) { ended = true; return; }
                var (next, turned) = (Wire.FromPoint(state.position), Wire.FromTurn(state.Rotation));
                if (now - grid >= Every)
                {
                    grid += (now - grid) / Every * Every;
                    float part = (float)(grid - before) / (now - before);
                    stamps.Add(Of(grid, (next - place) * part + place, Quaternion.Slerp(turn, turned, part), Status(state)));
                }
                (place, turn, before) = (next, turned, now);
            }

            static Stamp Of(int ms, Vector3 at, Quaternion turn, int status)
            {
                static int Whole(float value) => (int)value;
                static float Within(float value) => Mathf.Clamp(value, -3000, 3000);
                return new Stamp { time = ms / Every, x = Whole(Within(at.x) * 10), y = Whole(Within(at.y) * 10), z = Whole((Mathf.Max(at.z, -10) - 590) * 50),
                    w = Whole(turn.w * 10000), qx = Whole(turn.x * 10000), qy = Whole(turn.y * 10000), qz = Whole(turn.z * 10000), status = status };
            }

            /// <summary>What was driven.</summary>
            public Stamp[] Stamps() => stamps.ToArray();
            public int Count => stamps.Count;
        }
    }
}
