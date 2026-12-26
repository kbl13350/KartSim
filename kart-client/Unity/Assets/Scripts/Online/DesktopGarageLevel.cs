using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;

namespace KartClient
{
    /// <summary>The garage's page 升级 with its windows (client/src/ui/garage-progression-*.ts, garage-upgrade-*.ts, garage-skill-dialog.ts, garage-exceed-dialog.ts).</summary>
    sealed partial class DesktopPages
    {
        sealed partial class Workshop
        {
            void DrawLevelBelow(Easel b)
            {
                b.Fill(0, 0, 1600, 900, 0x151e28);
                b.Art("ground", 0, 0);
                b.Art("garage_img_tuningBG_1600", 0, 0);
                if (about.Xun && !empty)
                {
                    b.Art("tuning_rightBg_2", 980, 110);
                    b.Art("garage_img_baseBG_2_1600", 0, 0);
                    DrawValuesBelow(b);
                    return;
                }
                b.Art("tuning_kartInfoBG_1600", 1234, 117);
                b.Art("garage_img_textCarType" + (item.kartType == 1 ? 1 : 2), 20, 155);
            }

            void DrawLevel(Easel b)
            {
                DrawTabs(b);
                if (empty)
                {
                    DrawHead(b);
                    if (!Practice) b.Say(NoneToRaise, 22, 210, 700, 40, 20, 0xffffff, rim: 0x2a374d);
                    DrawKarts(b);
                    return;
                }
                DrawHead(b, about.Xun ? build.Level : 0);
                bool full = build.Level == 5;
                string raise = full ? "车辆已满级" : $"车辆升至 Lv.{build.Next(about, false)}（本地测试）";
                if (about.Xun)
                {
                    DrawValues(b);
                    DrawSlots(b, false);
                    DrawFunctions(b);
                    Skin(b, "车辆强化", "tuning_btn_levelUp2_", 607, 569, 216, 64, Prepare, off: full, title: raise);
                    DrawSkills(b);
                    DrawExceed(b);
                }
                else
                {
                    Skin(b, "车辆升级", "tuning_btn_levelUp_", 575, 571, 280, 78, () => Raise(false), off: full, end: "@zz", title: raise);
                    DrawPoints(b);
                }
                DrawKarts(b);
            }

            // ---- 迅

            void DrawSkills(Easel b)
            {
                b.beat = Time.unscaledTime - added.Max() < 0.6f ? 0.033f : 0.08f;
                b.Mid("性能强化", 1262, 130, 16, 0xffffff);
                for (int i = 0; i < 3; i++) b.From(skillHelp[i], 996, 164 + i * 17.5f, 14, 0xacb3c2);
                b.From("持有强化点数", 1006, 252, 16, 0xffffff);
                int left = build.Left(true);
                b.Art(left > 0 ? "tuning_pointTextBg" : "tuning_pointTextBg_none", 1114, 244);
                b.Mid(left.ToString(), 1137, 254, 16, 0xffffff);
                for (int i = 0; i < 3; i++)
                {
                    int at = i, y = 275 + i * 66;
                    var (id, points) = build.Skills[i];
                    b.Art("tuning_performslot_speed", 996, y, 54, 54);
                    b.Art("tuningBoard_icon_" + id, 1000, y + 4, 46, 46);
                    b.From(b.Short(SkillName(id), 16, 126), 1068, y + 26, 16, 0xffffff);
                    b.Art("tuning_progressbar_0" + points, 1202, y + 19);
                    if (Book.films.TryGetValue("point", out var glint)) b.Once(glint, 100, 1180 + (points - 1) * 48, y + 7, 100, 40, Time.unscaledTime - added[i]);
                    Skin(b, "更换" + (at + 1), "tuning_changePerformBtn_", 1026, y + 27, 34, 34, () => ChooseSkill(at), title: $"更换第{at + 1}栏技能");
                    b.From($"{points} / 5", 1498, y + 22, 16, 0xffffff);
                    Skin(b, "增加" + (at + 1), "tuning2_addPoint_", 1548, y + 9, 34, 34, () => AddSkill(at, 1), off: points == 5 || left == 0, title: $"增加第{at + 1}栏强化点");
                    Skin(b, "减少" + (at + 1), "tuning2_subtractPoint_", 1458, y + 9, 34, 34, () => AddSkill(at, -1), off: points == 0, title: $"减少第{at + 1}栏强化点");
                }
            }

