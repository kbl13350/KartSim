using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;
using UnityEngine;

// What the parts of the multiplayer game know of each other. Names and shapes follow SERVER_PROTOCOL.md
// and client/src/multiplayer/room-validation.ts of the web client; points and turns are in Unity's frame here.
namespace KartClient
{
    // ---- the room, as the service sends it (read with Json.NET)

    public sealed class RoomEquipment { public Dictionary<int, int> itemIds = new(); public int kartSerial, valueAt3E, exceedType; public string systemKart, systemKartVariant; }
    public sealed class RoomMember { public string playerId, name, initial; public int slot; public bool ready, changing, gm, ai; public int? team; public RoomEquipment equipment; public bool phone; }
    public sealed class ChatLine { public long sequence; public string playerId, name, text; public bool phone; }
    public sealed class KickVote { public string voteId, targetId; public string[] eligibleIds, yesIds, noIds; public double deadline; }
    public sealed class RaceFinish { public string playerId; public long elapsedMs; }
    public sealed class RaceResult { public string playerId; public int rank; public long? elapsedMs; public long points; public string[] titles; }
    public sealed class RaceReward { public long exp, lucci, coupon, koin; }
    public sealed class ItemRules { public string ruleset, table; }

    public sealed class RaceSnapshot
    {
        public string raceId, channelName, gameplay, trackId;
        public double loadingDeadline;
        public RoomMember[] roster;
        public string[] loadedIds, returnedIds;
        public double? startAt, finishDeadline, raceOverAt;
        public RaceFinish[] finishes;
        public RaceResult[] results;
        public ChatLine[] chat;
        public int? winningTeam;
        public Dictionary<int, long> teamScores;
        public ItemRules item;
        public Dictionary<string, int> startSlots;
        public Dictionary<string, RaceReward> rewards;
        public bool randomTeam;
        /// <summary>What the other games carry (RoomGames.cs); null in 竞速赛 and 道具赛.</summary>
        public RaceRules rules;
    }

    public sealed class RoomSnapshot
    {
        public string roomId, name, mode, speedVersion, channelName, gameplay, resourceVersion, hostId, phase, trackId, raceError;
        public long revision;
        public int capacity, speed;
        public RoomMember[] members;
        public int? randomTrackCode;
        public double? autoStartAt;
        public int[] closedSlots;
        public KickVote kickVote;
        public bool locked, randomTeam;
        public ChatLine[] chat;
        public RaceSnapshot race;

        public bool Team => mode == "team";
        public bool Items => RoomGames.Items(gameplay);
    }

    /// <summary>One line of the room list.</summary>
    public sealed class RoomLine
    {
        public string roomId, name, mode, channelName, gameplay, trackId, hostName, phase;
        public bool locked, gaming;
        public int count, capacity, speed;
        public int? randomTrackCode;
    }

    /// <summary>A refusal of the service: the message is its code (Lobby.Tell turns it into words).</summary>
    public sealed class LobbyException : Exception { public JObject Body; public LobbyException(string code, JObject body = null) : base(code) => Body = body; }

    /// <summary>The way into the lobby and its rooms. All calls and events are on Unity's main thread.</summary>
    public interface ILobby
    {
        bool Connected { get; }
        string PlayerId { get; }
        /// <summary>The room the player is in, or null. While it races this is the race server's newer snapshot.</summary>
        RoomSnapshot Room { get; }
        /// <summary>The service's clock now, in its milliseconds.</summary>
        double ServerNow { get; }
        event Action Changed;                 // Connected or Room
        event Action<ChatLine> Chat;          // room chat, and race chat while racing
        event Action<string, bool> Said;      // a message for the player; true: trouble
        /// <summary>The room races, but without this player: he came after the start, could not load, or is back already. He may leave it.</summary>
        bool Waiting { get; }
        event Action<IRaceLink> RaceStarting; // a race of this room begins to load; answer with Loaded or LoadFailed
        Awaitable Open(string address, string token, string nickname, RoomEquipment equipment);
        Awaitable<(RoomLine[] rooms, int total)> List(string gameplay, int page, JObject filters = null);
        Awaitable Create(JObject form);
        Awaitable Join(string roomId, string password, string invitedBy = null);
        Awaitable Leave();
        /// <summary>A room command (ready, start, team, slot, kick, track …); roomId and revision are filled in.</summary>
        Awaitable<JObject> Command(string type, JObject fields = null);
        /// <summary>等级赛: tier-join with a season, tier-status, tier-cancel; answers with the queue or, when the match is made, with the room.</summary>
        Awaitable<JObject> Tier(string type, int? season = null);
        Awaitable Say(string text);
        /// <summary>What the player wears has changed.</summary>
        Awaitable Wear(RoomEquipment equipment);
        void Close();
    }

