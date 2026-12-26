// The blur at the picture's edge while a kart boosts (KartBlur.cs): the picture made small, laid over what was kept of the
// pictures before, and that over the picture where the mask lets it.
Shader "Kart/Blur"
{
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        ZTest Always ZWrite Off Cull Off
        HLSLINCLUDE
        #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
        #include "Packages/com.unity.render-pipelines.core/Runtime/Utilities/Blit.hlsl"
        TEXTURE2D(_Mask); SAMPLER(sampler_Mask);
        float4 _Color;
        float _Share, _Opacity;
        ENDHLSL

        Pass { Name "Small" HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment FragBilinear
            ENDHLSL }

        Pass { Name "Keep" Blend SrcAlpha OneMinusSrcAlpha HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Fragment
            float4 Fragment(Varyings i) : SV_Target
            {
                float2 uv = i.texcoord + float2(-0.5, 0.5) / 256;
                return float4(SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_LinearClamp, uv, 0).rgb * _Color.rgb, _Share);
            }
            ENDHLSL }

        Pass { Name "Over" Blend SrcAlpha OneMinusSrcAlpha HLSLPROGRAM
            #pragma vertex Vert
            #pragma fragment Fragment
            float4 Fragment(Varyings i) : SV_Target
            {
                float2 uv = i.texcoord + float2(-0.5, 0.5) / _ScreenParams.xy;
                return float4(SAMPLE_TEXTURE2D_X_LOD(_BlitTexture, sampler_LinearClamp, uv, 0).rgb, SAMPLE_TEXTURE2D(_Mask, sampler_Mask, uv).a * _Opacity);
            }
            ENDHLSL }
    }
}
