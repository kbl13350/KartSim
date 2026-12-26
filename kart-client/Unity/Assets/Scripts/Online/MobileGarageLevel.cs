using System;
using System.Linq;
using UnityEngine;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>升级 of the phone's garage with its windows.</summary>
    partial class OnlinePages
    {
        sealed partial class PhoneBench
        {
            static readonly Color GlassEdge = new(0.45f, 0.65f, 1, 0.8f);

            /// <summary>A dark plate at the right half; `y` from the top of the page down.</summary>
            RectTransform Plate(string name, float y, float height)
            {
                var plate = At(name, body, TopLeft, new Vector2(left, -y), new Vector2(wide, height));
                Framed(plate, GlassEdge, GlassTop, GlassBelow, 8, 1.5f);
                return plate;
            }

            /// <summary>So many of so many, as a row of fields.</summary>
            static void Pips(Transform on, float x, float y, float width, float high, int lit, int all)
            {
                float each = (width - (all - 1) * 5) / all;
                for (int i = 0; i < all; i++)
                {
                    var pip = At("Pip", on, TopLeft, new Vector2(x + i * (each + 5), y), new Vector2(each, high));
                    if (i < lit) Round(pip, Yellow, YellowDeep, 4); else Round(pip, new Color(0.04f, 0.08f, 0.2f, 0.85f), new Color(0.04f, 0.08f, 0.2f, 0.85f), 4);
                }
            }

            void Step(Transform on, string sign, string name, Vector2 at, bool can, Action pressed) =>
                Button(on, sign, TopLeft, at, new Vector2(80, 80), On(can), 48, pressed).name = name;

            void DrawLevel()
            {
                DrawKart(about.Xun && !empty);
                DrawBelow();
                if (empty) { Nothing(NoneToRaise); return; }
                if (about.Xun) DrawXun(); else DrawPoints();
            }

            void PointsLeft(string name, int left, float y)
            {
                var text = Label(name, body, TopLeft, new Vector2(this.left, -y), new Vector2(wide, 44), 28, TextAnchor.MiddleLeft, Color.white);
                Label(left.ToString(), body, TopLeft, new Vector2(this.left + text.preferredWidth + 16, -y), new Vector2(80, 44), 34, TextAnchor.MiddleLeft, left > 0 ? Yellow : Soft);
            }

            // ---- 迅

            void DrawXun()
            {
                int free = build.Left(true);
                PointsLeft("持有强化点数", free, 94);
                for (int i = 0; i < 3; i++)
                {
                    int at = i;
                    var (id, points) = build.Skills[i];
                    var row = Plate("性能槽" + (i + 1), 142 + i * 96, 90);
                    var sign = At("更换" + (i + 1), row, TopLeft, new Vector2(5, -5), new Vector2(92, 80));
                    Clickable(Round(sign, Sky, SkyDeep, 8), () => ChooseSkill(at));
                    Pictured(sign, new Vector2(0.5f, 1), new Vector2(0, -3), new Vector2(46, 46), Garage.Art("tuningBoard_icon_" + id));
                    Label("更换", sign, Bottom, new Vector2(0, 3), new Vector2(92, 28), 21, TextAnchor.MiddleCenter, Color.white);
                    float room = wide - 110 - 184;
                    Label(SkillName(id), row, TopLeft, new Vector2(110, -8), new Vector2(room - 66, 42), 27, TextAnchor.MiddleLeft, Color.white).Fitted();
                    Label($"{points} / 5", row, TopLeft, new Vector2(110 + room - 70, -8), new Vector2(60, 42), 24, TextAnchor.MiddleRight, Gold);
                    Pips(row, 110, -56, room - 10, 18, points, 5);
                    Step(row, "−", "减少" + (i + 1), new Vector2(wide - 173, -5), points > 0, () => AddSkill(at, -1));
                    Step(row, "+", "增加" + (i + 1), new Vector2(wide - 87, -5), points < 5 && free > 0, () => AddSkill(at, 1));
                }
                for (int i = 0; i < 3; i++) Label(skillHelp[i], body, TopLeft, new Vector2(left + 4, -430 - i * 26), new Vector2(wide - 8, 26), 20, TextAnchor.MiddleLeft, Soft).Fitted();

                var plate = Plate("超负荷类型", 518, 262);
                Label("超负荷类型", plate, TopLeft, new Vector2(18, -8), new Vector2(300, 40), 27, TextAnchor.MiddleLeft, Color.white);
                var kind = ExceedKind(Exceed);
                if (kind != null) Pictured(plate, TopLeft, new Vector2(18, -54), new Vector2(84, 84), Garage.Art("icon_exceedB_" + kind.textureType));
                float bars = Mathf.Min(260, wide - 118 - 170 - 20);
                Load(plate, "超负荷加速度", 118, -52, bars, kind?.accelLevel ?? 0);
                Load(plate, "超负荷时间", 118, -96, bars, kind?.timeLevel ?? 0);
                if (kind != null && Book.words.TryGetValue("exceedDesc" + kind.id, out string words))
                {
                    var told = Label(Lines(words, true), plate, TopLeft, new Vector2(18, -142), new Vector2(wide - 36, 28), 20, TextAnchor.MiddleLeft, Soft);
                    told.Fitted();
                }
                string closed = ExceedClosed;
                float broad = Mathf.Min(320, wide - 36);
                Button(plate, "变更超负荷类型", BottomRight, new Vector2(-10, 10), new Vector2(broad, 80), On(closed == null), 30, ChooseExceed);
                if (closed != null)
                {
                    Icon("home_lock", plate, BottomLeft, new Vector2(16, 32), 34).preserveAspect = true;
                    Label(closed, plate, BottomLeft, new Vector2(56, 28), new Vector2(wide - broad - 76, 44), 22, TextAnchor.MiddleLeft, Soft).Fitted();
                }
                Row(left, wide, 18, (build.Level == 5 ? "车辆已满级" : "车辆强化", On(build.Level < 5, Look.Main), Prepare));
            }

            static void Load(Transform on, string name, float x, float y, float width, int level)
            {
                Label(name, on, TopLeft, new Vector2(x, y), new Vector2(160, 40), 24, TextAnchor.MiddleLeft, Color.white);
                Pips(on, x + 165, y - 11, width, 18, level, 3);
            }

            /// <summary>The window 性能槽N性能选择.</summary>
            void ChooseSkill(int row)
            {
                var skills = build.Skills;
                int picked = skills[row].id;
                var card = of.Window($"性能槽{row + 1}性能选择", of.Over(shade, shade), new Vector2(Mathf.Min(1180, of.page.rect.width - 40), 800));
                Heard.Of(card, false, false);
                var field = Stretch("Field", card);
                float width = card.sizeDelta.x, each = (width - 40 - 2 * 12) / 3;
                void Fill()
                {
                    foreach (Transform old in field) UnityEngine.Object.Destroy(old.gameObject);
                    for (int i = 0; i < 9; i++)
                    {
                        int id = i + 1, slot = Array.FindIndex(skills, one => one.id == id);
                        bool taken = Taken(id, row);
                        var place = At("card" + id, field, TopLeft, new Vector2(20 + i % 3 * (each + 12), -92 - i / 3 * 146), new Vector2(each, 136));
                        CardGround(place, id == picked);
                        if (!taken) Clickable(place.GetComponent<Slant>(), () => { picked = id; Fill(); });
                        var plate = At("Sign", place, TopLeft, new Vector2(12, -12), new Vector2(76, 76));
                        Round(plate, new Color(0.2f, 0.3f, 0.6f), Navy, 10);
                        Pictured(plate, Center, Vector2.zero, new Vector2(58, 58), Garage.Art("tuningBoard_icon_" + id), alpha: taken ? 0.4f : 1);
                        Label(SkillName(id), place, TopLeft, new Vector2(100, -12), new Vector2(each - 112, 76), 28, TextAnchor.MiddleLeft, taken ? Dim : Ink).Fitted();
                        if (slot >= 0) Label(taken ? "已装至其他性能槽中" : $"性能槽{slot + 1}", place, BottomLeft, new Vector2(12, 8), new Vector2(each - 24, 32), 21, TextAnchor.MiddleLeft, taken ? Red : SkyDeep).Fitted();
                    }
                    int back = Returned(row, picked);
                    Label("竞速：九选三，不可重复　本次仅更换当前性能槽　本地不消耗材料", field, TopLeft, new Vector2(24, -532), new Vector2(width - 48, 36), 22, TextAnchor.MiddleCenter, Dim).Fitted();
                    Label($"本次返还 {back} 点强化点数，确认后可用 {build.Left(true) + back} 点强化点数。\n关闭或取消不修改。", field, TopLeft, new Vector2(24, -572), new Vector2(width - 48, 76), 25, TextAnchor.MiddleCenter, Ink);
                    Button(field, "取消", BottomLeft, new Vector2(width / 2 - 330, 26), new Vector2(310, 88), Look.Second, 36, of.Close);
                    Button(field, "变更", BottomRight, new Vector2(-(width / 2 - 330), 26), new Vector2(310, 88), On(picked != skills[row].id, Look.Main), 36, () => { of.Close(); TakeSkill(row, picked); });
                }
                Fill();
            }

            /// <summary>The window 超负荷类型变更.</summary>
            void ChooseExceed() => ChooseExceed(-1);

            void ChooseExceed(int picked)
            {
                var card = of.Window("超负荷类型变更", of.Over(shade, shade), new Vector2(940, 780));
                Heard.Of(card, false, false);
                var field = Stretch("Field", card);
                var now = ExceedKind(Exceed);
                string Picture(int choice) => "icon_exceedB_" + (ExceedOf(choice)?.textureType ?? choice + 2);
                void Fill()
                {
                    foreach (Transform old in field) UnityEngine.Object.Destroy(old.gameObject);
                    Label("变更车辆　" + Title, field, TopLeft, new Vector2(30, -86), new Vector2(880, 44), 28, TextAnchor.MiddleCenter, Ink).Fitted();
                    for (int i = 0; i < exceedNames.Length; i++)
                    {
                        int choice = i;
                        var place = At("choice" + i, field, TopLeft, new Vector2(38 + i * 219, -138), new Vector2(207, 170));
                        CardGround(place, i == picked);
                        Clickable(place.GetComponent<Slant>(), () => { picked = choice; Fill(); });
                        Pictured(place, new Vector2(0.5f, 1), new Vector2(0, -10), new Vector2(104, 104), Garage.Art(Picture(i)));
                        Label(exceedNames[i], place, Bottom, new Vector2(0, 8), new Vector2(190, 44), 32, TextAnchor.MiddleCenter, Ink);
                    }
                    if (picked < 0) Label("请选择超负荷类型", field, TopLeft, new Vector2(30, -400), new Vector2(880, 60), 32, TextAnchor.MiddleCenter, Dim);
                    else
                    {
                        var then = ExceedOf(picked);
                        void Side(string name, float x, string picture, GarageExceed kind)
                        {
                            var plate = At(name, field, TopLeft, new Vector2(x, -324), new Vector2(400, 260));
                            Round(plate, new Color(0.2f, 0.3f, 0.6f), Navy, 10);
                            Pictured(plate, new Vector2(0.5f, 1), new Vector2(0, -8), new Vector2(96, 96), Garage.Art(picture));
                            Label(name, plate, new Vector2(0.5f, 1), new Vector2(0, -108), new Vector2(380, 38), 26, TextAnchor.MiddleCenter, Color.white);
                            for (int i = 0; i < 2; i++)
                            {
                                float y = -154 - i * 48;
                                string line = i == 0 ? "超负荷加速度" : "超负荷时间";
                                if (kind != null) { Load(plate, line, 18, y, 195, i == 0 ? kind.accelLevel : kind.timeLevel); continue; }
                                Label(line, plate, TopLeft, new Vector2(18, y), new Vector2(160, 40), 24, TextAnchor.MiddleLeft, Color.white);
                                Pictured(plate, TopLeft, new Vector2(262, y), new Vector2(38, 38), Garage.Art("icon_exceedS_random"));
                            }
                        }
                        Side("当前类型", 38, now == null ? "" : "icon_exceedB_" + now.textureType, now ?? new GarageExceed());
                        Side("变更类型", 502, Picture(picked), then);
                        Label("→", field, TopLeft, new Vector2(438, -410), new Vector2(64, 60), 44, TextAnchor.MiddleCenter, SkyDeep);
                    }
                    Button(field, "取消", BottomLeft, new Vector2(140, 34), new Vector2(310, 88), Look.Second, 36, of.Close);
                    Button(field, "确定", BottomRight, new Vector2(-140, 34), new Vector2(310, 88), On(picked >= 0, Look.Main), 36, async () =>
                    {
                        if (await Sure("变更超负荷类型", ExceedQuestion(picked))) TakeExceed(picked); else if (Shown && !of.dialog) ChooseExceed(picked);
                    });
                }
                Fill();
            }

            /// <summary>Asks and waits, silently as on the computer; also what does not fit in a small window.</summary>
            async Awaitable<bool> Sure(string title, string words)
            {
                bool agreed = false;
                string text = Lines(words);
                int lines = text.Split('\n').Sum(line => Mathf.Max(1, Mathf.CeilToInt(line.Length * 30f / 700)));
                var card = of.Window(title, of.Over(shade, shade, false), new Vector2(780, Mathf.Min(860, 250 + Mathf.Max(4, lines) * 37)));
                Heard.Of(card, false, false);
                var told = Label(text, card, TopLeft, new Vector2(35, -86), new Vector2(710, card.sizeDelta.y - 216), 30, TextAnchor.MiddleCenter, Ink);
                told.Fitted();
                told.supportRichText = false;
                Push(card, "确定", BottomRight, new Vector2(-60, 30), new Vector2(310, 88), Look.Main, 36, () => { agreed = true; of.Close(); });
                Push(card, "取消", BottomLeft, new Vector2(60, 30), new Vector2(310, 88), Look.Second, 36, of.Close);
                while (card) await Awaitable.NextFrameAsync();
                return agreed;
            }

            // ---- the older karts

            void DrawPoints()
            {
                int free = build.Left(false);
                PointsLeft("可使用强化点", free, 94);
                for (int i = 0; i < 4; i++)
                {
                    int at = i;
                    var row = Plate(pointNames[i], 142 + i * 96, 90);
                    Label(pointNames[i], row, TopLeft, new Vector2(16, -8), new Vector2(160, 42), 27, TextAnchor.MiddleLeft, Color.white);
                    float room = wide - 184 - 16;
                    Label(build.points[i].ToString(), row, TopLeft, new Vector2(16 + room - 90, -8), new Vector2(80, 42), 30, TextAnchor.MiddleRight, Gold);
                    Pips(row, 16, -56, room - 10, 18, build.points[i], MostPoints);
                    Step(row, "−", "减少" + pointNames[i], new Vector2(wide - 173, -5), build.points[i] > 0, () => AddPoint(at, -1));
                    Step(row, "+", "增加" + pointNames[i], new Vector2(wide - 87, -5), build.points[i] < MostPoints && free > 0, () => AddPoint(at, 1));
                }
                var plate = Plate("强化属性", 532, 250);
                float web = Mathf.Min(360, wide * 0.56f);
                DrawWeb(plate, web / 2 + 6, -125);
                var told = Told;
                float x = web + 24, broad = wide - x - 14;
                Label("特殊属性", plate, TopLeft, new Vector2(x, -10), new Vector2(broad, 36), 25, TextAnchor.MiddleLeft, Gold);
                if (told.Length == 0) Broken(Label(NoAbilities, plate, TopLeft, new Vector2(x, -52), new Vector2(broad, 90), 22, TextAnchor.UpperLeft, Soft));
                for (int i = 0; i < told.Length; i++)
                {
                    Label(Book.told[told[i]][0], plate, TopLeft, new Vector2(x, -48 - i * 64), new Vector2(broad, 32), 23, TextAnchor.MiddleLeft, Color.white).Fitted();
                    Label(Book.told[told[i]][1], plate, TopLeft, new Vector2(x, -78 - i * 64), new Vector2(broad, 28), 19, TextAnchor.MiddleLeft, Soft).Fitted();
                }
                Row(left, wide, 18, ("重置强化点", On(build.points.Any(point => point != 0)), ResetPoints), (build.Level == 5 ? "车辆已满级" : "车辆升级", On(build.Level < 5, Look.Main), () => Raise(false)));
            }

            static void Broken(UnityEngine.UI.Text text) => text.horizontalOverflow = HorizontalWrapMode.Wrap;

            void DrawWeb(RectTransform on, float x, float y)
            {
                if (Web() is not { } web) return;
                const float size = 176, reach = size * WebReach * 1.2f;
                var picture = At("Web", on, TopLeft, new Vector2(x - size / 2, y + size / 2), new Vector2(size, size)).gameObject.AddComponent<UnityEngine.UI.RawImage>();
                (picture.texture, picture.raycastTarget) = (web, false);
                for (int i = 0; i < 8; i++)
                {
                    var way = Corner(i);
                    float at = y - way.y * reach;
                    for (int j = 0; j < corners[i].Length; j++)
                    {
                        float line = at - (j - (corners[i].Length - 1) / 2f) * 22;
                        bool before = way.x < 0;
                        Label(corners[i][j], on, TopLeft, new Vector2(x + way.x * reach - (before ? 100 : 0), line + 12), new Vector2(100, 24), 19, before ? TextAnchor.MiddleRight : TextAnchor.MiddleLeft, Color.white);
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
                var card = of.Window("车辆强化", of.Over(shade, shade), new Vector2(Mathf.Min(1500, of.page.rect.width - 40), 820));
                float side = Mathf.Min(520, card.sizeDelta.x * 0.44f);
                Action marks = null;
                RectTransform info = null;
                void Fill()
                {
                    if (info) UnityEngine.Object.Destroy(info.gameObject);
                    info = At("Info", card, TopLeft, new Vector2(20, -84), new Vector2(side, 724));
                    var made = picked.itemId == kart.itemId ? build : server.Build(picked.itemId);
                    int level = made.Level, to = level == 5 || full ? 5 : level + 1;
                    var show = At("强化车辆", info, TopLeft, Vector2.zero, new Vector2(side, 176));
                    Framed(show, Pale, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
                    ItemPicture.Show(show, Center, new Vector2(0, -16), new Vector2(side - 20, 126), picked.category, picked.itemId, "kart");
                    Label(NameOf(Named(picked)), show, new Vector2(0.5f, 1), new Vector2(0, -4), new Vector2(side - 20, 38), 26, TextAnchor.MiddleCenter, Color.white).Fitted();
                    var lines = new[] { ("车辆等级", level + "级", to + "级", ""), ("性能槽数量", SkillSlots(level).ToString(), SkillSlots(to).ToString(), More(SkillSlots(to) - SkillSlots(level))), ("强化点数", SkillPoints(level).ToString(), SkillPoints(to).ToString(), More(SkillPoints(to) - SkillPoints(level))) };
                    static string More(int by) => by > 0 ? $" <color=#2f9e35>(+{by})</color>" : "";
                    for (int i = 0; i < lines.Length; i++)
                    {
                        var (name, before, after, more) = lines[i];
                        float y = -186 - i * 46;
                        Label(name, info, TopLeft, new Vector2(6, y), new Vector2(150, 44), 25, TextAnchor.MiddleLeft, Dim);
                        Label(before, info, TopLeft, new Vector2(156, y), new Vector2(90, 44), 29, TextAnchor.MiddleCenter, Ink);
                        Label("→", info, TopLeft, new Vector2(246, y), new Vector2(40, 44), 26, TextAnchor.MiddleCenter, SkyDeep);
                        Label(after + more, info, TopLeft, new Vector2(294, y), new Vector2(side - 294, 44), 29, TextAnchor.MiddleLeft, SkyDeep);
                    }
                    float half = (side - 10) / 2;
                    foreach (var (name, x, on) in new[] { ("逐级强化", 0f, !full), ("一键升满", half + 10, full) })
                        Push(info, name, TopLeft, new Vector2(x, -330), new Vector2(half, 80), on ? Look.Main : Look.Second, 31, () => { if (on) return; full = !full; Fill(); });
                    string[] told = { full ? AllLevels : EachLevel, RaisedAtOnce, RaiseSafe, RaiseMost.Replace("，性能槽", "，\n性能槽") };
                    for (int i = 0; i < told.Length; i++) Broken(Label(told[i], info, TopLeft, new Vector2(6, -420 - i * 32), new Vector2(side - 12, 60), 20, TextAnchor.UpperLeft, i == 0 ? Ink : Dim));
                    Button(info, "开始升级", BottomLeft, new Vector2(0, 12), new Vector2(side, 92), On(level < 5, Look.Main), 38, () =>
                    {
                        of.Close();
                        if (picked.itemId == kart.itemId) Raise(full); else Ride(picked, () => Raise(full));
                    });
                }
                var field = Stretch("Field", card);
                (field.offsetMin, field.offsetMax) = (new Vector2(side + 36, 12), new Vector2(0, -84));
                Label($"持有车辆： {all.Length}辆", field, TopLeft, new Vector2(4, 0), new Vector2(400, 40), 25, TextAnchor.MiddleLeft, Dim);
                of.Grid(all.Length, "暂无车辆", 42, 196, (place, i) =>
                {
                    var one = all[i];
                    var shape = ItemCard(place, Named(one), 8, NameOf(Named(one)));
                    var chosen = At("Chosen", place, BottomLeft, Vector2.zero, new Vector2(place.sizeDelta.x, 12));
                    Round(chosen, Yellow, YellowDeep, 5);
                    void Mark() { if (chosen) chosen.gameObject.SetActive(one == picked); }
                    marks += Mark;
                    Mark();
                    Clickable(shape, () => { picked = one; marks(); Fill(); });
                    if (LevelOf(one) is > 0 and var level) Raise(place, one, level);
                }, 0, 196, field);
                Fill();
            }

            RectTransform result;
            /// <summary>One level up, or to the top; what came of it is kept and shown.</summary>
            void Raise(bool full)
            {
                int before = build.Level, free = build.Left(about.Xun);
                var next = Higher(full);
                bool xun = about.Xun;
                int level = next.level;
                Keep(next, Improved);
                if (!Shown) return;
                var card = result = of.Window("升级结果", of.Over(shade, shade, false), new Vector2(780, 640));
                var show = At("Show", card, new Vector2(0.5f, 1), new Vector2(0, -90), new Vector2(420, 230));
                Framed(show, YellowDeep, new Color(0.35f, 0.58f, 0.98f), new Color(0.18f, 0.26f, 0.6f), 8);
                ItemPicture.Show(show, Center, Vector2.zero, new Vector2(390, 210), kart.category, kart.itemId, "kart");
                Label(Title, card, new Vector2(0.5f, 1), new Vector2(0, -328), new Vector2(720, 48), 34, TextAnchor.MiddleCenter, Ink).Fitted();
                var lines = xun ? new[] { $"等级 Lv.{before} → Lv.{level}", $"性能槽数量 {SkillSlots(before)} → {SkillSlots(level)}", $"强化点数 {SkillPoints(before)} → {SkillPoints(level)}" } : new[] { $"等级 Lv.{before} → Lv.{level}", $"可用强化点 {free} → {next.Left(false)}" };
                for (int i = 0; i < lines.Length; i++) Label(lines[i], card, new Vector2(0.5f, 1), new Vector2(0, -382 - i * 42), new Vector2(720, 40), 28, TextAnchor.MiddleCenter, i == 0 ? SkyDeep : Ink);
                Push(card, "确认", Bottom, new Vector2(0, 28), new Vector2(310, 88), Look.Main, 36, of.Close);
            }
        }
    }
}
