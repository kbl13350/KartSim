using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;

namespace KartClient.Editor
{
    /// <summary>Creates the project's settings and scene (menu Kart/Set up project), and builds the players.</summary>
    public static class ProjectSetup
    {
        const string ScenePath = "Assets/Scenes/Race.unity";

        [MenuItem("Kart/Set up project")]
        public static void SetUp()
        {
            PlayerSettings.companyName = "KartSim";
            PlayerSettings.productName = "KartClient";
            PlayerSettings.colorSpace = ColorSpace.Gamma;  // the original mixes its colours without a gamma step
            PlayerSettings.defaultInterfaceOrientation = UIOrientation.AutoRotation;
            PlayerSettings.allowedAutorotateToPortrait = PlayerSettings.allowedAutorotateToPortraitUpsideDown = false;
            PlayerSettings.allowedAutorotateToLandscapeLeft = PlayerSettings.allowedAutorotateToLandscapeRight = true;
            PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
            PlayerSettings.defaultScreenWidth = 1600;
            PlayerSettings.defaultScreenHeight = 900;
            PlayerSettings.resizableWindow = true;
            foreach (var target in new[] { NamedBuildTarget.Standalone, NamedBuildTarget.iOS, NamedBuildTarget.Android })
                PlayerSettings.SetApplicationIdentifier(target, "com.kartsim.client");
            PlayerSettings.SetScriptingBackend(NamedBuildTarget.Android, ScriptingImplementation.IL2CPP);
            PlayerSettings.Android.targetArchitectures = AndroidArchitecture.ARM64;

            // The Input System package only (0 old, 1 new, 2 both); there is no public setter.
            var settings = new SerializedObject(AssetDatabase.LoadAllAssetsAtPath("ProjectSettings/ProjectSettings.asset")[0]);
            settings.FindProperty("activeInputHandler").intValue = 1;
            settings.ApplyModifiedPropertiesWithoutUndo();

            Plugin("Assets/Plugins/macOS/libkartclient.dylib", BuildTarget.StandaloneOSX, "AnyCPU", true);
            Plugin("Assets/Plugins/iOS/libkartclient.a", BuildTarget.iOS, null, false);
            Plugin("Assets/Plugins/Android/arm64-v8a/libkartclient.so", BuildTarget.Android, "ARM64", false);
            Plugin("Assets/Plugins/Windows/x86_64/kartclient.dll", BuildTarget.StandaloneWindows64, "x86_64", false);

            SetIcons(EditorUserBuildSettings.activeBuildTarget);
            SetUpRendering();
            SetUpScene();
            AssetDatabase.SaveAssets();
            Debug.Log("Kart: project is set up");
        }

        // Build copies start from the checked-in settings, even when SetUp was never run.
        static void SetIcons(BuildTarget target)
        {
            var icon = AssetDatabase.LoadAssetAtPath<Texture2D>("Assets/KartSim.png");
            if (!icon) throw new BuildFailedException("Missing Assets/KartSim.png");
            PlayerSettings.SetIcons(NamedBuildTarget.Unknown, new[] { icon }, IconKind.Application);
            if (target != BuildTarget.Android && target != BuildTarget.iOS) return;

            var platform = target == BuildTarget.Android ? NamedBuildTarget.Android : NamedBuildTarget.iOS;
            foreach (var kind in PlayerSettings.GetSupportedIconKinds(platform))
            {
                var slots = PlayerSettings.GetPlatformIcons(platform, kind);
                foreach (var slot in slots)
                {
                    // Android masks the outer part of each adaptive layer.
                    var image = target == BuildTarget.Android && slot.minLayerCount > 1
                        ? AssetDatabase.LoadAssetAtPath<Texture2D>("Assets/KartSimAdaptive.png") : icon;
                    if (!image) throw new BuildFailedException("Missing KartSim adaptive icon");
                    for (int layer = 0; layer < slot.minLayerCount; layer++) slot.SetTexture(image, layer);
                }
                PlayerSettings.SetPlatformIcons(platform, kind, slots);
            }
        }

        static void Plugin(string path, BuildTarget target, string cpu, bool editor)
        {
            if (AssetImporter.GetAtPath(path) is not PluginImporter importer) return;
            importer.SetCompatibleWithAnyPlatform(false);
            importer.SetCompatibleWithEditor(editor);
            importer.SetCompatibleWithPlatform(target, true);
            if (cpu != null) importer.SetPlatformData(target, "CPU", cpu);
            if (editor) importer.SetEditorData("OS", "OSX");
            importer.SaveAndReimport();
        }

        static void SetUpRendering()
        {
            const string rendererPath = "Assets/Settings/Renderer.asset", pipelinePath = "Assets/Settings/Pipeline.asset";
            var renderer = AssetDatabase.LoadAssetAtPath<UniversalRendererData>(rendererPath);
            if (!renderer)
            {
                renderer = ScriptableObject.CreateInstance<UniversalRendererData>();
                AssetDatabase.CreateAsset(renderer, rendererPath);
            }
            var pipeline = AssetDatabase.LoadAssetAtPath<UniversalRenderPipelineAsset>(pipelinePath);
            if (!pipeline)
            {
                pipeline = UniversalRenderPipelineAsset.Create(renderer);
                AssetDatabase.CreateAsset(pipeline, pipelinePath);
            }
            pipeline.supportsHDR = false;
            pipeline.msaaSampleCount = 4;
            pipeline.supportsCameraDepthTexture = pipeline.supportsCameraOpaqueTexture = false;
            EditorUtility.SetDirty(pipeline);
            GraphicsSettings.defaultRenderPipeline = pipeline;
            int level = QualitySettings.GetQualityLevel();
            for (int i = 0; i < QualitySettings.names.Length; i++) { QualitySettings.SetQualityLevel(i, false); QualitySettings.renderPipeline = pipeline; }
            QualitySettings.SetQualityLevel(level, false);
        }

