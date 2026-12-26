// What the game's files that MotionCodecCheck.cs is compiled with ask of the rest of the game, for their types only.
using UnityEngine;

namespace KartClient
{
    static class TrackView { public const double SceneAtGo = 7000; }
    static class RoomGames
    {
        public static bool Items(string gameplay) => gameplay == "item";
        public static int? Dye(RoomSnapshot room, RoomMember member) => null;
    }
    static class ItemTuning { public static Vector3 RoadAxis(Vector3 forward, Vector3 up) => forward; }
    public sealed class RaceRules { }
}
