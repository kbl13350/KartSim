#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using UnityEngine;
using UnityEngine.Profiling;

namespace KartClient
{
    /// <summary>
    /// Development builds only: steps of -dev-steps for 卡丁城. city hold keys seconds | drive x z seconds [km/h] | walk x y seconds | walkto x z | peers count seconds | say channel words | to x z heading | where | measure seconds |
    /// clock hour weather (weather: clear rain snow) | hud on/off | people | quest take id | quest sign good/bad | quest state |
    /// words file | traffic script result (tools/city/traffic.py) | cars seconds | radio | there (waits until one is in it).
    /// </summary>
    static class DevCity
    {
        static KartKeys held;

        internal static async Awaitable<string> Step(string rest)
        {
            var parts = rest.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            double Number(int at) => double.Parse(parts[at], CultureInfo.InvariantCulture);
            if (parts[0] == "there")
            {
                for (float end = Time.realtimeSinceStartup + 240; City.Current is not { Running: true };)
                {
                    if (Time.realtimeSinceStartup > end) throw new Exception("not in the city");
                    await Awaitable.NextFrameAsync();
                }
                return "ok";
            }
            if (parts[0] == "background") return $"{Application.runInBackground}";
            var city = City.Current ? City.Current : throw new Exception("not in the city");
            switch (parts[0])
            {
                case "hold":
                    held = parts[1].Split('+').Aggregate(KartKeys.None, (all, one) => all | Enum.Parse<KartKeys>(one));
                    City.DevKeys = (_, _) => held;
                    await Awaitable.WaitForSecondsAsync((float)Number(2));
                    City.DevKeys = null;
                    return Where(city);
                case "drive":
                    return await Drive(city, Number(1), Number(2), (float)Number(3), parts.Length > 4 ? Number(4) : 60);
                case "walk":
                    city.Stick = new Vector2((float)Number(1), (float)Number(2));
                    await Awaitable.WaitForSecondsAsync((float)Number(3));
                    city.Stick = Vector2.zero;
                    return city.Here is { } here ? string.Format(CultureInfo.InvariantCulture, "x {0:0.000} y {1:0.000} z {2:0.000} heading {3:0.00}", here.x, here.y, here.z, here.heading) : "nowhere";
                case "walkto":
                    for (float end = Time.realtimeSinceStartup + 20; Time.realtimeSinceStartup < end && city.Here is { } here2 && CityData.Apart(here2.x, here2.z, Number(1), Number(2)) > 1.5; await Awaitable.NextFrameAsync())
                    {
                        double off = Math.IEEERemainder(Math.Atan2(Number(1) - here2.x, -(Number(2) - here2.z)) * 180 / Math.PI - here2.heading, 360);
                        city.Stick = new Vector2(Mathf.Clamp((float)off / 20, -1, 1), Math.Abs(off) < 30 ? 1 : 0);
                    }
                    city.Stick = Vector2.zero;
                    return Where(city);
                case "say":
                    city.Talk.Channel = Array.FindIndex(CityTalk.Channels, one => one.id == parts[1]);
                    city.Talk.Say(city.Link, rest[(rest.IndexOf(parts[1], StringComparison.Ordinal) + parts[1].Length + 1)..]);
                    return "ok";
                case "peers":
                    for (float end = Time.realtimeSinceStartup + (float)Number(2); city.Fleet.Count < Number(1); await Awaitable.NextFrameAsync()) if (Time.realtimeSinceStartup > end) throw new Exception($"only {city.Fleet.Count}");
                    return Where(city);
                case "to":
                    city.DevTeleport(new CityPose { x = Number(1), z = Number(2), y = parts.Length > 4 ? Number(4) : 20, heading = Number(3) });
                    await Awaitable.WaitForSecondsAsync(0.6f);
                    return Where(city);
                case "where": return Where(city);
                case "new": return await city.Game.Online.DevNew((int)Number(1));
                case "clock":
                    var now = city.NodeNow;
                    city.Sky.Set(new CityClock { tick = now, timeOfDay = Number(1) / 24, dayMs = 1e12, weather = parts[2], weatherUntil = now + 1e9 });
                    city.Sky.Set(new CityClock { tick = now - 20000, timeOfDay = Number(1) / 24, dayMs = 1e12, weather = parts[2], weatherUntil = now + 1e9 });
                    await Awaitable.WaitForSecondsAsync(0.5f);
                    return city.Sky.Hour;
                case "hud":
                    foreach (var canvas in UnityEngine.Object.FindObjectsByType<Canvas>()) if (canvas.isRootCanvas) canvas.enabled = parts[1] == "on";
                    return "ok";
                case "measure":
                    var times = new List<float>();
                    for (float end = Time.realtimeSinceStartup + (float)Number(1); Time.realtimeSinceStartup < end;) { await Awaitable.NextFrameAsync(); times.Add(Time.unscaledDeltaTime * 1000); }
                    times.Sort();
                    return $"{times.Count} frames, mean {times.Average():0.0} ms, median {times[times.Count / 2]:0.0}, 95% {times[(int)(times.Count * 0.95f)]:0.0}, worst {times[^1]:0.0}; {Memory()}";
                case "people": return city.People.DevStanding;
                case "quest":
                    if (parts[1] != "state") { city.Quests.DevDo(parts[1], parts[2]); await Awaitable.WaitForSecondsAsync(1); }
                    return city.Quests.Run is { } run ? $"{run.quest.id} ready {run.Ready} hits {run.collisions} got {run.Got} found {run.found} signal {run.signal} mood {run.satisfaction} left {city.Quests.Left} | {city.Quests.Line}" : $"none, near {city.Quests.Nearest}";
                case "traffic": return Traffic(city, parts[1], parts[2]);
                case "cars": Cars(city, (float)Number(1)); return "ok";
                case "words": System.IO.File.WriteAllText(parts[1], CityQuests.DevWords()); return "ok";
                case "radio": return $"on {city.Radio.On} {(city.Radio.Loading ? "loading" : "ready")} {city.Radio.Songs[city.Radio.Index].file}, plays {Music.DevNow}";
                default: throw new Exception("unknown");
            }
        }

