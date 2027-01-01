using UnityEngine;

namespace KartClient
{
    /// <summary>A rider: the character in its seat, and the movements it answers the drive with.</summary>
    public sealed class RiderView
    {
        readonly BoneFigure figure;
        readonly RiderMotion motion;

        /// <summary>`reverse`: the kart is one that is driven backwards. `always`: see RiderMotion.</summary>
        public RiderView(GamePack pack, Transform root, bool reverse, bool always, bool room = false, bool onFoot = false)
        {
            var rider = pack.Document.rider;
            Id = pack.Document.id;
            figure = new BoneFigure(pack, rider, root);
            motion = new RiderMotion(pack, rider, reverse, always, room, onFoot);
            Reset();
        }

        internal void Learn(int number, GamePack pack, PackRiderClip clip, uint blend) => motion.Learn(number, pack, clip, blend);

        internal void KeepFace() => figure.FaceKept = true;

        /// <summary>For the faces that its own pack does not have.</summary>
        internal System.Func<int, Texture2D> Lent { set => figure.Lent = value; }

        /// <summary>The name of its pack.</summary>
        public string Id { get; }

        /// <summary>What does not move with a bone hangs here: auras and flying pets.</summary>
        internal Transform Body => figure.Nodes[0];
        internal BoneFigure Figure => figure;
        internal Transform Bone(int at) => figure.Bones[at];
        /// <summary>A place for something worn, counted as the original does (getDecorationSocket): 3 the head, 4 the left hand.</summary>
        internal Transform Socket(int group, int place) => figure.Child(figure.IndexOf(figure.Child(0, group)), place);

        public void Reset()
        {
            motion.Reset();
            figure.Pose(motion.Places, motion.Turns, motion.Face);
        }

        public void Celebrate(bool won) => motion.Celebrate(won);
        public void Stand() => motion.Stand();
        public void Act(int movement) => motion.Act(movement);

        public void Show(in RiderFrame frame, float deltaTime)
        {
            motion.Update(frame, deltaTime);
            figure.Pose(motion.Places, motion.Turns, motion.Face);
        }
    }
}
