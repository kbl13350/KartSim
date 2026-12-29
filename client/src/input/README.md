# Input pipeline

`driving-input.ts` combines action edges into the physics snapshot. The four
classes that used to live in `multiplayer.js` now have readable implementations:

| Release class | Handwritten source | Role |
| --- | --- | --- |
| `jl0` | `GameplayInputQueue` in `gameplay-input-queue.ts` | Window keyboard and touch edge queue |
| `Xl0` | `AutoForwardAssist` in `auto-forward.ts` | Touch forward latch |
| `Zl0` | `NitroSeamlessQueue` in `nitro-seamless.ts` | Short manual nitro buffer |
| `Ql0` | `GamepadEdgePoller` in `gamepad-edges.ts` | Gamepad press and release edges |

Adjacent tests extract the matching classes from the immutable
`recovered/formatted/index.js` and compare state transitions, callbacks and
edge cases. The queue and gamepad reader accept the current key mapping and
gamepad helpers as constructor dependencies so they can be wired without a
cycle into generated world data.

`action-bindings.ts` contains the 22 configurable action slots, default keys,
browser scan code lookup, and keyboard action resolution. `gamepad-controls.ts`
reads connected controllers and converts buttons and axes into the control IDs
used by `GamepadEdgePoller`. The mapping tests compare every browser scan code,
all binding slots, remapped keys, and analog thresholds with the release.

For steering, drift, throttle and brake, the queue tracks physical keys so releasing one
binding leaves its alternate held. A fresh press of the same drift key recovers
a missing release. When a browser omits the physical code, settings and driving
share a fallback for arrows and the left/right Shift locations. A shifted
steering press can also supply a missing Shift press when both Shift keys
are bound to drift. `keyboard-drift.test.ts` exercises these cases without
requiring the recovered release.

Keyboard and touch share one logical hold in the queue. The player accumulator
keeps a separate gamepad hold, so only the last release reaches the vehicle.
Gamepad snapshots have no event order. A stick crossing centre releases the old
direction first. When a key and a pad exchange the same action, the new holder
takes over before the previous holder releases. Ordered keyboard and touch
events still run in their original sequence.

When a whole steering and Shift chord falls between physics updates and ends
with the steering centred, player mode omits the empty start request. It keeps
the stop requests, press metadata and existing vehicle decay. Tapping Shift
while steering still sends both commands. These sampling rules are covered in
`continuous-input.test.ts` separately from the CN per-event traces below.

`item-input.ts` serves item races (道具赛). `ItemInputRouter` takes the use,
reorder and secondary-item transitions (Ctrl, Alt, Z) out of the drained batch
before it reaches `DrivingInputAccumulator`, so they never spend or reorder
nitro slots, and turns them into item commands: use press, use release (or
cancel when input is dropped), swap and change. Left and right presses are
also reported as escape presses for a water bubble, and every arrow press is
reported by its physical key (`up`, `down`, `left`, `right`) to the sink's
optional `direction` hook, which the session passes to
`itemEffects.directionPress` for the talisman QTE. The multiplayer session
update routes the commands to the local race owner's `items` handler.

Item race reverses use the accumulator's two released hooks:
`setSteeringInverted` swaps left and right in the snapshot and
`setForwardReverseSwap` swaps the two pedals; the multiplayer session sets
both every frame from the physics item effects. The accumulator reports
the raw keys, so the session passes each reported effect
through `itemReverseDrivingEffect`: with the pedals swapped the back key
becomes `forward-down` / `forward-up` (the drift-exit and escape boosts and
the boost release follow the pedal that drives forward), and with inverted
steering `drift-start` turns toward the side the kart actually steers.
Neither hook is set outside item races.

The router tracks which sources (`keyboard:<code>`, `touch:<action>`) hold
the use key. A second down from a source that is still held means its keyup
was lost, so the router cancels the stale hold and starts a fresh press. A
keyboard edge also ends touch holds and a touch edge ends keyboard holds,
because the queue passes one kind's edges only while the other kind holds
nothing. During item
races the session also calls `cancelAll()` on window `blur` and when the page
is hidden (`watchRaceSessionFocusLoss` in
`src/multiplayer/race-session-lifecycle.ts`). The next drain is then
`cancelled`, which cancels the router and the driving input. Speed races and
time attack keep the released behaviour: a lost keyup there lasts only until
that key is pressed again.

## Repeated quick pulls (连续快拉)

The two ordinary CN p3553 input handlers at RVAs `0x44e5fd0` and `0x4a4bbc0`
request a drift on a new steering press while Shift is down, as well as on
Shift down while steering. Releasing a direction restores the other held
direction and sends a stop. Held keys alone and OS repeats do not retrigger.
`vehicle-commands.ts` checks `driftDecay` on each request. With a 0.2 s
trigger and 2 ms steps the first eligible step in the test is at 602 ms.
There is no pending restart when a press arrives too early.

`quick-pull-cn.json` records seven sequences observed at both handlers in
the executable identified in [the physics notes](../physics/README.md).
Each row gives the action, down flag, raw steering, left, right, raw Shift,
derived Shift and command. `quick-pull.test.ts` also drives the real vehicle
through three turns and an early request.

AI training and `kart-ai-live-trajectory-v1` playback use `ai-v1` to preserve
one request per Shift hold. `tests/input-parity.test.mjs` compares that mode
with the archived web release. Live single and multiplayer driving use
`player` by default.

### Time of input and same-side recovery

In a live race, the web stages split catch-up time at timestamped keyboard
and touch edges. Events in one millisecond retain their original order. A
polled gamepad is sampled only at the end of the frame. Unity delivers device
events to the first 16 ms tick whose end includes their timestamp. The timer
gate above is unchanged. See `driving-timing.test.ts` and
`kart-client/tests/KeyboardDriftCheck.cs` for the 608 ms and 496 ms cases.

`repeatedCountersteer` is a KartSim player assist. With throttle and Shift
held, the second and subsequent same-side pulls can start with appreciable
yaw left over from the last recovery. During the four-key overlap, after
the trigger impulse, `steering-tires.ts` estimates how far the current
yaw rate would turn the kart over the remaining decay time. It samples
neutral steering when that would carry the nose past its direction of
travel. The physical key state, drift commands and velocity stay intact.
The original CN client can overshoot with the same fixed key durations.
The assist is mirrored in `kart-native/src/env.cpp` and `driving_tires.cpp`.
