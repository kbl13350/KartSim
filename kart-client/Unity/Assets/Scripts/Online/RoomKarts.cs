using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The karts of a room with their drivers, each before a camera of its own as on the web client's seats (lobby-avatar-camera.ts).</summary>
    sealed class RoomKarts : MonoBehaviour
    {
        /// <summary>The measure of a picture on the web client's stage.</summary>
        public const float Width = 245, Height = 308;

        sealed class Stand
        {
            public string worn;
            public KartView kart;
            public Camera view;
            public RenderTexture picture;
            public Vector3 place;
            public bool loading;
            public int character, pendingMotion;
        }

        readonly Dictionary<string, Stand> stands = new();
        string address;
        float sharpness;

        /// <summary>Lives and ends with the page. `sharpness` is how many pixels a unit of the web client's stage gets, smoothed; without it
        /// the pictures have the screen's own pixels, as in the web client.</summary>
        public static RoomKarts On(Component page, string address, float sharpness = 0)
        {
            var karts = page.gameObject.AddComponent<RoomKarts>();
            (karts.address, karts.sharpness) = (address, sharpness);
            return karts;
        }

        public void Set(RoomSnapshot room)
        {
            foreach (string gone in stands.Keys.Where(player => room.members.All(member => member.playerId != player)).ToArray())
            {
                Clear(stands[gone]);
                stands.Remove(gone);
            }
            foreach (var member in room.members)
            {
                // Only render slots the room can display, even during a change of mode.
                if (member.slot < 0 || member.slot >= RoomGames.MostSeats(room.gameplay) || member.equipment?.itemIds == null) continue;
                int Worn(int slot) => member.equipment.itemIds.TryGetValue(slot, out int item) ? item : 0;
                int team = room.Team ? member.team ?? 0 : 0;
                var outfit = new Outfit(Worn(Server.KartSlot), Worn(1), Worn(2), MultiRaceRules.RiderDye(room, member), member.equipment.itemIds);
                string worn = $"{outfit.kart}/{outfit.character}/{outfit.paint}/{outfit.dye}/{outfit.Plate}/{outfit.Uniform}/{team}/{string.Join("/", RiderWear.Slots.Concat(KartDriving.Slots).Select(Worn))}";
                if (!stands.TryGetValue(member.playerId, out var stand))
                {
                    int free = Enumerable.Range(0, 99).First(i => stands.Values.All(other => other.place.x != Far(i).x));
                    stands[member.playerId] = stand = new Stand { place = Far(free) };
                }
                if (stand.worn == worn) continue;
                stand.worn = worn;
                stand.character = outfit.character;
                stand.loading = true;
                Dress(stand, new Outfit(outfit.kart, outfit.character, outfit.paint, outfit.dye,
                    new Dictionary<int, int>(outfit.worn)), team);
            }
        }

        /// <summary>Keep the latest chat action for this player while the seat is loading or being redressed.</summary>
        public void Speak(string player, int motion)
        {
            if (stands.TryGetValue(player, out var stand)) stand.pendingMotion = motion;
        }

        static Vector3 Far(int i) => new(i * 60, -500, 0);

        /// <summary>The picture of a member's kart, in the size of its place.</summary>
        public void Show(Transform parent, Vector2 corner, Vector2 position, Vector2 size, string player)
        {
            if (!stands.TryGetValue(player, out var stand) || !stand.picture) return;
            var image = UiKit.At("Kart", parent, corner, position, size).gameObject.AddComponent<RawImage>();
            (image.texture, image.material) = (stand.picture, KartStage.Laid);
            image.raycastTarget = false;
            if (sharpness == 0) image.gameObject.AddComponent<Exact>().Lay(stand, image, new Rect(position.x, -position.y, size.x, size.y));
        }

        sealed class Exact : MonoBehaviour
        {
            Stand of;
            RawImage image;
            Rect place;
            public void Lay(Stand stand, RawImage shown, Rect at) { (of, image, place) = (stand, shown, at); LateUpdate(); }
            void LateUpdate()
            {
                if (!of.view) return;
                KartStage.Fit((RectTransform)transform, place, of.view, ref of.picture);
                if (image.texture != of.picture) image.texture = of.picture;
            }
        }

        async void Dress(Stand stand, Outfit outfit, int team)
        {
            // Each change creates a new key. Compare its identity after awaits, even for A → B → A.
            string worn = stand.worn;
            KartView kart = null;
            WornItems items = null;
            PackDocument chosen = null;
            int number = 0;
            // Whose kart or driver this client does not have is shown with the ones everybody has.
            for (int attempt = 0; attempt < 2 && !kart; attempt++)
            {
                try
                {
                    var entry = attempt == 0 ? Content.Kart(outfit.kart) ?? Content.Kart(0) : Content.Kart(0);
                    var chassis = await Content.Get("karts", entry, address);
                    int linked = chassis.Document.linked;
                    var driver = chassis.Document.mount < 0 ? null : await Content.LoadRider(attempt == 0 ? outfit.character : 2, entry.pose, attempt == 0 ? outfit.Uniform : 0, address, linked);
                    items = await RiderWear.Fetch(outfit.worn, address);
                    await KartDriving.LoadCoat(int.Parse(entry.id), address, outfit.worn);
                    if (!this || !ReferenceEquals(stand.worn, worn)) return;
                    kart = KartView.Create(new GamePack(chassis, Content.Paint(outfit.paint)) { Plate = outfit.Plate }, driver == null ? null
                        : new GamePack(driver, linked > 0 ? Content.Paint(outfit.paint) : Content.Dye(outfit.dye, outfit.character)), room: true);
                    (chosen, number) = (chassis.Document, attempt == 0 ? outfit.kart : 0);
                }
                catch (Exception error) { Debug.LogWarning($"kart {outfit.kart}, driver {outfit.character} on a seat: {error.Message}"); }
                if (!this || !ReferenceEquals(stand.worn, worn)) return;
            }
            stand.loading = false;
            if (!kart) return;
            if (stand.kart) Destroy(stand.kart.gameObject);
            stand.kart = kart;
            if (items != null) kart.Dress(items);
            foreach (var part in kart.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = KartStage.Layer;
            kart.ResetPose();
            kart.Depart();
            kart.transform.position = stand.place;
            if (!stand.view) Film(stand);
            // The web client's places have x the other way round.
            bool behind = chosen.reverse && team == 0;
            var from = team == 1 ? new Vector3(-1, 0.9f, 2.4f) : team == 2 ? new Vector3(1, 0.9f, 2.4f) : behind ? new Vector3(0.7f, 0.9f, -2.4f) : new Vector3(0, 0.7f, 2.8f);
            var at = new Vector3(0, 0.84f, 0);
            float wide = 75 / (behind ? 1 : 1.1f);
            bool pet = items?.packs.ContainsKey(RiderWear.GroundPetSlot) == true;
            // Karts with a character of their own: the web client looks higher at those that turn into it, and closer at the others.
            if (chosen.alwaysLinked)
            {
                if (!behind) (from.z, wide) = (2.8f, wide / 0.85f);
                if (number == 900 && team > 0) at.x = team == 1 ? 0.5f : -0.5f;
            }
            else if (chosen.linked > 0)
            {
                wide /= 0.9f;
                if (pet) (from.x, from.z, at.x) = (from.x * 0.6f, from.z + 0.3f, 0.31f);
                else (from.y, at.y) = (from.y + 1, at.y + 1);
            }
            // A ground pet stands outside the front wheel. Leave room for it in a narrow seat.
            if (pet)
            {
                at.x += 0.12f;
                wide *= 1.2f;
            }
            stand.view.fieldOfView = 2 * Mathf.Atan(Mathf.Tan(wide * Mathf.Deg2Rad / 2) * Height / Width) * Mathf.Rad2Deg;
            stand.view.transform.position = stand.place + from;
            stand.view.transform.LookAt(stand.place + at);
            Ready?.Invoke();
        }

        /// <summary>A picture is there that was not before.</summary>
        public Action Ready;

        void Film(Stand stand)
        {
            stand.picture = sharpness == 0 ? KartStage.Unsmoothed(new Vector2Int((int)Width, (int)Height))
                : new RenderTexture((int)(Width * sharpness), (int)(Height * sharpness), 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            stand.view = new GameObject("SeatCamera").AddComponent<Camera>();
            stand.view.targetTexture = stand.picture;
            stand.view.aspect = Width / Height;
            stand.view.clearFlags = CameraClearFlags.SolidColor;
            stand.view.backgroundColor = Color.clear;
            stand.view.cullingMask = 1 << KartStage.Layer;
            stand.view.allowHDR = false;
            (stand.view.nearClipPlane, stand.view.farClipPlane) = (0.5f, 30);
        }

        void Update()
        {
            foreach (var stand in stands.Values)
            {
                if (!stand.loading && stand.pendingMotion != 0)
                {
                    if (stand.kart) stand.kart.Act(stand.pendingMotion);
                    Content.Speak(stand.character, stand.pendingMotion, address);
                    stand.pendingMotion = 0;
                }
                if (stand.kart)
                    stand.kart.Show(new KartState { position = stand.place, forward = Vector3.forward, up = Vector3.up, right = Vector3.right, wheelNormal = Vector3.up, visualScale = Vector3.one, wheelCompression = Vector4.one * 0.5f }, 0, Time.deltaTime);
            }
        }

        static void Clear(Stand stand)
        {
            stand.worn = null;
            if (stand.kart) Destroy(stand.kart.gameObject);
            if (stand.view) { stand.view.targetTexture = null; Destroy(stand.view.gameObject); }
            if (stand.picture) { stand.picture.Release(); Destroy(stand.picture); }
        }

        void OnDestroy() { foreach (var stand in stands.Values) Clear(stand); }
    }
}
