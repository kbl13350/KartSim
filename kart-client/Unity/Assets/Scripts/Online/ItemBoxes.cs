using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// The item boxes of a track (item-cubes.ts): each turns on its place or rides on what moves it. A box this player took is
    /// gone for him for a while; what the others take makes no difference here.
    /// </summary>
    sealed class ItemBoxes
    {
        const double TurnMs = 4000;
        // Beyond this a box is smaller than a few pixels.
        const float SeenM = 400;

        sealed class Box { public int id, node; public Vector3 place; public double eatenAt = double.NaN; }

        readonly Box[] boxes;
        readonly float radius, eatenMs;
        readonly ItemModels models;
        readonly Plane[] frustum = new Plane[6];

        public ItemBoxes(PackDocument track, PackData skin)
        {
            boxes = Array.ConvertAll(track.boxes, box => new Box { id = box.id, node = box.node, place = new Vector3(-box.place[0], box.place[1], box.place[2]) });
            (radius, eatenMs) = (track.boxRadius, track.boxEatenMs);
            if (skin != null) { models = new ItemModels(skin); _ = models[1]; }
        }

        public Vector3[] Places => Array.ConvertAll(boxes, box => box.place);
        /// <summary>Those that can be taken now.</summary>
        public int Standing => Array.FindAll(boxes, box => double.IsNaN(box.eatenAt)).Length;

        /// <summary>The moving ones follow their track.</summary>
        public void Follow(Motion motion) { foreach (var box in boxes) if (box.node >= 0) box.place = motion.PositionOf(box.node); }

        /// <summary>The boxes a kart touched on its way, which are gone from now on.</summary>
        public void Take(Vector3 from, Vector3 to, double raceMs, List<int> taken)
        {
            foreach (var box in boxes)
            {
                if (raceMs - box.eatenAt >= eatenMs) box.eatenAt = double.NaN;
                if (!double.IsNaN(box.eatenAt) || Away(from, to, box.place) > radius) continue;
                box.eatenAt = raceMs;
                taken.Add(box.id);
            }
        }

        /// <summary>For a driver of the story, to whom every box stands.</summary>
        public bool Lead(Vector3 from, Vector3 to) => Array.Exists(boxes, box => ItemTuning.WentThrough(from, to, box.place, radius));

        static float Away(Vector3 from, Vector3 to, Vector3 point)
        {
            var way = to - from;
            float along = way.sqrMagnitude > 0 ? Mathf.Clamp01(Vector3.Dot(point - from, way) / way.sqrMagnitude) : 0;
            return Vector3.Distance(from + way * along, point);
        }

        public void Show(double raceMs, double clockMs, Camera camera, ItemDraws draws)
        {
            if (models == null) return;
            var turn = Quaternion.Euler(0, -(float)(clockMs % TurnMs / TurnMs * 360), 0);
            var view = camera.transform;
            var model = models[1];
            GeometryUtility.CalculateFrustumPlanes(camera, frustum);
            foreach (var box in boxes)
            {
                if (raceMs - box.eatenAt < eatenMs || (box.place - view.position).sqrMagnitude > SeenM * SeenM || !Seen(box.place, model.Reach + 1)) continue;
                model.Draw(clockMs, Matrix4x4.TRS(box.place, turn, Vector3.one), view, draws);
            }
        }

        bool Seen(Vector3 place, float reach)
        {
            foreach (var plane in frustum) if (plane.GetDistanceToPoint(place) < -reach) return false;
            return true;
        }

        public void Reset() { foreach (var box in boxes) box.eatenAt = double.NaN; }
        public void Dispose() => models?.Dispose();
    }
}
