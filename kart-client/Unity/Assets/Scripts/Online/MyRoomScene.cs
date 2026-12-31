using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.Rendering;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>
    /// The inside of 小屋: its scenery, the player and the guests walking about, the parked karts, and the camera that follows the player,
    /// as in the web client's my-room-scene.ts. Places and angles are the web's; only what is drawn is mirrored.
    /// </summary>
    sealed class MyRoomScene : MonoBehaviour
    {
        const int Layer = 10;
        const float Distance = 7, NearestZoom = 0.7f, Pitch = Mathf.PI * 0.045f, Eyes = 2;
        const float Speed = 3, Radius = 0.45f, Step = 0.35f;
        const double TurnRate = Math.PI * 4;
        const float GuestSpeed = 3.6f, Snap = 8, TellSeconds = 0.1f;

        /// <summary>Triangles, asked where a ray meets them; either side counts.</summary>
        sealed class Walls
        {
            readonly float[] points;
            public Walls(float[] points) => this.points = points;

            /// <summary>The way to each triangle the ray meets within `reach`.</summary>
            public IEnumerable<float> Hits(Vector3 from, Vector3 along, float reach)
            {
                for (int i = 0; i < points.Length; i += 9)
                {
                    float ax = points[i], ay = points[i + 1], az = points[i + 2];
                    float e1x = points[i + 3] - ax, e1y = points[i + 4] - ay, e1z = points[i + 5] - az, e2x = points[i + 6] - ax, e2y = points[i + 7] - ay, e2z = points[i + 8] - az;
                    float px = along.y * e2z - along.z * e2y, py = along.z * e2x - along.x * e2z, pz = along.x * e2y - along.y * e2x;
                    float det = e1x * px + e1y * py + e1z * pz;
                    if (Mathf.Abs(det) < 1e-9f) continue;
                    float tx = from.x - ax, ty = from.y - ay, tz = from.z - az, u = (tx * px + ty * py + tz * pz) / det;
                    if (u < 0 || u > 1) continue;
                    float qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x, v = (along.x * qx + along.y * qy + along.z * qz) / det;
                    if (v < 0 || u + v > 1) continue;
                    float way = (e2x * qx + e2y * qy + e2z * qz) / det;
                    if (way >= 0 && way <= reach) yield return way;
                }
            }
        }

        /// <summary>Somebody who walks: the player with an empty name, or a guest.</summary>
        sealed class Walker
        {
            public DriverOnFoot driver;
            public Outfit asked;
            public int slot, order;
            public Vector3 at, target;
            /// <summary>In the web client's precision: which way a rider turns to face the opposite direction hangs on the last digit.</summary>
            public double yaw, targetYaw;
            public bool moving, placed;
        }
        sealed class Parked { public KartView view; public Outfit asked; public Vector3 place; public float yaw, floor, lift; public int order; public bool known, stands; }

        string server;
        RawImage picture;
        Vector2Int size;
        MyRoomPlace room;
        TrackView scenery;
        Walls solid, floor;
        Camera view;
        RenderTexture texture;
        GamePack strides;
        readonly Walker own = new();
        readonly Dictionary<string, Walker> guests = new();
        readonly Dictionary<string, Parked> karts = new();
        float zoom = 1, toldAt;
        int loading;
        double ms;
        /// <summary>The others do not know yet how the player stands now.</summary>
        bool untold;

        /// <summary>The player has moved or stopped.</summary>
        public Action<MyRoomPose> Moved;
        /// <summary>Whether the keys walk now, and not a window or the field for the chat.</summary>
        public Func<bool> Free = () => true;
        /// <summary>From a phone's stick: x to the right, y into the room.</summary>
        public Vector2 Stick;
        /// <summary>In each frame, and after each picture.</summary>
        public Action Beat, Shown;
        public bool Ready => room != null && own.driver != null;
        public int Place => room?.id ?? 0;

        /// <summary>What shows through where the room's own colours do not cover, as behind the web client's canvas.</summary>
        public static readonly Color Behind = WebUi.Hex(0x152b4a);
        /// <summary>Where it is seen, over `Behind`, in as many pixels as that has on the screen; without a picture it rests.</summary>
        public RawImage Picture { set { picture = value; (value.enabled, value.material) = (false, KartStage.Laid); } }

        public static MyRoomScene Create(string server)
        {
            var scene = new GameObject("My room").AddComponent<MyRoomScene>();
            scene.server = server;
            var view = scene.view = new GameObject("Camera").AddComponent<Camera>();
            view.transform.SetParent(scene.transform, false);
            (view.fieldOfView, view.farClipPlane) = (52, 4000);
            (view.clearFlags, view.backgroundColor, view.cullingMask, view.allowHDR, view.enabled) = (CameraClearFlags.SolidColor, WebUi.Hex(0x8dc5e9), 1 << Layer, false, false);
            return scene;
        }

        static Vector3 Point(Vector3 at) => new(-at.x, at.y, at.z);
        static Quaternion Turn(double yaw) => Quaternion.Euler(0, (float)-yaw * Mathf.Rad2Deg, 0);
        static Vector3 Spot(float[] at) => new(at[0], at[1], at[2]);
        static double Wrapped(double angle) => Math.Atan2(Math.Sin(angle), Math.Cos(angle));
        float Ground => room.rider[3];

        // ---- what is in the room

        /// <summary>Another place around everybody; false when a later wish has overtaken it or it cannot be shown.</summary>
        public async Awaitable<bool> SetPlace(int id)
        {
            var next = MyRoomBook.Room(id);
            if (next == room) return true;
            int mine = ++loading;
            var data = await MyRoomBook.Scenery(next, server);
            var walls = await MyRoomBook.Walls(next, server);
            if (!this || mine != loading) return false;
            var pack = new GamePack(walls);
            (solid, floor) = (new Walls(pack.Array<float>(walls.Document.walk.solid)), new Walls(pack.Array<float>(walls.Document.walk.floor)));
            pack.Dispose();
            if (scenery) Destroy(scenery.gameObject);
            scenery = TrackView.Create(new GamePack(data), false);
            scenery.transform.SetParent(transform, false);
            int shell = (int)RenderQueue.Background;  // see HomeRoom
            foreach (var part in scenery.transform.Find("Sky").GetComponentsInChildren<MeshRenderer>()) { part.sharedMaterial.SetFloat("_ZWrite", 0); part.sharedMaterial.renderQueue = shell++; }
            foreach (var part in scenery.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = Layer;
            (room, zoom, ms) = (next, 1, 0);
            Begin();
            foreach (var guest in guests.Values) { guest.placed = false; Seat(guest); }
            foreach (var kart in karts.Values) kart.known = false;
            return true;
        }

        /// <summary>The player at the seat of that number, facing the camera.</summary>
        void Begin()
        {
            own.placed = false;
            Seat(own);
            own.yaw = own.targetYaw = 0;
            untold = true;
            Tell(false);
        }

        void Seat(Walker one)
        {
            if (one.placed || room == null) return;
            var spot = one.slot < room.riders.Length && room.riders[one.slot] != null ? room.riders[one.slot] : room.rider;
            one.at = one.target = new Vector3(spot[0], room.rider[1], spot[2]);
            one.placed = true;
        }

        public void SetSelf(Outfit outfit, int slot)
        {
            if (own.slot != slot) { own.slot = slot; if (room != null) Begin(); }
            Dress(own, outfit);
        }

        /// <summary>All others who are here.</summary>
        public void SetGuests(IEnumerable<MyRoomGuest> others)
        {
            var wanted = others.ToDictionary(one => one.id);
            foreach (string gone in guests.Keys.Where(id => !wanted.ContainsKey(id)).ToArray()) { guests[gone].order = -1; guests[gone].driver?.Dispose(); guests.Remove(gone); }
            foreach (var one in wanted.Values)
            {
                if (!guests.TryGetValue(one.id, out var guest)) { guest = guests[one.id] = new Walker { slot = one.slot }; if (one.pose is { } pose) Move(one.id, pose); }
                guest.slot = one.slot;
                Seat(guest);
                Dress(guest, MyRoomGuest.Dressed(one.looks));
            }
        }

        public void Move(string id, MyRoomPose pose)
        {
            if (!guests.TryGetValue(id, out var guest)) return;
            (guest.target, guest.targetYaw, guest.moving) = (new Vector3(pose.x, pose.y, pose.z), pose.yaw, pose.moving);
            if (guest.placed) return;
            (guest.at, guest.yaw, guest.placed) = (guest.target, guest.targetYaw, true);
        }

        internal static Outfit OnFoot(Outfit all) => new(0, all.character, 0, all.dye > 0 ? all.dye : 1, all.worn?.Where(one => DriverOnFoot.Slots.Contains(one.Key)).ToDictionary(one => one.Key, one => one.Value));

        async void Dress(Walker one, Outfit outfit)
        {
            outfit = OnFoot(outfit);
            if (one.order > 0 && one.asked.Equals(outfit)) return;
            int mine = ++one.order;
            one.asked = outfit;
            try
            {
                strides ??= new GamePack(await MyRoomBook.Strides(server));
                var driver = await DriverOnFoot.Create(transform, outfit, server, Layer);
                if (!this || one.order != mine) { driver.Dispose(); return; }
                one.driver?.Dispose();
                one.driver = driver;
                if (MyRoomBook.Stride(outfit.character) is >= 0 and var clip) driver.Learn(strides, clip);
                if (outfit.worn != null) await driver.Dress(outfit.worn, server, true);
            }
            catch (Exception error) { Debug.LogWarning($"driver {outfit.character} in a room: {error.Message}"); }
        }

        /// <summary>The karts that stand here by the names of their places: "own", "show0", "show1", "row1" to "row7".</summary>
        public void SetKarts(Dictionary<string, Outfit> wanted)
        {
            foreach (string gone in karts.Keys.Where(name => !wanted.ContainsKey(name)).ToArray()) { karts[gone].order = -1; if (karts[gone].view) Destroy(karts[gone].view.gameObject); karts.Remove(gone); }
            foreach (var (name, outfit) in wanted)
            {
                if (!karts.TryGetValue(name, out var kart)) kart = karts[name] = new Parked();
                if (kart.order > 0 && kart.asked.Equals(outfit)) continue;
                kart.asked = outfit;
                Fetch(kart);
            }
        }

        async void Fetch(Parked kart)
        {
            int mine = ++kart.order;
            var outfit = kart.asked;
            try
            {
                var entry = Content.Kart(outfit.kart) ?? Content.Kart(0);
                var chassis = await Content.Get("karts", entry, server);
                int linked = chassis.Document.linked;
                var driver = linked > 0 && Content.Linked(linked) is { } ownDriver ? await Content.Get("riders", ownDriver, server) : null;
                var items = await RiderWear.Fetch(outfit.worn, server);
                await KartDriving.LoadCoat(int.Parse(entry.id), server, outfit.worn);
                if (!this || kart.order != mine) return;
                var made = KartView.Create(new GamePack(chassis, Content.Paint(outfit.paint)) { Plate = outfit.Plate }, driver == null ? null : new GamePack(driver, Content.Paint(outfit.paint)));
                made.transform.SetParent(transform, false);
                made.Dress(items);
                made.ResetPose();
                made.Depart();
                made.ShowRider(false);
                made.Leave(true);
                foreach (var part in made.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = Layer;
                made.transform.Find("Shadow").gameObject.SetActive(false);
                if (kart.view) Destroy(kart.view.gameObject);
                (kart.view, kart.known) = (made, false);
            }
            catch (Exception error) { Debug.LogWarning($"kart {outfit.kart} in a room: {error.Message}"); }
        }

        void Park(string name, Parked kart)
        {
            if (!kart.view) return;
            if (!kart.known)
            {
                float[] place = name == "own" ? room.parking : name.StartsWith("show") ? room.displays.ElementAtOrDefault(name[4] - '0') : room.row.ElementAtOrDefault(name[3] - '1');
                (kart.known, kart.stands) = (true, place != null);
                kart.view.gameObject.SetActive(kart.stands);
                if (!kart.stands) return;
                (kart.place, kart.floor, kart.yaw) = (Spot(place), place[3], name.StartsWith("row") ? 0 : Mathf.PI / 2);
                kart.view.transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
                kart.view.transform.localScale = Vector3.one * Scale;
                kart.lift = -kart.view.Lowest();
            }
            if (!kart.stands) return;
            var ahead = Turn(kart.yaw) * Vector3.forward;
            kart.view.Show(new KartState { position = Point(new Vector3(kart.place.x, kart.floor + kart.lift, kart.place.z)), forward = ahead, up = Vector3.up, right = Vector3.Cross(Vector3.up, ahead), wheelNormal = Vector3.up,
                visualScale = Vector3.one, wheelCompression = Vector4.one * 0.5f }, 0, Time.deltaTime);
        }

        /// <summary>How large karts are in this room.</summary>
        float Scale => room.kartScale;

        // ---- walking

        /// <summary>The direction on the screen: to the right, and up, which is into the room. Its length does not count.</summary>
        (float right, float up) Wish()
        {
            if (!Free()) return default;
            if (Stick != Vector2.zero) return Stick.magnitude > 0.35f ? (Stick.x, Stick.y) : default;
            if (Keyboard.current is not { } keys || keys.ctrlKey.isPressed || keys.altKey.isPressed || keys.leftMetaKey.isPressed || keys.rightMetaKey.isPressed) return default;
            int Held(Key one, Key other) => keys[one].isPressed || keys[other].isPressed ? 1 : 0;
            return (Held(Key.D, Key.RightArrow) - Held(Key.A, Key.LeftArrow), Held(Key.W, Key.UpArrow) - Held(Key.S, Key.DownArrow));
        }

        /// <summary>Goes at once where it is wished and turns that way meanwhile; the direction stays when something stops the player.</summary>
        void Walk(float delta)
        {
            var (right, up) = Wish();
            own.moving = false;
            if (right != 0 || up != 0)
            {
                double heading = Math.Atan2(right, -up);
                if (heading != own.targetYaw) (own.targetYaw, untold) = (heading, true);
                float way = Speed * delta / Mathf.Sqrt(right * right + up * up);
                float x = Mathf.Clamp(own.at.x + right * way, room.area[0], room.area[1]), z = Mathf.Clamp(own.at.z - up * way, room.area[2], room.area[3]);
                // Along what is in the way of a slanted step.
                if (Can(x, z)) (own.at.x, own.at.z, own.moving) = (x, z, true);
                else if (right != 0 && up != 0) { if (Can(x, own.at.z)) (own.at.x, own.moving) = (x, true); else if (Can(own.at.x, z)) (own.at.z, own.moving) = (z, true); }
            }
            double turn = Wrapped(own.targetYaw - own.yaw), most = TurnRate * delta;
            own.yaw = Math.Abs(turn) <= most ? own.targetYaw : own.yaw + Math.Sign(turn) * most;
            Tell(own.moving);
        }

        /// <summary>It always looks into the room from the front and goes exactly with the player. What hangs between them is cut away.</summary>
        void Look()
        {
            float distance = Distance * zoom;
            var target = new Vector3(own.at.x, Ground + Eyes * zoom, own.at.z);
            view.nearClipPlane = distance * 0.5f;
            view.transform.position = Point(target + new Vector3(0, Mathf.Sin(Pitch), Mathf.Cos(Pitch)) * distance);
            view.transform.LookAt(Point(target));
        }

        /// <summary>Not into a parked kart, a wall or a step, and not over an edge.</summary>
        bool Can(float x, float z)
        {
            float dx = x - own.at.x, dz = z - own.at.z, way = Mathf.Sqrt(dx * dx + dz * dz);
            if (way < 1e-8f) return false;
            float apart = 1.8f * Scale;
            if (new Vector2(x - room.parking[0], z - room.parking[2]).magnitude <= apart || karts.Any(kart => kart.Key != "own" && kart.Value.view && kart.Value.stands && new Vector2(x - kart.Value.place.x, z - kart.Value.place.z).magnitude <= apart)) return false;
            float ground = Ground;
            Vector3 along = new(dx / way, 0, dz / way), side = new Vector3(-along.z, 0, along.x) * (Radius * 0.7f);
            foreach (float height in new[] { 0.4f, 1.1f })
                for (int by = -1; by <= 1; by++)
                    if (solid.Hits(new Vector3(own.at.x, ground + height, own.at.z) + side * by, along, way + Radius).Any()) return false;
            Vector3 over = new(x, ground + 1.2f, z);
            if (solid.Hits(over, Vector3.down, 2.7f).DefaultIfEmpty(9).Min() < 1.2f - Step) return false;
            return floor.Hits(over, Vector3.down, 2.7f).Any(down => Mathf.Abs(1.2f - down) <= Step);
        }

        void Tell(bool moving)
        {
            if (!moving && !untold) return;
            // A stick turns also a player who cannot go on, in every picture.
            bool later = (moving || Stick != Vector2.zero) && Time.unscaledTime - toldAt < TellSeconds;
            untold = moving || later;
            if (later) return;
            toldAt = Time.unscaledTime;
            Moved?.Invoke(new MyRoomPose { x = own.at.x, y = own.at.y, z = own.at.z, yaw = own.targetYaw, moving = moving });
        }

        /// <summary>By the wheel: `pixels` as a browser counts them.</summary>
        public void Zoom(float pixels) => zoom = Mathf.Clamp(zoom * Mathf.Exp(pixels * 0.001f), NearestZoom, 1);

        void Follow(Walker guest, float delta)
        {
            var way = guest.target - guest.at;
            way.y = 0;
            float far = way.magnitude;
            if (far > Snap) guest.at = guest.target; else if (far > 0.01f) guest.at += way * Mathf.Min(1, GuestSpeed * delta / far);
            guest.at.y = room.rider[1];
            guest.yaw += Wrapped(guest.targetYaw - guest.yaw) * Mathf.Min(1, delta * 12);
            Stand(guest, guest.moving || far > 0.15f);
        }

        void Stand(Walker one, bool walking)
        {
            if (one.driver == null) return;
            one.driver.Place(Point(new Vector3(one.at.x, Ground, one.at.z)), Turn(one.yaw));
            one.driver.Show(Time.deltaTime, walking);
        }

        void Update() => Beat?.Invoke();

        void LateUpdate()
        {
            view.enabled = room != null && picture && picture.gameObject.activeInHierarchy;
            if (room == null || !view.enabled) return;
            var corners = new Vector3[4];
            picture.rectTransform.GetWorldCorners(corners);
            int wide = Mathf.Max(16, Mathf.RoundToInt(corners[2].x - corners[0].x)), high = Mathf.Max(16, Mathf.RoundToInt(corners[2].y - corners[0].y));
            if (!texture || size.x != wide || size.y != high)
            {
                view.targetTexture = null;
                if (texture) { texture.Release(); Destroy(texture); }
                size = new Vector2Int(wide, high);
                view.targetTexture = texture = new RenderTexture(wide, high, 24, RenderTextureFormat.ARGB32) { antiAliasing = 4 };
            }
            float delta = Mathf.Min(0.1f, Time.unscaledDeltaTime);
            if (own.driver != null) Walk(delta);
            Stand(own, own.moving);
            foreach (var guest in guests.Values) Follow(guest, delta);
            foreach (var (name, kart) in karts) Park(name, kart);
            Look();
            ms += Time.deltaTime * 1000;
            scenery.Show(ms, view.transform);
            (picture.texture, picture.enabled) = (texture, true);
            Shown?.Invoke();
        }

        /// <summary>Where the heads are in the picture, 0 to 1 from its upper left corner, the farthest first; the player's name is empty.</summary>
        public List<(string id, Vector2 at)> Heads()
        {
            var heads = new List<(string id, Vector2 at)>();
            void Add(string id, Walker one)
            {
                if (one.driver == null) return;
                var at = view.WorldToViewportPoint(Point(new Vector3(one.at.x, Ground + one.driver.Height, one.at.z)));
                if (at.z > view.nearClipPlane) heads.Add((id, new Vector2(at.x, 1 - at.y)));
            }
            if (room == null) return heads;
            Add("", own);
            foreach (var (id, guest) in guests) Add(id, guest);
            heads.Sort((one, other) => one.at.y.CompareTo(other.at.y));
            return heads;
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        internal string DevState => $"at={own.at.x:0.000},{own.at.z:0.000} yaw={own.yaw:0.000} heading={own.targetYaw:0.000} moving={own.moving} camera={-view.transform.position.x:0.000},{view.transform.position.y:0.000},{view.transform.position.z:0.000} near={view.nearClipPlane:0.000} ground={Ground:0.000} guests={string.Join(";", guests.Values.Select(one => $"{one.at.x:0.000},{one.at.z:0.000} yaw {one.yaw:0.000}{(one.driver == null ? " unseen" : "")}"))} karts={karts.Count(one => one.Value.view)}/{karts.Count}";
#endif

        void OnDestroy()
        {
            own.order = -1;
            own.driver?.Dispose();
            foreach (var guest in guests.Values) { guest.order = -1; guest.driver?.Dispose(); }
            foreach (var kart in karts.Values) kart.order = -1;
            strides?.Dispose();
            if (texture) { texture.Release(); Destroy(texture); }
        }
    }
}
