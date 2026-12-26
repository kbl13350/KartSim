// Pieces the game draws as models in front of the race: covers of item races, which hide each other by their depth even where they
// are clear, and the marks on the small map, which are cut out hard. A piece's depth is its colour's red part, 1 the nearest.
Shader "KartClient/Cover"
{
    Properties
    {
        [PerRendererData] _MainTex ("picture", 2D) = "white" {}
        _To ("blend with", Float) = 10
        _Test ("depth test", Float) = 8
        _Deep ("writes depth", Float) = 0
        _Seen ("colours written", Float) = 15
        _Cut ("cut out below", Float) = 0
    }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Blend SrcAlpha [_To]
            ColorMask [_Seen]
            Cull Off ZWrite [_Deep] ZTest [_Test]
            CGPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ UNITY_UI_CLIP_RECT
            #include "UnityCG.cginc"
            #include "UnityUI.cginc"
            sampler2D _MainTex;
            float4 _ClipRect;
            float _Cut;
            struct Point { float4 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; float2 at : TEXCOORD1; };
            Varying Vertex(Point p)
            {
                Varying o;
                o.position = UnityObjectToClipPos(p.position);
                o.color = p.color;
                if (_Cut == 0)
                {
                #if UNITY_REVERSED_Z
                    o.position.z = (0.05 + 0.9 * p.color.r) * o.position.w;
                #else
                    o.position.z = (0.9 - 1.8 * p.color.r) * o.position.w;
                #endif
                    o.color.rgb = 1;
                }
                o.uv = p.uv; o.at = p.position.xy;
                return o;
            }
            float4 Fragment(Varying i) : SV_Target
            {
                float4 color = tex2D(_MainTex, i.uv) * i.color;
            #ifdef UNITY_UI_CLIP_RECT
                clip(UnityGet2DClipping(i.at, _ClipRect) - 0.5);
            #endif
                if (_Cut > 0) { clip(color.a - _Cut); color.a = 1; }
                return color;
            }
            ENDCG
        }
    }
}
