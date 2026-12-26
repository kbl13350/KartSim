# What the reference writes per tick, and the scripts that both sides replay

The web side is `kart-native/tools/trace-track.ts` (the web client's own objects in Node), the C++ side
`kart-native/tests/tracks/trace_track.cpp`, the runner `kart-native/tests/tracks/run.py`. trace_track.cpp includes the sources with
`#define private public` and reads the fields.

Files of one run: `names.txt` (the columns), `<n>.script` (text, read by the C++ side), `<n>.js.bin` and `<n>.cpp.bin` (rows of float64, little endian, one row per tick, as tests/multi does; NaN = any NaN).
Numbers in scripts: the 16 hex digits of the float64 (`hex`), or plain integers. `hashA/hashB` = the `Digest` of obstacles.h over the listed float64s in the listed order; texts by UTF-16 unit.
"-1" stands for undefined unless said otherwise. Booleans are 0/1. Everything is read AFTER the tick (after the matrices of the tick were computed).

## Mode 1, `world`: the scene without a kart
Script: `Z t` = restart (web: `world.resetRender(t)`; t is 0, as in a real restart), `T now px py pz` = a tick with the "kart" at p, `r ox oy oz mx my mz walls`, `b cx cy cz a0x a0y a0z a1x a1y a1z a2x a2y a2z h0 h1 h2`
(24 rays and 8 boxes in every tick), `.` = run it. Order in a tick, the web's: moving surface `update(now)` from the last matrices; then the rays and boxes in script order (they stand where the kart's own
queries stand); `updateObstacles(now,p)`; `updateEvents(now)`; obstacle pair, event pairs with p at now; expiry of event effects; commit of both; matrices for `now`; trap positions.
Columns: `now`, the group **track**, then
- `ray[i].fraction` (-1 = no hit), `.source` (0 none, 1 static, 2 moving, 3 obstacle), `.hashA/B` over point, normal, auxiliaryDirection, surfaceVelocity (12 numbers), surface text, rail text
- `box[i].road` = number of road contacts (moving first, then static), `.roadHashA/B` over point and normal of each; `box[i].obstacles`, `.obstaclesHashA/B` over normal, motion, velFactor, press mode (0,1 hard-stop,2 directional);
  `box[i].events` = number of events that answered (they are really consumed: the latch closes), `.eventsHashA/B` over scale (NaN), gravity (NaN), 1 if an effect starts

## The group **track** (in all three modes)
- `moving.count`, `moving.hashA/B`: every triangle of MOVE in file order: a, b, c, normal, surfaceVelocity (15 numbers); `moving.lastUpdateMs`
- `obstacles.count`, `obstacles.hashA/B` (as in trace-js: a, b, c, normal, motion, velFactor), `obstacles.active` = triangles committed for the next tick
- `traps.count`, `traps.hashA/B`: per trap in file order: position (3), and with a kart: inside, triggered, triggeredAt
- `events.active` = events committed for the next tick, `events.activeHashA/B` over their numbers
- per event i: `event[i].armed`, `.anchor` (rearmAnchor; -1 = "uninitialized-target-heap"), `.residue` (unresolvedResidueSince), `.updated` (animator's lastUpdateMs), `.x .y .z` (centre), `.radius`,
  `.hashA/B` over a, b, c of its triangles (not normal and motion: nobody reads them), `.effect` = start of its last effect that still runs (-1 none), `.effects` = how many run

## Mode 2, `solo`: the web client's own time attack (its stage class: stage-update.ts, driving-loop.ts, race-reset.ts, …)
Script: `H slot booster speed` (start place, 1 = team booster, speed grade), `Z now` = restart of the race at `now` (web: `restartRace()`), `T now` begins a frame, `C` = keys lost (focus), `K n (action down)*` = the key
edges of the frame in order (actions of DrivingAction; 11 = the reset key), `P section px py pz fx fy fz ux uy uz vx vy vz lap completed` = before the frame: put the kart there (see below), `.` = the frame.
The race's clock begins with the first `T` after `Z`: that frame sets startAt = now + 7000. Frames are 16 ms; the last one before GO is 8 ms so that a frame stands exactly on startAt (as the web's AI race does it);
some scripts leave that out (GO is then found 8 ms late) and some use other lengths. The presentation clock (warps) is the sum of the frames in whole ms.
`P` = `warpRouteToSection(section)`; route state lap and completedDistance set (distance = f32(completed + localDistance 0)); `completeCheckpointPose({position, forward, up}, true)`; interaction restored
(`restoreResetInteraction`); body.linearVelocity = v; coordinator.synchronizePositionAnchor(). Warp, traps, events, reset state are not touched. Only given while racing.
Columns: `now`, the group **kart**, the group **track**, the group **race**, then
- `life.phase` (0 idle 1 countdown 2 racing 3 finish accepted 4 result), `life.countdownSubstate`, `life.startAtMs`, `life.finishAtMs`, `life.finishElapsedMs`
- `kartVisible` (root.visible: reset blink and warp blink), `camera.frozen`, `hud.hidden`, `blackBar` (ratio), `mode.reordered` (slots swapped this frame), `mode.gaugeFull`

