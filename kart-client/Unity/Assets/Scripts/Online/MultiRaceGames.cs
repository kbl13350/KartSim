using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>What the rooms' other games change in a race with others: see RoomGames for their rooms, GameShow for what is seen of them.</summary>
    public sealed partial class MultiRace
    {
        const double NearKarts = 60;
        const int ContactEvery = 350;

        RaceMode mode;
        GameShow play;
        int giantsSent, contacts, lives = -1, crowdTurn, arenaEvents = -1;
        bool giantsOver, giantsMoving;
        readonly Queue<(int main, int extra, int status)> giants = new();
        readonly Dictionary<string, double> touched = new();

        internal static MultiRace Current => current;
        internal RaceMode Mode => mode;
        internal RacePhysics Physics => physics;
        internal TrackView Track => track;
        internal string Gameplay => Race.gameplay ?? link.Room.gameplay;
        internal GameShow Play => play;
        internal RaceHud Hud => hud;
        internal RaceReward Reward => Race.rewards != null && Race.rewards.TryGetValue(link.PlayerId, out var reward) ? reward : null;
        internal IEnumerable<(Racer racer, KartView view)> Karts => drivers.Select(driver => (driver.racer, driver.view));
        /// <summary>This client's clock now, and when the race began by it.</summary>
        internal double Clock => Now;
        internal double? StartedAt => startAt;
        internal double Local(double serverMs) => serverMs - clock;
        /// <summary>What the service's clock is ahead of this one.</summary>
        internal double ServerAhead => clock;
        internal RaceState State => race;
        internal float Ends => Race.finishDeadline is { } end && startAt != null ? (float)(end - clock) : float.NaN;
        /// <summary>The giant state of a racer; the own kart's without.</summary>
        internal GiantState Giant(Racer racer) => racer.own ? physics.Giant() : physics.Giant(racer.member.slot);
        internal bool GiantsOver => giantsOver;
        internal (KartState before, KartState now) OwnStates => (previous, state);

        RoomEquipment Wears(RoomMember member) => RoomGames.Worn(Race, member, RoomGames.Contest(link.Room) ? Race.roster.FirstOrDefault(one => one.playerId == link.PlayerId)?.equipment : null);

        /// <summary>Where the karts of a game without the track's own start line stand: position and forward of each place.</summary>
        double[] Starts() => mode switch
        {
            // The red team's line, then the blue one's.
            RaceMode.Brave => Race.rules.forwardTeam == 1 ? braveCourse.Document.starts : braveCourse.Document.starts.Skip(6).Concat(braveCourse.Document.starts.Take(6)).ToArray(),
            RaceMode.Deathmatch => Race.rules.arena.starts,
            RaceMode.Flag => Race.rules.flag.starts,
            _ => null,
        };

        PackData braveCourse;
        /// <summary>勇者组队: one team drives the course the other way round, on the same road.</summary>
        bool Backwards => mode == RaceMode.Brave && own.racer.Team != Race.rules.forwardTeam;
        PackData Course(PackData scenery) => Backwards ? braveCourse : scenery;

        /// <summary>幽灵模式: the others are seen through.</summary>
        bool Faint(Racer racer) => mode == RaceMode.Shadow && !racer.own;

        void EnterGame()
        {
            foreach (var driver in drivers) if (Faint(driver.racer)) SoloGhost.SeeThrough(driver.view);
        }

        /// <summary>The room's news for the game: whose life, whose flag.</summary>
        void UpdateGame()
        {
            if (mode != RaceMode.Deathmatch || Race.rules?.arena is not { } arena || arena.events < arenaEvents) return;
            arenaEvents = arena.events;
            var me = arena.players[link.PlayerId];
            bool again = lives >= 0 && me.sequence > lives;
            if (again) touched.Clear();
            lives = Math.Max(lives, me.sequence);
            physics.Life(me.alive, link.Room.phase == "finished" || arena.reason != null, arena.fallY, again ? me.spawnSlot : null);
        }

        /// <summary>The finish of a race whose end the game itself sets (race-room-coordination.ts).</summary>
        double? GameEnd() => Race.rules?.roadblockEnd is { } end ? (double)end["endAt"] : Race.rules?.arena?.endedAt ?? Race.finishDeadline;

        /// <summary>A tied flag game may go on: its end counts only when the service has decided.</summary>
        bool EndOpen => Race.rules?.flag is { outcome: null };

        /// <summary>挡人模式 ends on a stand for the runner alone.</summary>
        internal void StandAlone(string playerId, bool won)
        {
            show.Reset();
            foreach (var driver in drivers) { driver.view.gameObject.SetActive(false); driver.view.Effects?.Reset(); }
            if (AwardStand.Here && Array.Find(drivers, driver => driver.racer.member.playerId == playerId) is { } runner) stand = new AwardStand(physics.StartPose(0), playerId, runner.view, won, Now);
        }

        // ---- giants

        void HearGiant(JObject message)
        {
            if (!running || mode != RaceMode.Giant || giantsOver || fleet.Of((string)message["playerId"]) is not { Departed: false } kart) return;
            int number = (int)message["sequence"];
            if (number <= kart.Giants) return;
            if (number != kart.Giants + 1 || !physics.GiantReceive(kart.slot, (int)message["main"], (int)message["extra"], (int)message["status"], Now))
            {
                Close("多人比赛已停止：巨人有序状态链缺失或非法。");
                return;
            }
            kart.Giants = number;
        }

        void StepGiants()
        {
            if (mode != RaceMode.Giant) return;
            if (!giantsOver && (race.phase == 5 || link.Room.phase == "finished"))
            {
                giantsOver = true;
                physics.GiantOver();
            }
            foreach (var driver in drivers) if (driver.kart != null && !driver.kart.Departed) driver.kart.VisualScale = physics.Giant(driver.kart.slot).visualScale;
            foreach (var packet in physics.TakeGiantPackets()) if (!giantsOver) giants.Enqueue(packet);
            if (!giantsMoving && giants.Count > 0) SendGiants();
        }

        async void SendGiants()
        {
            giantsMoving = true;
            try
            {
                while (!closed && !giantsOver && giants.TryDequeue(out var packet)) await ((RaceLink)link).SendGiant(packet.main, packet.extra, packet.status, ++giantsSent);
            }
            catch (LobbyException refused) { if (!closed && link.Room.phase == "racing") Close("多人比赛已停止：" + Lobby.Tell(refused)); }
            finally { giantsMoving = false; }
        }

        /// <summary>A finish is told after what made the kart giant.</summary>
        async Awaitable GiantsSent() { while (!closed && !giantsOver && (giantsMoving || giants.Count > 0)) await Awaitable.NextFrameAsync(); }

        // ---- brave

        void HearBrave(JObject message) => (play as BraveShow)?.Heard((string)message["playerId"], (string)message["targetId"]);

        /// <summary>A sign for the others only: that it is lost changes nothing.</summary>
        internal async void TellBrave(string target)
        {
            try { await ((RaceLink)link).SendBrave(target); }
            catch (LobbyException) { }
        }

        /// <summary>The racers whose karts the own one pushed in this tick.</summary>
        internal IEnumerable<string> Pushed => drivers.Where(driver => driver.kart is { } kart && (race.kartHits & 1 << kart.slot) != 0).Select(driver => driver.kart.playerId);

        // ---- deathmatch

        /// <summary>Whom the own kart can touch: both alive, and neither fresh from a respawn (deathmatch-runtime.ts collidable).</summary>
        bool Touchable(string playerId, double serverNow)
        {
            if (mode != RaceMode.Deathmatch) return true;
            var arena = Race.rules.arena;
            var me = arena.players[link.PlayerId];
            return race.phase == 2 && arena.reason == null && link.Room.phase != "finished" && me.alive && !physics.Fallen && serverNow >= me.protectedUntil
                && arena.players.TryGetValue(playerId, out var other) && other.alive && serverNow >= other.protectedUntil;
        }

        void Touch(double at)
        {
            if (mode != RaceMode.Deathmatch || race.kartHits == 0) return;
            var arena = Race.rules.arena;
            foreach (var driver in drivers)
            {
                if (driver.kart is not { } kart || (race.kartHits & 1 << kart.slot) == 0 || driver.racer.Team == own.racer.Team || !Touchable(kart.playerId, at + clock)) continue;
                if (touched.TryGetValue(kart.playerId, out double last) && at - last < ContactEvery) continue;
                touched[kart.playerId] = at;
                TellTouch(kart.playerId, ++contacts, arena.players[link.PlayerId].sequence, arena.players[kart.playerId].sequence);
            }
        }

        async void TellTouch(string target, int sequence, int life, int targetLife)
        {
            try { await ((RaceLink)link).SendContact(target, sequence, life, targetLife); }
            catch (LobbyException) { }  // too far apart by the service's measure, or one of the two is out already
        }

        /// <summary>How much of a racer is to be seen: 0 out, 0.4 fresh from a respawn (deathmatch-runtime.ts opacity).</summary>
        internal float OpacityOf(string playerId)
        {
            if (mode != RaceMode.Deathmatch || Race.rules?.arena is not { } arena || !arena.players.TryGetValue(playerId, out var life)) return 1;
            return !life.alive || playerId == link.PlayerId && physics.Fallen ? 0 : Now + clock < life.protectedUntil ? 0.4f : 1;
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        /// <summary>Which way (degrees, right is more) the test's driver has to go in a game without a course: the flag, its goal, the nearest opponent.</summary>
        internal string DevWhere() => $"kart {own.view.transform.position} shown {own.view.gameObject.activeInHierarchy} scale {own.view.transform.localScale}, state {state.position} {state.speedKmh:0} km/h, camera {Camera.transform.position} looks {Camera.transform.forward}, flag {Race.rules?.flag?.holder} {Race.rules?.flag?.position}";
        /// <summary>Metres to the nearest player (no standing racer) of the other team.</summary>
        internal float DevNear() => drivers.Where(driver => driver != own && driver.racer.Team != own.racer.Team && !driver.racer.member.name.StartsWith("陪练")).Select(driver => (driver.view.transform.position - own.view.transform.position).magnitude).DefaultIfEmpty(9999).Min();
        internal float? DevAim()
        {
            var me = own.view.transform;
            Vector3 Here(Vector3 web) => new(-web.x, web.y, web.z);
            Vector3? to = null;
            if (Race.rules?.flag is { } flag)
                to = flag.holder == link.PlayerId ? Gameplay == "flagTeam" ? Here(own.racer.Team == 1 ? flag.red : flag.blue) : null
                    : Array.Find(drivers, driver => driver.racer.member.playerId == flag.holder)?.view.transform.position ?? Here(flag.position);
            else if (Race.rules?.arena is var arena && (arena != null || Mode == RaceMode.Brave))
                to = drivers.Where(driver => driver.racer.Team != own.racer.Team && !driver.racer.member.name.StartsWith("陪练") && arena?.players[driver.racer.member.playerId].alive != false).Select(driver => driver.view.transform.position)
                    .OrderBy(at => (at - me.position).sqrMagnitude).Cast<Vector3?>().FirstOrDefault();
            return to is { } aim ? Vector3.SignedAngle(Vector3.ProjectOnPlane(me.forward, Vector3.up), Vector3.ProjectOnPlane(aim - me.position, Vector3.up), Vector3.up) : null;
        }
#endif

        // ---- 50 racers

        /// <summary>
        /// Among more than a room of eight only near karts are followed for how their draft looks, and a third of them at a time
        /// (remote-slipstream.ts). True when this one is left for now.
        /// </summary>
        bool Skipped(Driver driver, int turn)
        {
            bool far = (driver.now - state.position).sqrMagnitude > NearKarts * NearKarts;
            if (far) driver.slipstream.Reset();
            return far || turn % 3 != crowdTurn;
        }
    }
}
