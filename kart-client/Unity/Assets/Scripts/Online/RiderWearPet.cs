using System;
using System.Collections.Generic;
using UnityEngine;

namespace KartClient
{
    /// <summary>One animated model of a regular or flying pet.</summary>
    sealed class PetBody
    {
        readonly BoneFigure figure;
        readonly PetMotion motion;
        public readonly Dictionary<int, RiderMotion.Clip> clips = new();
        public readonly Transform head;
        readonly Transform root;
        readonly RiderView headless;
        const int Head = 5;

        /// <summary>The movements it waits with: how many times each, whether the one before comes back, and whether it lasts as long as what was left.</summary>
        static readonly (int motion, int min, int max, bool restore, bool carry)[] idles =
            { (0, 2, 5, false, false), (1, 2, 5, true, false), (21, 2, 5, true, false), (20, 10, 60, true, true), (8, 1, 4, false, false), (6, 2, 5, true, false), (5, 2, 5, true, false), (7, 2, 5, true, false) };

        internal static System.Random random = new();
        int next;
        uint idleLeft, idleBefore;

        public PetBody(GamePack pack, PackPet source, Transform parent, RiderView rider)
        {
            figure = new BoneFigure(pack, source.figure, parent);
            motion = new PetMotion(figure.Bones.Length);
            foreach (var clip in source.figure.clips) clips[int.Parse(clip.name)] = RiderMotion.Load(pack, clip, figure.Bones.Length);
            // One without a bone for its head has it where its driver's is: the original counts both in the same list.
            if (rider != null && source.figure.bones.Length > Head && source.figure.bones[Head].still) headless = rider;
            (root, head) = (figure.Nodes[0], source.head < 0 ? null : figure.Nodes[source.head]);
        }
        public void Reset(int clip)
        {
            (next, idleLeft, idleBefore) = (0, 0, 0);
            motion.Reset(clips[clip]);
        }

        public void Wait(uint now)
        {
            Idle(idleBefore == 0 ? 0 : now - idleBefore);
            idleBefore = now;
        }

        public void Idle(uint passed)
        {
            if (passed < idleLeft) { idleLeft -= passed; return; }
            var (number, min, max, restore, carry) = idles[next];
            next = random.Next(80) switch { 0 => 0, var at => (at + 9) / 10 - 1 };
            if (!clips.TryGetValue(number, out var clip)) return;
            motion.Begin(clip, 300, restore, 300, carry ? idleLeft : 0);
            idleLeft = (uint)random.Next(min, max) * clip.span;
        }

        public Transform Root => root;
        internal BoneFigure Figure => figure;
        public bool Visible { set { if (root.gameObject.activeSelf != value) root.gameObject.SetActive(value); } }
        public Vector3 At { set => root.localPosition = new Vector3(-value.x, value.y, value.z); }
        public void Show(uint now)
        {
            motion.Update(now);
            figure.Pose(motion.Places, motion.Turns, motion.Face);
            if (headless == null) return;
            var (body, bone) = (headless.Body, headless.Bone(Head));
            figure.Bones[Head].SetLocalPositionAndRotation(body.InverseTransformPoint(bone.position), Quaternion.Inverse(body.rotation) * bone.rotation);
            figure.Bend();
        }
    }

    /// <summary>Slot 21. Waits on the floor beside the driver, then rides on the kart in its seat animation.
    /// Its mounting point is independent of the driver's seat, which can rotate or be absent on transforming karts.</summary>
    sealed class GroundPet
    {
        static readonly Vector3 driver = new(-0.8f, 0.4f, 0.72f);
        static readonly Vector3 passenger = new(-0.72f, 0.4f, 0.4f);
        readonly PetBody waiting, riding;
        PetBody current;
        internal BoneFigure Figure => current.Figure;
        bool shown, visiting;

        public GroundPet(GamePack pack, Transform owner, RiderWearOrder order, bool card, bool onFoot, float lift, bool transforming)
        {
            var wear = pack.Document.wear;
            waiting = new PetBody(pack, wear.waiting, owner, null);
            waiting.At = card ? Vector3.zero : onFoot ? new Vector3(-1.05f, -0.4f, -lift)
                : transforming ? new Vector3(-1.5f, -0.86f, 0) : new Vector3(-1.05f, -0.65f, 0);
            order.Add(waiting.Root, waiting.Root);
            if (!card && !onFoot && wear.flying?.figure?.nodes?.Length > 0)
            {
                riding = new PetBody(pack, wear.flying, owner, null);
                riding.At = driver;
                order.Add(riding.Root, riding.Root);
            }
        }

