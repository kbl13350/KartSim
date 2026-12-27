// Words of the desktop interface. The browser draws the same font with fuller edges than Unity does.
Shader "KartClient/UiWord"
{
    Properties { [PerRendererData] _MainTex ("font", 2D) = "white" {} _Full ("how much fuller", Float) = 1.35 }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Blend SrcAlpha OneMinusSrcAlpha
            Cull Off ZWrite Off ZTest Always
            CGPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ UNITY_UI_CLIP_RECT
            #include "UnityCG.cginc"
            #include "UnityUI.cginc"
            sampler2D _MainTex;
            float _Full;
            float4 _ClipRect;
            struct Point { float4 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; float2 place : TEXCOORD1; };
            Varying Vertex(Point p) { Varying o; o.position = UnityObjectToClipPos(p.position); o.color = p.color; o.uv = p.uv; o.place = p.position.xy; return o; }
            float4 Fragment(Varying i) : SV_Target
            {
                float4 color = i.color;
                color.a *= saturate(tex2D(_MainTex, i.uv).a * _Full);
                #ifdef UNITY_UI_CLIP_RECT
                color.a *= UnityGet2DClipping(i.place, _ClipRect);
                #endif
                return color;
            }
            ENDCG
        }
    }
}
