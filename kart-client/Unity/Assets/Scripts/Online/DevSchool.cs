#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using Cell = KartBase.Cell;
using Native = KartBase.Native;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

namespace KartClient
{
    /// <summary>Development builds only: drives lessons and missions. "lesson:drift" in the steps of -dev-online: from now on it drives, "lesson:calm": without a crash if it can, "lesson:lazy" stands still, "lesson:until,seconds" waits for the end of the race.</summary>
    static class DevSchool
    {
        static unsafe int kc_route_ahead(IntPtr race, float metres, out Vector3 point, out Vector3 direction, IntPtr up)
        {
            point = default; direction = default;
            fixed (Vector3* pPoint = &point)
            fixed (Vector3* pDirection = &direction)
                return unchecked((int)Native.Call("kc_route_ahead", race, metres, Cell.Out(pPoint, sizeof(Vector3)), Cell.Out(pDirection, sizeof(Vector3)), up));
        }

        internal static void Drive(RaceGame game, string how)
        {
            Time.captureFramerate = 0;  // in real time: the server compares
            float slow = 0, back = -9, come = 0, plain = 0;
            var met = new List<(string track, Vector3 at, int tries)>();
            bool pressed = false;
            string track = null;
            var line = Array.Empty<Vector3>();
            int on = 0;
            async void Learn() { (track, line, on) = (game.DevTrack, Array.Empty<Vector3>(), 0); var found = await StoryRivals.DevLine(track, game.DevOnlinePages.Address); if (track == game.DevTrack) line = found; }
            game.DevKeys = tick =>
            {
                var (state, mission) = (game.DevState, SoloMission.DevCurrent);
                if (tick == 0) (slow, pressed, back, come, plain) = (0, false, -9, 0, 0);
                if (how == "lazy") return KartKeys.None;
                if (track != game.DevTrack) Learn();
                switch (mission?.DevScene)
                {
                    case "앞으로1@zz": return KartKeys.Forward;
                    case "뒤로1@zz": return KartKeys.Reverse;
                    case "오른쪽1@zz": return KartKeys.Forward | KartKeys.Right;
                    case "왼쪽1@zz": return KartKeys.Forward | KartKeys.Left;
                }
                float now = state.raceMs / 1000f;
                if (game.DevPhysics.Track.resetPhase != 0 || (line.Length > 0 ? state.lapDistance > come + 4 : state.speedKmh > 12)) (slow, come) = (now, state.lapDistance);
                if (now - slow > (line.Length > 0 ? 3 : 1.8f))
                {
                    if (line.Length > 0) { (slow, come, plain) = (now, 0, now + 10); game.DevPhysics.Rescue(); }
                    else
                    {
                        // Something stands in the middle: back, and past it on one side, then on the other. The next lap knows it.
                        int known = met.FindIndex(one => one.track == game.DevTrack && Vector3.Distance(one.at, state.position) < 14);
                        int tries = known >= 0 ? met[known].tries + 1 : 1;
                        if (known < 0) met.Add(default);
                        met[known < 0 ? met.Count - 1 : known] = (game.DevTrack, state.position, tries);
                        back = slow = now + 1.4f;
                        if (tries % 5 == 0) game.DevPhysics.Rescue();
                    }
                }
                if (now < back) return KartKeys.Reverse;
                var keys = KartKeys.Forward;
                if (kc_route_ahead(game.DevPhysics.Handle, 8 + state.speedKmh / 8, out var point, out var way, IntPtr.Zero) == 0 && line.Length == 0) return keys;
                var aim = new Vector3(-point.x, point.y, point.z);
                if (line.Length > 0)
                {
                    // Along the line that the story's own drivers have on this track; from the nearest point on, or found anew.
                    float Off(int i) => (line[i % line.Length] - state.position).sqrMagnitude;
                    int best = on;
                    for (int i = on; i < on + 40; i++) if (Off(i) < Off(best)) best = i;
                    if (Off(best) > 900) for (int i = 0; i < line.Length; i++) if (Off(i) < Off(best)) best = i;
                    on = best % line.Length;
                    Vector3 Ahead(float left, int more = 0)
                    {
                        int at = on;
                        for (int i = 0; i < 80 && left > 0; i++) { left -= Vector3.Distance(line[at % line.Length], line[(at + 1) % line.Length]); at++; }
                        return line[(at + more) % line.Length];
                    }
                    if (Ahead(8 + state.speedKmh / 8) is var place && (place - state.position).sqrMagnitude < 3600) aim = place;
                    var (far, on2) = (Ahead(8 + state.speedKmh * 3 / 8), Ahead(8 + state.speedKmh * 3 / 8, 2));
                    if (state.speedKmh > (how == "calm" ? 80 : how == "fast" ? 130 : 100) && Vector3.Angle(Vector3.ProjectOnPlane(on2 - far, Vector3.up), Vector3.ProjectOnPlane(state.forward, Vector3.up)) > (how == "calm" ? 40 : how == "fast" ? 60 : 50)) keys &= ~KartKeys.Forward;
                }
                foreach (var one in met)
                    if (one.track == game.DevTrack && Vector3.Distance(one.at, state.position) < 34 && Vector3.Dot(one.at - state.position, state.forward) > -4)
                        aim += Vector3.Cross(Vector3.up, new Vector3(-way.x, way.y, way.z)).normalized * ((one.tries % 2 == 0 ? 1 : -1) * (4 + one.tries % 5));
                if (now > plain && mission?.items is { Race: { } holds } shop)
                {
                    // To a box while there is nothing to use, and then to what it can hit; not where that has just ended at a wall.
                    bool empty = holds.DevFirst == ItemSlots.Empty, aims = !empty && ItemCatalog.Current.Get(holds.DevFirst)?.behaviour.use == "aim";
                    var places = empty ? shop.Scene.DevBoxes : aims ? shop.Targets.Where(one => one.alive).Select(one => one.position) : Array.Empty<Vector3>();
                    bool Seen(Vector3 place) => (place - state.position).magnitude is > 6 and < 120 && Vector3.Angle(Vector3.ProjectOnPlane(place - state.position, Vector3.up), Vector3.ProjectOnPlane(state.forward, Vector3.up)) < 30;
                    if (places.Where(Seen).OrderBy(place => (place - state.position).sqrMagnitude).Cast<Vector3?>().FirstOrDefault() is { } there) aim = there;
                }
                float angle = Vector3.SignedAngle(Vector3.ProjectOnPlane(state.forward, Vector3.up), Vector3.ProjectOnPlane(aim - state.position, Vector3.up), Vector3.up);
                if (angle > 4) keys |= KartKeys.Right;
                if (angle < -4) keys |= KartKeys.Left;
                if (how != "calm" && Mathf.Abs(angle) > 18 && state.speedKmh > 90) keys |= KartKeys.Drift;
                else if (Mathf.Abs(angle) > (how == "calm" ? 25 : 38) && state.speedKmh > (how == "calm" ? 80 : 110)) keys &= ~KartKeys.Forward;
                if (mission?.items is { Race: { } race } items)
                {
                    // In a bubble the arrows are hit in turn.
                    if (items.Trapped) return state.raceMs / 64 % 2 == 0 ? KartKeys.Left : KartKeys.Right;
                    if (race.DevFirst != ItemSlots.Empty && ItemCatalog.Current.Get(race.DevFirst) is { } item)
                    {
                        string family = item.behaviour.family;
                        if (item.behaviour.use == "aim") pressed = !race.DevLocked;
                        else if (family == "timeBomb")
                        {
                            // It is no use here: the other one, by Alt or by Z.
                            pressed = false;
                            if (items.Capacity == 2 && tick % 30 == 10) keys |= KartKeys.Swap;
                            if (items.Capacity == 1 && tick % 30 == 10) mission.Change();
                        }
                        else pressed = tick % 20 < 5 && (family != "shield" || race.DevThreatened) &&
                            (family != "waterBomb" || items.Landing == null || Array.Exists(items.Targets, one => one != null && one.alive && items.Landing() is { } place && Vector3.Distance(place, one.ground) < item.behaviour.radius * 0.6f));
                        if (pressed) keys |= KartKeys.Boost;
                    }
                }
                else if (Mathf.Abs(angle) < 6 && state.boosterSlots > 0 && state.physicsState == 0 && state.raceMs / 200 % 2 == 0) keys |= KartKeys.Boost;
                return keys;
            };
        }

