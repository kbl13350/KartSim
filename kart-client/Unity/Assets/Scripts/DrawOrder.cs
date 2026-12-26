using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// The order in which a track's see-through parts are drawn: farthest first by the depth of each part's origin, moved by
    /// a bias of its own, and in the order of the scene where these are equal (e4 and jm in the web client's formats.js).
    /// Unity's own order goes by the middle of a part, which for water, light and shadows on the road is often another one.
    /// </summary>
    sealed class DrawOrder
    {
        const int Sky = -32000;  // its solid parts first; Unity takes 16 bits

        sealed class Item { public Renderer renderer; public Transform place; public Vector3 origin; public float bias, depth; public int turn, order; }

        readonly List<Item> world = new(), sky = new();
        // The karts of this frame have places of their own among the track's parts; between two of these there is room for eight.
        readonly List<(SortingGroup group, float depth)> karts = new();
        int step = 2;

        public void Add(PackObject item, Renderer renderer)
        {
            if (item.origin is not { Length: 3 } at) { renderer.sortingOrder = item.sky ? Sky + item.turn : item.turn; return; }
            (item.sky ? sky : world).Add(new Item { renderer = renderer, place = renderer.transform, origin = new Vector3(-at[0], at[1], at[2]), bias = item.bias, turn = item.turn });
        }

        /// <summary>All of the track's parts come before 0, where everything else is unless it asks for its place.</summary>
        public void Show(Transform view)
        {
            karts.Clear();
            step = Mathf.Clamp(30000 / (world.Count + 1), 2, 18);
            Sort(world, view, -step * world.Count, step);
            Sort(sky, view, Sky + 100, 2);
        }

        static void Sort(List<Item> items, Transform view, int first, int step)
        {
            Vector3 eye = view.position, forward = view.forward;
            foreach (var item in items) item.depth = item.bias + Vector3.Dot(item.place.position + item.origin - eye, forward);
            // From one picture to the next hardly anything changes places.
            for (int i = 1; i < items.Count; i++)
            {
                var item = items[i];
                int at = i;
                for (; at > 0 && (items[at - 1].depth < item.depth || items[at - 1].depth == item.depth && items[at - 1].turn > item.turn); at--) items[at] = items[at - 1];
                items[at] = item;
            }
            for (int i = 0; i < items.Count; i++)
            {
                var item = items[i];
                if (item.order == first + step * i) continue;
                item.renderer.sortingOrder = item.order = first + step * i;
            }
        }

        /// <summary>Puts a kart or another thing with see-through parts between those of the track; after <see cref="Show"/>.</summary>
        public void Arrange(Component thing, Transform view)
        {
            if (!thing.TryGetComponent<SortingGroup>(out var group)) group = thing.gameObject.AddComponent<SortingGroup>();
            group.enabled = true;
            karts.Add((group, Vector3.Dot(thing.transform.position - view.position, view.forward)));
            foreach (var kart in karts)
            {
                int order = Place(kart.depth, 1);
                if (kart.group.sortingOrder != order) kart.group.sortingOrder = order;
            }
        }

        /// <summary>The sortingOrder of what is seen through at this depth, before or behind the karts too; after they are arranged.</summary>
        public int At(float depth) => Place(depth, 0);

        int Place(float depth, int kart)
        {
            int low = 0, high = world.Count, farther = 0;
            while (low < high) { int middle = (low + high) / 2; if (world[middle].depth >= depth) low = middle + 1; else high = middle; }
            foreach (var other in karts) if ((kart == 0 ? other.depth >= depth : other.depth > depth) && (low == 0 || world[low - 1].depth >= other.depth)) farther++;
            return step * (low - world.Count) + Mathf.Min(1 - step + 2 * farther + kart, -1);
        }
    }
}
