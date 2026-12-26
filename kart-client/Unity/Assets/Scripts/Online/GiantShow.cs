using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace KartClient
{
    /// <summary>
    /// 巨人模式: the gauge of six cells, what flies about karts that grow, shrink or are giants, and how near ones are felt
    /// (giant-boost-hud.ts, giant-race-effects.ts, giant-warning.ts, race-presenter-camera.ts).
    /// </summary>
    sealed class GiantShow : GameShow
    {
        const int Whole = 4;
        const float BurstMs = 1000, ArrowMs = 30000, ArrowHeight = 1.31f, FeltWithin = 30, WarnFrom = 5, WarnTo = 70, ScreenAway = 2.5f, FullMs = 1000;
        const string BurstModel = "giantBurst", ArrowModel = "giantArrow";

        readonly GiantCells cells = new();
        readonly List<(string id, double from)> bursts = new();
        readonly Dictionary<string, double> arrows = new();
        readonly Dictionary<string, GiantLook> looks = new();
        CoverPlayer before, boost, after;
        Sheet veil;
        double fullAt = double.NegativeInfinity;
        string near;
        float warned, turned;
        bool gone;

        protected override void Begin()
        {
            var under = race.Hud.Under;
            veil = new Sheet(UiKit.Stretch("Warning", under));
            var gauge = under;
            // On a phone behind the cells, which stand at the lower edge.
            if (!Web) (gauge = UiKit.At("Gauge", Layer, UiKit.Bottom, Vector2.zero, new Vector2(1600, 900))).SetAsFirstSibling();
            (before, boost, after) = (new CoverPlayer("Cells", gauge), new CoverPlayer("Boost", gauge), new CoverPlayer("Frame", gauge));
        }

        internal override void Tick(double at) { if ((race.State.events & RaceEvent.GaugeFull) != 0) fullAt = at; }

        protected override void Show(double now, float seconds)
        {
            if (gone) return;
            if (race.GiantsOver) { Clear(); return; }
            var own = race.Own;
            var mine = race.Giant(own);
            foreach (var racer in race.Racers) Hear(racer, now);
            Karts(now, own, mine);
            bool felt = mine.main != Whole && race.State.phase == 2 && race.Racers.Any(racer => !racer.own && race.Giant(racer).main == Whole
                && Kart(racer.member.playerId) is { } kart && (kart.position - own.position).sqrMagnitude < FeltWithin * FeltWithin);
            race.Track.Effects.Giant = felt ? 1000 - mine.main * 100 : 0;
            Loop(ArenaFiles.Sound.Threat, felt);
            Warn(own, mine, seconds);
            Gauge(now);
        }

        void Hear(Racer racer, double now)
        {
            foreach (var one in racer.own ? race.Physics.TakeGiantVisuals() : race.Physics.TakeGiantVisuals(racer.member.slot))
            {
                double at = (race.StartedAt ?? now) + one.raceMs;
                if (one.kind == 3) { if (racer.own) cells.Stage(one.cells, at, ArenaArt.Data.giant.zeroMs); continue; }
                if (one.kind == 1) bursts.Add((racer.member.playerId, at));
                if (racer.own) Sound(one.kind switch { 0 => ArenaFiles.Sound.Press, 1 => ArenaFiles.Sound.Burst, _ => ArenaFiles.Sound.Scale });
            }
        }

        void Karts(double now, Racer own, in GiantState mine)
        {
            foreach (var racer in race.Racers)
            {
                string id = racer.member.playerId;
                var state = race.Giant(racer);
                if (racer.view)
                {
                    if (!looks.TryGetValue(id, out var look)) looks[id] = look = new GiantLook(racer.view);
                    look.Set(state, racer.own);
                }
                if (mine.main != Whole || state.main == Whole) { arrows.Remove(id); continue; }
                if (!arrows.TryGetValue(id, out double from) || now - from >= ArrowMs) arrows[id] = from = now;
                if (Kart(id) is { } kart) Put(ArrowModel, now - from, kart.position + kart.up * (state.mainScale.z * ArrowHeight), -kart.forward, kart.up);
            }
            bursts.RemoveAll(burst => now - burst.from >= BurstMs);
            foreach (var (id, from) in bursts) if (Kart(id) is { } kart) Put(BurstModel, now - from, kart.position, -kart.forward, kart.up);
        }

        /// <summary>The shadow of a giant that comes up from behind falls over the picture.</summary>
        void Warn(Racer own, in GiantState mine, float seconds)
        {
            veil.Begin();
            string found = null;
            float distance = float.PositiveInfinity;
            Vector3 there = default, back = -(own.rotation * Vector3.forward);
            if (mine.main != Whole && race.State.resetPhase == 0)
                foreach (var racer in race.Racers)
                {
                    if (racer.own || race.Giant(racer).main != Whole || Kart(racer.member.playerId) is not { } kart) continue;
                    var away = kart.position - own.position;
                    if (away.magnitude is not (>= WarnFrom and <= WarnTo) || away.magnitude >= distance || Vector3.Dot(back, away) <= 0) continue;
                    (found, distance, there) = (racer.member.playerId, away.magnitude, away.normalized);
                }
            if (found != null && found != near) (near, warned, turned) = (found, 0, 0);
            if (found == null && warned <= 0.05f) (near, warned, turned) = (null, 0, 0);
            if (near != null)
            {
                float strong = found == null ? 0 : (512 - 392 * (distance - WarnFrom) / (WarnTo - WarnFrom)) / 512;
                warned = Mathf.Lerp(strong, warned, Mathf.Pow(0.9f, seconds * 60));
                var view = race.Camera.transform;
                if (found != null)
                {
                    turned = (1 - Mathf.Max(0, Vector3.Dot(-view.forward, there))) * 0.85f;
                    if (view.forward.x * there.z - view.forward.z * there.x < 0) turned = -turned;
                }
                var middle = view.position + (own.position - view.position).normalized * ScreenAway;
                Vector2 upper = On(middle - view.right * (ScreenAway * (1 + turned)) + view.up * ScreenAway), lower = On(middle + view.right * (ScreenAway * (1 - turned)) - view.up * ScreenAway);
                var shadow = RaceArt.Picture("giant/shadow");
                veil.Draw(shadow, upper.x, upper.y, lower.x - upper.x, lower.y - upper.y, new Rect(0, 0, shadow.width, shadow.height * warned), 128 / 255f);
            }
            veil.End();
        }

        Vector2 On(Vector3 place)
        {
            RectTransformUtility.ScreenPointToLocalPointInRectangle(veil.Root, race.Camera.WorldToScreenPoint(place), null, out var at);
            return new Vector2(at.x - veil.Root.rect.xMin, veil.Root.rect.yMax - at.y);
        }

        void Gauge(double now)
        {
            cells.Update(now, ArenaArt.Data.giant.zeroMs);
            bool full = now - fullAt < FullMs;
            if (cells.Zero is { } since) before.Show("giant-zero", Math.Clamp(now - since, 0, ArenaArt.Data.giant.zeroMs - 1), 1);
            else if (cells.Full) before.Show("giant-full", now % ArenaArt.Cover("giant-full").durationMs, 1);
            else if (!full) before.Show("giant-idle", 0, 1);
            else before.Hide();
            if (full) boost.Show("giant-boost", now - fullAt, 1); else boost.Show("giant-charge", Mathf.Clamp(2000 * race.OwnStates.now.gaugeRatio, 0, 1999), 1);
            if (cells.Full && !full) after.Show("giant-idle", 0, 1); else after.Hide();
            sheet.Begin();
            foreach (var step in ArenaArt.Data.giant.steps)
                if (!step.name.StartsWith("step") || step.name[4] - '0' <= cells.Count) sheet.Draw(step.picture, step.at[0] + Stage.x, step.at[1] + (Web ? 0 : sheet.Root.rect.height - 900), step.at[2], step.at[3]);
            sheet.End();
        }

        void Clear()
        {
            gone = true;
            sheet.Clear();
            veil.Clear();
            foreach (var cover in new[] { before, boost, after }) cover.Hide();
            Loop(ArenaFiles.Sound.Threat, false);
            race.Track.Effects.Giant = null;
            foreach (var look in looks.Values) look.End();
            looks.Clear();
        }

        internal override bool Results(Action back) { if (!gone) Clear(); return false; }
    }

    /// <summary>The six cells that fill one after the other and run out one after the other (GiantBoostGaugeState).</summary>
    sealed class GiantCells
    {
        const int Most = 6;
        public int Count { get; private set; }
        public bool Full { get; private set; }
        /// <summary>Since when they run out.</summary>
        public double? Zero { get; private set; }
        int left;
        double last;

        public void Stage(int cells, double at, int zeroMs)
        {
            if (left != 0) cells = (cells + left) & 255;
            if (cells != 0) { Count = cells; Full |= cells == Most; return; }
            (Full, Zero, last, left, Count) = (false, at, at, Most, Most);
        }

        public void Update(double at, int zeroMs)
        {
            if (Zero is not { } since) return;
            if (at - last > zeroMs / 7) (left, Count, last) = (left - 1, left - 1, at);
            if (at - since > zeroMs) (Zero, left) = (null, Math.Max(0, left));
        }
    }

    /// <summary>A kart that another giant pressed has a violet rim; through the own giant the road is seen (giant-appearance.ts).</summary>
    sealed class GiantLook
    {
        const int Pressed = 2;
        const float PaleRow = 0.6796875f, Greater = 5, Wide = 15;
        static readonly Vector4 violet = new(0x66 / 255f, 0x33 / 255f, 0x99 / 255f, 1);

        readonly Transform kart;
        readonly List<(Renderer renderer, Material[] own)> parts = new();
        readonly Dictionary<Material, Material> made = new();
        bool rimmed, pale;

        public GiantLook(Transform kart) => this.kart = kart;

        public void Set(in GiantState state, bool own)
        {
            bool rim = state.main != 0 && (rimmed || state.extra == Pressed), through = own && state.main == 4;
            if (rim == rimmed && through == pale || !kart) return;
            End();
            (rimmed, pale) = (rim, through);
            if (!rim && !through) return;
            foreach (var renderer in kart.GetComponentsInChildren<Renderer>(true))
            {
                var changed = Array.ConvertAll(renderer.sharedMaterials, Changed);
                if (changed.SequenceEqual(renderer.sharedMaterials)) continue;
                parts.Add((renderer, renderer.sharedMaterials));
                renderer.sharedMaterials = changed;
            }
        }

        Material Changed(Material own)
        {
            if (!own) return own;
            bool line = own.HasVector("_Inner"), body = own.HasVector("_NormalUv");
            if (!(line && rimmed || body && pale)) return own;
            if (made.TryGetValue(own, out var changed)) return changed;
            made[own] = changed = new Material(own);
            if (line)
            {
                // The driver's rim is the fainter one.
                changed.SetVector("_Inner", new Vector4(violet.x, violet.y, violet.z, own.IsKeywordEnabled("BONES") ? 0xaa / 255f : 1));
                changed.SetVector("_Outer", new Vector4(violet.x, violet.y, violet.z, 0));
                changed.SetFloat("_Width", Wide);
                return changed;
            }
            changed.SetVector("_NormalUv", new Vector4(own.GetVector("_NormalUv").x, PaleRow));
            changed.SetVector("_AlphaTest", new Vector4(1, Greater, 0));
            changed.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
            changed.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
            changed.SetShaderPassEnabled("SRPDefaultUnlit", false);
            changed.renderQueue = (int)RenderQueue.Transparent;
            return changed;
        }

        public void End()
        {
            foreach (var (renderer, own) in parts) if (renderer) renderer.sharedMaterials = own;
            parts.Clear();
            foreach (var one in made.Values) UnityEngine.Object.Destroy(one);
            made.Clear();
            (rimmed, pale) = (false, false);
        }
    }
}