            /// <summary>When each of them was given its last point: a light goes round it then.</summary>
            readonly float[] added = { -9, -9, -9 };
            protected override void Pointed(int at, bool up) => added[at] = up ? Time.unscaledTime : -9;

            void DrawExceed(Easel b)
            {
                b.Mid("超负荷类型", 1260, 487, 16, 0xffffff);
                b.From("现在类型", 1006, 523, 16, 0xffffff);
                b.From("超负荷加速度", 1067, 558, 16, 0xffffff);
                b.From("超负荷时间", 1067, 588, 16, 0xffffff);
                b.Art("tuning_Exceedslot", 1000, 549, 52, 52);
                if (ExceedKind(Exceed) is { } kind)
                {
                    b.Art("icon_exceedM_" + kind.textureType, 1000, 549, 52, 52);
                    b.Art("tuning_exceedProgressbar_0" + kind.accelLevel, 1185, 553, 158, 14);
                    b.Art("tuning_exceedProgressbar_0" + kind.timeLevel, 1185, 585, 158, 14);
                    if (Book.words.TryGetValue("exceedDesc" + kind.id, out string text)) b.Rich(text, 1000, 611, 600, 20, 14, 0xcad2dc, -1, true);
                }
                string closed = ExceedClosed;
                Skin(b, "变更超负荷类型", "tuning_btn_changeExceed_", 1404, 554, 146, 42, ChooseExceed, off: closed != null, title: "变更超负荷类型");
                if (closed == null) return;
                float x = item.kartType == 1 ? 1408 : build.Level < 5 && !Book.exceedUnable.Contains(kart.itemId) ? 1412 : 1401;
                b.Art("tuning_icon_lock", x, 533, 22, 22);
                b.From(closed, x + 22, 540, 14, 0x7b828d);
            }

            /// <summary>The window 性能槽N性能选择.</summary>
            void ChooseSkill(int row)
            {
                var skills = build.Skills;
                int picked = skills[row].id;
                bool Taken(int id) => this.Taken(id, row);
                var window = Cover();
                Heard.Of(window, false, false);
                Hold(false);
                void Close() { Shut(); Hold(true); }
                window.gameObject.AddComponent<HomeKeys>();
                of.WindowFocus(window, "card" + picked, Close);
                Easel board = null;
                void Change()
                {
                    Close();
                    TakeSkill(row, picked);
                }
                (int id, string part) Card(string name) => Regex.Match(name, @"^card(\d)(?::(.+))?$") is { Success: true } match ? (match.Groups[1].Value[0] - '0', match.Groups[2].Value) : (0, null);
                var hooks = new Easel.Hooks
                {
                    visible = (name, _) =>
                    {
                        var (id, part) = Card(name);
                        return part switch
                        {
                            "selectPerform_1" => !Taken(id) && (picked == id || board.Find("card" + id)?.Lit > 0),
                            "selectPerform_2" => picked == id,
                            "noneSkill_2" or "alreadyUse" => Taken(id),
                            "curSkillSlotTag" => skills.Any(one => one.id == id),
                            "skillName" => !Taken(id),
                            _ => null,
                        };
                    },
                    picture = name => Card(name) is (var id, "curSkillSlotTag") ? "tuning_slotNum_0" + (Array.FindIndex(skills, one => one.id == id) + 1) : null,
                    label = name =>
                    {
                        var (id, part) = Card(name);
                        return part switch
                        {
                            "skillName" => SkillName(id),
                            "alreadyUse" => "已装至其他性能槽中",
                            _ => name switch { "guide1" => "竞速：九选三，不可重复", "guide2" => "本次仅更换当前性能槽", "guide3" => "本地不消耗材料", "okButton" => "变更", "skillTuningCaption" or "helpDesc" => "", _ => null },
                        };
                    },
                    zone = (name, tab) => tab.button.interactable &= name != "speedTab",
                    button = name => Card(name) is (> 0 and var id, "") ? (() => picked = id, Taken(id), false, null) : name switch
                    {
                        "speedTab" => (null, false, true, "竞速"),
                        "okButton" => (Change, picked == skills[row].id, false, "变更"),
                        "cancelButton" => (Close, false, false, "取消"),
                        "closeButton" => (Close, false, false, "关闭"),
                        _ => null,
                    },
                    after = (name, at) =>
                    {
                        if (name == "skillTuningCaption") board.Rich($"[color:255 22 225 255]性能槽{row + 1}[/color]性能选择", at.x, at.y - 1, at.width, at.height, 20, 0xffffff, 0, true, 0x032640);
                        if (name != "helpDesc") return;
                        int back = Returned(row, picked);
                        board.Rich($"本次返还 [color:255 62 255 14]{back}[/color] 点强化点数，确认后可用 [color:255 62 255 14]{build.Left(true) + back}[/color] 点强化点数。|关闭或取消不修改。", at.x, at.y - 4, at.width, at.height, 14, 0xb3c3e4, -1, false);
                    },
                };
                board = Easel.On(window, "Skills", b => { board = b; b.Press("Shade", 0, 0, 1600, 900, null); b.Tree(Book.trees["skill"], hooks); });
                board.Now();
            }

