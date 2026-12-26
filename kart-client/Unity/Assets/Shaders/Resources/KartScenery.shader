// Track scenery and sky: the original's single texture stage with baked vertex colours.
Shader "Kart/Scenery"
{
    Properties
    {
        _BaseMap ("Texture", 2D) = "white" {}
        _MaterialColor ("Material colour", Vector) = (1,1,1,1)
        _Stage ("texture on, lit, operation, texture alpha", Vector) = (1,0,1,1)
        _Extra ("current alpha, light factor, animated uv, sky (-1: without the light of 卡丁城)", Vector) = (1,1,0,0)
        _AlphaTest ("on, compare, reference", Vector) = (0,8,0,0)
        _UvOffsetScale ("uv offset and scale", Vector) = (0,0,1,1)
        _UvRotation ("uv rotation", Float) = 0
        _SrcBlend ("source", Float) = 1
        _DstBlend ("destination", Float) = 0
        _SrcCover ("source of the alpha", Float) = 1
        _DstCover ("destination of the alpha", Float) = 0
        _ZWrite ("depth write", Float) = 1
        _ZTest ("depth test", Float) = 4
        _Cull ("cull", Float) = 2
        _Lift ("depth offset by its slope", Float) = 0
        _LiftBy ("and in steps of the depth", Float) = 0
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        Pass
        {
            Tags { "LightMode" = "UniversalForward" }
            Blend [_SrcBlend] [_DstBlend], [_SrcCover] [_DstCover]
            ZWrite [_ZWrite]
            ZTest [_ZTest]
            Cull [_Cull]
            Offset [_Lift], [_LiftBy]
            HLSLPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile _ KART_CITY
            #include "KartCommon.hlsl"
            CBUFFER_START(UnityPerMaterial)
                float4 _BaseMap_ST, _MaterialColor, _Stage, _Extra, _AlphaTest, _UvOffsetScale;
                float _UvRotation, _SrcBlend, _DstBlend, _SrcCover, _DstCover, _ZWrite, _ZTest, _Cull, _Lift, _LiftBy;
            CBUFFER_END
            float _KartFlash;  // lightning: how many times brighter still
            // 卡丁城 by its clock (CitySky.cs): light and its strength, where the sun is and how strong, the sky's colours, the daylight last.
            float4 _CityLight, _CitySun, _CitySky, _CityHorizon;
            TEXTURE2D(_BaseMap); SAMPLER(sampler_BaseMap);

            struct Input { float3 position : POSITION; float2 uv : TEXCOORD0; float4 color : COLOR; };
            struct Varying { float4 position : SV_POSITION; float2 uv : TEXCOORD0; float4 color : COLOR; float3 fog : TEXCOORD1; float3 world : TEXCOORD2; };

            Varying Vertex(Input v)
            {
                Varying o;
                float3 world = TransformObjectToWorld(v.position);
                o.position = ClipOf(v.position);
                o.uv = _Extra.z > 0.5 ? AnimatedUv(v.uv, _UvOffsetScale, _UvRotation) : v.uv;
                o.color = v.color;
                o.fog = FogPlace(world);
                o.world = world - _WorldSpaceCameraPos;
                return o;
            }

            float3 CityLit(float3 color, float3 world)
            {
                // The side of the face that is seen.
                float3 normal = cross(ddx(world), ddy(world));
                float facing = max(dot(normal / max(length(normal), 0.00001), _CitySun.xyz) * (dot(normal, world) > 0 ? -1 : 1), 0);
                float3 lit = color * _CityLight.w * _CityLight.rgb * (1 + _CitySun.w * (facing * 1.7 - 0.9));
                return saturate((lit - 0.5) * 1.06 + 0.5);
            }

            float3 CitySky(float3 color, float3 world)
            {
                float3 look = normalize(world);
                float sun = max(dot(look, _CitySun.xyz), 0);
                float3 sky = lerp(_CityHorizon.rgb, _CitySky.rgb, smoothstep(-0.06, 0.65, look.y)) + float3(1, 0.79, 0.42) * (pow(sun, 24) * 0.12 + pow(sun, 512) * 0.32) * _CitySun.w;
                return saturate(lerp(color * _CitySky.w, sky, _CityHorizon.w));
            }

            float4 Fragment(Varying i) : SV_Target
            {
                float4 source;
                // Picture rows are stored top first, as in the original; Unity counts them from the bottom.
                float4 texel = SAMPLE_TEXTURE2D(_BaseMap, sampler_BaseMap, float2(i.uv.x, 1 - i.uv.y));
                if (_Stage.x < 0.5) source = _Stage.y > 0.5 ? 1 : i.color;
                else if (_Stage.z > 3.5) source = _Extra.x == 1 ? texel * i.color : i.color;
                else source = float4(texel.rgb, texel.a * _Stage.w);
                source *= _MaterialColor;
                if (_AlphaTest.x > 0.5 && !AlphaPass(source.a, _AlphaTest.y, _AlphaTest.z)) discard;
                #ifdef KART_CITY
                    if (_Extra.w > 0.5) return float4(CitySky(source.rgb, i.world), source.a);
                    float3 color = _Extra.w < -0.5 ? saturate(source.rgb * _Extra.y) : CityLit(source.rgb, i.world);
                #else
                    float3 color = saturate(source.rgb * _Extra.y * (1 + _KartFlash));
                #endif
                return float4(_Extra.w > 0.5 ? color : ApplyFog(color, i.fog), source.a);
            }
            ENDHLSL
        }
    }
}
