using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;

namespace KartClient
{
    /// <summary>A driver who walks through 卡丁城 (city-walker.ts), half as large as elsewhere.</summary>
    sealed class CityWalker
    {
        const float Hurried = 1.9f;
        static GamePack strides;
        DriverOnFoot driver;
        Vector3 at;
        bool gone;

        /// <summary>It can be seen, or cannot be loaded.</summary>
        public bool Ready => driver != null;
        public bool Failed { get; private set; }
        public bool Seen { get; private set; }
        public Vector3 At => at;

        public CityWalker(RoomEquipment worn, string server) => Load(worn, server);

        async void Load(RoomEquipment worn, string server)
        {
            int character = worn.itemIds.GetValueOrDefault(1) is > 0 and var chosen ? chosen : 2;
            var outfit = MyRoomScene.OnFoot(new Outfit(0, character, 0, worn.itemIds.GetValueOrDefault(70), worn.itemIds));
            try
            {
                strides ??= new GamePack(await MyRoomBook.Strides(server));
                var made = await DriverOnFoot.Create(null, outfit, server, 0);
                if (gone) { made.Dispose(); return; }
                driver = made;
                driver.Root.gameObject.SetActive(Seen);
                if (MyRoomBook.Stride(character) is >= 0 and var clip) driver.Learn(strides, clip);
                await driver.Dress(outfit.worn, server, true);
            }
            catch (Exception error) { Failed = true; Debug.LogWarning($"driver {character} on foot: {error.Message}"); }
        }

        /// <summary>`yaw` in the game's frame; whether it walks shows by how far it came when nobody says so.</summary>
        public void Show(Vector3 feet, float yaw, float seconds, bool? walking = null, bool? running = null)
        {
            float far = (feet - at).magnitude;
            at = feet;
            Hide(false);
            bool walks = walking ?? far > 0.002f, runs = running ?? far > 0.03f;
            if (driver == null) return;
            driver.Place(feet, Quaternion.Euler(0, -yaw * Mathf.Rad2Deg, 0), CityData.Scale);
            driver.Show(seconds * (walks && runs ? Hurried : 1), walks);
        }

        public void Hide(bool hidden = true)
        {
            Seen = !hidden;
            if (driver != null && driver.Root.gameObject.activeSelf == hidden) driver.Root.gameObject.SetActive(!hidden);
        }

        public void Dispose() { gone = true; driver?.Dispose(); driver = null; }
    }

    /// <summary>Getting out, walking, getting into karts (city-onfoot.ts); the karts that stand about and the back seats.</summary>
    sealed partial class City
    {
        const double ExitBelow = 12, Reach = 4, SideStep = 1.2;
        const float LookFrom = 2.4f, LookHigh = 1.25f, LookAt = 0.55f, RideFrom = 3.4f, RideHigh = 1.7f, Wide = 62;
        /// <summary>Behind the driver and a little to the right, in the frame of the kart's seat.</summary>
        static readonly Vector3 backSeat = new(0.34f, 0.5f, 0.14f);
        static readonly int[] kartSlots = { 2, 3, 4, 20, 27 };

        sealed class Parked { public CityVehicle vehicle; public KartView view; public RoomEquipment worn; }
        sealed class Riding { public Transform driver, holder, home; public KartView of, source; }

        readonly Dictionary<int, CityVehicle> vehicles = new();
        readonly Dictionary<int, CityMember> members = new();
        readonly Dictionary<int, Parked> parked = new();
        readonly Dictionary<string, CityWalker> walkers = new();
        readonly Dictionary<string, Riding> riding = new();
        CityWalker walker;
        CitySeat seat;
        CityFoot foot;
        /// <summary>Whose kart the own one is now.</summary>
        int kartOf;
        bool asking, walking;
        float yaw;
        double walkedAt;

