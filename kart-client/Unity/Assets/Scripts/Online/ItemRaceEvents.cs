using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    // What the others do: the server's events, and every use put on its timeline for this kart.
    public sealed partial class ItemRace
    {
        sealed class Usage
        {
            public int id, item, count;
            public string user;
            public string[] targets;
            public double start, eta;
            public Spot? point;
            public readonly List<string> victims = new();
            public Notice notice;
        }

        /// <summary>Something that is on its way to me, or (warnOnly) only seems so.</summary>
        sealed class Incoming { public Usage use; public ItemBehaviour behaviour; public double at; public int shot = -1; public string warning; public bool warnOnly; }

        /// <summary>A trap, a thrown bomb, a barricade or a cloud on the track.</summary>
        sealed class Area
        {
            public Usage use;
            public ItemBehaviour behaviour;
            public Spot? point;
            public double from, until, ownerFrom = double.NegativeInfinity;
            public double radius;
            public bool late, burst;                    // late: placed after its time, looked at once; burst: a water mine that went off
            public (Vector3 facing, Vector3 up)? cloud;
        }

        /// <summary>What hits whoever is near a kart, which moves on: a lockdown field, a bomb that rides it, a siren.</summary>
        sealed class Around { public Usage use; public ItemBehaviour behaviour; public double from, until, radius; public string kart; public bool field, once; }

        /// <summary>My time bomb, which lies where I am when it goes off.</summary>
        sealed class Bomb { public int token; public Usage use; public double at, delay; }

        struct Bubble { public string player; public int useId, hazard; public double until, afterMs; }

        /// <summary>One use's shield (kind "shield", spent by the hit it stops, or "invincible") on any kart.</summary>
        sealed class Shield { public string player, kind; public int item; public double from, until; }

        readonly Dictionary<int, Usage> uses = new();
        readonly List<Incoming> incoming = new();
        readonly List<Area> areas = new();
        readonly List<Around> arounds = new();
        readonly List<Bomb> bombs = new();
        readonly List<(double at, Action run)> timed = new();
        readonly List<Shield> shields = new();
        // Of the others: bubbles, talisman holds by their use, UFOs over them, the last EMP pulse, who cannot be seen.
        readonly Dictionary<string, Bubble> bubbles = new();
        readonly Dictionary<int, Bubble> holds = new();
        readonly Dictionary<string, Span> ufos = new();
        readonly Dictionary<string, double> pulses = new();
        readonly Dictionary<string, Span> hidden = new();
        readonly List<string> over = new();

        double ToRace(double serverMs) => race.Race.startAt is { } start ? serverMs - start : race.RaceMs;

        void Receive(JObject from)
        {
            if (ItemEvent.Read(from) is not { } what) { Warn("收到无效的道具事件", new LobbyException("INVALID_ITEM_EVENT")); return; }
            Later(() =>
            {
                switch (what.action)
                {
                    case "used": Record(what, what.player == me); break;
                    case "placed": OnPlaced(what); break;
                    case "hit": OnHit(what); break;
                    case "scan": OnScan(what); break;
                    case "escaped": OnEscaped(what); break;
                    case "slots": OnSlots(what); break;
                    case "lucci": (lucci, lucciAt) = (what.amount, race.RaceMs); break;
                }
            });
        }

        /// <summary>Items that did not come from a box: a kart's own gains, the item some karts start with.</summary>
        void OnSlots(ItemEvent what)
        {
            cards.Confirm(what.changers);
            NoteIcons(what);
            // While my own use or swap is under way these slots may already have it in them; its answer brings the slots after both.
            if (!slots.Busy) slots.Confirm(what);
            ApplySlots();
            if (what.reason != "start") return;
            double at = race.RaceMs;
            flashAt = at;
            Show(() => scene.StartItemFlash(at));
        }

        /// <summary>A use, someone else's or (as the answer) my own.</summary>
        void Record(ItemEvent what, bool own)
        {
            if (uses.ContainsKey(what.useId)) return;
            var use = uses[what.useId] = new Usage { id = what.useId, item = what.item, count = what.count, user = what.player, targets = what.targets, start = ToRace(what.startAt), eta = what.etaMs, point = what.point };
            Show(() => scene.Used(new ItemUse { useId = use.id, item = use.item, count = use.count, user = use.user, targets = use.targets, startMs = use.start, etaMs = use.eta, point = use.point?.Unity }));
            if (catalog.Get(use.item)?.behaviour is not { } behaviour) return;
            ShowUse(use, behaviour, own);
            if (ended) return;
            Schedule(use, behaviour);
            AddObjects(use, what.objects);
        }

        /// <summary>The other mines or barricades of the same use; each can be run into, and goes, by itself.</summary>
        void AddObjects(Usage of, (int useId, Spot point)[] objects, Vector3? facing = null)
        {
            if (ended || !uses.TryGetValue(of.id, out var known) || known != of || catalog.Get(of.item)?.behaviour is not { } behaviour) return;
            foreach (var (useId, point) in objects)
            {
                if (uses.ContainsKey(useId)) continue;
                var use = uses[useId] = new Usage { id = useId, item = of.item, count = of.count, user = of.user, targets = of.targets, start = of.start, eta = of.eta, point = point, notice = of.notice };
                Show(() => scene.Used(new ItemUse { useId = useId, item = use.item, count = 1, user = use.user, targets = use.targets, startMs = use.start, point = point.Unity, extra = true, facing = facing }));
                double from = use.start + behaviour.delayMs + (behaviour.riseMs ?? 0);
                if (behaviour.family == "barricade") AddArea(use, behaviour, point, from, from + (behaviour.lifetimeMs ?? 0));
                else Schedule(use, behaviour);
            }
        }

        /// <summary>What everybody sees on the karts of a use. My own is shown since the key press.</summary>
        void ShowUse(Usage use, ItemBehaviour behaviour, bool own)
        {
            double from = use.start + behaviour.delayMs;
            switch (behaviour.effect)
            {
                case "shield":
                    if (!own) StartShield(use.user, use.item, "shield", use.start, behaviour.shieldMs ?? behaviour.effectMs);
                    break;
                case "invincible":
                    if (!own) StartShield(use.user, use.item, "invincible", from, behaviour.effectMs);
                    break;
                case "angel":
                    foreach (string target in use.targets)
                    {
                        if (target == me) AddAngel($"use:{use.id}", from, from + behaviour.effectMs);
                        if (target != me || !own) Effect(target, "angel", from, behaviour.effectMs);
                    }
                    break;
                case "emp":
                    At(from, () => ClearUfos(use, from, behaviour.effectMs));
                    break;
                case "pull":
                    if (own || use.targets.Length == 0) break;
                    Effect(use.user, "pull", use.start, behaviour.effectMs, Cause(use.item, ItemIdx.Magnet), use.targets[0]);
                    if (behaviour.shieldMs is { } shielded) StartShield(use.user, use.item, "shield", use.start, shielded);
                    break;
                case "siren":
                    if (!own && behaviour.shieldMs is { } covered) StartShield(use.user, use.item, "shield", use.start, covered);
                    break;
                case "invisible":
                    if (!own) Effect(use.user, "invisible", from, behaviour.effectMs, use.item, null, Mates(use.user, me));
                    if (use.user != me) hidden[use.user] = new Span { from = from, until = from + behaviour.effectMs };
                    break;
                default:
                    if (!own && behaviour.family == "timeBomb") Effect(use.user, "timeBomb", use.start, behaviour.delayMs, Cause(use.item, ItemIdx.TimeBomb));
                    break;
            }
        }

        bool Hidden(string playerId) => hidden.TryGetValue(playerId, out var span) && span.from <= now && now < span.until;

        // ---- what a use means for my kart

        void Schedule(Usage use, ItemBehaviour behaviour)
        {
            bool byOpponent = use.user != me && !Mates(use.user, me);
            double from = use.start + behaviour.delayMs, until = from + (behaviour.lifetimeMs ?? 0);
            if (behaviour.family == "cloud")
            {
                // It stands where its user was, across the way that one drove; the other side drives through it.
                if (!byOpponent || use.point == null) return;
                var cloud = AddArea(use, behaviour, use.point, from, until, ItemTuning.CloudHalfWidth / 2);
                if (race.Of(use.user) is { } user)
                {
                    var up = user.rotation * Vector3.up;
                    cloud.cloud = (ItemTuning.Level(user.rotation * Vector3.forward, up), up);
                }
                return;
            }
            if (behaviour.target == "placed")
            {
                // Traps catch everybody, who dropped them a little later.
                if (use.point == null) return;
                var trap = AddArea(use, behaviour, use.point, from, until, behaviour.triggerRadius);
                if (use.user == me) trap.ownerFrom = from + ItemTuning.OwnerGraceMs;
                return;
            }
            switch (behaviour.family)
            {
                case "barricade":
                    if (use.targets.Length > 0 && (use.item == ItemIdx.Barricade || byOpponent)) AwaitBarricade(use, behaviour, from);
                    return;
                case "timeBomb":
                    AddArea(use, behaviour, null, from, until);
                    return;
                case "waterBomb":
                    if (use.point != null) AddArea(use, behaviour, use.point, from, until);   // also on a thrower who has caught up with it
                    return;
                case "siren":
                    if (byOpponent && behaviour.touch is { } touch)
                        arounds.Add(new Around { use = use, kart = use.user, behaviour = behaviour.With(touch), from = use.start + touch.delayMs, until = use.start + touch.delayMs + touch.lifetimeMs, radius = touch.radius });
                    return;
                case "waterbombFly":
                    AwaitFlyingBomb(use, behaviour);
                    return;
            }
            if (!(behaviour.effect is "trap" or "launch" or "reverse" or "slow" or "shrink" or "cloud" or "lock" or "hold" or "spin") || use.user == me || Array.IndexOf(use.targets, me) < 0) return;
            if (!behaviour.hitsTeammates && Mates(use.user, me)) return;
            for (int shot = 0; shot < use.count; shot++)
                incoming.Add(new Incoming { use = use, behaviour = behaviour, at = use.start + ItemTuning.EffectAfter(behaviour, use.eta) + shot * ItemTuning.SecondRocketMs, shot = use.count > 1 ? shot : -1, warning = ItemTuning.Warning(behaviour) });
        }

        Area AddArea(Usage use, ItemBehaviour behaviour, Spot? point, double from, double until, double? radius = null)
        {
            var area = new Area { use = use, behaviour = behaviour, point = point, from = from, until = until, radius = radius ?? behaviour.radius ?? 0 };
            areas.Add(area);
            return area;
        }

        /// <summary>Who it is meant for decides where it lands and tells all: 70 m ahead of where that kart is when it comes down.</summary>
        void AwaitBarricade(Usage use, ItemBehaviour behaviour, double down)
        {
            double from = down + (behaviour.riseMs ?? 0);
            var area = AddArea(use, behaviour, null, from, from + (behaviour.lifetimeMs ?? 0));
            if (use.targets[0] != me) return;
            At(down, () =>
            {
                if (ended || !Racing || !uses.ContainsKey(use.id)) return;
                float far = behaviour.distance ?? ItemTuning.BarricadeAhead;
                bool row = use.item == ItemIdx.Barricade;   // three of them across the road
                Vector3? point = null, axis = null;
                Guard("路障落点路线采样失败", () =>
                {
                    point = physics.RouteAhead(far);
                    if (row && point != null) axis = physics.RouteAxisAhead(far);
                });
                var forward = race.Own.rotation * Vector3.forward;
                if (row) axis ??= ItemTuning.RoadAxis(forward, race.Own.rotation * Vector3.up);
                Place(use, area, point ?? race.Own.position + forward * far, axis);
            });
        }

        /// <summary>It flies to the racer ahead, rides that kart for a while and bursts there.</summary>
        void AwaitFlyingBomb(Usage use, ItemBehaviour behaviour)
        {
            if (use.targets.Length == 0 || behaviour.blast is not { } blast) return;
            string target = use.targets[0];
            double there = use.start + ItemTuning.EffectAfter(behaviour, use.eta), bursts = there + blast.delayMs;
            At(there, () => Effect(target, "timeBomb", there, blast.delayMs, use.item));
            if (target == me && use.user != me) incoming.Add(new Incoming { use = use, behaviour = behaviour, at = there, warnOnly = true, warning = ItemTuning.Warning(behaviour) });
            arounds.Add(new Around { use = use, kart = target, behaviour = behaviour, from = bursts, until = bursts, radius = blast.radius, once = true });
        }

        /// <summary>A lockdown rocket that hit opens a field around its target; the user's other opponents in it are slowed.</summary>
        void OpenField(Usage use, ItemBehaviour behaviour, double hitAt)
        {
            if (use.targets.Length == 0 || use.targets[0] == me || Mates(use.user, me) || arounds.Exists(one => one.field && one.use == use)) return;
            var field = behaviour.field;
            double from = hitAt + field.delayMs;
            arounds.Add(new Around { use = use, kart = use.targets[0], behaviour = behaviour.With(field), from = from, until = from + field.lifetimeMs, radius = field.radius, field = true });
        }

        /// <summary>My barricade or time bomb lies here: shown at once, and told.</summary>
        void Place(Usage use, Area area, Vector3 point, Vector3? axis = null)
        {
            if (area != null) area.point = Spot.Of(point);
            var facing = axis is { } across ? ItemTuning.Facing(across) : null;
            Show(() => scene.Placed(new ItemPlacement { useId = use.id, item = use.item, user = use.user, point = point, startMs = use.start, facing = facing }));
            var fields = new JObject { ["useId"] = use.id, ["point"] = ItemEvent.ToWire(point) };
            if (axis is { } row) fields["axis"] = ItemEvent.ToWire(row);
            Send("place", fields, answer => AddObjects(use, answer.objects, facing));
        }

        void OnPlaced(ItemEvent what)
        {
            double at = race.RaceMs;
            var point = what.point.Value;
            // The service names the left one, then the right one: so all see them stand alike, wherever who placed them drives by now.
            var facing = what.objects.Length > 1 ? ItemTuning.Facing((what.objects[1].point - what.objects[0].point).Unity) : null;
            if (uses.TryGetValue(what.useId, out var use)) AddObjects(use, what.objects, facing);
            double start = use?.start ?? at;
            Show(() => scene.Placed(new ItemPlacement { useId = what.useId, item = what.item, user = what.player, point = point.Unity, startMs = start, facing = facing }));
            if (AreaOf(what.useId) is not { point: null } area) return;
            area.point = point;
            area.late = at > area.until && at - area.until <= ItemTuning.LatePlaceMs;
        }

        Area AreaOf(int useId) => areas.Find(one => one.use.id == useId);

        /// <summary>The first to touch a dropped water mine sets it off: for a moment it catches all around, then it is gone.</summary>
        bool Burst(int useId, double at)
        {
            if (AreaOf(useId) is not { burst: false, behaviour: { burstMs: { } lasts } } area) return false;
            area.burst = true;
            area.radius = area.behaviour.radius ?? area.radius;
            (area.from, area.until, area.ownerFrom) = (at, at + lasts, double.NegativeInfinity);
            return true;
        }

        void RemoveObject(int useId)
        {
            areas.RemoveAll(one => one.use.id == useId);
            Show(() => scene.Removed(useId));
        }

        // ---- what the others report

        void OnHit(ItemEvent what)
        {
            double at = race.RaceMs;
            var place = what.useId == 0 && what.hazard >= 0 ? scene?.HazardPosition(what.hazard) : race.Of(what.player)?.position;
            Show(() => scene.Hit(new ItemHit { useId = what.useId, item = what.item, shot = what.shot, victim = what.player, user = what.user, by = what.by, variant = what.variant, blocked = what.blocked, atMs = at, position = place }));
            if (what.removed) RemoveObject(what.useId);
            else Burst(what.useId, at);
            if (what.blocked && what.by == "shield" && what.player != me && ShieldAt(what.player, "invincible", at) == null)
            {
                if (ShieldAt(what.player, "shield", at, true) is { } spent) RemoveShield(spent, at);
                else EndEffect(what.player, "shield");
            }
            uses.TryGetValue(what.useId, out var use);
            if (!what.blocked && catalog.Get(what.item) is { } info)
            {
                if (use != null && info.behaviour.field != null && use.targets.Length > 0 && what.player == use.targets[0]) OpenField(use, info.behaviour, at);
                ShowHit(what, use, info, at);
            }
            if (what.useId == 0 || what.user == null) return;
            AddLog(what.user, what.player, what.item, what.blocked, at);
            if (what.user == me && !what.blocked) AddGoodNotice(use, what.item, what.player, at);
        }

        void ShowHit(ItemEvent what, Usage use, ItemInfo info, double at)
        {
            var behaviour = info.behaviour;
            bool inField = behaviour.field != null && (what.variant == "small" || use != null && Array.IndexOf(use.targets, what.player) < 0);
            var other = inField ? behaviour.field : behaviour.family == "siren" ? behaviour.touch : null;
            string kind = other?.effect ?? behaviour.effect;
            if (!ItemTuning.IsPhysics(kind)) return;
            double lasts = other?.effectMs ?? EffectMs(info, behaviour, what.variant), start = at;
            // What flew here or came down on everybody began on the use's own timeline.
            if (!inField && use != null && !(behaviour.target is "placed" or "area" || behaviour.effect == "barrier" || behaviour.family is "siren" or "waterbombFly"))
                start = Math.Min(at, use.start + ItemTuning.EffectAfter(behaviour, use.eta) + (what.shot == 1 ? ItemTuning.SecondRocketMs : 0));
            var after = new Bubble { player = what.player, useId = what.useId, hazard = what.hazard, until = start + lasts, afterMs = behaviour.escapeShieldMs ?? 0 };
            if (info.idx == ItemIdx.Ufo)
            {
                if (pulses.TryGetValue(what.player, out double pulse) && start <= pulse && pulse < after.until)
                {
                    // An EMP has blown this one away already; only the news of it came later.
                    Effect(what.player, "emp", pulse, catalog.Get(ItemIdx.Emp).behaviour.effectMs);
                    return;
                }
                bool more = ufos.TryGetValue(what.player, out var known);
                ufos[what.player] = new Span { from = more ? Math.Max(start, known.from) : start, until = more ? Math.Max(after.until, known.until) : after.until };
            }
            if (kind == "hold") Effect(what.player, kind, start, lasts, info.idx, hold: what.useId);
            else Effect(what.player, kind, start, lasts, Classic(kind, info.idx) ? 0 : info.idx);
            if (behaviour.family == "talisman" && kind == "hold") holds[what.useId] = after;
            if (kind == "trap") bubbles[what.player] = after;
        }

        /// <summary>Somebody got out early: of a talisman's hold by its arrows, of a bubble by shaking it.</summary>
        void OnEscaped(ItemEvent what)
        {
            double at = race.RaceMs;
            if (holds.TryGetValue(what.useId, out var hold) && hold.player == what.player && at < hold.until)
            {
                holds.Remove(what.useId);
                EndEffect(what.player, "hold", hold: what.useId, at: Math.Min(hold.until, at + hold.afterMs));
                return;
            }
            if (!bubbles.TryGetValue(what.player, out var bubble) || bubble.useId != what.useId || bubble.hazard != what.hazard || at >= bubble.until) return;
            bubbles.Remove(what.player);
            EndEffect(what.player, "trap");
            if (bubble.afterMs > 0) Effect(what.player, "escapeShield", at, bubble.afterMs);
        }

        /// <summary>The blue shield of the others, where a bubble has run its time.</summary>
        void ShowBlueShields()
        {
            over.Clear();
            foreach (var (player, bubble) in bubbles) if (now >= bubble.until) over.Add(player);
            foreach (string player in over)
            {
                var bubble = bubbles[player];
                bubbles.Remove(player);
                if (bubble.afterMs > 0) Effect(player, "escapeShield", bubble.until, bubble.afterMs);
            }
        }

        /// <summary>The slots of an opponent. It comes when the item is used and shows once that has played.</summary>
        void OnScan(ItemEvent what)
        {
            double until = ToRace(what.until), from = until - (catalog.Get(ItemIdx.Scanning)?.behaviour.effectMs ?? 0);
            int known = scans.FindIndex(one => one.player == what.player);
            if (known >= 0 && race.RaceMs < scans[known].until) from = Math.Min(from, scans[known].from);
            var scan = (what.player, what.slots, from, until);
            if (known >= 0) scans[known] = scan;
            else scans.Add(scan);
        }

        /// <summary>EMP: of the teammates it covers, those who are under a UFO right now lose it; nothing else happens.</summary>
        void ClearUfos(Usage use, double at, double lasts)
        {
            foreach (string target in use.targets)
            {
                if (target == me)
                {
                    if (ended || !Racing) continue;
                    Land(at);   // in a slow frame a UFO may come down together with the pulse
                    if (ufoFrom > at || !UnderUfo || !physics.End("slow", ItemIdx.Ufo)) continue;
                    ufoUntil = 0;
                }
                else
                {
                    pulses[target] = pulses.TryGetValue(target, out double before) ? Math.Max(at, before) : at;
                    if (!ufos.TryGetValue(target, out var slow) || slow.from > at || slow.until <= now) continue;
                    ufos.Remove(target);
                }
                EndEffect(target, "slow", false);
                Effect(target, "emp", at, lasts);
            }
        }

        bool UnderUfo => now < ufoUntil && physics.HasSource("slow", ItemIdx.Ufo);

        // ---- the timeline

        void At(double at, Action run)
        {
            if (at <= now) Guard("道具定时处理失败", run);
            else timed.Add((at, run));
        }

        void RunTimed()
        {
            while (true)
            {
                int next = -1;
                for (int i = 0; i < timed.Count; i++) if (timed[i].at <= now && (next < 0 || timed[i].at < timed[next].at)) next = i;
                if (next < 0) return;
                var run = timed[next].run;
                timed.RemoveAt(next);
                Guard("道具定时处理失败", run);
            }
        }

        /// <summary>I am through: no more items, no more hits.</summary>
        void EndOwnRace()
        {
            ended = true;
            StopAiming();
            incoming.Clear();
            areas.Clear();
            arounds.Clear();
            locks.Clear();
            clouds.Clear();
            covers.Clear();
            if (ShieldAt(me, "shield", now) != null) EndEffect(me, "shield");
            if (angels.Exists(one => one.until > now)) EndEffect(me, "angel");
            if (shields.Exists(one => one.player == me && one.kind == "invincible" && one.until > now)) EndEffect(me, "invincible");
            if (bombs.Count > 0) EndEffect(me, "timeBomb");
            ufoUntil = 0;
            shields.Clear();
            angels.Clear();
            bombs.Clear();
            trapped = null;
            seals = null;
            swept = null;
            card = null;
        }

        void Forget()
        {
            Predicate<Span> past = one => one.until <= now;
            locks.RemoveAll(past);
            clouds.RemoveAll(past);
            covers.RemoveAll(past);
            angels.RemoveAll(past);
            areas.RemoveAll(one => !one.late && now > one.until + ItemTuning.LatePlaceMs);
            scans.RemoveAll(one => now >= one.until);
            notices.RemoveAll(one => now - one.at > ItemTuning.NoticeMs);
            log.RemoveAll(one => now - one.at > ItemTuning.LogMs);
            shields.RemoveAll(one => one.until <= now);
            if (card?.until <= now) card = null;
            Drop(ufos, slow => slow.until <= now);
            Drop(holds, hold => hold.until <= now);
            Drop(hidden, span => span.until <= now);
            Drop(uses, use => now - use.start > ItemTuning.UseMs && !incoming.Exists(one => one.use == use) && !areas.Exists(one => one.use == use));
        }

        static void Drop<TKey, TValue>(Dictionary<TKey, TValue> from, Predicate<TValue> past)
        {
            if (from.Count == 0) return;
            List<TKey> gone = null;
            foreach (var (key, value) in from) if (past(value)) (gone ??= new()).Add(key);
            if (gone != null) foreach (var key in gone) from.Remove(key);
        }
    }
}
