// Plays what recorder.ts wrote down to the C# item race and compares everything it does, and its state after every step, with the web's.
// Points in the trace are three.js's: x runs the other way than in Unity.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    public sealed partial class ItemRace
    {
        internal int changerSounds;
        internal void Given(ItemChangers_ with) => cards.Confirm(new ItemChangers.Count { slot = with.slot, item = with.item, armed = with.armed });
        internal struct ItemChangers_ { public int slot, item; public bool armed; }
        internal JToken Shown(double at)
        {
            double before = now;
            var f = Feed(at);
            now = before;
            return Replay.Json(new object[] { new Dictionary<string, object> {
                ["slots"] = f.slots, ["rounds"] = f.slotRounds, ["slotIcons"] = f.slotIcons, ["lock"] = f.lockLeftMs, ["bomb"] = f.timeBombLeftMs, ["cards"] = new object[] { f.slotChangers, f.itemChangers, f.slotUsable, f.itemUsable },
                ["reorder"] = f.reorder, ["aim"] = f.aim == null ? null : new object[] { f.aim, f.aimAt.x, f.aimAt.y, f.aimProgress }, ["warning"] = f.warning,
                ["cloud"] = clouds.Exists(one => one.from <= at && at < one.until) ? new object[] { f.cloud, f.cloudVariant } : null, ["overlay"] = f.overlay == null ? null : new object[] { f.overlay, f.overlayUntil, f.overlayOpacity },
                ["abuse"] = f.abuseUntil, ["flash"] = f.startItemFlash, ["lucci"] = f.lucciAt == null ? null : new object[] { f.lucci, f.lucciAt }, ["tutorial"] = f.tutorial,
                ["talisman"] = f.talisman == null ? null : new object[] { f.talisman, f.talismanDone, f.talismanFailedAt }, ["card"] = f.infoCard,
                ["notices"] = f.notices.Select(n => new object[] { n.good, n.item, n.text, n.at }), ["log"] = f.log.Select(l => new object[] { l.attacker, l.victim, l.item, l.team, l.failed, l.at }),
                ["scan"] = f.scan.Select(s => new object[] { s.playerId, s.slots }) } })[0];
        }
        internal JToken State(Vector3? pullTarget) => Replay.Json(new object[] { new Dictionary<string, object> {
            ["slots"] = slots.Now, ["rounds"] = slots.Shown.rounds, ["slotCards"] = cards.SlotCards, ["itemCards"] = cards.ItemCards, ["changerSounds"] = changerSounds, ["started"] = started, ["ended"] = ended,
            ["shield"] = ShieldAt(me, "shield", now)?.until ?? 0, ["ufo"] = ufoUntil, ["ufoFrom"] = ufoFrom, ["angel"] = angels.Count == 0 ? 0 : angels.Max(one => one.until),
            ["shields"] = shields.Select(one => new object[] { one.player, one.kind, one.item, one.from, one.until }), ["swept"] = swept is { } s ? new object[] { s.place, s.at } : null,
            ["trapped"] = trapped == null ? null : new object[] { trapped.useId, trapped.hazard, trapped.shut?.shownFrom }, ["aim"] = aiming == null ? null : new object[] { aiming.item, aiming.phase, aiming.target, aiming.target == null ? null : aiming.since, aiming.lostAt },
            ["uses"] = uses.Keys.OrderBy(one => one.ToString(), StringComparer.Ordinal), ["incoming"] = incoming.Select(h => new object[] { h.use.id, h.shot, h.at, h.warning, h.warnOnly }),
            ["areas"] = areas.Select(a => new object[] { a.use.id, a.from, a.until, a.radius, a.point, a.burst, a.late, double.IsInfinity(a.ownerFrom) ? null : a.ownerFrom, a.cloud != null }),
            ["arounds"] = arounds.Select(a => new object[] { a.use.id, a.from, a.until, a.radius, a.once, a.field }), ["bombs"] = bombs.Select(b => new object[] { b.at, b.use?.id }), ["timed"] = timed.Select(one => one.at),
            ["bubbles"] = bubbles.OrderBy(b => b.Key, StringComparer.Ordinal).Select(b => new object[] { b.Key, b.Value.useId, b.Value.until, b.Value.afterMs }), ["holds"] = holds.OrderBy(b => b.Key.ToString(), StringComparer.Ordinal).Select(b => new object[] { b.Key, b.Value.player, b.Value.until, b.Value.afterMs }),
            ["ufos"] = ufos.OrderBy(b => b.Key, StringComparer.Ordinal).Select(u => new object[] { u.Key, u.Value.from, u.Value.until }), ["pulses"] = pulses.OrderBy(b => b.Key, StringComparer.Ordinal).Select(p => new object[] { p.Key, p.Value }), ["hidden"] = hidden.OrderBy(b => b.Key, StringComparer.Ordinal).Select(h => new object[] { h.Key, h.Value.from, h.Value.until }),
            ["locks"] = locks.Select(l => new[] { l.from, l.until, l.shownFrom }), ["clouds"] = clouds.Select(c => new object[] { c.from, c.until, c.variant }), ["covers"] = covers.Select(c => new object[] { c.key, c.from, c.until }),
            ["seals"] = seals == null ? null : new object[] { seals.useId, seals.arrows, seals.done, seals.until }, ["scans"] = scans.Select(one => new object[] { one.player, one.slots, one.from, one.until }), ["pullTarget"] = pullTarget } })[0];
        internal void Hide(string id, double from, double until) => hidden[id] = new Span { from = from, until = until };
        internal void Step(double raceMs) => Update(raceMs);
        internal void ShowOnly(double raceMs) => Run("", () => scene?.Show(race, raceMs));
    }

    sealed class Fake : IRaceView, IRaceLink, IItemPhysics, IItemScene
    {
        public JToken World;
        public double Clock;
        public List<JToken> Out = new();
        public readonly List<Awaitable<JObject>> Asked = new();
        public readonly List<JObject> Sent = new();
        public ItemRace Race_;
        readonly JToken options;
        readonly RaceSnapshot snapshot;
        readonly Dictionary<string, Racer> racers = new();
        readonly HashSet<string> away = new();
        public int Cut;
        HashSet<string> active = new();
        Dictionary<string, HashSet<string>> sources = new();
        List<JToken> events = new(), presses = new();
        Vector3? pullTarget;
        public Vector3? Pulling => active.Contains("pull") ? pullTarget : null;

        public Fake(JToken options)
        {
            this.options = options;
            bool team = (bool)options["teamRace"];
            RoomMember Member(string id, string name, int side) => new() { playerId = id, name = name, team = team ? side : null,
                equipment = new RoomEquipment { itemIds = options["itemIds"][id]?.ToObject<Dictionary<int, int>>() ?? new() } };
            snapshot = new RaceSnapshot { raceId = (string)options["raceId"], trackId = (string)options["trackId"], startAt = 1000 + Replay.Later,
                roster = new[] { Member("self", "我", 1), Member("mate", "队友", 1), Member("rival", "对手", 2), Member("other", "路人", 2) } };
            foreach (var member in snapshot.roster) racers[member.playerId] = new Racer { member = member, own = member.playerId == "self" };
        }

        public void Set(JToken world)
        {
            World = world;
            Clock = (double)world["now"];
            foreach (var (id, racer) in racers)
            {
                var pose = racer.own ? world["body"] : world["poses"][id];
                if (!racer.own && pose == null) away.Add(id); else away.Remove(id);
                if (pose == null) continue;
                racer.position = Replay.Point(pose["position"]).Value;
                racer.rotation = Quaternion.LookRotation(Replay.Point(pose["forward"]).Value, Replay.Point(pose["up"]).Value);
            }
            Own.velocity = Replay.Point(world["body"]["linearVelocity"]).Value;
            // Over by the own finish in one half of the races, by the server's word in the other.
            bool over = !(bool)world["racing"];
            (Own.finished, snapshot.raceOverAt) = (over && Cut % 2 == 0, over && Cut % 2 == 1 ? 1 : null);
            active = world["active"].Select(one => (string)one).ToHashSet();
            sources = ((JObject)world["sources"]).Properties().ToDictionary(one => one.Name, one => one.Value.Select(v => (string)v).ToHashSet());
            events = world["events"].ToList();
            presses = world["presses"].ToList();
        }
        void Note(params object[] what) => Out.Add(Replay.Json(what));

        // the race
        public IRaceLink Link => this;
        public RaceSnapshot Race => snapshot;
        public bool Team => (bool)options["teamRace"];
        public bool Items => true;
        public Racer Own => racers["self"];
        public IReadOnlyList<Racer> Racers => racers.Values.ToList();
        public Racer Of(string id) => racers.TryGetValue(id, out var racer) && !away.Contains(id) ? racer : null;
        public double RaceMs => Clock;
        public float TeamGauge => 0;
        public Camera Camera { get; set; }

        // the connection
        public string RoomId => "room";
        public string RaceId => snapshot.raceId;
        public string PlayerId => "self";
        public int Slot => 0;
        public RoomSnapshot Room => null;
        public double ServerNow => Clock + 1000 + Replay.Later;
        public float RoundTripMs => 0;
        public float? LatencyOf(string id) => null;
        public bool Ended => false;
#pragma warning disable 67
        public event Action Updated; public event Action<string> Over; public event Action<MotionFrame> Motion; public event Action<JObject> Item; public event Action<JObject> TeamGaugeChanged; public event Action<ChatLine> Chat;
        event Action<JObject> IRaceLink.TeamGauge { add { } remove { } }
#pragma warning restore 67
        public void Emit(JObject what) => Item?.Invoke(what);
        public Awaitable Loaded() => null; public Awaitable LoadFailed() => null; public void Send(in MotionFrame frame) { }
        public Awaitable<JObject> SendItem(string action, JObject fields = null)
        {
            Note("send", action, fields ?? new JObject());
            var asked = new Awaitable<JObject>();
            Asked.Add(asked);
            Sent.Add(fields);
            return asked;
        }
        public Awaitable SendTeamCharge(float charge, int sequence) => null; public Awaitable Say(string text) => null; public Awaitable Finish(int a, int b, bool? c = null) => null;
        public Awaitable Return() => null; public Awaitable Leave() => null;

        // the physics, like FakeEffects
        public int SlotCapacity => (int)options["capacity"];
        public void SetItemSlots(int[] slots) => Note("slots", slots);
        public bool Apply(string kind, double ms, JObject more = null)
        {
            bool done = !World["refuse"].Any(one => (string)one == kind);
            if (done)
            {
                active.Add(kind);
                if (more?["source"] is { } source) { if (!sources.TryGetValue(kind, out var of)) of = sources[kind] = new(); of.Add((string)source); }
            }
            Note("apply", kind, ms, more ?? new JObject(), kind == "pull" ? pullTarget : null, done);
            return done;
        }
        public bool End(string kind, int source = 0)
        {
            bool Try()
            {
                if (source == 0) return active.Remove(kind);
                if (!sources.TryGetValue(kind, out var of) || !of.Remove(source.ToString())) return false;
                return of.Count > 0 || active.Remove(kind);
            }
            bool done = Try();
            if (done) Note("end", kind);
            return done;
        }
        public bool Immune => (bool)World["immune"];
        public bool CanUseItem => (bool)World["canUse"];
        public double EscapeShieldLeftMs => (double)World["blue"];
        public double LeftMs(string kind) => World["effects"][kind] is { } one ? Math.Max(0, (double)one["endMs"] - (double)World["clock"]) : 0;
        public (double, double)? Running(string kind) => World["effects"][kind] is { } one ? ((double)World["clock"] - (double)one["startMs"], (double)one["endMs"] - (double)one["startMs"]) : null;
        public IReadOnlyList<(string, string, double, string)> TakeEvents()
        {
            var taken = events.Select(one => ((string)one["kind"], (string)one["phase"], (double)one["atMs"], (string)one["reason"])).ToList();
            events.Clear();
            return taken;
        }
        public IReadOnlyList<(string, double)> TakeDirectionPresses() { var taken = presses.Select(one => ((string)one["direction"], (double)one["atMs"])).ToList(); presses.Clear(); return taken; }
        public bool HasSource(string kind, int source) => active.Contains(kind) && sources.TryGetValue(kind, out var of) && of.Contains(source.ToString());
        public bool EscapeHold(double delayMs, int useId) { Note("escapeHold", delayMs, useId); return active.Contains("hold"); }
        public bool StartBooster(string kind = null, double? ms = null) { Note("boost", kind, ms); return true; }
        public bool CancelBooster() { Note("unboost"); return true; }
        public int PhysicsState => 0;
        public bool Suspended => (bool)World["suspended"];
        public void PullTarget(Vector3? point) => pullTarget = point;
        public Vector3? RouteAhead(float metres) => Replay.Point(World["route"][metres.ToString()]);
        public Vector3? RouteAxisAhead(float metres) => Replay.Point(World["axis"]);

        // the scene
        public void Used(in ItemUse e) => Note("used", e.useId, e.item, e.user, e.targets, e.startMs, e.etaMs, e.count, e.point, e.extra, e.facing);
        public void Placed(in ItemPlacement e) => Note("placed", e.useId, e.item, e.user, e.point, e.startMs, e.facing);
        public void Hit(in ItemHit e) => Note("hit", e.useId, e.item, e.shot, e.victim, e.user, e.by, e.variant, e.blocked ? "blocked" : "hit", e.atMs, e.position);
        public void Removed(int useId) => Note("removed", useId);
        public void KartEffect(string id, string kind, double start, double lasts, string target = null, bool visible = false, int item = 0, int hold = 0) => Note("kartEffect", id, kind, start, lasts, target, visible, item, hold);
        public void EndKartEffect(string id, string kind, bool tail = true, int hold = 0, double? at = null) => Note("endKartEffect", id, kind, tail, hold, at);
        public void Sound(int item, string stem, Vector3? position = null, string key = null, bool loop = false)
        {
            if (item == 0) Race_.changerSounds++;
            else Note("sound", item, stem, position, key, loop);
        }
        public void StopSound(string key) => Note("stopSound", key);
        public void StartItemFlash(double at) => Note("startItemFlash", at);
        public void TakeBoxes(Vector3 from, Vector3 to, double raceMs, List<int> taken) { }
        public readonly List<ItemHazard> Traps = new();
        public Vector3[] Places;
        public IReadOnlyList<ItemHazard> Hazards => Traps;
        public Vector3? HazardPosition(int id) => Places?[id - 1] ?? new Vector3(-id, 0, 0);
        public Vector3 Lift(string id) => default;
        public float Opacity(string id) => 1;
        public void Show(IRaceView race, double raceMs) => Note("update", raceMs);
        public void Dispose() { }
    }

    static partial class Replay
    {
        public static Vector3? Point(JToken at) => at == null || at.Type == JTokenType.Null ? null : new Vector3(-(float)at["x"], (float)at["y"], (float)at["z"]);
        public static JArray Json(IEnumerable<object> values) => new(values.Select(One));
        static JToken One(object value) => value switch
        {
            null => JValue.CreateNull(), JToken token => token, string or bool => new JValue(value), Vector3 at => One(Spot.Of(at)), Spot at => new JObject { ["x"] = at.x, ["y"] = at.y, ["z"] = at.z },
            Dictionary<string, object> map => new JObject(map.Select(pair => new JProperty(pair.Key, One(pair.Value)))),
            System.Collections.IEnumerable many => new JArray(many.Cast<object>().Select(One)), _ => new JValue(Convert.ToDouble(value)),
        };

        /// <summary>null when both are the same, up to the rounding of floats.</summary>
        public static string Difference(JToken web, JToken mine, string where = "")
        {
            bool Nothing(JToken one) => one == null || one.Type is JTokenType.Null or JTokenType.Undefined;
            if (Nothing(web) || Nothing(mine)) return Nothing(web) && Nothing(mine) ? null : $"{where}: web {Short(web)}, mine {Short(mine)}";
            if (web is JObject a && mine is JObject b)
                return a.Properties().Select(one => one.Name).Union(b.Properties().Select(one => one.Name)).Select(name => Difference(a[name], b[name], $"{where}.{name}")).FirstOrDefault(one => one != null);
            if (web is JArray c && mine is JArray d)
                return c.Count != d.Count ? $"{where}: web {Short(web)}, mine {Short(mine)}" : c.Select((one, i) => Difference(one, d[i], $"{where}[{i}]")).FirstOrDefault(one => one != null);
            bool Number(JToken one) => one.Type is JTokenType.Integer or JTokenType.Float;
            // The physics cuts it to a whole millisecond, so that the least difference can be one of a millisecond. The tests' clocks are 1e6 apart.
            double Slack(double of) => where.EndsWith(".elapsedMs") ? 1e-9 : 1e-3 + 1e-6 * Math.Abs(of);
            if (Number(web) && Number(mine)) return Math.Abs((double)web - (double)mine) <= Slack((double)web) ? null : $"{where}: web {web}, mine {mine}";
            return JToken.DeepEquals(web, mine) ? null : $"{where}: web {Short(web)}, mine {Short(mine)}";
        }
        /// <summary>The tests' servers start at 1000; mine later, since a time before the server's epoch is not valid. They also leave out who threw what hit.</summary>
        public const double Later = 1e6;
        static JObject Whole(JToken given, JObject asked = null)
        {
            if (given is not JObject message) return null;
            message = (JObject)message.DeepClone();
            // Some answer with nothing but what they are about.
            if (message["action"] == null && message["removed"] != null) message.Merge(JObject.FromObject(new { action = "hit", playerId = "self", itemId = asked["itemId"], useId = asked["useId"], result = asked["result"] }));
            if (message["action"] == null && message["objects"] != null) message.Merge(JObject.FromObject(new { action = "placed", playerId = "self", itemId = ItemIdx.Barricade, useId = asked["useId"], point = asked["point"] }));
            foreach (string name in new[] { "startAt", "until" }) if (message[name] != null) message[name] = (double)message[name] + Later;
            if ((string)message["action"] == "hit" && message["userId"] == null && (int)message["useId"] > 0) message["userId"] = "rival";
            return message;
        }
        /// <summary>Blue shields of several others that begin in the same frame come in no particular order.</summary>
        static List<(int step, JToken what)> Settled(List<(int step, JToken what)> calls)
        {
            bool Shield((int step, JToken what) one) => (string)one.what[0] == "kartEffect" && (string)one.what[2] == "escapeShield";
            for (int i = 1; i < calls.Count; i++)
                for (int j = i; j > 0 && Shield(calls[j]) && Shield(calls[j - 1]) && calls[j].step == calls[j - 1].step && string.CompareOrdinal((string)calls[j].what[1], (string)calls[j - 1].what[1]) < 0; j--)
                    (calls[j], calls[j - 1]) = (calls[j - 1], calls[j]);
            return calls;
        }
        static string Short(JToken one) { string text = one?.ToString(Newtonsoft.Json.Formatting.None) ?? "nothing"; return text.Length > 300 ? text[..300] + "…" : text; }

        /// <summary>How often the web's side of the races came to what depends on more than one use, or on what happens between two frames.</summary>
        static void Reached(JToken trace, SortedDictionary<string, int> counts)
        {
            void Count(string what, bool yes = true) => counts[what] = counts.GetValueOrDefault(what) + (yes ? 1 : 0);
            var extras = new HashSet<int>();
            var holds = new Dictionary<string, List<(int use, double until)>>();
            JToken before = null;
            foreach (var step in trace["steps"])
            {
                double now = (double)step["world"]["now"];
                foreach (var one in step["world"]["events"]) Count("pull replaced by another", (string)one["kind"] == "pull" && (string)one["reason"] == "replaced");
                foreach (var one in step["out"])
                    switch ((string)one[0])
                    {
                        case "used": if ((bool)one[9]) { extras.Add((int)one[1]); Count($"further object of item {one[2]}"); } break;
                        case "placed": Count("wall placed with a facing", one[6].Type == JTokenType.Object); break;
                        case "send":
                            Count("own hit on a further object", (string)one[1] == "hit" && extras.Contains((int)one[2]["useId"]));
                            Count("own use with an axis", (string)one[1] == "use" && one[2]["axis"] != null);
                            Count("own place with an axis", (string)one[1] == "place" && one[2]["axis"] != null);
                            break;
                        case "removed": Count("further object removed", extras.Contains((int)one[1])); break;
                        case "escapeHold": Count("own hold escaped"); break;
                        case "kartEffect" when (string)one[2] == "hold" && (int)one[8] != 0:
                            string id = (string)one[1];
                            if (!holds.TryGetValue(id, out var running)) holds[id] = running = new();
                            Count(id == "self" ? "own holds at once" : "another's holds at once", running.RemoveAll(hold => hold.until <= (double)one[3]) >= 0 && running.Exists(hold => hold.use != (int)one[8]));
                            running.Add(((int)one[8], (double)one[3] + (double)one[4]));
                            break;
                        case "endKartEffect": Count("another's hold escaped", (string)one[1] != "self" && (int)one[4] != 0); break;
                        case "apply":
                            var options = one[3];
                            Count("area entered between two frames", options["elapsedMs"] is { } elapsed && (double)elapsed > 0 && (string)one[1] is "trap" or "spin" or "launch" or "knockback" or "barrier");
                            Count("bubble that opens only the special escape boost", options["afterBoost"]?.Type == JTokenType.String);
                            Count("bubble of no early escape", options["escapeMinimumMs"]?.Type == JTokenType.Boolean);
                            Count("bubble of at least a second", options["escapeMinimumMs"]?.Type is JTokenType.Integer);
                            break;
                    }
                if (step["state"] is not { } state) continue;
                Count("volley begun", state["rounds"].Any(left => (int)left is > 0 and < 5) && !JToken.DeepEquals(state["rounds"], before?["rounds"]));
                Count("frames with shields on one kart at once", state["shields"].GroupBy(one => $"{one[0]} {one[1]}").Any(many => many.Count() > 1));
                Count("lock shortened by an early escape", before != null && state["locks"].Zip(before["locks"], (one, old) => (one, old)).Any(pair => (double)pair.one[0] == (double)pair.old[0] && (double)pair.one[2] < (double)pair.old[2]));
                Count("UFO news after the pulse", step["out"].Any(one => (string)one[0] == "kartEffect" && (string)one[2] == "emp" && (string)one[1] != "self") && (string)step["call"] == "emit" && (string)step["args"]["action"] == "hit");
                before = state;
            }
        }

        static int Main(string[] arguments)
        {
            var all = JObject.Parse(File.ReadAllText(arguments[0]));
            int cut = 0, steps = 0, outputs = 0, states = 0, troubles = 0, resets = 0;
            var calls = new SortedDictionary<string, int>();
            var reached = new SortedDictionary<string, int>();
            tests = new ItemCatalog((JObject)all["catalog"]);
            foreach (var trace in all["traces"])
            {
                bool over = false;
                var own = (JObject)all["catalog"].DeepClone();
                (own["passives"], own["animals"]) = (trace["options"]["abilities"], trace["options"]["animals"]);
                var fake = new Fake(trace["options"]) { Cut = cut++ };
                if (!trace["steps"].Any()) continue;
                fake.Set(trace["steps"][0]["world"]);
                fake.Clock = (double)trace["options"]["now"];
                var race = new ItemRace(fake, fake, (bool)trace["options"]["scene"] ? fake : null, null, new ItemCatalog(own));
                fake.Race_ = race;
                var web = new List<(int step, JToken what)>();
                var mine = new List<(int step, JToken what)>();
                string trouble = null;
                int number = 0;
                foreach (var step in trace["steps"])
                {
                    string call = (string)step["call"];
                    if (call == "reset") { resets++; break; }   // a new race is a new ItemRace here
                    var given = step["args"];
                    calls[call] = calls.GetValueOrDefault(call) + 1;
                    fake.Set(step["world"]);
                    fake.Out = new();
                    JToken shown = null;
                    switch (call)
                    {
                        case "cards": race.Given(new ItemRace.ItemChangers_ { slot = (int)given["slot"], item = (int)given["item"], armed = (bool)given["itemArmed"] }); break;
                        case "handleCommand":
                            fake.Clock = (double)given[1];
                            string kind = (string)given[0]["kind"], phase = (string)given[0]["phase"];
                            if (kind == "swap") race.Swap(); else if (kind == "change") race.Change(); else if (phase == "cancel") race.Cancel(); else race.Use(phase == "press");
                            break;
                        case "cube": race.TakeBox((int)given[0]); break;
                        case "hazard": race.StepOn((int)given[0]["id"], (int)given[0]["itemIdx"], Point(given[0]["position"])); break;
                        case "update": race.Step((double)given[0]); break;
                        case "present":
                            fake.Camera = given[0]["camera"] is JObject camera ? new Camera(camera["matrixWorldInverse"]["elements"].ToObject<double[]>(), camera["projectionMatrix"]["elements"].ToObject<double[]>()) : null;
                            race.ShowOnly((double)given[0]["nowMs"]);
                            break;
                        case "hide": race.Hide((string)given[0], (double)given[1], (double)given[2]); break;
                        case "aimScreen": fake.Camera = new Camera((float)given[0], (float)given[1]); break;
                        case "hudState": shown = race.Shown((double)given[0]); break;
                        case "emit": fake.Emit(Whole(given)); break;
                        case "reply":
                            var asked = (int)given["number"] < fake.Asked.Count ? fake.Asked[(int)given["number"]] : null;
                            if (asked == null) { trouble ??= $"step {number} reply: I never sent request {given["number"]}"; break; }
                            if (given["error"] != null) asked.Finish(null, new LobbyException((string)given["error"])); else asked.Finish(Whole(given["value"], fake.Sent[(int)given["number"]]));
                            break;
                        case "dispose": race.Dispose(); over = true; break;
                        default: throw new Exception(call);
                    }
                    if (shown != null) fake.Out.Add(new JArray("hud", shown));
                    foreach (var one in step["out"]) web.Add((number, one));
                    foreach (var one in fake.Out) mine.Add((number, one));
                    var state = over ? null : Difference(step["state"], race.State(fake.Pulling), "state");
                    if (!over) states++;
                    if (state != null) trouble ??= $"step {number} {call} {Short(given)}: {state}";
                    number++;
                    steps++;
                }
                Reached(trace, reached);
                (web, mine) = (Settled(web), Settled(mine));
                for (int i = 0; i < Math.Max(web.Count, mine.Count); i++)
                {
                    outputs++;
                    string different = i >= web.Count ? $"mine has more: {Short(mine[i].what)} (step {mine[i].step})" : i >= mine.Count ? $"web has more: {Short(web[i].what)} (step {web[i].step})"
                        : Difference(web[i].what, mine[i].what, $"output {i}, step {web[i].step}/{mine[i].step} {Short(web[i].what)}\n        {Short(mine[i].what)}\n       ");
                    if (different == null) continue;
                    trouble = $"{different}\n    {trouble}";
                    break;
                }
                if (trouble == null) continue;
                troubles++;
                Console.WriteLine($"DIFFERENT {trace["test"]}\n    {trouble}");
            }
            Console.WriteLine($"{all["traces"].Count()} races of {all["results"].Count()} tests: {steps} steps, {outputs} outputs, {states} states compared, {troubles} races differ; {resets} resets skipped");
            Console.WriteLine("reached: " + string.Join(", ", reached.Select(one => $"{one.Key} {one.Value}")));
            Console.WriteLine("calls: " + string.Join(", ", calls.Select(one => $"{one.Key} {one.Value}")));
            return troubles + Samples(all["samples"], arguments[1], arguments.ElementAtOrDefault(2)) == 0 ? 0 : 1;
        }
    }
}
