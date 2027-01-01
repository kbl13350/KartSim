using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>The kart and its rider: body transform, wheels, transform animations, and what KartAround and KartEffects show around it.</summary>
    public sealed class KartView : MonoBehaviour
    {
        internal const int KartRoot = 3;
        KartMotion motion;
        KartAround around;
        GamePack pack, riderPack;
        Transform model;
        Transform[] nodes;
        RiderView rider;
        RiderWear wear;
        LinkedShow linked;
        readonly Transform[] wheels = new Transform[4];
        readonly Vector3[] wheelScales = new Vector3[4];
        Transform handle, riderRoot;
        Vector3 handleScale;
        float wheelAngle, extraAngle;
        bool opened;
        KartEffects effects;
        KartCoat coat;

        /// <summary>`rider` may be missing: some karts are driven without one to be seen.</summary>
        public static KartView Create(GamePack pack, GamePack rider, bool room = false)
        {
            var view = new GameObject($"Kart {pack.Document.title}").AddComponent<KartView>();
            view.Build(pack, rider, room);
            return view;
        }

        void Build(GamePack source, GamePack driver, bool room)
        {
            pack = source;
            riderPack = driver;
            var document = pack.Document;
            model = new GameObject("Model").transform;
            model.SetParent(transform, false);
            nodes = new Transform[document.nodes.Length];
            for (int i = 0; i < nodes.Length; i++)
            {
                var node = document.nodes[i];
                nodes[i] = new GameObject(node.name.Length > 0 ? node.name : "node").transform;
                nodes[i].SetParent(node.parent < 0 ? model : nodes[node.parent], false);
                Place(nodes[i], node.matrix);
                nodes[i].gameObject.SetActive(node.visible);
            }
            foreach (var item in document.objects)
            {
                var part = nodes[item.node].gameObject;
                part.AddComponent<MeshFilter>().sharedMesh = pack.Mesh(item.mesh);
                part.AddComponent<MeshRenderer>().sharedMaterials = pack.Materials(item);
                if (item.outline && pack.Outline(item.mesh) is { } line) Outline(part.transform, line, pack.OutlineMaterial);
            }
            if (riderPack != null && document.mount >= 0)
            {
                var root = riderRoot = new GameObject("Rider").transform;
                root.SetParent(nodes[document.mount], false);
                root.localScale = Vector3.one * (document.riderSize > 0 ? document.riderSize : 1);
                rider = new RiderView(riderPack, root, document.reverse, document.alwaysLinked, room);
                if (document.linked > 0 && !document.alwaysLinked) linked = new LinkedShow();
            }
            for (int i = 0; i < Mathf.Min(4, document.wheels.Length); i++)
            {
                if (document.wheels[i].node < 0) continue;
                wheels[i] = nodes[document.wheels[i].node];
                var scale = document.wheels[i].scale;
                wheelScales[i] = new Vector3(scale[0], scale[1], scale[2]);
            }
            if (document.handle.node >= 0) handle = nodes[document.handle.node];
            handleScale = new Vector3(document.handle.scale[0], document.handle.scale[1], document.handle.scale[2]);
            motion = new KartMotion(pack, nodes);
            around = new KartAround(pack, nodes, transform);
            effects = KartDriving.For(document.id, nodes, transform);
            ResetPose();
        }

        static void Place(Transform node, float[] matrix) => GamePack.Place(node, GamePack.Mirrored(matrix));

        static RiderFrame Frame(in KartState state, float steer, int begin) => new()
        {
            steer = steer, forwardSpeed = state.forwardSpeed, tireTransient = state.tireTransient, boosterState = state.physicsState, scaleMode = state.visualScaleMode,
            exceeding = state.exceedActive != 0, motorcycle = state.motorcycleType != 0,
            landings = state.landingSequence, hits = state.collisionSequence, hitStrength = state.collisionStrength, begin = begin,
        };

        void ShowLinked()
        {
            if (linked == null) return;
            riderRoot.gameObject.SetActive(linked.Character);
            around.Shadow = !linked.Character;
            foreach (int node in pack.Document.body) nodes[node].gameObject.SetActive(!linked.Character && pack.Document.nodes[node].visible);
        }

        /// <summary>In the garage, and when the countdown shows 2: a kart that waits as a character is a vehicle now.</summary>
        public void Depart() { if (linked?.Depart() == true) ShowLinked(); }

        /// <summary>The race is over: the rider cheers or cries.</summary>
        public void Celebrate(bool won) => rider?.Celebrate(won);

        /// <summary>
        /// From now on it is on the award stand: no road under it, and the rider moves when told to (RiderMotion.Act).
        /// What the countdown ended stays so: a character is a vehicle now, and the aura is gone.
        /// </summary>
        public void Stand()
        {
            Halt();
            (around.Road, around.Running, around.Forward, around.Reverse) = (null, false, false, false);
            rider?.Stand();
        }

        public void Act(int movement) => rider?.Act(movement);

        void Coat(KartCoat next)
        {
            if (coat == null && next == null) return;
            pack.Coat = next;
            foreach (var item in pack.Document.objects) nodes[item.node].GetComponent<MeshRenderer>().sharedMaterials = pack.Materials(item);
            motion.Renew();
            coat?.Dispose();
            coat = next;
        }

        /// <summary>Puts on what the driver wears besides character and dye, and what the kart does.</summary>
        public void Dress(WornItems items)
        {
            Coat(KartCoat.For(pack.Document.id, items.worn));
            wear?.Dispose();
            effects?.Dress(items.worn);
            var mount = pack.Document.mount < 0 ? null : nodes[pack.Document.mount];
            wear = new RiderWear(items, rider, nodes[KartRoot], mount, System.Array.Find(nodes, node => node.name == "balloon"),
                transforming: pack.Document.linked > 0 && !pack.Document.alwaysLinked);
        }

#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal RiderView DevRider => rider;
#endif

        /// <summary>In a race, not in a room or a shop: see RiderWear.</summary>
        public bool Racing { set { if (wear != null) wear.Racing = value; } }

        /// <summary>The countdown: at 2 waiting characters become karts and pets fly off, at 1 the auras go.</summary>
        public void Count(float untilGo)
        {
            if (untilGo <= 2) Depart();
            wear?.Count(untilGo);
            effects?.Count(untilGo);
        }

        /// <summary>What shows the state of the pedals and where the road is: see KartAround.</summary>
        public KartAround Around => around;

        /// <summary>What the kart shows because of how it is driven, or null: see KartDriving.Load.</summary>
        public KartEffects Effects => effects;

        /// <summary>The kart stands empty beside its driver on the start screen. A driver of its own stays, without the pet.</summary>
        public void ShowRider(bool on)
        {
            if (wear != null) wear.PetShown = on;
            if (riderRoot && pack.Document.linked == 0) riderRoot.gameObject.SetActive(on);
        }

        /// <summary>The driver, and the seat: somebody may sit behind another one.</summary>
        internal Transform Driver => riderRoot;
        internal Transform Mount => pack.Document.mount < 0 ? null : nodes[pack.Document.mount];
        internal void SeatPet(Transform seat) => wear?.SitBehind(seat);

        /// <summary>The remote passenger's own kart is hidden and does not receive Show.</summary>
        internal void ShowPassenger(float seconds)
        {
            rider?.Show(default, seconds);
            wear?.Show(default, seconds);
        }

        /// <summary>The race with others is over: its pet is not seen any more.</summary>
        internal void EndPet() => wear?.EndPet();

        /// <summary>In this picture its pet came back, which is heard.</summary>
        internal bool PetCame => wear is { PetCame: true };

        /// <summary>Puts what is seen through on it in order while it is in a SortingGroup.</summary>
        internal void Arrange(Transform view) => wear?.Group(view);

        /// <summary>On a page it is in none, and each camera finds the order by itself. `room`: see RiderWearOrder.Leave.</summary>
        internal void Leave(bool room)
        {
            if (TryGetComponent<UnityEngine.Rendering.SortingGroup>(out var group)) group.enabled = false;
            wear?.Leave(room);
        }

        /// <summary>The lowest point of what is seen of it. An aura counts in the web client, which so has some karts float.</summary>
        internal float Lowest() => DriverOnFoot.Lowest(transform, wear == null ? null : wear.Floats);

        /// <summary>For a ghost, once it is dressed.</summary>
        internal void SeeThrough()
        {
            rider?.KeepFace();
            wear.SeeThrough(pack.Document.objects.Where(part => !part.outline).Select(part => nodes[part.node]).ToHashSet());
        }

        public void ShowBalloon(bool on) { if (wear != null) wear.BalloonShown = on; }

        public void ResetPose()
        {
            Halt();
            rider?.Reset();
            wear?.Reset();
            linked?.Reset();
            ShowLinked();
        }

        /// <summary>From now on it opens and closes by itself, as in the web client's shop and garage; ResetPose ends that.</summary>
        public void Parade() { ResetPose(); motion.Parade = true; }
        public bool Parading => motion.Parade;
        /// <summary>On a card of 我的物品 or of the garage: it stays closed, and a character of its own moves as in the large picture.</summary>
        internal bool OnCard;
        /// <summary>See GamePack.Upon.</summary>
        internal bool Upon { set { pack.Upon = value; if (riderPack != null) riderPack.Upon = value; if (wear != null) wear.Upon = value; } }
        /// <summary>In the garage it only stands there until it is told to open once with its flames; called off, it closes without them.</summary>
        internal void Settle() { ResetPose(); motion.Settle(); }
        internal void Perform(bool on) { if (on) ResetPose(); motion.Perform(on); }
        internal bool Burning => motion.Flames is { state: > 0 };
        internal int DevShape => motion.State;

        void Halt()
        {
            wheelAngle = extraAngle = 0;
            opened = false;
            motion.Reset();
            around.Reset();
            effects?.Reset();
        }

        public void Show(in KartState state, float steerInput, float deltaTime)
        {
            var document = pack.Document;
            transform.SetPositionAndRotation(state.position, state.Rotation);
            model.localScale = state.visualScale;

            bool charging = document.autoCharge && state.speedKmh > document.autoChargeSpeed || state.physicsState > 2 && state.physicsState < 12;
            // The extra wheels look at the state before this frame's.
            opened |= motion.State is 1 or 3;
            motion.Update(deltaTime, charging, state.dualBoosterMode, state.physicsState);

            // The kart's own parts count z upwards.
            float steer = document.ignoreWheelSteer ? 0 : -3 * state.steering * Mathf.Rad2Deg;
            wheelAngle = Mathf.Repeat(wheelAngle + state.velocity.magnitude * deltaTime * Mathf.Rad2Deg, 360);
            var turn = Quaternion.AngleAxis(steer, Vector3.forward);
            var spin = Quaternion.AngleAxis(wheelAngle, Vector3.right);
            if (handle)
            {
                handle.localRotation = turn;
                handle.localScale = handleScale;
            }
            for (int i = 0; i < 4; i++)
            {
                if (!wheels[i]) continue;
                float height = document.wheelFixed ? 0 : Mathf.Clamp(state.wheelCompression[i] - 0.5f, -0.1f, 0.1f);
                wheels[i].SetLocalPositionAndRotation(new Vector3(0, 0, height), i < 2 ? turn * spin : spin);
                wheels[i].localScale = wheelScales[i];
            }

            foreach (var part in document.extraSteers) nodes[part.node].localRotation = turn;
            extraAngle += deltaTime * document.extraWheelSpeed * (document.extraWheelType switch { 0 => 1, 1 => state.velocity.magnitude, _ => opened ? 1 : 0 });
            foreach (var part in document.extraWheels) nodes[part.node].localRotation = Quaternion.AngleAxis(extraAngle * Mathf.Rad2Deg % 360, Vector3.right);

            int begin = linked?.Update((motion.Parade || motion.Flames != null) && motion.State is 1 or 2 ? 3 : state.physicsState, state.dualBoosterMode == 0, deltaTime) ?? 0;
            var frame = Frame(state, steerInput, begin);
            frame.parade = motion.Parade || OnCard;
            rider?.Show(frame, deltaTime);
            ShowLinked();
            wear?.Show(frame, deltaTime);
            around.Show(state, deltaTime);
            coat?.Show();
            if (effects == null) return;
            effects.Road = around.Road;
            effects.Looked = motion.Flames != null;
            if (motion.Flames is { } flames)
            {
                var burning = state;
                (burning.physicsState, burning.dualBoosterMode) = flames;
                effects.Show(burning, deltaTime);
            }
            else if (effects.Show(state, deltaTime)) motion.EnterDualUse();
        }

        static void Outline(Transform parent, Mesh mesh, Material material)
        {
            var item = new GameObject("Outline", typeof(MeshFilter), typeof(MeshRenderer));
            item.transform.SetParent(parent, false);
            item.GetComponent<MeshFilter>().sharedMesh = mesh;
            var renderer = item.GetComponent<MeshRenderer>();
            renderer.sharedMaterial = material;
            // Unity sorts what is seen through by the middle of its bounds, the web client by its origin.
            Vector3 low = mesh.bounds.min, high = mesh.bounds.max, reach = Vector3.Max(high, -low);
            renderer.localBounds = new Bounds(Vector3.zero, 2 * Vector3.Max(reach, Vector3.zero));
        }

        void OnDestroy()
        {
            wear?.Dispose();
            coat?.Dispose();
            pack?.Dispose();
            riderPack?.Dispose();
            effects?.Dispose();
        }
    }
}
