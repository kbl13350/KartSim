using System;
using System.IO;
using System.Linq;
using KartClient;
using Newtonsoft.Json.Linq;
using UnityEngine;

// The C# side of remote_fleet_check.mjs.
static class RemoteFleetCheck
{
    static Vector3 V(JToken t) => new((float)t[0], (float)t[1], (float)t[2]);
    static Spot S(JToken t) => new((double)t[0], (double)t[1], (double)t[2]);
    static object[] A(params Spot[] spots) => spots.SelectMany(s => new object[] { s.x, s.y, s.z }).ToArray();

    static void Main(string[] args)
    {
        var input = JObject.Parse(File.ReadAllText(args[0]));
        Console.Out.Write(new JObject {
            ["pictures"] = Pictures(input), ["recovery"] = Pictures(input["recovery"]), ["rules"] = Rules(input["rules"])
        }.ToString(Newtonsoft.Json.Formatting.None));
    }

    static JArray Pictures(JToken input)
    {
        double clock = (double)input["offsetMs"];
        var road = input["road"].Select(t => (a: S(t["a"]), u: S(t["u"]), v: S(t["v"]), n: S(t["n"]))).ToArray();
        bool Ray(Spot o, Spot d, out Spot point, out Spot normal)
        {
            double best = double.PositiveInfinity;
            (point, normal) = (default, default);
            foreach (var (a, u, v, n) in road)
            {
                Spot p = Spot.Cross(d, v);
                double det = Spot.Dot(u, p);
                if (Math.Abs(det) < 1e-12) continue;
                Spot s = o - a, q = Spot.Cross(s, u);
                double f = Spot.Dot(s, p) / det, g = Spot.Dot(d, q) / det, t = Spot.Dot(v, q) / det;
                if (f < 0 || g < 0 || f + g > 1 || t < 0 || t > 1 || t >= best) continue;
                (best, point, normal) = (t, o + d * t, n);
            }
            return best <= 1;
        }
        RoomMember Member(JToken r) => new() { playerId = (string)r["playerId"], slot = (int)r["slot"], equipment = new RoomEquipment { itemIds = { [12] = (int)r["special"] } } };
        var members = input["racers"].Select(Member).ToArray();
        var fleet = new RemoteFleet(input["racers"].Select(r => (Member(r), (int)r["slot"], new KartParameters { mass = (float)r["mass"], halfWidth = (float)r["halfWidth"], halfLength = (float)r["halfLength"] })), false, clock, Ray);
        var arrivals = (JArray)input["arrivals"];
        int next = 0;
        var output = new JArray();
        foreach (var picture in input["pictures"])
        {
            double now = (double)picture["now"];
            for (; next < arrivals.Count && (double)arrivals[next]["at"] <= now; next++)
            {
                var a = arrivals[next];
                var q = a["rotation"];
                var frame = new MotionFrame
                {
                    slot = (int)a["slot"], sequence = (uint)a["sequence"], tick = (uint)a["tick"],
                    parts = MotionPart.Presentation | MotionPart.Progress | MotionPart.Collision | MotionPart.Animation | MotionPart.Routing | MotionPart.Scale,
                    position = V(a["position"]), rotation = new Quaternion((float)q[1], (float)q[2], (float)q[3], (float)q[0]), linearVelocity = V(a["velocity"]), angularVelocity = V(a["angular"]),
                    force = V(a["force"]), torque = V(a["torque"]), distance = (double)a["distance"], lap = (int)a["lap"], finishElapsedMs = (uint?)a["finishMs"],
                    collisionActive = (bool)a["active"], collisionScaleX = (float)a["scaleX"], collisionScaleY = (float)a["scaleY"], visualScale = V(a["scale"]),
                    motionMode = (int)a["motionMode"], observedSlot = (int)a["slot"],
                };
                if ((uint?)a["resetTick"] is { } reset) (frame.parts, frame.resetStartedAt) = (frame.parts | MotionPart.Reset, reset);
                fleet.Receive(frame, (double)a["at"]);
            }
            int loaded = (int)picture["loaded"];
            fleet.SetRoom(new RoomSnapshot
            {
                phase = loaded == 7 ? "racing" : "loading", members = members.Where(m => m.playerId != "p5" || !(bool)picture["gone"]).ToArray(),
                race = new RaceSnapshot { loadedIds = members.Take(loaded).Select(m => m.playerId).Prepend("me").ToArray() },
            });
            if ((bool?)picture["redraw"] != true) fleet.Update(now, (bool)picture["locked"]);
            var karts = new JArray();
            foreach (var kart in fleet.Karts)
            {
                var pose = kart.Pose;
                var body = fleet.PeerOf(kart);
                karts.Add(JObject.FromObject(new
                {
                    pose = kart.HasPose ? A(pose.position.Web, pose.rotation.Right, pose.rotation.Up, pose.rotation.Forward) : null,
                    snapped = kart.Snapped,
                    shown = kart.Visible(now), fresh = kart.Fresh(now), silent = kart.Silent, distance = kart.Progress?.distance ?? -1,
                    body = body is { } b ? A(new Spot(b.position), new Spot(b.rotation.a), new Spot(b.rotation.b), new Spot(b.rotation.c), new Spot(b.velocity), new Spot(b.angularVelocity))
                        .Append(b.scaleX).Append(b.scaleY).ToArray() : null,
                }));
            }
            output.Add(new JObject { ["mask"] = fleet.Recipients(now) ?? 0, ["karts"] = karts });
        }
        return output;
    }

    static JObject Rules(JToken rules)
    {
        var slipstream = new MultiRaceRules.Slipstream();
        var kart = new KartParameters { draftTickMs = (float)rules["draft"]["tickMs"], draftFactor = (float)rules["draft"]["factor"] };
        return new JObject
        {
            ["catching"] = new JArray(rules["catching"].Select(one =>
            {
                var (drag, steering, charger) = MultiRaceRules.CatchUp((double)one["own"], one["others"].Select(value => (double)value).ToList());
                return new JArray(drag, steering, charger);
            })),
            ["draft"] = new JArray(rules["draft"]["steps"].Select(step =>
            {
                float factor = slipstream.Update((double)step["now"], V(step["position"]), (float)step["speed"],
                    step["peers"].Select(peer => new MultiRaceRules.Ahead { playerId = (string)peer["id"], position = V(peer["position"]), forward = V(peer["forward"]) }).ToList(), kart, (bool)step["held"]);
                return new JArray(factor, slipstream.Gathering, slipstream.Pushed);
            })),
            ["rooms"] = new JArray(rules["rooms"].Select(room => new JArray(Enumerable.Range(0, 8).Select(slot =>
                MultiRaceRules.RiderDye(new RoomSnapshot { roomId = (string)room, channelName = "speedIndiCombine" }, new RoomMember { slot = slot }))))),
        };
    }
}

namespace KartClient
{
    // What the files compiled along for their types ask of the rest of the game.
    static class TrackView { public const double SceneAtGo = 7000; }
    static class RoomGames
    {
        public static bool Items(string gameplay) => gameplay == "item";
        public static int? Dye(RoomSnapshot room, RoomMember member) => null;
    }
    static class ItemTuning { public static Vector3 RoadAxis(Vector3 forward, Vector3 up) => forward; }
    public sealed class RaceRules { }
}