    // ---- a race on its game server

    [Flags] public enum MotionPart { None = 0, Presentation = 1, Progress = 2, Reset = 4, Collision = 8, Animation = 16, Routing = 32, Scale = 64 }

    /// <summary>One motion frame (payload.ts). Numbers are as on the wire: z up, quaternion w x y z; Wire turns them.</summary>
    public struct MotionFrame
    {
        public int slot, recipientMask;
        public uint sequence, tick;
        public MotionPart parts;
        public Vector3 position, linearVelocity, angularVelocity, force, torque;
        public Quaternion rotation;
        // presentation
        public float forwardSpeed, rawSteer, tireTransient, collisionStrength;
        public int boosterState, visualScaleMode, landingSequence, collisionSequence;
        public bool frontLamp, rearLamp, motorcycle, instantAcceleration;
        // progress, reset
        public double distance;
        public int lap;
        public uint? finishElapsedMs;
        public uint resetStartedAt;
        // collision
        public bool collisionActive;
        public float collisionScaleX, collisionScaleY;
        // animation
        public int physicsState, dualMode, dualBoosterState;
        public bool dualTeam, chargerActive;
        public float displaySpeedKmh, dualReadyRemainingMs;
        // routing, scale
        public int motionMode, observedSlot;
        public Vector3 visualScale;
    }

    /// <summary>The connection of one race. It ends by itself when the room goes home.</summary>
    public interface IRaceLink
    {
        string RoomId { get; }
        string RaceId { get; }
        string PlayerId { get; }
        /// <summary>This player's slot in motion frames.</summary>
        int Slot { get; }
        /// <summary>The room's newest snapshot during this race; Updated tells of a new one.</summary>
        RoomSnapshot Room { get; }
        double ServerNow { get; }
        /// <summary>This player's round trip to the race server in ms, 0 while unknown.</summary>
        float RoundTripMs { get; }
        /// <summary>Another player's round trip in ms, or null.</summary>
        float? LatencyOf(string playerId);
        bool Ended { get; }
        event Action Updated;
        event Action<string> Over;            // the race is gone (left, lost, cancelled): the reason, or null when all went well
        event Action<MotionFrame> Motion;     // of another racer
        event Action<JObject> Item;           // item events (used, placed, hit, slots, scan, lucci …), not the replies
        event Action<JObject> TeamGauge;
        event Action<ChatLine> Chat;
        Awaitable Loaded();
        Awaitable LoadFailed();
        void Send(in MotionFrame frame);
        Awaitable<JObject> SendItem(string action, JObject fields = null);
        Awaitable SendTeamCharge(float charge, int sequence);
        Awaitable Say(string text);
        Awaitable Finish(int elapsedMs, int boosterCount, bool? perfectStart = null);
        /// <summary>Back to the room (from the results), staying in it.</summary>
        Awaitable Return();
        /// <summary>Out of the race and the room.</summary>
        Awaitable Leave();
    }

    // ---- the race itself, for its display and its items

    /// <summary>A racer as the race shows them this frame.</summary>
    public sealed class Racer
    {
        public RoomMember member;
        public bool own, shown, finished, departed;
        public bool silent;             // nothing was heard of them for five seconds
        public bool unseen;             // this player cannot see them now (item 隐身): no mark on the map
        public Vector3 position, velocity;
        public Quaternion rotation = Quaternion.identity;
        public Transform view;          // the kart in the scene, null until it is loaded
        public float speedKmh;
        public double distance;         // along the route from the start line, over all laps, in metres
        public int lap, rank;           // both from 1
        public int finishMs;            // 0 while racing
        public int Team => member.team ?? 0;
    }