        public void Reset(bool racing)
        {
            shown = true;
            current = racing && riding != null ? riding : waiting;
            waiting.Visible = current == waiting;
            if (riding != null) riding.Visible = current == riding;
            current.Reset(current == waiting ? 8 : 40);
        }

        public void Hide(bool hidden)
        {
            shown = !hidden;
            current.Visible = shown || visiting;
        }

        /// <summary>In the city the passenger and the pet move to another kart together.</summary>
        public void SitBehind(Transform seat)
        {
            if (riding == null || current != riding) return;
            visiting = seat;
            riding.Root.SetParent(seat ? seat : waiting.Root.parent, false);
            riding.At = seat ? passenger : driver;
            riding.Visible = shown || visiting;
        }

        public void Show(double now)
        {
            if (!shown && !visiting) return;
            if (current == waiting) current.Wait((uint)now);
            current.Show((uint)now);
        }

        public bool Has(Transform child) => child.IsChildOf(waiting.Root) || riding != null && child.IsChildOf(riding.Root);

        public void Dispose()
        {
            if (waiting.Root) UnityEngine.Object.Destroy(waiting.Root.gameObject);
            if (riding != null && riding.Root) UnityEngine.Object.Destroy(riding.Root.gameObject);
        }
    }

    /// <summary>
    /// A flying pet (S4 in the web client's world.js, flying-pet-*.ts): it waits beside the driver, goes in a puff when the
    /// countdown shows 2, comes back in another behind the kart and follows it on a spring. Places are counted in the web's frame.
    /// </summary>
    sealed class WornPet
    {
        static readonly Vector3 BesideKart = new(0.75f, -0.75f, 0.5f), InRoom = new(1.05f, -0.75f, 2), OnPhone = new(1.78f, -0.75f, 0.85f), AtStart = new(0.59f, -0.75f, 0.5f), Following = new(0.75f, 0.75f, 0.5f);
        const int Waiting = 0, Still = 8, Flying = 40;
        const uint GoneMs = 400, AgainMs = 700, ComeMs = 500, SeenMs = 166, ClearMs = 766;

        /// <summary>Puffs of going and coming, and the glow over a grown one's head.</summary>
        public readonly WornModel[] Effects;
        readonly PetBody first, second;
        readonly Transform owner, aligned;
        readonly Vector3 seatScale;
        readonly bool room, still, glows;
        bool racing, gone, launched, following, secondSeen, firedSeen, aliveSeen, glowing;
        int scaleMode;
        uint left, before, aliveDue, showDue, clearDue, counter;
        Vector3 local, secondLocal, place, speed;

        /// <summary>`mount`: the seat of the kart; without one it is in the lobby's room, or on the phone's first page, which has its kart and counters where the web's has nothing. `alone`: where it stands without a driver, and does not play.</summary>
        public WornPet(GamePack pack, GamePack fx, RiderView rider, Transform mount, RiderWearOrder order, Transform alone = null)
        {
            var wear = pack.Document.wear;
            room = !mount;
            still = alone;
            aligned = owner = alone ? alone : rider.Body;
            seatScale = Vector3.one;
            if (mount)
            {
                seatScale = mount.localScale;
                // Some karts turn their driver round or aside; in a race the pet stays with the kart (flying-pet-mount.ts).
                if (1 - Mathf.Abs(mount.localRotation.w) >= 1e-6f)
                {
                    var inSeat = mount.worldToLocalMatrix * owner.localToWorldMatrix;
                    aligned = new GameObject("Pet place") { layer = owner.gameObject.layer }.transform;
                    aligned.SetParent(owner, false);
                    GamePack.Place(aligned, (Matrix4x4.TRS(mount.localPosition, mount.localRotation, mount.localScale) * inSeat).inverse * (Matrix4x4.TRS(mount.localPosition, Quaternion.identity, mount.localScale) * inSeat));
                }
            }
            first = new PetBody(pack, wear.waiting, owner, rider);
            if (wear.flying?.figure?.nodes?.Length > 0) second = new PetBody(pack, wear.flying, aligned, rider);
            foreach (var body in new[] { first, second }) if (body != null) order.Add(body.Root, body.Root);
            if (fx != null) Effects = Array.ConvertAll(fx.Document.wear.models, model => new WornModel(fx, model, model.key == "effect" ? owner : aligned, order));
            glows = wear.glows;
        }

