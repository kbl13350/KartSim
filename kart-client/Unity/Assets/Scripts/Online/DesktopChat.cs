using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;

namespace KartClient
{
    sealed partial class DesktopPages
    {
        /// <summary>聊天, the window with the two open channels (client/src/menus/global-chat.ts).</summary>
        sealed class ChatWindow
        {
            const string Title = "聊天";
            const float X = 1150, Y = 553, Wide = 450, High = 277, Line = 18;
            const int Px = 13;
            static readonly Rect Area = new(1166, 599, 378, 192);

            readonly DesktopPages of;
            readonly Messenger talks;
            readonly WebNode tree = Social["chat"];
            readonly Dictionary<string, int> back = new() { ["all"] = 0, ["club"] = 0 };
            string channel = "all", draft = "";
            bool open;
            int seen = -1;
            RectTransform window;
            Easel board;
            InputField say;

            public ChatWindow(DesktopPages of, Messenger talks) { (this.of, this.talks) = (of, talks); talks.Listen(); }

            public ChatWindow Gone() { if (window) UnityEngine.Object.Destroy(window.gameObject); return null; }
            public void Toggle(RectTransform on) { open = !open; if (!open) { Gone(); return; } Place(on); window.SetAsLastSibling(); say.ActivateInputField(); }

            public void Place(RectTransform on)
            {
                if (window) Gone();
                if (!open) return;
                window = WebUi.Box(Title, on, 0, 0, 1600, 900);
                board = Board(window, "Window", Draw);
                board.rolled = (_, pixels) => { back[channel] = Mathf.Max(0, back[channel] - (int)Mathf.Sign(pixels) * Mathf.Max(1, Mathf.RoundToInt(Mathf.Abs(pixels) / 60))); board.Again(); };
                say = of.Written(window, "请输入聊天内容", WebWindows.Find(tree, "input").at, Messenger.MostLetters, 0xffffff, 4, text => { draft = text; board.Again(); });
                say.text = draft;
                say.onSubmit.AddListener(_ => Send());
                board.Now();
            }

            public void Tick()
            {
                if (!window) return;
                if (talks.Turn != seen) { seen = talks.Turn; board.Again(); }
                if (!say.isFocused) { if (!Writing) return; }
                else typedAt = Time.frameCount;
                if (Keyboard.current is not { } keys || !say.isFocused && keys.escapeKey.wasPressedThisFrame == false) return;
                if (keys.tabKey.wasPressedThisFrame) Switch(channel == "all" ? "club" : "all");
                if (keys.escapeKey.wasPressedThisFrame) { HomeKeys.Take(); Toggle(null); }
            }

            void Switch(string to) { channel = to; board.Again(); say.ActivateInputField(); }

            void Send()
            {
                string text = draft.Trim();
                if (text != "" && talks.Call(channel, text)) { say.text = ""; back[channel] = 0; }
                say.ActivateInputField();
            }

            void Draw(Easel b)
            {
                b.Press("≡Window", X, Y, Wide, High, null);
                b.Tree(tree, new Easel.Hooks
                {
                    common = true,
                    button = name => name switch
                    {
                        "help" => (() => talks.Shouted(channel, "按 Enter 发送，Tab 切换全部聊天 / 俱乐部聊天，每条最多30字。刷屏将被禁言10秒。"), false, false, "帮助"), "close" => (() => Toggle(null), false, false, "隐藏"),
                        "clearList" => (() => { (channel == "all" ? talks.all : talks.club).Clear(); back[channel] = 0; }, false, false, "删除聊天记录"), _ => null,
                    },
                    after = (name, at) =>
                    {
                        if (name == "chatInGame") b.Fill(at.x, at.y, at.width, at.height, 0, 120 / 255f);
                        if (name == "tabAll") Tab(b, at, "all", "全部聊天");
                        if (name == "tabClub") Tab(b, at, "club", "俱乐部聊天");
                    },
                });
                Lines(b);
                if (draft == "") b.From("请输入聊天内容", 1174, 814, 14, 0x757575);
            }

            void Tab(Easel b, Rect at, string name, string words)
            {
                b.Mid(words, at.center.x, at.center.y + 1, 14, channel == name ? 0xffffff : 0x96a0b4);
                if (channel == name) b.Fill(at.x + 8, at.yMax - 2, at.width - 16, 2, 0xaad2ff);
                b.Press(words, at.x, at.y, at.width, at.height, () => Switch(name));
            }

            /// <summary>The newest at the bottom, turned back by whole rows.</summary>
            void Lines(Easel b)
            {
                var rows = new List<(string name, string text, int nameInk, int ink)>();
                foreach (var one in channel == "all" ? talks.all : talks.club)
                {
                    string name = one.from == null ? "" : one.from + "：";
                    int ink = one.from == null ? 0xffd666 : one.own ? 0xffec96 : 0xffffff, nameInk = one.own ? 0xffc85a : 0x78c8ff;
                    var lines = b.Lines(name + one.text, Px, Area.width);
                    for (int i = 0; i < lines.Count; i++) rows.Add(i == 0 && lines[i].StartsWith(name) ? (name, lines[i][name.Length..], nameInk, ink) : ("", lines[i], 0, ink));
                }
                int fit = (int)(Area.height / Line), most = Mathf.Max(0, rows.Count - fit), end = rows.Count - (back[channel] = Mathf.Min(back[channel], most));
                var shown = rows.Take(end).Skip(end - fit).ToArray();
                float y = Area.yMax - shown.Length * Line + Px * 0.55f;
                foreach (var (name, text, nameInk, ink) in shown)
                {
                    if (name != "") b.From(name, Area.x, y, Px, nameInk, 0, 0.9f);
                    b.From(text, Area.x + b.Wide(name, Px), y, Px, ink, 0, 0.9f);
                    y += Line;
                }
                if (most == 0) return;
                float high = Mathf.Max(12, Area.height * fit / rows.Count);
                b.Fill(Area.xMax + 6, Area.y + (Area.height - high) * (1 - back[channel] / (float)most), 4, high, 0xaad2ff, 0.45f);
            }
        }
    }
}