    /// <summary>The multiplayer race under way. The race game keeps it; the displays and the items read it.</summary>
    public interface IRaceView
    {
        IRaceLink Link { get; }
        RaceSnapshot Race { get; }
        bool Team { get; }
        bool Items { get; }
        Racer Own { get; }
        /// <summary>All racers, by rank.</summary>
        IReadOnlyList<Racer> Racers { get; }
        Racer Of(string playerId);
        /// <summary>Milliseconds since the start, negative before it.</summary>
        double RaceMs { get; }
        /// <summary>The team gauge from 0 to 1, for team races.</summary>
        float TeamGauge { get; }
        Camera Camera { get; }
    }

    /// <summary>What a multiplayer race shows over the picture: ranks, chat, finish, results.</summary>
    public interface IRaceDisplay
    {
        void Begin(IRaceView race);
        /// <summary>Every frame of the race, after the racers have moved.</summary>
        void Show(IRaceView race, in KartState own);
        /// <summary>The results of the room are there; calls back when the player goes on.</summary>
        void ShowResults(IRaceView race, Action back);
        void End();
    }

    // ---- item races

    /// <summary>What the item display draws each frame (item-hud-state.ts and item-race-p3-contract.ts of the web client).</summary>
    public interface IItemDisplay { void Show(ItemFeed feed); void Hide(); }

    /// <summary>
    /// The item race of this player: slots, use, aiming, hits. The race game owns it and calls it;
    /// it draws through IItemScene (models, sounds) and IItemDisplay (slots, warnings).
    /// </summary>
    public interface IItemRace
    {
        /// <summary>Before the physics steps of a frame.</summary>
        void Update(double raceMs);
        /// <summary>After the racers have moved and the camera stands.</summary>
        void Present(double raceMs);
        void Use(bool down);        // the item key: down aims or uses, up fires
        void Swap();
        void Change();
        /// <summary>The item key is let go without firing: the window lost the focus, a menu opened.</summary>
        void Cancel();
        void Dispose();
    }

    /// <summary>One frame of the item display. Times are race milliseconds; see item-hud-state.ts for each field.</summary>
    public sealed class ItemFeed
    {
        public struct Notice { public bool good; public int item; public string text; public double at; public bool phone; }
        public struct LogLine { public string attacker, victim; public int item, team; public bool failed; public double at; public bool attackerPhone, victimPhone; }
        public struct Scan { public string playerId; public int[] slots; }

        public double now;
        public int[] slots = { -1, -1 };        // item per slot, -1 empty; 0 is the current one
        public int?[] slotIcons;                // the special booster's icon
        public int[] slotRounds;                // missiles left in a launcher of five, 0 for other items; null without one
        public double? lockLeftMs, timeBombLeftMs;
        public float? reorder;                  // 0 to 1 while the two slots change places
        public int slotChangers, itemChangers;  // cards held: -1 a voucher (without end), 0 hides the row
        public bool slotUsable, itemUsable;
        public string aim;                      // null, "aiming", "inrange", "ontarget"
        public Vector2 aimAt;                   // on the 1600 x 900 stage, from the top left
        public float aimProgress;
        public string warning;                  // null, "rocket", "waterfly"
        public float cloud;                     // 0 none, up to 1
        public int cloudVariant;
        public string overlay;                  // tiger, panther, delivery, dinoClaw, cashPlus, honey, oil, lion, darkCloud
        public double overlayUntil;
        public float overlayOpacity;
        public double? startItemFlash, abuseUntil, lucciAt;
        public int lucci;
        public string tutorial;                 // null, "changer", "avoidTeamkill"
        public string[] talisman;               // left, right, up, down
        public int talismanDone;
        public double? talismanFailedAt;
        public int? infoCard;
        public readonly List<Notice> notices = new();
        public readonly List<LogLine> log = new();
        public readonly List<Scan> scan = new();
    }

    public struct ItemUse { public int useId, item, count; public string user; public string[] targets; public double startMs, etaMs; public Vector3? point, facing; public bool extra; }   // extra: one more object of a use shown before; facing: of a barricade
    public struct ItemPlacement { public int useId, item; public string user; public Vector3 point; public Vector3? facing; public double startMs; }
    public struct ItemHit { public int useId, item, shot; public string victim, user, by, variant; public bool blocked; public double atMs; public Vector3? position; }
    /// <summary>A hazard that belongs to the track (item-hazards.ts): banana, mine, invisible mine, water mine.</summary>
    public struct ItemHazard { public int id, item; public float radius; }