        /// <summary>"mission:chapter,step" and "battle:team,difficulty,track": such a race from its page to its result and back, with pictures on the way; the log says how it ended. "rooms:chapter,step" is for a step that is driven with others.</summary>
        internal static async Awaitable Race(RaceGame game, string kind, string[] what, Func<string, Awaitable> picture)
        {
            var pages = game.DevOnlinePages;
            string name = string.Join("-", what);
            var before = SoloMission.DevCurrent;
            if (kind != "battle") await pages.DevMission(what[0], int.Parse(what[1])); else await pages.DevBattle(int.Parse(what[0]), int.Parse(what[1]), what[2]);
            if (kind == "rooms")
            {
                await Awaitable.WaitForSecondsAsync(3);
                await picture($"{name}-rooms.png");
                return;
            }
            float until = Time.realtimeSinceStartup + 60;
            while (SoloMission.DevCurrent == before || game.DevTaskNow == null) { if (Time.realtimeSinceStartup > until) throw new Exception($"Dev test: {name} did not start"); await Awaitable.NextFrameAsync(); }
            var (task, next) = (game.DevTaskNow, 0);
            float[] moments = { 0.5f, 9, 30 };
            until = Time.realtimeSinceStartup + 400;
            float said = 0;
            while (task.outcome.ms == 0 && !task.outcome.timedOut)
            {
                if (game.DevState.raceMs > said)
                {
                    said += 4000;
                    var (now, shop) = (game.DevState, SoloMission.DevCurrent?.items);
                    Debug.Log($"Dev trace: {now.raceMs} lap {now.lap} at {now.lapDistance:0} {now.position} {now.speedKmh:0} km/h, reset {game.DevPhysics.Track.resetPhase}, motion {now.physicsState}, trapped {shop?.Trapped}, item {shop?.Race?.DevFirst}");
                }
                if (Time.realtimeSinceStartup > until) throw new Exception($"Dev test: {name} did not end");
                if (next < moments.Length && game.DevState.raceMs > moments[next] * 1000) await picture($"{name}-{next++}.png"); else await Awaitable.NextFrameAsync();
            }
            Debug.Log($"Dev test: {name} {task.track.id} {task.mission.GetType().Name}: finished={task.outcome.finished} cleared={task.outcome.cleared} ms={task.outcome.ms}");
            await Awaitable.WaitForSecondsAsync(1);
            await picture($"{name}-end.png");
            for (float shown = Time.realtimeSinceStartup; game.DevTaskNow == task; await Awaitable.NextFrameAsync())
                if (!WebUi.Wanted && Time.realtimeSinceStartup > shown + 12)
                {
                    // The phone's result waits for a press.
                    await picture($"{name}-result.png");
                    UnityEngine.Object.FindObjectsByType<UnityEngine.UI.Button>().First(one => one.name == "继续").onClick.Invoke();
                    shown = Time.realtimeSinceStartup;
                }
            await Awaitable.WaitForSecondsAsync(1.8f);
            await picture($"{name}-back.png");
        }
    }
}
#endif