        internal CitySeat Seat => seat;
        internal bool OnTwoFeet => seat == CitySeat.Foot;
        internal bool Seated => seat == CitySeat.Driver;
        /// <summary>Where the own kart is, whoever drives it.</summary>
        internal CityPose? MinePose => Mine is not { } mine ? null : mine.driver == Me ? KartPose : Pose(mine);
        internal CityVehicle Mine => vehicles.GetValueOrDefault(Me);
        internal IReadOnlyDictionary<int, CityVehicle> Vehicles => vehicles;
        internal IReadOnlyDictionary<int, CityMember> Members => members;
        /// <summary>From the phone's stick: x to the right, y ahead.</summary>
        internal Vector2 Stick;

        void SettleSeats()
        {
            foreach (var one in snapshot.vehicles) vehicles[one.id] = one;
            foreach (var one in snapshot.members) members[one.id] = one;
            kartOf = Me;
            fleet.Dropping += Lift;
            foreach (var one in snapshot.members) Seating(one);
        }

        void Joined(CityMember member, CityVehicle vehicle)
        {
            members[member.id] = member;
            if (vehicle != null) vehicles[vehicle.id] = vehicle;
            Seating(member);
        }

        void Left(int id, string of)
        {
            members.Remove(id);
            GetUp(of);
            if (walkers.Remove(of, out var walks)) walks.Dispose();
        }

        void Worn(int id, RoomEquipment equipment)
        {
            if (members.TryGetValue(id, out var member))
            {
                member.equipment = equipment;
                if (walkers.Remove(member.playerId, out var walks)) walks.Dispose();
            }
            if (vehicles.TryGetValue(id, out var vehicle)) vehicle.equipment = equipment;
        }

        bool HeardSeat(string type, JObject of)
        {
            switch (type)
            {
                case "city-vehicle":
                {
                    var now = CityRead.Vehicle(of["vehicle"]);
                    var before = vehicles.GetValueOrDefault(now.id);
                    vehicles[now.id] = now;
                    // Somebody drove the own kart away and left it elsewhere.
                    if (now.id == kartOf && now.driver == 0 && !Seated && before != null && before.driver != 0 && before.driver != Me) Teleport(now.pose, false);
                    return true;
                }
                case "city-vehicle-gone":
                    vehicles.Remove((int)of["id"]);
                    return true;
                case "city-seat":
                {
                    int id = (int)of["id"];
                    var pose = CityRead.Pose(of["pose"]);
                    if (members.TryGetValue(id, out var member))
                    {
                        (member.seat, member.vehicle) = (CityRead.Seat(of["seat"]), (int?)of["vehicle"] ?? 0);
                        if (pose != null) member.pose = pose;
                    }
                    if (of["vehicle"] is JObject full && CityRead.Vehicle(full) is { } its) vehicles[its.id] = its;
                    if (id != Me) { if (member != null) Seating(member); return true; }
                    // What one asked for oneself comes with the answer.
                    if ((string)of["reason"] is not { } reason || CityRead.Seat(of["seat"]) != CitySeat.Foot || pose is not { } at) return true;
                    Notice(reason == "recalled" ? "车主收回了这辆车，你下车了。" : "司机下车了，你也下了车。");
                    OnFoot(at);
                    return true;
                }
            }
            return false;
        }

        /// <summary>How somebody else is seen where he sits: at the wheel of another's kart he drives that one.</summary>
        void Seating(CityMember member)
        {
            if (member.id == Me || fleet.Of(member.id) is not { } peer) return;
            peer.hidden = member.seat != CitySeat.Driver;
            if (peer.hidden) return;
            GetUp(member.playerId);
            var its = vehicles.GetValueOrDefault(member.vehicle > 0 ? member.vehicle : member.id);
            fleet.Look(peer, its == null || its.owner == member.id ? member.equipment : Driven(its.equipment, member.equipment));
        }

