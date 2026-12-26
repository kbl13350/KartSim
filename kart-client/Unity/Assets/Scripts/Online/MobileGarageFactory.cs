using System;
using System.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>车辆改装 of the phone's garage: the cube, and the three abilities in it.</summary>
    partial class OnlinePages
    {
        sealed partial class PhoneBench
        {
            void DrawFactory()
            {
                Draft();
                DrawKart(Lent);
                DrawBelow();
                if (!Lent) { DrawLent(); return; }
                float half = (wide - Gap) / 2;
                foreach (var (name, x, on, pressed) in new (string, float, bool, Action)[] { ("改装魔方", 0, !choosing, () => choosing = false), ("自定义粒子效果", half + Gap, choosing, ShowChoice) })
                    Push(body, name, TopLeft, new Vector2(left + x, -96), new Vector2(half, 80), on ? Look.Main : Look.Second, 30, () => { pressed(); if (!of.dialog) Again(); });
                if (choosing) DrawChoice(); else DrawCube();
            }

            /// <summary>The karts that can be changed here, while another one is driven.</summary>
            void DrawLent()
            {
                Label(Parted(NotLent), body, TopLeft, new Vector2(left, -96), new Vector2(wide, 70), 24, TextAnchor.MiddleLeft, Color.white);
                var karts = Karts();
                Label("持有车辆", body, TopLeft, new Vector2(left, -170), new Vector2(wide, 40), 28, TextAnchor.MiddleLeft, Gold);
                Grid(karts.Length, 214, 0, 226, 200, (place, i) =>
                {
                    var one = karts[i];
                    var shape = ItemCard(place, Named(one), 42, NameOf(Named(one)));
                    Heard.Of(place, false, true);
                    Clickable(shape, () => Ride(one));
                    if (LevelOf(one) is > 0 and var level) Raise(place, one, level);
                    Tag(place, Content.Kart(one.itemId) == null ? "还不能用" : one.expiresAt > 0 ? Remaining(one.expiresAt) : "永久");
                });
            }

            void DrawCube()
            {
                var plate = Plate("改装魔方", 188, 590);
                if (!Cube)
                {
                    Label(NoCube, plate, new Vector2(0.5f, 1), new Vector2(0, -210), new Vector2(wide - 40, 50), 34, TextAnchor.MiddleCenter, Color.white);
                    Label(CubeHint.Replace("强化", "\n强化"), plate, new Vector2(0.5f, 1), new Vector2(0, -270), new Vector2(wide - 60, 90), 25, TextAnchor.UpperCenter, Soft);
                }
                else
                {
                    if (Book.films.TryGetValue(build.active ? "cube1" : "cube0", out var film)) FilmShow.Of(plate, new Vector2(0.5f, 1), new Vector2(0, -24), new Vector2(220, 220), film, 110, 110);
                    Label($"{CubeIn}　<color=#{(build.active ? "82ff1f" : "ffd245")}>{CubeState}</color>", plate, new Vector2(0.5f, 1), new Vector2(0, -252), new Vector2(wide - 40, 46), 30, TextAnchor.MiddleCenter, Color.white);
                    for (int i = 0; i < 3; i++)
                    {
                        var line = At("第" + (i + 1) + "栏", plate, new Vector2(0.5f, 1), new Vector2(0, -316 - i * 74), new Vector2(Mathf.Min(560, wide - 40), 66));
                        Round(line, new Color(0.04f, 0.08f, 0.2f, 0.7f), new Color(0.04f, 0.08f, 0.2f, 0.7f), 8);
                        Label($"第{i + 1}栏", line, TopLeft, new Vector2(20, 0), new Vector2(100, 66), 25, TextAnchor.MiddleLeft, Gold);
                        Label(AbilityIn(i), line, TopLeft, new Vector2(120, 0), new Vector2(line.sizeDelta.x - 140, 66), 28, TextAnchor.MiddleLeft, build.abilities[i] == 0 ? Soft : Color.white).Fitted();
                    }
                }
                Row(left, wide, 18, ("改装车间 教程", Look.Second, () => Explain(0)), (CubeStep, Look.Main, () => { Work(); if (!of.dialog) Again(); }));
            }

            // ---- three abilities

            void DrawChoice()
            {
                float third = (wide - 2 * Gap) / 3;
                void Option(string name, string words, int column, float y, float height, bool on, bool off, Action pressed)
                {
                    var button = Button(body, words, TopLeft, new Vector2(left + column * (third + Gap), -y), new Vector2(third, height), off ? Look.Off : on ? Look.Main : Look.Second, 1, () => { pressed(); Again(); });
                    button.name = name;
                    var text = button.GetComponentInChildren<UnityEngine.UI.Text>();
                    text.fontSize = words.Contains('\n') ? 25 : 28;
                    text.rectTransform.sizeDelta = new Vector2(third - 12, height);
                    text.Fitted();
                }
                for (int i = 0; i < 3; i++)
                {
                    int at = i;
                    var (group, level) = draft[i];
                    Option($"第{i + 1}栏", $"{(group == 0 ? "属性为空" : GroupName(group))}\n{(level == 0 ? "—" : "Lv." + level)}", i, 188, 92, seat == i, false, () => seat = at);
                }
                Label("选择栏位后依次选择属性和等级", body, TopLeft, new Vector2(left, -284), new Vector2(wide, 36), 23, TextAnchor.MiddleLeft, Soft);
                var (mine, height) = draft[seat];
                var groups = AbilityGroups;
                for (int i = 0; i < groups.Length; i++)
                {
                    int group = groups[i].Key;
                    Option(GroupName(group), GroupName(group), i % 3, 324 + i / 3 * 90, 80, mine == group, GroupTaken(group), () => Change((group, mine == group ? height : 0)));
                }
                float below = 324 + (groups.Length + 2) / 3 * 90 + 6;
                for (int i = 1; i <= 3; i++) { int level = i; Option("Lv." + i, "Lv." + i, i - 1, below, 80, mine > 0 && height == i, mine == 0, () => Change((mine, level))); }
                Row(left, wide, 18, ("清空当前栏", On(mine != 0), () => { Change((0, 0)); Again(); }), ("确定", On(DraftReady, Look.Main), TakeDraft));
            }

            // ---- the window that explains the page

            void Explain(int at)
            {
                var pages = Book.tutorial;
                float width = Mathf.Min(1360, of.page.rect.width - 40), height = Mathf.Min(610, (width - 40) * 328 / 746);
                var card = of.Window($"改装车间 教程　{at + 1} / {pages.Length}", of.Over(shade, shade), new Vector2(width, height + 84 + 124));
                Pictured(card, new Vector2(0.5f, 1), new Vector2(0, -86), new Vector2(width - 40, height), Garage.Art((string)pages[at][0]));
                float each = Mathf.Min(300, (width - 80) / 3);
                Button(card, "上一步", Bottom, new Vector2(-each - 14, 18), new Vector2(each, 88), On(at > 0), 34, () => Explain(at - 1));
                Button(card, "下一步", Bottom, new Vector2(0, 18), new Vector2(each, 88), On(at < pages.Length - 1, Look.Main), 34, () => Explain(at + 1));
                Button(card, "隐藏窗口", Bottom, new Vector2(each + 14, 18), new Vector2(each, 88), Look.Second, 34, of.Close);
            }
        }
    }
}
