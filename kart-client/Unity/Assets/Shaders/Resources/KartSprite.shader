// Pictures that hang around a kart: its shadow, the glow of its lamps, the smoke of its exhaust (KartAround.cs).
Shader "Kart/Sprite"
{
    Properties
    {
        _BaseMap ("Texture", 2D) = "white" {}
        _SrcBlend ("source", Float) = 5
        _DstBlend ("destination", Float) = 10
        _SrcCover ("source of the alpha", Float) = 5
        _DstCover ("destination of the alpha", Float) = 10
        _ZTest ("depth test", Float) = 4
        _OneSided ("seen only from where its normals point", Float) = 0
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" "Queue" = "Transparent" "DisableBatching" = "True" }
        Pass
        {
            Tags { "LightMode" = "UniversalForward" }
            Blend [_SrcBlend] [_DstBlend], [_SrcCover] [_DstCover]
            ZWrite Off
            ZTest [_ZTest]
            Cull Off
            HLSLPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"
            CBUFFER_START(UnityPerMaterial)
                float _SrcBlend, _DstBlend, _SrcCover, _DstCover, _ZTest, _OneSided;
            CBUFFER_END
            TEXTURE2D(_BaseMap); SAMPLER(sampler_BaseMap);

            // corner: from the place towards the right and the top of the picture, across the view.
            struct Input
            {
                float3 position : POSITION; float2 uv : TEXCOORD0; float2 corner : TEXCOORD1; float4 color : COLOR;
                float3 first : NORMAL; float4 second : TANGENT; float3 third : TEXCOORD2;
            };
            struct Varying { float4 position : SV_POSITION; float2 uv : TEXCOORD0; float4 color : COLOR; };

            bool Faces(float3 normal, float3 view) { return dot(TransformObjectToWorldNormal(normal), view) > 0.2; }

            Varying Vertex(Input v)
            {
                Varying o;
                float3 world = TransformObjectToWorld(v.position), view = normalize(GetCameraPositionWS() - world), place = TransformWorldToView(world);
                float4x4 m = GetObjectToWorldMatrix();
                place.xy += v.corner * float2(length(m._m00_m10_m20), length(m._m01_m11_m21));
                bool seen = _OneSided < 0.5 || Faces(v.first, view) || Faces(v.second.xyz, view) || Faces(v.third, view);
                o.position = seen ? TransformWViewToHClip(place) : float4(2, 2, 2, 1);
                o.uv = v.uv;
                o.color = v.color;
                return o;
            }

            float4 Fragment(Varying i) : SV_Target
            {
                return SAMPLE_TEXTURE2D(_BaseMap, sampler_BaseMap, float2(i.uv.x, 1 - i.uv.y)) * i.color;
            }
            ENDHLSL
        }
    }
}
