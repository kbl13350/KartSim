using UnityEditor;
using UnityEngine;

namespace KartClient.Editor
{
    /// <summary>Import settings of the on-screen button pictures, whose files (and .meta files) are not in git.</summary>
    sealed class TouchPictures : AssetPostprocessor
    {
        void OnPreprocessTexture()
        {
            if (!assetPath.StartsWith("Assets/GameTouch/") && !assetPath.StartsWith("Assets/Icons/")) return;
            var importer = (TextureImporter)assetImporter;
            importer.alphaIsTransparency = true;
            importer.mipmapEnabled = true;
            importer.npotScale = TextureImporterNPOTScale.None;
            importer.wrapMode = TextureWrapMode.Clamp;
            importer.textureCompression = TextureImporterCompression.Uncompressed;
        }
    }
}
