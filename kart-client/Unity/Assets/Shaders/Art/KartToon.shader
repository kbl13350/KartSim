// Karts and riders: the texture times a light ramp picked by how far a surface faces up. The dark outline is KartOutline.shader's.
Shader "Kart/Toon"
{
    Properties
    {
        _BaseMap ("Texture", 2D) = "white" {}
        _RampMap ("Light ramp", 2D) = "white" {}
        _AlphaTest ("on, compare, reference", Vector) = (0,8,0,0)
        _NormalUv ("ramp offset", Vector) = (1,0,0,0)
        _Extra ("-, -, animated uv", Vector) = (1,1,0,0)
        _UvOffsetScale ("uv offset and scale", Vector) = (0,0,1,1)
        _UvRotation ("uv rotation", Float) = 0
        _Opacity ("a kart half seen through", Float) = 1
        _SrcBlend ("source", Float) = 1
        _DstBlend ("destination", Float) = 0
        _SrcCover ("source of the alpha", Float) = 1
        _DstCover ("destination of the alpha", Float) = 0
        _ZWrite ("depth write", Float) = 1
        _ZTest ("depth test", Float) = 4
        _Cull ("cull", Float) = 2
        _Light ("up in the part's own frame, on", Vector) = (0,0,0,0)
        _CoatOrigin ("where a coated part is seen from", Vector) = (0,0,0,0)
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" }
        HLSLINCLUDE
        #include "KartCommon.hlsl"
        CBUFFER_START(UnityPerMaterial)
            float4 _BaseMap_ST, _RampMap_ST, _AlphaTest, _NormalUv, _Extra, _UvOffsetScale, _Light, _CoatOrigin;
            float4 _BaseMap_TexelSize;
            float _UvRotation, _Opacity, _SrcBlend, _DstBlend, _SrcCover, _DstCover, _ZWrite, _ZTest, _Cull;
        CBUFFER_END
        TEXTURE2D(_BaseMap); SAMPLER(sampler_BaseMap);
        TEXTURE2D(_RampMap); SAMPLER(sampler_RampMap);
        ENDHLSL
        Pass
        {
            Tags { "LightMode" = "UniversalForward" }
            Blend [_SrcBlend] [_DstBlend], [_SrcCover] [_DstCover]
            ZWrite [_ZWrite]
            ZTest [_ZTest]
            Cull [_Cull]
            HLSLPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ COATED
            struct Input { float3 position : POSITION; float3 normal : NORMAL; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float2 uv : TEXCOORD0; float2 ramp : TEXCOORD1; float3 fog : TEXCOORD2; float cut : TEXCOORD3; };

            Varying Vertex(Input v)
            {
                Varying o;
                float3 world = TransformObjectToWorld(v.position);
                o.position = ClipOf(v.position);
                o.cut = TooNear(o.position);
                o.uv = _Extra.z > 0.5 ? AnimatedUv(v.uv, _UvOffsetScale, _UvRotation) : v.uv;
                // Upside down as Unity's pictures are; at the border of two pixels, often met exactly, the web client takes the later one,
                // but not from a hair before it: the soles of driver 67 end at 0.9999995.
                float row = o.uv.y * _BaseMap_TexelSize.w;
                o.uv.y = 1 - o.uv.y - (row < round(row) && row > round(row) - 1e-5 * _BaseMap_TexelSize.w ? 0 : 1e-5);
                float3x3 m = (float3x3)GetObjectToWorldMatrix();
#ifdef COATED
                // The ramp's place has the picture of the coating (KartCoat.cs): seen by what the part mirrors from its first corner.
                float3 way = _CoatOrigin.xyz - TransformWorldToObject(GetCameraPositionWS());
                o.ramp = 0.5 - 0.5 * mul(m, reflect(normalize(way), v.normal)).xz;
#else
                float up = _Light.w > 0.5 ? dot(_Light.xyz, v.normal) : dot(m[1], v.normal) / length(float3(m[0][0], m[1][0], m[2][0]));
                o.ramp = float2(0.3 * (_NormalUv.x - up), _NormalUv.y);
#endif
                o.fog = FogPlace(world);
                return o;
            }

            float4 Fragment(Varying i) : SV_Target
            {
                if (i.cut > 0) discard;
                float4 color = SAMPLE_TEXTURE2D(_BaseMap, sampler_BaseMap, i.uv);
                float2 at = float2(i.ramp.x, 1 - i.ramp.y);
#ifdef COATED
                // Smooth where it is seen large, hard where it is seen small, as the web client has it.
                float2 across = ddx(at) * 128, down = ddy(at) * 128;
                if (max(dot(across, across), dot(down, down)) > 1) at = (floor(at * 128) + 0.5) / 128;
                color.rgb = saturate(color.rgb + SAMPLE_TEXTURE2D_LOD(_RampMap, sampler_RampMap, at, 0).rgb - 0.5);
#else
                color *= SAMPLE_TEXTURE2D(_RampMap, sampler_RampMap, at);
#endif
                if (_AlphaTest.x > 0.5 && !AlphaPass(color.a, _AlphaTest.y, _AlphaTest.z)) discard;
                return float4(ApplyFog(color.rgb, i.fog), _Opacity < 1 ? _Opacity : _DstBlend < 0.5 ? 1 : color.a);
            }
            ENDHLSL
        }
    }
}