## Mode 3, `multi`: trace-multi.ts on the real track
Same script and columns as tests/multi (scenario of karts, packets, items), plus the groups **track** and **race** at the end. One more thing is decided here, because the web leaves it open (every client's scene
starts with its own first frame): **the scene's clock is 7000 ms at GO**: reset with the anchor A = startAt - 7000, and shown for the time max(now, A); before the start is known it stands at time 0 of its
animations. `updateMovingRoads(now)` runs in every frame on the frame clock, events and obstacles only where the web runs them (the coordinator).

## Mode 4, `recorded`: the time attack as the web plays a recorded run (ai-race.ts), against the plugin's solo functions
`tools/trace-recorded.ts`. Script: `H 0 booster speed` = kc_create, kc_reset (automatic dual booster off) and the first row, the frame at GO; then as in `solo` `T`, `P`, `K`, `O`, `.` = one kc_step_events (a reset key at the end
of `K` goes through kc_rescue); `F ms` = a last frame that must finish the race with the web's time (the plugin shows 16 ms less). Columns as in `solo`. The web's countdown begins at 10000 like the plugin's.

## Mode 5, `player`: the time attack with a player's keys, against the functions a player of the client races with
`tools/trace-player.ts`. Script: `H slot booster speed auto` (auto: the automatic dual booster); `S clock n (before mask)*` = kc_reset and kc_start with the keys of the countdown (ms before GO, KcKey held from then on), the race's clock begins at `clock`
(the web's countdown too), then the row of GO; `k mask rescue` = the keys held in the next tick, 1 = kc_rescue before it; `P`, `O`, `T` as in `solo`; `.` = kc_step. The web runs its loop for people; only its frame at GO is a recorded run's, which sets the
kart's clock and does not drive: the plugin counts its ticks from GO. Two presses of one key within a tick are not seen, as in the client.
Columns: `shown.*` = KcState, `shown.track.*` = KcTrackState, `shown.sound.*` = KcSoundState in the order of the structs, on the web's side each from the getter its own pictures, gauges and sounds use (raceMs and finishMs of a finished race: the web's less one tick);
without `lapsDone`, `lapLength`, `resetVisible`, `chargesBySpeed`, which the web has no value for. Then the columns of `solo`.
The race is started over once, half a second after its last frame: within a third of a second the web would keep far obstacles' triangles of the last race, which nothing can touch. `fx.clockMs` counts on in the web; the C++ side adds the last race's.

