// tests/test_update_runtime.py compiles this against the actual base package sources with a disposable public key.
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using KartBase;

static class UpdateRuntimeCheck
{
    static void Require(bool ok, string reason)
    {
        if (!ok) throw new Exception(reason);
    }

    static void Reject<T>(Action action, string reason) where T : Exception
    {
        try { action(); }
        catch (T) { return; }
        throw new Exception(reason);
    }

    static Release Parse(byte[] data) => Release.Parse(data, "macos", UpdateKey.Modulus, UpdateKey.Exponent);
    static Release Read(string name) => Parse(File.ReadAllBytes(name));
    static string Local(Blob file) => Path.Combine("staging", "files", file.hash.Substring(0, 2), file.hash);

    static void Signatures()
    {
        byte[] data = File.ReadAllBytes("101");
        foreach (string system in new[] { "macos", "windows", "android", "ios" })
        {
            var release = Release.Parse(data, system, UpdateKey.Modulus, UpdateKey.Exponent);
            Require(release.serial == 101 && release.notes == "更新测试", "Signed UTF-8 manifest");
            var folders = system == "macos" || system == "windows"
                ? new[] { "webui/.", "webui/en", "webui/ko", "webui/ui" } : Array.Empty<string>();
            Require(release.Target.folders.Select(folder => folder.name).OrderBy(name => name, StringComparer.Ordinal)
                .SequenceEqual(folders), "Platform folder selection: " + system);
            var same = new Installed { code = release.Target.code.source, physics = release.physics.hash };
            var required = release.Required(same).ToList();
            Require(required.Contains(release.Target.art) && !required.Contains(release.Target.code) &&
                !required.Contains(release.physics), "Base code and engine should not be downloaded twice");
            var changed = release.Required(new Installed()).ToList();
            Require(changed.Contains(release.Target.code) && changed.Contains(release.physics), "A new engine and DLL must be fetched");
        }
        Reject<InvalidDataException>(() => Release.Parse(data, "macos", "", ""), "Empty key");
        Reject<InvalidDataException>(() => Read("duplicate"), "Duplicate file name");
        Reject<InvalidDataException>(() => Read("bad-file"), "Bad file name");
        var changedBody = (byte[])data.Clone();
        changedBody[changedBody.Length - 1] ^= 1;
        Reject<InvalidDataException>(() => Parse(changedBody), "Tampered body");
        data[12] = (byte)(data[12] == 'A' ? 'B' : 'A');
        Reject<InvalidDataException>(() => Parse(data), "Tampered signature");
        Console.WriteLine("OK: signed Python releases for four platforms, required files and tampering");
    }

    // Mono's GetName() may fail even when a DLL loaded from bytes has a valid identity.
    sealed class PathSensitiveAssembly : Assembly
    {
        public PathSensitiveAssembly(string name) => FullName = name + ", Version=1.0.0.0, Culture=neutral, PublicKeyToken=null";
        public override string FullName { get; }
        public override string CodeBase => throw new Exception("Cannot convert OneDrive/桌面 to CodeBase");
        public override AssemblyName GetName() => throw new Exception("GetName reads CodeBase");
        public override AssemblyName GetName(bool copiedName) => throw new Exception("GetName reads CodeBase");
    }

    static void GameAssemblies()
    {
        var release = Read("101");
        var builtIn = new PathSensitiveAssembly("Kart.Game");
        var patch = new PathSensitiveAssembly("Kart.Game.U101");
        Require(release.CheckGameAssembly(builtIn, false) == "Kart.Game", "Bundled assembly");
        Require(release.CheckGameAssembly(patch, true) == "Kart.Game.U101", "Patched assembly");
        Reject<InvalidDataException>(() => release.CheckGameAssembly(builtIn, true), "Patch missing serial");
        Reject<InvalidDataException>(() => Read("102").CheckGameAssembly(patch, true), "Wrong patch serial");
        Reject<InvalidDataException>(() => release.CheckGameAssembly(new PathSensitiveAssembly("Kart.Game.U1010"), true),
            "Patch name must match exactly");
        Console.WriteLine("OK: both assembly paths avoid CodeBase and enforce the expected game identity");
    }

