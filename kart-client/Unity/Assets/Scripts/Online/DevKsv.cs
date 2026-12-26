#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// Development builds only: reads every .ksv of a folder, writes beside it what was read and where the kart is 27 times a second
    /// (.json, for tools/solo/ksv-check.ts) and the file as this client writes it (.again), then quits.
    /// KartClient -batchmode -nographics -dev-ksv folder
    /// </summary>
    static class DevKsv
    {
        const int Step = 37;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Run()
        {
            var arguments = Environment.GetCommandLineArgs();
            int at = Array.IndexOf(arguments, "-dev-ksv");
            if (at < 0) return;
            foreach (var game in UnityEngine.Object.FindObjectsByType<RaceGame>(FindObjectsInactive.Include)) UnityEngine.Object.DestroyImmediate(game.gameObject);
            int failed = 0;
            foreach (string file in Directory.GetFiles(arguments[at + 1], "*.ksv"))
                try
                {
                    var run = Ksv.Read(File.ReadAllBytes(file));
                    static float[] Game(Vector3 v) => new[] { -v.x, v.y, v.z };
                    var poses = run.records.Select(record => Enumerable.Range(0, record[^1].Ms / Step + 10).Select(i =>
                    {
                        var state = SoloGhost.At(record, i * Step, out _);
                        return Game(state.position).Concat(Game(state.forward)).Concat(Game(state.up)).Concat(new float[] { state.physicsState, state.dualBoosterState, state.drifting, state.exceedActive }).ToArray();
                    }));
                    File.WriteAllText(file + ".json", JsonConvert.SerializeObject(new { run, poses, step = Step }, new JsonSerializerSettings { ReferenceLoopHandling = ReferenceLoopHandling.Ignore, ContractResolver = new Fields() }));
                    File.WriteAllBytes(file + ".again", run.Write());
                }
                catch (Exception error) { failed++; Debug.Log("Dev ksv " + file); Debug.LogException(error); }
            Debug.Log($"Dev ksv {failed} failed");
            Application.Quit(failed > 0 ? 1 : 0);
        }

        /// <summary>Fields alone: a stamp's point is worked out from them.</summary>
        sealed class Fields : Newtonsoft.Json.Serialization.DefaultContractResolver
        {
            protected override System.Collections.Generic.List<System.Reflection.MemberInfo> GetSerializableMembers(Type type) =>
                base.GetSerializableMembers(type).Where(one => one is System.Reflection.FieldInfo || type.Name.StartsWith("<")).ToList();
        }
    }
}
#endif
