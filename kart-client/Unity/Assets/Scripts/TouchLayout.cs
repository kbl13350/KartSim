using System;
using System.Collections.Generic;
using Newtonsoft.Json;
using UnityEngine;

namespace KartClient
{
    /// <summary>Both the race and its editor use the same buttons and the same safe, scaled racing area.
    /// Each edit stores the centre (fractions from the bottom left) and a multiplier of the original size.</summary>
    sealed class TouchLayout
    {
        internal sealed class Key
        {
            internal readonly string id, picture, title;
            internal readonly Vector2 corner, offset;
            internal readonly float size;

            // Negative coordinates measure from the right or the top, like the original HUD.
            internal Key(string id, string title, float x, float y, float size, string picture = null)
            {
                (this.id, this.title, this.picture, this.size) = (id, title, picture ?? id, size);
                corner = new Vector2(x < 0 ? 1 : 0, y < 0 ? 1 : 0);
                offset = new Vector2(x, y);
            }
        }

        internal static readonly Key
            Left = new("left", "左转", 165, 185, 330),
            Right = new("right", "右转", 465, 185, 330),
            Wheel = new("wheel", "方向盘", 315, 208, 390),
            Drift = new("drift", "漂移", -165, 175, 330),
            Small = new("small", "小喷", -385, 350, 200),
            Brake = new("brake", "刹车", -440, 135, 180),
            Burst = new("exceed", "爆发", -560, 470, 170),
            Reset = new("reset", "回到赛道", 64, -440, 115),
            Formula = new("formula", "激进", -600, 270, 190, "slot"),
            Change = new("change", "变更道具", -480, 640, 118, "slot");

        internal static readonly Key[] Common = { Left, Right, Drift, Small, Brake, Burst, Reset };
        static readonly Key[] WithWheel = { Wheel, Drift, Small, Brake, Burst, Reset };
        internal static readonly Key[] Speed = {
            new("boost", "氮气 1", -130, 450, 220),
            new("boost2", "氮气 2", -330, 530, 190, "boost"),
            new("boost3", "氮气 3", -500, 640, 150, "boost"),
            Formula
        };
        internal static readonly Key[] Items = {
            new("item", "道具 1", -130, 450, 220, "slot"),
            new("item2", "道具 2", -300, 545, 160, "slot"),
            new("item3", "道具 3", -440, 505, 130, "slot"),
            Change
        };

        internal const float Toolbar = 108, Minimum = 0.6f, Maximum = 1.6f;
        static readonly Key[][] Groups = { Common, Speed, Items, new[] { Wheel } };
        readonly Dictionary<string, float[]> changes = new();
        internal readonly bool wheelMode;
        internal Key[] Shared => wheelMode ? WithWheel : Common;

        internal TouchLayout(bool wheelMode = false) => this.wheelMode = wheelMode;

        internal static TouchLayout Parse(string source, bool wheelMode = false)
        {
            var layout = new TouchLayout(wheelMode);
            if (string.IsNullOrEmpty(source)) return layout;
            Dictionary<string, float[]> saved;
            try { saved = JsonConvert.DeserializeObject<Dictionary<string, float[]>>(source); }
            catch (JsonException) { return layout; }
            if (saved == null) return layout;
            foreach (var group in Groups)
                foreach (var key in group)
                    if (saved.TryGetValue(key.id, out var p) && p is { Length: 3 }
                        && p[0] is >= 0 and <= 1 && p[1] is >= 0 and <= 1 && p[2] is >= Minimum and <= Maximum)
                        layout.changes[key.id] = p;
            return layout;
        }

        internal string Encode() => JsonConvert.SerializeObject(changes);

        // Keep the steering controls hidden in this mode when restoring the visible layout.
        internal void ResetVisible()
        {
            foreach (var group in new[] { Shared, Speed, Items })
                foreach (var key in group) changes.Remove(key.id);
        }

