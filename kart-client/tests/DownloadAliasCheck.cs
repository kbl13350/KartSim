// Compiled in a temporary directory by test_download_alias.py.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using KartBase;
using UnityEngine.Networking;

namespace UnityEngine
{
    static class Debug { public static void LogWarning(string message) => throw new Exception(message); }
    static class Time
    {
        public static float unscaledDeltaTime => 0.1f;
        public static float realtimeSinceStartup;
        public static void Advance() => realtimeSinceStartup += 61;
    }
    static class Mathf { public static int Max(int a, int b) => Math.Max(a, b); }
}

namespace UnityEngine.Networking
{
    class DownloadHandlerFile
    {
        public string path;
        public bool append, removeFileOnAbort;
        public DownloadHandlerFile(string path, bool append = false) => (this.path, this.append) = (path, append);
    }

    class UnityWebRequest : IDisposable
    {
        public enum Result { Success, ConnectionError, ProtocolError, DataProcessingError }
        public const string kHttpVerbGET = "GET";
        public static readonly Queue<(string url, int code, string body, int offset, Result result)> Replies = new();
        public int timeout, redirectLimit = 32, responseCode;
        public ulong downloadedBytes;
        public DownloadHandlerFile downloadHandler;
        public Result result;
        public string error => result.ToString();
        string url, range;
        bool done;
        public bool isDone { get { bool wasDone = done; done = true; return wasDone; } }
        public UnityWebRequest(string url, string verb) => this.url = url;
        public void SetRequestHeader(string key, string value) => range = value;
        public string GetResponseHeader(string key) =>
            key == "Content-Range" && responseCode == 206 ? "bytes 3-5/6" : null;
        public UnityWebRequest SendWebRequest()
        {
            var reply = Replies.Dequeue();
            if (url != reply.url || redirectLimit != 0 || downloadHandler.append != (reply.offset > 0)
                || range != (reply.offset > 0 ? $"bytes={reply.offset}-" : null))
                throw new Exception($"Unexpected request {url} {range}");
            responseCode = reply.code;
            result = reply.result;
            if (downloadHandler.append) File.AppendAllText(downloadHandler.path, reply.body);
            else File.WriteAllText(downloadHandler.path, reply.body);
            downloadedBytes = (ulong)reply.body.Length;
            return this;
        }
        public void Abort() => result = Result.ConnectionError;
        public void Dispose() { }
    }
}

namespace KartClient
{
    class PackEntry { public string id, hash; public int bytes; }
    class SongEntry : PackEntry { }
    public static partial class Content
    {
        static readonly HashSet<string> coming = new();
        static readonly string Cache = "packs", partName = ".part";
        static Action<string, long, long> Reading;
        static bool diskFull;
        static void MakeRoom(long size) { if (diskFull) throw new IOException("disk full"); }
        static string Cached(PackEntry entry) => Path.Combine(Cache, entry.hash);
        static bool Here(PackEntry entry) => File.Exists(Cached(entry));

        static async Task Expect<T>(Task task) where T : Exception
        {
            try { await task; }
            catch (T) { return; }
            throw new Exception($"Expected {typeof(T).Name}");
        }

        public static async Task Main()
        {
            const string data = "abcdef", server = "https://kartweb.app/kart-client";
            string key = Storage.Digest(Encoding.ASCII.GetBytes(data));
            string suffix = "/files/" + key.Substring(0, 2) + "/" + key;
            string url = server + suffix, alias = "https://kartweb.org/kart-client" + suffix + ".bin";
            var entry = new PackEntry { id = "one", hash = key, bytes = data.Length };
            var blob = new Blob { hash = key, bytes = data.Length };
            void Reply(string path, string body = data, int code = 200, int offset = 0,
                       UnityWebRequest.Result result = UnityWebRequest.Result.Success)
                => UnityWebRequest.Replies.Enqueue((path, code, body, offset, result));
            void Verify(string file)
            {
                if (!Storage.Valid(file, blob) || UnityWebRequest.Replies.Count != 0 || File.Exists(file + ".part"))
                    throw new Exception("Invalid transfer or unconsumed replies");
                File.Delete(file);
            }
            Files.Reset(".", server);
            if (Files.AddressOf(key) != url) throw new Exception("Changed the legacy API");
            Task BringOne() => Bring("tracks", entry);
            Reply(alias);
            await BringOne();
            await BringOne();  // cache hit
            Verify(Cached(entry));
            Reply(alias, "badbad");
            Reply(url);
            await BringOne();
            Verify(Cached(entry));
            Reply(url); // don't hit a broken edge again during the cooldown
            await BringOne();
            Verify(Cached(entry));
            UnityEngine.Time.Advance();
            Reply(alias);
            await BringOne();
            Verify(Cached(entry));
            Reply(alias, "", 404, result: UnityWebRequest.Result.ProtocolError);
            Reply(url, "", 503, result: UnityWebRequest.Result.ProtocolError);
            await Expect<IOException>(BringOne());
            UnityEngine.Time.Advance();
            Reply(alias);
            await Expect<OperationCanceledException>(Bring("tracks", entry, _ => throw new OperationCanceledException()));
            diskFull = true;
            Reply(alias);
            await Expect<IOException>(BringOne());
            diskFull = false;
            Files.DevFolder = Path.GetFullPath(".");
            Reply(new Uri(Path.GetFullPath("Content/tracks/one.kpk")).AbsoluteUri);
            await BringOne();
            Verify(Cached(entry));
            Files.DevFolder = null;

            string target = Path.Combine(".", "objects", key);
            Task Boot() => (Task)typeof(Files).GetMethod("Download", BindingFlags.Static | BindingFlags.NonPublic)
                .Invoke(null, new object[] { blob });
            Reply(alias, "abc", result: UnityWebRequest.Result.ConnectionError);
            Reply(url, "def", 206, 3);
            await Boot();
            Verify(target);
            Reply(url);
            await Boot();
            Verify(target);
            foreach (int code in new[] { 200, 404, 416 })
            {
                UnityEngine.Time.Advance();
                File.WriteAllText(target + ".part", "abc");
                Reply(alias, "oops", code, 3);
                Reply(url, "def", 206, 3);
                await Boot();
                Verify(target);
            }
            UnityEngine.Time.Advance();
            Reply(alias, "badbad");
            Reply(url);
            await Boot();
            Verify(target);
            UnityEngine.Time.Advance();
            Reply(alias);
            await Boot();
            Verify(target);
            Reply(alias, "", result: UnityWebRequest.Result.DataProcessingError);
            await Expect<IOException>(Boot());
            if (UnityWebRequest.Replies.Count != 0) throw new Exception("Missed expected requests");
            Files.Reset(".", "http://localhost:8000/kart-client");
            Reply("http://localhost:8000/kart-client" + suffix);
            await Boot();
            Verify(target);
            Console.WriteLine("CDN host, cooldown, cache hits, old paths, cancellation, validation, storage failures and byte ranges passed.");
        }
    }
}
