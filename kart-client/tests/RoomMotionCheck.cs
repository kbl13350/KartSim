// In a disposable Unity project copy, place this file alongside RiderMotion.cs in Kart.Game.
// Set KARTSIM_CONTENT to the exported Content folder and run -executeMethod KartClient.RoomMotionCheck.Run.
#if UNITY_EDITOR
using System;
using System.IO;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    public static class RoomMotionCheck
    {
        static void Check(bool ok, string message)
        {
            if (!ok) throw new InvalidDataException(message);
        }

        public static void Run()
        {
            var folder = Path.Combine(Environment.GetEnvironmentVariable("KARTSIM_CONTENT") ?? "../Content", "riders");
            int[] actions = { 1, 2, 3, 4, 5, 6, 7, 20, 21 };
            Check(RoomModes.Faces.Length == 8, "Expected eight expressions");
            for (int i = 0; i < RoomModes.Faces.Length; i++)
                Check(RoomModes.Spoken(RoomModes.Faces[i].Marker, out int action) == "" && action == actions[i], RoomModes.Faces[i].label);
            Check(RoomModes.Spoken("出发", out int talking) == "出发" && talking == 21, "speech");
            Check(RoomModes.Spoken("你好（打招呼）", out int wave) == "你好" && wave == 5, "mixed chat");

            int riders = 0, played = 0;
            foreach (string path in Directory.EnumerateFiles(folder, "*-0.kpk"))
            {
                if (!int.TryParse(Path.GetFileNameWithoutExtension(path)[..^2], out _)) continue;
                var pack = new GamePack(new PackData(File.ReadAllBytes(path)));
                var rider = pack.Document.rider;
                Check(rider.roomClips != null, path + " needs re-export");
                var seat = new RiderMotion(pack, rider, false, false, room: true);
                seat.Reset();
                var idle = rider.roomClips.Single(clip => clip.name == "f00");
                foreach (int action in actions)
                {
                    var clip = rider.roomClips.Single(one => one.name == $"f{action:00}");
                    Check(clip.span > 0 && clip.counts.Length == 2 * rider.bones.Length, path + " " + clip.name);
                    Check(clip.faces.All(id => rider.faces.Any(face => face.face == id)), path + " missing expression texture");
                    seat.Act(action);
                    seat.Update(default, 0);
                    seat.Update(default, action == 21 ? 0.25f : 0.3f);
                    // At the end of the blend, the first sample has the clip's own face and pose.
                    Matches(seat, pack, clip);
                    seat.Update(default, clip.span / 1000f + 0.01f);
                    seat.Update(default, 0.3f);
                    Matches(seat, pack, idle);
                    played++;
                }
                // Interrupt, restart the same action before it ends, then run past its original end time.
                int span = rider.roomClips.Single(clip => clip.name == "f01").span;
                seat.Act(20);
                seat.Update(default, 0.5f);
                seat.Act(1);
                seat.Update(default, 0);
                seat.Update(default, span / 1000f + 0.2f);
                seat.Act(1);
                seat.Update(default, 0);
                seat.Update(default, 0.3f);
                Matches(seat, pack, rider.roomClips.Single(clip => clip.name == "f01"));
                seat.Update(default, span / 1000f + 0.01f);
                seat.Update(default, 0.3f);
                Matches(seat, pack, idle);
                // The same action number must still mean a left turn in a race.
                var drive = new RiderMotion(pack, rider, false, false);
                drive.Reset();
                var left = new RiderFrame { steer = 1 };
                drive.Update(left, 0);
                drive.Update(left, 0.4f);
                Matches(drive, pack, rider.clips.Single(clip => clip.name == "f41"));
                riders++;
            }
            Check(riders > 0, "No seated riders");
            Debug.Log($"Room motions OK: {riders} riders, {played} actions plus restart and interrupt");
        }

        static void Matches(RiderMotion seat, GamePack pack, PackRiderClip expected)
        {
            var clip = RiderMotion.Load(pack, expected, seat.Places.Length);
            var positions = new Vector3[seat.Places.Length];
            var turns = new Quaternion[seat.Turns.Length];
            RiderMotion.Sample(clip, 0, positions, turns);
            string which = pack.Document.id + " " + expected.name;
            Check(seat.Face == expected.faces[0], which + " face");
            for (int i = 0; i < positions.Length; i++)
                Check((seat.Places[i] - positions[i]).sqrMagnitude < 0.000001f &&
                    Mathf.Abs(Quaternion.Dot(seat.Turns[i], turns[i])) > 0.999f, which + " bone " + i);
        }
    }
}
#endif
