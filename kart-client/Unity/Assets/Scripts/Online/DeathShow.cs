using System;
using UnityEngine;

namespace KartClient
{
    /// <summary>死斗模式: both teams' points, the own life, how it ends (deathmatch-hud.ts).</summary>
    sealed class DeathShow : GameShow
    {
        const int Red = 0xff665f, Blue = 0x58baff, Pale = 0x9fe9ff;
        const double ResultMs = 12000;
        Action back;
        double shownAt;

        internal override bool Course => false;

        protected override void Show(double now, float seconds)
        {
            var arena = Rules?.arena;
            if (arena == null) return;
            if (back != null && now - shownAt >= ResultMs) { Leave(); return; }
            foreach (var (racer, view) in race.Karts) if (racer.view) Faded(racer, view);
            var me = arena.players[race.Link.PlayerId];
            double at = now + race.ServerAhead, left = arena.limitMs;
            // As the web client counts: more than the limit before the start, and on after the last fall.
            if (race.Race.startAt is { } start) left = Math.Max(0, start + arena.limitMs - at);
            float w = sheet.Root.rect.width, h = sheet.Root.rect.height, cx = w / 2;
            bool over = arena.reason != null;
            sheet.Begin();
            Panel(cx - 290, 12, 580, 118);
            Say("蓝队", cx - 205, 40, 18, Blue);
            Say("红队", cx + 205, 40, 18, Red);
            Score("blue", arena.blue, cx - 145);
            Score("red", arena.red, cx + 145);
            Say(":", cx, 68, 32);
            int whole = (int)Math.Ceiling(left / 1000);
            Say($"{whole / 60:00}:{whole % 60:00}", cx, 103, 25);
            Say($"率先获得 {arena.target} 分获胜", cx, 151, 18);
            // On a phone above the steering keys.
            float low = Web ? h : h - 230, side = Web ? 18 : 150;
            Panel(side, low - 204, 286, 76);
            Say(race.Own.Team == 1 ? "红队" : "蓝队", side + 143, low - 180, 18, race.Own.Team == 1 ? Red : Blue);
            Say($"击落 {me.kills} · 坠落 {me.deaths}", side + 143, low - 149, 20);
            double again = me.alive ? 0 : (me.respawnAt ?? 0) - at, safe = me.protectedUntil - at;
            if (over)
            {
                Panel(cx - 340, h / 2 - 85, 680, 170);
                Say(arena.winner switch { 1 => "红队胜利！", 2 => "蓝队胜利！", _ => "平局" }, cx, h / 2 - 24, 40, arena.winner switch { 1 => Red, 2 => Blue, _ => 0xffffff });
                Say($"{arena.red} : {arena.blue}", cx, h / 2 + 26, 32);
                Say("比赛结束", cx, h / 2 + 62, 19);
            }
            else if (again > 0)
            {
                Panel(cx - 240, h / 2 - (Web ? 64 : -10), 480, Web ? 128 : 56);
                // The picture speaks of a key.
                if (Web) sheet.Draw("death/respawn", cx - 222, h / 2 - 54, 444, 70);
                Say($"{Math.Ceiling(again / 1000)} 秒后复活", cx, h / 2 + 38, 25);
            }
            else if (safe > 0) Say($"复活保护 {Math.Ceiling(safe / 1000)} 秒", cx, h * 0.66f, 25, Pale);
            sheet.End();
        }

        void Faded(Racer racer, KartView view)
        {
            float opacity = race.OpacityOf(racer.member.playerId);
            if (faded.TryGetValue(racer.member.playerId, out var ghost) && !(opacity < 1 && ghost.Is(racer.view, opacity))) { ghost.End(); faded.Remove(racer.member.playerId); }
            if (opacity < 1 && !faded.ContainsKey(racer.member.playerId)) faded[racer.member.playerId] = new KartGhost(racer.view, opacity);
        }

        readonly System.Collections.Generic.Dictionary<string, KartGhost> faded = new();

        void Panel(float x, float y, float width, float height) => sheet.Fill(x, y, width, height, 0x081426, 0.82f);
        void Say(string text, float x, float y, int size, int color = 0xffffff) => sheet.Write(text, x - 300, y - size, 600, size * 2, size, color, 0, 0, thick: 0.8f);

        void Score(string picture, int value, float x)
        {
            string text = value.ToString("00");
            for (int i = 0; i < text.Length; i++) sheet.Draw($"death/{picture}", x - text.Length * 16 + i * 32, 43, 32, 44, new Rect((text[i] - '0' + 1) * 32, 0, 32, 44));
        }

        internal override bool Results(Action back)
        {
            (this.back, shownAt) = (back, race.Clock);
            Music.Result(Rules?.arena?.winner == race.Own.Team);
            if (!Web) Foot(Leave);
            return true;
        }

        void Leave() { var then = back; back = () => { }; shownAt = double.PositiveInfinity; then?.Invoke(); }
    }
}
