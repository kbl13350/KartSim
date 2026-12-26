using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>The scenery of one track with what moves in it, its sky and its fog.</summary>
    public sealed class TrackView : MonoBehaviour
    {
        /// <summary>At GO the scene's clock stands here, in the picture and in the physics alike: the web client starts it 7 s before (timeattack/lifecycle.ts).</summary>
        public const double SceneAtGo = 7000;

        GamePack pack;
        Transform sky;
        Motion motion;
        Blinds blinds;
        readonly DrawOrder order = new();
        Weather weather;

        public float CameraFar { get; private set; }
        /// <summary>The middle of the road along one lap, seen from above.</summary>
        public Vector2[] Route { get; private set; }
        public RouteEffects Effects { get; private set; }
        internal GamePack Pack => pack;
        /// <summary>The scene's clock at the last Show.</summary>
        public double SceneMs { get; private set; }

        /// <summary>`race`: its fog lies over what cameras of races see. The web client's rooms have none, though their files name one.</summary>
        public static TrackView Create(GamePack pack, bool race = true)
        {
            var view = new GameObject($"Track {pack.Document.title}").AddComponent<TrackView>();
            view.Build(pack);
            if (race) view.SetFog();
            return view;
        }

        void Build(GamePack source)
        {
            pack = source;
            var document = pack.Document;
            sky = new GameObject("Sky").transform;
            sky.SetParent(transform, false);
            motion = new Motion(pack);
            blinds = new Blinds(document.blinds);
            // Behind the scenery stand the models of what it does to karts (TrackShow).
            int scenery = document.models is { Length: > 0 } models ? models[0].objects : document.objects.Length;
            foreach (var item in document.objects.AsSpan(0, scenery))
            {
                var mesh = item.outline ? pack.Outline(item.mesh) : pack.Mesh(item.mesh);
                if (!mesh) continue;
                var part = new GameObject(mesh.name, typeof(MeshFilter), typeof(MeshRenderer));
                part.transform.SetParent(item.sky ? sky : transform, false);
                part.GetComponent<MeshFilter>().sharedMesh = mesh;
                var renderer = part.GetComponent<MeshRenderer>();
                renderer.sharedMaterials = item.outline ? new[] { pack.OutlineMaterial } : pack.Materials(item);
                renderer.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
                if (item.node >= 0 || item.shape is { frames: > 1 }) motion.Add(pack, item, mesh, renderer);
                if (!item.sky) blinds.Add(item, renderer);
                order.Add(item, renderer);
            }
            CameraFar = document.cameraFar;
            Effects = new RouteEffects(document.surfaces);
            var route = pack.Vectors(document.route);
            Route = Array.ConvertAll(route, point => new Vector2(point.x, point.z));
        }

        void SetFog()
        {
            var fog = pack.Document.fog;
            Shader.SetGlobalVector("_KartFog", new Vector4(fog.mode, fog.start, fog.end, fog.density));
            Shader.SetGlobalVector("_KartFogColor", new Color(fog.color[0], fog.color[1], fog.color[2]));
        }

        /// <summary>The track at this time of the scene's clock, seen by this camera.</summary>
        public void Show(double sceneMs, Transform view)
        {
            SceneMs = sceneMs;
            sky.position = view.position;
            motion.Show(sceneMs, view);
            blinds.Show(view.position);
            order.Show(view);
        }

        /// <summary>Draws a kart's see-through parts between those of the track, as the web client does; after <see cref="Show"/>.</summary>
        public void Arrange(Component thing, Transform view)
        {
            order.Arrange(thing, view);
            if (thing is not KartView kart) return;
            kart.Around.ShadowOrder = order.At(2000);
            kart.Arrange(view);
        }

        /// <summary>The sortingOrder of something seen through at this depth; after <see cref="Show"/>.</summary>
        public int OrderAt(float depth) => order.At(depth);
        /// <summary>Puts a camera where the track watches its warps from (vehicle/ready-camera.ts applyReadyCameraMatrix).</summary>
        internal void PlaceWarpCamera(Camera camera, double sceneMs)
        {
            var watching = pack.Document.warpCamera;
            var place = motion.PlaceOf(watching.node, sceneMs);
            camera.transform.SetPositionAndRotation(place.GetColumn(3), Quaternion.LookRotation(-place.GetColumn(1), place.GetColumn(2)));
            camera.fieldOfView = Mathf.Atan(Mathf.Tan(watching.fov * Mathf.Deg2Rad / 2) / camera.aspect) * 2 * Mathf.Rad2Deg;
            (camera.nearClipPlane, camera.farClipPlane) = (watching.near, watching.far);
        }

        /// <summary>Rain, snow and flare for a camera whose kart is in this section of the course; after <see cref="Show"/>. `ms` is a clock that runs also before a race's start is known.</summary>
        public void ShowWeather(double ms, int section, Camera camera) => (weather ??= new Weather(pack, transform)).Show(ms, section, camera);
        /// <summary>A race starts, perhaps again.</summary>
        internal void BeginWeather() => weather?.Begin();

        /// <summary>From now on it rains and snows as somebody else says (卡丁城), not as the course does.</summary>
        internal void Falling(bool rain, bool snow) => (weather ??= new Weather(pack, transform)).Order(rain, snow);
        internal void Whiten(Texture flakes) => (weather ??= new Weather(pack, transform)).Whiten(transform, flakes);

        /// <summary>Another picture on the dome of the sky; null: its own again.</summary>
        internal void SetSky(Texture picture)
        {
            foreach (var renderer in sky.GetComponentsInChildren<MeshRenderer>(true))
            {
                skyPicture ??= renderer.sharedMaterial.GetTexture("_BaseMap");
                foreach (var material in renderer.sharedMaterials) material.SetTexture("_BaseMap", picture ? picture : skyPicture);
            }
        }
        Texture skyPicture;

        void OnDestroy() { weather?.Dispose(); pack?.Dispose(); }
    }
}
