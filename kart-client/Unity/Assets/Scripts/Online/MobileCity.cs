using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>卡丁城 on the phone, in the look of the mobile game's race.</summary>
    sealed partial class MobileCity : CityFace
    {
        readonly RaceHud hud;
        readonly RectTransform root, status, sayButton, scopeButton;
        readonly Text line, scope;
        readonly RoomHeads names;
        /// <summary>What stands beside the buttons, and what belongs to places in the picture: that covers the whole screen, with its rounded corners.</summary>
        readonly Sheet sheet, signs;

        public MobileCity(City city) : base(city)
        {
            hud = RaceHud.Current;
            hud.SetKind(true, false);
            names = RoomHeads.On(hud.Under);
            signs = new Sheet(Stretch("Signs", hud.Under));
            root = Stretch("City", hud.Layer);
            sheet = new Sheet(Stretch("News", root));
            status = At("Status", root, new Vector2(0.5f, 1), new Vector2(0, -10), new Vector2(100, 40));
            Round(status, new Color(0.04f, 0.08f, 0.16f, 0.6f), new Color(0.04f, 0.08f, 0.16f, 0.6f), 20).raycastTarget = false;
            line = Label("", status, Center, Vector2.zero, new Vector2(100, 40), 23, TextAnchor.MiddleCenter, Color.white);
            sayButton = Push(root, "聊天", TopLeft, new Vector2(20, -96), new Vector2(110, 50), Look.Second, 25, () => talk.Begin());
            var field = Field(root, TopLeft, new Vector2(140, -94), new Vector2(440, 54), "说点什么", limit: 60);
            scopeButton = Push(root, "", TopLeft, new Vector2(20, -96), new Vector2(110, 50), Look.Main, 25, () => { Step(1); field.ActivateInputField(); });
            scope = scopeButton.GetComponentInChildren<Text>();
            talk = RaceTalk.Create(field, root.gameObject, () => !city.Busy, Say);
            void Step(int by)
            {
                city.Talk.Channel = (city.Talk.Channel + by) % CityTalk.Channels.Length;
                scope.text = CityTalk.Channels[city.Talk.Channel].label;
                ((Text)field.placeholder).text = CityTalk.Channels[city.Talk.Channel].hint;
            }
            Step(0);
            Build();
        }

        public override void Pause() => city.Menu();

        public override void Frame(double now, float seconds)
        {
            names.Place(city.Heads().Select(head => (head.name, head.words, head.at, head.phone)));
            if (line.text != Status)
            {
                line.text = Status;
                status.sizeDelta = line.rectTransform.sizeDelta = new Vector2(line.preferredWidth + 40, 40);
            }
            if (status.gameObject.activeSelf == Covered) status.gameObject.SetActive(!Covered);
            Show(sayButton, !talk.Open && !Covered);
            Show(scopeButton, talk.Open);
            sheet.Begin();
            signs.Begin();
            float y = 156;
            // Under what reaches this far from the middle.
            foreach (var plate in new[] { questPlate, offer })
                if (plate.gameObject.activeSelf && root.rect.width / 2 - plate.sizeDelta.x / 2 < 604) y = Mathf.Max(y, plate.sizeDelta.y - plate.anchoredPosition.y + 8);
            foreach (var one in city.Talk.Lines)
                for (int from = 0, to; from < one.text.Length; from = to, y += 30)
                {
                    float x = 29, sign = from == 0 && one.sign >= 0 ? PhoneMark.Step(21) : 0;
                    for (to = one.text.Length; to > from + 1 && sheet.Wide(one.text[from..to], 21) + sign > 560; to--) { }
                    sheet.Fill(20, y, sheet.Wide(one.text[from..to], 21) + sign + 18, 28, 0x0d1826, 0.45f);
                    if (sign > 0)
                    {
                        sheet.Write(one.text[..one.sign], x, y, 604, 28, 21, one.color, 0x0d1826, thick: 1.5f);
                        x += sheet.Wide(one.text[..one.sign], 21) + sign;
                        PhoneMark.Before(sheet, true, one.text, x, y, 0, 28, 21);
                        from = one.sign;
                    }
                    sheet.Write(one.text[from..to], x, y, 604, 28, 21, one.color, 0x0d1826, thick: 1.5f);
                }
            Draw(now, seconds);
            sheet.End();
            signs.End();
            ShowResult();
        }

        static void Show(RectTransform rect, bool on) { if (rect.gameObject.activeSelf != on) rect.gameObject.SetActive(on); }

        partial void Build();
        partial void Draw(double now, float seconds);

        public override void Dispose()
        {
            hud.SetKind(false, false);
            CloseHud();
            foreach (var one in new Component[] { root, names, signs.Root }) if (one) UnityEngine.Object.Destroy(one.gameObject);
        }
    }
}