            /// <summary>The window 超负荷类型变更.</summary>
            void ChooseExceed()
            {
                int picked = -1;
                bool asking = false;
                var window = Cover();
                Heard.Of(window, false, false);
                Hold(false);
                void Close() { of.Shut(); Hold(true); }
                window.gameObject.AddComponent<HomeKeys>();
                var focus = of.WindowFocus(window, "取消", Close, heard: () => !asking);
                Easel board = null;
                var now = ExceedKind(Exceed);
                int Texture(int choice) => ExceedOf(choice)?.textureType ?? choice + 2;
                void Sure()
                {
                    asking = true;
                    board.Again();
                    Question("变更超负荷类型", ExceedQuestion(picked), () =>
                    {
                        Close();
                        TakeExceed(picked);
                    }, () => { asking = false; board.Again(); focus.Give("取消"); }, window, 0);
                }
                (string part, int number) Named(string name) => Regex.Match(name, @"^([A-Za-z]+)(\d+)$") is { Success: true } match ? (match.Groups[1].Value, int.Parse(match.Groups[2].Value)) : (name, -1);
                var hooks = new Easel.Hooks
                {
                    visible = (name, _) =>
                    {
                        var (part, number) = Named(name);
                        var then = ExceedOf(picked);
                        return part switch
                        {
                            "choiceHover" => picked == number || board.Find("choice" + number)?.Lit > 0,
                            "choiceEffect" => picked == number,
                            "currentType" => number == now?.textureType,
                            "newType" => picked >= 0 && number == Texture(picked),
                            "accelCurrent" => number == (now?.accelLevel ?? 0),
                            "timeCurrent" => number == (now?.timeLevel ?? 0),
                            "accelNew" => number == (then?.accelLevel ?? 0),
                            "timeNew" => number == (then?.timeLevel ?? 0),
                            "choosePrompt" => picked < 0,
                            "compare" => picked >= 0,
                            "accelRandom" or "timeRandom" => picked == AnyExceed,
                            _ => null,
                        };
                    },
                    label = name => Named(name) is ("choiceName", var number) ? exceedNames[number] : name == "kartName" ? Title : null,
                    button = name => Named(name) is ("choice", >= 0 and var number) ? (() => picked = number, false, false, null) : name switch
                    {
                        "okButton" => (Sure, picked < 0 || asking, false, "确定"),
                        "cancelButton" => (Close, asking, false, "取消"),
                        "closeButton" => (Close, asking, false, "关闭"),
                        _ => null,
                    },
                };
                board = Easel.On(window, "Exceed", b => { board = b; b.Press("Shade", 0, 0, 1600, 900, null); b.Tree(Book.trees["exceed"], hooks); });
                board.Now();
            }

