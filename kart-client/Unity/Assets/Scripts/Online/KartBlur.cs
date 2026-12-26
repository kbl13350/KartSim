using UnityEngine;
using UnityEngine.Experimental.Rendering;
using UnityEngine.Rendering;
using UnityEngine.Rendering.RenderGraphModule;
using UnityEngine.Rendering.Universal;

namespace KartClient
{
    /// <summary>The blur at the edge of the picture while the own kart boosts, for those karts that have one (vehicle/motion-blur-effect.ts).</summary>
    sealed class KartBlur
    {
        const int Size = 256, FadeMs = 500;
        static readonly int mask = Shader.PropertyToID("_Mask"), color = Shader.PropertyToID("_Color"), share = Shader.PropertyToID("_Share"), opacity = Shader.PropertyToID("_Opacity");

        sealed class Layer { public Material material; public RenderTexture texture; public RTHandle kept; public float alpha; public long taken = -1; public bool take; }

        readonly Layer[] layers;
        readonly int lastsMs;
        readonly Pass pass;
        Camera camera;
        bool on, drawn;
        long changed;
        int before;

        /// <summary>`argb`: of the second layer, which there is only when it is not white; `lastsMs`: the kart's normal booster.</summary>
        public KartBlur(int[] argb, int lastsMs)
        {
            this.lastsMs = lastsMs;
            bool second = System.Array.Exists(argb, value => value != 255);
            layers = new Layer[second ? 2 : 1];
            for (int i = 0; i < layers.Length; i++)
            {
                var material = new Material(GamePack.LoadShader("KartBlur"));
                material.SetTexture(mask, KartDriving.Picture(i == 0 ? "blur1" : "blur2"));
                material.SetVector(color, i == 0 ? Vector4.one : new Vector4(argb[1], argb[2], argb[3], 255) / 255);
                layers[i] = new Layer { material = material, alpha = i == 0 ? 255 : argb[0] };
            }
            pass = new Pass(layers) { renderPassEvent = RenderPassEvent.AfterRenderingTransparents, requiresIntermediateTexture = true };
            RenderPipelineManager.beginCameraRendering += Begin;
        }

        public void Reset()
        {
            (on, drawn, changed, before) = (false, false, 0, 0);
            foreach (var layer in layers) layer.taken = -1;
        }

        /// <summary>After every state of the kart, also while the player does not want it (`wanted`).</summary>
        public void Show(int physicsState, float speedKmh, long now, bool wanted)
        {
            bool next = wanted && before != 0 && (on ? speedKmh >= 150 : physicsState is 3 or 4 or 5 or 6 or 7 or 9 && speedKmh > 150);
            before = physicsState;
            if (next == on) return;
            // Turned round on the way, it goes back from where it is.
            (on, drawn, changed) = (next, true, now - System.Math.Max(0, FadeMs - (now - changed)));
        }

        public void Draw(Camera view, long now)
        {
            camera = null;
            if (!drawn) return;
            float part = Mathf.Min(1, (now - changed) / (float)FadeMs);
            if (!on) part = 1 - part;
            if (!on && part == 0) { drawn = false; return; }
            camera = view;
            foreach (var layer in layers)
            {
                if (!layer.texture)
                {
                    layer.texture = new RenderTexture(Size, Size, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.Linear) { name = "Kart blur", filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp };
                    layer.kept = RTHandles.Alloc(layer.texture);
                    layer.taken = -1;
                }
                long since = now - layer.taken;
                int interval = lastsMs / 100;
                float fresh = layer.taken < 0 || since >= lastsMs ? 1 : since < interval ? 0 : (int)((1 - Mathf.Pow(0.9f, since / interval)) * 255) / 255f;
                if (layer.take = fresh > 0) layer.taken = now;
                layer.material.SetFloat(share, fresh);
                layer.material.SetFloat(opacity, (int)(layer.alpha * part) / 255f);
            }
        }

        void Begin(ScriptableRenderContext context, Camera rendered)
        {
            if (camera && rendered == camera) camera.GetUniversalAdditionalCameraData().scriptableRenderer.EnqueuePass(pass);
        }

        public void Dispose()
        {
            RenderPipelineManager.beginCameraRendering -= Begin;
            foreach (var layer in layers)
            {
                layer.kept?.Release();
                if (layer.texture) layer.texture.Release();
                Object.Destroy(layer.texture);
                Object.Destroy(layer.material);
            }
        }

        sealed class Pass : ScriptableRenderPass
        {
            sealed class Data { public TextureHandle source; public Material material; public int pass; }
            readonly Layer[] layers;
            public Pass(Layer[] layers) => this.layers = layers;

            public override void RecordRenderGraph(RenderGraph graph, ContextContainer frame)
            {
                var screen = frame.Get<UniversalResourceData>().activeColorTexture;
                foreach (var layer in layers)
                {
                    var kept = graph.ImportTexture(layer.kept);
                    if (layer.take)
                    {
                        var small = graph.CreateTexture(new TextureDesc(Size, Size) { name = "Kart blur small", format = GraphicsFormat.R8G8B8A8_UNorm, filterMode = FilterMode.Bilinear, wrapMode = TextureWrapMode.Clamp });
                        Add(graph, screen, small, layer.material, 0, AccessFlags.WriteAll);
                        Add(graph, small, kept, layer.material, 1, AccessFlags.ReadWrite);
                    }
                    Add(graph, kept, screen, layer.material, 2, AccessFlags.ReadWrite);
                }
            }

            static void Add(RenderGraph graph, TextureHandle source, TextureHandle target, Material material, int pass, AccessFlags access)
            {
                using var builder = graph.AddRasterRenderPass<Data>("Kart blur", out var data);
                (data.source, data.material, data.pass) = (source, material, pass);
                builder.UseTexture(source);
                builder.SetRenderAttachment(target, 0, access);
                builder.SetRenderFunc(static (Data data, RasterGraphContext context) => Blitter.BlitTexture(context.cmd, data.source, new Vector4(1, 1, 0, 0), data.material, data.pass));
            }
        }
    }
}
