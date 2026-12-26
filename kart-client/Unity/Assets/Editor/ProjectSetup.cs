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

            SetUpRendering();
            SetUpScene();
            AssetDatabase.SaveAssets();
            Debug.Log("Kart: project is set up");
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

        static void SetUpScene()
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var camera = new GameObject("Camera", typeof(Camera), typeof(AudioListener)).GetComponent<Camera>();
            camera.tag = "MainCamera";
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.allowHDR = false;
            var game = new GameObject("Game").AddComponent<RaceGame>();
            game.SetCamera(camera);
            EditorUtility.SetDirty(game);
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
            if (!AtHome) return;
            string file = Path.Combine(project, "Info.plist");
            var list = new UnityEditor.iOS.Xcode.PlistDocument();
            list.ReadFromFile(file);
            list.root.SetString("NSLocalNetworkUsageDescription", "用来连接家里或本机的游戏服务器");
            list.WriteToFile(file);
        }
#endif

        [MenuItem("Kart/Build/Android")] public static void BuildAndroid() => Build(BuildTarget.Android, "Android/KartClient.apk");
        [MenuItem("Kart/Build/iOS (Xcode project)")] public static void BuildIos() => Build(BuildTarget.iOS, "iOS");

        static bool Development => Array.IndexOf(Environment.GetCommandLineArgs(), "-development") >= 0;
        /// <summary>The server is one at home, without https.</summary>
        static bool PlainServer => Server.Home.StartsWith("http:");
        /// <summary>The systems refuse plain http and the home network unless a build asks for them.</summary>
        internal static bool AtHome => PlainServer || Development;

        static void Build(BuildTarget target, string output)
        {
            if (!File.Exists("Assets/StreamingAssets/Game/catalog.json"))
                throw new BuildFailedException("No game resources yet: run tools/export.py first.");
            string path = Path.GetFullPath(Path.Combine("..", "Builds", output));
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            PlayerSettings.insecureHttpOption = PlainServer ? InsecureHttpOption.AlwaysAllowed : InsecureHttpOption.DevelopmentOnly;
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions { scenes = new[] { ScenePath }, target = target, locationPathName = path,
                options = Development ? BuildOptions.Development : BuildOptions.None });
            if (report.summary.result != BuildResult.Succeeded) throw new BuildFailedException($"{target}: {report.summary.result}");
            Debug.Log($"Kart: built {path}");
        }
    }
}
