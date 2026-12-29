using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;

namespace KartBase
{
    public static class Files
    {
        public static string DevFolder { get; internal set; }
        internal static string Root, Server;
        static Dictionary<string, Blob> table = new();
        static readonly Dictionary<string, Task<string>> loading = new();
        static readonly HashSet<string> verified = new();
        static readonly SemaphoreSlim slots = new(3);
        static string desktop;
        public static long Bytes => table.Values.Where(x => Here(x.name)).Sum(x => x.bytes);
        public static string AddressOf(string hash)
        {
            if (!Storage.Hash(hash)) throw new InvalidDataException("资源摘要格式错误");
            return Server + "/files/" + hash.Substring(0, 2) + "/" + hash;
        }
        public static string Folder(string name) => name == "webui" ?
            DevFolder != null ? Path.Combine(DevFolder, "Unity/DesktopOnly/webui") : desktop : null;
        static string Local(Blob item) => Path.Combine(Root, "objects", item.hash);
        static string DevPath(string name)
        {
            if (!Storage.Relative(name)) throw new InvalidDataException("无效文件路径");
            return Path.Combine(DevFolder, "Game", name);
        }
        public static bool Has(string name) => DevFolder != null ? File.Exists(DevPath(name)) : table.ContainsKey(name);
        public static bool Here(string name) => DevFolder != null ? Has(name) :
            table.TryGetValue(name, out var item) && File.Exists(Local(item)) && new FileInfo(Local(item)).Length == item.bytes;

        public static async Awaitable<byte[]> Read(string name)
        {
            var path = await PathOf(name);
            return await File.ReadAllBytesAsync(path);
        }

        public static async Awaitable<string> PathOf(string name)
        {
            if (DevFolder != null) return DevPath(name);
            if (!table.TryGetValue(name, out var item)) throw new FileNotFoundException("更新里找不到 " + name);
            return await Fetch(item);
        }

        internal static void Reset(string root, string url)
        {
            DevFolder = null;
            Root = root;
            Server = url;
            verified.Clear();
            table.Clear();
            desktop = null;
            Directory.CreateDirectory(Path.Combine(root, "objects"));
            Directory.CreateDirectory(Path.Combine(root, "trees"));
        }

        // Calls are made on Unity's main thread. A race can ask for a file while the background queue already owns it.
        static async Task<string> Fetch(Blob item)
        {
            if (verified.Contains(item.hash) && File.Exists(Local(item))) return Local(item);
            if (loading.TryGetValue(item.hash, out var pending)) return await pending;
            var task = Download(item);
            loading.Add(item.hash, task);
            try { return await task; }
            finally { loading.Remove(item.hash); }
        }

        internal static long Done, Total;
        static readonly Dictionary<string, long> progress = new();
        internal static long Received => Done + progress.Values.Sum();
        const string ResourceHost = "https://kartweb.org";
        static float retryCdnAt;
        static bool checkingCdn;

