using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>勇者组队竞速赛: who comes the other way, and red light when karts of both teams meet (brave-hud.ts, brave-signals.ts).</summary>
    sealed class BraveShow : GameShow
    {
        const float SeenWithin = 120, Above = 1.5f, FlashMs = 500, LampMs = 1000, SwapMs = 150;
        const double HitEvery = 300, TellEvery = 350;
        static Texture2D glow;
        double hitAt = double.NegativeInfinity, mateAt = double.NegativeInfinity, toldAt = double.NegativeInfinity;

        bool Active => race.State is { phase: 2, suspended: 0 } && race.Race.results is not { Length: > 0 };
        int Team(string playerId) => race.Of(playerId)?.Team ?? 0;

        internal override void Tick(double at)
        {
            if (!Active) { hitAt = mateAt = double.NegativeInfinity; return; }
            foreach (string other in race.Pushed)
            {
                if (Team(other) == 0 || Team(other) == race.Own.Team) continue;
                if (at - hitAt >= HitEvery) hitAt = at;
                if (at - toldAt < TellEvery) continue;
                toldAt = at;
                race.TellBrave(other);
            }
        }

        /// <summary>Two others of both teams met, or somebody met this player.</summary>
        internal void Heard(string first, string second)
        {
            int own = race.Own.Team;
            if (!Active || Team(first) == 0 || Team(second) == 0 || Team(first) == Team(second)) return;
            if (first == race.Link.PlayerId || second == race.Link.PlayerId) { if (race.Clock - hitAt >= HitEvery) hitAt = race.Clock; }
            else if (Team(first) == own || Team(second) == own) mateAt = race.Clock;
        }

        protected override void Show(double now, float seconds)
        {
            sheet.Begin();
            if (Active)
            {
                float width = sheet.Root.rect.width, height = sheet.Root.rect.height;
                foreach (var racer in race.Racers) if (racer.Team != race.Own.Team && !racer.finished && Kart(racer.member.playerId) is { } kart) Mark(racer, kart.position, width, height);
                float flash = Mathf.Max(0, 1 - (float)(now - hitAt) / FlashMs);
                // On a phone the light reaches beyond the safe area.
                if (flash > 0) sheet.Draw(glow ? glow : glow = Glow(), -200, 0, width + 400, height, null, flash * 0.7f);
                double lamps = now - mateAt;
                if (lamps is >= 0 and < LampMs)
                {
                    float x = width / 2, y = height * 0.12f;
                    bool left = (int)(lamps / SwapMs) % 2 == 0;
                    sheet.Fill(x - 38, y - 4, 76, 31, 0, 0.55f);
                    sheet.Fill(x - 32, y, 29, 22, left ? 0xff433a : 0x78352e);
                    sheet.Fill(x + 3, y, 29, 22, left ? 0x22497a : 0x45b6ff);
                }
            }
            sheet.End();
        }

        /// <summary>The four corners of a frame about a kart, also behind walls.</summary>
        void Mark(Racer racer, Vector3 at, float width, float height)
        {
            float distance = (at - race.Own.position).magnitude;
            if (distance > SeenWithin) return;
            var seen = race.Camera.WorldToScreenPoint(at + Vector3.up * Above);
            if (seen.z < race.Camera.nearClipPlane) return;
            RectTransformUtility.ScreenPointToLocalPointInRectangle(sheet.Root, seen, null, out var place);
            float x = Mathf.Clamp(place.x - sheet.Root.rect.xMin, 25, width - 25), y = Mathf.Clamp(sheet.Root.rect.yMax - place.y, 45, height - 50), size = 15 + (1 - distance / SeenWithin) * 11;
            const float line = 2.5f;
            int color = racer.Team == 1 ? 0xff4c45 : 0x43bcff;
            foreach (int dx in new[] { -1, 1 })
                foreach (int dy in new[] { -1, 1 })
                {
                    float cx = x + dx * size, cy = y + dy * size;
                    sheet.Fill(cx - line / 2, dy < 0 ? cy - line / 2 : cy - size / 2, line, size / 2 + line / 2, color);
                    sheet.Fill(dx < 0 ? cx + line / 2 : cx - size / 2, cy - line / 2, size / 2 - line / 2, line, color);
                }
            sheet.Write($"{Mathf.RoundToInt(distance)} m", x - 60, y + size + 2, 120, 18, 12, 0xffffff, Sheet.NoRim, 0);
        }

        /// <summary>Clear in the middle, red towards the rim.</summary>
        static Texture2D Glow()
        {
            const int wide = 160, high = 90;
            var made = new Texture2D(wide, high, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
            var pixels = new Color32[wide * high];
            for (int y = 0; y < high; y++)
                for (int x = 0; x < wide; x++)
                {
                    float away = new Vector2(x + 0.5f - wide / 2f, y + 0.5f - high / 2f).magnitude, part = Mathf.InverseLerp(high * 0.15f, wide * 0.65f, away);
                    pixels[y * wide + x] = new Color32(255, (byte)(20 * part), (byte)(10 * part), (byte)(255 * part));
                }
            made.SetPixels32(pixels);
            made.Apply(false, true);
            return made;
        }
    }
}
