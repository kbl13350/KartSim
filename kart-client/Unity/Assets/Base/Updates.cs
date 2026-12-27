using System;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;
using Newtonsoft.Json;

namespace KartBase
{
    public static class Updates
    {
        public static bool Configured => !string.IsNullOrEmpty(UpdateKey.Modulus) && !string.IsNullOrEmpty(UpdateKey.Exponent);
        internal static Action OnFailure;
        public static void Failed(string message)
        {
            Debug.LogError(message);
            if (OnReady != null) OnFailure?.Invoke();
        }
        static Journal journal;
        static Release chosen;
        internal static bool Entered { get; private set; }
        internal static Action OnReady;
        static string system;
        static string server;
        static Installed app;

        internal static string PlatformName()
        {
#if UNITY_IOS
            return "ios";
#elif UNITY_ANDROID
            return "android";
#elif UNITY_STANDALONE_WIN
            return "windows";
#else
            return "macos";
#endif
        }

        static async Task<byte[]> PlayerFile(string name)
        {
            var path = Path.Combine(Application.streamingAssetsPath, name);
            if (!path.Contains("://")) return await File.ReadAllBytesAsync(path);
            using var request = UnityWebRequest.Get(path);
            var op = request.SendWebRequest();
            while (!op.isDone) await Awaitable.NextFrameAsync();
            if (request.result != UnityWebRequest.Result.Success) throw new IOException(request.error);
            return request.downloadHandler.data;
        }

        static Release Verify(byte[] data) => Release.Parse(data, system, UpdateKey.Modulus, UpdateKey.Exponent);

        static async Task<Release> Latest()
        {
            using var request = UnityWebRequest.Get(server + "/latest");
            request.timeout = 5;
            request.redirectLimit = 0;
            request.SetRequestHeader("Cache-Control", "no-cache");
            var op = request.SendWebRequest();
            while (!op.isDone)
            {
                if (request.downloadedBytes > Release.Limit) { request.Abort(); throw new InvalidDataException("更新清单过大"); }
                await Awaitable.NextFrameAsync();
            }
            if (request.result != UnityWebRequest.Result.Success) throw new IOException(request.error);
            return Verify(request.downloadHandler.data);
        }

        public static async Awaitable<bool> Newer()
        {
            if (chosen == null) return false;
            try { journal.Observe(await Latest()); }
            catch (Exception) { /* no remote result; keep the last verified version */ }
            long latest = journal.Highest?.serial ?? 0;
            if (latest > chosen.serial && latest == journal.Blocked)
                throw new IOException("新版启动失败，已恢复上一版。请等待修复后再联机。");
            return latest > chosen.serial;
        }

        public static void Restart()
        {
#if UNITY_EDITOR
            UnityEditor.EditorApplication.isPlaying = false;
#elif UNITY_STANDALONE_OSX
            System.Diagnostics.Process.Start("/usr/bin/open", "-n \"" + Directory.GetParent(Application.dataPath).FullName + "\"");
            Application.Quit();
#elif UNITY_STANDALONE_WIN
            System.Diagnostics.Process.Start(System.Diagnostics.Process.GetCurrentProcess().MainModule.FileName);
            Application.Quit();
#else
            Application.Quit();
#endif
        }

        public static void Running()
        {
            if (OnReady == null) return;
            if (chosen != null) journal.Promote(chosen);
            OnReady.Invoke();
            OnReady = null;
            Debug.Log($"Kart ready {system} serial={BaseInfo.Serial} version={BaseInfo.Version}");
            if (chosen == null) return;
            try { Files.Collect(chosen, journal.Previous, journal.Highest); }
            catch (IOException e) { Debug.LogWarning(e.Message); }
            _ = Files.Preload();
        }

