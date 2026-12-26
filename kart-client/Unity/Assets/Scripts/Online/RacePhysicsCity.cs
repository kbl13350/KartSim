using System;
using System.Runtime.InteropServices;
using UnityEngine;

namespace KartClient
{
    /// <summary>A place on the map of 卡丁城: x to the east, z to the south, y up, all in metres; the heading in degrees from north, clockwise.</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct CityPose { public double x, y, z, heading; }

    /// <summary>Somebody who walks: where the feet are in the game's frame, and which way they look (radians).</summary>
    [StructLayout(LayoutKind.Sequential)]
    public struct CityFoot { public double x, y, z, yaw; }

    /// <summary>The calls of 卡丁城.</summary>
    public sealed partial class RacePhysics
    {
        [DllImport(Library)] static extern void kc_city_map(IntPtr race, double offsetX, double offsetZ, double seaLevel, double[] roads, int roadCount, int[] kerbs, int kerbCount);
        [DllImport(Library)] static extern void kc_city_teleport(IntPtr race, in CityPose pose);
        [DllImport(Library)] static extern void kc_city_pose(IntPtr race, out CityPose pose, int respawn);
        [DllImport(Library)] static extern void kc_city_lock(IntPtr race, int locked);
        [DllImport(Library)] static extern void kc_city_tank(IntPtr race, int empty);
        [DllImport(Library)] static extern void kc_city_release(IntPtr race);
        [DllImport(Library)] static extern int kc_city_kart(IntPtr race, byte[] part, int size);
        [DllImport(Library)] static extern int kc_city_ground(IntPtr race, double x, double z, double hintY, out double y);
        [DllImport(Library)] static extern int kc_city_foot(IntPtr race, ref CityFoot foot, double forward, double turn, int run, double seconds, out double speed);

        /// <summary>`roads`: x z y tx tz of every sample; `kerbs`: the triangles that no box of a kart meets.</summary>
        public void City(double offsetX, double offsetZ, double seaLevel, double[] roads, int[] kerbs) => kc_city_map(Race, offsetX, offsetZ, seaLevel, roads, roads.Length / 5, kerbs, kerbs.Length);
        public void Teleport(in CityPose pose) => kc_city_teleport(Race, pose);
        /// <summary>Where the kart is, or where the last reset to a road has put it.</summary>
        public CityPose CityPose(bool respawn = false) { kc_city_pose(Race, out var pose, respawn ? 1 : 0); return pose; }
        /// <summary>The kart stands still, for this tick.</summary>
        public void LockCity(bool locked) => kc_city_lock(Race, locked ? 1 : 0);
        public void EmptyTank(bool empty) => kc_city_tank(Race, empty ? 1 : 0);
        /// <summary>Nobody drives it any more.</summary>
        public void Release() => kc_city_release(Race);
        /// <summary>Another kart in the place of this one; a teleport has to follow.</summary>
        public void ChangeKart(byte[] physicsKart)
        {
            if (kc_city_kart(Race, physicsKart, physicsKart.Length) == 0) throw new InvalidOperationException(Marshal.PtrToStringAnsi(KartPhysics.kc_last_error()));
        }

        /// <summary>The ground under a point of the game's frame.</summary>
        public double? Ground(double x, double z, double hintY) => kc_city_ground(Race, x, z, hintY, out double y) != 0 ? y : null;

        /// <summary>What stands in the way, walls too; in the scene's frame.</summary>
        public bool Wall(Vector3 from, Vector3 movement, out Vector3 point)
        {
            bool hit = kc_ray(Race, Mirrored(from), Mirrored(movement), 1, out point, out _) != 0;
            point = Mirrored(point);
            return hit;
        }

        /// <summary>One step; `turn` is 1 to the right.</summary>
        public (bool moving, bool running, double speed) Walk(ref CityFoot foot, double forward, double turn, bool run, double seconds)
        {
            int step = kc_city_foot(Race, ref foot, forward, turn, run ? 1 : 0, seconds, out double speed);
            return ((step & 1) != 0, (step & 2) != 0, speed);
        }
    }
}
