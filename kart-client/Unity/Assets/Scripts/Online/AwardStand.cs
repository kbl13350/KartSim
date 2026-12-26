using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Networking;

namespace KartClient
{
#pragma warning disable 0649
    // tools/export/award.js: one stand for races each for themselves, one for teams.
    [Serializable] public class PackPlace { public float[] place; }
    [Serializable] public class PackStand { public PackPlace[] winners, levels; }
    public partial class PackDocument { public PackStand[] stands; }
#pragma warning restore 0649

    public sealed partial class Server
    {
#pragma warning disable 0649
        [Serializable] class LevelUp { public string playerId; public int level; }
        [Serializable] class RaceLevels { public bool stored; public LevelUp[] levelUps; }
#pragma warning restore 0649

        int racesOver;
        /// <summary>The account is read twice after a race with others, which the service credits a moment after its end: money, level and the notice about a new one.</summary>
        public async void RaceOver()
        {
            int mine = ++racesOver;
            foreach (int wait in new[] { 2, 8 })
            {
                await Awaitable.WaitForSecondsAsync(wait);
                if (mine != racesOver || !LoggedIn) return;
                try { await Refresh(); }
                catch (ServerException) { }
            }
        }

        /// <summary>Who reached a new level with this race. The service learns of a race a moment after its end, so it is asked for a few seconds.</summary>
        public async Awaitable<string[]> LevelUps(string raceId)
        {
            for (int attempt = 1; ; attempt++)
            {
                try
                {
                    if (Read<RaceLevels>(await Ask($"/api/races/{UnityWebRequest.EscapeURL(raceId)}/level-ups")) is { stored: true } race)
                        return race.levelUps?.Select(one => one.playerId).ToArray() ?? Array.Empty<string>();
                }
                catch (ServerException) { }
                if (attempt == 6) return Array.Empty<string>();
                await Awaitable.WaitForSecondsAsync(1);
            }
        }
    }

    /// <summary>
    /// The stand before the start line on which the winners of a race with others are seen beside the results, and in front of it
    /// who reached a new level (award-podium-scene.ts in the web client).
    /// </summary>
    sealed class AwardStand
    {
        const float Turned = 0.9f * Mathf.Rad2Deg, RiseMs = 1500;

        static PackData files;
        static PackSounds sounds;

        sealed class Standing { public string playerId; public KartView view; public Matrix4x4 place; public bool rises; }

        readonly ItemModels models = new(files);
        readonly ItemDraws draws = new();
        readonly ItemModel stand, confetti, rise;
        readonly PackStand places;
        readonly Matrix4x4 start, root;
        readonly Vector3 target, ahead, up;
        readonly double begun;
        readonly List<Standing> standing = new();
        double risen;

        public static bool Here => files != null;

        /// <summary>While a race loads. When it cannot be had, the results are shown over the road.</summary>
        public static async Awaitable Load(string server)
        {
            if (Here || Content.Item("award") is not { } entry) return;
            try
            {
                var pack = await Content.Get("items", entry, server);
                sounds = new PackSounds(pack);
                await sounds.Open();
                files = pack;
            }
            catch (Exception error) when (error is IOException or InvalidDataException) { Debug.LogWarning($"the award stand cannot be seen: {error.Message}"); }
        }

        /// <summary>`from`: the first place of the start grid; `winners`: in the order of their places on the stand.</summary>
        public AwardStand(bool team, (Vector3 position, Quaternion rotation) from, IEnumerable<(string playerId, KartView view)> winners, double now)
        {
            begun = now;
            places = files.Document.stands[team ? 1 : 0];
            stand = models[models.Find(team ? "team" : "individual")];
            (confetti, rise) = (models[models.Find("confetti")], models[models.Find("levelUp")]);
            (ahead, up) = (from.rotation * Vector3.forward, from.rotation * Vector3.up);
            start = Matrix4x4.TRS(from.position, from.rotation, Vector3.one);
            root = start * Matrix4x4.TRS(Vector3.left * 3, Quaternion.Euler(0, Turned, 0), Vector3.one);
            target = from.position + ahead * 5 + up * 1.7f + Vector3.up;
            foreach (var ((playerId, view), slot) in winners.Zip(places.winners, (winner, slot) => (winner, slot))) Put(playerId, view, slot);
        }

        /// <summary>挡人模式: the runner alone, cheering or not, without the steps (roadblock-result-presentation.ts).</summary>
        public AwardStand((Vector3 position, Quaternion rotation) from, string playerId, KartView view, bool won, double now) : this(false, from, Array.Empty<(string, KartView)>(), now)
        {
            stand = null;
            Put(playerId, view, root * Matrix4x4.TRS(Quaternion.Euler(0, -Turned, 0) * Vector3.forward * 6, Quaternion.identity, Vector3.one));
            view.Act(won ? RiderMotion.Win : RiderMotion.Lose);
        }

        void Put(string playerId, KartView view, PackPlace slot) => Put(playerId, view, root * GamePack.Mirrored(slot.place));

        void Put(string playerId, KartView view, Matrix4x4 place)
        {
            standing.Add(new Standing { playerId = playerId, view = view, place = place });
            view.gameObject.SetActive(true);
            view.Stand();
        }

        /// <summary>They reached a new level: a winner where he stands, the others on the places in front as long as there are some.</summary>
        public void Rise(IEnumerable<(string playerId, KartView view)> racers, double now)
        {
            int next = 0;
            foreach (var (playerId, view) in racers)
            {
                if (Of(playerId) == null && next < places.levels.Length) Put(playerId, view, places.levels[next++]);
                if (Of(playerId) is not { } one) continue;
                one.rises = true;
                risen = now;
            }
            if (risen == 0 || sounds?.Wide(0) is not { } levelUp) return;
            Mixed.Once("Level up", levelUp);
        }

        Standing Of(string playerId) => standing.Find(one => one.playerId == playerId);

        public bool Act(string playerId, int motion)
        {
            if (Of(playerId) is not { } one) return false;
            one.view.Act(motion);
            return true;
        }

        public void Show(double now, float seconds, Camera camera, TrackView track)
        {
            float ms = (float)(now - begun), away = ms < 500 ? Mathf.Lerp(21, 14, ms / 500) : Mathf.Lerp(14, 11, (ms - 500) / 1500);
            var view = camera.transform;
            view.position = target + ahead * away;
            view.LookAt(target, up);
            camera.fieldOfView = DriveCamera.OverStand(camera.aspect);
            camera.farClipPlane = 500;
            foreach (var one in standing)
            {
                var turn = one.place.rotation;
                one.view.Show(new KartState
                {
                    position = one.place.GetPosition(), right = turn * Vector3.right, up = turn * Vector3.up, forward = turn * Vector3.forward,
                    visualScale = one.place.lossyScale, wheelCompression = Vector4.one * 0.5f, eventScaleSecondary = Vector3.one,
                }, 0, seconds);
            }
            stand?.Draw(ms, root, view, draws);
            confetti.Draw(ms, start, view, draws);
            // Its sign looks at the camera, not where the stand looks.
            foreach (var one in standing)
                if (one.rises) rise.Draw((now - risen) % RiseMs, Matrix4x4.TRS(one.place.GetPosition(), start.rotation, Vector3.one), view, draws);
            draws.Show(view, camera.farClipPlane, track);
        }

        public void Dispose()
        {
            draws.Dispose();
            models.Dispose();
        }
    }
}
