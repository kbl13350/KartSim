// A picture whose colours already hold their alpha, laid over what is behind, as a browser lays the web client's canvas.
Shader "KartClient/UiLaid"
{
    Properties { [PerRendererData] _MainTex ("picture", 2D) = "white" {} }
    SubShader
    {
        Tags { "Queue" = "Transparent" "RenderType" = "Transparent" }
        Pass
        {
            Blend One OneMinusSrcAlpha
            Cull Off ZWrite Off ZTest Always
            CGPROGRAM
            #pragma vertex Vertex
            #pragma fragment Fragment
            #include "UnityCG.cginc"
            sampler2D _MainTex;
            struct Point { float4 position : POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            struct Varying { float4 position : SV_POSITION; float4 color : COLOR; float2 uv : TEXCOORD0; };
            Varying Vertex(Point p) { Varying o; o.position = UnityObjectToClipPos(p.position); o.color = p.color; o.uv = p.uv; return o; }
            float4 Fragment(Varying i) : SV_Target { return tex2D(_MainTex, i.uv) * i.color.a; }
            ENDCG
        }
    }
}
