using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace KartBase
{
    public static class Home { public const string Address = "https://kartweb.app"; }
    public static class BaseInfo
    {
        public const int Generation = 1;
        public static string Version { get; internal set; }
        public static long Serial { get; internal set; }
        public static bool Updated { get; internal set; }
        public static string SystemName { get; internal set; }
    }

    // Plain data and file operations shared by the loader and the offline integration tests.
    [Serializable] internal sealed class Installed
    {
        public int generation;
        public long serial;
        public string version, code, physics;
        public string[] aot;
    }

    internal sealed class Blob
    {
        public string name, hash, source;
        public long bytes;
        public bool start;
        internal void Validate()
        {
            if (bytes <= 0 || !Storage.Hash(hash)) throw new InvalidDataException("文件索引损坏");
        }
    }

    internal sealed class Platform
    {
        public Blob code, art;
        public Blob[] folders = Array.Empty<Blob>();
    }

    internal sealed class Release
    {
        public int format, @base;
        public long serial;
        public string version, notes;
        public Blob physics;
        public Blob[] files;
        public Dictionary<string, Platform> systems;
        [JsonIgnore] internal byte[] Signed;
        [JsonIgnore] internal Platform Target;
        internal const int Limit = 4 * 1024 * 1024;
        const string Prefix = "KARTUPDATE1 ";

        internal static Release Parse(byte[] data, string platform, string modulus, string exponent)
        {
            if (data == null || data.Length > Limit) throw new InvalidDataException("更新清单大小异常");
            int n = Array.IndexOf(data, (byte)10);
            if (n < 1 || n > 1024) throw new InvalidDataException("更新清单格式错误");
            var header = Encoding.ASCII.GetString(data, 0, n);
            if (!header.StartsWith(Prefix, StringComparison.Ordinal) || string.IsNullOrEmpty(modulus))
                throw new InvalidDataException("缺少签名或更新公钥");
            byte[] signature = Convert.FromBase64String(header.Substring(Prefix.Length));
            using (var rsa = RSA.Create())
            {
                rsa.ImportParameters(new RSAParameters { Modulus = Convert.FromBase64String(modulus),
                    Exponent = Convert.FromBase64String(exponent) });
                if (rsa.KeySize < 3072 || !rsa.VerifyData(data, n + 1, data.Length - n - 1, signature,
                    HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1))
                    throw new InvalidDataException("更新签名校验失败");
            }
            var json = new UTF8Encoding(false, true).GetString(data, n + 1, data.Length - n - 1);
            var manifest = JObject.Parse(json, new JsonLoadSettings { DuplicatePropertyNameHandling = DuplicatePropertyNameHandling.Error })
                .ToObject<Release>();
            if (manifest == null || manifest.format != 1 || manifest.serial <= 0 || manifest.@base <= 0 ||
                string.IsNullOrWhiteSpace(manifest.version) || manifest.systems == null ||
                !manifest.systems.TryGetValue(platform, out var target) || target == null ||
                manifest.files == null || target.folders == null || target.code == null || target.art == null ||
                manifest.physics == null || !Storage.Hash(target.code.source))
                throw new InvalidDataException("没有适用的更新版本");
            manifest.Signed = data;
            manifest.Target = target;
            var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var entry in manifest.files)
            {
                if (entry == null || !Storage.Relative(entry.name) || !names.Add(entry.name))
                    throw new InvalidDataException("资源路径不正确或重复");
                entry.Validate();
            }
            if (!manifest.files.Any(x => x.name == "catalog.json" && x.start)) throw new InvalidDataException("缺少启动目录");
            foreach (var folder in target.folders)
            {
                if (folder == null || string.IsNullOrEmpty(folder.name) || !folder.name.StartsWith("webui/", StringComparison.Ordinal)
                    || folder.name.Split('/').Length != 2 || (folder.name != "webui/." && !Storage.Relative(folder.name))
                    || !names.Add(folder.name)) throw new InvalidDataException("桌面界面路径不正确");
                folder.Validate();
            }
            target.code.Validate();
            target.art.Validate();
            manifest.physics.Validate();
            return manifest;
        }

        internal string CheckGameAssembly(Assembly game, bool patchCode)
        {
            // Mono's GetName() also resolves CodeBase, which can fail on non-ASCII Windows paths.
            // FullName contains the assembly identity without the filesystem path.
            string name = new AssemblyName(game.FullName).Name;
            if (name != (patchCode ? "Kart.Game.U" + serial : "Kart.Game"))
                throw new InvalidDataException("游戏程序集版本错误");
            return name;
        }

        internal IEnumerable<Blob> Required(Installed app)
        {
            yield return Target.art;
            if (Target.code.source != app.code) yield return Target.code;
            if (physics.hash != app.physics) yield return physics;
            foreach (var entry in Target.folders) yield return entry;
            foreach (var entry in files) if (entry.start) yield return entry;
        }
    }

    internal static class Storage
    {
        internal static bool Hash(string s) => s != null && s.Length == 32 && s.All(c =>
            (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'));
        internal static bool Relative(string name) => !string.IsNullOrEmpty(name) &&
            name.IndexOfAny(new[] { '\\', ':', '\0' }) < 0 &&
            name.Split('/').All(s => s.Length > 0 && !s.EndsWith(".") && !s.EndsWith(" ") && s != "..");
        internal static string Digest(byte[] bytes)
        {
            using var sha = SHA256.Create();
            return Hex(sha.ComputeHash(bytes));
        }
        internal static string Hex(byte[] hash) => BitConverter.ToString(hash, 0, 16).Replace("-", "").ToLowerInvariant();

        internal static bool Valid(string path, Blob blob)
        {
            if (!File.Exists(path) || new FileInfo(path).Length != blob.bytes) return false;
            using var input = File.OpenRead(path);
            using var sha = SHA256.Create();
            return Hex(sha.ComputeHash(input)) == blob.hash;
        }

        // A completed download can still be in .part if the player closed before the rename.
        internal static long Remaining(string path, Blob blob)
        {
            if (Valid(path, blob)) return 0;
            string temp = path + ".part";
            if (!File.Exists(temp)) return blob.bytes;
            long bytes = new FileInfo(temp).Length;
            if (bytes < blob.bytes) return blob.bytes - bytes;
            if (!Valid(temp, blob)) return blob.bytes;
            if (File.Exists(path)) File.Replace(temp, path, null);
            else File.Move(temp, path);
            return 0;
        }

        internal static void Write(string path, byte[] data)
        {
            var temp = path + ".tmp";
            using (var output = File.Create(temp)) { output.Write(data, 0, data.Length); output.Flush(true); }
            if (File.Exists(path)) File.Replace(temp, path, null);
            else File.Move(temp, path);
        }

        // Unpack the complete web interface under a new name. A crash cannot expose half a tree to the game.
        internal static void Extract(string destination, Blob[] folders, Func<Blob,string> local)
        {
            if (folders.Length == 0 || Directory.Exists(destination)) return;
            string staging = destination + ".tmp";
            if (Directory.Exists(staging)) Directory.Delete(staging, true);
            Directory.CreateDirectory(staging);
            long left = 2L << 30;
            foreach (var folder in folders)
            {
                using var zip = ZipFile.OpenRead(local(folder));
                var root = folder.name == "webui/." ? staging : Path.Combine(staging, folder.name.Substring(6));
                foreach (var file in zip.Entries)
                {
                    if (!Relative(file.FullName) || (left -= file.Length) < 0)
                        throw new InvalidDataException("界面压缩包异常");
                    var output = Path.Combine(root, file.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(output));
                    file.ExtractToFile(output, false);
                }
            }
            Directory.Move(staging, destination);
        }
    }
}
