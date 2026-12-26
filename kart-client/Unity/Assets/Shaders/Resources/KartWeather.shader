// Rain, snow and the sun's flare: squares in front of everything the track draws (Weather.cs).
Shader "KartClient/Weather"
{
    Properties
    {
        _MainTex ("picture", 2D) = "white" {}
        _Cut ("alpha that is nothing, alpha that is all", Vector) = (0, 1, 0, 0)
        _SrcBlend ("source", Float) = 5
        _DstBlend ("destination", Float) = 10
        _ZTest ("depth test", Float) = 4
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" "Queue" = "Overlay" "RenderType" = "Transparent" }
        Pass
        {
            Blend [_SrcBlend] [_DstBlend]
            Cull Off ZWrite Off ZTest [_ZTest]
            HLSLPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            TEXTURE2D(_MainTex); SAMPLER(sampler_MainTex);
            CBUFFER_START(UnityPerMaterial)
                float4 _MainTex_ST, _Cut;
                float _SrcBlend, _DstBlend, _ZTest;
            CBUFFER_END
            struct Point { float4 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            Varying Vertex(Point p) { Varying o; o.position = TransformObjectToHClip(p.position.xyz); o.color = p.color; o.uv = p.uv; return o; }
            float4 Fragment(Varying i) : SV_Target
            {
                float4 texel = SAMPLE_TEXTURE2D(_MainTex, sampler_MainTex, float2(i.uv.x, 1 - i.uv.y));
                return float4(texel.rgb, _Cut.y > _Cut.x ? smoothstep(_Cut.x, _Cut.y, texel.a) : texel.a) * i.color;
            }
            ENDHLSL
        }
    }
}
