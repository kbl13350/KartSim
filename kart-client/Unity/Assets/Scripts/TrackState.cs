using System.Runtime.InteropServices;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the plugin
    /// <summary>
    /// KcTrackState of native/kart_client.h: what the track has done to the own kart, as of the last tick. One-shots are counted;
    /// events and traps have the numbers of the track's file, -1 for none.
    /// </summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct TrackState
    {
        /// <summary>1 the kart blinks, 2 and 3 the warp's own camera watches, 4 the kart stands at its new place, 6 a fairy's warp.</summary>
        public int warpPhase;
        public int warpAgeMs, warpFairy;
        /// <summary>What a fairy's warp makes of the angle of view.</summary>
        public float warpFov;
        public int teleports;
        /// <summary>Events that put something on the kart.</summary>
        public int events, lastEvent, lastEventAgeMs;
        public int traps, lastTrap, trapLeftMs, knockbackLeftMs;
        /// <summary>1 until the kart is put back onto the road.</summary>
        public int resetPhase;
        public int resetAgeMs, resetVisible;

        public static readonly TrackState Quiet = new() { lastEvent = -1, lastTrap = -1, resetVisible = 1 };
        public bool Warping => warpPhase is >= 1 and <= 4;
    }
#pragma warning restore 0649
}
