using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>A message of the game over a race that goes on.</summary>
    static class GameWindow
    {
        static RectTransform told;

        /// <summary>Whether a message waits for its button; nothing is driven meanwhile.</summary>
        public static bool Open => told;
        public static void Close() { if (told) Object.Destroy(told.gameObject); }

        /// <summary>With a button that closes it.</summary>
        public static void Tell(Transform over, string title, string text)
        {
            Close();
            told = Stretch("Told", over);
            if (WebUi.Wanted)
            {
                var stage = At("Stage", told, Center, Vector2.zero, new Vector2(1600, 900));
                var window = DesktopMenus.Window(stage, title, 460, 200);
                WebUi.Say(window, text, 24, 50, 412, 70, 16, 0x2a3750, TextAnchor.MiddleCenter);
                DesktopMenus.Push(window, "确定", 175, 142, true, Close);
                return;
            }
            var card = At("Card", told, Center, Vector2.zero, new Vector2(760, 330));
            Round(card, Color.white, new Color(0.9f, 0.95f, 1), 18).raycastTarget = true;
            Label(title, card, new Vector2(0.5f, 1), new Vector2(0, -14), new Vector2(700, 60), 36, TextAnchor.MiddleCenter, Navy, true);
            Label(text, card, Center, new Vector2(0, 10), new Vector2(690, 130), 28, TextAnchor.MiddleCenter, Navy);
            Push(card, "确定", Bottom, new Vector2(0, 22), new Vector2(240, 72), Look.Main, 32, Close, true);
        }

        static RectTransform toast;

        /// <summary>A notice over the race, in place of the one before: on a computer the plate of the pages, on a phone at the lower edge.</summary>
        public static async void Toast(Transform over, string text, float seconds)
        {
            if (toast) Object.Destroy(toast.gameObject);
            RectTransform mine;
            if (WebUi.Wanted) DesktopPages.Plate(mine = toast = At("Notice", over, Center, Vector2.zero, new Vector2(1600, 900)), text);
            else
            {
                // On a narrow one above what stands at the foot of the results.
                mine = toast = At("Notice", over, Bottom, new Vector2(0, ((RectTransform)over).rect.width < 1500 ? 106 : 28), new Vector2(text.Length * 24 + 70, 62));
                Round(mine, new Color(0.08f, 0.12f, 0.26f, 0.96f), new Color(0.08f, 0.12f, 0.26f, 0.96f), 12);
                Label(text, mine, Center, Vector2.zero, mine.sizeDelta, 28, TextAnchor.MiddleCenter, Color.white);
            }
            foreach (var graphic in mine.GetComponentsInChildren<UnityEngine.UI.Graphic>()) graphic.raycastTarget = false;
            await Awaitable.WaitForSecondsAsync(seconds);
            if (mine) Object.Destroy(mine.gameObject);
        }
    }
}
