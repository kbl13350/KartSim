using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The room behind the lobby with the driver and the parked kart, as the web client shows it (its my-room-scene.ts). It is
    /// read once and stays; its camera works only while a page shows it.
    /// </summary>
    public sealed class HomeRoom : MonoBehaviour
    {
        const int Layer = 9;
        const float FadeSeconds = 0.45f;

        static HomeRoom room;
        /// <summary>The room while a page shows it with its kart.</summary>
        public static HomeRoom Current => room && room.Seen && room.figures ? room : null;
        /// <summary>The web client only hides its lobby under this page: the room is there at once when it comes back.</summary>
        internal static bool Kept;
        bool Seen => view && picture && picture.gameObject.activeInHierarchy;

        WebRoom chosen, place;
        TrackView scenery;
        Camera view;
        RenderTexture texture;
        RawImage picture;
        DriverOnFoot driver;
        Outfit dressed;
        Dictionary<int, int> worn;
        KartView kart;
        float lift, shown;
        /// <summary>So long the still picture stands there first, longer while the web client reads the room.</summary>
        float wait = 1;
        double sceneMs;
        bool asked, settled, figures;

        /// <summary>The number of the room to show: the player's own.</summary>
        internal static int Wanted;
        static WebRoom Chosen => WebUi.Data.home is var home && (Wanted == 0 || Wanted == home.room.id) ? home.room : home.rooms.FirstOrDefault(one => one.id == Wanted) ?? home.rooms.First(one => one.standard);

        /// <summary>
        /// Puts the room into a page, over its whole width; the still picture behind it shines through what is translucent. Without `figures`
        /// the driver and the kart are not there: so it stands behind the shop.
        /// </summary>
        internal static (RawImage still, RawImage room) Show(Transform page, string still, string server, Outfit outfit, Dictionary<int, int> equipped, bool figures = true)
        {
            WebUi.Fill(page, 0, 0, 1600, 834, WebUi.Hex(0x0b1426), true);
            var behind = WebUi.Draw(page, still, 0, 0, 1600, 834, false);
            behind.uvRect = new Rect(0, 33 / 900f, 1, 834 / 900f);
            if (room && room.chosen != Chosen) { DestroyImmediate(room.gameObject); room = null; }
            if (!room)
            {
                room = new GameObject("Lobby room").AddComponent<HomeRoom>();
                room.place = room.chosen = Chosen;
            }
            room.picture = WebUi.Box("Room", page, 0, 0, 1600, 834).gameObject.AddComponent<RawImage>();
            room.picture.raycastTarget = false;
            room.picture.enabled = false;
            room.picture.material = KartStage.Laid;
            room.Load(server);
            room.figures = figures;
            if (figures) room.Dress(server, outfit, equipped);
            return (behind, room.picture);
        }

        static Vector3 Point(float[] at) => new(-at[0], at[1], at[2]);  // the packs are mirrored
        static Quaternion Turn(float yaw) => Quaternion.Euler(0, -yaw * Mathf.Rad2Deg, 0);

        async void Load(string server)
        {
            if (asked) return;
            asked = true;
            try
            {
                PackData data = null;
                if (place != WebUi.Data.home.room)
                    try { data = await Content.Get("rooms", new PackEntry { id = place.id.ToString(), hash = place.hash, bytes = place.bytes }, server); }
                    catch (Exception error) { Debug.LogWarning($"room {place.id}: {error.Message}"); place = WebUi.Data.home.room; }
                if (data == null)
                {
                    string file = Path.Combine(WebUi.Folder, "room.kpk");
                    await Awaitable.BackgroundThreadAsync();
                    data = new PackData(File.ReadAllBytes(file));
                    await Awaitable.MainThreadAsync();
                }
                if (!this) return;
                settled = true;
                scenery = TrackView.Create(new GamePack(data), false);
                scenery.transform.SetParent(transform, false);
                // The original clears the depth after its sky: here the two shells of it follow each other without depth.
                int shell = (int)RenderQueue.Background;
                foreach (var part in scenery.transform.Find("Sky").GetComponentsInChildren<MeshRenderer>())
                {
                    part.sharedMaterial.SetFloat("_ZWrite", 0);
                    part.sharedMaterial.renderQueue = shell++;
                }
                foreach (var part in scenery.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = Layer;
                view = new GameObject("Camera").AddComponent<Camera>();
                view.transform.SetParent(transform, false);
                view.transform.position = Point(place.camera);
                view.transform.LookAt(Point(place.target));
                (view.fieldOfView, view.nearClipPlane, view.farClipPlane) = (52, 0.1f, 4000);
                (view.clearFlags, view.backgroundColor) = (CameraClearFlags.SolidColor, WebUi.Hex(0x8dc5e9));
                view.cullingMask = 1 << Layer | 1 << KartStage.Layer;
                view.allowHDR = false;
            }
            catch (Exception error) { Debug.LogWarning($"no lobby room: {error}"); }
        }

        async void Dress(string server, Outfit outfit, Dictionary<int, int> equipped)
        {
            var wanted = DriverOnFoot.Slots.ToDictionary(slot => slot, slot => equipped.TryGetValue(slot, out int item) ? item : 0);
            if (worn != null && dressed.character == outfit.character && dressed.dye == outfit.dye && DriverOnFoot.Slots.All(slot => worn[slot] == wanted[slot])) return;
            // The lobby can reopen with another outfit while a previous model is downloading.
            (dressed, worn) = (outfit, wanted);
            try
            {
                while (this && worn == wanted && !settled) await Awaitable.NextFrameAsync();  // where the driver stands is known then
                if (!this || worn != wanted) return;
                var other = await DriverOnFoot.Create(transform, new Outfit(0, outfit.character, 0, outfit.dye > 0 ? outfit.dye : 1, wanted), server, Layer);
                if (!this || worn != wanted) { other.Dispose(); return; }
                driver?.Dispose();
                driver = other;
                driver.Place(Point(place.rider), Turn(place.riderYaw));
                await driver.Dress(wanted, server, true);
            }
            catch (Exception error)
            {
                if (worn == wanted) worn = null;
                Debug.LogWarning($"no driver in the lobby: {error.Message}");
            }
        }

        /// <summary>Parks the kart beside the driver, its lowest point on the floor.</summary>
        public void Take(KartView one)
        {
            one.Leave(true);
            one.transform.Find("Shadow").gameObject.SetActive(false);
            one.transform.localScale = Vector3.one * place.kartScale;
            if (kart != one)
            {
                kart = one;
                one.ResetPose();  // the shop has it move by itself
                one.Depart();
                one.ShowRider(false);
                one.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                lift = -one.Lowest();
            }
            one.ShowRider(false);
            one.transform.SetPositionAndRotation(Point(place.kart) + Vector3.up * lift, Turn(place.kartYaw));
        }

        void LateUpdate()
        {
            bool seen = Seen;
            if (view) view.enabled = seen;
            // It stands where tracks lead through, too, and the camera of a race sees everything.
            if (scenery && scenery.gameObject.activeSelf != seen) scenery.gameObject.SetActive(seen);
            if (!seen) driver?.Root.gameObject.SetActive(false);
            if (kart && !(seen && figures)) { kart.transform.localScale = Vector3.one; kart = null; }
            if (!seen) { if (!Kept) shown = 0; return; }
            view.cullingMask = figures ? 1 << Layer | 1 << KartStage.Layer : 1 << Layer;
            driver?.Root.gameObject.SetActive(figures);
            int height = Mathf.RoundToInt(834 * Mathf.Min(Screen.width / 1600f, Screen.height / 900f)), width = Mathf.RoundToInt(height * 1600f / 834);
            if (!texture || texture.height != height)
            {
                view.targetTexture = null;
                if (texture) { texture.Release(); Destroy(texture); }
                view.targetTexture = texture = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            }
            sceneMs += Time.deltaTime * 1000;
            scenery.Show(sceneMs, view.transform);
            if (figures) driver?.Show(Time.deltaTime);
            picture.texture = texture;
            picture.enabled = true;
            shown += Time.unscaledDeltaTime;
            picture.color = new Color(1, 1, 1, RunningBar.Curve((shown - wait) / FadeSeconds, 0.25f, 0.1f, 0.25f, 1));
            if (shown > wait + FadeSeconds) wait = 0.45f;
        }

        void OnDestroy()
        {
            driver?.Dispose();
            if (texture) { texture.Release(); Destroy(texture); }
        }
    }
}