        /// <summary>The owner's kart with its driver.</summary>
        internal static RoomEquipment Driven(RoomEquipment kart, RoomEquipment rider)
        {
            var both = Equipment.Json(rider);
            var (items, from) = ((JObject)both["itemIds"], Equipment.Json(kart));
            foreach (int slot in kartSlots) { items.Remove($"{slot}"); if (from["itemIds"][$"{slot}"] is { } worn) items[$"{slot}"] = worn; }
            foreach (string field in new[] { "kartSerial", "exceedType", "valueAt3E", "systemKart", "systemKartVariant" }) { both.Remove(field); if (from[field] is { } value) both[field] = value; }
            return Equipment.Read(both);
        }

        // ---- E, L, R

        /// <summary>Where the walker is on the map.</summary>
        internal CityPose FootPose
        {
            get { double degrees = 180 - foot.yaw * 180 / Math.PI; return new CityPose { x = foot.x - CityData.OffsetX, y = foot.y, z = foot.z + CityData.OffsetZ, heading = (degrees % 360 + 360) % 360 }; }
        }

        /// <summary>Where one is, driving, walking or riding along.</summary>
        internal CityPose? Here => seat == CitySeat.Foot ? FootPose : Seated ? KartPose : Carrier is { } peer ? CityData.PoseOf(peer.shown, peer.turnShown * Vector3.forward) : null;

        /// <summary>Who drives the kart one rides on.</summary>
        CityFleet.Peer Carrier => vehicles.Values.FirstOrDefault(one => one.passenger == Me) is { } its ? fleet.Of(its.driver) : null;

        internal CityPose Pose(CityVehicle its) => its.driver == 0 || its.driver == Me || fleet.Of(its.driver) is not { placed: true } peer ? its.pose : CityData.PoseOf(peer.shown, peer.turnShown * Vector3.forward);

        /// <summary>The kart that one would get into here, and what is in the way: drive, ride, locked, full.</summary>
        internal (CityVehicle its, string how)? Next()
        {
            if (seat != CitySeat.Foot) return null;
            var at = FootPose;
            (CityVehicle, string)? best = null;
            double least = double.PositiveInfinity;
            foreach (var one in vehicles.Values)
            {
                var pose = Pose(one);
                double apart = CityData.Apart(pose.x, pose.z, at.x, at.z);
                if (apart > Reach) continue;
                string how = one.locked && one.owner != Me ? "locked" : one.driver == 0 ? "drive" : one.passenger == 0 ? "ride" : "full";
                if (how is "locked" or "full") apart += 100;
                if (apart < least) (best, least) = ((one, how), apart);
            }
            return best;
        }

        /// <summary>E, or the button on the phone: out of the kart or into one.</summary>
        internal async void Change()
        {
            if (asking) return;
            if (seat == CitySeat.Foot)
            {
                if (Next() is not { } next) { Notice("附近没有可以上的车。"); return; }
                if (next.how == "locked") { Notice($"{next.its.ownerName}的车上锁了。"); return; }
                if (next.how == "full") { Notice("这辆车坐满了。"); return; }
                asking = true;
                try
                {
                    var reply = await link.Ask("city-enter", new JObject { ["vehicle"] = next.its.id });
                    if (closed) return;
                    var its = reply["vehicle"] is JObject full ? vehicles[next.its.id] = CityRead.Vehicle(full) : next.its;
                    if (CityRead.Seat(reply["seat"]) == CitySeat.Driver) await AtTheWheel(its, CityRead.Tank(reply["fuel"]));
                    else Ride(its);
                }
                catch (LobbyException refused) { Notice(SeatTrouble(refused.Message)); }
                finally { asking = false; }
                return;
            }
            if (Seated && state.velocity.magnitude * 3.6 > ExitBelow) { Notice("请先停车再下车。"); return; }
            CityPose? out_ = null;
            var kart = KartPose;
            if (Seated)
            {
                double h = kart.heading * Math.PI / 180;
                var side = new CityPose { x = kart.x - SideStep * Math.Cos(h), y = kart.y, z = kart.z - SideStep * Math.Sin(h), heading = kart.heading };
                side.y = GroundAt(side.x, side.z, kart.y) ?? side.y;
                out_ = side;
            }
            asking = true;
            try
            {
                var reply = await link.Ask("city-exit", out_ is { } wanted ? new JObject { ["pose"] = CityRead.Json(wanted) } : null);
                if (closed) return;
                if (reply["vehicle"] is JObject full && CityRead.Vehicle(full) is { } its) vehicles[its.id] = its;
                OnFoot(CityRead.Pose(reply["pose"]) ?? out_ ?? kart);
            }
            catch (LobbyException refused) { Notice(SeatTrouble(refused.Message)); }
            finally { asking = false; }
        }

