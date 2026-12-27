using System;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartBase
{
    public sealed class Bootstrap : MonoBehaviour
    {
        Text status, detail, button;
        RectTransform hit;
        Image bar;
        Font font;
        Action choice;
        float deadline;

        void Start()
        {
#if DEVELOPMENT_BUILD
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-keys") >= 0) Application.runInBackground = true;
#endif
            var canvas = gameObject.AddComponent<Canvas>();
            canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            canvas.sortingOrder = 32000;
            var scale = gameObject.AddComponent<CanvasScaler>();
            scale.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scale.referenceResolution = new Vector2(1440, 810);
            scale.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;
            font = Resources.Load<Font>("BootFont") ?? Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
            RectTransform Box(string name, int width, int height, int y, Color color)
            {
                var panel = new GameObject(name, typeof(RectTransform), typeof(Image)).GetComponent<RectTransform>();
                panel.SetParent(transform, false);
                panel.sizeDelta = new Vector2(width, height);
                panel.anchoredPosition = new Vector2(0, y);
                panel.GetComponent<Image>().color = color;
                return panel;
            }
            Text Label(string name, string text, int size, int y, Color color)
            {
                var label = new GameObject(name, typeof(RectTransform), typeof(Text)).GetComponent<Text>();
                label.rectTransform.SetParent(transform, false);
                label.rectTransform.anchoredPosition = new Vector2(0, y);
                label.rectTransform.sizeDelta = new Vector2(1260, size * 2.5f);
                label.alignment = TextAnchor.MiddleCenter;
                label.font = font;
                label.fontSize = size;
                label.text = text;
                label.color = color;
                label.supportRichText = false;
                return label;
            }
            Color navy = new Color32(10, 31, 68, 255), gold = new Color32(255, 215, 63, 255);
            var background = Box("Sky", 0, 0, 0, navy);
            background.anchorMin = Vector2.zero;
            background.anchorMax = Vector2.one;
            var title = Label("Title", "KartSim", 94, 160, Color.white);
            title.fontStyle = FontStyle.BoldAndItalic;
            status = Label("Status", "正在启动", 36, 28, Color.white);
            detail = Label("Transfer", "", 26, -80, new Color32(166, 217, 255, 255));
            Box("Track", 720, 12, -34, new Color32(39, 77, 121, 255));
            bar = Box("Progress", 720, 12, -34, gold).GetComponent<Image>();
            bar.rectTransform.pivot = new Vector2(0, 0.5f);
            bar.rectTransform.anchoredPosition = new Vector2(-360, -34);
            hit = Box("Action", 360, 84, -194, gold);
            button = Label("Button", "", 32, -194, navy);
            Begin();
        }

        void Show(string message)
        {
            status.text = message;
            button.text = "";
            hit.gameObject.SetActive(false);
            choice = null;
        }

        void Offer(string text, Action action)
        {
            choice = action;
            hit.gameObject.SetActive(true);
            button.text = text;
        }

        async Task Confirm(long bytes)
        {
            if (!Application.isMobilePlatform) return;
#if DEVELOPMENT_BUILD
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-dev-accept-update") >= 0) return;
#endif
            Show($"需要下载 {Math.Ceiling(bytes / 1048576d)} MB，建议连接无线网络");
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

        void Update()
        {
            if (deadline > 0 && Time.realtimeSinceStartup > deadline) Failed();
            float fraction = Files.Total > 0 ? Mathf.Clamp01((float)Files.Received / Files.Total) : 0;
            bar.rectTransform.sizeDelta = new Vector2(720 * fraction, 12);
            detail.text = Files.Total > 0 && choice == null ?
                $"{Files.Received / 1048576f:0.0} / {Files.Total / 1048576f:0.0} MB" : "";
            var pointer = Pointer.current;
            if (choice != null && (Keyboard.current?.enterKey.wasPressedThisFrame == true ||
                (pointer != null && pointer.press.wasPressedThisFrame &&
                 RectTransformUtility.RectangleContainsScreenPoint(hit, pointer.position.ReadValue()))))
                choice();
        }
    }
}
