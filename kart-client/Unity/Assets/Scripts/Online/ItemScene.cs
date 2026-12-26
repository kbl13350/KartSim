using System;
using System.Collections.Generic;
using System.Diagnostics;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// What the items of a race look and sound like (item-race-presenter.ts): missiles, thrown and placed things, effects on the
    /// karts and their sounds, for the own kart and the others alike. What each item shows is in its plan (item-fx-plan.ts,
    /// exported by tools/item_content.py). A visual that begins late starts part way through; a sound that is late is left out.
    /// </summary>
    public sealed partial class ItemScene : IItemScene
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Register()
        {
            Parts.LoadItemScene = ItemFiles.Load;
            Parts.NewItemScene = (race, track) => new ItemScene(race, track, ItemFiles.Current ?? throw new InvalidOperationException("ItemFiles.Load comes first"));
        }

        const int BoxEffects = 3;
        const double PreparingMs = 4;

        struct Place
        {
            public Vector3 position, forward, up;
            public float scale;

            /// <summary>Levelled against `up`; false when the direction has no level part.</summary>
            public bool Face(Vector3 direction, Vector3 up)
            {
                (this.up, forward) = (up, Vector3.ProjectOnPlane(direction, up).normalized);
                return forward != Vector3.zero;
            }

            /// <summary>Along the direction, its up as close to the world's as that allows.</summary>
            public bool Point(Vector3 direction)
            {
                forward = direction.normalized;
                up = Mathf.Abs(forward.y) > 0.999999f ? Vector3.back : Vector3.up;
                return forward != Vector3.zero;
            }

            public void On(Racer racer) => (position, forward, up) = (racer.position, racer.rotation * Vector3.forward, racer.rotation * Vector3.up);
        }

        /// <summary>Where something is in this frame; false hides it.</summary>
        delegate bool Placer(double now, ref Place place);

        sealed class Visual
        {
            public string group;
            public int model;
            public float scale;
            /// <summary>The zero of its animation; when it is seen.</summary>
            public double anchor, show, end;
            public Placer place;
            /// <summary>It has one of the copies its model may have; it is over.</summary>
            public bool shown, done;
        }

        /// <summary>Where a sound comes from: a racer, a point, or the screen.</summary>
        struct Source { public string racer; public Vector3? point; }

        sealed class Request { public int sound; public double at; public Source from; public string group, key; public bool loop; }

        sealed class Use
        {
            public ItemUse said;
            public ItemFx fx;
            public readonly HashSet<string> victims = new();
            public Vector3? placed;
            public Visual wall, wallEnd;
            public Request wallSound;
            /// <summary>A mine that went off.</summary>
            public bool spent;
        }

        sealed class Slot
        {
            public string racer, kind;
            public int hold;
            public double start, end;
            public FxModel model;
            public Visual main, after;
            /// <summary>What comes when it ends.</summary>
            public FxModel afterModel;
            public int afterSound;
            public Request afterRequest;
            public ItemFx cause;
            public bool visibleToMe;
        }

        sealed class Cause { public ItemFx fx; public double at; public string variant; }
        sealed class Moved { public string kind; public int hold; public KartMotionTrack track; public double start, end; public Pose? landing; }

        static readonly FxModel none = new();

        readonly IRaceView race;
        readonly TrackView track;
        readonly ItemModels models;
        readonly ItemPlayer player;
        readonly FxTuning tuning;
        readonly FxShared shared;
        readonly ItemBoxes boxes;
        readonly Motion trackMotion;
        readonly GamePack trackPack;
        readonly Dictionary<int, ItemFx> plan = new();
        readonly Dictionary<(int, string), int> names = new();
        readonly KartMotionTrack[] motions = Array.Empty<KartMotionTrack>();
        readonly ItemHazard[] hazards = Array.Empty<ItemHazard>();

        readonly List<Visual> visuals = new();
        readonly List<Request> requests = new();
        readonly Dictionary<string, (AudioSource sound, Source from, int number)> loops = new();
        readonly Dictionary<int, Use> uses = new();
        readonly Dictionary<string, Slot> slots = new();
        /// <summary>When effects that were ended early should have ended.</summary>
        readonly Dictionary<string, double> cut = new();
        readonly Dictionary<string, Cause> causes = new();
        readonly Dictionary<string, List<Moved>> moved = new();
        readonly Dictionary<string, KartGhost> ghosts = new();
        readonly Dictionary<string, (double from, double until)> pops = new();
        double now;
        bool prepared, followed;
        readonly double hazardsSince;
        /// <summary>For DevItems: what was drawn and played.</summary>
        internal Action<string, double, Matrix4x4> DevSeen;
        internal Action<string, float, float> DevHeard;
        internal Vector3[] DevBoxes => boxes?.Places ?? Array.Empty<Vector3>();
        readonly ItemDraws draws = new();

        internal ItemScene(IRaceView race, TrackView track, ItemFiles files)
        {
            (this.race, this.track) = (race, track);
            if (files.carried) hazardsSince = -TrackView.SceneAtGo;
            if (files.track != null)
            {
                trackPack = new GamePack(files.track);
                trackMotion = new Motion(trackPack);
                var document = files.track.Document;
                boxes = new ItemBoxes(document, files.box);
                hazards = Array.ConvertAll(document.hazards, hazard => new ItemHazard { id = hazard.id, item = hazard.item, radius = hazard.radius });
            }
            if (files.models == null) { UnityEngine.Debug.LogWarning("the items cannot be seen: their models are missing"); prepared = true; return; }
            models = new ItemModels(files.models);
            (tuning, shared) = (models.Document.tuning, models.Document.shared);
            player = new ItemPlayer(tuning.maxSounds);
            foreach (var item in models.Document.items) plan[item.idx] = item;
            foreach (var name in models.Document.names) names[(name.item, name.stem)] = name.sound;
            var source = new GamePack(files.models);
            motions = Array.ConvertAll(models.Document.motions, motion => new KartMotionTrack(source, motion));
            ShowHazards();
            if (files.carried) PrepareTraps();
        }

        // ---- the track's own

        internal bool LeadsThroughBox(Vector3 from, Vector3 to) => boxes?.Lead(from, to) == true;
        public void TakeBoxes(Vector3 from, Vector3 to, double raceMs, List<int> taken)
        {
            int before = taken.Count;
            boxes?.Take(from, to, raceMs, taken);
            if (taken.Count == before || models == null) return;
            // Those taken in one frame share one burst, which stays on the kart but does not turn with it.
            var bursts = visuals.FindAll(visual => visual.group == "box" && !visual.done);
            if (bursts.Count >= BoxEffects) Finish(bursts[0]);
            var eaten = models.Document.eaten;
            Show("box", new FxModel { model = eaten.model, scale = 1 }, raceMs, raceMs, raceMs + trackPack.Document.boxEatenMs, (double _, ref Place place) =>
            {
                (place.position, place.forward, place.up) = (race.Own.position, Vector3.forward, Vector3.up);
                return true;
            });
            Play(eaten.sound, raceMs, default);
        }

        public IReadOnlyList<ItemHazard> Hazards => hazards;

        public Vector3? HazardPosition(int id)
        {
            if (trackPack == null || Array.Find(trackPack.Document.hazards, one => one.id == id) is not { } hazard) return null;
            return hazard.node >= 0 && followed ? trackMotion.PositionOf(hazard.node) : new Vector3(-hazard.place[0], hazard.place[1], hazard.place[2]);
        }

        void ShowHazards()
        {
            foreach (var hazard in trackPack?.Document.hazards ?? Array.Empty<PackHazard>())
                if (hazard.model.Length > 0 && models.Find(hazard.model) is > 0 and var model)
                    Show($"hazard:{hazard.id}", new FxModel { model = model, scale = 1 }, hazardsSince, double.NegativeInfinity, double.PositiveInfinity, At(() => HazardPosition(hazard.id), () => null));
        }

        /// <summary>Of all the models only those that a trap shows (TRAP_LOOK_ITEMS of hazard-traps.ts).</summary>
        void PrepareTraps()
        {
            prepared = true;
            var looks = new List<FxModel> { shared.trap, shared.escapeShield };
            foreach (int item in new[] { ItemIdx.WaterMine, ItemIdx.ForceZone })
                if (plan.TryGetValue(item, out var fx))
                {
                    looks.AddRange(new[] { fx.impact, fx.itemImpact, fx.burst });
                    foreach (var look in fx.kart) looks.AddRange(new[] { look.model, look.after });
                }
            foreach (var look in looks) if (look is { model: > 0 }) _ = models[look.model];
        }

        // ---- news

        public void Used(in ItemUse said)
        {
            if (uses.ContainsKey(said.useId) || !plan.TryGetValue(said.item, out var fx)) return;
            var use = uses[said.useId] = new Use { said = said, fx = fx };
            use.said.targets ??= Array.Empty<string>();
            double start = said.startMs;
            string user = said.user, group = Group(said.useId);
            switch (fx.kind)
            {
                case "projectile": FireMissiles(use); break;
                case "ufo": SendUfo(use); break;
                case "beam": SendBeam(use); break;
                case "magnet": if (use.said.targets.Length > 0) Start(user, "pull", start, fx.magnet.lifeMs, fx.magnet, target: use.said.targets[0], fromUse: true, cause: fx); break;
                case "throw": Throw(use); break;
                case "timeBomb": CarryBomb(use); break;
                case "barricade":
                    if (!said.extra)
                    {
                        Show(group, fx.launch, start, On(user));
                        Play(fx.launchSound, start, From(user), group);
                    }
                    if (said.point is { } point) PlaceWall(use, point, said.facing);
                    break;
                case "cloud": RaiseCloud(use); break;
                case "curse": Curse(use); break;
                case "lock": Lock(use); break;
                case "aura": Cover(use); break;
            }
        }

        public void Placed(in ItemPlacement placement)
        {
            if (!uses.TryGetValue(placement.useId, out var use)) return;
            use.placed = placement.point;
            if (use.fx.kind == "barricade") PlaceWall(use, placement.point, placement.facing);
        }

        public void Hit(in ItemHit hit)
        {
            var use = hit.useId != 0 ? uses.GetValueOrDefault(hit.useId) : null;
            var fx = use?.fx ?? plan.GetValueOrDefault(hit.item);
            if (fx == null) return;
            string victim = hit.victim, group = $"hit:{victim}";
            if (use != null && !use.victims.Add(hit.shot < 0 ? victim : $"{victim}#{hit.shot}")) return;
            double at = hit.atMs;
            var there = From(victim);
            // What was on its way to this victim is spent; what was blocked also takes back its warnings, strikes and bomb.
            if (use != null)
            {
                if (hit.blocked || hit.by == "eat") Cancel(Group(hit.useId, victim));
                else if (fx.kind == "projectile") Cancel(hit.shot < 0 ? $"{Group(hit.useId, victim)}:shot" : Group(hit.useId, victim, hit.shot));
                else if (fx.kind is "ufo" or "beam") Cancel(Group(hit.useId, victim));
            }
            if (hit.by == "eat")
            {
                Show(group, fx.eat.model, at, On(victim));
                Play(fx.eat.sound, at, there);
                if (hit.variant == "bonus") Show(group, fx.eat.bonus, at, On(victim));
                if (use != null && fx.kind == "throw" && fx.consumed) Spend(use);
                return;
            }
            if (hit.blocked)
            {
                // A mine that met a shield went off all the same.
                if (use != null && fx.kind == "throw" && fx.consumed && hit.by != "escape") Spend(use);
                if (hit.by is null or "escape") return;
                var look = hit.by is "kart" or "pet" ? fx.special : (hit.by == "shield" ? Defence(victim, at) : null) ?? fx.block;
                Show(group, look.model, at, On(victim));
                Play(look.sound, at, there);
                return;
            }
            switch (fx.kind)
            {
                case "projectile":
                    bool small = hit.variant is "small" or "balloon" && (fx.small.model.model > 0 || fx.small.sound > 0);
                    Show(group, small ? fx.small.model : fx.impact, at, On(victim));
                    Play(small ? fx.small.sound : fx.impactSound, at, there);
                    if (use != null && fx.field.countdownMs > 0 && use.said.targets.Length > 0 && victim == use.said.targets[0]) OpenField(use, victim, at);
                    break;
                case "throw":
                    Play(fx.hitSound, at, there);
                    Show(group, fx.impact, at, On(victim));
                    Play(fx.impactSound, at, there);
                    var point = use?.placed ?? use?.said.point ?? hit.position;
                    if (use is not { spent: true })
                    {
                        Placer There() => point == null ? On(victim) : At(() => point, () => null);
                        Show(group, fx.itemImpact, at, There());
                        Show(group, fx.burst, at, There());
                        Play(fx.burstSound, at, point == null ? there : new Source { point = point });
                    }
                    if (use != null && fx.consumed) Spend(use);
                    break;
                case "timeBomb": case "aura": Play(fx.hitSound, at, there); break;
                case "barricade": if (use?.wall != null && fx.breaks) BreakWall(use, at); break;
            }
            if (hit.variant == "bonus")
            {
                Show(group, fx.bonus.model, at, On(victim));
                Play(fx.bonus.sound, at, there);
            }
            if (hit.variant == "balloon") PopBalloon(victim, at);
            causes[victim] = new Cause { fx = fx, at = at, variant = hit.variant };
        }

        /// <summary>What a gold or protecting shield shows when it stops something.</summary>
        FxLook Defence(string racer, double at) =>
            slots.GetValueOrDefault(Key(racer, "invincible")) is { cause: { kind: "aura" } cause } slot && at >= slot.start && at < slot.end
                && (cause.defend.model.model > 0 || cause.defend.sound > 0) ? cause.defend : null;

        public void Removed(int useId)
        {
            // A wall falls instead of vanishing.
            if (uses.GetValueOrDefault(useId) is { wall: not null } use) BreakWall(use, now);
            else Cancel(Group(useId));
        }

        public void KartEffect(string racer, string kind, double start, double durationMs, string target = null, bool visibleToMe = false, int item = 0, int holdUseId = 0)
        {
            if (models == null) return;
            durationMs = Math.Max(0, durationMs);
            var (fx, look) = LookOf(racer, kind, start, item);
            Move(racer, kind, fx, start, start + durationMs, holdUseId);
            if (kind == "invisible")
            {
                Start(racer, kind, start, durationMs, null, cause: fx);
                if (slots.TryGetValue(Key(racer, kind), out var slot)) slot.visibleToMe = visibleToMe;
                return;
            }
            if (kind == "escapeShield")
            {
                // The trap that just ended names its shield.
                var trap = slots.GetValueOrDefault(Key(racer, "trap"))?.cause;
                look = trap != null ? Of(trap.kart, kind) : look;
                Start(racer, kind, start, durationMs, look != null ? look.model : shared.escapeShield, cause: trap);
                return;
            }
            if (look == null) return;
            Start(racer, kind, start, durationMs, kind == "trap" && look.model.model == 0 ? shared.trap : look.model, look.sound, look.after, look.afterSound,
                look.pulse || kind == "timeBomb", target, cause: fx, hold: holdUseId);
        }

        public void EndKartEffect(string racer, string kind, bool tail = true, int holdUseId = 0, double? atMs = null)
        {
            if (kind != "hold" || holdUseId != 0) { if (slots.TryGetValue(Key(racer, kind, holdUseId), out var one)) End(one, tail, atMs ?? now); return; }
            foreach (var one in new List<Slot>(slots.Values)) if (one.racer == racer && one.kind == kind) End(one, tail, atMs ?? now);
        }

        void End(Slot slot, bool tail, double at)
        {
            if (!tail)
            {
                // What blew it away shows its end already.
                Finish(slot.after);
                requests.Remove(slot.afterRequest);
                (slot.after, slot.afterRequest, slot.afterModel, slot.afterSound) = (null, null, null, 0);
            }
            if (slot.end <= at) return;
            cut[Key(slot.racer, slot.kind, slot.hold)] = slot.end;
            Retime(slot, Math.Max(at, slot.start));
            if (!moved.TryGetValue(slot.racer, out var list)) return;
            foreach (var one in list) if (one.kind == slot.kind && one.hold == slot.hold && one.end > at) (one.end, one.landing) = (Math.Max(at, one.start), null);
        }

        public void StartItemFlash(double atMs) => Play(shared?.chargerSound ?? 0, atMs, default, "startItem");

        public void Sound(int item, string stem, Vector3? position = null, string key = null, bool loop = false)
        {
            if (!names.TryGetValue((item, stem), out int sound)) return;
            if (key != null) StopSound(key);
            requests.Add(new Request { sound = sound, at = now, from = new Source { point = position }, key = key, loop = loop });
        }

        public void StopSound(string key)
        {
            requests.RemoveAll(request => request.key == key);
            if (loops.Remove(key, out var loop)) player.Stop(loop.sound);
        }

        // ---- looks

        static FxKart Of(FxKart[] looks, string kind) => looks == null ? null : Array.Find(looks, look => look.kind == kind);

        /// <summary>
        /// The look of an effect on a racer: the named item's, else that of the item that just hit him, else (for what one does to
        /// oneself) that of the item he used last, else the classic item's that causes this effect.
        /// </summary>
        (ItemFx, FxKart) LookOf(string racer, string kind, double start, int item)
        {
            if (plan.TryGetValue(item, out var named)) return (named, Of(named.kart, kind) ?? Usual(kind));
            if (causes.TryGetValue(racer, out var cause) && Math.Abs(start - cause.at) <= tuning.trapCauseWindowMs)
            {
                var look = (cause.variant == "headband" ? Of(cause.fx.headband, kind) : null) ?? Of(cause.fx.kart, kind);
                if (look != null) return (cause.fx, look);
            }
            if (kind is "shield" or "angel" or "emp" or "invincible" or "invisible")
            {
                Use own = null;
                foreach (var use in uses.Values)
                    if (Of(use.fx.kart, kind) != null && (use.said.user == racer || kind == "angel" && Array.IndexOf(use.said.targets, racer) >= 0)
                        && use.said.startMs <= start + tuning.trapCauseWindowMs && (own == null || use.said.startMs > own.said.startMs)) own = use;
                if (own != null) return (own.fx, Of(own.fx.kart, kind));
            }
            return (null, Usual(kind));
        }

        FxKart Usual(string kind)
        {
            if (kind == "invisible") return new FxKart { model = none, after = none };
            int source = kind switch { "trap" => 9, "slow" => 3, "shrink" => ItemIdx.Snowman, "reverse" => 2, "pull" => 5, "shield" => 10, "angel" => 11, "emp" => 12, "invincible" => 36, "timeBomb" => 13, _ => 0 };
            if (!plan.TryGetValue(source, out var fx)) return null;
            if (kind == "timeBomb") return new FxKart { model = fx.carried, after = none, pulse = true };
            return Of(fx.kart, kind) ?? (kind == "trap" ? new FxKart { model = shared.trap, after = none } : null);
        }

        // ---- karts that are moved, or not seen

        /// <summary>The kart rides the motion of what hit it, by the clock of the effect's model.</summary>
        void Move(string racer, string kind, ItemFx fx, double start, double end, int hold)
        {
            var cause = causes.GetValueOrDefault(racer);
            if (cause != null && Math.Abs(start - cause.at) > tuning.trapCauseWindowMs) cause = null;
            string key = kind == "launch" && cause?.variant is "small" or "balloon" ? "small" : kind;
            int number = Array.Find((fx ?? cause?.fx)?.motions ?? Array.Empty<FxMotion>(), motion => motion.kind == key)?.motion ?? 0;
            if (number == 0 && kind == "trap")
                number = Array.FindIndex(models.Document.motions, motion => motion.path == models.Document.models[shared.trap.model - 1].key) + 1;
            if (number == 0 || end <= start) return;
            if (!moved.TryGetValue(racer, out var list)) moved[racer] = list = new List<Moved>();
            list.Add(new Moved { kind = kind, hold = hold, track = motions[number - 1], start = start, end = end });
        }

        /// <summary>Where the kart is by its own frame: moved by the last hit that has begun, or falling back from it.</summary>
        internal Pose? MotionOf(string racer, double at)
        {
            if (!moved.TryGetValue(racer, out var list)) return null;
            for (int i = list.Count - 1; i >= 0; i--)
            {
                var one = list[i];
                if (at < one.start) continue;
                if (at < one.end) return one.track.At(at - one.start);
                one.landing ??= one.track.At(one.end - one.start);
                if (KartMotionTrack.Falling(one.landing.Value, at - one.end) is { } falling) return falling;
                list.RemoveAt(i);
            }
            if (list.Count == 0) moved.Remove(racer);
            return null;
        }

        public Vector3 Lift(string playerId) => race.Of(playerId) is { } racer && MotionOf(playerId, race.RaceMs) is { } motion ? racer.rotation * motion.position : Vector3.zero;

        public float Opacity(string playerId) =>
            slots.TryGetValue(Key(playerId, "invisible"), out var slot) && slot.start <= now && now < slot.end ? slot.visibleToMe ? tuning.ghostOpacity : 0 : 1;

        public bool BalloonVisible(string playerId) => !(pops.TryGetValue(playerId, out var pop) && pop.from <= now && now < pop.until);

        public bool Pulling(string playerId) => slots.TryGetValue(Key(playerId, "pull"), out var slot) && slot.start <= now && now < slot.end;

        void ShowKarts()
        {
            foreach (var racer in race.Racers)
            {
                string id = racer.member.playerId;
                float opacity = Opacity(id);
                if (ghosts.TryGetValue(id, out var ghost) && !(opacity < 1 && ghost.Is(racer.view, opacity))) { ghost.End(); ghosts.Remove(id); }
                if (!racer.view) continue;
                if (opacity < 1 && !ghosts.ContainsKey(id)) ghosts[id] = new KartGhost(racer.view, opacity);
                if (MotionOf(id, now) is { } motion) racer.view.SetPositionAndRotation(racer.position + racer.rotation * motion.position, racer.rotation * motion.rotation);
            }
        }

        // ---- each frame

        public void Show(IRaceView view, double raceMs)
        {
            now = raceMs;
            var camera = view.Camera;
            if (trackMotion != null)
            {
                trackMotion.Show(track.SceneMs, camera.transform);
                followed = true;
                boxes.Follow(trackMotion);
                boxes.Show(raceMs, track.SceneMs, camera, draws);
            }
            if (models == null) { draws.Show(camera.transform, camera.farClipPlane, track); return; }
            if (!prepared)
            {
                var watch = Stopwatch.StartNew();
                while (watch.Elapsed.TotalMilliseconds < PreparingMs && !prepared) prepared = !models.Prepare();
            }
            for (int i = 0; i < visuals.Count; i++)
            {
                var visual = visuals[i];
                if (visual.done || now < visual.show) continue;
                if (now >= visual.end) { visual.done = true; continue; }
                if (!visual.shown && !(visual.shown = Room(visual))) continue;
                var place = new Place { scale = 1 };
                if (!visual.place(now, ref place)) continue;
                var mount = Matrix4x4.TRS(place.position, Quaternion.LookRotation(place.forward, place.up), Vector3.one * (place.scale * visual.scale));
                models[visual.model].Draw(now - visual.anchor, mount, camera.transform, draws);
                DevSeen?.Invoke(models.Document.models[visual.model - 1].key, now - visual.anchor, mount);
            }
            draws.Show(camera.transform, camera.farClipPlane, track);
            visuals.RemoveAll(visual => visual.done);
            ShowKarts();
            PlayDue(camera.transform);
            Forget();
        }

        /// <summary>A model is seen only so many times at once: then the one that ends first gives way, except for what lies on the track.</summary>
        bool Room(Visual visual)
        {
            bool placed = models[visual.model].Placed;
            int count = 0;
            Visual first = null;
            foreach (var other in visuals)
            {
                if (other.done || !other.shown || other.model != visual.model) continue;
                count++;
                if (first == null || other.end < first.end) first = other;
            }
            if (count < (placed ? tuning.placedMaxInstances : tuning.maxInstances)) return true;
            if (placed) return false;
            return first.done = true;
        }

        readonly List<int> oldUses = new();
        readonly List<string> oldKeys = new();

        void Forget()
        {
            oldUses.Clear();
            foreach (var (id, use) in uses) if (now - use.said.startMs > tuning.useLifetimeMs) oldUses.Add(id);
            foreach (int id in oldUses) uses.Remove(id);
            oldKeys.Clear();
            foreach (var (key, slot) in slots)
                if (slot.end <= now && Ended(slot.after) && !(slot.kind == "trap" && now - slot.end < tuning.trapCauseWindowMs)) oldKeys.Add(key);
            foreach (string key in oldKeys) slots.Remove(key);
            oldKeys.Clear();
            foreach (var (key, end) in cut) if (now - end > tuning.useLifetimeMs) oldKeys.Add(key);
            foreach (string key in oldKeys) cut.Remove(key);
        }

        // ---- sounds

        static Source From(string racer) => new() { racer = racer };

        Request Play(int sound, double at, Source from, string group = null)
        {
            if (sound == 0) return null;
            var request = new Request { sound = sound, at = at, from = from, group = group };
            requests.Add(request);
            return request;
        }

        /// <summary>How loud and from which side; null when it is not heard.</summary>
        (float volume, float pan)? Heard(Source from, Transform ear)
        {
            if (from.racer == null && from.point == null || from.racer != null && from.racer == race.Own?.member.playerId) return (1, 0);
            if ((from.point ?? Posed(from.racer)?.position) is not { } position) return null;
            var way = position - ear.position;
            float distance = way.magnitude;
            return (1 - Mathf.Clamp01((distance - tuning.soundNearM) / (tuning.soundFarM - tuning.soundNearM)), distance > 0 ? Vector3.Dot(ear.right, way) / distance * tuning.soundPan : 0);
        }

        void PlayDue(Transform ear)
        {
            for (int i = 0; i < requests.Count;)
            {
                var request = requests[i];
                if (request.at > now) { i++; continue; }
                requests.RemoveAt(i);
                if (now - request.at > tuning.soundLateMs) continue;
                if (Heard(request.from, ear) is not { } heard || heard.volume <= 0 && !request.loop) continue;
                if (ItemSounds.Clip(request.sound, heard.pan == 0 && !request.loop) is not { } clip) continue;
                var playing = player.Play(clip, heard.volume, heard.pan, request.loop);
                DevHeard?.Invoke(clip.name, heard.volume, heard.pan);
                if (request.key != null && request.loop) loops[request.key] = (playing, request.from, request.sound);
            }
            player.Collect();
            foreach (var (sound, from, number) in loops.Values)
            {
                if (!sound.clip && ItemSounds.Clip(number) is { } again) { sound.clip = again; sound.Play(); }  // another loudspeaker
                var (volume, pan) = Heard(from, ear) ?? (0, 0);
                Mixed.Set(sound, volume);
                sound.panStereo = ItemPlayer.Side(pan);
            }
        }

        /// <summary>Everything is forgotten but what belongs to the track, for the next race on it.</summary>
        public void Reset()
        {
            visuals.Clear();
            requests.Clear();
            loops.Clear();
            uses.Clear();
            slots.Clear();
            cut.Clear();
            causes.Clear();
            moved.Clear();
            pops.Clear();
            foreach (var ghost in ghosts.Values) ghost.End();
            ghosts.Clear();
            boxes?.Reset();
            player?.StopAll();
            if (models != null) ShowHazards();
        }

        public void Dispose()
        {
            Reset();
            player?.Dispose();
            boxes?.Dispose();
            draws.Dispose();
            models?.Dispose();
            trackPack?.Dispose();
            ItemFiles.Forget();
        }
    }
}