        /// <summary>Follows the navigator's way until the kart stands within eight metres of the place; tells how long it took.</summary>
        static async Awaitable<string> Drive(City city, double x, double z, float seconds, double most)
        {
            double Left() => city.Here is { } at ? CityData.Apart(at.x, at.z, x, z) : double.PositiveInfinity;
            float from = Time.realtimeSinceStartup;
            held = KartKeys.None;
            city.Navigator.Lead(x, z, "test");
            bool there = false, back = false;
            float still = 0;
            City.DevKeys = (_, _) => held;
            while (Time.realtimeSinceStartup - from < seconds && !(there && city.DevState.speedKmh < 3))
            {
                var at = city.KartPose;
                double left = Left(), speed = city.DevState.speedKmh;
                there |= left < 8;
                var goal = city.Navigator.Route.Append((x, z)).FirstOrDefault(point => CityData.Apart(point.x, point.z, at.x, at.z) > 6 + speed * 0.12);
                if (goal == default) goal = (x, z);
                double turn = Math.IEEERemainder(Math.Atan2(goal.x - at.x, -(goal.z - at.z)) * 180 / Math.PI - at.heading, 360);
                double wanted = there ? 0 : Math.Min(most, Math.Min(12 + left * 1.2, Math.Abs(turn) > 60 ? 18 : Math.Abs(turn) > 25 ? 32 : most));
                still = speed < 2 && !there ? still + Time.unscaledDeltaTime : 0;
                if (still > 2) (back, still) = (true, 0);
                held = KartKeys.None;
                if (back)
                {
                    held = KartKeys.Reverse | (turn > 0 ? KartKeys.Left : KartKeys.Right);
                    back = speed < 12 && Time.frameCount % 240 != 0;
                }
                else
                {
                    if (speed < wanted) held |= KartKeys.Forward; else if (speed > wanted + 8 || there && speed > 3) held |= KartKeys.Reverse;
                    if (Math.Abs(turn) > 4) held |= turn > 0 ? KartKeys.Right : KartKeys.Left;
                }
                await Awaitable.NextFrameAsync();
            }
            City.DevKeys = null;
            return string.Format(CultureInfo.InvariantCulture, "{0} after {1:0.0} s, {2:0.0} m away; {3}", there ? "there" : "NOT there", Time.realtimeSinceStartup - from, Left(), Where(city));
        }

