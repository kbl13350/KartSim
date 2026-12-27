// The dark line around toon parts, as the original draws it: a ribbon of constant width on the outside of every edge
// between a face that is seen and one that is not. GamePack.Outline makes a quad for each edge; here it is opened or not.
Shader "Kart/Outline"
{
    Properties
    {
        _Width ("width in pixels", Float) = 1.4
        _Inner ("colour on the edge", Vector) = (0,0,0,1)
        _Outer ("colour outside", Vector) = (0,0,0,0.5)
        _SrcCover ("source of the alpha", Float) = 5
    }
    SubShader
    {
        Tags { "RenderPipeline" = "UniversalPipeline" "Queue" = "Transparent" }
        Pass
        {
            Tags { "LightMode" = "UniversalForward" }
            Blend SrcAlpha OneMinusSrcAlpha, [_SrcCover] OneMinusSrcAlpha
            ZWrite Off
            Cull Off
            HLSLPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ BONES
            #include "KartCommon.hlsl"
            CBUFFER_START(UnityPerMaterial)
                float4 _Inner, _Outer;
                float _Width;
            CBUFFER_END

            // normal: the first face's; other: see GamePack.Outline; corner: outside or on the edge, which end, whether the
            // first and the other face are two-sided.
            struct Input { float3 position : POSITION; float3 normal : NORMAL; float4 other : TANGENT; float4 corner : TEXCOORD0; };
#ifdef BONES
            // GamePack.BentOutline: this end of the edge, the other one and the third corners of the two faces, how much of each its
            // first bone holds, and which bones; corner: outside or on the edge, which end, the faces two-sided, the second not there.
            float4 _Bones[96];
            struct Bent { float3 position : POSITION; float3 to : TEXCOORD0; float3 own : TEXCOORD1; float3 other : TEXCOORD2; float4 weights : TEXCOORD3; float4 bones : TEXCOORD4; float4 others : TEXCOORD5; float4 corner : TEXCOORD6; };

            float3 Hold(float3 at, float weight, float2 bones)
            {
                int2 row = (int2)(bones * 255 + 0.5) * 3;
                float4 p = float4(at, 1);
                return weight * float3(dot(_Bones[row.x], p), dot(_Bones[row.x + 1], p), dot(_Bones[row.x + 2], p))
                    + (1 - weight) * float3(dot(_Bones[row.y], p), dot(_Bones[row.y + 1], p), dot(_Bones[row.y + 2], p));
            }
#endif
            struct Varying { float4 position : SV_POSITION; float4 color : TEXCOORD0; float cut : TEXCOORD1; };

            // How a point moves on the screen, in pixels, when it is moved in space. Only the direction counts.
            float2 OnScreen(float3 move, float4 clip)
            {
                float4 moved = mul(UNITY_MATRIX_VP, float4(mul((float3x3)GetObjectToWorldMatrix(), move), 0));
                return (moved.xy * clip.w - clip.xy * moved.w) * _ScaledScreenParams.xy;
            }

#ifdef BONES
            Varying Vertex(Bent v)
            {
                v.position = Hold(v.position, v.weights.x, v.bones.xy);
                float3 along = Hold(v.to, v.weights.y, v.bones.zw) - v.position;
                if (v.corner.y > 0.5) along = -along;
                float3 normal = cross(Hold(v.own, v.weights.z, v.others.xy) - v.position, along), second = cross(along, Hold(v.other, v.weights.w, v.others.zw) - v.position);
                bool open = v.corner.w > 0.75, twoSided = v.corner.w > 0.25;
#else
            Varying Vertex(Input v)
            {
                bool open = abs(v.other.w) < 0.5, edge = open || v.other.w > 1.5, twoSided = v.corner.w > 0.5;
                float3 normal = v.normal, second = edge ? -normal : v.other.xyz;
                float3 along = edge ? v.other.xyz : cross(normal, second) * v.other.w;
#endif
                Varying o;
                float4 clip = ClipOf(v.position);
                float3 view = TransformWorldToObject(GetCameraPositionWS()) - v.position;
                // 0: seen from the front, 1: from the back of a two-sided face, 2: not seen
                float first = dot(normal, view) >= 0 ? 0 : v.corner.z > 0.5 ? 1 : 2;
                float beyond = open ? 2 : dot(second, view) >= 0 ? 0 : twoSided ? 1 : 2;
                if (v.corner.x > 0.5 && first != beyond)
                {
                    float3 outwards = first < beyond ? cross(normal, along) : cross(along, second);
                    float2 run = OnScreen(along, clip), side = normalize(float2(-run.y, run.x));
                    if (dot(side, OnScreen(outwards, clip)) < 0) side = -side;
                    clip.xy += side * _Width * 2 / _ScaledScreenParams.xy * clip.w;
                }
                o.position = clip;
                o.cut = TooNear(clip);
                o.color = v.corner.x > 0.5 ? _Outer : _Inner;
                return o;
            }

            float4 Fragment(Varying i) : SV_Target
            {
                if (i.cut > 0) discard;
                return i.color;
            }
            ENDHLSL
        }
    }
}
