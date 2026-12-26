using System;
using UnityEngine;
using UnityEngine.UI;
using static KartClient.UiKit;

namespace KartClient
{
    /// <summary>极速方程 on a phone: a page of 计时赛, before the first round with what there is to choose and to know, afterwards with the results.</summary>
    public partial class OnlinePages
    {
        FormulaCup formula = new();
        bool formulaTotal;

        async void ShowFormula()
        {
            var from = page;
            var waits = Label("正在读取极速方程…", page, Center, new Vector2(Inner / 2, 0), new Vector2(600, 60), 27, TextAnchor.MiddleCenter, Soft);
            try { await FormulaCup.Load(server.Address); }
            catch (Exception missing) { if (page == from) waits.text = missing.Message; return; }
            if (page != from) return;
            UnityEngine.Object.Destroy(waits.gameObject);
            var schedule = new (string, string)[FormulaCup.Rounds];
            for (int i = 0; i < schedule.Length; i++) schedule[i] = ($"第 {i + 1} 回合", FormulaCup.Track(i) + (i < formula.Done ? "　✓" : ""));
            SoloCard(FormulaCup.Entry(Mathf.Min(formula.Done, FormulaCup.Rounds - 1)), "三回合赛程", schedule);
            if (formula.Done == 0) FormulaSetup(); else FormulaResults();
        }

        void StartFormula() => Run(async () =>
        {
            await Awaitable.NextFrameAsync();
            menus.RaceTask(formula.Next(server.Me?.account?.nickname ?? "自己", over => { formulaTotal = formula.Complete; ShowSolo(soloTrack, "formula"); }));
        });

        void FormulaSetup()
        {
            var panel = SoloPanel(96, 124);
            Choice(panel, 10, "选择难度", Array.ConvertAll(FormulaCup.Levels, one => (one.name, FormulaCup.Levels[formula.level].name == one.name, (Action)(() => { formula.level = Array.IndexOf(FormulaCup.Levels, one); SoloAgain(); }))));
            Label(FormulaCup.Levels[formula.level].advice, panel, TopLeft, new Vector2(20, -72), new Vector2(SoloRight - 40, 40), 24, TextAnchor.MiddleLeft, Gold).Fitted();
            Label(FormulaCup.Rules, panel, TopLeft, new Vector2(20, -114), new Vector2(SoloRight - 40, 100), 24, TextAnchor.UpperLeft, Color.white).Fitted();
            float top = 224, high = page.rect.height - 96 - 124 - top - 14, step = high / 2, picture = Mathf.Min((step - 10) * 1.9f, SoloRight * 0.45f);
            for (int i = 0; i < 2; i++)
            {
                var (title, text) = FormulaCup.Lessons[i];
                var row = At("Lesson", panel, TopLeft, new Vector2(12, -top - i * step), new Vector2(SoloRight - 24, step - 10));
                Round(row, new Color(0.2f, 0.34f, 0.7f, 0.9f), new Color(0.14f, 0.24f, 0.56f, 0.9f), 8);
                var frame = At("Picture", row, TopLeft, Vector2.zero, new Vector2(picture, step - 10));
                Round(frame, new Color(0.06f, 0.1f, 0.17f), new Color(0.06f, 0.1f, 0.17f), 8);
                var image = Stretch("Image", frame).gameObject.AddComponent<RawImage>();
                (image.texture, image.raycastTarget) = (FormulaCup.Picture("tutorial" + (i + 1)), false);
                var shape = image.gameObject.AddComponent<AspectRatioFitter>();
                (shape.aspectMode, shape.aspectRatio) = (AspectRatioFitter.AspectMode.FitInParent, image.texture.width / (float)image.texture.height);
                Label(title, row, TopLeft, new Vector2(picture + 18, -8), new Vector2(SoloRight - picture - 60, 42), 28, TextAnchor.MiddleLeft, Gold, true);
                Label(text.Replace("按 Space，或点击比赛中的激进加速按钮", "点击比赛中的激进按钮"), row, TopLeft, new Vector2(picture + 18, -52), new Vector2(SoloRight - picture - 60, step - 70), 24, TextAnchor.UpperLeft, Color.white).Fitted();
            }
            SoloButtons(("开始三回合挑战", Look.Main, 360, StartFormula));
        }

