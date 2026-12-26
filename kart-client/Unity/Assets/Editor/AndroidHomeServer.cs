#if UNITY_ANDROID
using System.IO;
using System.Xml;
using UnityEditor.Android;

namespace KartClient.Editor
{
    /// <summary>Android refuses plain http unless the manifest allows it. Only for a server at home and for tests.</summary>
    sealed class AndroidHomeServer : IPostGenerateGradleAndroidProject
    {
        public int callbackOrder => 0;

        public void OnPostGenerateGradleAndroidProject(string path)
        {
            string file = Path.Combine(path, "src/main/AndroidManifest.xml");
            var manifest = new XmlDocument();
            manifest.Load(file);
            const string Android = "http://schemas.android.com/apk/res/android";
            var application = (XmlElement)manifest.SelectSingleNode("/manifest/application");
            if (ProjectSetup.AtHome) application.SetAttribute("usesCleartextTraffic", Android, "true");
            else application.RemoveAttribute("usesCleartextTraffic", Android);  // the folder may still be that of another build
            manifest.Save(file);
        }
    }
}
#endif