        static async Task<string> Download(Blob item)
        {
            await slots.WaitAsync();
            string path = Local(item), temp = path + ".part";
            bool probe = false;
            try
            {
                if (await Task.Run(() => Storage.Valid(path, item)))
                {
                    verified.Add(item.hash);
                    return path;
                }
                // AddressOf remains the canonical URL for old and new game code.
                // Both paths serve identical bytes, so a partial file can use either.
                string address = AddressOf(item.hash);
                bool production = Server == Home.Address + "/kart-client";
                bool useCdn = production && !checkingCdn && Time.realtimeSinceStartup >= retryCdnAt;
                probe = useCdn && retryCdnAt > 0;
                if (probe) checkingCdn = true;
                int attempts = production ? (useCdn ? 2 : 1) : 3;
                for (int attempt = 0; attempt < attempts; ++attempt)
                {
                    if (useCdn && attempt == 1) retryCdnAt = Time.realtimeSinceStartup + 60;
                    if (File.Exists(temp) && new FileInfo(temp).Length >= item.bytes)
                    {
                        if (await Task.Run(() => Storage.Valid(temp, item))) break;
                        File.Delete(temp);
                    }
                    long offset = File.Exists(temp) ? new FileInfo(temp).Length : 0;
                    bool alias = useCdn && attempt == 0;
                    string url = alias ? ResourceHost + address.Substring(Home.Address.Length) + ".bin" : address;
                    using var request = new UnityWebRequest(url, UnityWebRequest.kHttpVerbGET);
                    request.timeout = 120;
                    request.redirectLimit = 0;
                    if (offset > 0) request.SetRequestHeader("Range", "bytes=" + offset + "-");
                    request.downloadHandler = new DownloadHandlerFile(temp, offset > 0) { removeFileOnAbort = false };
                    float started = Time.realtimeSinceStartup;
                    var op = request.SendWebRequest();
                    while (!op.isDone)
                    {
                        long count = offset + (long)request.downloadedBytes;
                        if (count > item.bytes || (alias && count == offset && Time.realtimeSinceStartup - started > 8))
                        {
                            request.Abort();
                            break;
                        }
                        progress[item.hash] = count;
                        await Awaitable.NextFrameAsync();
                    }
                    progress.Remove(item.hash);
                    if (request.result == UnityWebRequest.Result.DataProcessingError) throw new IOException(request.error);
                    bool partial = request.responseCode == 206 &&
                        request.GetResponseHeader("Content-Range")?.StartsWith($"bytes {offset}-", StringComparison.Ordinal) == true;
                    bool full = request.responseCode == 200 && offset == 0;
                    bool page = request.GetResponseHeader("Content-Type")?.StartsWith("text/html", StringComparison.OrdinalIgnoreCase) == true;
                    if (page || (!partial && !full))
                    {
                        // Strip the failed alias response but keep the previously
                        // downloaded prefix for a Range request to the original URL.
                        bool reset = !alias && request.responseCode is 416 or 200 or 206;
                        string why = request.error;
                        request.Dispose();
                        if (reset) File.Delete(temp);
                        else if (File.Exists(temp))
                        {
                            using var part = File.OpenWrite(temp);
                            if (part.Length > offset) part.SetLength(offset);
                        }
                        if (attempt + 1 == attempts) throw new IOException("资源下载失败 " + why);
                        continue;
                    }
                    if (request.result != UnityWebRequest.Result.Success)
                    {
                        if (attempt + 1 == attempts) throw new IOException("资源下载失败 " + request.error);
                        continue;
                    }
                    if (await Task.Run(() => Storage.Valid(temp, item)))
                    {
                        if (alias && probe) retryCdnAt = 0;
                        break;
                    }
                    File.Delete(temp);
                }
                if (!File.Exists(temp) || !await Task.Run(() => Storage.Valid(temp, item)))
                    throw new IOException("下载文件校验失败，请重试");
                if (File.Exists(path)) File.Delete(path);
                File.Move(temp, path);
                verified.Add(item.hash);
                return path;
            }
            finally
            {
                if (probe) checkingCdn = false;
                progress.Remove(item.hash);
                slots.Release();
            }
        }

        internal static async Task Prepare(Release release, Installed app, Func<long,Task> confirm, bool retry, bool localOnly)
        {
            var required = release.Required(app).GroupBy(x => x.hash).Select(g => g.First()).ToArray();
            Total = required.Sum(x => x.bytes);
            Done = 0;
            long[] sizes = await Task.Run(() => required.Select(x => Storage.Remaining(Local(x), x)).ToArray());
            long missing = sizes.Sum();
            if (localOnly && missing > 0) throw new IOException("缓存不完整，请联网更新");
            for (int i = 0; i < required.Length; ++i)
                if (sizes[i] == 0) verified.Add(required[i].hash);
            if (missing > 30 * 1024 * 1024) await confirm(missing);
            async Task One(Blob item)
            {
                await Fetch(item);
                Done += item.bytes;
            }
            await Task.WhenAll(required.Select(One));
            desktop = Path.Combine(Root, "trees", release.serial.ToString());
            await Task.Run(() =>
            {
                if ((retry || !File.Exists(Path.Combine(desktop, "webui.json"))) && Directory.Exists(desktop))
                    Directory.Delete(desktop, true);
                Storage.Extract(desktop, release.Target.folders, Local);
            });
            table = release.files.ToDictionary(x => x.name, StringComparer.Ordinal);
        }

        internal static string Ready(Blob item) => verified.Contains(item.hash) ? Local(item) :
            throw new InvalidDataException("资源未就绪");

        internal static async Task Preload()
        {
            foreach (var item in table.Values.Where(x => !x.start))
            {
                try { await Fetch(item); }
                catch (Exception ex) { Debug.LogWarning(item.name + " " + ex.Message); }
            }
        }

        internal static void Collect(Release current, Release previous, Release pending)
        {
            var keep = new HashSet<string>();
            foreach (var release in new[] { current, previous, pending })
            {
                if (release == null) continue;
                foreach (var item in release.files.Concat(release.Target.folders))
                    keep.Add(item.hash);
                keep.Add(release.physics.hash);
                keep.Add(release.Target.art.hash);
                keep.Add(release.Target.code.hash);
            }
            foreach (var path in Directory.GetFiles(Path.Combine(Root, "objects")))
            {
                string hash = path.EndsWith(".part", StringComparison.Ordinal) ? Path.GetFileNameWithoutExtension(path) : Path.GetFileName(path);
                if (Storage.Hash(hash) && !keep.Contains(hash)) File.Delete(path);
            }
            foreach (var path in Directory.GetDirectories(Path.Combine(Root, "trees")))
            {
                string name = path.EndsWith(".tmp", StringComparison.Ordinal) ? Path.GetFileNameWithoutExtension(path) : Path.GetFileName(path);
                if (long.TryParse(name, out long id) && id != current.serial && id != previous?.serial && id != pending?.serial)
                    Directory.Delete(path, true);
            }
        }
    }
}
