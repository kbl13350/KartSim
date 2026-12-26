using System;
using System.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649 // filled by JsonUtility
    [Serializable] public class DuelNpc { public string name; public int characterId, kartId, color, dye; }
    [Serializable] public class DuelLevel { public int point, advantageMs; }
    [Serializable] public class DuelTold { public string[] difficulty, win; }
    [Serializable] public class DuelStage { public int stage, speed = SoloMode.Standard, targetMs; public string ksv; public bool teamBooster; public DuelNpc npc; public DuelTold messages; public DuelLevel[] difficulties; public GoalReward[] rewards; }
    /// <summary>How far the player is with a stage; `difficulty` is the highest that may be chosen.</summary>
    [Serializable] public class DuelStanding { public int stage, losses, difficulty; public bool open, won; }
    [Serializable] public class Duel { public string key, trackId; public long from, to; public DuelStage[] stages; public DuelStanding[] standing; }
    [Serializable] public class RankingRow { public int rank, bestMs; public long updatedAt; public string accountId, nickname, kartName; public bool hasReplay, self; }
    [Serializable] public class RankedRecord { public int bestMs, crashCount, boosterCount; public RunKart kart; }
    [Serializable] public class Ranking { public RankingRow[] rows; public RankedRecord ranked; public int fee = 500; }
    /// <summary>A run for the ranking, with its recording (.ksv in base64).</summary>
    [Serializable] public class RankedRun : Run { public string replay; }
    [Serializable] public class DuelBonus { public string type; public long value; }
    [Serializable] public class DuelResult { public bool firstWin; public int losses, difficulty; public DuelBonus bonus; }
    [Serializable] public class DuelEnd { public bool won; public int targetMs; public DuelResult result; public Duel duel; public Account summary; }
#pragma warning restore 0649

    /// <summary>What the server knows of the time attack besides the practice (timeattack/timeattack-api.ts).</summary>
    public sealed partial class Server
    {
        [Serializable] class DuelBody { public string requestId, key; public int stage, difficulty, elapsedMs; public bool finished; }

        [Serializable] class EnterBody { public string requestId, trackId; public int speed, booster; }

        public async Awaitable<Ranking> RankingOf(string trackId, SoloMode mode) =>
            Read<Ranking>(await Ask($"/api/timeattack/ranking?trackId={UnityWebRequest.EscapeURL(trackId)}&speed={mode.speed}&booster={(mode.team ? 1 : 0)}"));

        /// <summary>Pays for a run for the ranking; the same requestId is charged once.</summary>
        public async Awaitable EnterRanked(string trackId, SoloMode mode, string requestId)
        {
            var paid = Read<SettledRace>(await Ask("/api/timeattack/ranked/enter", new EnterBody { requestId = requestId, trackId = trackId, speed = mode.speed, booster = mode.team ? 1 : 0 }));
            if (paid.summary?.account != null) Me = paid.summary;
        }

        /// <summary>A recording from the server, a .ksv file.</summary>
        public async Awaitable<byte[]> Recording(string path)
        {
            using var request = new UnityWebRequest(Address + path) { downloadHandler = new DownloadHandlerBuffer(), timeout = 30, redirectLimit = 0 };
            request.SetRequestHeader("Authorization", "Bearer " + token);
            await request.SendWebRequest();
            if (request.result == UnityWebRequest.Result.Success) return request.downloadHandler.data;
            throw new ServerException(request.responseCode == 0 ? "NETWORK_ERROR" : Read<Failure>(request.downloadHandler.text ?? "", false)?.error ?? "INVALID_RESPONSE", request.responseCode is 0 or 429 or >= 500);
        }

        public static string RankedRecording(string trackId, SoloMode mode, string accountId) =>
            $"/api/timeattack/replay?trackId={UnityWebRequest.EscapeURL(trackId)}&speed={mode.speed}&booster={(mode.team ? 1 : 0)}&accountId={UnityWebRequest.EscapeURL(accountId)}";

        /// <summary>The events of 赛道对决 now, as the server last told.</summary>
        public Duel[] Duels { get; private set; } = Array.Empty<Duel>();

        void Keep(Goals found) => Duels = (found.duels is { Length: > 0 } ? found.duels : new[] { found.duel }).Where(Sound).ToArray();
        static bool Sound(Duel duel) => !string.IsNullOrEmpty(duel?.trackId) && duel.stages is { Length: > 0 } && duel.standing?.Length == duel.stages.Length;

        /// <summary>Hands in how a 赛道对决 ended; the same requestId counts once.</summary>
        public async Awaitable<DuelEnd> SettleDuel(string key, int stage, int difficulty, SoloOutcome outcome, string requestId)
        {
            var settled = Read<DuelEnd>(await Ask("/api/timeattack/duel/settle", new DuelBody { requestId = requestId, key = key, stage = stage, difficulty = difficulty, elapsedMs = outcome.ms, finished = outcome.finished }));
            if (settled.summary?.account != null) Me = settled.summary;
            if (Sound(settled.duel)) Duels = Array.ConvertAll(Duels, one => one.key == key ? settled.duel : one);
            return settled;
        }
    }
}