            // ---- the older karts

            /// <summary>Which of its kept abilities the kart tells of, and whether the list of them is open.</summary>
            int told = -1;
            bool listed;

            void DrawPoints(Easel b)
            {
                DrawRadar(b);
                b.From("可使用强化点", 1274, 463.5f, 20, 0xffffff, 0x2a374d, 0.8f);
                int left = build.Left(false);
                b.From(left.ToString(), 1514, 463.5f, 20, 0xffffff, 0x2a374d, 0.8f);
                for (int i = 0; i < 4; i++)
                {
                    int at = i, y = 497 + i * 30;
                    b.From(pointNames[i], 1254, y + 10, 16, 0xa8b7c3);
                    b.From(build.points[i].ToString(), 1459, y + 10, 16, 0xffffff);
                    Skin(b, "增加" + pointNames[i], "tuning_addPoint_", 1558, y, 22, 22, () => AddPoint(at, 1), off: build.points[i] == MostPoints || left == 0, title: $"增加{pointNames[i]}强化点");
                    Skin(b, "减少" + pointNames[i], "tuning_subtractPoint_", 1532, y, 22, 22, () => AddPoint(at, -1), off: build.points[i] == 0, title: $"减少{pointNames[i]}强化点");
                }
                Plain(b, "重置强化点", 1254, 134, ResetPoints, build.points.All(point => point == 0));
                Plain(b, "适用", 1396, 184, null, true);

                var able = Told;
                if (able.Length == 0) (told, listed) = (-1, false); else if (!able.Contains(told) && told != 0) told = able[0];
                b.Frame(Book.buttons[able.Length == 0 ? "ComboBox/Disabled" : "ComboBox/Normal"], 24, 301, 436, 24);
                if (able.Length == 0) return;
                if (told > 0) { b.From(Book.told[told][0], 27, 198, 16, 0xffffff); b.From(Book.told[told][1], 27, 218, 16, 0xffffff); }
                b.From(told > 0 ? Book.told[told][0] : NoAbilities, 32, 313, 13, 0);
                b.Press("特殊属性", 24, 301, 436, 24, () => listed = !listed);
                if (!listed) return;
                b.Press("Beside", 0, 0, 1600, 834, () => listed = false);
                b.Edged(24, 325, 436, 22 * able.Length + 24, 0x767676, 0xffffff);
                for (int i = 0; i <= able.Length; i++)
                {
                    int id = i == 0 ? 0 : able[i - 1];
                    string name = i == 0 ? NoAbilities : Book.told[id][0];
                    bool over = b.StateOf(name) > 0;
                    if (over) b.Fill(25, 326 + i * 22, 434, 22, 0x1967d2);
                    b.From(name, 32, 337 + i * 22, 13, over ? 0xffffff : 0);
                    Heard.Of(b.Press(name, 25, 326 + i * 22, 434, 22, () => (told, listed) = (id, false)), false, false);
                }
            }

            static readonly string[] states = { "Normal", "MouseOn", "Clicked", "Disabled" };

            /// <summary>A grey button under the points.</summary>
            static void Plain(Easel b, string name, float x, float width, Action pressed, bool off)
            {
                int state = b.StateOf(name, off);
                b.Frame(Book.buttons["DefaultAlphaStaticButton/" + states[state]], x, 616, width, 38);
                b.Mid(name, x + width / 2, 635, 14, off ? 0x8190a5 : state == 1 ? Over : 0xffffff, alpha: off ? 0.45f : 1);
                b.Press(name, x, 616, width, 38, pressed, off).title = name;
            }

            void DrawRadar(Easel b)
            {
                if (Web() is not { } web) return;
                const float cx = 1417, cy = 272, reach = 224 * WebReach * 1.25f;
                b.Draw(web, cx - 112, cy - 112, 224, 224);
                for (int i = 0; i < 8; i++)
                {
                    var way = Corner(i);
                    float x = cx + way.x * reach, y = cy - 1.2f + way.y * reach;
                    for (int j = 0; j < corners[i].Length; j++)
                    {
                        float at = y + (j - (corners[i].Length - 1) / 2f) * 20;
                        if (x < cx) b.Upto(corners[i][j], x, at, 15, 0xffffff, 0, 0.5f); else b.From(corners[i][j], x, at, 15, 0xffffff, 0, 0.5f);
                    }
                }
            }

