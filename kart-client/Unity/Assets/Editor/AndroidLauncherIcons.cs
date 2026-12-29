#if UNITY_ANDROID
using System.IO;
using System.Xml;
using UnityEditor.Android;
using UnityEngine;

namespace KartClient.Editor
{
    // Unity's adaptive icon slots leave a separate Unity logo in the fallback launcher resource.
    sealed class AndroidLauncherIcons : IPostGenerateGradleAndroidProject
    {
        public int callbackOrder => 10;

        public void OnPostGenerateGradleAndroidProject(string path)
        {
            var res = Path.Combine(path, "../launcher/src/main/res");
            var fallback = Path.Combine(res, "mipmap-mdpi/app_icon.png");
            Directory.CreateDirectory(Path.GetDirectoryName(fallback));
            File.Copy(Path.Combine(Application.dataPath, "KartSimLegacy.png"), fallback, true);

            // The artwork is opaque. Android must not use its alpha channel as a one-colour mask.
            var adaptive = Path.Combine(res, "mipmap-anydpi-v26/app_icon.xml");
            var xml = new XmlDocument();
            xml.Load(adaptive);
            var monochrome = xml.SelectSingleNode("/adaptive-icon/monochrome");
            if (monochrome == null) return;
            monochrome.ParentNode.RemoveChild(monochrome);
            xml.Save(adaptive);
        }
    }
}
#endif
