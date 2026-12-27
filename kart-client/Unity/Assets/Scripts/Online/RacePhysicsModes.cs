using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649  // filled in by the plugin
    /// <summary>KcRaceMode of native/kart_client.h: what the room's game changes in the race itself.</summary>
    public enum RaceMode { Ordinary, Grip, Shadow, Giant, Runner, Blocker, Brawl, Brave, Flag, Deathmatch, City }

    /// <summary>KcGiantState: how large the giant potion has made a kart.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct GiantState
    {
        /// <summary>The big cells (0 to 4) and the small ones (0 to 2).</summary>
        public int main, extra;
        public int frozen, flattened;
        public Vector3 mainScale, cameraScale, visualScale;
    }

    /// <summary>KcGiantVisual: kind 0 pressed flat, 1 burst back to the first size, 2 another size, 3 a cell more.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct GiantVisual { public int kind, cells, raceMs; }
#pragma warning restore 0649

    /// <summary>The calls of the rooms' other games.</summary>
    public sealed partial class RacePhysics
    {
        const int OwnKart = -1;
        static unsafe void kc_race_starts(IntPtr race, double[] frames, int count)
        {
            fixed (double* pFrames = frames)
                Native.Call("kc_race_starts", race, Cell.In(pFrames, checked(frames.Length * sizeof(double))), count);
        }
        static int kc_giant_receive(IntPtr race, int slot, int main, int extra, int status, double nowMs) => unchecked((int)Native.Call("kc_giant_receive", race, slot, main, extra, status, nowMs));
        static void kc_giant_flatten(IntPtr race, int slot, int mode) => Native.Call("kc_giant_flatten", race, slot, mode);
        static void kc_giant_behind(IntPtr race, int behind) => Native.Call("kc_giant_behind", race, behind);
        static void kc_giant_over(IntPtr race) => Native.Call("kc_giant_over", race);
        static unsafe int kc_giant_state(IntPtr race, int slot, out GiantState state)
        {
            state = default;
            fixed (GiantState* pState = &state)
                return unchecked((int)Native.Call("kc_giant_state", race, slot, Cell.Out(pState, sizeof(GiantState))));
        }
        static unsafe int kc_giant_packets(IntPtr race, int[] packets, int capacity)
        {
            fixed (int* pPackets = packets)
                return unchecked((int)Native.Call("kc_giant_packets", race, Cell.Out(pPackets, checked(packets.Length * sizeof(int))), capacity));
        }
        static unsafe int kc_giant_visuals(IntPtr race, int slot, GiantVisual[] visuals, int capacity)
        {
            fixed (GiantVisual* pVisuals = visuals)
                return unchecked((int)Native.Call("kc_giant_visuals", race, slot, Cell.Out(pVisuals, checked(visuals.Length * sizeof(GiantVisual))), capacity));
        }
        static void kc_race_life(IntPtr race, int alive, int ended, double fallY, int respawnSlot) => Native.Call("kc_race_life", race, alive, ended, fallY, respawnSlot);
        static int kc_race_fallen(IntPtr race) => unchecked((int)Native.Call("kc_race_fallen", race));

        readonly int[] packetBuffer = new int[48];
        readonly GiantVisual[] visualBuffer = new GiantVisual[16];

        /// <summary>False when the message does not follow the state that racer has.</summary>
        public bool GiantReceive(int slot, int main, int extra, int status, double nowMs) => kc_giant_receive(Race, slot, main, extra, status, nowMs) != 0;
        public void GiantFlatten(int slot, int mode) => kc_giant_flatten(Race, slot, mode);
        public void GiantBehind(bool behind) => kc_giant_behind(Race, behind ? 1 : 0);
        public void GiantOver() => kc_giant_over(Race);
        /// <summary>Of another racer's kart by its slot, of the own one without.</summary>
        public GiantState Giant(int slot = OwnKart) { kc_giant_state(Race, slot, out var state); return state; }

        public IEnumerable<(int main, int extra, int status)> TakeGiantPackets()
        {
            for (int count = packetBuffer.Length / 3; count == packetBuffer.Length / 3;)
            {
                count = kc_giant_packets(Race, packetBuffer, packetBuffer.Length / 3);
                for (int i = 0; i < count; i++) yield return (packetBuffer[3 * i], packetBuffer[3 * i + 1], packetBuffer[3 * i + 2]);
            }
        }

        public IEnumerable<GiantVisual> TakeGiantVisuals(int slot = OwnKart)
        {
            for (int count = visualBuffer.Length; count == visualBuffer.Length;)
            {
                count = kc_giant_visuals(Race, slot, visualBuffer, visualBuffer.Length);
                for (int i = 0; i < count; i++) yield return visualBuffer[i];
            }
        }

        /// <summary>Deathmatch: what the service says of the own life; with a respawn slot a new one begins there.</summary>
        public void Life(bool alive, bool ended, double fallY, int? respawnSlot) => kc_race_life(Race, alive ? 1 : 0, ended ? 1 : 0, fallY, respawnSlot ?? -1);
        public bool Fallen => kc_race_fallen(Race) != 0;
    }
}
