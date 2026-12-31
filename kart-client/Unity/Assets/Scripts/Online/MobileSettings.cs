using System;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    public partial class OnlinePages
    {
        static void TogglePet()
        {
            PlayerPrefs.SetInt(RiderWear.PetKey, (RiderWear.PetInRace ^= true) ? 1 : 0);
            PlayerPrefs.Save();
        }

        void ShowPhoneSettings()
        {
            var screen = Begin("设置", home);
            var panel = At("Options", screen, Center, Vector2.zero, new Vector2(1080, 612));
            var drive = Menus.Sheet(panel, "操作", TopLeft, Vector2.zero, new Vector2(360, 612));
            Label("转向方式", drive, TopLeft, new Vector2(28, -76), new Vector2(304, 52), 26, TextAnchor.MiddleLeft, Dim).Fitted();
            void Steering(string name, bool wheel, float y)
            {
                bool chosen = TouchPad.WheelEnabled == wheel;
                Push(drive, name, TopLeft, new Vector2(26, y), new Vector2(308, 82), chosen ? Look.Main : Look.Second, 30, () =>
                {
                    if (chosen) return;
                    TouchPad.WheelEnabled = wheel;
                    ShowPhoneSettings();
                });
            }
            Steering("左右按键", false, -140);
            Steering("方向盘", true, -238);
            Push(drive, "自定义按键", TopLeft, new Vector2(26, -362), new Vector2(308, 86), Look.Second, 30, () => menus.ShowTouchLayout(ShowPhoneSettings));
            Label("拖动调整位置，选中后可缩放", drive, TopLeft, new Vector2(30, -454), new Vector2(300, 122), 24, TextAnchor.MiddleCenter, Dim).Fitted();

            var sound = Menus.Sheet(panel, "声音", TopRight, Vector2.zero, new Vector2(700, 292));
            Volumes(sound, -76);
            string song = Music.PhoneChoice;
            Label("大厅音乐", sound, TopLeft, new Vector2(36, -176), new Vector2(156, 80), 27, TextAnchor.MiddleLeft, Dim).Fitted();
            Push(sound, song == "" ? "默认音乐" : song, TopLeft, new Vector2(196, -176), new Vector2(468, 80), Look.Second, 29,
                ShowPhoneMusic).GetComponentInChildren<Text>().Fitted();

            var display = Menus.Sheet(panel, "显示选项", BottomRight, Vector2.zero, new Vector2(700, 300));
            Label("语言", display, TopLeft, new Vector2(36, -78), new Vector2(150, 72), 26, TextAnchor.MiddleLeft, Dim);
            PhoneLanguages(display, TopLeft, new Vector2(180, -78), ShowPhoneSettings);
            Push(display, $"局内显示自己的飞行宠物：{(RiderWear.PetInRace ? "开" : "关")}", TopLeft,
                new Vector2(36, -184), new Vector2(628, 80), Look.Second, 29, () => { TogglePet(); ShowPhoneSettings(); });
        }

        void ShowPhoneMusic()
        {
            const int size = 12;
            var all = Content.SongChoices.ToArray();
            string selected = Music.PhoneChoice;
            int index = Math.Max(0, Array.IndexOf(all, selected)) / size;
            void Cancel() { Music.Ready(); ShowPhoneSettings(); }
            var screen = Begin("大厅音乐", Cancel);
            var sheet = Menus.Sheet(screen, null, Center, Vector2.zero, new Vector2(1090, 704));
            var filter = Field(sheet, TopLeft, new Vector2(32, -24), new Vector2(474, 74), "搜索曲名", limit: 60);
            var current = Label("", sheet, TopRight, new Vector2(-36, -24), new Vector2(514, 74), 30, TextAnchor.MiddleRight, Ink).Fitted();
            var rows = At("Songs", sheet, TopLeft, new Vector2(32, -119), new Vector2(1026, 456));
            void Choose(string song)
            {
                selected = song;
                Music.PreviewPhone(song);
                Draw();
            }
            void Draw()
            {
                foreach (Transform old in rows) { old.gameObject.SetActive(false); UnityEngine.Object.Destroy(old.gameObject); }
                current.text = selected == "" ? "默认音乐" : selected;
                string query = filter.text.Trim();
                var matches = query == "" ? all : all.Where(s => s.IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0
                    || GameLanguage.Translate(s).IndexOf(query, StringComparison.OrdinalIgnoreCase) >= 0).ToArray();
                int count = Math.Max(1, (matches.Length + size - 1) / size);
                int start = index * size;
                for (int i = 0; i < size && start + i < matches.Length; i++)
                {
                    string title = matches[start + i];
                    Push(rows, title, TopLeft, new Vector2(i % 3 * 348, -(i / 3) * 90), new Vector2(330, 76),
                        title == selected ? Look.Main : Look.Second, 26, () => Choose(title)).GetComponentInChildren<Text>().Fitted();
                }
                if (matches.Length == 0) Label("没有找到歌曲", rows, Center, Vector2.zero, new Vector2(800, 74), 29, TextAnchor.MiddleCenter, Dim);
                Label($"{index + 1} / {count}", rows, Bottom, Vector2.zero, new Vector2(260, 72), 30, TextAnchor.MiddleCenter, Ink);
                if (count <= 1) return;
                Push(rows, "上一页", BottomLeft, Vector2.zero, new Vector2(240, 72), Look.Second, 28, () => { index = (index + count - 1) % count; Draw(); });
                Push(rows, "下一页", BottomRight, Vector2.zero, new Vector2(240, 72), Look.Second, 28, () => { index = (index + 1) % count; Draw(); });
            }
            filter.onValueChanged.AddListener(_ => { index = 0; Draw(); });
            Draw();
            Push(sheet, "默认音乐", BottomLeft, new Vector2(32, 25), new Vector2(276, 80), Look.Second, 29, () => Choose(""));
            Label("点选试听", sheet, Bottom, new Vector2(0, 25), new Vector2(350, 80), 26, TextAnchor.MiddleCenter, Dim).Fitted();
            Push(sheet, "保存", BottomRight, new Vector2(-32, 25), new Vector2(276, 80), Look.Main, 32, () => { Music.PhoneChoice = selected; Cancel(); });
        }
    }
}