        /// <summary>Takes made-up frames of a node and tells where the cars are then.</summary>
        static string Traffic(City city, string script, string result)
        {
            var lines = new List<string>();
            foreach (string line in System.IO.File.ReadLines(script))
            {
                if (line[0] == 'p') { city.Link.Take(Enumerable.Range(1, line.Length / 2 - 1).Select(i => Convert.ToByte(line.Substring(i * 2, 2), 16)).ToArray()); continue; }
                double tick = double.Parse(line[2..], CultureInfo.InvariantCulture);
                lines.Add($"lights {string.Concat(city.Net.lamps.Select(lamp => CityStreets.Shows(lamp.plan, lamp.group, tick)))}");
                // The node's own clock need not be the one of the script; its frames tell 32 bits of it.
                lines.AddRange(city.Cars.DevPlaces(tick + Math.Round((city.NodeNow - tick) / 4294967296) * 4294967296));
            }
            System.IO.File.WriteAllLines(result, lines);
            return $"{lines.Count} lines";
        }

        /// <summary>Plays the node: thirty cars on the lanes close by.</summary>
        static async void Cars(City city, float seconds)
        {
            var paths = city.Net.paths;
            var here = city.KartPose;
            var cars = paths.OrderBy(path => CityData.Apart(path.x[0], path.z[0], here.x, here.z)).Take(30).Select(path => (path: path.index, at: 0.0)).ToArray();
            for (float end = Time.realtimeSinceStartup + seconds; city && Time.realtimeSinceStartup < end; await Awaitable.WaitForSecondsAsync(0.1f))
            {
                var data = new List<byte> { 0xc3, 1, (byte)cars.Length, 0 };
                data.AddRange(BitConverter.GetBytes((uint)((ulong)city.NodeNow & uint.MaxValue)));
                data.AddRange(BitConverter.GetBytes(city.Net.wire));
                for (int i = 0; i < cars.Length; i++)
                {
                    cars[i].at += 0.8;
                    if (cars[i].at > paths[cars[i].path].length) cars[i] = (paths[cars[i].path].next[0], cars[i].at - paths[cars[i].path].length);
                    data.AddRange(BitConverter.GetBytes((ushort)(i + 1)));
                    data.AddRange(BitConverter.GetBytes((ushort)cars[i].path));
                    data.AddRange(BitConverter.GetBytes((ushort)(cars[i].at * 16)));
                    data.AddRange(new byte[] { 32, (byte)(i % 9 == 0 ? 16 : 0), (byte)i, 0 });
                }
                city.Link.Take(data.ToArray());
            }
        }

        internal static string Memory() => $"allocated {Profiler.GetTotalAllocatedMemoryLong() >> 20} MB, reserved {Profiler.GetTotalReservedMemoryLong() >> 20}, managed {Profiler.GetMonoUsedSizeLong() >> 20} of {Profiler.GetMonoHeapSizeLong() >> 20}, graphics {Profiler.GetAllocatedMemoryForGraphicsDriver() >> 20}";

        static string Where(City city)
        {
            var at = city.KartPose;
            return string.Format(CultureInfo.InvariantCulture, "x {0:0.000} y {1:0.000} z {2:0.000} heading {3:0.00} speed {4:0.0} others {5} {6}", at.x, at.y, at.z, at.heading, city.DevState.speedKmh, city.Fleet.Count,
                string.Join(", ", city.Fleet.All.Select(peer => $"{peer.member.name}#{peer.member.id} {(peer.view ? peer.view.gameObject.activeSelf ? "seen" : "hidden" : "no kart")} {Spot(peer.Position)}")));
        }

        static string Spot(Vector3 at) { var (x, z) = CityData.Design(at); return string.Format(CultureInfo.InvariantCulture, "{0:0.00},{1:0.00},{2:0.00}", x, at.y, z); }
    }
}
#endif
