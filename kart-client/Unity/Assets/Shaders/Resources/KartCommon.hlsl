#ifndef KART_COMMON_INCLUDED
#define KART_COMMON_INCLUDED
#include "Packages/com.unity.render-pipelines.universal/ShaderLibrary/Core.hlsl"

// Fog of the current track: x mode (0 off, 1 exponential, 2 exponential squared, 3 linear), y start, z end, w density.
float4 _KartFog;
float4 _KartFogColor;

// Seen from the camera before it is rounded: far from the middle of a track two parts in one plane would else cover each other in stripes.
float4 ClipOf(float3 positionOS)
{
    float4x4 place = GetObjectToWorldMatrix();
    float3 seen = mul((float3x3)place, positionOS) + (float3(place._m03, place._m13, place._m23) - GetCameraPositionWS());
    return mul(UNITY_MATRIX_P, float4(mul((float3x3)UNITY_MATRIX_V, seen), 1));
}

// 1 for a corner before the near plane. The web client leaves out the whole faces of karts and riders that have one, where the graphics
// chip would only cut them: between the corners the value is above 0 everywhere on such a face.
float TooNear(float4 clip)
{
#if UNITY_REVERSED_Z
    return clip.z > clip.w;
#else
    return clip.z < UNITY_NEAR_CLIP_VALUE * clip.w;
#endif
}

// The original's Direct3D 9 alpha test.
bool AlphaPass(float value, float compare, float reference)
{
    if (compare < 1.5) return false;
    if (compare < 2.5) return value < reference;
    if (compare < 3.5) return value == reference;
    if (compare < 4.5) return value <= reference;
    if (compare < 5.5) return value > reference;
    if (compare < 6.5) return value != reference;
    if (compare < 7.5) return value >= reference;
    return true;
}

// Rotation, scale and offset of an animated texture, around its middle.
float2 AnimatedUv(float2 uv, float4 offsetScale, float rotation)
{
    float s, c;
    sincos(rotation, s, c);
    float2 p = uv - 0.5 - offsetScale.xy;
    return float2(0.5 + c * offsetScale.z * p.x - s * offsetScale.w * p.y,
                  0.5 - s * offsetScale.z * p.x - c * offsetScale.w * p.y);
}

// The place as the camera sees it. The distance is taken from it in every pixel: between the corners of a large triangle it is not even.
float3 FogPlace(float3 positionWS) { return TransformWorldToView(positionWS); }

float3 ApplyFog(float3 color, float3 place)
{
    float amount = 0;
    if (_KartFog.x > 2.5) amount = saturate((-place.z - _KartFog.y) / (_KartFog.z - _KartFog.y));
    else if (_KartFog.x > 1.5) amount = 1 - exp(-_KartFog.w * _KartFog.w * dot(place, place));
    else if (_KartFog.x > 0.5) amount = 1 - exp(_KartFog.w * place.z);
    return lerp(color, _KartFogColor.rgb, amount);
}
#endif