        /// <summary>It came back in the last picture and is seen to.</summary>
        public bool Came { get; private set; }

        /// <summary>In a race. The choice can change during it.</summary>
        bool Seen => second != null && RiderWear.PetInRace;
        WornModel Fired => Effects?[0];
        WornModel Alive => Effects?[1];
        WornModel Glow => Effects?[2];

        static void At(WornModel model, Vector3 at) => model.Root.localPosition = new Vector3(-at.x, at.y, at.z);

        public void Reset(bool race)
        {
            racing = race;
            (gone, launched, following, secondSeen, firedSeen, aliveSeen) = (false, false, false, false, false, false);
            (scaleMode, left, before) = (0, 0, 0);
            (aliveDue, showDue, clearDue, counter) = (0, 0, 0, 0);
            (local, secondLocal, place, speed) = (AtStart, Following, Vector3.zero, Vector3.zero);
            first.Root.SetParent(race ? aligned : owner, false);
            first.At = race ? AtStart : still ? Vector3.zero : !room ? BesideKart : WebUi.Wanted ? InRoom : OnPhone;
            first.Reset(race && first.clips.ContainsKey(Waiting) ? Waiting : Still);
            first.Visible = !race;
            if (second != null)
            {
                second.Reset(Flying);
                second.At = secondLocal;
                second.Visible = false;
            }
            if (Effects == null) return;
            Fired.Visible = Alive.Visible = false;
            var bearer = race ? second : first;
            Glow.Visible = glows && bearer?.head;
            if (!Glow.Visible) return;
            Glow.Root.SetParent(bearer.head, false);
            glowing = false;
        }

        /// <summary>Outside races.</summary>
        public void Hide(bool on) { if (!racing) first.Visible = !on; }

        /// <summary>With the results of a race against others it is over for the pet, wherever its kart is shown then (race-presenter-results.ts).</summary>
        public void End()
        {
            gone = true;
            first.Visible = false;
            if (second != null) second.Visible = false;
            if (Effects != null) Fired.Visible = Alive.Visible = false;
        }

        public void Launch()
        {
            if (launched || !racing) return;
            launched = true;
            left = GoneMs;
            secondLocal = local;
            Go();
        }

        void Go()
        {
            if (!launched) return;
            counter++;
            (secondSeen, aliveSeen, firedSeen) = (false, false, true);
            if (Effects == null) return;
            At(Fired, local);
            Fired.Visible = Seen;
            Fired.Reset(before);
        }

        void Come()
        {
            if (!launched) return;
            if (counter > 0) counter--;
            aliveDue = counter * AgainMs + before;
        }

        public void Show(double time, int scale)
        {
            uint now = (uint)time;
            Came = false;
            if (gone) return;
            if (racing) Fly(now, scale);
            else if (room && !still) first.Wait(now);
            if (first.Root.gameObject.activeSelf) first.Show(now);
            if (Effects == null || !Glow.Root.gameObject.activeInHierarchy) return;
            if (glowing) Glow.Show(time);
            else { glowing = true; Glow.Reset(time); }  // begins when it is first seen
        }

        void Fly(uint now, int scale)
        {
            // What flattens a kart chases its pet away until the kart is itself again.
            if (scale != scaleMode) { if (scaleMode == 0) Go(); else if (scale == 0) Come(); }
            scaleMode = scale;
            if (before == 0) before = now;
            uint passed = now - before;
            // The original turns the web's scene back into its own, where z points up.
            var pose = GamePack.Mirrored(first.Root.localToWorldMatrix);
            static Vector3 Own(Vector4 v) => new(v.x, -v.z, v.y);
            var target = Own(pose.GetColumn(3)) + new Vector3(0, 1.5f, 0);
            if (left > 0)
            {
                if (passed < left) left -= passed;
                else
                {
                    left = 0;
                    local.y += 1.5f;
                    first.At = local;
                    place = target;
                    Come();
                    following = true;
                }
            }
            else first.Idle(passed);
            if (following && before < now && Spring(target, passed))
            {
                var offset = place - target;
                for (int axis = 0; axis < 3; axis++) secondLocal[axis] = Vector3.Dot(Own(pose.GetColumn(axis)) / seatScale[axis], offset) + local[axis];
            }
            if (aliveDue != 0 && now - aliveDue > ComeMs)
            {
                (aliveDue, showDue, clearDue) = (0, now, now);
                (firedSeen, aliveSeen, Came) = (false, true, Seen);
                if (Effects != null) { At(Alive, local); Alive.Visible = true; Alive.Reset(now); }
            }
            if (showDue != 0 && now - showDue > SeenMs) (secondSeen, showDue) = (true, 0);
            if (clearDue != 0 && now - clearDue > ClearMs) (clearDue, counter, aliveSeen, firedSeen) = (0, 0, false, false);
            before = now;

            bool seen = Seen;
            first.Visible = seen && !launched;
            if (second != null)
            {
                second.Visible = seen && secondSeen;
                second.At = secondLocal;
                if (seen && secondSeen) second.Show(now);
            }
            if (Effects == null) return;
            Fired.Visible = seen && firedSeen;
            Alive.Visible = seen && aliveSeen;
            Fired.Show(now);
            Alive.Show(now);
        }