## The group **kart** (solo; the multi mode has the same values in its own order, see trace-multi.ts `trace()`)
`position linearVelocity angularVelocity right forward up` (.x .y .z), `numbers[0..89]`, `flags[0..33]` (runtime, vehicle.h order), `gravity specialNormal visualScaleA eventScalePrimary eventScaleTarget eventScaleStart`,
`speedSlots.length`, `speedSlots[0..2]`/`speedSlotDisabled[0..2]`, `compression[4] compressionDelta[4] wheelHit[4] grounded averageNormal obstacleRayHit`, `state.*` (13 + visualScale), `scratch.force scratch.torque
stagedExternalForce stagedExternalTorque`, `teamGaugeQueue.length teamGaugeQueue[0]`, `automaticResetInteractionActive`, `clock.lastMs clock.rhythmTick`, `route.section route.lap route.localDistance
route.completedDistance route.distance`, `animation.state`, `input.forward reverse steer rawSteer steeringInverted rawDriftHeld derivedDriftHeld actionMarkerWord`

## The group **race** (solo and multi)
- `wheels.surfaceVelocity.x .y .z`, `wheels.surfaceHashA/B` = the descriptor under the kart (surface text, rail text; 0 0 = none)
- `warp.phase` (0 none, 1..4 standard, 6 fairy), `warp.startMs`, `warp.fovFactor`, `warp.cameraResetPending`, `warp.finishNotified`, `warp.pendingLanding` (coordinator), `teleports` (counter)
- `resetState.phase`, `resetState.startMs`, `lowSpeedResetStartedAtMs`, `resets` (counter of accepted resets), `lapTiming.timedLap`, `lapTiming.bestLapMs`, `lapTiming.lapStartedAtMs`
- `events.hits` (counter of events the kart fired), `events.last` (number of the last one, -1), `events.effect` (number of the last event whose effect started, -1), `events.effectAtMs`
- `traps.hits` (counter), `traps.last` (number, -1), `fx.clockMs`, `fx.escapeShieldEndMs`, `fx.driveScale`, `fx.dragScale`, `fx.immune`, `fx.holdsBody`, `fx.trap.left`, `fx.knockback.left` (ms, whole, 0 = none; from the vehicle's ItemEffects)
(multi: counters and `fx.*` that tests/multi already has are not repeated.)

## Later additions
- Files: `tools/trace-track.ts` (jobs), `trace-world.ts`, `trace-solo.ts`, `track-plan.ts` (where the drivers go), `web-race.ts` (columns), `head-env.ts` (for `trace-multi.ts` over the newest web client); `tests/tracks/run.py`,
  `build.sh`, `trace_track.cpp`, `tracks.json` (the 168 tracks and why each was missing). `run.py` keeps the web's side (scripts and values) in `<work>/web`, so after a change of the C++ side only the replay runs again.
- Script `multi`, two new lines: `A` = the kart is put somewhere, with the numbers of `P` in mode solo (`P` is another player there); `W` = the picture takes the item events in this frame (a track with traps; `HazardTraps.present`), after the step and before the row.
- `solo`: the warps' presentation clock is 0 at `Z` and adds every frame's whole ms from there, the first frame's too.
- `traps.hits` counts only the touches that caught the kart (`apply` was not refused); `traps.last` is the number in the file's order. `events.effect` is the last event whose EFFECT started, `events.last` the last one that answered at all.
- `world`: the clock starts at 1000, 100000 or 2^31 - 20000 ms (the last passes 2^31 on the way), one frame in 97 is 48 ms long, `Z 0` at the first and in the middle tick.
- `solo`: the start-over comes in the middle of a warp or of a trap's effect where the track has one; then the rest of the places, and the finish.
- The scenes run without meshes and textures (`matrixOnlyRoots`, the web's own switch); a job with `"drawn": true` has them, for comparison.

## Later additions
- All modes: line `O <right> <up> <back>` (9 numbers, model axes) = the camera of the picture this frame draws; it goes to `WorldMotion::setCamera` after the frame. Only tomb_I11 has it (block FACE), there the camera turns all the time. A new race begins with the camera along the game's axes.
- `solo`: `camera.frozen` = warp phase 2 or 3; `hud.hidden` is true from a warp's start to its end and a restart in between leaves it so, as in the web. `resets` also counts a staged reset that begins in the frame in which the last one ends.
- A run the web itself gives up (a plain `Error` with its message) ends there and is compared up to that tick (facelift_desert_I10.solo: no `warpnextcamera_cam`); the total names such runs. Any other exception is a mistake, mostly the driver's, and the run counts as `DIFFERENT`. A track the web does not load for a race of several is `REFUSED` (facelift_desert_I10.multi).
- The radius of an obstacle has no column: where the model has a node that turns to the camera (camelot_R02) it follows the camera in the web. It shows in `obstacles.active`.

## Later additions
- `solo`: a moving road without a triangle one could drive on (normal.y < 0.7 everywhere: a wall) is driven into; it counts as reached when a wheel's ray or the body's box touched it. Roads that lie under the static one at every place tried
  are in the coverage as `covered`, not as missing (beach_R05: 2).
- `multi`: tracks with `seed % 7 == 0` know the start 9 s ahead (the scene's clock stands until 7000 ms before GO); those with `seed % 7 == 1` have a second race `<track>.items` with items and effects. On tracks where one only roams
  (`laps=99999`: kartcity, pirate_P01) nobody is brought to a finish: the web's own packets refuse such a lap.
- `tests/tracks/run.py`: a refused race is neither identical nor different, and the total says how many results were known from before (same tools, engine and scene files).

## Later additions
- A track in `NO_CAMERA` of run.py (facelift_desert_I10) has its races twice: as the web plays it, up to where the web gives up, and as `<run>.lent` with a warp camera lent to the web, which compares
  all that comes behind the warp.
- Mode `road` (`tools/trace-road.ts`), the scene without a kart, asked about what stands still. Script and columns as in `world`; the rays go to the static triangles in file order until each had one. Behind the boxes, in every tick:
  `d` = digests of everything the physics holds: `still.sections` (length, surface, kind, frames, ways out and in with gate, normal, final, section), `still.course` (first and last section, laps, start, rail settings),
  `still.road` (a, b, c, normal, auxiliaryDirection, surface and rail text of every static triangle);
  `g section lap completed from to` = `updateRoute` over the way from-to, twice: through a gate forward and back (every gate in turn): `route.forward.*`, `route.back.*`;
  `a place` = `associateRoute`: `route.associated` and the state after it; `s section local ahead choice` = `sampleRoute`: `route.sampled` (-1 = the web throws, the route ends), `route.sampleHash`;
  `c section aside` = `clearResetPose` for the section's checkpoint, moved `aside` metres to the right (0 first, then a place that is often in a wall): `reset[0..1].hash` over position, forward, up.
- `solo` has a second race `<track>.gates` that crosses every gate of the route, so drives in every section to which a gate leads (42066 of 42428; before, 16790). A gate counts as reached in its next section, at the finish, into a
  warp with the teleport (some are over in the tick in which they begin), or one section further on where the next is too short to end a tick in (nymph_I03 34, forest_I05_rvs 30). Behind a wall the kart starts less than a tick away or above it.
  Where one reset follows the other because the section's first frame hangs over a pit (moonhill_P01, ice_P01, forest_F01) this race alone moves the kart in the reset's third phase too, in which it drives.
- `covered` was wrong for desert_I03__crz, facelift_desert_I03__crz and facelift_desert_I12: only the middle of each triangle was tried, and a strip of that road looks out. The plan now tries points all over a road and goes to an open one. The two
  roads of beach_R05 do lie under the static road everywhere (0.05 to 0.52 m); there the kart is put between the two, which no race does, and they count as reached that way.

## Later additions
- `--content <client's packs>`: the karts of `surfaces`, `recorded` and `multi` are the client's own, three per track in the order of their numbers, so that all 2419 drive somewhere; the kart's part of the scene file is `physicsKart` (level 7) or
  `physicsKart4` (level 4) of the pack itself, not one of ours.
- `multi` has a second race `<track>.endless` at speed level 4 (rooms of endless boosters), and `recorded` runs at level 4 on every other track. The third, `<track>.items`, now runs on the 267 tracks of the web's item catalogue
  (`tools/item-tracks.ts`) and loads them as an item room does (`itemMap` in the scenario, `itemGame` in `loadHeadTrack`); before, it was on a seventh of all tracks, loaded for a speed race.
- Mode `surfaces` (`tools/trace-surfaces.ts`; scripts and columns of `solo`, the C++ side runs it as `solo`): the kart is put on every kind of road the track has, a kind being a pair of surface and rail names other than two empty ones, first
  from a stand, then with speed; it counts as reached when the wheels name it (`wheels.roadDescriptor`, the road under the first wheel), at any moment of a tick: a strong jump throws the kart away within one. `coverage`: `surfaces` = the names, in the order of the numbers in `reached`;
  `under` = no point of it is open, another road lies on it; `walls` = steeper than a wheel's ray takes (normal.y < 0.65), so without effect; `deep` = below y -5, where both sides reset a kart before its wheels are asked. Forward is held from 0.5 to 6.9 s before GO, which no other mode does.
- `surfaces` also slides sideways on every kind of road before the forward key is pressed (the one way into the spin of `slip`), and brings the kart to every moving obstacle that has triangles, four times: driven into, waited for on its place (6.5 s under a
  press), from its side, dropped on. An obstacle counts as met when a wheel's ray or the kart's box meets one of its triangles, a press when the kart is squeezed. An obstacle that no kart could meet at this moment is put off up to 60 times. `coverage`:
  `reached.obstacle` = their numbers in `obstacleAnimators`; `pressed` = ticks in which one squeezed the kart; `crowded` = behind eight others in reach at every moment, the web takes no more than eight; `buried` = always below the road, or below y -5, where a kart is reset.
  Like `.gates` this race alone may move the kart in the third phase of a reset: over a pit one reset follows the other.
- `tests/tracks/lines.py`: which lines of the engine no stored run executes.

## Later additions
- Mode `room` (`tools/trace-room.ts` around `trace-multi.ts`; per track `<track>.room`, one race of three; and `rooms`: every race of `items` and `kinds` once more): what the client shows and hears of a race of several. Columns: those of the
  race, then `shown.*`, `shown.track.*`, `shown.sound.*` as in `player` (KcState and its two neighbours, `resetVisible` too), `race.*` = KcRaceState, `kc_race_distance64`, the lap times, and a digest each of the packets and the pictures of giants.
  The web's side takes each from the getter its own pictures, gauges and sounds use (`tools/shown-columns.ts`, shared with `player`).
  `shown.boosterSlots` counts slots with 6 or 14: in an item race the web's slot holds the item.
- Three more script lines in these races: `s` (the first one) = write these columns; `y held` = the keys of the frame through `kc_race_keys` (KcKey, instead of ordered edges); `q kart` = `kc_city_kart` with that kart's part, `<kart>.part` beside the script.
- `x message` = the web itself gave up the race in this frame; `kc_fault` must say the same, and there is no row. `room.over-the-corner` drives over the corner before the start gate of tomb_F01 until that happens.
- Mode `lines` (`tools/trace-lines.ts`, every track): the line of a story driver whose chapter gives him none, for one lap and for the track's own, in the lanes 0, 1, 2, 5: points, distances, finish, or the words with which the web refuses
  (23 tracks); lane 0 through `kc_rival_add` and `kc_last_error` too.
- `player`: `shown.boosterSlots` as above, otherwise unchanged.
- `tests/plugin/run.sh` (`hard.cpp`): damaged scene files and calls that do not fit the race, each try in a process of its own.
