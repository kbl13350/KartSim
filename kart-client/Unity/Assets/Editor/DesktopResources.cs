using System.IO;
using UnityEditor;
using UnityEditor.Build;

namespace KartClient.Editor
{
    /// <summary>The web client's interface goes only into the desktop versions; phones have their own.</summary>
    sealed class DesktopResources : BuildPlayerProcessor
    {
        public override void PrepareForBuild(BuildPlayerContext context)
        {
            if (BuildPipeline.GetBuildTargetGroup(context.BuildPlayerOptions.target) != BuildTargetGroup.Standalone) return;
            if (Directory.Exists("DesktopOnly/webui")) context.AddAdditionalPathToStreamingAssets("DesktopOnly/webui", "webui");
            else UnityEngine.Debug.LogWarning("Kart: DesktopOnly/webui is missing (tools/webui.py); this build gets the mobile interface.");
        }
    }
}
