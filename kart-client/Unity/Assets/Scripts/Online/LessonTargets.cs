using System;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // tools/school_content.py
    [Serializable] public class PackTarget { public string name; public float[] place; }
    [Serializable] public class PackTargets { public string track; public PackTarget[] targets; }
    public partial class PackDocument { public PackTargets[] targets; }
#pragma warning restore 0649

    /// <summary>
    /// What a course has to shoot at (license/license-item-targets.ts of the web client): the boards and the iron of its dummies, with
    /// arrows over them. Vectors are the game's, the places of the pack those of the track's file (z up).
    /// </summary>
    sealed class LessonTargets : IDisposable
    {
        const float BoardCentre = 4, BubbleScale = 2.5f, BubbleCentre = 0.87f, ArrowHeight = 15;
        const double FallMs = 500, ArrowMs = 1200;

        sealed class One
        {
            public ItemTarget target;
            public bool iron, arrowed;
            public ItemModel model;
            /// <summary>Its foot, how its model stands on it, and which way its arrow last faced.</summary>
            public Vector3 foot, faced = Vector3.left;
            public Quaternion turn;
            public float lift;
            public double? shotAt;
            public bool gone;
        }

        readonly One[] all;
        ItemModels models;
        ItemModel arrow;
        readonly ItemDraws draws = new();
        readonly string model;
        readonly bool caught, boardArrows, ironArrows;

        public ItemTarget[] Targets => Array.ConvertAll(all, one => one.target);
        public bool IsBoard(ItemTarget target) => !One_(target).iron;
        public bool Standing => all.Any(one => !one.iron && one.target.alive);
        public int Boards => all.Count(one => !one.iron);
        public bool Iron => all.Any(one => one.iron);
        public float Scale => caught ? BubbleScale : 1;
        One One_(ItemTarget target) => Array.Find(all, one => one.target == target);

        static Vector3 Client(float x, float y, float z) => new(-x, z, -y);

        /// <summary>`name`: what the step puts there; `caught`: the boards are to be caught in a bubble.</summary>
        public LessonTargets(PackTarget[] dummies, string name, bool boardArrows, bool ironArrows, bool caught)
        {
            (model, this.boardArrows, this.ironArrows, this.caught) = (name ?? "target", boardArrows, ironArrows, caught);
            all = Array.ConvertAll(dummies, dummy =>
            {
                var at = dummy.place;
                bool iron = dummy.name == "iron" || name == "iron";
                var up = Client(at[9], at[10], at[11]);
                var one = new One
                {
                    iron = iron, foot = Client(at[0], at[1], at[2]), lift = iron ? 0 : caught ? BoardCentre - BubbleCentre * BubbleScale : BoardCentre,
                    // The dummy's rows are its axes, but its model takes them for the columns of its place.
                    turn = Quaternion.LookRotation(-Client(at[4], at[7], at[10]), Client(at[5], at[8], at[11])),
                };
                one.arrowed = iron ? ironArrows : boardArrows;
                one.target = new ItemTarget { id = dummy.name, name = iron ? "铁块" : name == "target2" ? "海盗船长" : "目标物", position = one.foot + up * one.lift,
                    ground = one.foot, rotation = Quaternion.LookRotation(Client(at[6], at[7], at[8]), up) };
                return one;
            });
        }

        public async Awaitable Load(string server)
        {
            models = new ItemModels(await Content.Get("items", Content.Item("targets") ?? throw new InvalidDataException("资源目录里没有任务目标"), server));
            ItemModel Of(string key) => models[models.Find(key)];
            foreach (var one in all) one.model = Of(one.iron ? "iron" : model);
            arrow = Of("arrow");
        }

        public void Reset() { foreach (var one in all) (one.target.alive, one.shotAt, one.gone) = (true, null, false); }

        /// <summary>A board was shot down (`falls`) or trapped.</summary>
        public void Hit(ItemTarget target, double raceMs, bool falls)
        {
            var one = One_(target);
            if (one.iron || !target.alive) return;
            target.alive = false;
            if (falls) one.shotAt = raceMs;
        }

        /// <summary>`motion`: how an item throws a target now.</summary>
        public void Show(double raceMs, Vector3 viewer, Func<string, Pose?> motion, Camera camera, TrackView track)
        {
            double time = Math.Max(0, raceMs);
            float bob = (float)Math.Sin(time % ArrowMs / ArrowMs * Math.PI * 2);
            foreach (var one in all)
            {
                if (one.arrowed && (one.iron || one.target.alive))
                {
                    var over = one.foot + one.target.rotation * Vector3.up * ArrowHeight;
                    var toward = Vector3.ProjectOnPlane(viewer - over, Vector3.up);
                    if (toward.magnitude > 1e-3f) one.faced = toward.normalized;
                    arrow.Draw(time, Matrix4x4.TRS(over + Vector3.up * bob, Quaternion.LookRotation(Vector3.down, one.faced), Vector3.one), camera.transform, draws);
                }
                if (one.gone) continue;
                var (foot, turn) = (one.foot, one.turn);
                if (one.shotAt is { } shot)
                {
                    // A shot board sinks into the ground.
                    float part = Mathf.Clamp01((float)((raceMs - shot) / FallMs));
                    foot += Vector3.down * (part * BoardCentre * 2);
                    one.gone = part >= 1;
                }
                else if (motion(one.target.id) is { } thrown)
                {
                    // It rides its bubble like a trapped kart, the lift grown with the bubble.
                    var stand = one.target.rotation;
                    var drawn = stand * thrown.rotation;
                    foot = one.target.position + stand * (thrown.position * Scale) - drawn * Vector3.up * one.lift;
                    turn = drawn * Quaternion.Inverse(stand) * one.turn;
                }
                if (!one.gone) one.model.Draw(time, Matrix4x4.TRS(foot, turn, Vector3.one), camera.transform, draws);
            }
            draws.Show(camera.transform, camera.farClipPlane, track);
        }

        public void Dispose()
        {
            draws.Dispose();
            models?.Dispose();
        }
    }
}
