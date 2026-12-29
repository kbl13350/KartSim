using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// 队伍随机分配!, which every racer sees before the loading screen when the room deals its teams by chance (race.randomTeam):
    /// a band in both colours, two karts rushing in, the words between them. The web client's random-team-art.ts, on computers and phones.
    /// </summary>
    public sealed class RandomTeams : MonoBehaviour
    {
        const float LastsMs = 2600, High = 180, Top = 330, Round = 28;
        Sheet sheet;
        RectTransform field;
        float begun;
        Action done;

        /// <summary>Shows it over everything under `parent` (a whole canvas) and calls back when it is over. Destroying it ends it early.</summary>
        public static RandomTeams Show(Transform parent, Action done)
        {
            var field = UiKit.Stretch("RandomTeams", parent);
            var notice = field.gameObject.AddComponent<RandomTeams>();
            (notice.field, notice.sheet, notice.done, notice.begun) = (field, new Sheet("Band", field), done, Time.unscaledTime);
            notice.sheet.Root.SetParent(field, false);
            notice.Update();
            return notice;
        }

        void OnDestroy() => done?.Invoke();

        static float Out(float value) => 1 - Mathf.Pow(1 - Mathf.Clamp01(value), 3);

        void Update()
        {
            float p = (Time.unscaledTime - begun) * 1000 / LastsMs;
            if (p >= 1) { var then = done; done = null; Destroy(gameObject); then?.Invoke(); return; }
            float alpha = Mathf.Min(Out(p / 0.1f), 1 - Mathf.Clamp01((p - 0.85f) / 0.15f));
            float width = field.rect.width, more = Mathf.Max(0, width - 1600) / 2, middle = width / 2, top = Top + (field.rect.height - 900) / 2, ground = top + High * 0.86f;
            sheet.Begin();
            sheet.Alpha = alpha;
            // The ground as wide as the screen: its chequers come again every 28 pixels.
            float ends = Mathf.Ceil(more / Round) * Round;
            for (float at = 0; at < ends; at += 560)
            {
                float part = Mathf.Min(560, ends - at);
                sheet.Draw("random/band", middle - 800 - at - part, top, part, High, new Rect(0, 0, part, High));
                sheet.Draw("random/band", middle + 800 + at, top, part, High, new Rect(1040, 0, part, High));
            }
            sheet.Draw("random/band", middle - 800, top, 1600, High);
            float rush = Out((p - 0.06f) / 0.28f), blue = Mathf.Lerp(-160, middle - 300, rush), red = Mathf.Lerp(width + 160, middle + 300, rush);
            float dust = Mathf.Clamp01((p - 0.2f) / 0.2f) * (1 - Mathf.Clamp01((p - 0.55f) / 0.3f));
            Dust(blue - 60, ground - 12, -1, dust);
            Dust(red + 60, ground - 12, 1, dust);
            sheet.Draw("random/blue", blue - 75, ground - 92, 150, 100);
            sheet.Draw("random/red", red - 75, ground - 92, 150, 100);
            float shown = Mathf.Clamp01((p - 0.1f) / 0.1f), grow = 1 + 0.4f * (1 - Out((p - 0.12f) / 0.18f));
            if (GameLanguage.Index == 0) sheet.Draw(RaceArt.Picture("random/title"), middle - 200, top + High / 2 - 80, 400, 160, null, shown, grow: grow);
            else
            {
                sheet.Draw(RaceArt.Picture("random/title"), middle - 200, top + 10, 400, 90, new Rect(0, 0, 800, 180), shown, grow: grow);
                sheet.Write("队伍随机分配!", middle - 200, top + 96, 400, 64, Mathf.RoundToInt(38 * grow), 0xffffff, 0x142038, 0, shown, 2);
            }
            sheet.End();
        }

        static readonly Vector3[] Puffs = { new(18, -8, 14), new(40, -14, 18), new(66, -6, 11) };

        void Dust(float x, float y, int way, float strength)
        {
            foreach (var puff in Puffs)
            {
                float half = puff.z * (0.6f + 0.4f * strength) * 20 / 18;
                sheet.Draw("random/dust", x + way * puff.x - half, y + puff.y - half, half * 2, half * 2, null, 0.55f * strength);
            }
        }
    }
}
