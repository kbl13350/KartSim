using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    // Hits on the own kart: when they land, what stops them, what they do; and what the display shows of it all.
    public sealed partial class ItemRace
    {
        sealed class Span { public double from, until, shownFrom; public string key; public int variant; }
        sealed class Notice { public bool good, phone; public int item; public string text; public double at; }
        /// <summary>The talisman's arrows, to be pressed in this order.</summary>
        sealed class Seals { public int useId, done; public string[] arrows; public double until, escapeMs; public double? failedAt; }
        /// <summary>My bubble; `shut` keeps the slots locked for a while when it is over.</summary>
        sealed class Trap { public int useId, hazard; public Span shut; }
        struct Hit { public int useId, item, hazard, shot; public string user; public ItemBehaviour behaviour; public double at; public Vector3? position; public bool field; }
        /// <summary>Area: it stays there and can land later. Targeted: now or never. Track: one of the track's own hazards.</summary>
        enum Source { Area, Targeted, Track }

        readonly HashSet<(int use, int shot)> reported = new();
        readonly HashSet<int> balloonSpent = new();
        readonly List<Span> locks = new(), clouds = new(), covers = new(), angels = new();
        readonly List<Notice> notices = new();
        readonly List<ItemFeed.LogLine> log = new();
        readonly List<(string player, int[] slots, double from, double until)> scans = new();
        readonly ItemFeed feed = new();

        double ufoFrom, ufoUntil;
        (Vector3 place, double at)? swept;                      // the last look at the areas
        bool blueShield;
        int boosterToken, pullToken, lucci;
        string pulled;
        Trap trapped;
        Seals seals;
        (int item, double until)? card;
        int? animalIcon;
        double? abuseUntil, reorderAt, flashAt, lucciAt;

        // ---- when they land

        /// <summary>All that was to land until then, one after the other.</summary>
        void Land(double until)
        {
            while (true)
            {
                int next = -1;
                for (int i = 0; i < incoming.Count; i++) if (incoming[i].at <= until && (next < 0 || incoming[i].at < incoming[next].at)) next = i;
                if (next < 0) return;
                var hit = incoming[next];
                incoming.RemoveAt(next);
                if (!hit.warnOnly) Resolve(new Hit { useId = hit.use.id, item = hit.use.item, user = hit.use.user, behaviour = hit.behaviour, at = hit.at, hazard = -1, shot = hit.shot, position = race.Own.position }, Source.Targeted);
            }
        }

        void DropBombs()
        {
            for (int i = 0; i < bombs.Count;)
            {
                var bomb = bombs[i];
                if (bomb.use == null || now < bomb.at) { i++; continue; }
                bombs.RemoveAt(i);
                if (uses.ContainsKey(bomb.use.id)) Place(bomb.use, AreaOf(bomb.use.id), race.Own.position);
            }
        }

        void CheckAreas()
        {
            if (physics.Suspended || physics.Immune) { swept = null; return; }
            var place = race.Own.position;
            double elapsed = swept is { } last ? now - last.at : 0;
            var came = elapsed is > 0 and <= ItemTuning.AreaSweepMs ? ItemTuning.CameFrom(swept.Value.place, place, elapsed) : null;
            swept = (place, now);
            Spot to = Spot.Of(place);
            Spot? from = came is { } before ? Spot.Of(before) : null;
            for (int i = 0; i < areas.Count;)
            {
                var area = areas[i];
                if (Reached(area, from, to, elapsed) is { } at) Resolve(new Hit { useId = area.use.id, item = area.use.item, user = area.use.user, behaviour = area.behaviour, at = at, hazard = -1, shot = -1, position = area.point?.Unity }, Source.Area);
                if (i < areas.Count && areas[i] == area) i++;
            }
        }

        /// <summary>When the kart got into it, on the part of its way since the last look during which it was there; null: it did not.</summary>
        double? Reached(Area area, Spot? origin, Spot here, double elapsed)
        {
            if (area.point is not { } point || reported.Contains((area.use.id, 0))) return null;
            bool late = area.late;
            area.late = false;
            double armed = Math.Max(area.from, area.ownerFrom);
            if (now < armed || !late && now > area.until + ItemTuning.LatePlaceMs) return null;
            // Placed late, or after a jump of the kart, it is looked at once, where the kart is.
            double start = origin != null && !late ? Math.Max(armed, now - elapsed) : now, end = late ? now : Math.Min(now, area.until);
            if (start > end) return null;
            double Part(double time) => 1 - (now - time) / elapsed;
            Spot from = origin is { } a ? ItemTuning.On(a, here, Part(start)) : here, to = origin is { } b ? ItemTuning.On(b, here, Part(end)) : here;
            if (area.cloud is { } cloud) return ItemTuning.WentThroughCloud(from.Unity, to.Unity, point.Unity, cloud.facing, cloud.up) ? end : null;
            if (ItemTuning.Entry(from, to, point, area.radius) is not { } entry) return null;
            // Already in it at the last look: that hit was refused, and is tried again as long as the kart stays in there.
            if (entry == 0 && origin != null && Part(start) <= 0) return (to - point).Length <= area.radius ? end : null;
            return start + entry * (end - start);
        }

        /// <summary>A burst is looked at once, whatever happens then; a field or a siren waits until the kart is free again.</summary>
        void CheckArounds()
        {
            bool busy = physics.Suspended || physics.Immune;
            for (int i = 0; i < arounds.Count;)
            {
                var one = arounds[i];
                if (now < one.from) { i++; continue; }
                bool spent = reported.Contains((one.use.id, 0)) || !one.once && now > one.until;
                if (spent || one.once) arounds.RemoveAt(i);
                else i++;
                if (spent || !one.once && busy) continue;
                if (one.behaviour.family == "siren" && ShieldAt(me, "shield", now) != null) continue;   // kept off, and the shield is not spent
                if (race.Of(one.kart)?.position is not { } center || Vector3.Distance(race.Own.position, center) > one.radius) continue;
                Resolve(new Hit { useId = one.use.id, item = one.use.item, user = one.use.user, behaviour = one.behaviour, at = one.once ? one.from : now, hazard = -1, shot = -1, position = center, field = one.field },
                    one.once ? Source.Targeted : Source.Area);
            }
        }

        // ---- what becomes of a hit

        /// <summary>
        /// Decides a hit, lets it act and reports it. Nothing is reported that did not show: when the kart cannot take the effect now
        /// (it is in the air, held by a barricade), an area or a hazard may still catch it later, and what flew here is reported as blocked.
        /// </summary>
        void Resolve(Hit hit, Source source)
        {
            var key = (hit.useId, Math.Max(0, hit.shot));
            if (hit.useId > 0 && reported.Contains(key)) return;
            var roll = new ItemPassives.Roll { raceId = race.Race.raceId, victim = me, track = race.Race.trackId, useId = hit.useId, hazard = Math.Max(0, hit.hazard), item = hit.item };
            var worn = hit.field ? null : passives.Defence(roll);
            string softened = hit.field || worn != null ? null : passives.Softened(roll, balloonSpent.Contains(hit.useId));
            var shield = ShieldAt(me, "shield", hit.at, true);
            var verdict = ItemTuning.Decide(hit.behaviour, new ItemTuning.Defences
            {
                immune = physics.Immune, shield = shield != null, angel = angels.Exists(one => one.from <= hit.at && hit.at < one.until),
                invincible = ShieldAt(me, "invincible", hit.at) != null, suspended = physics.Suspended,
            }, worn, softened);
            if (!verdict.blocked && verdict.variant == null && hit.behaviour.effect == "trap" && passives.QuickEscape(roll)) verdict.variant = "quick";
            if (!verdict.blocked && !Act(hit, verdict.variant))
            {
                if (source != Source.Targeted) return;
                verdict = new ItemTuning.Verdict { blocked = true };
            }
            if (hit.useId > 0) reported.Add(key);
            if (verdict.variant == "balloon") balloonSpent.Add(hit.useId);
            if (verdict.by == "shield" && !verdict.keepsShield) RemoveShield(shield, now);
            var fields = new JObject { ["useId"] = hit.useId, ["itemId"] = hit.item, ["result"] = verdict.blocked ? "blocked" : "hit" };
            if (verdict.by != null) fields["by"] = verdict.by;
            if (verdict.variant != null) fields["variant"] = verdict.variant;
            if (hit.hazard >= 0) fields["hazardId"] = hit.hazard;
            if (hit.shot >= 0) fields["shot"] = hit.shot;
            Send("hit", fields, answer => { if (answer.removed) RemoveObject(hit.useId); });
            // A trap is spent on whom it catches or who eats it; a water mine goes off whatever stopped it.
            if (hit.behaviour.target == "placed" && hit.useId > 0 && verdict.by != "escape" && !Burst(hit.useId, now) && (!verdict.blocked || verdict.by == "eat"))
                areas.RemoveAll(one => one.use.id == hit.useId);
            double at = now;
            Show(() => scene.Hit(new ItemHit { useId = hit.useId, item = hit.item, shot = hit.shot, victim = me, user = hit.user, by = verdict.by, variant = verdict.variant, blocked = verdict.blocked, atMs = at, position = hit.position }));
            // The physics knows only one hold, however many hits hold the kart; each of them is seen.
            if (!verdict.blocked && hit.behaviour.effect == "hold") Effect(me, "hold", hit.at, hit.behaviour.effectMs, hit.item, hold: hit.useId);
            if (hit.useId == 0 || hit.user == null) return;
            AddLog(hit.user, me, hit.item, verdict.blocked, now);
            if (!verdict.blocked) AddNotice(new Notice { item = hit.item, text = NameOf(hit.user), phone = Member(hit.user)?.phone == true, at = now });
        }

        static double EffectMs(ItemInfo info, ItemBehaviour behaviour, string variant) => variant switch
        {
            "balloon" or "small" => info?.Life("AffectSmall"),
            "headband" => info?.Life("HeadBandAffect"),
            "bonus" => info?.Life("BonusAffect"),
            "quick" => ItemTuning.QuickEscapeMs,
            _ => null,
        } ?? behaviour.effectMs;

        /// <summary>false: the kart cannot take it now.</summary>
        bool Act(in Hit hit, string variant)
        {
            var behaviour = hit.behaviour;
            string kind = behaviour.effect;
            double at = hit.at, lasts = hit.field ? behaviour.effectMs : EffectMs(catalog.Get(hit.item), behaviour, variant);
            if (ItemTuning.IsPhysics(kind))
            {
                var options = new JObject { ["elapsedMs"] = Math.Max(0, now - at) };
                if (kind == "trap")
                {
                    options["escapeImmunityMs"] = behaviour.escapeShieldMs ?? 0;
                    options["afterBoost"] = behaviour.afterBoost;
                    if (behaviour.escapeMinimumMs != null) options["escapeMinimumMs"] = behaviour.escapeMinimumMs;
                    if (variant == "quick") options["quick"] = true;
                }
                if (kind == "reverse" && behaviour.reverseMode != null) options["mode"] = behaviour.reverseMode;
                if (kind is "reverse" or "slow" or "shrink") options["source"] = hit.item;
                if (kind == "hold") options["source"] = hit.useId;
                if (!physics.Apply(kind, lasts, options)) return false;
                if (kind == "trap") trapped = new Trap { useId = hit.useId, hazard = hit.useId == 0 ? hit.hazard : -1 };
                if (hit.item == ItemIdx.Ufo && kind == "slow") (ufoFrom, ufoUntil) = (at, Math.Max(ufoUntil, at + lasts));
                if (behaviour.family == "talisman" && kind == "hold") DrawSeals(hit, at + lasts);
            }
            else if (kind == "cloud")
                clouds.Add(new Span { from = at, until = at + behaviour.effectMs * passives.Cloud.duration, variant = behaviour.overlay == "darkCloud" ? 1 : 0 });
            else if (kind == "lock")
                locks.Add(new Span { from = at, until = at + behaviour.effectMs, shownFrom = at });
            if (behaviour.overlay != null && kind != "cloud") covers.Add(new Span { from = at, until = at + (behaviour.overlayMs ?? lasts), key = behaviour.overlay });
            if (behaviour.lockMs is > 0 and var held) locks.Add(new Span { from = at, until = at + held, shownFrom = at, key = $"talisman:{hit.useId}" });
            // Locked from the hit on, as the server counts it, even out of the bubble early; it shows from the bubble's end.
            if (behaviour.postLockMs is > 0 and var after)
            {
                var shut = new Span { from = at, until = at + lasts + after, shownFrom = at + lasts };
                locks.Add(shut);
                if (trapped?.useId == hit.useId) trapped.shut = shut;
            }
            if (aiming != null && aiming.item != ItemIdx.Angel && (kind == "lock" || (behaviour.lockMs > 0 || behaviour.postLockMs > 0) && Locked)) StopAiming();
            return true;
        }

        void AddAngel(string key, double from, double until)
        {
            if (angels.Find(one => one.key == key) is { } known) (known.from, known.until) = (Math.Min(known.from, from), Math.Max(known.until, until));
            else angels.Add(new Span { key = key, from = from, until = until });
        }

        /// <summary>The one of those running that ends last.</summary>
        Span Newest(List<Span> spans)
        {
            Span found = null;
            foreach (var one in spans) if (one.from <= now && now < one.until && (found == null || one.until > found.until)) found = one;
            return found;
        }

        // ---- the talisman

        static readonly string[] Arrows = { "left", "right", "up", "down" };

        /// <summary>It holds the kart; its five arrows in the right order, which follows from the use, let it go early.</summary>
        void DrawSeals(in Hit hit, double until)
        {
            uint seed = ItemPassives.Hash($"{race.Race.raceId}|{hit.useId}|talisman");
            var arrows = new string[ItemTuning.TalismanArrows];
            for (int i = 0; i < arrows.Length; i++) arrows[i] = Arrows[seed >> i * 2 & 3];
            seals = new Seals { useId = hit.useId, arrows = arrows, until = until, escapeMs = hit.behaviour.escapeShieldMs ?? 0 };
            physics.TakeDirectionPresses();   // those from before do not count
        }

        void UpdateTalisman()
        {
            if (seals is not { } drawn) return;
            if (now >= drawn.until) { seals = null; return; }
            foreach (var (direction, _) in physics.TakeDirectionPresses())
            {
                if (direction != drawn.arrows[drawn.done])
                {
                    (drawn.done, drawn.failedAt) = (0, now);
                    Show(() => scene.Sound(ItemIdx.Talisman, "입력실패"));
                    continue;
                }
                drawn.done++;
                Show(() => scene.Sound(ItemIdx.Talisman, "입력성공"));
                if (drawn.done < drawn.arrows.Length) continue;
                physics.EscapeHold(drawn.escapeMs, drawn.useId);
                EndEffect(me, "hold", hold: drawn.useId, at: Math.Min(drawn.until, now + drawn.escapeMs));
                EndTalismanLock(drawn.useId, now + drawn.escapeMs);
                seals = null;
                Send("escape", new JObject { ["useId"] = drawn.useId });
                return;
            }
        }

        void EndTalismanLock(int useId, double until)
        {
            foreach (var one in locks) if (one.key == $"talisman:{useId}") one.until = Math.Min(one.until, until);
        }

        // ---- on the karts

        /// <summary>What the physics began and ended on the own kart.</summary>
        void ShowOwnEffects()
        {
            foreach (var (kind, phase, _, reason) in physics.TakeEvents())
            {
                if (kind == "hold" && (phase == "start" || physics.LeftMs(kind) > 0)) continue;   // shown with its hit; another one goes on
                if (phase == "start")
                {
                    // Reckoned from this frame, for the physics still stands where the last one left it. What is over already gets no time.
                    var (since, length) = physics.Running(kind) ?? default;
                    Effect(me, kind, now - since, length);
                    continue;
                }
                EndEffect(me, kind);
                if (kind == "slow" && !UnderUfo) ufoUntil = 0;
                if (kind == "trap") LeaveBubble(reason);
                if (kind == "hold" && seals != null)
                {
                    if (reason == "escaped") EndTalismanLock(seals.useId, now);
                    seals = null;
                }
            }
            double shield = physics.EscapeShieldLeftMs;
            if (shield > 0 == blueShield) return;
            blueShield = !blueShield;
            if (blueShield) Effect(me, "escapeShield", now, shield);
            else EndEffect(me, "escapeShield");
        }

        /// <summary>Out of the bubble early: the others end it too.</summary>
        void LeaveBubble(string reason)
        {
            var bubble = trapped;
            trapped = null;
            if (bubble == null || reason != "escaped" || ended) return;
            if (bubble.shut is { } shut && now < shut.shownFrom)
            {
                // The lock has its full time after the bubble, whenever that ends.
                shut.until -= shut.shownFrom - now;
                shut.shownFrom = now;
            }
            if (bubble.useId == 0 && bubble.hazard < 0) return;
            var fields = new JObject { ["useId"] = bubble.useId };
            if (bubble.useId == 0) fields["hazardId"] = bubble.hazard;
            Send("escape", fields);
        }

        void Effect(string playerId, string kind, double start, double lasts, int item = 0, string target = null, bool visible = false, int hold = 0) =>
            Show(() => scene.KartEffect(playerId, kind, start, lasts, target, visible, item, hold));
        void EndEffect(string playerId, string kind, bool tail = true, int hold = 0, double? at = null) => Show(() => scene.EndKartEffect(playerId, kind, tail, hold, at));

        /// <summary>0 for the item an effect is known from, else the item, for the scene to show that one's look.</summary>
        static int Cause(int item, int classic) => item == classic ? 0 : item;
        static bool Classic(string kind, int item) => kind switch
        {
            "trap" => item is ItemIdx.WaterBomb or ItemIdx.WaterFly or ItemIdx.TimeBomb or ItemIdx.WaterMine,
            "spin" => item == ItemIdx.Banana,
            "launch" => item is ItemIdx.Rocket or ItemIdx.GuideRocket or ItemIdx.RandomRocket or ItemIdx.Mine,
            "reverse" => item == ItemIdx.Devil,
            "slow" => item == ItemIdx.Ufo,
            "shrink" => item == ItemIdx.Snowman,
            "barrier" => item == ItemIdx.Barricade,
            _ => false,
        };

        // ---- on the display

        void AddLog(string attacker, string victim, int item, bool failed, double at)
        {
            log.Add(new ItemFeed.LogLine { attacker = NameOf(attacker), victim = NameOf(victim), item = item, failed = failed, team = race.Team && Member(attacker)?.team is 1 or 2 ? Member(attacker).team.Value : 0, at = at,
                attackerPhone = Member(attacker)?.phone == true, victimPhone = Member(victim)?.phone == true });
            if (log.Count > ItemTuning.LogRows) log.RemoveAt(0);
        }

        /// <summary>One line for all that one use of mine caught at about the same time.</summary>
        void AddGoodNotice(Usage use, int item, string victim, double at)
        {
            if (use != null)
            {
                if (!use.victims.Contains(victim)) use.victims.Add(victim);
                if (use.notice != null && at - use.notice.at <= ItemTuning.SameNoticeMs && notices.Contains(use.notice))
                {
                    string first = NameOf(use.victims[0]);
                    use.notice.text = use.victims.Count > 1 ? $"{first} 等{use.victims.Count}人" : first;
                    return;
                }
            }
            var notice = new Notice { good = true, item = item, text = NameOf(victim), phone = Member(victim)?.phone == true, at = at };
            if (use != null) use.notice = notice;
            AddNotice(notice);
        }

        void AddNotice(Notice notice)
        {
            notices.Add(notice);
            if (notices.Count > ItemTuning.NoticeRows) notices.RemoveAt(0);
        }

        /// <summary>This frame's display (hudState of the web's controller).</summary>
        internal ItemFeed Feed(double at)
        {
            now = at;
            var (held, rounds) = slots.Shown;
            bool acts = CanAct && aiming == null;
            feed.now = at;
            feed.slots = held;
            feed.slotRounds = Array.Exists(rounds, left => left > 0) ? rounds : null;
            feed.slotIcons = null;
            if (Array.IndexOf(held, ItemIdx.AnimalBooster) >= 0 && (animalIcon ?? catalog.AnimalIcon(passives.Kart)) is { } icon)
                feed.slotIcons = Array.ConvertAll(held, item => item == ItemIdx.AnimalBooster ? icon : (int?)null);
            (feed.slotChangers, feed.itemChangers) = (cards.SlotCards, cards.ItemCards);
            (feed.slotUsable, feed.itemUsable) = (acts && cards.CanSwap(held), acts && cards.CanChange(held, Locked));
            feed.reorder = reorderAt is { } began && at - began < ItemTuning.ReorderMs ? (float)((at - began) / ItemTuning.ReorderMs) : null;
            Span shut = null;
            foreach (var one in locks) if (one.shownFrom <= at && one.from <= at && at < one.until && (shut == null || one.until > shut.until)) shut = one;
            feed.lockLeftMs = shut?.until - at;
            feed.timeBombLeftMs = null;
            foreach (var bomb in bombs) feed.timeBombLeftMs = Math.Min(feed.timeBombLeftMs ?? double.PositiveInfinity, Math.Max(0, bomb.at - at));
            var reticle = AimAt();
            feed.aim = reticle != null ? aiming.phase : null;
            feed.aimAt = reticle ?? default;
            feed.aimProgress = feed.aim == "inrange" ? Mathf.Clamp01((float)(((aiming.lostAt ?? at) - aiming.since) / ItemTuning.AimLockMs)) : 0;
            feed.warning = null;
            double soonest = double.PositiveInfinity;
            foreach (var one in incoming) if (one.warning != null && at < one.at && one.at < soonest) (feed.warning, soonest) = (one.warning, one.at);
            var cloud = Newest(clouds);
            (feed.cloud, feed.cloudVariant) = (cloud != null ? (float)passives.Cloud.opacity : 0, cloud?.variant ?? 0);
            Span cover = null;
            foreach (var one in covers) if (one.from <= at && at < one.until && (cover == null || one.from >= cover.from)) cover = one;
            (feed.overlay, feed.overlayUntil, feed.overlayOpacity) = (cover?.key, cover?.until ?? 0, 1);
            feed.abuseUntil = at < abuseUntil ? abuseUntil : null;
            feed.startItemFlash = at - flashAt < ItemTuning.FlashMs ? flashAt : null;
            (feed.lucciAt, feed.lucci) = at - lucciAt < ItemTuning.LucciMs ? (lucciAt, lucci) : ((double?)null, 0);
            feed.infoCard = at < card?.until ? card.Value.item : null;
            // The boards of the countdown.
            feed.tutorial = started || ended ? null : race.Team ? "avoidTeamkill" : cards.HoldsAny ? "changer" : null;
            var drawn = at < seals?.until ? seals : null;
            (feed.talisman, feed.talismanDone, feed.talismanFailedAt) = (drawn?.arrows, drawn?.done ?? 0, drawn?.failedAt);
            feed.notices.Clear();
            foreach (var one in notices) feed.notices.Add(new ItemFeed.Notice { good = one.good, item = one.item, text = one.text, at = one.at, phone = one.phone });
            feed.log.Clear();
            feed.log.AddRange(log);
            feed.scan.Clear();
            foreach (var one in scans) if (one.from <= at && at < one.until) feed.scan.Add(new ItemFeed.Scan { playerId = one.player, slots = one.slots });
            return feed;
        }
    }
}