    /// <summary>
    /// The items in the scene: boxes, missiles, traps, effects on karts, sounds (item-race-presenter.ts and item-cubes.ts).
    /// Points are Unity's, times race milliseconds. Every call may be repeated: one use shows once.
    /// kinds of kart effects are the web's: trap, spin, slow, flip, pull, shield, escapeShield, invincible, invisible, hold, knockback …
    /// </summary>
    public interface IItemScene
    {
        void Used(in ItemUse use);
        void Placed(in ItemPlacement placement);
        void Hit(in ItemHit hit);
        void Removed(int useId);
        void KartEffect(string playerId, string kind, double startMs, double durationMs, string target = null, bool visibleToMe = false, int item = 0, int holdUseId = 0);
        /// <summary>holdUseId: of several holds on a kart only this use's, 0 all; atMs: not now but then.</summary>
        void EndKartEffect(string playerId, string kind, bool tail = true, int holdUseId = 0, double? atMs = null);
        void Sound(int item, string stem, Vector3? position = null, string key = null, bool loop = false);
        void StopSound(string key);
        void StartItemFlash(double atMs);
        /// <summary>The own kart moved from one place to another: the boxes it took, each of which then is gone for a while.</summary>
        void TakeBoxes(Vector3 from, Vector3 to, double raceMs, List<int> taken);
        IReadOnlyList<ItemHazard> Hazards { get; }
        Vector3? HazardPosition(int id);
        /// <summary>How far a hit carries the drawn kart away from its racer now: the camera goes along, but does not turn with it.</summary>
        Vector3 Lift(string playerId);
        /// <summary>1 as usual; 0 for a kart this player cannot see: also no name and no mark on the map; between: half seen through.</summary>
        float Opacity(string playerId);
        /// <summary>False while the balloon that took a missile for its racer is gone: it is not drawn then.</summary>
        bool BalloonVisible(string playerId) => true;
        /// <summary>While a magnet's field is around this racer's kart: the kart then does not show its own.</summary>
        bool Pulling(string playerId) => false;
        /// <summary>Every frame, after the racers have moved.</summary>
        void Show(IRaceView race, double raceMs);
        void Dispose();
    }

    /// <summary>What items do to the own kart: the physics' item part (native/kart_client.h). Kinds and options are item-effects.ts's.</summary>
    public interface IItemPhysics
    {
        int SlotCapacity { get; }
        void SetItemSlots(int[] slots);
        bool Apply(string kind, double durationMs, JObject options = null);
        bool End(string kind, int source = 0);
        bool Immune { get; }
        bool CanUseItem { get; }
        double EscapeShieldLeftMs { get; }
        double LeftMs(string kind);
        /// <summary>How long ago an effect began on its own timeline, and its whole length; null when it does not run.</summary>
        (double sinceMs, double lengthMs)? Running(string kind);
        /// <summary>Effect events since the last call: kind, phase (start or end), atMs in race time, reason.</summary>
        IReadOnlyList<(string kind, string phase, double atMs, string reason)> TakeEvents();
        IReadOnlyList<(string direction, double atMs)> TakeDirectionPresses();
        bool HasSource(string kind, int source);
        /// <summary>The hold of this use ends so much later; the others go on.</summary>
        bool EscapeHold(double delayMs, int useId);
        bool StartBooster(string kind = null, double? durationMs = null);
        bool CancelBooster();
        int PhysicsState { get; }
        /// <summary>A reset holds the kart: no use, no hits, no boxes.</summary>
        bool Suspended { get; }
        /// <summary>Where a pull pulls to: right before Apply("pull", …) and in every Update while it runs; null: the target is gone.</summary>
        void PullTarget(Vector3? point);
        /// <summary>The road so many metres ahead of the own kart; null when it is not known.</summary>
        Vector3? RouteAhead(float metres);
        /// <summary>Across the road there.</summary>
        Vector3? RouteAxisAhead(float metres);
    }
}
