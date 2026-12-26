using System;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The garage's page 车辆改装 (client/src/ui/garage-factory-*.ts, garage-upgrade-tutorial.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed partial class Workshop
        {
            void DrawFactoryBelow(Easel b)
            {
                b.Fill(0, 0, 1600, 900, 0x151e28);
                b.Art("ground", 0, 0);
                b.Art("garage_img_floterBG_1600", 0, 0);
                if (!Cube) b.Art("no-cube", 53, 648);
            }

            void DrawFactory(Easel b)
            {
                Draft();
                DrawTabs(b);
                b.From("已选车辆", 30, 132.5f, 24, 0xffffff);
                b.From(Lent ? Title : "车辆信息", 650, 174.5f, 20, 0xffffff);
                int[] scores = Lent ? shownAt.Select(at => Garage.Scores(about, build)[at]).ToArray() : null;
                for (int i = 0; i < 5; i++)
                {
                    b.From(valueNames[i], 660, 248 + i * 32, 16, 0xffffff);
                    if (Lent) b.Upto(((short)scores[i]).ToString(), 932, 248 + i * 32, 16, 0xffffff);
                }
                if (Lent)
                {
                    string rarity = about.rarity switch { 1 => "终极", 2 => "稀有", 3 => "高级", 0 or 4 => "普通", _ => null };
                    b.From((item.kartType == 1 ? "道具" : "竞速") + (rarity != null ? " / " + rarity : ""), 650, 208, 16, about.rarity is { } level && Book.rarities.TryGetValue(level, out int found) ? found : 0xffffff);
                }
                b.From("改装魔方", 30, 575, 16, 0xffffff);
                b.Art($"tutorial_{b.StateOf("改装车间 教程") + 1}@zz", 806, 559, 146, 30);
                b.Press("改装车间 教程", 806, 559, 146, 30, Explain);
                if (Cube)
                {
                    if (Lent && Book.films.TryGetValue(build.active ? "cube1" : "cube0", out var film)) b.Film(film, 110, 61, 661, 110, 110, 110, 110);
                    b.From(CubeIn, 248, 618, 14, 0xffffff);
                    b.From(CubeState, 248, 648, 14, 0xffffff);
                    for (int i = 0; i < 3; i++) b.From(AbilityIn(i), 248, 668 + i * 20, 14, 0xffffff);
                }
                else
                {
                    b.From(NoCube, 248, 619, 14, 0xffffff);
                    b.From(CubeHint, 248, 641, 14, 0xffffff);
                }
                string act = CubeStep;
                int state = b.StateOf(act, !Lent);
                b.Alpha = Lent ? 1 : 0.5f;
                b.Frame(Book.buttons["action" + new[] { "Normal", "MouseOn", "Clicked", "Disabled" }[state]], 806, 777, 144, 40);
                b.Mid(act, 878, 797, 16, 0xffffff);
                b.Alpha = 1;
                b.Press(act, 806, 777, 144, 40, Work, !Lent).title = Lent ? null : NotLent;
                Side("持有车辆", 988, !choosing, () => choosing = false);
                Side("自定义粒子效果", 1289, choosing, ShowChoice);
                if (choosing) DrawChoice(b); else DrawLent(b);
                DrawRemark(b, 815);

                void Side(string name, float x, bool on, Action pressed)
                {
                    int over = on ? 3 : b.StateOf(name);
                    b.Art("floter_btn_Tab_" + (over + 1), x, 119, 299, 34);
                    b.Mid(name, x + 149.5f, 136, 16, on ? 0x165c9f : over > 0 ? 0x1088c7 : 0x8792a7);
                    Heard.Of(b.Press(name, x, 119, 299, 34, pressed), !on, true);
                }
            }

            /// <summary>The karts that can be changed here.</summary>
            void DrawLent(Easel b)
            {
                var karts = Karts();
                string leaves = Leaves(karts, 15);
                for (int i = 0; i < 15 && leaf * 15 + i < karts.Length; i++)
                {
                    var one = karts[leaf * 15 + i];
                    string name = NameOf(Named(one));
                    float x = 988 + i % 3 * 201, y = 174 + i / 3 * 123;
                    b.Slice("img_floter_slotBox", x, y, 192, 114, new Rect(b.StateOf(name) > 0 ? 0 : 192, 0, 192, 114));
                    if (!living.Lay(b, one, x, y, 192, 114, 3, false)) b.Thing(one.category, one.itemId, x, y, 192, 114, side: 158);
                    Mark(b, one, x, y, 192);
                    if (one.itemId == kart.itemId) b.Art("img_floter_slotBoxSelected", x, y, 192, 114, new Rect(0, 0, 192, 114));
                    var card = b.Press(name, x, y, 192, 114, () => Ride(one));
                    card.title = $"{name} (#{one.itemId})";
                    Heard.Of(card, false, true);
                }
                b.Mid(leaves, 1288, 803, 14, Soft);
                Skin(b, "上一页", "garage_btn_arrowLeft_", 1229, 791, 26, 26, () => Turn(-1, 15));
                Skin(b, "下一页", "garage_btn_arrowRight_", 1321, 791, 26, 26, () => Turn(1, 15));
            }

            // ---- three abilities

            void DrawChoice(Easel b)
            {
                b.Art("thin-words", 1006, 182.75f, 270, 25);  // 选择栏位后依次选择属性和等级
                var groups = AbilityGroups;
                for (int i = 0; i < 3; i++)
                {
                    int at = i;
                    var (group, level) = draft[i];
                    float x = 1008 + i * 186;
                    int ink = Option("第" + (i + 1) + "栏", x, 217, 178, 48, seat == i, false, () => seat = at,
                        $"第{i + 1}栏 {(group == 0 ? "属性为空" : $"{GroupName(group)} {(level == 0 ? "等级未选择" : "Lv." + level)}")}");
                    Words(group == 0 ? "属性为空" : GroupName(group), x + 89, 233, 15, ink);
                    Words(level == 0 ? "—" : "Lv." + level, x + 89, 249.5f, 14, ink);
                }
                var (mine, height) = draft[seat];
                for (int i = 0; i < groups.Length; i++)
                {
                    int group = groups[i].Key;
                    bool off = GroupTaken(group);
                    float x = 1008 + i % 3 * 186, y = 277 + i / 3 * 52;
                    string name = groups[i].First().label;
                    int ink = Option(name, x, y, 178, 44, mine == group, off, () => Change((group, mine == group ? height : 0)), name);
                    Words(name, x + 89, y + 22, 16, ink);
                }
                for (int i = 1; i <= 3; i++)
                {
                    int level = i;
                    float x = 1008 + (i - 1) * 186;
                    string name = "Lv." + i;
                    bool off = !Lent || mine == 0;
                    int ink = Option(name, x, 445, 178, 48, mine > 0 && height == i, off, () => Change((mine, level)), name);
                    Words(name, x + 89, 469, 18, ink);
                }
                Words("清空当前栏", 1083, 521, 16, Option("清空当前栏", 1008, 501, 150, 40, false, !Lent || mine == 0, () => Change((0, 0)), "清空当前栏"));
                Confirm(b, "确定", 1408, 501, 150, 40, TakeDraft, !DraftReady, 18);

                // What is switched off or under the mouse has no shadow.
                void Words(string text, float x, float y, int px, int ink)
                {
                    if (ink is 0x697487 or 0x17283a) b.Mid(text, x, y, px, ink); else b.Shaded(text, x, y, px, ink, 0, ink == 0xffffff ? 0x173a5d : 0x182433);
                }

                int Option(string name, float x, float y, float wide, float high, bool on, bool off, Action pressed, string title)
                {
                    int state = b.StateOf(name, off);
                    var (ground, edge, ink) = off ? (0x171d2b, 0x252e40, 0x697487) : on ? (0x326fae, 0x62a4dc, 0xffffff) : state switch { 1 => (0x96d8f5, 0xb8e7fb, 0x17283a), 2 => (0x77c4ea, 0x8fd3f4, 0x17283a), _ => (0x222b3e, 0x33415a, 0xc5cfdb) };
                    b.Edged(x, y, wide, high, edge, ground);
                    var zone = b.Press(name, x, y, wide, high, pressed, off);
                    zone.title = title;
                    Heard.Of(zone, !on, true);
                    return ink;
                }
            }

            // ---- the window that explains the page

            void Explain()
            {
                int at = 0;
                var pages = Book.tutorial;
                var window = Cover();
                Heard.Of(window, true, true);
                void Close() => Shut();
                window.gameObject.AddComponent<HomeKeys>().Set(Close, null);
                Easel.On(window, "Tutorial", b =>
                {
                    b.Press("Shade", 0, 0, 1600, 834, null);
                    b.Fill(0, 0, 1600, 834, 0, 0.533f);
                    b.Frame("CaptionDialog", 0, 420, 233, 760, 434);
                    var picture = Garage.Art((string)pages[at][0]);
                    b.Draw(picture, 800 - picture.width / 2f, (bool)pages[at][1] ? 272 : 272 + (328 - picture.height) / 2f, picture.width, picture.height);
                    Button("上一步", "", 594, "TextButton", () => at--, at == 0);
                    Button("下一步", "下一步", 734, null, () => at++, at == pages.Length - 1);
                    Button("隐藏窗口", "隐藏窗口", 874, "DefaultFocusedButton", Close, false);
                    void Button(string name, string words, float x, string frame, Action pressed, bool off)
                    {
                        int state = b.StateOf(name, off);
                        if (frame == "DefaultFocusedButton") b.Frame(frame, state, x, 611, 132, 40);
                        b.Mid(words, x + 66, 632, 16, frame == "DefaultFocusedButton" ? 0xffffff : off ? 0x838383 : state == 1 ? 0x6a7893 : state == 2 ? 0x222934 : 0x404b5f);
                        b.Press(name, x, 611, 132, 40, pressed, off);
                    }
                }).Now();
            }
        }
    }
}
