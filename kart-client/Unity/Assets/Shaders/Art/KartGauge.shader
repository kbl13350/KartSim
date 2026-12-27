// The tachometers' pictures: colours already times their alpha, so light without cover shines through. A film runs from one
// picture into the next (_Next, _Part). The dark masks of the round gauges cover only what the gauge has drawn (bit 128 of the stencil).
Shader "KartClient/Gauge"
{
    Properties
    {
        [PerRendererData] _MainTex ("picture", 2D) = "white" {}
        _Next ("from this picture to the next", Vector) = (0, 0, 0, 0)
        _Part ("how much of the next", Float) = 0
        _Least ("alpha that is left out", Float) = 0
        _Where ("stencil test", Float) = 8
        _Leave ("stencil write", Float) = 0
    }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Stencil { Ref 128 ReadMask 128 WriteMask 128 Comp [_Where] Pass [_Leave] }
            Blend One OneMinusSrcAlpha
            Cull Off ZWrite Off ZTest Always
            CGPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #include "UnityCG.cginc"
            sampler2D _MainTex;
            float2 _Next;
            float _Part, _Least;
            struct Point { float4 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            Varying Vertex(Point p) { Varying o; o.position = UnityObjectToClipPos(p.position); o.color = p.color; o.uv = p.uv; return o; }
            float4 Fragment(Varying i) : SV_Target
            {
                float4 seen = lerp(tex2D(_MainTex, i.uv), tex2D(_MainTex, i.uv + _Next), _Part) * i.color.a;
                clip(seen.a - _Least);
                return seen;
            }
            ENDCG
        }
    }
}
