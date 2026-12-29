using System;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartBase
{
    public sealed class Bootstrap : MonoBehaviour
    {
        BootScreen screen;
        bool transfer;
        Action choice;
        float deadline;
        string language;

        // This screen runs before the signed game text and art are available.
        string Local(string message) => (language, message) switch
        {
            ("en", "正在启动") => "Starting up",
            ("ko", "正在启动") => "시작 중",
            ("en", "正在检查更新") => "Checking for updates",
            ("ko", "正在检查更新") => "업데이트 확인 중",
            ("en", "正在准备资源") => "Preparing game files",
            ("ko", "正在准备资源") => "게임 파일 준비 중",
            ("en", "正在下载更新") => "Downloading update",
            ("ko", "正在下载更新") => "업데이트 다운로드 중",
            ("en", "正在启动游戏") => "Starting game",
            ("ko", "正在启动游戏") => "게임 시작 중",
            ("en", "更新未能启动，已恢复上一版本") => "The update failed to start. The previous version has been restored.",
            ("ko", "更新未能启动，已恢复上一版本") => "업데이트 실행에 실패하여 이전 버전으로 복원했습니다.",
            ("en", "需要安装新版客户端") => "Install the latest version of the game to continue.",
            ("ko", "需要安装新版客户端") => "최신 버전의 클라이언트를 설치해 주세요.",
            ("en", "更新失败，请检查网络和剩余空间") => "Update failed. Check your connection and available storage.",
            ("ko", "更新失败，请检查网络和剩余空间") => "업데이트에 실패했습니다. 네트워크와 저장 공간을 확인해 주세요.",
            ("en", "启动失败，重试时将检查是否有可恢复的版本") => "Startup failed. Restart to check for a previous version.",
            ("ko", "启动失败，重试时将检查是否有可恢复的版本") => "시작하지 못했습니다. 다시 시작하면 복원할 수 있는 버전이 있는지 확인합니다.",
            ("en", "关闭后请重新打开") => "Close and reopen",
            ("ko", "关闭后请重新打开") => "종료 후 재실행",
            ("en", "重新启动") => "Restart",
            ("ko", "重新启动") => "다시 시작",
            ("en", "继续下载") => "Continue",
            ("ko", "继续下载") => "다운로드 계속",
            ("en", "前往下载") => "Download",
            ("ko", "前往下载") => "다운로드",
            ("en", "重试") => "Retry",
            ("ko", "重试") => "다시 시도",
            _ => message
        };

        void Start()
        {
#if DEVELOPMENT_BUILD
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-keys") >= 0) Application.runInBackground = true;
#endif
            var canvas = gameObject.AddComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            canvas.sortingOrder = 32000;
            var scale = gameObject.AddComponent<UnityEngine.UI.CanvasScaler>();
            scale.uiScaleMode = UnityEngine.UI.CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scale.referenceResolution = new Vector2(1440, 810);
            scale.screenMatchMode = UnityEngine.UI.CanvasScaler.ScreenMatchMode.Expand;
            // The scaler normally applies its settings just before rendering. The
            // first animation frame already needs the final canvas dimensions.
            Canvas.ForceUpdateCanvases();
            language = PlayerPrefs.GetString("kartsim.language", "zh-CN");
            var font = Resources.Load<Font>(language == "ko" ? "BootKorean" : "BootFont") ?? Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            screen = new BootScreen((RectTransform)transform, font);
            Begin();
        }

        void Show(string message)
        {
            transfer = message is "正在准备资源" or "正在下载更新" or "正在启动游戏";
            screen.Show(Local(message));
            choice = null;
        }

        void Offer(string text, Action action)
        {
            choice = action;
            screen.Offer(Local(text));
        }

        async Task Confirm(long bytes)
        {
            if (!Application.isMobilePlatform) return;
#if DEVELOPMENT_BUILD
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-accept-update") >= 0) return;
#endif
            double size = Math.Ceiling(bytes / 1048576d);
            Show(language switch
            {
                "en" => $"A {size} MB download is required. Wi-Fi is recommended.",
                "ko" => $"{size} MB를 다운로드해야 합니다. Wi-Fi 연결을 권장합니다.",
                _ => $"需要下载 {size} MB，建议连接无线网络"
            });
            var accept = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            Offer("继续下载", () => accept.TrySetResult(true));
            await accept.Task;
            Show("正在下载更新");
        }

        async void Begin()
        {
            Show("正在启动");
            deadline = 0;
            Updates.OnFailure = Failed;
            Updates.OnReady = () => { if (this) Destroy(gameObject); };
            try
            {
                await Updates.Start(Show, Confirm);
                if (this) deadline = Time.realtimeSinceStartup + 90;
            }
            catch (Exception ex)
            {
                if (!this) return;
                Debug.LogException(ex);
                if (ex is BaseRequiredException)
                {
                    Show("需要安装新版客户端");
                    Offer("前往下载", () => Application.OpenURL(Home.Address + "/#download"));
                }
                else if (Updates.Entered) Failed();
                else
                {
                    Show("更新失败，请检查网络和剩余空间");
                    Offer("重试", Begin);
                }
            }
        }

        void Failed()
        {
            deadline = 0;
            Show("启动失败，重试时将检查是否有可恢复的版本");
            Offer(Application.isMobilePlatform ? "关闭后请重新打开" : "重新启动", Updates.Restart);
        }

        void OnDestroy() => screen?.Unload();

        void Update()
        {
            if (deadline > 0 && Time.realtimeSinceStartup > deadline) Failed();
            long total = transfer && choice == null ? Files.Total : 0;
            screen.Tick(total > 0 ? Files.Received : 0, total);
            var pointer = Pointer.current;
            if (choice != null && (Keyboard.current?.enterKey.wasPressedThisFrame == true ||
                (pointer != null && pointer.press.wasPressedThisFrame &&
                 screen.Contains(pointer.position.ReadValue()))))
                choice();
        }
    }
}
