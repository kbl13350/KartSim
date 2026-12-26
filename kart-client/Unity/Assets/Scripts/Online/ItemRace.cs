using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>
    /// This player's item race, after client/src/item/item-race-controller.ts, whose order and rules it keeps: it mirrors the slots and
    /// cards the game server holds, turns the item keys into requests, aims, puts every use on the common startAt timeline, decides
    /// what each hit does to the own kart (the victim's client decides, the server checks) and tells scene and display what to show.
    /// Nothing in here may stop the race: every way in catches what goes wrong.
    /// </summary>
    public sealed partial class ItemRace : IItemRace
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Register() => Parts.NewItemRace = (race, physics, scene, display) => new ItemRace(race, physics, scene, display, ItemCatalog.Current);

        sealed class Aiming { public int item; public string phase = "aiming", target, sounding; public double since; public double? lostAt; }

        /// <summary>A lesson's own: how far one can aim, and how its magnet pulls (LocalItems).</summary>
        internal float AimRange = ItemTuning.AimRange;
        internal JObject PullOptions;

        readonly IRaceView race;
        readonly IItemPhysics physics;
        readonly IItemScene scene;
        readonly IItemDisplay display;
        readonly ItemCatalog catalog;
        readonly ItemPassives passives;
        readonly string me;
        readonly ItemSlots slots;
        readonly ItemChangers cards = new();

        double now;                               // race time of the running call
        bool started, ended, disposed, resyncing;
        int[] shownSlots;
        Aiming aiming;
        readonly List<(string, Vector3)> ahead = new();

        // The way of the kart since the last frame, for boxes and hazards.
        Vector3? was;
        double wasAt;
        readonly List<int> taken = new();
        readonly Dictionary<int, (bool inside, double at)> hazards = new();

        // Answers and events that come while something in here runs wait until it is through.
        int running;
        readonly Queue<Action> waiting = new();

        internal ItemRace(IRaceView race, IItemPhysics physics, IItemScene scene, IItemDisplay display, ItemCatalog catalog)
        {
            (this.race, this.physics, this.scene, this.display, this.catalog) = (race, physics, scene, display, catalog);
            me = race.Link.PlayerId;
            now = race.RaceMs;
            slots = new ItemSlots(physics.SlotCapacity);
            shownSlots = slots.Now;
            passives = new ItemPassives(catalog, Member(me)?.equipment?.itemIds);
            race.Link.Item += Receive;
        }

        /// <summary>Until the own finish, or until the server ends the race for those who are still on the way.</summary>
        bool Racing => race.RaceMs >= 0 && !race.Own.finished && race.Race.raceOverAt == null;
        bool CanAct => !disposed && !ended && Racing && !physics.Suspended;

        // ---- the ways in

        public void Update(double raceMs) => Run("道具赛更新失败", () =>
        {
            now = raceMs;
            if (Racing) started = true;
            else if (started && !ended) EndOwnRace();
            Move();
            RunTimed();
            if (Racing && !ended)
            {
                UpdateAim();
                Land(now);
                DropBombs();
                CheckAreas();
                CheckArounds();
                UpdateTalisman();
            }
            Pull();
            ShowOwnEffects();
            ShowBlueShields();
            Forget();
        });

        public void Present(double raceMs)
        {
            Run("道具场景更新失败", () => scene?.Show(race, raceMs));
            Run("道具界面更新失败", () => display?.Show(Feed(raceMs)));
        }

        internal bool DevLocked => aiming?.phase == "ontarget";
        internal bool DevThreatened => incoming.Exists(one => one.at > now && one.at - now < 1000);
        internal int DevFirst => slots.Now[0];

        /// <summary>A press of an aimed item begins to aim and its release fires; every other item goes off at the press.</summary>
        public void Use(bool down) => Command(() =>
        {
            if (down)
            {
                if (!CanAct || aiming != null || cards.Changing) return;
                if (catalog.Get(slots.Now[0]) is not { } info || !Usable(info.idx)) return;
                if (info.behaviour.use != "aim") { Fire(info); return; }
                aiming = new Aiming { item = info.idx, since = now };
                UpdateAim();
            }
            else
            {
                UpdateAim();   // the last frame may lie before the moment of the lock
                if (aiming is not { } aim) return;
                StopAiming();
                var info = catalog.Get(aim.item);
                string target = aim.phase == "ontarget" ? aim.target : null;
                if (target == null) AimSound(info, 3, false);
                Fire(info, target);
            }
        });

        public void Cancel() => Command(StopAiming);

        void StopAiming()
        {
            if (aiming == null) return;
            aiming = null;
            Show(() => scene.StopSound("item-aim"));
        }

        /// <summary>Alt: the first two items change places.</summary>
        public void Swap() => Command(() =>
        {
            if (!CanAct || aiming != null || cards.Changing || !cards.CanSwap(slots.Now)) return;
            int token = slots.Begin(true);
            cards.BeginSwap();
            ApplySlots();
            reorderAt = now;
            Show(() => scene.Sound(0, "slot_changer"));
            Send("swap", null, answer =>
            {
                cards.EndSwap(answer.changers);
                NoteIcons(answer);
                slots.Confirm(answer, token);
                ApplySlots();
            }, error =>
            {
                cards.EndSwap();
                slots.Reject(token);
                ApplySlots();
                Resync(error, true);
            });
        });

        /// <summary>Z: the server draws another item for the first slot. Nobody knows which, so nothing changes before the answer.</summary>
        public void Change() => Command(() =>
        {
            if (!CanAct || aiming != null || cards.Changing || slots.Busy || !cards.CanChange(slots.Now, Locked)) return;
            cards.BeginChange();
            Show(() => scene.Sound(0, "slot_changer"));
            Send("change", null, answer =>
            {
                cards.EndChange(answer.changers);
                NoteIcons(answer);
                slots.Confirm(answer);
                ApplySlots();
            }, error =>
            {
                cards.EndChange();
                Resync(error, true);
            });
        });

        public void Dispose()
        {
            if (disposed) return;
            StopAiming();
            race.Link.Item -= Receive;
            disposed = true;
            waiting.Clear();
            Guard("道具界面关闭失败", () => display?.Hide());
        }

        void Command(Action work) => Run("道具按键处理失败", () => { now = race.RaceMs; work(); });

        // ---- the kart moves

        /// <summary>Takes boxes and steps on the track's own hazards along the way since the last frame.</summary>
        void Move()
        {
            var at = race.Own.position;
            var from = ItemTuning.CameFrom(was, at, now - wasAt);
            (was, wasAt) = (at, now);
            if (scene == null) return;
            bool open = Racing && !ended && !physics.Suspended;
            if (open)
            {
                taken.Clear();
                scene.TakeBoxes(from ?? at, at, now, taken);
                foreach (int box in taken) TakeBox(box);
            }
            foreach (var hazard in scene.Hazards)
            {
                if (scene.HazardPosition(hazard.id) is not { } place) continue;
                if (!hazards.TryGetValue(hazard.id, out var before)) before.at = double.NegativeInfinity;
                bool inside = Vector3.Distance(at, place) <= hazard.radius, entered = !before.inside && (inside || ItemTuning.WentThrough(from, at, place, hazard.radius));
                // Who is let go inside one has to leave it first, so `inside` goes on while nothing counts.
                bool fires = entered && open && !physics.Immune && now - before.at >= ItemTuning.HazardAgainMs;
                hazards[hazard.id] = (inside, fires ? now : before.at);
                if (fires) StepOn(hazard.id, hazard.item, place);
            }
        }

        internal void TakeBox(int box)
        {
            if (ended || !Racing) return;
            Send("cube", new JObject { ["cubeId"] = box, ["capacity"] = slots.Capacity }, Granted, error => Resync(error, false));
        }

        void Granted(ItemEvent grant)
        {
            cards.Confirm(grant.changers);
            NoteIcons(grant);
            slots.Confirm(grant);
            ApplySlots();
            if (grant.item < 0 && grant.reason == "abusing") abuseUntil = now + ItemTuning.AbuseMs;
        }

        internal void StepOn(int hazard, int item, Vector3? place = null)
        {
            if (ended || !Racing || catalog.Get(item) is not { } info) return;
            Resolve(new Hit { item = item, hazard = hazard, shot = -1, behaviour = info.behaviour, at = now, position = place ?? race.Own.position }, Source.Track);
        }

        // ---- aiming

        void UpdateAim()
        {
            if (aiming is not { } aim) return;
            if (!CanAct || slots.Now[0] != aim.item || !Usable(aim.item)) { StopAiming(); return; }
            ahead.Clear();
            bool pulls = aim.item is ItemIdx.Magnet or ItemIdx.SuperMagnet;   // these also reach for mates, whom a ghost does not hide
            foreach (var member in race.Race.roster)
                if (member.playerId != me && race.Of(member.playerId) is { departed: false, finished: false } racer && (Mates(me, member.playerId) ? pulls : !Hidden(member.playerId)))
                    ahead.Add((member.playerId, racer.position));
            // Along the view, not the kart: a drift turns the kart but not where one looks.
            var axis = race.Camera != null ? ItemTuning.Level(race.Camera.transform.forward, race.Own.rotation * Vector3.up) : race.Own.rotation * Vector3.forward;
            string found = ItemTuning.Aim(race.Own.position, axis, ahead, aim.target, AimRange);
            if (found != null && found == aim.target)
            {
                aim.since += now - (aim.lostAt ?? now);
                aim.lostAt = null;
            }
            // A bend or a jump keeps the aim but does not complete it; who is hidden or gone is lost at once.
            else if (aim.target != null && ahead.Exists(one => one.Item1 == aim.target) && now - (aim.lostAt ??= now) < ItemTuning.AimLostMs) return;
            else (aim.target, aim.since, aim.lostAt, aim.phase) = (found, now, null, found != null ? "inrange" : "aiming");
            if (aim.phase == "inrange" && now - aim.since >= ItemTuning.AimLockMs) aim.phase = "ontarget";
            if (aim.sounding == aim.phase) return;
            aim.sounding = aim.phase;
            AimSound(catalog.Get(aim.item), aim.phase switch { "aiming" => 0, "inrange" => 1, _ => 2 }, true);
        }

        void AimSound(ItemInfo info, int which, bool loop)
        {
            string stem = info.State("Aim")?.auxFx is { } stems && which < stems.Length ? stems[which] : new[] { "aiming", "inrange", "ontarget", "misfire" }[which];
            if (loop) Show(() => scene.Sound(info.idx, stem, null, "item-aim", true));
            else Show(() => scene.Sound(info.idx, stem));
        }

        /// <summary>The reticle on the 1600 x 900 stage: on the target, else on the road ahead; null when that is behind the camera.</summary>
        Vector2? AimAt()
        {
            if (aiming == null || race.Camera == null) return null;
            var own = race.Own;
            var point = aiming.target != null && race.Of(aiming.target) is { } target ? target.position + target.rotation * Vector3.up * ItemTuning.ReticleLift
                : own.position + own.rotation * Vector3.forward * ItemTuning.ReticleAhead;
            var at = race.Camera.WorldToViewportPoint(point);
            return at.z > 0 ? new Vector2(at.x * 1600, (1 - at.y) * 900) : null;
        }

        // ---- using an item

        bool Locked => Newest(locks) != null;
        /// <summary>Not in a bubble, in the air or held; under a slot lock only the angel.</summary>
        bool Usable(int item) => physics.CanUseItem && (item == ItemIdx.Angel || !Locked);

        void Fire(ItemInfo info, string target = null)
        {
            var behaviour = info.behaviour;
            var own = race.Own;
            var fields = new JObject { ["itemId"] = info.idx };
            if (target != null) fields["targetId"] = target;
            var forward = own.rotation * Vector3.forward;
            if (behaviour.use == "drop")
            {
                // These lie in a row across the road.
                if (info.idx is ItemIdx.Mine or ItemIdx.WaterMine) fields["axis"] = ItemEvent.ToWire(ItemTuning.RoadAxis(forward, own.rotation * Vector3.up));
                fields["point"] = ItemEvent.ToWire(own.position - forward * (behaviour.distance ?? 4));
            }
            else if (behaviour.use == "throw")
            {
                Vector3? road = null;
                if (!behaviour.rolling) Guard("水炸弹落点路线采样失败", () => road = physics.RouteAhead(behaviour.distance ?? ItemTuning.WaterBombAhead));
                fields["point"] = ItemEvent.ToWire(ItemTuning.BombPoint(own, behaviour, road));
            }
            int token = slots.Begin(false);
            ApplySlots();
            var undo = StartOwn(info, token, target);
            if (behaviour.family == "timeBomb")
            {
                bombs.Add(new Bomb { token = token, at = now + behaviour.delayMs, delay = behaviour.delayMs });
                Effect(me, "timeBomb", now, behaviour.delayMs, Cause(info.idx, ItemIdx.TimeBomb));
            }
            Send("use", fields, used =>
            {
                cards.Confirm(used.changers);
                NoteIcons(used);
                slots.Confirm(used, token);
                ApplySlots();
                Record(used, true);
                // Each bomb follows its own use's timeline.
                if (bombs.Find(one => one.token == token) is { } bomb && uses.TryGetValue(used.useId, out var use)) (bomb.use, bomb.at) = (use, use.start + bomb.delay);
            }, error =>
            {
                slots.Reject(token);
                ApplySlots();
                Guard("道具使用撤回失败", () => undo?.Invoke());
                if (bombs.RemoveAll(one => one.token == token) > 0)
                {
                    double last = double.NegativeInfinity;
                    foreach (var bomb in bombs) last = Math.Max(last, bomb.at);
                    if (last > now) Effect(me, "timeBomb", now, last - now);
                    else EndEffect(me, "timeBomb");
                }
                Resync(error, true);
            });
        }

        /// <summary>
        /// What my own item does from the key press on, before the answer. Returns what a refusal takes back: a boost or pull of this very
        /// use, and the shield, angel or golden shield it opened unless a hit has already spent it.
        /// </summary>
        Action StartOwn(ItemInfo info, int token, string target)
        {
            var behaviour = info.behaviour;
            Action undo = null;
            void Boost(double? durationMs = null)
            {
                if (!physics.StartBooster(behaviour.boosterKind ?? "item", durationMs)) return;
                boosterToken = token;
                undo += () =>
                {
                    if (boosterToken != token) return;   // a later booster goes on
                    boosterToken = 0;
                    physics.CancelBooster();
                };
            }
            void Protect(double durationMs, string kind = "shield", double delayMs = 0)
            {
                var mine = StartShield(me, info.idx, kind, now + delayMs, durationMs);
                undo += () => RemoveShield(mine, now);
            }
            double from = now + behaviour.delayMs;
            switch (behaviour.effect)
            {
                case "boost":
                    Boost();
                    break;
                case "shield":
                    Protect(behaviour.shieldMs ?? behaviour.effectMs);
                    if (behaviour.boosterKind != null) Boost();
                    break;
                case "invincible":
                    Protect(behaviour.effectMs, "invincible", behaviour.delayMs);
                    break;
                case "angel":
                    string key = $"own:{token}";
                    AddAngel(key, from, from + behaviour.effectMs);
                    Effect(me, "angel", from, behaviour.effectMs);
                    undo += () =>
                    {
                        if (angels.RemoveAll(one => one.key == key) == 0) return;
                        Span other = null;
                        foreach (var one in angels) if (other == null || one.until > other.until) other = one;
                        if (other?.until > now) Effect(me, "angel", other.from, other.until - other.from);
                        else EndEffect(me, "angel");
                    };
                    break;
                case "pull":
                    if (target == null) break;
                    if (behaviour.shieldMs is { } shielded) Protect(shielded);
                    physics.PullTarget(race.Of(target)?.position);
                    if (!physics.Apply("pull", behaviour.effectMs, PullOptions)) break;
                    Effect(me, "pull", now, behaviour.effectMs, Cause(info.idx, ItemIdx.Magnet), target);
                    (pulled, pullToken) = (target, token);
                    undo += () =>
                    {
                        if (pullToken != token) return;
                        pullToken = 0;
                        physics.End("pull");
                    };
                    break;
                case "siren":
                    Boost(behaviour.effectMs);
                    if (behaviour.shieldMs is { } covered) Protect(covered);
                    break;
                case "invisible":
                    Effect(me, "invisible", from, behaviour.effectMs, info.idx, null, true);
                    undo += () => EndEffect(me, "invisible");
                    break;
            }
            return undo;
        }

        /// <summary>A second magnet takes over while the first one pulls, so the end of a pull says nothing about who is pulled to.</summary>
        void Pull() { if (physics.LeftMs("pull") > 0) physics.PullTarget(race.Of(pulled)?.position); }

        Shield StartShield(string player, int item, string kind, double from, double lasts)
        {
            var shield = new Shield { player = player, item = item, kind = kind, from = from, until = from + lasts };
            shields.Add(shield);
            Effect(player, kind, from, lasts, Cause(item, ItemIdx.Shield));
            return shield;
        }

        /// <summary>Of those that cover the kart at that time the one that ends last, or first.</summary>
        Shield ShieldAt(string player, string kind, double at, bool first = false)
        {
            Shield found = null;
            foreach (var one in shields)
                if (one.player == player && one.kind == kind && one.from <= at && at < one.until && (found == null || (first ? one.until < found.until : one.until > found.until))) found = one;
            return found;
        }

        /// <summary>A refusal takes back only its own shield, a hit the one that would have ended first; the others go on.</summary>
        void RemoveShield(Shield shield, double at)
        {
            if (!shields.Remove(shield)) return;
            var other = ShieldAt(shield.player, shield.kind, at) ?? shields.Find(one => one.player == shield.player && one.kind == shield.kind && one.from > at);
            if (other?.until >= shield.until) return;
            EndEffect(shield.player, shield.kind);
            if (other == null) return;
            double from = Math.Max(at, other.from);
            Effect(shield.player, shield.kind, from, other.until - from, Cause(other.item, ItemIdx.Shield));
        }

        // ---- slots

        void ApplySlots()
        {
            var next = slots.Now;
            if (next.AsSpan().SequenceEqual(shownSlots)) return;
            int before = shownSlots[0];
            shownSlots = next;
            Guard("道具槽同步失败", () => physics.SetItemSlots(next));
            if (next[0] == ItemSlots.Empty) card = null;
            else if (next[0] != before) card = (next[0], now + ItemTuning.InfoCardMs);
        }

        /// <summary>The server sends the picture of this kart's special booster along with the slots.</summary>
        void NoteIcons(ItemEvent from)
        {
            for (int i = 0; i < from.slotIcons?.Length; i++) if (from.slots[i] == ItemIdx.AnimalBooster && from.slotIcons[i] > 0) animalIcon = from.slotIcons[i];
        }

        /// <summary>
        /// Refusals bring no slots. After one that may mean that mine are no longer the server's (an answer was lost; with `doubted`
        /// also when it says I do not hold what I used) this asks for them.
        /// </summary>
        void Resync(Exception error, bool doubted)
        {
            bool lost = error.Message is "INVALID_ITEM_EVENT" or "INVALID_SEQUENCE" || error.Message.IndexOf("timeout", StringComparison.OrdinalIgnoreCase) >= 0;
            if (!lost && !(doubted && error.Message is "ITEM_NOT_HELD" or "INVALID_USE") || resyncing || ended || disposed) return;
            resyncing = true;
            Send("slots", null, answer =>
            {
                resyncing = false;
                cards.Confirm(answer.changers);
                NoteIcons(answer);
                slots.Confirm(answer);
                ApplySlots();
            }, _ => resyncing = false);
        }

        // ---- small things

        RoomMember Member(string playerId) => Array.Find(race.Race.roster, one => one.playerId == playerId);
        string NameOf(string playerId) => Member(playerId)?.name is { Length: > 0 } name ? name : "车手";
        bool Mates(string one, string other) => one == other || race.Team && Member(one)?.team is { } team && Member(other)?.team == team;

        async void Send(string action, JObject fields = null, Action<ItemEvent> answered = null, Action<Exception> refused = null)
        {
            ItemEvent answer;
            try { answer = ItemEvent.Read(await race.Link.SendItem(action, fields)) ?? throw new LobbyException("INVALID_ITEM_EVENT"); }
            catch (Exception error)
            {
                Later(() => { Warn($"道具请求 {action} 被拒绝", error); refused?.Invoke(error); });
                return;
            }
            if (answered != null) Later(() => answered(answer));
        }

        void Later(Action work)
        {
            if (running > 0) waiting.Enqueue(work);
            else Run("道具回包处理失败", work);
        }

        void Run(string trouble, Action work)
        {
            if (disposed) return;
            running++;
            try { work(); }
            catch (Exception error) { Warn(trouble, error); }
            finally { running--; }
            while (running == 0 && waiting.Count > 0) Run("道具回包处理失败", waiting.Dequeue());
        }

        void Guard(string trouble, Action work)
        {
            try { work(); }
            catch (Exception error) { Warn(trouble, error); }
        }

        void Show(Action work) { if (scene != null) Guard("道具场景调用失败", work); }

        static void Warn(string trouble, Exception error) => Debug.LogWarning($"[道具赛] {trouble}：{(error is LobbyException ? error.Message : error)}");
    }
}
