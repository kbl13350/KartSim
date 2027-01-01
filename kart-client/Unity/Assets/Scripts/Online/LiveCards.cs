using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // written by tools/garage_cards.py
    [Serializable] public class PackLentFace { public int character, face, texture; }
    public partial class PackDocument { public PackLentFace[] faces; }
#pragma warning restore 0649

    /// <summary>
    /// The things on the cards of 我的物品 and of the garage, alive as in the web client (La0, Qv and Ho in its ui.js): each before a camera of
    /// its own, with as many pixels as the screen has there, none of them smoothed.
    /// </summary>
    sealed class LiveCards : MonoBehaviour
    {
        const int Rider = 1, Movement = 100;
        /// <summary>Between two of them, and from the kart of the page: farther than their cameras see.</summary>
        const float Apart = 200;

        sealed class Card
        {
            public OwnedItem one;
            public int spot;
            public Transform stand;
            public Camera view;
            public RenderTexture picture;
            public Action<float> show;
            public Action gone;
            /// <summary>What a kart's camera sees across, in the original's measure.</summary>
            public float zoom;
            public (float bottom, float top) figure;
            public bool shadow, used;
        }

        internal string address;
        internal int character, dye;
        /// <summary>One has come, or the window has another size.</summary>
        internal Action changed;
        readonly Dictionary<(int, int, int), Card> cards = new();
        readonly Queue<Card> waiting = new();
        /// <summary>The places in space that have a card now, of all pages.</summary>
        static readonly HashSet<int> spots = new();
        PackData moves, faces;
        bool busy;
        float scale;

        static GarageCards Book => Garage.Book.cards;

        static bool Has(OwnedItem one) => one.category switch
        {
            Server.KartSlot => Content.Kart(one.itemId) != null,
            Rider => Book.of.ContainsKey(one.itemId) && Content.Rider(one.itemId, 0) != null,
            RiderWear.UniformSlot => Content.UniformModel(one.itemId) > 0,
            RiderWear.SkidSlot => Book.skidMarks.Contains(one.itemId),
            _ => RiderWear.Has(one.category, one.itemId),
        };

        public void Begin() { foreach (var card in cards.Values) card.used = false; }

        /// <summary>What is not on the page any more goes.</summary>
        public void End()
        {
            foreach (var (key, card) in cards.Where(one => !one.Value.used).ToArray()) { Drop(card); cards.Remove(key); }
        }

        static Card Create(OwnedItem one, float zoom = 0, bool shadow = false)
        {
            int free = 1;
            while (!spots.Add(free)) free++;
            var card = new Card { one = one, spot = free, zoom = zoom, shadow = shadow, stand = new GameObject("Card") { layer = KartStage.Layer }.transform };
            card.stand.SetPositionAndRotation(new Vector3(0, -Apart * free, 0), Quaternion.Euler(-90, 0, 0));
            return card;
        }

        /// <summary>The phone's detail window keeps the static icon until its animated preview arrives.</summary>
        internal void Inspect(RectTransform fallback, ShopItem item, Outfit outfit, string server)
        {
            (address, character, dye) = (server, outfit.character, outfit.dye);
            var one = new OwnedItem { category = item.category, itemId = item.itemId };
            if (!Has(one)) return;
            var card = Create(one);
            cards.Add((item.category, item.itemId, 0), card);
            changed = () =>
            {
                if (card.show == null || card.picture || !fallback) return;
                var size = fallback.sizeDelta;
                var rect = UiKit.At("Model", fallback.parent, UiKit.Center, Vector2.zero, size);
                rect.SetSiblingIndex(fallback.GetSiblingIndex());
                var image = rect.gameObject.AddComponent<UnityEngine.UI.RawImage>();
                image.raycastTarget = false;
                image.material = KartStage.Laid;
                card.view.targetTexture = card.picture = KartStage.Unsmoothed(Vector2Int.RoundToInt(size * rect.lossyScale.x));
                Aim(card, size.x, size.y);
                card.view.enabled = true;
                image.texture = card.picture;
                fallback.gameObject.SetActive(false);
            };
            waiting.Enqueue(card);
            Load();
        }

        /// <summary>Lays the thing into its place on the board; false as long as it is not there. `zoom` and `shadow` are a kart's.</summary>
        public bool Lay(Easel b, OwnedItem one, float x, float y, float width, float height, float zoom = 3.7f, bool shadow = true)
        {
            var key = (one.category, one.itemId, (int)width);
            if (!cards.TryGetValue(key, out var card))
            {
                if (!Has(one)) return false;
                cards[key] = card = Create(one, zoom, shadow);
                waiting.Enqueue(card);
                Load();
            }
            card.used = true;
            if (card.show == null) return false;
            var whole = b.Whole(x, y, width, height, out var pixels);
            if (!card.picture || card.picture.width != pixels.x || card.picture.height != pixels.y)
            {
                Forget(card);
                card.view.targetTexture = card.picture = KartStage.Unsmoothed(pixels);
                Aim(card, width, height);
                card.view.enabled = true;
            }
            b.Live(card.picture, whole.x, whole.y, whole.width, whole.height);
            return true;
        }

        /// <summary>One after the other, so that the page stays alive.</summary>
        async void Load()
        {
            if (busy) return;
            busy = true;
            while (waiting.Count > 0)
            {
                var card = waiting.Dequeue();
                if (!card.stand) continue;
                try { await Bring(card); }
                catch (Exception error) { Debug.LogWarning($"no live card {card.one.category}:{card.one.itemId}: {error.Message}"); }
                if (!this) return;
                if (card.stand && card.show != null) changed?.Invoke();
                await Awaitable.NextFrameAsync();
                if (!this) return;
            }
            busy = false;
        }

        async Awaitable Bring(Card card)
        {
            var one = card.one;
            if (one.category == Server.KartSlot) await BringKart(card);
            else if (one.category == Rider) await BringRider(card);
            else if (one.category == RiderWear.UniformSlot)
            {
                int model = Content.UniformModel(one.itemId, character);
                var body = await Content.Get("riders", Content.Rider(model, 1, one.itemId), address);
                if (!card.stand) return;
                var pack = new GamePack(body, Content.Dye(dye, model)) { Upon = true };
                card.gone = pack.Dispose;
                var driver = new RiderView(pack, card.stand, false, false, onFoot: true);
                Film(card);
                (card.show = time => driver.Show(new RiderFrame { motorcycle = true }, time))(0);
                card.figure = driver.Figure.HeightRange(card.stand.position.y);
            }
            else
            {
                var own = one.category == RiderWear.SkidSlot ? await Bundled($"skidMark-{one.itemId}") : null;
                if (!card.stand) return;
                var model = await RiderWear.Alone(one.category, one.itemId, card.stand, address, own) ?? throw new IOException("its pack is not here");
                if (!card.stand) { model.Dispose(); return; }
                Film(card);
                model.seenBy = card.view;
                (card.show, card.gone) = (time => model.Show(default, time), model.Dispose);
                if (model.PetFigure is { } figure)
                {
                    card.show(0);
                    card.figure = figure.HeightRange(card.stand.position.y);
                }
            }
        }

        async Awaitable BringKart(Card card)
        {
            var one = card.one;
            var chassis = await Content.Get("karts", Content.Kart(one.itemId), address);
            var (linked, always) = (chassis.Document.linked, chassis.Document.alwaysLinked);
            var own = linked > 0 && chassis.Document.mount >= 0 && Content.Linked(linked) is { } entry ? await Content.Get("riders", entry, address) : null;
            if (!card.stand) return;
            var paint = Content.Paint(Book.paints.GetValueOrDefault(one.itemId != 0 ? one.itemId.ToString() : one.systemKey ?? "practiceKart"));
            var kart = KartView.Create(new GamePack(chassis, paint), own == null ? null : new GamePack(own, paint));
            foreach (var part in kart.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = KartStage.Layer;
            (kart.Upon, kart.OnCard, kart.Around.Shadow) = (true, true, card.shadow);
            Film(card);
            // One that is now a kart and now a character shows both.
            if (own != null && !always) { card.zoom = 0; kart.Parade(); }
            var state = KartStage.Idle;
            state.position = card.stand.position;
            (card.show, card.gone) = (time => kart.Show(state, 0, time), () => { if (kart) Destroy(kart.gameObject); });
            card.show(0);
        }

        async Awaitable BringRider(Card card)
        {
            int id = card.one.itemId;
            var body = await Content.Get("riders", Content.Rider(id, 0), address);
            moves ??= await Bundled("cards");
            faces ??= await Bundled("faces");
            if (!card.stand) return;
            var own = Content.Dye(0, id);
            GamePack pack = new(body, own) { Upon = true }, lent = new(faces, own);
            var rider = new RiderView(pack, card.stand, false, false) { Lent = face => Array.Find(faces.Document.faces, other => other.character == id && other.face == face) is { } found ? lent.Picture(found.texture) : null };
            rider.Learn(Movement, new GamePack(moves), moves.Document.rider.clips[Book.of[id]], 250);
            Film(card);
            card.gone = () => { pack.Dispose(); lent.Dispose(); };
            (card.show = time => rider.Show(new RiderFrame { begin = Movement }, time))(0);
        }

        static async Awaitable<PackData> Bundled(string name)
        {
            string file = Path.Combine(WebUi.Folder, "garage", name + ".kpk");
            await Awaitable.BackgroundThreadAsync();
            try { return new PackData(File.ReadAllBytes(file)); }
            finally { await Awaitable.MainThreadAsync(); }
        }

        static void Film(Card card)
        {
            var view = card.view = new GameObject("CardCamera").AddComponent<Camera>();
            (view.enabled, view.clearFlags, view.backgroundColor, view.cullingMask, view.allowHDR) = (false, CameraClearFlags.SolidColor, Color.clear, 1 << KartStage.Layer, false);
        }

        /// <summary>The web client's cameras; its x runs the other way.</summary>
        static void Aim(Card card, float width, float height)
        {
            var view = card.view;
            void Put(Vector3 from, Vector3 along) => view.transform.SetPositionAndRotation(card.stand.position + new Vector3(-from.x, from.y, from.z), Quaternion.LookRotation(new Vector3(-along.x, along.y, along.z)));
            // Degrees across, as the original counts them.
            void See(float across, float closer = 1) => view.fieldOfView = 2 * Mathf.Atan(Mathf.Tan(across * Mathf.Deg2Rad / 2) * height / width / closer) * Mathf.Rad2Deg;
            view.ResetProjectionMatrix();
            (view.nearClipPlane, view.farClipPlane, view.aspect) = (1, 100, width / height);
            if (card.one.category == Rider)
            {
                Put(new Vector3(-0.15f, 1, 2.9f), new Vector3(0.15f, 0, -2.9f));
                See(75 / 1.2f);
            }
            else if (card.one.category is RiderWear.UniformSlot or RiderWear.GroundPetSlot)
            {
                // The same card can hold a kitten or a rider with a very tall hat.
                // Leave space for the idle animation and fit both wide and narrow cards.
                bool pet = card.one.category == RiderWear.GroundPetSlot;
                var (bottom, top) = card.figure;
                float middle = (top + bottom) * 0.5f;
                var along = new Vector3(0.35f, pet ? -0.25f : -0.12f, pet ? -2.2f : -2.9f);
                Put(Vector3.up * middle - along, along);
                See(pet ? 46 : 60);
                float fit = 2 * Mathf.Atan((top - bottom) * 0.70f / along.magnitude) * Mathf.Rad2Deg;
                view.fieldOfView = Mathf.Max(view.fieldOfView, fit);
            }
            else if (card.one.category != Server.KartSlot)
            {
                float[] of = Book.cameras[card.one.category == RiderWear.SkidSlot ? "skidMark" : RiderWear.Kind(card.one.category)];
                Put(new Vector3(of[0], of[1], of[2]), new Vector3(of[3], of[4], of[5]));
                view.fieldOfView = of[6];
            }
            else if (card.zoom > 0)
            {
                Put(new Vector3(2, 3.6f, 8), new Vector3(-2, -3.3f, -8));
                See(75 / card.zoom);
            }
            else
            {
                var from = new Vector3(-0.9f, -0.3f, 3.2f);
                from *= 1 + 1 / from.magnitude;
                Put(new Vector3(0, 1.2f, 0) + from, -from);
                See(75 / 1.6f, 0.54f);
                var seen = view.projectionMatrix;
                (seen.m02, seen.m12) = (-10 / 222f, 24 / 222f * width / height);
                view.projectionMatrix = seen;
            }
        }

        void Update()
        {
            foreach (var card in cards.Values) card.show?.Invoke(Time.unscaledDeltaTime);
            if (scale == transform.lossyScale.x) return;
            scale = transform.lossyScale.x;
            changed?.Invoke();
        }

        void OnDestroy() { foreach (var card in cards.Values) Drop(card); }

        static void Forget(Card card)
        {
            if (card.view) card.view.targetTexture = null;
            if (!card.picture) return;
            card.picture.Release();
            Destroy(card.picture);
        }

        static void Drop(Card card)
        {
            Forget(card);
            spots.Remove(card.spot);
            card.gone?.Invoke();
            if (card.view) Destroy(card.view.gameObject);
            if (card.stand) DestroyImmediate(card.stand.gameObject);
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal (int there, int all) Dev => (cards.Values.Count(card => card.show != null), cards.Count);
#endif
    }
}