            // ---- going up by a level

            /// <summary>The window 车辆强化: which kart of 迅, and by one level or to the top.</summary>
            void Prepare()
            {
                bool full = false;
                var all = Xuns();
                var picked = Array.Find(all, one => one.itemId == kart.itemId) ?? all[0];
                int leaf = Array.IndexOf(all, picked) / 16, leaves = (all.Length + 15) / 16;
                var window = Cover();
                Hold(false);
                void Close() { Shut(); Hold(true); }
                var now = new FocusOn { name = "关闭" };
                var focus = WebFocus.Add(window, now, () => Places(window, GarageRim));
                window.gameObject.AddComponent<HomeKeys>().Set(Close, () => focus.Press());
                // Everything is made anew after a choice, and the focus begins anew.
                Action Then(Action act) => () => { act(); (now.name, now.shown) = ("关闭", WebFocus.byKey); };
                Heard.Of(window, true, true);
                of.loose = true;
                Easel board = null;
                var alive = window.gameObject.AddComponent<LiveCards>();
                (alive.address, alive.changed) = (server.Address, () => { if (board) board.Again(); });
                board = Easel.On(window, "Prepare", b =>
                {
                    alive.Begin();
                    var made = picked.itemId == kart.itemId ? build : server.Build(picked.itemId);
                    int level = made.Level, to = level == 5 ? 5 : full ? 5 : level + 1;
                    b.Press("Shade", 0, 0, 1600, 834, null);
                    b.Fill(0, 0, 1600, 834, 0, 0.6f);
                    b.Art("prepare", 178, 56);
                    if (!alive.Lay(b, picked, 330, 146, 230, 180, shadow: false)) b.Thing(picked.category, picked.itemId, 330, 146, 230, 180);
                    b.Mid("车辆强化", 800, 75, 22, Soft);
                    b.Mid("×", 1399, 74, 30, 0xffffff);
                    b.Press("关闭", 1384, 59, 30, 30, Close);
                    b.Mid("强化车辆", 447, 128, 14, 0xc6e9fb);
                    var lines = b.Lines(NameOf(Named(picked)), 16, 200);
                    for (int i = 0; i < lines.Count; i++) b.Mid(lines[i].TrimEnd(), 450, 155.5f + (i - (lines.Count - 1) / 2f) * 24.5f, 16, 0xffffff, 0x2a374d);
                    b.Mid($"{level}级", 330, 326, 24, 0xb3c3e4);
                    b.Mid($"{to}级", 560, 326, 24, 0xb3c3e4);
                    void Row(string name, float y, int before, int after)
                    {
                        b.From(name, 297, name == "强化点数" ? y - 18 : y - 20, 14, 0xffffff);
                        b.Mid(before.ToString(), 330, y, 24, 0x7caeff);
                        string more = after > before ? $"(+{after - before})" : "";
                        float wide = b.Wide(after.ToString(), 24), whole = wide + (more == "" ? 0 : 7 + b.Wide(more, 22));
                        b.From(after.ToString(), 560 - whole / 2, y, 24, 0x7caeff);
                        b.From(more, 567 - whole / 2 + wide, y, 22, 0x65ff24);
                    }
                    Row("性能槽数量", 406, SkillSlots(level), SkillSlots(to));
                    Row("强化点数", 471, SkillPoints(level), SkillPoints(to));
                    b.Mid("强化方式", 445.5f, 549.5f, 17, 0x26384d);
                    b.Fill(210, 568, 471, 1, 0x8495a8);
                    void Way(string name, float x, bool on, Action act)
                    {
                        bool near = b.StateOf(name) > 0;
                        b.Edged(x, 581, 156, 38, near ? 0x83bce1 : on ? 0x70b9ec : 0x71859b, near ? 0xb9dcf1 : on ? 0x287cc4 : 0xe4e9ee);
                        b.Mid(name, x + 78, 600, 16, on ? 0xffffff : 0x26384d);
                        Heard.Of(b.Press(name, x, 581, 156, 38, Then(act)), !on, true);
                    }
                    Way("逐级强化", 284.5f, !full, () => full = false);
                    Way("一键升满", 450.5f, full, () => full = true);
                    b.Edged(210, 634, 471, 79, 0xb5bec8, 0xffffff);
                    b.From(full ? AllLevels : EachLevel, 223, 657, 14, Navy);
                    b.From(RaisedAtOnce, 223, 682, 14, Navy);

                    b.From("强化车辆", 738, 123, 16, 0xffffff);
                    b.Upto($"持有车辆： {all.Length}辆", 1396, 123, 16, 0xcfddf0);
                    void Page(string name, float x, int by)
                    {
                        bool off = leaf + by < 0 || leaf + by >= leaves;
                        int state = b.StateOf(name, off);
                        b.Edged(x, 638, 270, 24, new[] { 0x778ca0, 0xb1c2d7, 0x5f7080, 0xa2a2a2 }[state], new[] { 0xf7fafd, 0xffffff, 0xc6c8ca, 0xfbfbfb }[state]);
                        b.Draw(Pointer, x + 130, 643, 10, 14, turn: by < 0 ? 0 : 180, tint: off ? 0x7d7d7d : 0x2a3750);
                        b.Press(name, x, 638, 270, 24, Then(() => leaf += by), off);
                    }
                    Page("上一页", 720, -1);
                    Page("下一页", 1132, 1);
                    b.Mid($"{leaf + 1} / {leaves}", 1061, 648, 16, Navy);
                    b.From(RaiseSafe, 747, 687, 14, Navy);
                    b.From(RaiseMost, 747, 711, 14, Navy);
                    Skin(b, "开始升级", "tuninglevel_btnStart_", 666, 751, 262, 76, () =>
                    {
                        Close();
                        if (picked.itemId == kart.itemId) Raise(full);
                        else Ride(picked, () => Raise(full));
                    }, off: level == 5);
                    // Tab comes to the cards last.
                    for (int i = 0; i < 16 && leaf * 16 + i < all.Length; i++)
                    {
                        var one = all[leaf * 16 + i];
                        float x = 720 + i % 4 * 172, y = 145 + i / 4 * 122;
                        b.Art("prepare-card", x, y);
                        if (!alive.Lay(b, one, x, y, 166, 118, shadow: false)) b.Thing(one.category, one.itemId, x, y, 166, 118);
                        if (one == picked) b.Art("prepare-chosen", x, y);
                        Heard.Of(b.Press(NameOf(Named(one)), x, y, 166, 118, Then(() => picked = one)), one != picked, true);
                    }
                    alive.End();
                }, true, 0, 0, 1600, 834).Now();
            }