        internal async void Lock()
        {
            if (asking || Mine is not { } mine) return;
            asking = true;
            try
            {
                var reply = await link.Ask("city-lock", new JObject { ["locked"] = !mine.locked });
                var its = CityRead.Vehicle(reply["vehicle"] ?? reply);
                vehicles[its.id] = its;
                Notice(its.locked ? "你的车已上锁，别人开不走也坐不上。" : "你的车已解锁，谁都可以开走或搭车。");
            }
            catch (LobbyException refused) { Notice(SeatTrouble(refused.Message)); }
            finally { asking = false; }
        }

        /// <summary>R on foot.</summary>
        internal void StepToRoad()
        {
            var at = FootPose;
            double least = double.PositiveInfinity;
            CityPose road = at;
            for (int i = 0; i < CityData.Samples.Length; i += 5)
            {
                double apart = CityData.Apart(CityData.Samples[i], CityData.Samples[i + 1], at.x, at.z);
                if (apart >= least) continue;
                least = apart;
                road = new CityPose { x = CityData.Samples[i], z = CityData.Samples[i + 1], y = CityData.Samples[i + 2], heading = (Math.Atan2(CityData.Samples[i + 3], -CityData.Samples[i + 4]) * 180 / Math.PI + 360) % 360 };
            }
            Stand(road);
            road.y = foot.y;
            link.Tell("city-respawn", new JObject { ["pose"] = CityRead.Json(road) });
        }

        double? GroundAt(double x, double z, double y) => physics.Ground(x + CityData.OffsetX, z - CityData.OffsetZ, y);

        void Stand(in CityPose pose)
        {
            foot = new CityFoot { x = pose.x + CityData.OffsetX, y = GroundAt(pose.x, pose.z, pose.y) ?? pose.y, z = pose.z - CityData.OffsetZ, yaw = Math.PI - pose.heading * Math.PI / 180 };
            yaw = (float)foot.yaw;
        }

        // ---- the seats

        void OnFoot(in CityPose pose)
        {
            bool rode = seat == CitySeat.Passenger;
            seat = CitySeat.Foot;
            fuel?.Take(null);
            physics.Release();
            if (rode) GetUp(playerId);
            Driverless(true);
            Stand(pose);
            walker ??= new CityWalker(worn, Address);
        }

        async Awaitable AtTheWheel(CityVehicle its, CityTank tank)
        {
            if (seat == CitySeat.Passenger) GetUp(playerId);
            if (its.id != kartOf)
            {
                Notice(its.owner == Me ? "坐回了你的车。" : $"上了{its.ownerName}的车。");
                await Mount(its.owner == Me ? worn : Driven(its.equipment, worn));
                if (closed) return;
                kartOf = its.id;
            }
            seat = CitySeat.Driver;
            Teleport(its.pose, false);
            physics.LockCity(false);
            Driverless(false);
            if (tank != null) fuel?.Take(tank);
            walker?.Hide();
        }

