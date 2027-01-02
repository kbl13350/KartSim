using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>Whom the items of a race of one's own can hit: a board, a piece of iron, or a driver of the story.</summary>
    class ItemTarget
    {
        public string id, name;
        /// <summary>0: none.</summary>
        public int team;
        public bool alive = true;
        public Vector3 position;
        public Quaternion rotation = Quaternion.identity;
        /// <summary>Its foot on the road, where it stands above it: the splash of a bomb is measured from there.</summary>
        public Vector3 ground;
        public Transform view;
    }

    /// <summary>
    /// The item race of a race of one's own: what the game node would decide is decided here (license/license-item-authority.ts of the
    /// web client), and the race is told to ItemRace as one with others. All times are the race's.
    /// </summary>
    sealed class LocalItems : IRaceLink, IRaceView
    {
        public const string Player = "license-player";
        const int MinEtaMs = 300;

        sealed class Hit { public string from; public double at; public int use, item; public string[] targets; }
        sealed class Area { public string from; public double at, until; public int use, item; public Vector3 point; public double radius; }

        // ---- the rules of this race
        public int Capacity = 2, SlotCards, ItemCards, Ammo;
        public float BoosterFactor;
        public int BoosterBonusMs;
        /// <summary>What lies in the slots at GO.</summary>
        public int[] StartSlots = Array.Empty<int>();
        /// <summary>What the boxes give; null: nothing.</summary>
        public int? CubeItem;
        /// <summary>What 道具变更卡 makes of the first slot.</summary>
        public int? ChangeTo;
        /// <summary>The first item comes back after it is used.</summary>
        public bool Refill, Teams;
        public float AimRange = ItemTuning.AimRange;
        /// <summary>How the magnet pulls, where that is not as usual.</summary>
        public JObject Pull;
        public ItemTarget[] Targets = Array.Empty<ItemTarget>();
        /// <summary>One who only attacks and is never seen; null: there is none.</summary>
        public string Attacker;
        public Func<int> Draw;
        public Func<bool, ItemTarget> Ahead;
        public Func<int, string[]> ProtectAllies;
        public Func<ItemTarget, int, (string result, string by)> Struck;
        public Action<ItemTarget, int> OnHit;
        /// <summary>Where a water bomb lands in place of the usual spot.</summary>
        public Func<Vector3?> Landing;

        /// <summary>How much larger than usual the effects on somebody are; null: not at all.</summary>
        public Func<string, float> Sized;

        // ---- its state
        KartPhysics kart;
        RacePhysics physics;
        string track;
        internal ItemRace Race { get; private set; }
        internal ItemScene Scene { get; private set; }
        IItemDisplay shown;
        int[] slots;
        int slotCards, itemCards, lastUse;
        bool armed, started;
        int? cubeItem;
        readonly List<Hit> hits = new();
        readonly List<Area> areas = new();
        readonly Dictionary<int, int> uses = new();
        readonly Queue<Action> answers = new();
        Racer own, attacker;
        Racer[] racers;
        RaceSnapshot race;
        double now;
        bool suspended;

        public int Left { get; private set; }
        /// <summary>What the boxes give from now on.</summary>
        public void Give(int item) => cubeItem = item;
        public ItemTarget Of(string id) => Array.Find(Targets, one => one.id == id);

        // ---- the race as ItemRace sees it

        public string RoomId => "license";
        public string RaceId => "license";
        public string PlayerId => Player;
        public int Slot => 0;
        public RoomSnapshot Room { get; private set; }
        public double ServerNow => now;
        public float RoundTripMs => 0;
        public float? LatencyOf(string playerId) => null;
        public bool Ended => false;
#pragma warning disable 0067  // nothing of this happens in a race of one's own
        public event Action Updated;
        public event Action<string> Over;
        public event Action<MotionFrame> Motion;
        public event Action<JObject> TeamGauge;
        public event Action<ChatLine> Chat;
#pragma warning restore 0067
        public event Action<JObject> Item;
        static async Awaitable Nothing() => await Awaitable.MainThreadAsync();
        public Awaitable Loaded() => Nothing();
        public Awaitable LoadFailed() => Nothing();
        public void Send(in MotionFrame frame) { }
        public Awaitable SendTeamCharge(float charge, int sequence) => Nothing();
        public Awaitable Say(string text) => Nothing();
        public Awaitable Finish(int elapsedMs, int boosterCount, bool? perfectStart = null) => Nothing();
        public Awaitable Return() => Nothing();
        public Awaitable Leave() => Nothing();

        public IRaceLink Link => this;
        RaceSnapshot IRaceView.Race => race;
        public bool Team => Teams;
        public bool Items => true;
        public Racer Own => own;
        public IReadOnlyList<Racer> Racers => racers;
        Racer IRaceView.Of(string id) => Array.Find(racers, one => one.member.playerId == id);
        public double RaceMs => now;
        float IRaceView.TeamGauge => 0;
        public Camera Camera { get; private set; }

        // ---- the race from outside

        /// <summary>The models and sounds, and the boxes of the track.</summary>
        public Awaitable Load(string track, string server) => ItemFiles.Load(this.track = track, server);

        /// <summary>So far ahead on the course's centre line.</summary>
        public Vector3? Road(float metres) => physics.RouteAhead(metres);
        /// <summary>In a bubble.</summary>
        public bool Trapped => physics.LeftMs("trap") > 0;

        /// <summary>From GO once more. Every board stands, every box is back; the scene with the track's models stays.</summary>
        public void Begin(KartPhysics kart, TrackView scenery, Camera camera, Transform view)
        {
            Race?.Dispose();
            shown?.Hide();
            (this.kart, Camera, physics) = (kart, camera, new RacePhysics(kart));
            (slots, slotCards, itemCards, Left, cubeItem) = (Enumerable.Repeat(ItemSlots.Empty, Capacity).ToArray(), SlotCards, ItemCards, Ammo, CubeItem);
            (armed, started, lastUse, now, suspended) = (false, false, 0, -1, false);
            hits.Clear(); areas.Clear(); uses.Clear(); answers.Clear();
            Racer Racer(string id, string name, int team) => new() { member = new RoomMember { playerId = id, name = name, team = team > 0 ? team : null, equipment = new RoomEquipment() }, shown = true, distance = 0, lap = 1, rank = 1 };
            own = Racer(Player, "", Teams ? 1 : 0);
            (own.own, own.view) = (true, view);
            attacker = Attacker == null ? null : Racer("license-attacker", Attacker, 0);
            racers = new[] { own }.Concat(Targets.Select(one => Racer(one.id, one.name, one.team))).Concat(attacker == null ? Array.Empty<Racer>() : new[] { attacker }).ToArray();
            race = new RaceSnapshot { raceId = "license", trackId = track, gameplay = "ordinary", roster = racers.Select(one => one.member).ToArray(), startAt = 0,
                finishes = Array.Empty<RaceFinish>(), item = new ItemRules() };
            Room = new RoomSnapshot { mode = Teams ? "team" : "individual", gameplay = "ordinary", race = race, members = race.roster };
            Scene?.Reset();
            Scene ??= (ItemScene)Parts.NewItemScene(this, scenery);
            Scene.Sized = Sized;
            shown = Parts.NewItemDisplay();
            Race = new ItemRace(this, physics, Scene, shown, ItemCatalog.Current) { AimRange = AimRange, PullOptions = Pull };
        }

        public void Dispose()
        {
            Race?.Dispose();
            shown?.Hide();
            Scene?.Dispose();
            (Race, Scene, shown) = (null, null, null);
        }

        /// <summary>Before the items' turn in a tick: where everybody is.</summary>
        public void At(double raceMs, in KartState state, bool suspended)
        {
            (now, this.suspended) = (raceMs, suspended);
            Place(own, state.position, state.Rotation, state.velocity);
            if (attacker != null) Place(attacker, state.position - state.forward * 30, state.Rotation, state.velocity);
            foreach (var target in Targets)
            {
                var racer = Array.Find(racers, one => one.member.playerId == target.id);
                Place(racer, target.position, target.rotation, Vector3.zero);
                (racer.finished, racer.view) = (!target.alive, target.view);
            }
            if (started) return;
            started = true;
            for (int i = 0; i < slots.Length; i++) slots[i] = i < StartSlots.Length ? StartSlots[i] : ItemSlots.Empty;
            armed = slots[0] != ItemSlots.Empty && itemCards != 0;
            Tell(Slots());
        }

        static void Place(Racer racer, Vector3 position, Quaternion rotation, Vector3 velocity) => (racer.position, racer.rotation, racer.velocity) = (position, rotation, velocity);

        /// <summary>The items' turn; `racing` until the own finish.</summary>
        public void Update(bool racing)
        {
            own.finished = !racing;
            Race.Update(now);
            Land();
        }

        /// <summary>At the end of the tick everybody hears what was decided in it.</summary>
        public void Deliver() { for (int left = answers.Count; left > 0; left--) answers.Dequeue()(); }

        public void Present(double raceMs, in KartState state)
        {
            Place(own, state.position, state.Rotation, state.velocity);
            Race.Present(raceMs);
        }

        /// <summary>For the camera: it goes along with a kart that an item throws, but looks at it as if it did not spin or flip.</summary>
        public KartState Steady(KartState seen)
        {
            seen.position += Scene.Lift(Player);
            var item = kart.Items;
            if (item.hasCameraBasis == 0) return seen;
            var turn = item.CameraRotation;
            (seen.right, seen.up, seen.forward) = (turn * Vector3.right, turn * Vector3.up, turn * Vector3.forward);
            return seen;
        }

        // ---- what the node would decide

        static JObject Event(string action, params (string name, JToken value)[] fields)
        {
            var told = new JObject { ["type"] = "item", ["roomId"] = "license", ["raceId"] = "license", ["action"] = action };
            foreach (var (name, value) in fields) told[name] = value;
            return told;
        }
        JObject Held(JObject told)
        {
            // The protocol knows no single slot; ItemRace takes as many as the kart has.
            told["slots"] = new JArray(slots.Length > 1 ? slots : new[] { slots[0], ItemSlots.Empty });
            told["changers"] = new JObject { ["slot"] = slotCards, ["item"] = itemCards, ["itemArmed"] = armed };
            return told;
        }
        JObject Slots() => Held(Event("slots"));
        void Tell(JObject told) => answers.Enqueue(() => Item?.Invoke(told));

        public Awaitable<JObject> SendItem(string action, JObject fields = null)
        {
            var answer = new AwaitableCompletionSource<JObject>();
            JObject told = null;
            string refused = null;
            try { told = Decide(action, fields ?? new JObject()); }
            catch (InvalidOperationException error) { refused = error.Message; }
            answers.Enqueue(() => { if (refused == null) answer.SetResult(told); else answer.SetException(new LobbyException(refused)); });
            return answer.Awaitable;
        }

        JObject Decide(string action, JObject fields)
        {
            switch (action)
            {
                case "cube":
                    int free = Array.IndexOf(slots, ItemSlots.Empty);
                    int? given = free >= 0 ? Draw?.Invoke() ?? cubeItem : null;
                    if (given is { } item) slots[free] = item;
                    if (free == 0 && given != null) armed = itemCards != 0;
                    var grant = Event("grant", ("cubeId", fields["cubeId"]), ("itemId", given is { } one ? one : JValue.CreateNull()));
                    if (free < 0) grant["reason"] = "full";
                    return Held(grant);
                case "use": return Use(fields);
                case "place":
                    int use = (int)fields["useId"], placed = uses.GetValueOrDefault(use);
                    // The time bomb goes off where it is told to be.
                    if (ItemCatalog.Current.Get(placed)?.behaviour is { family: "timeBomb" } bomb) areas.Add(new Area { at = now, until = now, use = use, item = placed, point = Point(fields["point"]), radius = bomb.radius ?? 0 });
                    return Event("placed", ("playerId", Player), ("useId", use), ("itemId", placed), ("point", fields["point"]));
                case "hit":
                    // An answer has to name somebody; nobody asks it who it was.
                    var hit = Event("hit", ("playerId", Player), ("userId", Player), ("useId", 0), ("itemId", 0), ("result", "hit"));
                    hit.Merge(fields);
                    return hit;
                case "swap":
                    if (slots.Length < 2 || slotCards == 0) throw new InvalidOperationException("NO_SLOT_CHANGER");
                    (slots[0], slots[1]) = (slots[1], slots[0]);
                    if (slotCards > 0) slotCards--;
                    return Slots();
                case "change":
                    if (itemCards == 0 || !armed || slots[0] == ItemSlots.Empty) throw new InvalidOperationException("NO_ITEM_CHANGER");
                    if (ChangeTo is { } to) slots[0] = to;
                    if (itemCards > 0) itemCards--;
                    armed = false;
                    return Slots();
                default: return Slots();
            }
        }

        static Vector3 Point(JToken wire) => new(-(float)wire["x"], (float)wire["z"], -(float)wire["y"]);

        JObject Use(JObject fields)
        {
            int item = (int)fields["itemId"];
            if (slots[0] != item) throw new InvalidOperationException("ITEM_NOT_HELD");
            var behaviour = (ItemCatalog.Current.Get(item) ?? throw new InvalidOperationException("ITEM_UNKNOWN")).behaviour;
            if (Left > 0) Left--;
            if (!Refill && Left == 0)
            {
                for (int i = 1; i < slots.Length; i++) slots[i - 1] = slots[i];
                slots[^1] = ItemSlots.Empty;
            }
            armed = slots[0] != ItemSlots.Empty && armed && itemCards != 0;
            uses[++lastUse] = item;
            var target = behaviour.target switch { "first" => Ahead?.Invoke(true), "ahead" => Ahead?.Invoke(false), _ => (string)fields["targetId"] is { } id ? Array.Find(Targets, one => one.id == id && one.alive) : null };
            var targets = Array.Empty<string>();
            double eta = 0;
            switch (behaviour.target)
            {
                case "self": targets = new[] { Player }; break;
                case "team": targets = new[] { Player }.Concat(ProtectAllies?.Invoke(item) ?? Array.Empty<string>()).ToArray(); break;
                case "first" or "ahead" or "locked" when target != null:
                    targets = new[] { target.id };
                    if (behaviour.speed is { } speed and > 0) eta = Rounded(Math.Min(Math.Max(Vector3.Distance(own.position, target.position) / speed * 1000, MinEtaMs), Math.Max(behaviour.maxEtaMs ?? MinEtaMs, MinEtaMs)));
                    break;
            }
            if (target != null && behaviour.family != "magnet") hits.Add(new Hit { from = Player, at = now + eta, use = lastUse, item = item, targets = new[] { target.id } });
            var point = fields["point"];
            if (point is JObject && behaviour.family == "waterBomb")
            {
                if (Landing?.Invoke() is { } landing) point = KartClient.ItemEvent.ToWire(landing);
                Splash(Player, item, lastUse, Point(point), behaviour);
            }
            var used = Event("used", ("playerId", Player), ("useId", lastUse), ("itemId", item), ("targets", new JArray(targets)), ("startAt", now), ("etaMs", (int)eta));
            if (point is JObject) used["point"] = point;
            return Held(used);
        }

        static double Rounded(double value) => Math.Floor(value + 0.5);
        void Splash(string from, int item, int use, Vector3 point, ItemBehaviour behaviour) => areas.Add(new Area { from = from, at = now + behaviour.delayMs, until = now + behaviour.delayMs + (behaviour.lifetimeMs ?? 0),
            use = use, item = item, point = point, radius = behaviour.radius ?? 0 });

        /// <summary>Somebody else uses an item that arrives after `eta`, by default at the player. Story and team attacks can also hit other AI drivers.</summary>
        public void Attack(int item, string from, double eta, string[] targets = null, Vector3? point = null)
        {
            lastUse++;
            if ((Teams || Struck != null) && targets != null)
            {
                var behaviour = ItemCatalog.Current.Get(item).behaviour;
                var struck = targets.Where(id => id != Player && Opponents(id, from)).ToArray();
                if (struck.Length > 0 && behaviour.effect != "pull")
                {
                    double delay = Teams ? eta : ItemTuning.EffectAfter(behaviour, eta);
                    hits.Add(new Hit { from = from, at = now + delay, use = lastUse, item = item, targets = struck });
                }
                if (point is { } at && behaviour.family != "cloud" && behaviour.radius is > 0) Splash(from, item, lastUse, at, behaviour);
            }
            var used = Event("used", ("useId", lastUse), ("itemId", item), ("playerId", from), ("targets", new JArray(targets ?? new[] { Player })), ("startAt", now), ("etaMs", (int)eta));
            if (point is { } spot) used["point"] = KartClient.ItemEvent.ToWire(spot);
            Tell(used);
        }
        public void AttackPlayer(int item, double eta, Vector3? point = null) => Attack(item, attacker.member.playerId, eta, null, point);

        int TeamOf(string id) => id == Player ? 1 : Of(id)?.team ?? 0;
        bool Opponents(string id, string from) => id != from && (!Teams || TeamOf(id) != TeamOf(from));

        /// <summary>Lands what is in flight.</summary>
        void Land()
        {
            for (int i = hits.Count - 1; i >= 0; i--)
            {
                var hit = hits[i];
                if (hit.at > now) continue;
                hits.RemoveAt(i);
                foreach (string id in hit.targets) if (Of(id) is { alive: true } target && Opponents(id, hit.from)) Strike(target, hit.use, hit.item, hit.from);
            }
            for (int i = areas.Count - 1; i >= 0; i--)
            {
                var area = areas[i];
                if (area.at > now) continue;
                bool struck = false;
                foreach (var target in Targets)
                {
                    if (!target.alive || !Opponents(target.id, area.from ?? Player) || Vector3.Distance(target.ground, area.point) > area.radius) continue;
                    Strike(target, area.use, area.item, area.from ?? Player);
                    struck = true;
                }
                // Somebody may still drive into the splash.
                if (struck || now >= area.until) areas.RemoveAt(i);
            }
        }

        void Strike(ItemTarget target, int use, int item, string from)
        {
            var (result, by) = Struck?.Invoke(target, item) ?? ("hit", null);
            var told = Event("hit", ("playerId", target.id), ("useId", use), ("itemId", item), ("userId", from), ("result", result));
            if (by != null) told["by"] = by;
            Tell(told);
            if (result == "hit") OnHit?.Invoke(target, item);
        }
    }
}
