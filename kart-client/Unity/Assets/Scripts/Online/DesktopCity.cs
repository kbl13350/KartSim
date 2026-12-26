using System;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    /// <summary>卡丁城 on the computer: the line at the top, names and balloons, what is said, all as the web client draws it.</summary>
    sealed partial class DesktopCity : CityFace
    {
        readonly DesktopHud hud;
        readonly RectTransform root;
        /// <summary>The lines, the gauge and what else lies over the garage, too.</summary>
        readonly Canvas upper;
        readonly Plate status, quest;
        readonly Easel names;
        readonly Sheet chat;
        readonly Text scope;
        readonly InputField field;

        public DesktopCity(City city) : base(city)
        {
            hud = (DesktopHud)RaceHud.Current;
            root = UiKit.Stretch("City", hud.Over);
            names = Easel.On(root, "Names", DrawNames);
            names.from = WebWindows.Of("city");
            names.Sheet.Face = ShopUi.Face;
            // In the browser these stand over everything that the game draws.
            upper = UiKit.Stretch("Upper", root).gameObject.AddComponent<Canvas>();
            (upper.overrideSorting, upper.sortingOrder) = (true, 3);
            status = new Plate(upper.transform, "Status", 0x0a1428, 0.55f, 0xffffff);
            quest = new Plate(upper.transform, "Quest", 0x281804, 0.62f, 0xffe9a8);
            chat = new Sheet("Chat", root);
            chat.Root.anchoredPosition = new Vector2(9, -735);
            chat.Root.sizeDelta = new Vector2(520, 156);
            float low = 735 + 156 * 0.93f;
            field = WebUi.Type(root, "Field", 9 + 112, low - 22, 392, 22, 16, 0xffffff, limit: 60);
            var hint = WebUi.Say(field.transform, "", 0, 0, 392, 22, 16, 0x757575);
            field.placeholder = hint;
            var box = WebUi.Press(root, "Scope", 9 + 15, low - 24, 88, 24, () => { Step(1); field.ActivateInputField(); });
            UiKit.Framed(WebUi.Box("Box", box, 0, 0, 88, 24), WebUi.Hex(0x87a6bf), WebUi.Hex(0x173550), WebUi.Hex(0x173550), 3, 1);
            scope = WebUi.Say(box, "", 0, 0, 88, 24, 14, 0xfff2a8, TextAnchor.MiddleCenter);
            talk = RaceTalk.Create(field, root.gameObject, () => !city.Busy, Say);
            void Step(int by)
            {
                city.Talk.Channel = (city.Talk.Channel + by) % CityTalk.Channels.Length;
                (scope.text, hint.text) = (CityTalk.Channels[city.Talk.Channel].label, CityTalk.Channels[city.Talk.Channel].hint);
            }
            Step(0);
            Build();
        }

        /// <summary>A line of words on a dark plate as wide as they are, at the top in the middle.</summary>
        sealed class Plate
        {
            readonly RectTransform box;
            readonly Text words;

            public Plate(Transform parent, string name, int color, float alpha, int ink)
            {
                box = WebUi.Box(name, parent, 0, 0, 100, 29);
                UiKit.Round(box, WebUi.Hex(color, alpha), WebUi.Hex(color, alpha), 14).raycastTarget = false;
                words = WebUi.Say(box, "", 14, 3, 100, 22, 15, ink).Plain();
                words.fontStyle = FontStyle.Bold;
            }

            public void Show(string text, float y)
            {
                if (box.gameObject.activeSelf != (text != null)) box.gameObject.SetActive(text != null);
                if (text == null) return;
                if (words.text != text)
                {
                    words.text = text;
                    float wide = words.preferredWidth;
                    box.sizeDelta = new Vector2(wide + 28, 29);
                    words.rectTransform.sizeDelta = new Vector2(wide + 2, 22);
                }
                box.anchoredPosition = new Vector2(800 - box.sizeDelta.x / 2, -y);
            }
        }

        void DrawNames(Easel b)
        {
            DrawMarks(b, now);
            DrawQuest(b);
            foreach (var head in city.Heads())
            {
                float x = head.at.x * 1600, y = head.at.y * 900;
                b.Say(head.name, x - 100, y - 30 + 0.9f, 200, 22, 16, 0x345f80, 0, 0xffffff, 1.1f, 1, 4);
                if (head.phone) b.Phone(head.name, x - 100, y - 30, 200, 22, 16, 4);
                if (head.words == null) continue;
                string[] lines = RoomModes.Wrapped(head.words).Split('\n');
                float high = 9 + 23 + lines.Length * 19 + 10, top = y - 32 - high;
                b.Live(b.from.Balloon(140, (int)high), x - 20, top, 140, high);
                for (int i = 0; i < lines.Length; i++) b.Say(lines[i], x - 10, top + 14 + i * 19 - 1, 200, 19, 14, 0);
            }
        }

        public override void Frame(double now, float seconds)
        {
            names.Again();
            status.Show(Covered ? null : Status, 12);
            // The clock of a timed quest takes the place under the status.
            quest.Show(Covered ? null : city.Quests.Line, city.Quests.Left == null ? 48 : 104);
            scope.transform.parent.gameObject.SetActive(talk.Open);
            chat.Begin();
            if (talk.Open) chat.Draw("chat", 0, 0, 520, 156);
            var lines = city.Talk.Lines;
            for (int i = 0; i < lines.Count; i++)
            {
                var (text, color, sign) = lines[i];
                float x = 12, y = 156 - 56 - (lines.Count - 1 - i) * 19;
                if (sign >= 0)
                {
                    Write(text[..sign]);
                    x += chat.Wide(text[..sign], 16) + PhoneMark.Step(16);
                    PhoneMark.Before(chat, true, text, x, y, 0, 16, 16);
                    text = text[sign..];
                }
                Write(text);
                void Write(string words)
                {
                    // The browser presses a long line together.
                    float room = 508 - x, wide = Mathf.Max(room, chat.Wide(words, 16));
                    chat.Write(words, x + (room - wide) / 2, y, wide, 16, 16, color, 0, thick: 0.55f, shrink: false, narrow: room / wide);
                }
            }
            chat.End();
            Draw(now, seconds);
            ShowResult();
        }

        partial void Build();
        partial void Draw(double now, float seconds);

        public override void Dispose() { CloseHud(); if (root) UnityEngine.Object.Destroy(root.gameObject); }
    }
}