        void Ride(CityVehicle its)
        {
            seat = CitySeat.Passenger;
            physics.Release();
            fuel?.Take(null);
            walker?.Hide();
            Driverless(true);
            var driver = fleet.Of(its.driver);
            if (driver != null) SitBehind(playerId, view, driver.view);
            Notice($"坐上了{driver?.member.name ?? "别人"}的车后座，按 E 下车。");
        }

        void Driverless(bool on)
        {
            if (riding.ContainsKey(playerId)) return;
            view.ShowRider(!on);
            if (view.Driver) view.Driver.gameObject.SetActive(!on);
        }

        /// <summary>Another kart in the place of the own one, or the own one after a visit to the garage; whoever calls puts it somewhere.</summary>
        async Awaitable Mount(RoomEquipment equipment)
        {
            var made = await CityKart.Fetch(equipment, Address, game);
            var heard = new RaceSounds(made.Chassis.Document.id, made.Pet, CityData.Track, scenery, Address);
            await heard.Here();
            var tuning = await game.Tuning(made.Chassis, equipment);
            if (closed) { heard.Dispose(); return; }
            physics.ChangeKart(SpeedLevels.Part(made.Chassis, driving, made.Pet, tuning));
            GetUp(playerId);
            foreach (string id in riding.Where(one => one.Value.of == view).Select(one => one.Key).ToArray()) GetUp(id);
            view.Effects?.Reset();
            Destroy(view.gameObject);
            sounds.Dispose();
            (own, sounds, view) = (made, heard, made.Build(Instance, 0));
            view.Around.Road = physics.Road;
            if (view.Effects != null) view.Effects.Blurs = false;
            sounds.Begin(tickAt);
            hud.SetRace(Content.Track(CityData.Track), own.Chassis.Document.id, nickname);
        }

        void SitBehind(string id, KartView his, KartView of)
        {
            GetUp(id);
            if (!his || !of || !his.Driver || !of.Mount) return;
            var holder = new GameObject("Back seat").transform;
            holder.SetParent(of.Mount, false);
            holder.localPosition = backSeat;
            riding[id] = new Riding { driver = his.Driver, holder = holder, home = his.Driver.parent, of = of, source = his };
            his.Driver.SetParent(holder, false);
            his.Driver.gameObject.SetActive(true);
            his.SeatPet(holder);
        }

        void GetUp(string id)
        {
            if (!riding.Remove(id, out var one)) return;
            if (one.source) one.source.SeatPet(null);
            if (one.driver) { if (one.home) one.driver.SetParent(one.home, false); else Destroy(one.driver.gameObject); }
            if (one.holder) Destroy(one.holder.gameObject);
        }

        /// <summary>A kart goes: who sits behind on it, and whose driver sits on another one, come home first.</summary>
        void Lift(CityFleet.Peer peer)
        {
            GetUp(peer.member.playerId);
            foreach (string id in riding.Where(one => one.Value.of == peer.view).Select(one => one.Key).ToArray()) GetUp(id);
        }

        // ---- each picture