        internal float Scale(Key key) => changes.TryGetValue(key.id, out var p) ? p[2] : 1;

        internal Vector2 Position(Key key, Vector2 area, bool items, int slots = 3)
        {
            if (changes.TryGetValue(key.id, out var p))
                return Limit(key, area, new Vector2(p[0] * area.x, p[1] * area.y), p[2]);

            var offset = key.offset;
            if (items && key == Burst) offset = new Vector2(-580, 560);
            // The default change card fills the first unused slot. Once edited, keep the
            // four item controls where the full preview shows them, even on a two-slot kart.
            if (key == Change && !changes.ContainsKey(Items[0].id) && !changes.ContainsKey(Items[1].id)
                && !changes.ContainsKey(Items[2].id)) offset = Items[slots].offset;
            return Vector2.Scale(key.corner, area) + offset;
        }

        internal static Vector2 Limit(Key key, Vector2 area, Vector2 point, float scale)
        {
            // The transparent rim of the sprite surrounds its actual touch disc.
            float margin = key.size * scale * 0.46f;
            return new Vector2(Mathf.Clamp(point.x, margin, area.x - margin),
                Mathf.Clamp(point.y, margin, area.y - Toolbar - margin));
        }

        internal void Set(Key key, Vector2 area, Vector2 at, float scale)
        {
            changes[key.id] = new[] { at.x / area.x, at.y / area.y, scale };
        }

        // Allow the edges to meet. Keep each centre easy to hit even with the other
        // mode's controls present, since steering, drift, etc. are shared by both.
        internal string Conflict(Key key, Vector2 area, Vector2 point, float scale, bool items)
        {
            // The race minimap is also the map button while driving in Kart City.
            if (area.x - point.x < 266 && area.y - point.y < 294) return "请避开小地图";
            bool Near(Key[] group, bool itemMode)
            {
                foreach (var other in group)
                {
                    if (other == key) continue;
                    float distance = Vector2.Distance(Position(other, area, itemMode), point);
                    if (distance < (key.size * scale + other.size * Scale(other)) * 0.34f) return true;
                }
                return false;
            }
            if (Near(Shared, items) || Near(items ? Items : Speed, items)) return "按键太近，请移开";
            if (Array.IndexOf(Shared, key) >= 0 && (Near(Shared, !items) || Near(items ? Speed : Items, !items)))
                return items ? "与竞速赛按键重叠" : "与道具赛按键重叠";
            return null;
        }

        // A narrower display can bring a saved centre right on top of another button.
        // Find a nearby free spot just for this display. Keep the original on disk.
        internal TouchLayout Fit(Vector2 area)
        {
            if (changes.Count == 0 || area.x <= 0 || area.y <= Toolbar) return this;
            var result = this;
            foreach (var group in new[] { Shared, Speed, Items })
                foreach (var key in group)
                {
                    if (!changes.ContainsKey(key.id)) continue;
                    bool items = group == Items;
                    var point = result.Position(key, area, items);
                    float scale = Scale(key);
                    if (result.Conflict(key, area, point, scale, items) == null) continue;
                    if (result == this)
                    {
                        result = new TouchLayout(wheelMode);
                        foreach (var pair in changes) result.changes.Add(pair.Key, pair.Value);
                    }
                    if (!result.Relocate(key, area, point, scale, items))
                    {
                        result.ResetVisible();
                        return result;
                    }
                }
            return result;
        }

        bool Relocate(Key key, Vector2 area, Vector2 from, float scale, bool items)
        {
            for (float radius = 32; radius < area.x + area.y; radius += 32)
                for (int i = 0; i < 16; i++)
                {
                    float angle = Mathf.PI * i / 8;
                    var point = Limit(key, area, from + radius * new Vector2(Mathf.Cos(angle), Mathf.Sin(angle)), scale);
                    if (Conflict(key, area, point, scale, items) != null) continue;
                    Set(key, area, point, scale);
                    return true;
                }
            return false;
        }
    }
}
