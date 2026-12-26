using System;
using UnityEngine;

namespace KartClient
{
#pragma warning disable 0649
    [Serializable] public class PackFlight { public float degrees, near, far; public PackBlob values; }
#pragma warning restore 0649
    public partial class PackDocument { public PackFlight readyCamera; }

    /// <summary>
    /// The camera's flight to the waiting kart (vehicle/ready-camera.ts): it begins 7 seconds before GO, and at "3" the driving
    /// camera takes over from one picture to the next. In a race with others it stands at its beginning until the start is known.
    /// </summary>
    public static class KartReady
    {
        /// <summary>So long before "3" it begins.</summary>
        public const float Seconds = 4;
        const float Step = 16;

        static PackFlight flight;
        static float[] values;

        internal static void Take(PackData data)
        {
            flight = data.Document.readyCamera;
            values = System.Runtime.InteropServices.MemoryMarshal.Cast<byte, float>(data.Bytes(flight.values)).ToArray();
        }

        /// <summary>False as long as KartDriving.Load has not brought it: then the countdown has to do without.</summary>
        public static bool Here => flight != null;

        /// <summary>Where the camera is `ms` after its start, 0 while it waits. It has its own clip planes: DriveCamera and the track's `far` have to be put back.</summary>
        public static void Show(float ms, in KartState state, Camera camera)
        {
            float at = Mathf.Clamp(ms / Step, 0, values.Length / 9 - 1);
            int from = Mathf.Min((int)at, values.Length / 9 - 2);
            Vector3 Row(int row, int column) => new(-values[row * 9 + column], values[row * 9 + column + 1], values[row * 9 + column + 2]);
            Vector3 Between(int column) => Vector3.Lerp(Row(from, column), Row(from + 1, column), at - from);
            var turn = state.Rotation;
            camera.transform.SetPositionAndRotation(state.position + turn * Between(0), turn * Quaternion.LookRotation(Between(3), Between(6)));
            camera.fieldOfView = 2 * Mathf.Rad2Deg * Mathf.Atan(Mathf.Tan(flight.degrees * Mathf.Deg2Rad / 2) / camera.aspect);
            (camera.nearClipPlane, camera.farClipPlane) = (flight.near, flight.far);
        }
    }
}
