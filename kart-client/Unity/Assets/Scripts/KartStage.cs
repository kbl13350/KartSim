using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.Rendering;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>The kart, with or without its driver, in a place of a desktop page. It can be turned with the mouse.</summary>
    public sealed class KartStage : MonoBehaviour, IDragHandler, IEndDragHandler
    {
        /// <summary>Only the camera of the pages looks at this layer alone; races see it like all the rest.</summary>
        public const int Layer = 8;

        static readonly int fog = Shader.PropertyToID("_KartFog");
        static Vector4 raceFog;

        /// <summary>The fog that a race has left does not lie over what pages show: the scenes of the web client's pages have none. Only the
        /// cameras of races see the first layer.</summary>
        [RuntimeInitializeOnLoadMethod]
        static void ClearPages()
        {
            RenderPipelineManager.beginCameraRendering += (_, camera) => { raceFog = Shader.GetGlobalVector(fog); if ((camera.cullingMask & 1) == 0) Shader.SetGlobalVector(fog, Vector4.zero); };
            RenderPipelineManager.endCameraRendering += (_, _) => Shader.SetGlobalVector(fog, raceFog);
        }

        public static KartStage Current { get; private set; }

        static Material laid;
        /// <summary>For the picture of a camera that clears to nothing: its colours hold their alpha already, and light has none.</summary>
        internal static Material Laid => laid ? laid : laid = new Material(GamePack.LoadShader("KartLaid"));

        Camera view;
        internal Camera View => view;
        Rect place;
        readonly System.Collections.Generic.List<RawImage> shows = new();
        RenderTexture picture;
        float yaw, pitch, metres, lift, angle, aside;
        bool rider;

        /// <summary>`yaw` 0 shows the front; `metres` is what the place is high, `lift` the height in its middle and `aside` what is there of the
        /// kart's right; `angle` is the camera's.</summary>
        internal static KartStage Show(Transform parent, float x, float y, float width, float height, float yaw, float pitch, float metres, float lift, bool rider, float angle = 26, float aside = 0)
        {
            var rect = WebUi.Box("Kart", parent, x, y, width, height);
            var stage = rect.gameObject.AddComponent<KartStage>();
            stage.place = new Rect(x, y, width, height);
            (stage.yaw, stage.pitch, stage.metres, stage.lift, stage.rider, stage.angle, stage.aside) = (yaw, pitch, metres, lift, rider, angle, aside);
            stage.view = new GameObject("KartCamera").AddComponent<Camera>();
            stage.view.clearFlags = CameraClearFlags.SolidColor;
            stage.view.backgroundColor = Color.clear;
            stage.view.cullingMask = 1 << Layer;
            stage.view.allowHDR = false;
            stage.view.fieldOfView = angle;
            stage.view.nearClipPlane = 0.3f;
            stage.view.farClipPlane = 100;
            var image = rect.gameObject.AddComponent<RawImage>();
            image.material = Laid;
            image.raycastTarget = true;
            stage.shows.Add(image);
            stage.Fit();
            return Current = stage;
        }

        /// <summary>It is drawn straight on the page, as in the web client's garage; else on a picture of its own. See GamePack.Upon.</summary>
        internal bool upon;
        /// <summary>It lies between the screen's pixels, or moves, and is blended with them: the web client's shop, and the pages with the shop's
        /// camera, have it on a canvas of its own. The others draw on whole pixels.</summary>
        internal void Loosen()
        {
            loose = true;
            var rect = (RectTransform)transform;
            (rect.anchoredPosition, rect.sizeDelta) = (new Vector2(place.x, -place.y), place.size);
            Fit();
        }
        bool loose;

        /// <summary>The whole pixels of the screen that such a picture takes, as a place on the page.</summary>
        internal static Rect Whole(RectTransform page, Rect place, out Vector2Int pixels)
        {
            float scale = page.lossyScale.x;
            var zero = page.TransformPoint(new Vector3(page.rect.xMin, page.rect.yMax));
            pixels = new Vector2Int((int)(place.width * scale + 1e-3f), (int)(place.height * scale + 1e-3f));
            return new Rect(((int)(place.x * scale + 1e-3f) + Mathf.Round(zero.x) - zero.x) / scale, ((int)(place.y * scale + 1e-3f) + zero.y - Mathf.Round(zero.y)) / scale, pixels.x / scale, pixels.y / scale);
        }

        /// <summary>As many pixels as the screen has there, none of them smoothed: so the web client draws every kart on its pages.</summary>
        internal static RenderTexture Unsmoothed(Vector2Int pixels) => new(Mathf.Max(1, pixels.x), Mathf.Max(1, pixels.y), 24, RenderTextureFormat.ARGB32) { antiAliasing = 1, filterMode = FilterMode.Point };

        /// <summary>Lays the picture on whole pixels of the screen; true when it had to be made anew for that.</summary>
        internal static bool Fit(RectTransform rect, Rect place, Camera view, ref RenderTexture picture)
        {
            var whole = Whole((RectTransform)rect.parent, place, out var pixels);
            var corner = new Vector2(whole.x, -whole.y);
            if (rect.anchoredPosition != corner) rect.anchoredPosition = corner;
            if (rect.sizeDelta != whole.size) rect.sizeDelta = whole.size;
            return Make(pixels, view, ref picture);
        }

        static bool Make(Vector2Int pixels, Camera view, ref RenderTexture picture)
        {
            if (picture && picture.width == pixels.x && picture.height == pixels.y) return false;
            view.targetTexture = null;
            if (picture) { picture.Release(); Destroy(picture); }
            view.targetTexture = picture = Unsmoothed(pixels);
            return true;
        }

        void Fit()
        {
            if (loose ? Make(Vector2Int.RoundToInt(place.size * transform.parent.lossyScale.x), view, ref picture) : Fit((RectTransform)transform, place, view, ref picture))
                foreach (var image in shows) if (image) image.texture = picture;
            picture.filterMode = loose || shows.Count > 1 ? FilterMode.Bilinear : FilterMode.Point;
        }

        void LateUpdate() => Fit();

        /// <summary>The same for another's kart (Seat), beside the player's; nothing is seen until that is there.</summary>
        internal static KartStage Beside(Transform parent, float x, float y, float width, float height, float yaw, float pitch, float metres, float lift, float angle, float aside)
        {
            var mine = Current;
            var stage = Show(parent, x, y, width, height, yaw, pitch, metres, lift, true, angle, aside);
            Current = mine;
            stage.GetComponent<RawImage>().raycastTarget = stage.GetComponent<RawImage>().enabled = stage.view.enabled = false;
            return stage;
        }

        internal static KartState Idle => new() { forward = Vector3.forward, up = Vector3.up, right = Vector3.right, visualScale = Vector3.one, eventScaleSecondary = Vector3.one, wheelCompression = Vector4.one * 0.5f, grounded = 1 };
        KartView guest;
        /// <summary>It stands where the player's kart is not seen, and goes with this place.</summary>
        internal void Seat(KartView kart)
        {
            foreach (var part in kart.GetComponentsInChildren<Transform>(true)) part.gameObject.layer = Layer;
            guest = kart;
            kart.Parade();
        }

        /// <summary>Degrees for a pixel of the page.</summary>
        internal float turn = 0.5f;
        /// <summary>Where the kart turns back to when it is let go, as in the web client's garage.</summary>
        internal float? rest;
        /// <summary>The kart opens only when it is asked to, as in the web client's garage; it has no shadow.</summary>
        internal bool still, floats;
        bool turning, open;
        public void OnDrag(PointerEventData data) { turning = false; yaw += data.delta.x * turn / (rest != null ? transform.lossyScale.x : 1); }
        public void OnEndDrag(PointerEventData _) => turning = rest != null;
        internal void Rest(float angle) => (rest, turning) = (angle, true);
        /// <summary>Opens a `still` kart once, with its flames, or calls that off.</summary>
        internal void Open(bool on)
        {
            open = on;
            if (shown) shown.Perform(on);
        }

        /// <summary>The same picture in another place.</summary>
        internal void Again(Transform parent, float x, float y, float width, float height)
        {
            var image = WebUi.Box("Kart", parent, x, y, width, height).gameObject.AddComponent<RawImage>();
            (image.texture, image.material, image.raycastTarget) = (picture, Laid, false);
            shows.Add(image);
        }

        void Update()
        {
            if (guest)
            {
                guest.Show(Idle, 0, Time.deltaTime);
                Aim(guest, new Vector3(0, -100, 0));
                GetComponent<RawImage>().enabled = view.enabled = true;
            }
            if (turning) turning = !Back(ref yaw, rest.Value);
        }

        /// <summary>A step on the way back to where the kart rests; true when it is there.</summary>
        internal static bool Back(ref float yaw, float rest)
        {
            float left = Mathf.DeltaAngle(yaw, rest) * Mathf.Deg2Rad, by = (left * 9 + (left > 0 ? 0.5f : -0.5f)) * Time.unscaledDeltaTime;
            bool there = Mathf.Abs(left) < 0.01f || Mathf.Abs(by) >= Mathf.Abs(left);
            yaw = there ? rest : yaw + by * Mathf.Rad2Deg;
            return there;
        }

        KartView shown;
        static KartView taken;
        static int takenAt;
        static bool stood;
        /// <summary>The kart opens and closes anew here, also if it just did on the page before.</summary>
        internal void Anew() => taken = null;

        /// <summary>Stands the kart before the camera. There it opens and closes by itself, once after it has come.</summary>
        public void Take(KartView kart)
        {
            if (still && kart != shown)
            {
                // From one page of the garage to another it begins its rest anew.
                if (!shown && kart == taken && stood && Time.frameCount - takenAt < 10) kart.ResetPose(); else kart.Settle();
                if (open) kart.Perform(true);
            }
            else if (still) { }
            else if (kart != taken || Time.frameCount - takenAt > 10 || !kart.Parading) kart.Parade();
            (shown, taken, takenAt, stood) = (kart, kart, Time.frameCount, still);
            Aim(kart, Vector3.zero);
        }

        void Aim(KartView kart, Vector3 ground)
        {
            kart.ShowRider(rider);
            kart.Upon = upon;
            kart.Leave(false);
            if (kart.transform.Find("Shadow") is { } shadow) shadow.gameObject.SetActive(false);  // there is no road
            kart.transform.SetPositionAndRotation(ground, Quaternion.identity);
            var turn = Quaternion.Euler(pitch, 180 + yaw, 0);
            view.transform.rotation = turn;
            view.transform.position = ground + new Vector3(aside, lift, 0) - turn * Vector3.forward * (metres / 2 / Mathf.Tan(angle * Mathf.Deg2Rad / 2));
        }

        void OnDestroy()
        {
            if (Current == this) Current = null;
            if (guest) Destroy(guest.gameObject);
            if (view) { view.targetTexture = null; Destroy(view.gameObject); }
            if (picture) { picture.Release(); Destroy(picture); }
        }
    }
}
