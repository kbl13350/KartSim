// A picture of an item, much smaller on the page than in its file, as sharp as the browser draws it: Unity takes a level of it that is too coarse.
Shader "KartClient/UiIcon"
{
    Properties
    {
        [PerRendererData] _MainTex ("picture", 2D) = "white" {}
        _From ("5, or 1: its colours are as strong as they cover", Float) = 5
    }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Blend [_From] OneMinusSrcAlpha
            Cull Off ZWrite Off ZTest Always
            CGPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ UNITY_UI_CLIP_RECT
            #include "UnityCG.cginc"
            #include "UnityUI.cginc"
            sampler2D _MainTex;
            float4 _ClipRect;
            float _From;
            struct Point { float4 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; float2 place : TEXCOORD1; };
            Varying Vertex(Point p) { Varying o; o.position = UnityObjectToClipPos(p.position); o.color = p.color; o.uv = p.uv; o.place = p.position.xy; return o; }
            float4 Fragment(Varying i) : SV_Target
            {
                float4 color = tex2Dbias(_MainTex, float4(i.uv, 0, -0.8));
                float shown = i.color.a;
                #ifdef UNITY_UI_CLIP_RECT
                shown *= UnityGet2DClipping(i.place, _ClipRect);
                #endif
                return float4(color.rgb * i.color.rgb * (_From < 2 ? shown : 1), color.a * shown);
            }
            ENDCG
        }
    }
}