    static void Recovery()
    {
        Directory.CreateDirectory("local");
        Journal Boot(long floor = 101) => new Journal("local", floor, Parse);
        var one = Read("101");
        var two = Read("102");
        var three = Read("103");
        Require(Boot(102).Select(one) == null, "Below installed base serial");
        // A first installation has nowhere to roll back to. Two interrupted starts must not lock it out.
        var interrupted = Boot();
        interrupted.Trying(interrupted.Select(one));
        interrupted = Boot();
        interrupted.Trying(interrupted.Select(null));
        Require(Boot().Select(one)?.serial == 101, "Sole release is still retryable");
        var first = Boot();
        first.Trying(first.Select(one));
        first.Promote(one);
        Require(Boot().Select(null).serial == 101, "Offline restart");
        first.Observe(two);
        var pending = Boot();
        Require(pending.Select(one).serial == 102, "Remember the menu's signed high-water mark");
        Require(pending.Candidates(pending.Select(null)).Select(r => r.serial).SequenceEqual(new long[] { 102, 101 }),
                "An interrupted download can use the last complete version offline");
        var attempt = Boot();
        attempt.Trying(attempt.Select(two));
        var retry = Boot();
        Require(retry.Select(one).serial == 102, "Downgrade after first crash");
        retry.Trying(retry.Select(null));
        var recovery = Boot();
        Require(recovery.Highest.serial == 102 && recovery.Blocked == 102, "Two failed starts");
        Require(recovery.Select(two).serial == 101 && recovery.Select(null).serial == 101, "Online/offline fallback");
        Require(Boot(102).Select(null)?.serial == 102, "A new player bundling the blocked release can start offline");
        Require(Boot().Select(two)?.serial == 101, "The original player must still roll back");
        recovery.Trying(one);
        recovery.Promote(one);
        Require(Boot().Select(two).serial == 101, "Do not re-enter the bad release");
        var fixedVersion = Boot();
        fixedVersion.Trying(fixedVersion.Select(three));
        fixedVersion.Promote(three);
        var latest = Boot();
        Require(latest.Good.serial == 103 && latest.Previous.serial == 101 && latest.Select(one).serial == 103, "Recovery and high-water mark");
        Require(latest.Candidates(latest.Select(null)).Select(r => r.serial).SequenceEqual(new long[] { 103, 101 }),
                "When the active version is corrupt, try its predecessor, skipping blocked versions");
        Require(Boot(102).Candidates(three).Length == 1, "Never fall back below the base serial");
        Reject<InvalidDataException>(() => latest.Select(Read("conflict")), "Reused serial with changed content");
        Reject<BaseRequiredException>(() => latest.Select(Read("higher")), "Base too old");
        Reject<BaseRequiredException>(() => Boot().Select(null), "Base too old, now offline");
        Console.WriteLine("OK: floor, downgrade, two failed starts, rollback, next release, conflicting serial and new base");
    }

    static void FilesAndArchives()
    {
        var good = Read("101");
        var code = good.Target.code;
        string path = Local(code);
        Require(Storage.Valid(path, code), "Valid file rejected");
        var bytes = File.ReadAllBytes(path);
        Require(Storage.Remaining(path, code) == 0, "Complete cache");
        File.Delete(path);
        File.WriteAllBytes(path + ".part", bytes.Take(bytes.Length / 2).ToArray());
        Require(Storage.Remaining(path, code) == bytes.Length - bytes.Length / 2, "Count only missing bytes for mobile");
        File.WriteAllBytes(path + ".part", bytes);
        Require(Storage.Remaining(path, code) == 0 && Storage.Valid(path, code), "Resume completed .part offline");
        bytes[0] ^= 1;
        File.WriteAllBytes(path, bytes);
        Require(!Storage.Valid(path, code), "Corrupt file accepted");
        Require(Storage.Remaining(path, code) == code.bytes, "Corrupt cached object must be counted");
        File.WriteAllBytes(path, Array.Empty<byte>());
        Require(!Storage.Valid(path, code), "Empty file accepted");
        Storage.Extract("webui", good.Target.folders, Local);
        Require(File.Exists("webui/webui.json") && File.ReadAllText("webui/ui/top/1@zz.png") == "sprite", "Desktop archive layout");
        foreach (string locale in new[] { "en", "ko" })
            Require(File.ReadAllText($"webui/{locale}/solo/settings0.png") == locale, "Localized settings: " + locale);
        var root = good.Target.folders.Single(x => x.name == "webui/.");
        for (int i = 0; i < 5; ++i)
        {
            string target = "unpack-" + i;
            Reject<InvalidDataException>(() => Storage.Extract(target, new[] { root }, _ => $"bad-{i}.zip"), "Unsafe archive path");
            Require(!Directory.Exists(target) && !File.Exists("outside"), "Unverified archive exposed");
        }
        Console.WriteLine("OK: file integrity, grouped ZIPs and unsafe archive paths");
    }

    public static void Main()
    {
        Signatures();
        GameAssemblies();
        Recovery();
        FilesAndArchives();
    }
}