            static Texture2D pointer;
            /// <summary>A small triangle that points to the left.</summary>
            static Texture2D Pointer
            {
                get
                {
                    if (pointer) return pointer;
                    pointer = new Texture2D(20, 28, TextureFormat.RGBA32, true) { wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Trilinear };
                    for (int y = 0; y < 28; y++)
                        for (int x = 0; x < 20; x++) pointer.SetPixel(x, y, new Color(1, 1, 1, Mathf.Clamp01((x + 0.5f) * 0.7f - Mathf.Abs(y + 0.5f - 14) + 0.5f)));
                    pointer.Apply(true, true);
                    return pointer;
                }
            }

            /// <summary>The page keeps the look of before until the result of a raise is closed.</summary>
            protected override void Freeze(bool on)
            {
                if (on) { Hold(false); front.Now(); }
                below.enabled = front.enabled = !on;
            }

            /// <summary>One level up, or to the top; what came of it is kept and shown.</summary>
            void Raise(bool full)
            {
                int before = build.Level, left = build.Left(about.Xun);
                var next = Higher(full);
                var window = Cover();
                if (front.enabled) Freeze(true);
                Keep(next, Improved);
                void Close() { Shut(); Hold(true); Freeze(false); }
                window.gameObject.AddComponent<HomeKeys>().Set(() => { }, Close);
                bool xun = about.Xun;
                int level = next.level;
                Heard.Of(window, true, true);
                of.loose = true;
                Easel.On(window, "Result", b =>
                {
                    b.Press("Shade", 0, 0, 1600, 834, null);
                    b.Fill(0, 0, 1600, 834, 0, 0.6f);
                    if (xun)
                    {
                        b.Close = true;
                        b.Art("upgraded", 0, 0);
                        b.Thing(kart.category, kart.itemId, 490, 325, 250, 250);
                        float wide = Mathf.Min(256, b.Wide(Title, 24));
                        b.Shaded(Title, 750, 414, 24, 0xffffff, shade: 0x4e3719);
                        if (wide == 256) b.Art("upgraded", 1006, 389, 594, 50, new Rect(1006, 389, 594, 50));  // a longer name is cut off
                        b.Art("tuning_mark_" + level, 758 + wide, 396, 36, 36);
                        b.From("性能槽数量", 772, 464, 16, 0xffffff);
                        b.From("强化点数", 772, 488, 16, 0xffffff);
                        b.Mid(SkillSlots(before).ToString(), 907, 463, 20, 0xffffff);
                        b.Mid(SkillSlots(level).ToString(), 1050, 463, 20, 0xffffff);
                        b.Mid(SkillPoints(before).ToString(), 907, 487, 20, 0xffffff);
                        b.Mid(SkillPoints(level).ToString(), 1050, 487, 20, 0xffffff);
                        Confirm(b, "确认", 734, 559, 132, 42, Close);
                        return;
                    }
                    b.Art("classic-upgraded", 460, 186);
                    b.Mid("升级结果", 800, 210, 20, 0xffffff);
                    b.Art("classic-sign", 715, 256);
                    b.Art("classic-level", 977, 249);
                    b.Art("classic-digits", 1089, 256, 32, 40, new Rect(level * 32, 0, 32, 40));
                    b.Mid(Title, 800, 516, 20, 0xffffff);
                    b.Mid($"等级 Lv.{before} → Lv.{level}", 800, 571, 16, 0xffffff);
                    b.Mid($"可用强化点 {left} → {next.Left(false)}", 800, 597, 16, 0xffffff);
                    Confirm(b, "确认", 727, 648, 146, 46, Close);
                }).Now();
                if (!xun && stand) stand.Again(window, 650, 245, 300, 300);
            }