        public static void SetUpScene()
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var camera = new GameObject("Camera", typeof(Camera), typeof(AudioListener)).GetComponent<Camera>();
            camera.tag = "MainCamera";
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.allowHDR = false;
            new GameObject("Update", typeof(RectTransform), typeof(KartBase.Bootstrap));
            EditorSceneManager.SaveScene(scene, ScenePath);
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };
        }

        [MenuItem("Kart/Build/macOS")] public static void BuildMac() => Build(BuildTarget.StandaloneOSX, "macOS/KartClient.app");
        [MenuItem("Kart/Build/Windows")] public static void BuildWindows() => Build(BuildTarget.StandaloneWindows64, "Windows/KartClient.exe");
#if UNITY_IOS
        /// <summary>iOS asks the player before the app may reach a server at home; this is what it says.</summary>
        [UnityEditor.Callbacks.PostProcessBuild]
        static void ExplainLocalNetwork(BuildTarget target, string project)
        {
            if (target != BuildTarget.iOS) return;
            if (Development)
            {
                // Unity does not forward simctl/Xcode arguments to managed code on iOS.
                string controller = Path.Combine(project, "Classes/UnityAppController.mm");
                const string scene = "    UnityLoadFirstScene();";
                string source = File.ReadAllText(controller);
                if (!source.Contains(scene)) throw new BuildFailedException("Missing iOS startup hook");
                if (!source.Contains("kartArgs"))
                    File.WriteAllText(controller, "#include <vector>\n" +
                        "extern \"C\" void il2cpp_set_commandline_arguments(int, const char* const*, const char*);\n" +
                        source.Replace(scene, @"    auto args = [[NSProcessInfo processInfo] arguments];
    std::vector<const char*> kartArgs;
    for (NSString* arg in args) kartArgs.push_back(arg.UTF8String);
    il2cpp_set_commandline_arguments((int)kartArgs.size(), kartArgs.data(), nullptr);
" + scene));
            }
            if (!AtHome) return;
            string file = Path.Combine(project, "Info.plist");
            var list = new UnityEditor.iOS.Xcode.PlistDocument();
            list.ReadFromFile(file);
            list.root.SetString("NSLocalNetworkUsageDescription", "用来连接家里或本机的游戏服务器");
            list.WriteToFile(file);
        }
#endif

        [MenuItem("Kart/Build/Android")] public static void BuildAndroid() => Build(BuildTarget.Android, "Android/KartClient.apk");
        [MenuItem("Kart/Build/iOS (Xcode project)")]
        public static void BuildIos()
        {
#if UNITY_IOS
            bool simulator = Array.IndexOf(Environment.GetCommandLineArgs(), "-kart-simulator") >= 0;
            PlayerSettings.iOS.sdkVersion = simulator ? iOSSdkVersion.SimulatorSDK : iOSSdkVersion.DeviceSDK;
            if (simulator) PlayerSettings.iOS.simulatorSdkArchitecture = AppleMobileArchitectureSimulator.ARM64;
#endif
            Build(BuildTarget.iOS, "iOS");
        }

        static bool Development => Array.IndexOf(Environment.GetCommandLineArgs(), "-development") >= 0;
        /// <summary>The server is one at home, without https.</summary>
        static bool PlainServer => KartBase.Home.Address.StartsWith("http:");
        /// <summary>The systems refuse plain http and the home network unless a build asks for them.</summary>
        internal static bool AtHome => PlainServer || Development;

        static void Build(BuildTarget target, string output)
        {
            SetIcons(target);
            HotBuild.Base(target, Development);
#if UNITY_ANDROID
            if (target == BuildTarget.Android)
            {
                // HybridCLR exports a Gradle project while generating its AOT metadata.
                EditorUserBuildSettings.exportAsGoogleAndroidProject = false;
                EditorUserBuildSettings.buildAppBundle = false;
            }
#endif
            string path = Path.GetFullPath(Path.Combine("..", "Builds", output));
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            PlayerSettings.insecureHttpOption = PlainServer ? InsecureHttpOption.AlwaysAllowed : InsecureHttpOption.DevelopmentOnly;
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions { scenes = new[] { ScenePath }, target = target, locationPathName = path,
                options = Development ? BuildOptions.Development : BuildOptions.None });
            if (report.summary.result != BuildResult.Succeeded) throw new BuildFailedException($"{target}: {report.summary.result}");
            if (target == BuildTarget.Android && !File.Exists(path))
                throw new BuildFailedException($"Expected an APK file at {path}");
            Debug.Log($"Kart: built {path}");
        }
    }
}
