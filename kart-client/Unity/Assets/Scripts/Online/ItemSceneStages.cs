using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    // How each kind of item is staged, and the effects on karts that last (item-race-presenter.ts, per item and kart effect slots).
    public sealed partial class ItemScene
    {
        static string Group(int useId) => $"use:{useId}";
        static string Group(int useId, string racer) => $"use:{useId}:{racer}";
        static string Group(int useId, string racer, int shot) => $"use:{useId}:{racer}:shot:{shot}";
        static string Key(string racer, string kind, int hold = 0) => hold == 0 ? $"kart:{racer}:{kind}" : $"kart:{racer}:{kind}:{hold}";

        // ---- places

        Racer Posed(string id) => race.Of(id) is { departed: false } racer ? racer : null;

        /// <summary>A lesson's own: a board in a bubble is larger than a kart.</summary>
        internal Func<string, float> Sized;

        Placer On(string id, float lift = 0) => (double _, ref Place place) =>
        {
            if (Posed(id) is not { } racer) return false;
            place.On(racer);
            if (Sized != null) place.scale = Sized(id);
            place.position += place.up * lift;
            return true;
        };

        /// <summary>At a point, level, facing what `facing` says as soon as it says anything.</summary>
        static Placer At(Func<Vector3?> point, Func<Vector3?> facing)
        {
            Vector3? direction = null;
            return (double _, ref Place place) =>
            {
                if (point() is not { } position) return false;
                direction ??= facing();
                place.position = position;
                if (direction == null || !place.Face(direction.Value, Vector3.up)) (place.forward, place.up) = (Vector3.forward, Vector3.up);
                return true;
            };
        }

        /// <summary>Where the kart is when this is first seen; it stays there.</summary>
        Placer Where(string id)
        {
            Racer racer = null;
            Vector3 point = default, facing = default;
            return At(() =>
            {
                if (racer == null && (racer = Posed(id)) != null) (point, facing) = (racer.position, racer.rotation * Vector3.forward);
                return racer == null ? null : point;
            }, () => facing);
        }

        /// <summary>The way a racer drives when this is first asked.</summary>
        Func<Vector3?> Heading(string first, string second) => () => ((first != null ? Posed(first) : null) ?? Posed(second)) is { } racer ? racer.rotation * Vector3.forward : null;

        // ---- items

        void FireMissiles(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            Show(Group(said.useId), fx.launch, said.startMs, On(said.user));
            for (int shot = 0; shot < Mathf.Clamp(said.count, 1, 2); shot++)
            {
                double fired = said.startMs + shot * tuning.secondShotDelayMs;
                Play(fx.launchSound, fired, From(said.user), Group(said.useId));
                if (said.targets.Length == 0)
                {
                    // Nobody aimed at: straight on, then gone.
                    Pose? origin = null;
                    Show(Group(said.useId), fx.flight, fired, (double at, ref Place place) =>
                    {
                        if (origin == null && Posed(said.user) is { } user) origin = new Pose(user.position + user.rotation * Vector3.up * tuning.projectileLiftM, user.rotation);
                        if (origin is not { } from) return false;
                        place.position = from.position + from.forward * (fx.speed * (float)Math.Max(0, at - fired) / 1000);
                        return place.Point(from.forward);
                    });
                    continue;
                }
                double eta = said.etaMs > 0 ? said.etaMs : fx.flight.lifeMs;
                foreach (string target in said.targets)
                {
                    Vector3? origin = null, goal = null;
                    Show(Group(said.useId, target, shot), fx.flight, fired, fired, fired + eta + tuning.projectileHoldMs, (double at, ref Place place) =>
                    {
                        // Aimed anew at where the target is now, on a slight arc.
                        var victim = Posed(target);
                        if (victim != null) goal = victim.position + victim.rotation * Vector3.up * tuning.projectileLiftM;
                        if (origin == null && Posed(said.user) is { } user) origin = user.position + user.rotation * Vector3.up * tuning.projectileLiftM;
                        if (origin == null || goal == null) return false;
                        float done = Mathf.Clamp01((float)((at - fired) / eta));
                        place.position = Vector3.Lerp(origin.Value, goal.Value, done) + Vector3.up * (fx.arcM * 4 * done * (1 - done));
                        return place.Point(goal.Value - origin.Value + Vector3.up * (fx.arcM * 4 * (1 - 2 * done))) || place.Point(victim != null ? victim.rotation * Vector3.forward : Vector3.forward);
                    });
                }
            }
            if (fx.attach.countdownMs > 0) foreach (string target in said.targets) Attach(use, target);
        }

        /// <summary>It ticks on its victim, then bursts there.</summary>
        void Attach(Use use, string target)
        {
            var (fx, said) = (use.fx.attach, use.said);
            double arrival = said.startMs + (said.etaMs > 0 ? said.etaMs : use.fx.flight.lifeMs), blast = arrival + fx.countdownMs;
            string group = $"{Group(said.useId, target)}:attach";
            Show(group, fx.carried, arrival, arrival, blast, Pulsing(target, arrival, () => blast));
            Show(group, fx.burst, blast, Where(target));
            Play(fx.burstSound, blast, From(target), group);
        }

        void OpenField(Use use, string target, double at)
        {
            var field = use.fx.field;
            string group = $"{Group(use.said.useId, target)}:field";
            Play(field.countdownSound, at, From(target), group);
            Show(group, field.model, at + field.countdownMs, Where(target));
            Play(field.sound, at + field.countdownMs, From(target), group);
        }

        void SendUfo(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            Show(Group(said.useId), fx.depart, said.startMs, On(said.user));
            Play(fx.departSound, said.startMs, From(said.user), Group(said.useId));
            foreach (string target in said.targets)
            {
                Show(Group(said.useId, target), fx.approach, said.startMs, On(target));
                Play(fx.arriveSound, said.startMs, From(target), Group(said.useId, target));
            }
        }

        void SendBeam(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            Show(Group(said.useId), fx.depart, said.startMs, On(said.user));
            Play(fx.departSound, said.startMs, From(said.user), Group(said.useId));
            float life = fx.approach.lifeMs;
            double eta = said.etaMs > 0 ? said.etaMs : life > 0 ? life : fx.depart.lifeMs, there = said.startMs + eta;
            foreach (string target in said.targets)
            {
                Show(Group(said.useId, target), fx.approach, there - life, there - Math.Min(life, eta), there, On(target));
                Play(fx.arriveSound, there, From(target), Group(said.useId, target));
            }
        }

        void Throw(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            string group = Group(said.useId);
            double start = said.startMs, land = start + fx.flight.lifeMs;
            if (!said.extra) Play(fx.launchSound, start, From(said.user), group);
            Vector3? origin = null;
            Vector3 ahead = default, direction = default;
            Vector3 Goal() => use.placed ?? said.point ?? ahead;
            bool Known()
            {
                if (origin != null) return true;
                if (Posed(said.user) is not { } user) return false;
                var forward = user.rotation * Vector3.forward;
                (origin, ahead) = (user.position, user.position + forward * fx.fallbackDistanceM);
                direction = Goal() - user.position;
                if (direction.magnitude <= 1e-3f) direction = forward;
                return true;
            }
            // The model has the height of the throw in itself; its place slides to the point.
            Show(group, fx.flight, start, (double at, ref Place place) =>
            {
                if (!Known()) return false;
                place.position = Vector3.Lerp(origin.Value, Goal(), (float)((at - start) / fx.flight.lifeMs));
                return place.Face(direction, Vector3.up) || place.Point(direction);
            });
            Show($"{group}:set", fx.set, land, At(() => Known() ? Goal() : null, () => direction));
            Play(fx.setSound, land, said.point != null ? new Source { point = said.point } : From(said.user), $"{group}:set");
        }

        /// <summary>A mine went off, or was eaten: it leaves the track.</summary>
        void Spend(Use use)
        {
            use.spent = true;
            Cancel($"{Group(use.said.useId)}:set");
        }

        void CarryBomb(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            string group = Group(said.useId);
            Play(fx.launchSound, said.startMs, From(said.user), group);
            Start(said.user, "timeBomb", said.startMs, fx.carried.lifeMs, fx.carried, pulse: true, fromUse: true, cause: fx);
            double blast = said.startMs + fx.carried.lifeMs;
            Vector3? there = null;
            // The user tells where it burst; until then it is where the user is.
            Show(group, fx.burst, blast, At(() => use.placed ?? (there ??= Posed(said.user)?.position), () => null));
            Play(fx.burstSound, blast, From(said.user), group);
        }

        /// <summary>It stands across the road; where nobody says how that runs, the way the one drives it is meant for.</summary>
        void PlaceWall(Use use, Vector3 point, Vector3? facing)
        {
            if (use.wall != null) return;
            var (fx, said) = (use.fx, use.said);
            string group = Group(said.useId);
            double rise = said.startMs + fx.launch.lifeMs, stand = rise + fx.rise.lifeMs, fall = stand + fx.active.lifeMs;
            var heading = Heading(said.targets.Length > 0 ? said.targets[0] : null, said.user);
            var where = new Source { point = point };
            Placer There() => At(() => point, () => facing ??= heading());
            Show(group, fx.rise, rise, There());
            if (!said.extra) Play(fx.riseSound, rise, where, group);
            var (wall, end) = (Show(group, fx.active, stand, There()), Show(group, fx.end, fall, There()));
            var sound = Play(fx.endSound, fall, where, group);
            if (wall != null && end != null) (use.wall, use.wallEnd, use.wallSound) = (wall, end, sound);
        }

        void BreakWall(Use use, double at)
        {
            if (at < use.wall.show || at >= use.wall.end) return;
            use.wall.end = use.wallEnd.anchor = use.wallEnd.show = at;
            use.wallEnd.end = at + use.fx.end.lifeMs;
            if (use.wallSound != null) use.wallSound.at = at;
        }

        void RaiseCloud(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            string group = Group(said.useId);
            Show(group, fx.launch, said.startMs, On(said.user));
            Play(fx.bornSound, said.startMs, said.point == null ? From(said.user) : new Source { point = said.point }, group);
            if (said.point is not { } point) return;
            var facing = Heading(null, said.user);
            Placer There() => At(() => point, facing);
            double stand = said.startMs + fx.born.lifeMs, remove = stand + fx.stand.lifeMs;
            Show(group, fx.born, said.startMs, There());
            Show(group, fx.stand, stand, There());
            Show(group, fx.remove, remove, There());
            Play(fx.removeSound, remove, new Source { point = point }, group);
        }

        void Curse(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            Show(Group(said.useId), fx.launch, said.startMs, On(said.user));
            Play(fx.launchSound, said.startMs, From(said.user), Group(said.useId));
            double warn = said.startMs + fx.launch.lifeMs, strike = warn + fx.warning.lifeMs;
            foreach (string target in said.targets)
            {
                string group = Group(said.useId, target);
                Show(group, fx.warning, warn, On(target));
                Play(fx.warningSound, warn, From(target), group);
                if (fx.strike.model == 0) continue;
                Show(group, fx.strike, strike, On(target));
                Play(fx.strikeSound, strike, From(target), group);
            }
        }

        void Lock(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            Show(Group(said.useId), fx.launch, said.startMs, On(said.user));
            Play(fx.launchSound, said.startMs, From(said.user), Group(said.useId));
            double locked = said.startMs + fx.launch.lifeMs;
            foreach (string target in said.targets)
            {
                Show(Group(said.useId, target), fx.affect, locked, On(target));
                Play(fx.affectSound, locked, From(target), Group(said.useId, target));
            }
        }

        /// <summary>What one does to oneself or one's team. EMP and invisibility wait for KartEffect.</summary>
        void Cover(Use use)
        {
            var (fx, said) = (use.fx, use.said);
            string group = Group(said.useId);
            Play(fx.useSound, said.startMs, From(said.user), group);
            Show(group, fx.intro, said.startMs, On(said.user));
            Play(fx.introSound, said.startMs, From(said.user), group);
            if (!fx.fromUse) return;
            foreach (string racer in fx.onTargets && said.targets.Length > 0 ? said.targets : new[] { said.user })
                Start(racer, fx.effect, said.startMs + fx.delayMs, fx.durationMs, fx.model, fx.startSound, fromUse: true, cause: fx);
        }

        /// <summary>A balloon took the missile: it pops and comes back with a few lucci.</summary>
        void PopBalloon(string victim, double at)
        {
            var balloon = shared.balloon;
            if (balloon.popMs <= 0) return;
            double reborn = at + balloon.popMs;
            pops[victim] = (at, reborn);
            Play(balloon.popSound, at, From(victim));
            Show($"hit:{victim}", balloon.reborn, reborn, On(victim));
            Play(balloon.rebornSound, reborn, From(victim));
            Play(balloon.eatenSound, reborn, From(victim));
        }

        // ---- effects on karts that last

        /// <summary>
        /// One look for each racer and effect, of holds for each use: a second start while it runs only moves its end. `fromUse`: it comes from the
        /// use, which never brings back an own effect that has been ended since the key was pressed.
        /// </summary>
        void Start(string racer, string kind, double start, double durationMs, FxModel model, int sound = 0, FxModel after = null, int afterSound = 0,
            bool pulse = false, string target = null, bool fromUse = false, ItemFx cause = null, int hold = 0)
        {
            string key = Key(racer, kind, hold);
            double end = start + Math.Max(0, durationMs);
            model ??= none;
            var known = slots.GetValueOrDefault(key);
            bool runs = known != null && known.end > Math.Max(start, now) && (known.main != null ? !Ended(known.main) : known.model.model == 0);
            if (runs && (!fromUse || known.model.model == model.model))
            {
                Retime(known, Math.Max(known.end, end));
                if (target != null && known.main != null) known.main.place = Facing(racer, target);
                known.cause ??= cause;
                return;
            }
            if (fromUse && !runs && racer == race.Own?.member.playerId && cut.TryGetValue(key, out double planned) && start < planned) return;
            double begin = runs ? Math.Min(known.start, start) : start;
            if (known != null) Cancel(key);
            cut.Remove(key);
            var slot = slots[key] = new Slot { racer = racer, kind = kind, hold = hold, start = begin, end = end, model = model, cause = cause, afterModel = after, afterSound = afterSound };
            slot.main = Show(key, model, begin, begin, end, target != null ? Facing(racer, target) : pulse ? Pulsing(racer, begin, () => slot.end) : On(racer));
            if (!runs) Play(sound, begin, From(racer), key);
            PlanAfter(slot, key);
        }

        void PlanAfter(Slot slot, string key)
        {
            Finish(slot.after);
            requests.Remove(slot.afterRequest);
            slot.after = Show(key, slot.afterModel ?? none, slot.end, On(slot.racer));
            slot.afterRequest = Play(slot.afterSound, slot.end, From(slot.racer), key);
        }

        void Retime(Slot slot, double end)
        {
            slot.end = end;
            if (slot.main != null) slot.main.end = end;
            PlanAfter(slot, Key(slot.racer, slot.kind, slot.hold));
        }

        /// <summary>On a kart, turned to another one.</summary>
        Placer Facing(string racer, string target) => (double _, ref Place place) =>
        {
            if (Posed(racer) is not { } own) return false;
            place.On(own);
            if (Posed(target) is not { } other || !place.Face(other.position - own.position, place.up)) place.On(own);
            return true;
        };

        /// <summary>A bomb above the kart that ticks faster the nearer its end is.</summary>
        Placer Pulsing(string racer, double start, Func<double> end)
        {
            var ride = On(racer, tuning.timeBombLiftM);
            double phase = 0, last = start;
            return (double at, ref Place place) =>
            {
                if (!ride(at, ref place)) return false;
                float done = Mathf.Clamp01((float)((at - start) / Math.Max(1, end() - start)));
                phase += Math.Max(0, at - last) / Mathf.Lerp(tuning.timeBombPulseStartMs, tuning.timeBombPulseEndMs, done);
                last = at;
                place.scale = 1 + tuning.timeBombPulseScale * Mathf.Max(0, (float)Math.Sin(phase * 2 * Math.PI));
                return true;
            };
        }

        // ---- the list of what is seen

        /// <summary>From its beginning to its end.</summary>
        Visual Show(string group, FxModel model, double start, Placer place) => Show(group, model, start, start, start + model.lifeMs, place);

        Visual Show(string group, FxModel model, double anchor, double show, double end, Placer place)
        {
            if (model.model == 0 || !(end > show)) return null;
            var visual = new Visual { group = group, model = model.model, scale = model.scale, anchor = anchor, show = show, end = end, place = place };
            visuals.Add(visual);
            return visual;
        }

        bool Ended(Visual visual) => visual == null || visual.done || visual.end <= now;
        static void Finish(Visual visual) { if (visual != null) visual.done = true; }

        /// <summary>Ends what belongs to a group, also use:7:… for use:7.</summary>
        void Cancel(string group)
        {
            bool In(string name) => name != null && name.StartsWith(group, StringComparison.Ordinal) && (name.Length == group.Length || name[group.Length] == ':');
            foreach (var visual in visuals) if (In(visual.group)) visual.done = true;
            requests.RemoveAll(request => In(request.group));
            foreach (string key in new List<string>(slots.Keys))
                if (In(key) && slots.Remove(key, out var slot)) Finish(slot.after);
        }
    }
}
