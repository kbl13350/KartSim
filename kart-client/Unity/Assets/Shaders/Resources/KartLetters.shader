// Words as the browser draws them (measured beside the web client): their edges are fuller than Unity's. A rim (uv.z = 1) stays as it is.
Shader "KartClient/Letters"
{
    Properties { [PerRendererData] _MainTex ("letters", 2D) = "white" {} }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Blend SrcAlpha OneMinusSrcAlpha
            Cull Off ZWrite Off ZTest [unity_GUIZTestMode]
            CGPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #pragma multi_compile_local _ UNITY_UI_CLIP_RECT
            #include "UnityCG.cginc"
            #include "UnityUI.cginc"
            sampler2D _MainTex;
            float4 _ClipRect;
            struct Point { float4 position : POSITION; float4 color : COLOR; float4 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float3 uv : TEXCOORD0; float2 at : TEXCOORD1; };
            Varying Vertex(Point p)
            {
                Varying o;
                o.position = UnityObjectToClipPos(p.position);
                o.color = p.color; o.uv = p.uv.xyz; o.at = p.position.xy;
                return o;
            }
            float4 Fragment(Varying i) : SV_Target
            {
                float cover = tex2D(_MainTex, i.uv.xy).a;
                float4 color = float4(i.color.rgb, i.color.a * (i.uv.z > 0.5 ? cover : smoothstep(0, 0.7, cover)));
            #ifdef UNITY_UI_CLIP_RECT
                color.a *= UnityGet2DClipping(i.at, _ClipRect);
            #endif
                return color;
            }
            ENDCG
        }
    }
}
