using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using Newtonsoft.Json;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649  // filled in from catalog.json (tools/export.py)
    [Serializable] public class PackEntry { public string id, hash; public int bytes; }
    [Serializable] public class TrackEntry : PackEntry
    {
        public string title, theme, category;
        /// <summary>The name of a track without a picture, which stands in its place.</summary>
        public string folder;
        public int difficulty, laps, card, favoriteTheme;
        public long favoriteTrack;
        public bool reverse, item;
    }
    [Serializable] public class KartEntry : PackEntry { public string title; public int pose; }
    /// <summary>`goggles`: the shape of the head, where goggles have one of their own for it.</summary>
    [Serializable] public class RiderEntry : PackEntry { public string goggles; }
    [Serializable] public class ThemeEntry { public string id, title; }
    [Serializable] public class ColorEntry { public int id; public int[] primary, high; }
    [Serializable] public class OwnDye { public int id, dye; }
#pragma warning restore 0649

    /// <summary>What can be raced: the catalogue, and its packs in the cache or on the update server.</summary>
    public static partial class Content
    {
        [Serializable] class Catalog { public TrackEntry[] tracks, more, doubles; public ThemeEntry[] themes; public KartEntry[] karts; public RiderEntry[] riders; public PackEntry[] items, itemTracks, wear, driving, sounds, solo; public ColorEntry[] paints, dyes; public OwnDye[] ownDyes; }

        // Downloaded packs above this are dropped again, those not used for longest first. A computer keeps them all: its window 资源下载 deletes them.
        static readonly long CacheLimit = Application.isMobilePlatform ? 1500L << 20 : long.MaxValue;

        static Catalog catalog;
        static TrackEntry[] everything;
        static Dictionary<string, TrackEntry> tracks;
        static Dictionary<string, KartEntry> karts;
        static Dictionary<string, RiderEntry> riders;
        static readonly Dictionary<int, int> uniformModels = new();
        static Dictionary<string, PackEntry> wear, sounds;

        public static TrackEntry[] Tracks => catalog.tracks;
        /// <summary>These and those the web client has but this one cannot open yet, in its order.</summary>
        public static TrackEntry[] Everything => everything ??= catalog.tracks.Concat(catalog.more ?? Array.Empty<TrackEntry>()).OrderBy(track => track.card).ToArray();
        public static TrackEntry Known(string id) => Track(id) ?? Everything.FirstOrDefault(track => track.id == id);
        public static ThemeEntry[] Themes => catalog.themes;
        public static TrackEntry Track(string id) => id != null && tracks.TryGetValue(id, out var entry) ? entry : null;
        public static KartEntry Kart(int itemId) => karts.TryGetValue(itemId.ToString(), out var entry) ? entry : null;
        /// <summary>The character a kart turns into.</summary>
        public static PackEntry Linked(int itemId) => riders.TryGetValue($"linked-{itemId}-0", out var entry) ? entry : null;
        public static PackEntry Rider(int itemId, int pose) => riders.TryGetValue($"{itemId}-{pose}", out var entry) ? entry : null;
        /// <summary>A uniform is made for a particular character and pose. Some do not have a matching model.</summary>
        public static PackEntry Rider(int itemId, int pose, int uniform) => uniform > 0 && riders.TryGetValue($"uniform-{uniform}-{itemId}-{pose}", out var entry) ? entry : null;
        /// <summary>For a preview only. Prefer the selected driver, then a starter or the first matching driver.</summary>
        internal static int UniformModel(int uniform, int character = 0) =>
            character > 0 && Rider(character, 1, uniform) != null ? character : uniformModels.GetValueOrDefault(uniform);

        /// <summary>Use the same clothes on foot, at the wheel and on other players. A missing optional pack must not change the kart or driver.</summary>
        internal static async Awaitable<PackData> LoadRider(int character, int pose, int uniform, string server, int linked = 0, CancellationToken stop = default)
        {
            if (linked == 0 && Rider(character, pose, uniform) is { } dressed)
            {
                try { return await Get("riders", dressed, server, stop: stop); }
                catch (Exception error) when (error is IOException or InvalidDataException)
                {
                    Debug.LogWarning($"{dressed.id}: {error.Message}");
                    stop.ThrowIfCancellationRequested();
                }
            }
            var standard = linked > 0 ? Linked(linked) : Rider(character, pose) ?? Rider(2, pose);
            return standard == null ? null : await Get("riders", standard, server, stop: stop);
        }

        /// <summary>fx, sounds, box-(theme): for item races (tools/item_content.py).</summary>
        public static PackEntry Item(string id) => catalog.items?.FirstOrDefault(entry => entry.id == id);
        /// <summary>The boxes and traps of a track, null when it has none.</summary>
        public static PackEntry ItemTrack(string id) => catalog.itemTracks?.FirstOrDefault(entry => entry.id == id);
        /// <summary>common, karts, roads, booster-(number): what karts show while they are driven (tools/driving_content.py).</summary>
        public static PackEntry Driving(string id) => catalog.driving?.FirstOrDefault(entry => entry.id == id);
        /// <summary>common, karts, tracks, engine-(name), around-(number): what karts and tracks sound like (tools/sound_content.py).</summary>
        public static PackEntry Sound(string id) => sounds.TryGetValue(id, out var entry) ? entry : null;
#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal static IEnumerable<PackEntry> DevSoundPacks => sounds.Values;
#endif
        /// <summary>speeds and what else only races of one's own need (tools/solo_content.py).</summary>
        public static PackEntry Solo(string id) => catalog.solo?.FirstOrDefault(entry => entry.id == id);
        /// <summary>What a driver wears besides, by kind and item: goggle-12 (tools/wear.py).</summary>
        public static PackEntry Wear(string id) => wear.TryGetValue(id, out var entry) ? entry : null;
        public static string Goggles(string rider) => riders.TryGetValue(rider, out var entry) ? entry.goggles : null;
        public static ColorEntry Paint(int id) => catalog.paints.FirstOrDefault(color => color.id == id);
        /// <summary>The dye, or the character's own when none is worn.</summary>
        public static ColorEntry Dye(int id, int character)
        {
            if (id == 0) id = catalog.ownDyes.FirstOrDefault(own => own.id == character)?.dye ?? 0;
            return catalog.dyes.FirstOrDefault(color => color.id == id);
        }

        public static async Awaitable Open()
        {
            if (catalog != null) return;
            _ = Cache;
            await GameLanguage.Load();
            byte[] file = await GamePack.Read("catalog.json");
            Reading?.Invoke("catalog.json", file.Length, file.Length);
            var read = JsonConvert.DeserializeObject<Catalog>(Encoding.UTF8.GetString(file));
            if (read.tracks is not { Length: > 0 }) throw new InvalidDataException("catalog.json 里没有赛道，请先运行 kart-client/tools/export.py。");
            // Doubles are second names of tracks that the picker hides, as the web's: a room, a replay or a random pick can name one.
            tracks = read.tracks.Concat(read.doubles ?? Array.Empty<TrackEntry>()).ToDictionary(entry => entry.id);
            karts = read.karts.ToDictionary(entry => entry.id);
            riders = read.riders.ToDictionary(entry => entry.id);
            uniformModels.Clear();
            foreach (string key in riders.Keys)
            {
                if (!key.StartsWith("uniform-", StringComparison.Ordinal)) continue;
                var fields = key.Split('-');
                if (fields.Length != 4 || fields[3] != "1" || !int.TryParse(fields[1], out int uniform) || !int.TryParse(fields[2], out int character)) continue;
                if (!uniformModels.TryGetValue(uniform, out int current) || character < current) uniformModels[uniform] = character;
            }
            wear = (read.wear ?? Array.Empty<PackEntry>()).ToDictionary(entry => entry.id);
            sounds = (read.sounds ?? Array.Empty<PackEntry>()).ToDictionary(entry => entry.id);
            await ItemCatalog.Load();
            await OpenMusic();
            catalog = read;
        }

        /// <summary>Which file is being read, how much of it is here, and how large it is.</summary>
        public static event Action<string, long, long> Reading;

        static readonly HashSet<string> coming = new();
        /// <summary>Of its own in every window of the game: two of them fetch the same packs at the same moment for a race.</summary>
        static readonly string partName = $".{Guid.NewGuid():N}.part";
        static string cache;
        /// <summary>Asked for on the main thread first (Open); the unpacking runs beside it.</summary>
        static string Cache => cache ??= Path.Combine(Application.persistentDataPath, "packs");
        static string Cached(PackEntry entry)
        {
            string hash = entry?.hash;
            if (hash == null || hash.Length is not (16 or 32) || !hash.All(Uri.IsHexDigit))
                throw new InvalidDataException("资源目录中的文件校验码无效");
            return Path.Combine(Cache, hash);
        }

        /// <summary>It can be opened without the server.</summary>
        public static bool Here(PackEntry entry) => File.Exists(Cached(entry));

        /// <summary>
        /// Opens a pack of `folder` (tracks, karts, riders, items, items/tracks, wear, driving, sounds, solo). One that is not here comes from the update by its hash;
        /// what arrives must be exactly the file the catalogue names. Whoever needs it no more (`stop`) still lets it come here, for the next time,
        /// but does not have it opened.
        /// </summary>
        public static async Awaitable<PackData> Get(string folder, PackEntry entry, string server, Action<float> progress = null, CancellationToken stop = default)
        {
            string place = Cached(entry);
            for (bool again = false; ; again = true)
            {
                await Bring(folder, entry, progress);
                stop.ThrowIfCancellationRequested();
                Reading?.Invoke($"{entry.id}.kpk", entry.bytes, entry.bytes);
                await Awaitable.BackgroundThreadAsync();
                try
                {
                    byte[] packed = File.ReadAllBytes(place);
                    // Files are damaged where they lie, too, and the physics would open many a damaged road without a word.
                    using (var hash = SHA256.Create())
                        if (Names(entry, hash.ComputeHash(packed)))
                        {
                            File.SetLastWriteTimeUtc(place, DateTime.UtcNow);
                            return new PackData(packed);
                        }
                    File.Delete(place);
                    if (again) throw new IOException("下载的资源保存后损坏了，请检查存储空间后再试");
                }
                finally { await Awaitable.MainThreadAsync(); }
            }
        }

        /// <summary>Whether the catalogue means the file with this check sum.</summary>
        static bool Names(PackEntry entry, byte[] hash) => BitConverter.ToString(hash).Replace("-", "").StartsWith(entry.hash, StringComparison.OrdinalIgnoreCase);

        /// <summary>Fetches it when it is not here yet.</summary>
        static async Awaitable Bring(string folder, PackEntry entry, Action<float> progress = null)
        {
            string place = Cached(entry);
            if (Here(entry)) return;
            while (!coming.Add(entry.hash)) await Awaitable.NextFrameAsync();  // two racers may wear the same
            try { if (!File.Exists(place)) await Download(AddressOf(folder, entry), entry, place, progress); }
            finally { coming.Remove(entry.hash); }
        }

        static string AddressOf(string folder, PackEntry entry)
        {
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            // Exercise the same download, verification and cache eviction paths without a running server.
            if (!string.IsNullOrEmpty(KartBase.Files.DevFolder))
            {
                string file = entry.id + (entry is SongEntry ? ".ogg" : ".kpk");
                string content = Environment.GetEnvironmentVariable("KARTSIM_CONTENT");
                if (string.IsNullOrEmpty(content)) content = Path.Combine(KartBase.Files.DevFolder, "Content");
                return new Uri(Path.GetFullPath(Path.Combine(content, folder, file))).AbsoluteUri;
            }
#endif
            return KartBase.Files.AddressOf(entry.hash);
        }

        // Keep the origin API from the installed 1.1.0 player. Changing its
        // address would also change the update identity and invalidate caches.
        const string ResourceHost = "https://kartweb.org";
        static float retryCdnAt;
        static bool checkingCdn;

        static async Awaitable Download(string address, PackEntry entry, string place, Action<float> progress)
        {
            Directory.CreateDirectory(Cache);
#if UNITY_IOS && !UNITY_EDITOR
            UnityEngine.iOS.Device.SetNoBackupFlag(Cache);
#endif
            string part = place + partName;
            bool useCdn = address.StartsWith(KartBase.Home.Address + "/kart-client/files/", StringComparison.Ordinal)
                && !checkingCdn && Time.realtimeSinceStartup >= retryCdnAt;
            try
            {
                string failure = null;
                if (useCdn)
                {
                    // After an outage, let just one of the parallel downloads probe the CDN.
                    bool probe = retryCdnAt > 0;
                    if (probe) checkingCdn = true;
                    try
                    {
                        string url = ResourceHost + address.Substring(KartBase.Home.Address.Length) + ".bin";
                        failure = await Receive(url, entry, part, progress, true);
                        if (failure != null)
                        {
                            retryCdnAt = Time.realtimeSinceStartup + 60;
                            File.Delete(part);
                        }
                        else if (probe) retryCdnAt = 0;
                    }
                    finally { if (probe) checkingCdn = false; }
                }
                if (!useCdn || failure != null)
                    failure = await Receive(address, entry, part, progress, false);
                if (failure != null) throw new IOException(failure);
                await Awaitable.BackgroundThreadAsync();
                try
                {
                    MakeRoom(entry.bytes);
                    try { File.Move(part, place); }
                    catch (IOException) when (File.Exists(place)) { File.Delete(part); }  // the other window was quicker
                }
                finally { await Awaitable.MainThreadAsync(); }
            }
            finally { File.Delete(part); }
        }

        // Return only transfer and content failures. Disk errors and a cancelled
        // progress callback must reach the caller without starting another request.
        static async Awaitable<string> Receive(string address, PackEntry entry, string part, Action<float> progress, bool cdn)
        {
            using (var request = new UnityWebRequest(address, "GET") { downloadHandler = new DownloadHandlerFile(part) { removeFileOnAbort = true }, redirectLimit = 0 })
            {
                var sent = request.SendWebRequest();
                ulong before = 0;
                float quiet = 0;
                while (!sent.isDone)
                {
                    quiet = request.downloadedBytes > before ? 0 : quiet + Time.unscaledDeltaTime;
                    before = request.downloadedBytes;
                    if (quiet > (cdn && before == 0 ? 8 : 20) || before > (ulong)entry.bytes) { request.Abort(); break; }
                    progress?.Invoke((float)before / Mathf.Max(1, entry.bytes));
                    Reading?.Invoke($"{entry.id}.kpk", (long)before, entry.bytes);
                    await Awaitable.NextFrameAsync();
                }
                // A web server that has no packs may answer with the page of the web client.
                bool page = request.GetResponseHeader("Content-Type")?.StartsWith("text/html", StringComparison.OrdinalIgnoreCase) == true;
                if (request.result == UnityWebRequest.Result.DataProcessingError) throw new IOException(request.error);
                if (request.result != UnityWebRequest.Result.Success || page)
                    return page || request.responseCode is 404 or 403 ? "服务器上没有这个资源包" : "资源下载失败，请检查网络后再试";
            }
            await Awaitable.BackgroundThreadAsync();
            try
            {
                using var hash = SHA256.Create();
                using var file = File.OpenRead(part);
                if (file.Length != entry.bytes || !Names(entry, hash.ComputeHash(file)))
                    return "服务器上的资源和这个版本的游戏不一致";
                return null;
            }
            finally { await Awaitable.MainThreadAsync(); }
        }

        static void MakeRoom(long wanted)
        {
            foreach (var left in new DirectoryInfo(Cache).GetFiles("*.part")) if (left.LastWriteTimeUtc < DateTime.UtcNow.AddDays(-1)) left.Delete();
            var files = new DirectoryInfo(Cache).GetFiles().Where(file => file.Extension == "").OrderBy(file => file.LastWriteTimeUtc).ToList();
            long size = files.Sum(file => file.Length) + wanted;
            foreach (var file in files)
            {
                if (size <= CacheLimit) return;
                size -= file.Length;
                file.Delete();
            }
        }

        /// <summary>
        /// The driving physics reads one file for a track with a kart: the track's part up to the kart, the kart's, the rest.
        /// Whoever opens the physics removes it again. `mode`: the room's speed, or how a race of one's own is driven (SpeedLevels.Load before); `pet` the flying pet's item; `tuning` what the garage has done to it.
        /// </summary>
        public static string WriteScene(PackData track, PackData kart, SoloMode mode, int pet = 0, GarageTuning tuning = null, int? room = null)
        {
            if (kart.Document is not { physicsKart: { bytes: > 0 }, physicsKart4: { bytes: > 0 } }) throw new InvalidDataException("这辆车还不能在这种房间里用");
            string path = Path.Combine(Application.temporaryCachePath, $"race-{Guid.NewGuid():N}.kns");
            using var file = File.Create(path);
            file.Write(track.Bytes(track.Document.physicsHead));
            file.Write(SpeedLevels.Part(kart, mode, pet, tuning, room));
            file.Write(track.Bytes(track.Document.physicsTail));
            return path;
        }
    }

    /// <summary>An opened .kpk file: its document and the bytes that refers to.</summary>
    public sealed class PackData
    {
        public readonly PackDocument Document;
        byte[] bytes;
        readonly int blob;

        public PackData(byte[] packed)
        {
            // The last four bytes tell how long it was: 卡丁城 has 427 MB, which must not be there twice.
            bytes = new byte[BitConverter.ToUInt32(packed, packed.Length - 4)];
            using (var source = new GZipStream(new MemoryStream(packed), CompressionMode.Decompress))
                for (int at = 0, read; at < bytes.Length; at += read)
                    if ((read = source.Read(bytes, at, bytes.Length - at)) == 0) throw new InvalidDataException("a resource pack that ends too early");
            if (bytes.Length < 8 || Encoding.ASCII.GetString(bytes, 0, 4) != "KPK1") throw new InvalidDataException("not a resource pack");
            int length = BitConverter.ToInt32(bytes, 4);
            blob = 8 + length;
            Document = JsonConvert.DeserializeObject<PackDocument>(Encoding.UTF8.GetString(bytes, 8, length));
        }

        public ReadOnlySpan<byte> Bytes(PackBlob part) => new(bytes, blob + part.at, part.bytes);

        /// <summary>Everything has been made of it: what is large goes, the document stays.</summary>
        internal void Drop() => bytes = null;
    }
}
