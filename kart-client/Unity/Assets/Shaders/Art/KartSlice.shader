// A part of a picture as the web client's canvas draws it out (ui/atlas-slice.ts): never a pixel of its neighbours, and none of the black of clear ones. uv: place in the picture in pixels from its upper left corner;
// its first and last column and row, two in one number each; below zero for whole pixels. With _Whole it draws a RawImage, all of its picture.
Shader "KartClient/Slice"
{
    Properties { [PerRendererData] _MainTex ("picture", 2D) = "white" {} _Whole ("whole", Float) = 0 }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Blend One OneMinusSrcAlpha
            Cull Off ZWrite Off ZTest [unity_GUIZTestMode]
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ UNITY_UI_CLIP_RECT
            #include "UnityCG.cginc"
            #include "UnityUI.cginc"
            sampler2D _MainTex;
            float4 _MainTex_TexelSize, _ClipRect;
            float _Whole;
            struct Point { float4 position : POSITION; float4 color : COLOR; float4 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; nointerpolation float4 ends : TEXCOORD1; nointerpolation float whole : TEXCOORD2; float2 at : TEXCOORD3; };
            Varying Vertex(Point p)
            {
                Varying o;
                o.position = UnityObjectToClipPos(p.position);
                o.color = p.color; o.uv = p.uv.xy; o.at = p.position.xy;
                o.whole = p.uv.z < 0;
                float2 ends = float2(o.whole > 0.5 ? -p.uv.z - 1 : p.uv.z, p.uv.w), first = floor((ends + 0.5) / 4096);
                o.ends = float4(first, floor(ends - first * 4096 + 0.5));
                if (_Whole > 0.5) { o.uv = float2(p.uv.x, 1 - p.uv.y) * _MainTex_TexelSize.zw; o.whole = 0; o.ends = float4(0, 0, _MainTex_TexelSize.zw - 1); }
                return o;
            }
            float4 Pixel(float2 at, float4 ends)
            {
                at = clamp(at, ends.xy, ends.zw) + 0.5;
                float4 color = tex2Dlod(_MainTex, float4(at.x * _MainTex_TexelSize.x, 1 - at.y * _MainTex_TexelSize.y, 0, 0));
                return float4(color.rgb * color.a, color.a);
            }
            float4 Fragment(Varying i) : SV_Target
            {
                float2 at = i.uv - (i.whole > 0.5 ? 0 : 0.5), first = floor(at + 0.001), part = i.whole > 0.5 ? 0 : saturate(at - first);
                float4 color = lerp(lerp(Pixel(first, i.ends), Pixel(first + float2(1, 0), i.ends), part.x), lerp(Pixel(first + float2(0, 1), i.ends), Pixel(first + 1, i.ends), part.x), part.y);
                color *= float4(i.color.rgb * i.color.a, i.color.a);
            #ifdef UNITY_UI_CLIP_RECT
                color *= UnityGet2DClipping(i.at, _ClipRect);
            #endif
                return color;
            }
            ENDCG
        }
    }
}
