using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The way to the goal on the small map, a green band lying on its ground, and the goal itself (city-route-minimap.ts).</summary>
    [RequireComponent(typeof(CanvasRenderer))]
    sealed class CityWay : MaskableGraphic
    {
        const int Sides = 8;
        const float Behind = -125;  // what lies farther behind the kart is not in the picture
        GroundMap road;
        CityNavigator way;

        public static CityWay On(GroundMap road, CityNavigator way)
        {
            var layer = UiKit.Stretch("Way", road.transform.parent).gameObject.AddComponent<CityWay>();
            layer.transform.SetSiblingIndex(road.transform.GetSiblingIndex() + 1);
            (layer.road, layer.way, layer.raycastTarget) = (road, way, false);
            return layer;
        }

        public void Again() { if (way.Goal != null || shown) SetVerticesDirty(); }
        bool shown;

        /// <summary>A place of the map in the game's own coordinates.</summary>
        internal static Vector2 Game(double x, double z) => new((float)(x + CityData.OffsetX), -(float)(z - CityData.OffsetZ));

        protected override void OnPopulateMesh(VertexHelper helper)
        {
            helper.Clear();
            shown = way?.Goal != null;
            if (!shown) return;
            var points = new List<Vector2>();
            foreach (var point in way.Route) points.Add(Game(point.x, point.z));
            Band(helper, points, 13, 0.3f, WebUi.Hex(0x0b5d1e));
            Band(helper, points, 7.5f, 0.35f, WebUi.Hex(0x5cf26a));
            var goal = Game(way.Goal.Value.x, way.Goal.Value.z);
            Disc(helper, goal, 11, 0.4f, Color.white);
            Disc(helper, goal, 7.5f, 0.45f, WebUi.Hex(0x26c43c));
        }

        void Band(VertexHelper helper, List<Vector2> points, float width, float high, Color color)
        {
            for (int i = 0; i < points.Count; i++)
            {
                Disc(helper, points[i], width / 2, high, color);
                if (i == 0) continue;
                Vector2 from = points[i - 1], to = points[i];
                float a = road.Ahead(from) - Behind, b = road.Ahead(to) - Behind;
                if (a <= 0 && b <= 0) continue;
                if (a < 0) from = Vector2.Lerp(from, to, a / (a - b)); else if (b < 0) to = Vector2.Lerp(from, to, a / (a - b));
                var along = to - from;
                if (along.sqrMagnitude < 1e-6f) continue;
                var side = new Vector2(-along.y, along.x).normalized * (width / 2);
                int first = helper.currentVertCount;
                foreach (var corner in new[] { from + side, from - side, to - side, to + side }) helper.AddVert(road.See(corner, Vector2.up, 0, 0, high, out _), color, Vector2.zero);
                helper.AddTriangle(first, first + 1, first + 2);
                helper.AddTriangle(first, first + 2, first + 3);
            }
        }

        void Disc(VertexHelper helper, Vector2 at, float radius, float high, Color color)
        {
            if (road.Ahead(at) < Behind + radius) return;
            int first = helper.currentVertCount;
            helper.AddVert(road.See(at, Vector2.up, 0, 0, high, out _), color, Vector2.zero);
            for (int i = 0; i < Sides; i++)
            {
                float turn = i * 2 * Mathf.PI / Sides;
                helper.AddVert(road.See(at, Vector2.up, Mathf.Cos(turn) * radius, Mathf.Sin(turn) * radius, high, out _), color, Vector2.zero);
                helper.AddTriangle(first, first + 1 + i, first + 1 + (i + 1) % Sides);
            }
        }
    }
}
