// What karts leave behind while they are driven: trails, sparks, tyre marks, sprays (KartStreaks.cs). Its corners are written anew.
Shader "Kart/Streak"
{
    Properties
    {
        _BaseMap ("Texture", 2D) = "white" {}
        _DstBlend ("destination", Float) = 10
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" "Queue" = "Transparent" "DisableBatching" = "True" }
        Pass
        {
            Tags { "LightMode" = "UniversalForward" }
            Blend SrcAlpha [_DstBlend], Zero One
            ZWrite Off
            Cull Off
            HLSLPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            CBUFFER_START(UnityPerMaterial)
                float _DstBlend;
            CBUFFER_END
            TEXTURE2D(_BaseMap); SAMPLER(sampler_BaseMap);
            struct Input { float3 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };

            Varying Vertex(Input v)
            {
                Varying o;
                o.position = TransformObjectToHClip(v.position);
                o.color = v.color;
                o.uv = float2(v.uv.x, 1 - v.uv.y);
                return o;
            }

            float4 Fragment(Varying i) : SV_Target
            {
                return SAMPLE_TEXTURE2D(_BaseMap, sampler_BaseMap, i.uv) * i.color;
            }
            ENDHLSL
        }
    }
}