        void FormulaResults()
        {
            var panel = SoloPanel(96, 124);
            var totals = formula.Totals();
            Label(formula.Summary(totals), panel, TopLeft, new Vector2(20, -8), new Vector2(SoloRight - 40, 42), 27, TextAnchor.MiddleCenter, Gold, true).Fitted();
            Choice(panel, 54, $"第 {formula.Done} 回合", ("本轮排名", !formulaTotal, () => { formulaTotal = false; SoloAgain(); }), ("累计排名", formulaTotal, () => { formulaTotal = true; SoloAgain(); }));
            const float top = 122;
            float step = (page.rect.height - 96 - 124 - top - 10) / 10, wide = (SoloRight - 36) / 2;
            var rows = formulaTotal ? totals : formula.Last;
            for (int i = 0; i < rows.Length; i++)
            {
                var one = rows[i];
                var (round, all, own) = (Array.Find(formula.Last, row => row.id == one.id), Array.Find(totals, row => row.id == one.id), one.id == 0);
                var row = At("Driver", panel, TopLeft, new Vector2(12 + i / 10 * (wide + 12), -top - i % 10 * step), new Vector2(wide, step - 4));
                Round(row, own ? new Color(1, 0.93f, 0.62f) : new Color(0.86f, 0.91f, 1), own ? new Color(1, 0.86f, 0.49f) : new Color(0.8f, 0.87f, 0.98f), 6);
                void Cell(string text, float x, float width, TextAnchor anchor, Color color) => Label(text, row, TopLeft, new Vector2(x, 0), new Vector2(width, step - 4), 23, anchor, color).Fitted();
                Cell(one.rank.ToString(), 0, 46, TextAnchor.MiddleCenter, Ink);
                Cell(one.name, 50, wide - 270, TextAnchor.MiddleLeft, Ink);
                Cell(round.Time, wide - 216, 106, TextAnchor.MiddleRight, round.ms < 0 ? new Color(0.7f, 0.2f, 0.18f) : Ink);
                Cell($"{round.points} / {all.points}", wide - 104, 94, TextAnchor.MiddleRight, Ink);
            }
            void Anew() { formula = new FormulaCup { level = formula.level }; SoloAgain(); }
            if (formula.Complete) SoloButtons(("重新挑战", Look.Main, 300, Anew));
            else SoloButtons(($"开始第 {formula.Done + 1} 回合", Look.Main, 320, StartFormula), ("结束挑战", Look.Second, 200, () => SoloSay(FormulaCup.Title, "三回合还没有比完，累计的积分会清空。", "结束挑战", Anew)));
        }
    }

    /// <summary>What the race shows of it on a phone: the round, the place and the energy at the left, the button for it by the right thumb.</summary>
    sealed class MobileFormulaDisplay : MonoBehaviour
    {
        FormulaRace race;
        TouchPad touch;
        RectTransform button, fill;
        Text round, place, status, hits, word;
        CanvasGroup cover;

        public static Action Show(RaceHud hud, FormulaRace race)
        {
            // Not in the race's own layer, which goes at the finish while the others are still under way.
            var box = At("Formula", hud.Safe, TopLeft, new Vector2(16, -160), new Vector2(430, 132));
            Round(box, new Color(0.03f, 0.08f, 0.15f, 0.78f), new Color(0.03f, 0.08f, 0.15f, 0.78f), 8);
            var show = box.gameObject.AddComponent<MobileFormulaDisplay>();
            show.Build(box, race, hud.Touch);
            return show.Remove;
        }

        void Build(RectTransform box, FormulaRace race, TouchPad touch)
        {
            (this.race, this.touch) = (race, touch);
            Text Line(Vector2 corner, float x, float y, float width, int size, TextAnchor anchor, Color color) => Label("", box, corner, new Vector2(x, y), new Vector2(width, 40), size, anchor, color, true);
            round = Line(TopLeft, 14, -4, 200, 26, TextAnchor.MiddleLeft, Color.white);
            place = Line(TopRight, -14, -4, 160, 28, TextAnchor.MiddleRight, Gold);
            var bar = At("Bar", box, TopLeft, new Vector2(14, -50), new Vector2(402, 26));
            Shape(bar, new Color(0.02f, 0.04f, 0.06f), new Color(0.1f, 0.14f, 0.2f));
            Shape(fill = At("Fill", bar, new Vector2(0, 0.5f), new Vector2(3, 0), new Vector2(0, 20)), new Color(1, 0.86f, 0.4f), new Color(1, 0.6f, 0.15f));
            status = Line(BottomLeft, 14, 6, 320, 23, TextAnchor.MiddleLeft, Color.white);
            hits = Line(BottomRight, -14, 6, 90, 23, TextAnchor.MiddleRight, Gold);
            if (!touch) return;
            button = touch.AddTap("slot", new Vector2(-600, 270), 190, race.Boost);
            cover = button.gameObject.AddComponent<CanvasGroup>();
            word = Label("", button, Center, Vector2.zero, new Vector2(150, 90), 38, TextAnchor.MiddleCenter, Gold, true).Outlined(new Color(0.05f, 0.1f, 0.2f, 0.9f), 3);
        }

        void Remove()
        {
            if (touch) touch.Drop(button);
            Destroy(gameObject);
        }

        void Update()
        {
            var now = race.Now;
            round.text = $"第 {race.Round} / 3 回合";
            place.text = $"{race.Place(0) + 1} / 20 名";
            fill.sizeDelta = new Vector2(396 * Mathf.Clamp01(now.energy), 20);
            status.text = race.Status;
            status.color = now.inPit != 0 ? new Color(0.51f, 0.96f, 0.83f) : Color.white;
            hits.text = $"撞晕 {now.hits}";
            if (!button) return;
            cover.alpha = race.Ready || now.boosting != 0 ? 1 : 0.5f;
            word.text = now.boosting != 0 ? "加速中" : race.Ready ? "激进" : $"{Mathf.FloorToInt(Mathf.Clamp01(now.energy) * 100)}%";
        }
    }
}