        void WalkOn(double now, float seconds)
        {
            bool shows = Seated || vehicles.GetValueOrDefault(kartOf) is null or { driver: 0 };
            if (view.gameObject.activeSelf != shows) view.gameObject.SetActive(shows);
            if (seat == CitySeat.Foot)
            {
                var (ahead, turn, run) = Steps();
                var step = physics.Walk(ref foot, ahead, turn, run, seconds);
                walking = step.moving;
                walker ??= new CityWalker(worn, Address);
                walker.Show(FootAt, (float)foot.yaw, seconds, step.moving, step.running);
                if (now - walkedAt >= 64)
                {
                    walkedAt = now;
                    var forward = new Vector3(-(float)Math.Sin(foot.yaw), 0, (float)Math.Cos(foot.yaw));
                    link.Send(new MotionFrame
                    {
                        tick = unchecked((uint)(long)(now + clock)), position = Wire.FromPoint(FootAt), rotation = Wire.FromTurn(Quaternion.LookRotation(forward)),
                        linearVelocity = Wire.FromPoint(forward * (float)step.speed),
                    });
                }
            }
            foreach (var member in members.Values)
            {
                if (member.id == Me || fleet.Of(member.id) is not { } peer) continue;
                if (!walkers.TryGetValue(member.playerId, out var walks))
                {
                    if (member.seat != CitySeat.Foot) continue;
                    walks = walkers[member.playerId] = new CityWalker(member.equipment, Address);
                }
                if (member.seat != CitySeat.Foot) walks.Hide();
                else if (peer.placed) { var forward = peer.turnShown * Vector3.forward; walks.Show(peer.shown, Mathf.Atan2(-forward.x, forward.z), seconds); }
            }
            foreach (var member in members.Values)
            {
                if (member.id == Me) continue;
                if (member.seat != CitySeat.Passenger) { GetUp(member.playerId); continue; }
                var its = vehicles.GetValueOrDefault(member.vehicle);
                var of = its == null ? null : its.driver == Me ? view : fleet.Of(its.driver)?.view;
                if (riding.TryGetValue(member.playerId, out var sits) && sits.of == of && sits.holder && sits.source)
                {
                    sits.source.ShowPassenger(seconds);
                    continue;
                }
                if (of && fleet.Of(member.id)?.view is { } his) SitBehind(member.playerId, his, of);
            }
            if (seat == CitySeat.Passenger && !riding.ContainsKey(playerId) && Carrier?.view is { } carries) SitBehind(playerId, view, carries);
            ShowParked();
        }

        Vector3 FootAt => new(-(float)foot.x, (float)foot.y, (float)foot.z);

        (float ahead, float turn, bool run) Steps()
        {
            if (Typing || Busy) return default;
            if (Stick != Vector2.zero) return (Mathf.Abs(Stick.y) < 0.2f ? 0 : Stick.y, Mathf.Abs(Stick.x) < 0.15f ? 0 : Stick.x, Stick.y > 0.85f);
            if (Keyboard.current is not { } keys) return default;
            bool Held(Key one, Key other) => keys[one].isPressed || keys[other].isPressed;
            return ((Held(Key.W, Key.UpArrow) ? 1 : 0) - (Held(Key.S, Key.DownArrow) ? 1 : 0), (Held(Key.D, Key.RightArrow) ? 1 : 0) - (Held(Key.A, Key.LeftArrow) ? 1 : 0), Held(Key.LeftShift, Key.RightShift));
        }

        void ShowParked()
        {
            foreach (var its in vehicles.Values)
            {
                bool stands = its.driver == 0 && its.id != kartOf;
                if (!parked.TryGetValue(its.id, out var one)) { if (stands) Park(parked[its.id] = new Parked { vehicle = its, worn = its.equipment }); continue; }
                if (!stands || !JToken.DeepEquals(Equipment.Json(one.worn), Equipment.Json(its.equipment))) { Unpark(its.id); continue; }
                if (one.view && !one.vehicle.pose.Equals(its.pose)) { one.vehicle = its; Place(one); }
                one.vehicle = its;
            }
            foreach (int id in parked.Keys.Where(id => !vehicles.ContainsKey(id)).ToArray()) Unpark(id);
        }

        async void Park(Parked one)
        {
            try
            {
                var kart = await CityKart.Fetch(one.worn, Address);
                if (closed || parked.GetValueOrDefault(one.vehicle.id) != one) return;
                one.view = kart.Build(Instance, one.vehicle.id % 8);
                one.view.ShowRider(false);
                if (one.view.Driver) one.view.Driver.gameObject.SetActive(false);
                one.view.Around.Road = physics.Road;
                Place(one);
            }
            catch (Exception error) { Debug.LogWarning($"the kart of {one.vehicle.ownerName}: {error.Message}"); }
        }

