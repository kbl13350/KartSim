using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// The order in which what is seen through on a kart, its driver and the things he wears is drawn (e4 and jm in the web
    /// client's formats.js): from far to near by the depth of each part's node, and what is as far in the scene's order.
    /// Unity goes by the middle of the bounds, so each part gets one on the way ahead, and no two the same. In a SortingGroup,
    /// as karts are in a race, it takes them all to be as far away: there each part gets a number, all of them below 0, where the rest is.
    /// </summary>
    sealed class RiderWearOrder
    {
        sealed class Sheet
        {
            public Renderer renderer;
            public Transform place;
            public WornModel model;
            public Vector3 middle;
            public float bias, reach, depth;
            public int turn, order;
            public bool first, light, line, own, joined;
            public bool Shown => model is not { Visible: false };
        }

        readonly List<Sheet> sheets = new();
        readonly Transform middle;
        bool needed, grouped, ghost, room;
        /// <summary>Whether it stands in the lobby's room: see Leave.</summary>
        public bool Room => room;

        /// <summary>`body`: the kart with its driver, or the driver alone, without anything worn yet.</summary>
        public RiderWearOrder(Transform body)
        {
            middle = body;
            Add(body);
        }

        /// <summary>A figure's own parts. `place`: what stands for the place of all of them.</summary>
        public void Add(Transform figure, Transform place = null)
        {
            foreach (var renderer in figure.GetComponentsInChildren<Renderer>(true))
            {
                var material = renderer.sharedMaterial;
                if (material.renderQueue < (int)RenderQueue.Transparent || material.shader.name is not ("Kart/Outline" or "Kart/Toon" or "Kart/Scenery")) continue;
                Add(renderer, place ? place : renderer.transform, material.shader.name == "Kart/Outline" ? 0 : -0.01f, renderer.bounds.extents.magnitude, null, false, renderer.localBounds.center);
            }
        }

        /// <summary>`first`: comes before all the others, in the scene's order. `middle`: see Leave.</summary>
        public void Add(Renderer renderer, Transform place, float bias, float reach, WornModel model, bool first, Vector3 middle = default)
        {
            var material = renderer.sharedMaterial;
            bool line = material.shader.name == "Kart/Outline";
            sheets.Add(new Sheet { renderer = renderer, place = place, bias = bias, reach = reach, model = model, middle = middle, turn = sheets.Count,
                first = first, light = first && material.GetFloat("_DstBlend") > 0, line = line });
            // Outlines alone are black over black: Unity's own order does.
            needed |= model != null && !line;
        }

        /// <summary>For a ghost, whose solid parts are seen through too. The lines of its kart and driver are one mesh, as near as the nearest of these parts (toon-outline-batch.ts); those of the kart that are `without` lines do not count.</summary>
        public void AddSolid(HashSet<Transform> worn, HashSet<Transform> without)
        {
            var known = sheets.ToDictionary(sheet => sheet.renderer);
            sheets.Clear();
            foreach (var renderer in middle.GetComponentsInChildren<Renderer>(true))
            {
                if (known.TryGetValue(renderer, out var sheet))
                {
                    sheets.Add(sheet);
                    (sheet.turn, sheet.first) = (sheets.Count, false);
                }
                else if (renderer.sharedMaterial.shader.name == "Kart/Toon")
                    Add(renderer, renderer.transform, -0.01f, renderer.bounds.extents.magnitude, null, false);
                else continue;
                bool Under(HashSet<Transform> those, Transform at) => at && at != middle && (those.Contains(at) || Under(those, at.parent));
                sheet = sheets[^1];
                sheet.joined = sheet.line && sheet.model == null;
                sheet.own = !sheet.line && sheet.model == null && renderer.sharedMaterial.shader.name == "Kart/Toon" && !without.Contains(renderer.transform) && !Under(worn, renderer.transform);
            }
            needed = ghost = true;
        }

        /// <summary>From now on the kart is in a SortingGroup. Unity puts these in order after the frame's scripts, so Show has to come before.</summary>
        public void Group()
        {
            if (grouped) return;
            Leave(false);
            grouped = true;
            foreach (var sheet in sheets) sheet.renderer.ResetBounds();
        }

        /// <summary>
        /// Out of the SortingGroup again: the bounds decide. In the lobby's `room` the web client does not sort by itself, and three.js goes
        /// by the middle of the points a part's model has, lets nothing come first, and draws all lines at the end, the kart's over
        /// the driver's aura too.
        /// </summary>
        public void Leave(bool room)
        {
            if (grouped) foreach (var sheet in sheets) sheet.renderer.sortingOrder = sheet.order = 0;
            grouped = false;
            if (this.room == room) return;
            this.room = room;
            foreach (var sheet in sheets)
                if (sheet.line) sheet.renderer.sharedMaterial.renderQueue = (int)RenderQueue.Transparent + (room ? 1 : 0);
                else if (sheet.light) sheet.renderer.sharedMaterial.renderQueue = (int)RenderQueue.Transparent - (room ? 0 : 1);
        }

        int Turn(Sheet sheet) => sheet.first && !(room && sheet.light) ? 0 : room && sheet.line ? 2 : 1;

        // What is in one place comes out a hair apart when it is moved by different nodes.
        bool After(Sheet a, Sheet b)
        {
            int one = Turn(a), other = Turn(b);
            if (one != other) return one > other;
            return one > 0 && Mathf.Abs(a.depth - b.depth) > (room ? 2e-6f : 1e-4f) ? a.depth < b.depth : a.turn > b.turn;
        }

        public void Show(Transform view)
        {
            if (!needed) return;
            Vector3 eye = view.position, ahead = view.forward;
            if (Vector3.Dot(middle.position - eye, ahead) < -10) return;
            // Where the hidden ones stand among the others does not matter.
            foreach (var sheet in sheets)
                if (sheet.Shown) sheet.depth = room ? Vector3.Dot(sheet.renderer.transform.TransformPoint(sheet.middle) - eye, ahead) : Vector3.Dot(sheet.place.position - eye, ahead) + sheet.bias;
            if (ghost)
            {
                float nearest = float.MaxValue;
                foreach (var sheet in sheets) if (sheet.own && sheet.renderer.gameObject.activeInHierarchy) nearest = Mathf.Min(nearest, sheet.depth - sheet.bias);
                foreach (var sheet in sheets) if (sheet.joined) sheet.depth = nearest;
            }
            // From one picture to the next hardly anything changes places.
            for (int i = 1; i < sheets.Count; i++)
            {
                var one = sheets[i];
                int at = i;
                for (; at > 0 && After(sheets[at - 1], one); at--) sheets[at] = sheets[at - 1];
                sheets[at] = one;
            }
            if (grouped)
            {
                for (int i = 0; i < sheets.Count; i++) if (sheets[i].order != i - sheets.Count && sheets[i].Shown) sheets[i].renderer.sortingOrder = sheets[i].order = i - sheets.Count;
                return;
            }
            float last = float.MaxValue;
            int turn = 0;
            foreach (var sheet in sheets)
            {
                if (!sheet.Shown) continue;
                if (Turn(sheet) != turn) (turn, last) = (Turn(sheet), float.MaxValue);
                // The middle of a part may be behind the camera, where Unity draws nothing: such ones are squeezed in before it, as near as they come.
                last = Mathf.Min(sheet.depth < 1 ? 1 / (2 - sheet.depth) : sheet.depth, last - 1e-4f);
                sheet.renderer.bounds = new Bounds(eye + ahead * last, Vector3.one * Mathf.Max(1, sheet.reach * 2));
            }
        }
    }
}
