using System.IO;
using UnityEditor.Build;

namespace KartClient.Editor
{
    // Large resources now live exclusively in signed updates.
    sealed class DesktopResources : BuildPlayerProcessor
    {
        public override void PrepareForBuild(BuildPlayerContext context)
        {
            if (Directory.Exists("Assets/StreamingAssets/Game") || Directory.Exists("Assets/StreamingAssets/webui") ||
                Directory.Exists("Assets/GameTouch/Resources") || File.Exists("Assets/GameFont/Resources/GameFont.otf"))
                throw new BuildFailedException("Legacy resources still bundled. Run tools/migrate_hot_resources.py.");
        }
    }
}