        void Place(Parked one)
        {
            var pose = one.vehicle.pose;
            pose.y = GroundAt(pose.x, pose.z, pose.y) ?? pose.y;
            var turn = CityData.Turn(pose.heading);
            one.view.Show(new KartState
            {
                position = CityData.World(pose), right = turn * Vector3.right, up = Vector3.up, forward = turn * Vector3.forward, visualScale = Vector3.one * CityData.Scale,
                wheelCompression = Vector4.one * 0.5f, eventScaleSecondary = Vector3.one,
            }, 0, 0);
        }

        void Unpark(int id)
        {
            if (!parked.Remove(id, out var one) || !one.view) return;
            one.view.Effects?.Reset();
            Destroy(one.view.gameObject);
        }

        IEnumerable<KartView> OtherKarts()
        {
            foreach (var one in parked.Values) if (one.view) yield return one.view;
            foreach (var one in cars.Views) yield return one;
        }

        // ---- names, the camera

        Vector3? WalkerOf(string of) => walkers.TryGetValue(of, out var walks) && walks.Seen ? walks.At : null;
        Vector3? OwnFeet() => seat == CitySeat.Foot ? FootAt : Seated ? view.transform.position : null;

        void OtherHeads(Action<string, string, Vector3> add)
        {
            foreach (var its in vehicles.Values)
                if (its.driver == 0) add($"vehicle:{its.id}", (its.owner == Me ? "我的车" : $"{its.ownerName}的车") + (its.locked ? " · 已上锁" : ""), CityData.World(its.pose) + Vector3.down * 0.35f);
            StreetHeads(add);
        }

        /// <summary>Behind who walks or rides along; false while the own kart is driven.</summary>
        bool Watch()
        {
            Vector3 feet;
            float want;
            if (seat == CitySeat.Foot) (feet, want) = (FootAt, (float)foot.yaw);
            else if (seat == CitySeat.Passenger && Carrier is { } peer) { var forward = peer.turnShown * Vector3.forward; (feet, want) = (peer.shown, Mathf.Atan2(-forward.x, forward.z)); }
            else return false;
            bool rides = seat == CitySeat.Passenger;
            // The web's camera turns by a part of the way in each of its pictures, 60 a second.
            float part = 1 - Mathf.Pow(1 - (walking || rides ? 0.12f : 0.04f), Time.unscaledDeltaTime * 60);
            yaw += Mathf.Atan2(Mathf.Sin(want - yaw), Mathf.Cos(want - yaw)) * part;
            Vector3 target = feet + Vector3.up * LookAt, back = new(Mathf.Sin(yaw), 0, -Mathf.Cos(yaw));
            var way = back * (rides ? RideFrom : LookFrom) + Vector3.up * ((rides ? RideHigh : LookHigh) - LookAt);
            if (physics.Wall(target, way, out var point)) way = (point - target) * 0.85f;
            var camera = game.Camera;
            camera.transform.position = target + way;
            camera.transform.LookAt(target);
            camera.fieldOfView = Wide;
            return true;
        }

        void CloseSeats()
        {
            foreach (string id in riding.Keys.ToArray()) GetUp(id);
            foreach (int id in parked.Keys.ToArray()) Unpark(id);
            foreach (var one in walkers.Values) one.Dispose();
            walkers.Clear();
            walker?.Dispose();
        }

        static string SeatTrouble(string code) => code switch
        {
            "NOT_IN_KART" => "你现在不在车上。",
            "ALREADY_IN_KART" => "你已经在车上了。",
            "VEHICLE_NOT_FOUND" => "这辆车已经不在了。",
            "TOO_FAR" => "离车太远了，再走近一点。",
            "VEHICLE_LOCKED" => "这辆车上锁了。",
            "VEHICLE_FULL" => "这辆车坐满了。",
            "RATE_LIMITED" => "操作太频繁，请稍后再试。",
            "FUEL_EMPTY" => "油箱空了，车已熄火。",
            _ => $"操作失败：{code}",
        };
    }
}