            /// <summary>The web client's own blue button.</summary>
            static void Confirm(Easel b, string name, float x, float y, float width, float height, Action pressed, bool off = false, int px = 16)
            {
                int state = b.StateOf(name, off);
                float light = state == 1 ? 1.08f : state == 2 ? 0.88f : 1;
                int Lit(int color) => Mathf.Min(255, (int)((color >> 16) * light)) << 16 | Mathf.Min(255, (int)((color >> 8 & 255) * light)) << 8 | Mathf.Min(255, (int)((color & 255) * light));
                var (edge, top, foot) = off ? (0x777d82, 0x989c9f, 0x85898d) : (0x7bb9ed, 0x3d91e1, 0x2172c4);
                for (int i = 0; i < (int)height - 2; i++)
                {
                    float at = i / (height - 3), under = i == 0 ? 0 : i + 1;
                    int Mix(int shift) => (int)Mathf.Lerp(top >> shift & 255, foot >> shift & 255, at) << shift;
                    b.Fill(x, y + under, width, height - under, Lit(Mix(16) | Mix(8) | Mix(0)));  // down to the foot, or what lies behind shows between two rows
                }
                b.Ring(x, y, width, height, 1, Lit(edge));
                b.Mid(name, x + width / 2, y + height / 2, px, off ? 0xdcdcdc : state == 2 ? 0x182b48 : 0xffffff);
                b.Press(name, x, y, width, height, pressed, off);
            }
        }
    }
}