        static async Task<Assembly> UpdatedAssembly()
        {
#if !UNITY_EDITOR && (UNITY_ANDROID || UNITY_IOS)
            if (app.aot == null || app.aot.Length == 0) throw new BaseRequiredException();
            foreach (string dll in app.aot)
            {
                var bytes = await PlayerFile("aot/" + dll + ".bytes");
                var result = HybridCLR.RuntimeApi.LoadMetadataForAOTAssembly(bytes, HybridCLR.HomologousImageMode.SuperSet);
                if ((int)result != 0) throw new InvalidDataException("加载基础程序集失败 " + dll + " " + result);
            }
#endif
            var assembly = Assembly.Load(await File.ReadAllBytesAsync(Files.Ready(chosen.Target.code)));
            if (assembly.GetName().Name != "Kart.Game.U" + chosen.serial) throw new InvalidDataException("游戏程序集版本错误");
            return assembly;
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        static string Argument(string name)
        {
            var args = Environment.GetCommandLineArgs();
            int i = Array.IndexOf(args, name);
            return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
        }
#endif

        internal static async Task Start(Action<string> show, Func<long,Task> confirm)
        {
            Entered = false;
            chosen = null;
            BaseInfo.SystemName = system = PlatformName();
            BaseInfo.Updated = false;
            BaseInfo.Serial = 0;
            BaseInfo.Version = Application.version;
            server = Home.Address + "/kart-client";
            Files.DevFolder = null;
#if DEVELOPMENT_BUILD || UNITY_EDITOR
            string overrideServer = Argument("-dev-update");
            Files.DevFolder = Argument("-dev-files");
            if (overrideServer != null) { server = overrideServer.TrimEnd('/'); Files.DevFolder = null; }
#if UNITY_EDITOR
            else Files.DevFolder ??= Directory.GetParent(Application.dataPath).Parent.FullName;
#endif
#endif
            Assembly game;
            if (Files.DevFolder != null)
            {
                Native.Open(null);
#if UNITY_EDITOR
                Art.Open(null);
#else
                Art.Open(Path.Combine(Files.DevFolder, "Builds/art", system));
#endif
                game = Assembly.Load("Kart.Game");
            }
            else
            {
                show("正在检查更新");
                app = JsonConvert.DeserializeObject<Installed>(Encoding.UTF8.GetString(await PlayerFile("base.json")));
                if (app == null || app.generation != BaseInfo.Generation || string.IsNullOrEmpty(UpdateKey.Modulus))
                    throw new BaseRequiredException();
                string identity = Storage.Digest(Encoding.UTF8.GetBytes(server + "|" + UpdateKey.Modulus + "|" + system));
                var root = Path.Combine(Application.persistentDataPath, "updates", identity);
                Files.Reset(root, server);
                journal = new Journal(root, app.serial, Verify);
                Release remote = null;
                try { remote = await Latest(); }
                catch (Exception ex)
                {
                    Debug.LogWarning("Kart update check: " + ex.Message);
                    if (journal.Highest == null) throw;
                }
                chosen = journal.Select(remote) ?? throw new IOException("没有可启动的游戏版本，请检查网络或重新下载客户端");
                show("正在准备资源");
                var candidates = journal.Candidates(chosen);
                for (int i = 0; i < candidates.Length; ++i)
                {
                    chosen = candidates[i];
                    try
                    {
                        await Files.Prepare(chosen, app, confirm, journal.Retrying(chosen), remote == null || i > 0);
                        break;
                    }
                    catch (Exception ex) when ((ex is IOException || ex is InvalidDataException) && i + 1 < candidates.Length)
                    {
                        Debug.LogWarning("Kart trying cached version: " + ex.Message);
                    }
                }
                if (chosen.serial != journal.Highest.serial)
                {
                    show("更新未能启动，已恢复上一版本");
                    await Awaitable.WaitForSecondsAsync(1.5f);
                }
                BaseInfo.Serial = chosen.serial;
                BaseInfo.Version = chosen.version;
                BaseInfo.Updated = chosen.serial > app.serial;
                show("正在启动游戏");
                journal.Trying(chosen);
                Entered = true;
                bool patchPhysics = chosen.physics.hash != app.physics;
                bool patchCode = chosen.Target.code.source != app.code;
                Native.Open(patchPhysics ? await File.ReadAllBytesAsync(Files.Ready(chosen.physics)) : null);
                Art.Open(Files.Ready(chosen.Target.art));
                game = patchCode ? await UpdatedAssembly() : Assembly.Load("Kart.Game");
                Debug.Log($"Kart update selected serial={chosen.serial} code={game.GetName().Name} wasm={patchPhysics}");
            }
            Entered = true;
            var entry = game.GetType("KartClient.GameStart", true).GetMethod("Begin", BindingFlags.Static | BindingFlags.Public);
            if (entry == null) throw new MissingMethodException("KartClient.GameStart.Begin");
            entry.Invoke(null, null);
        }
    }
}