        bool Spring(Vector3 target, uint passed)
        {
            float step = Mathf.Min(0.05f, passed * 0.001f);
            var delta = place - target;
            float radius = delta.magnitude;
            if (radius == 0) return false;
            float pull = 350 * radius + Vector3.Dot(speed, delta) * 2 / radius;
            speed += (delta * (-pull / radius) - speed * 11) * step;
            place += speed * step;
            return true;
        }

        public void Dispose()
        {
            foreach (var body in new[] { first, second }) if (body != null && body.Root) UnityEngine.Object.Destroy(body.Root.gameObject);
            if (aligned != owner && aligned) UnityEngine.Object.Destroy(aligned.gameObject);
        }
    }

    /// <summary>Blends a flying pet's movements (class cc of the web client's world.js).</summary>
    sealed class PetMotion
    {
        public readonly Vector3[] Places;
        public readonly Quaternion[] Turns;
        public int Face { get; private set; }

        readonly Vector3[] fromPlaces, toPlaces;
        readonly Quaternion[] fromTurns, toTurns;
        RiderMotion.Clip target, returnTo;
        uint blend, elapsed, previous, returnBlend, returnAfter, returnFrom;

        public PetMotion(int bones)
        {
            (Places, fromPlaces, toPlaces) = (new Vector3[bones], new Vector3[bones], new Vector3[bones]);
            (Turns, fromTurns, toTurns) = (new Quaternion[bones], new Quaternion[bones], new Quaternion[bones]);
        }

        public void Reset(RiderMotion.Clip clip)
        {
            (target, elapsed, previous) = (null, 0, 0);
            clip.anchor = 0;
            Begin(clip, 0, false, 0, 0);
        }

        /// <summary>`restore`: afterwards the one before goes on. `lasting`: how long this one is shown, 0: once.</summary>
        public void Begin(RiderMotion.Clip clip, uint blendIn, bool restore, uint blendOut, uint lasting)
        {
            if (restore && target != null)
            {
                if (returnTo == null) (returnTo, returnBlend) = (target, blendOut);
                (returnAfter, returnFrom) = ((lasting != 0 ? lasting : clip.span) + blendIn, 0);
            }
            else returnTo = null;
            Array.Copy(Places, fromPlaces, Places.Length);
            Array.Copy(Turns, fromTurns, Turns.Length);
            blend = elapsed != 0 ? blendIn : 0;
            (elapsed, target) = (0, clip);
            if (blend == 0) return;
            clip.anchor = 0;
            RiderMotion.Sample(clip, 0, toPlaces, toTurns);
            Face = clip.faces.values[0];
        }

        public void Update(uint now)
        {
            if (returnTo != null)
            {
                if (returnFrom == 0) returnFrom = now;
                if (now - returnFrom >= returnAfter) { var back = returnTo; Begin(back, returnBlend, false, 0, 0); }
            }
            elapsed = elapsed == 0 ? 1 : elapsed - previous + now;
            previous = now;
            if (blend != 0 && elapsed <= blend)
            {
                float share = (float)elapsed / blend;
                for (int i = 0; i < Places.Length; i++)
                {
                    Places[i] = Vector3.LerpUnclamped(fromPlaces[i], toPlaces[i], share);
                    var to = toTurns[i];
                    Turns[i] = RiderMotion.Turn(fromTurns[i], Quaternion.Dot(fromTurns[i], to) < 0 ? new Quaternion(-to.x, -to.y, -to.z, -to.w) : to, share);
                }
                return;
            }
            if (blend != 0) (elapsed, blend) = (elapsed - blend, 0);
            RiderMotion.Sample(target, elapsed, Places, Turns);
            Face = target.faces.values[RiderMotion.Key(target, target.faces.times, elapsed, out _)];
        }
    }
}
