// The C interface between the Unity client and the C++ driving physics (KartSim/kart-native/src).
// One handle is one race: a solo race (kc_reset, kc_step) or, after kc_race_begin, this player's part of a multiplayer
// race (kc_race_*, kc_item_*; at the end of this file). Positions and directions are in the game's own frame
// (right-handed, y up); the C# side mirrors them into Unity's. Only where a comment says "wire" they are as in the
// motion frames: wire (x, y, z) = game (x, -z, y).
// A call that does not fit the race (no race of several, no such driver, no city ...) does nothing and answers 0 or a struct
// of zeros. Pointers have to be good. Nothing is thrown out of here and nothing ends the process: see kc_fault.
#pragma once
#include <stdint.h>

#if defined(_WIN32)
#define KC_API extern "C" __declspec(dllexport)
#else
#define KC_API extern "C" __attribute__((visibility("default")))
#endif

enum KcKey : uint32_t {
  KC_FORWARD = 1, KC_REVERSE = 2, KC_LEFT = 4, KC_RIGHT = 8, KC_DRIFT = 16, KC_BOOST = 32, KC_EXCEED = 64,
  KC_SWAP = 128,  // Alt, swaps the two boosters
  KC_AI_V1 = 1u << 31,  // kc_step only: legacy AI v1 key masks from a development replay
};

/** Everything the client draws. Only 4-byte fields, so the layout is the same on every platform. */
struct KcState {
  float position[3], right[3], up[3], forward[3], velocity[3], visualScale[3];
  float wheelCompression[4];
  float steering, motorcyclePresentation, speedKmh, forwardSpeed;
  float gaugeRatio, instantGaugeRatio, boostRemainingMs;
  float wheelNormal[3], eventScaleSecondary[3], reverseScalar;
  float lapDistance, lapLength;
  int32_t boosterSlots, slotCapacity, physicsState, dualBoosterState, dualBoosterMode, motionMode;
  int32_t grounded, drifting, exceedActive, mrContact, hwContact, motorcycleType, wallHit;
  int32_t lap, laps, lapsDone, section, done, rescues;
  int32_t raceMs, finishMs;
  // For the original's tachometers (the desktop interface). Ages are in ms, -1 when it has not happened.
  float chargeSpeedKmh, wallSpeedKmh, instantUsableRatio;
  int32_t wallCooldownMs, wallAgeMs, refillAgeMs, refilling, speedGauge;
  int32_t chargerCount, chargerCapacity, chargerActive, chargerLeftMs, chargerLastsMs, crashes, boosters;
  // For the rider's motions. The two counters go up once per tick that landed or hit something, so that no single tick
  // is lost between two drawn frames; they begin at 0 with kc_create, kc_reset and kc_race_begin.
  int32_t landingSequence, collisionSequence;
  float collisionStrength;      // of the last hit, until the next
  int32_t visualScaleMode;
  float tireTransient;
  // For the gauges: how often the drift gauge filled a booster (also with no free slot), a collision kept the drift charge
  // of the running drift (once per tick), and a normal booster began. They begin at 0 like landingSequence.
  int32_t gaugeFullSequence, gaugePreserveSequence, normalBoosterSequence;
  int32_t boosterUnlimited;     // the infinite booster channels: a full gauge needs no amount (vehicleBoosterUnlimited)
  // For what a kart shows: a wheel stands on an obstacle or the kart is moved past the physics, so its tyres leave no marks;
  // and how often it hit a wall hard enough for sparks (consumeVehicleCrashEffectRequest), from 0 like landingSequence.
  int32_t skidBlocked, crashSequence;
  // The three visible speed slots in use order (-1 empty, 6 ordinary, 14 team).
  // Only slots converted during the current team gauge window flash.
  int32_t speedSlots[3], speedSlotDisabledMask, teamSlotsLeftMs;
};

KC_API int32_t kc_state_size();
/** Loads a scene file (.kns). Returns null and leaves a message in kc_last_error() when it cannot be used. */
KC_API void* kc_create(const char* scenePathUtf8);
/** The same from the bytes of a scene file. */
KC_API void* kc_create_from(const uint8_t* scene, int32_t size);
KC_API void kc_destroy(void* race);
KC_API const char* kc_last_error();
/**
 * Why the race has stopped, in the web client's words (UTF-8, valid until the next race begins), or null while it runs. Where
 * the web's physics throws (tomb_F01: some ways over the corner before the start gate), its loop ends for good; here this
 * race then stands: ticks, keys and items do nothing any more, the states say how it stood when it broke off, in the middle
 * of a tick. To be asked after every tick, before the states. kc_reset, kc_start and kc_race_begin begin a new race.
 */
KC_API const char* kc_fault(void* race);
/** A new solo race: the countdown has run (the kart stands on its wheels), the race clock is at GO. */
KC_API void kc_reset(void* race);
/** For the next solo start only (kc_reset / kc_start). 1: legacy key recordings, 2: current (default).
    Returns 0 for unknown versions, leaving the previous choice intact. Multiplayer always uses current physics. */
KC_API int32_t kc_set_physics_version(void* race, int32_t version);
/** Where the track's scene stands at GO, in ms; 7000 (default) is the web client's. For the next kc_reset or kc_race_begin. */
KC_API void kc_set_scene_phase(void* race, int32_t ms);
/**
 * Where the camera of this frame looks: its right, up and back (against the view) in the game's axes, 9 floats. To be called
 * once in every frame after the camera has been placed: some collision turns to it (the sparks on tomb_I11).
 */
KC_API void kc_set_camera(void* race, const float* axes);
/** The kart arms its dual booster by itself (default) or waits for a booster key tap. Takes effect at the next kc_reset. */
KC_API void kc_set_auto_dual_boost(void* race, int32_t on);
/**
 * kc_reset with the keys of the countdown, to be called at GO: only so do the start boost, which begins with a press up to
 * 100 ms before GO, and forward pressed over a held drift key, which takes that boost away, count as in the web client.
 * `held`: `count` pairs of ms before GO and the keys held from then on (KcKey), oldest first; the last ones stay held for
 * the first kc_step. Everything a race was given since kc_reset has to be given again.
 */
KC_API void kc_start(void* race, const int32_t* held, int32_t count);
/** Forward was already held long before GO: the key counts as pressed, without the start boost. */
KC_API void kc_hold_forward_before_go(void* race);
/** One tick (kc_tick_ms) with these keys held. After the finish (done 1) the kart rolls on without a driver. */
KC_API void kc_step(void* race, uint32_t keys);
/** One player tick with the intermediate held masks in chronological order, followed by keys.
    A change within a single mask releases old buttons before pressing new ones. */
KC_API void kc_step_inputs(void* race, uint32_t keys, const uint32_t* changes, int32_t count);
/** The reset key, which a solo race takes with the next kc_step: the kart blinks, stands on the track at the current section
    after 500 ms and drives after 1000. Nothing happens while a reset runs. The game asks for one by itself where the web
    does (falling, stuck, a rail's end). */
KC_API void kc_rescue(void* race);
KC_API void kc_get_state(void* race, KcState* out);
KC_API float kc_tick_ms(void* race);
/** Finished laps in milliseconds; returns how many were written. */
KC_API int32_t kc_lap_times(void* race, int32_t* out, int32_t capacity);
/** The best finished lap in milliseconds as the web shows it, the first one from the line and not from GO; 0 before one is finished. */
KC_API int32_t kc_best_lap(void* race);
/** One tick driven by ordered key events (action, down pairs). Development check against recorded runs. */
KC_API void kc_step_events(void* race, const int32_t* actionDownPairs, int32_t count);
KC_API void kc_get_position64(void* race, double* xyz);

// 极速方程: 19 drivers in the solo race, the player's energy and hits (formula.h).
typedef struct KcFormulaNpc { float position[3], right[3], up[3], forward[3]; float speedKmh; int32_t boosting, stunned; } KcFormulaNpc;
typedef struct KcFormulaState {
  float energy;             // 1: the boost can be used
  int32_t boosting, inPit, hits;
  int32_t leftMs;           // until the race ends for all, from the first across the line on; before that -1
  int32_t over;             // the standings are the last ones
} KcFormulaState;
/** Before kc_reset's race, which it begins anew: every later one has the drivers too. `tunings`: speed, acceleration, shortest and
    longest pause (s) of each driver, for every rank of the player [20][19][4]; `pits`: 9 numbers per triangle. 0: kc_last_error. */
KC_API int32_t kc_formula_begin(void* race, int32_t round, const double* tunings, const double* pits, int32_t pitCount);
/** The drivers go. */
KC_API void kc_formula_end(void* race);
/** Uses the full energy; 0 when it cannot be used now. */
KC_API int32_t kc_formula_activate(void* race);
/** Zeros without drivers. `npcs`: the 19 drivers; `ids`, `finishedMs`: the 20 in the order of the race, 0 is the player and 1..19 are the drivers; -1: still under way. */
KC_API void kc_formula_state(void* race, KcFormulaState* out, KcFormulaNpc* npcs, int32_t* ids, int32_t* finishedMs);

// ---- the rider school, the story and 挑战赛: a solo race with a task ----
/** All 0: an ordinary race. slotCapacity: 1 or 2. laps 0: the course's own. itemBoosterFactor 0: the scene's own. */
struct KcMission { int32_t items, slotCapacity; float itemBoosterFactor; int32_t itemBoosterBonusMs, laps, failsOffCourse; };
/** Taken by the next kc_reset; null: an ordinary race again. With items the kc_item_* functions work for this race. */
KC_API void kc_mission(void* race, const KcMission* mission);
/**
 * A tick in three parts, in place of kc_step, for what the web does between them: begin takes the keys (then the item
 * controller's turn), run drives (then the course's rules, with what kc_mission_entered tells), end counts the laps.
 */
KC_API void kc_mission_begin(void* race, uint32_t keys);
/** Begin one mission tick with the same player input as kc_step_inputs. */
KC_API void kc_mission_inputs(void* race, uint32_t keys, const uint32_t* changes, int32_t count);
KC_API void kc_mission_run(void* race);
KC_API void kc_mission_end(void* race);
/** Ends the race here, before the finish line; 0 when it does not run. */
KC_API int32_t kc_mission_finish(void* race, int32_t failed);
/** 0 not ended before the finish line, 1 cleared, 2 failed (also by leaving the course with failsOffCourse). */
KC_API int32_t kc_mission_result(void* race);
/** The race puts the kart back, not the player. */
KC_API int32_t kc_mission_reset(void* race);
/** A section with a surface that the kart came onto in this tick; resetting: while it was put back. */
struct KcEntered { int32_t section, lap, resetting; };
KC_API int32_t kc_mission_entered(void* race, KcEntered* out, int32_t capacity);
/** Resets lead from now on to where this one of kc_mission_entered was entered; -1: to the first section. */
KC_API void kc_mission_checkpoint(void* race, int32_t entered);
KC_API int32_t kc_first_section(void* race);
/** The name in the track's file, "" for most; null: no such section. Valid until the next call. */
KC_API const char* kc_section_surface(void* race, int32_t section);

/** One of a story's drivers, who follow a line and touch nothing; the race's frame, in double. */
struct KcRival { double position[3], right[3], up[3], forward[3]; double distance, finishMs; /* -1 under way */ };
KC_API void kc_rivals_clear(void* race);
/** The next driver, on this line of points or, without one or where it misses the finish, on the course's middle beside the others.
    0: the web finds no way for it either (kc_last_error); so on all courses that do not close, and on those of the arenas. */
KC_API int32_t kc_rival_add(void* race, const float* points, int32_t count, double speed, double accel, int32_t laps);
KC_API void kc_rival_reset(void* race, int32_t which);
/** It stands and has to pick up speed again. */
KC_API void kc_rival_halt(void* race, int32_t which);
/** Drives on for so many ms with a factor on its speed; elapsedMs is the race's time after them. */
KC_API void kc_rival_advance(void* race, int32_t which, double ms, double factor, double elapsedMs);
KC_API void kc_rival_state(void* race, int32_t which, KcRival* out);
/** Its line so many metres ahead of it. */
KC_API void kc_rival_ahead(void* race, int32_t which, double metres, double* point);

/** How full the team gauge of a race of one's own is, 0..1; the scene says whether it has one. */
KC_API float kc_solo_team_gauge(void* race);
/** The place on the start line from the next kc_reset on, 0 (the middle, as without this call) to 8. */
KC_API void kc_set_start_slot(void* race, int32_t slot);
/** The way of a recorded kart along the route (GhostRouteProgress), `which` 0-19: put down where it starts, then moved
    straight from point to point (the game's frame). The answer is how far it is, as KcState::lapDistance. A way that the
    web gives up on stops the whole race there and here (kc_fault). */
KC_API void kc_follow_begin(void* race, int32_t which, const float* point);
/** The lap that a followed kart is in. */
KC_API int32_t kc_follow_lap(void* race, int32_t which);
KC_API float kc_follow(void* race, int32_t which, const float* point);

/** What a track does to the kart, solo and in a multiplayer race: warps, events, traps, and the reset. Of the last tick. */
struct KcTrackState {
  int32_t warpPhase;            // 0 none; 1 kart blinks, 2 the warp's own camera, 3 the same, 4 back on the track; 6 at once ("fairy")
  int32_t warpAgeMs;            // since the warp began, -1 without one: bars 0-375 closing, 4000-4375 opening; blinking to 500
  int32_t warpFairy;            // 1: phase 6
  float warpFov;                // phase 6: factor on the field of view; else 1
  int32_t teleports;            // jumps so far (both kinds): show the kart where it is, without a way between
  int32_t events, lastEvent, lastEventAgeMs;  // event effects started so far; the last one's number in the scene file's EVNT, -1
  int32_t traps, lastTrap;      // traps that caught the kart so far; the last one's number in the scene file's TRAP, -1
  int32_t trapLeftMs, knockbackLeftMs;        // 0 not running; more in kc_item_state and kc_item_events
  int32_t resetPhase, resetAgeMs, resetVisible;  // as in KcRaceState
};
KC_API void kc_track_state(void* race, KcTrackState* out);

/** What the kart is heard doing in the last tick. */
struct KcSoundState {
  double speed;            // m/s, of the whole velocity
  float crash;             // strength of its collisions, 0 none
  float scrape;            // gain of a collision that turns it (steeringCollisionAudioGain), 0 none
  int32_t landed;
  float landing;           // strength of the shock (landingShockAudioStrength)
  int32_t road;            // the number of the road under it for kc_road_sound, -1 none
  int32_t animationState;  // of its transform animation: 1 it opens
  int32_t chargesBySpeed;  // only such a kart is heard opening
  int32_t events;          // RaceEvent bits of the last tick
  int32_t backwards;       // 1: it faces and drives back down the course (drivingWrongWay), -1: it is not racing
};
KC_API void kc_sound_state(void* race, KcSoundState* out);
/** The name of a road's sound (UTF-8, "" for none); valid until the next call. */
KC_API const char* kc_road_sound(void* race, int32_t road);

// ---- a multiplayer race: client/src/multiplayer/local-race-runtime.ts, race-session-update.ts and what they call ----
//
// Clocks: `nowMs` is any clock of the client in milliseconds (below 2^53, never backwards, above 6000), the start and end
// times the service gives must be mapped onto it first. The ticks are the client's: one round of the calls below every
// kc_tick_ms (16), nowMs growing by as much. All times that come back in 4 bytes are milliseconds since the start
// ("race time", negative before it) unless said otherwise.
//
// One tick, in the web client's order:
//   kc_race_schedule / kc_race_end      when the room's snapshot brought new times
//   kc_team_gauge                       team-gauge messages since the last tick
//   kc_race_keys                        the keys (or kc_race_key_events), every tick; the reset key: kc_rescue
//   kc_race_peers, kc_race_scales       the others' predicted bodies and what follows from their places
//   kc_item_*                           what the item controller does this tick (its update(), item-race-controller.ts)
//   kc_race_step                        the physics
//   kc_race_state, kc_race_network      what happened, and the frame to send when a 64 ms beat has begun
// kc_get_state, kc_lap_times and kc_tick_ms go on working (raceMs before GO is negative, done is 1 after the own finish,
// rescues counts the resets). kc_reset, kc_step and kc_step_events end the multiplayer race.
//
// The track's scene stands in a tick at max(0, 7000 + raceMs) ms (kc_set_scene_phase), raceMs = nowMs - startAt, as in
// the solo race: before GO, after the finish, and at 0 while there is no start time. (The web starts it at each client's
// own first frame, so its clients do not agree.)

struct KcRaceOptions {
  int32_t slot;                 // start place 0-7 (race.startSlots), in a brawl 0-49
  int32_t items;                // 1: item race
  int32_t team;                 // 1: team race
  int32_t speed;                // the room's speed level; 4 (infinite boosters) turns every booster into a team booster in a team race
  int32_t adjustFramerate;      // checkClientFramerate && channel.adjustCollision (see kc_race_framerate); 0 when unknown
  float itemBoosterFactor;      // items: overrides the kart file's item booster factor when > 0
  int32_t itemBoosterBonusMs;   // items: a flying pet of tune group 204: 250, else 0
  int32_t autoDualBoost;        // the player's setting "自动双重加速". The web does not ask for it here: always 1 there
  int32_t mode;                 // KcRaceMode
};
/** What the room's game changes in the race itself (library.js vI). */
enum KcRaceMode : int32_t {
  KC_MODE_ORDINARY = 0,         // also items, rp, duo, tier
  KC_MODE_GRIP = 1, KC_MODE_SHADOW = 2, KC_MODE_GIANT = 3,
  KC_MODE_RUNNER = 4, KC_MODE_BLOCKER = 5,          // roadblock: the one who is chased, and the others
  KC_MODE_BRAWL = 6, KC_MODE_BRAVE = 7, KC_MODE_FLAG = 8, KC_MODE_DEATHMATCH = 9, KC_MODE_CITY = 10,
};

/** What the race needs of any racer's kart, from its kart file: remote-fleet's remoteParameters and the slipstream's numbers. */
struct KcKartParameters { float mass, halfWidth, halfLength, draftTickMs, draftFactor; };

/** Another racer's kart for this tick: RemoteFleet.forEachCollisionBody. All in the wire frame. */
struct KcPeer {
  int32_t slot;                 // race slot; hand them over in any order, they are taken by slot
  float position[3], rotation[9], velocity[3], angularVelocity[3];  // rotation: the predictor's matrix, row by row
  float mass, halfWidth, halfLength, scaleX, scaleY;                // KcKartParameters, and the frame's collision scales
  float collisionScale;         // RacePeerCadence.collisionScale; 1 without a mesh of direct links
};

struct KcRaceState {
  int32_t phase;                // 0 no start time yet, 1 countdown, 2 racing, 3 coasting after the finish or race over, 5 results
  int32_t countdownStep;        // 0 before, 1 prepare, 2 "3", 3 "2", 4 "1"
  int32_t events;               // KcRaceEvent bits of the last kc_race_step
  int32_t raceMs;               // the race clock; stands at the finish or the forced end; 0 without a start time
  int32_t finished, finishMs;   // the own finish (natural-finish) to report; finishMs also stands after a forced end
  int32_t lap, laps;
  float distance;               // race progress; kc_race_distance64 for the wire
  int32_t resetPhase;           // 0 none, 1 waiting (500 ms), 2 on the track, held (500 ms), 3 driving, without collisions (1000 ms)
  int32_t resetVisible;         // 0 in the dark half of the blinking after a reset
  int32_t suspended;            // any reset phase: no items, no hits (the web's own slipstream only stops in phase 1 and 2)
  int32_t startBoosted;         // perfectStart of the finish report
  int32_t boosterCount;         // boosterCount of the finish report
  int32_t bestLapMs, lapStartMs;
  float teamGauge;              // 0..1, moving toward the target
  int32_t teamSlotsLeftMs;      // converted slots are still locked for so long
  int32_t teamGaugeFullAgeMs;   // since the last fill, -1 never
  int32_t resetAgeMs;           // since the reset began, -1 without one
  int32_t kartHits;             // bit per race slot: karts hit in the last step
  float kartHitStrength;
};
enum KcRaceEvent : int32_t {
  KC_EVENT_PREPARE = 1, KC_EVENT_THREE = 2, KC_EVENT_TWO = 4, KC_EVENT_ONE = 8, KC_EVENT_GO = 16, KC_EVENT_LAP = 32,
  KC_EVENT_FINAL_LAP = 64, KC_EVENT_FINISH = 128, KC_EVENT_FORCED_FINISH = 256,
  KC_EVENT_FINISH_SIGNAL = 512,       // somebody finished: the 10 seconds run
  KC_EVENT_RACE_OVER = 1024, KC_EVENT_RESULTS = 2048,
  KC_EVENT_RESET = 4096,              // a reset began (its sound)
  KC_EVENT_GAUGE_FULL = 8192,         // the drift gauge filled a slot
  KC_EVENT_TEAM_GAUGE_FULL = 16384,
  KC_EVENT_SLOTS_SWAPPED = 32768,     // Alt swapped the boosters (its sound)
  KC_EVENT_RESET_REFUSED = 65536,     // the runner of a roadblock race asked for a reset
};

/** giant-kart-effect.ts, of the own kart or of another racer's. */
struct KcGiantState {
  int32_t main, extra;          // 0-4 big cells, 0-2 small ones
  int32_t frozen, flattened;
  float mainScale[3], cameraScale[3];
  float visualScale[3];         // of the drawn body: the size and the squash together
};
struct KcGiantVisual {
  int32_t kind;                 // 0 pressed, 1 burst back to the first size, 2 another size, 3 a cell more (cells)
  int32_t cells;
  int32_t raceMs;
};

/** The numbers of a motion frame (payload.ts KinematicMotionSample), in the wire frame and rounded as on the wire. */
struct KcNetwork {
  float position[3], rotation[4], velocity[3], angularVelocity[3], force[3], torque[3];  // rotation: w x y z
  float forwardSpeed, rawSteer, tireTransient, collisionStrength;
  int32_t boosterState, visualScaleMode, landingSequence, collisionSequence;
  int32_t frontLamp, rearLamp, motorcycle, instantAcceleration;
  int32_t lap, finished;        // finished: finishElapsedMs is part of the frame
  uint32_t finishElapsedMs;
  int32_t resetting;            // resetStartedAt is part of the frame
  uint32_t resetStartedAt;      // low 32 bits of the client's clock (nowMs) when it began; map it like the frame's tick, and keep
                                // it within 2000 ms before that tick (rounding!): the web client drops a frame beyond that
  int32_t collisionActive;
  float collisionScaleX, collisionScaleY;
  int32_t physicsState, dualMode, dualBoosterState, dualTeam, chargerActive;
  float displaySpeedKmh, dualReadyRemainingMs;
  int32_t motionMode;
  float visualScale[3];
};

/** Reads them from a kart's driving data: a whole scene file or only its kart part (physicsKart). 0: not usable. */
KC_API int32_t kc_kart_parameters(const uint8_t* bytes, int32_t size, KcKartParameters* out);
/** remote-motion.ts restoreRotation(): the matrix of a frame's quaternion (w x y z), as the predictor starts from it. */
KC_API void kc_rotation_of(const float* wxyz, float* rotation9);

/** Starts this player's part of a multiplayer race: on its start place, unable to move. 0 and kc_last_error on bad options.
    A scene file without the kart's MULT block (tools/dump-scene.ts) still works: then the box, mass and collision balance are
    the plain ones (own box, own mass, 1) and an item race needs itemBoosterFactor. */
KC_API int32_t kc_race_begin(void* race, const KcRaceOptions* options);
/** The places of a flag or deathmatch race (eight, by slot) or both start lines of a brave race (red, blue), six numbers each:
    position and forward in the game's frame, as the service or the track gives them. Taken by the next kc_race_begin. */
KC_API void kc_race_starts(void* race, const double* frames, int32_t count);
/** Where a kart of a start place stands (raceStartPosition), after kc_race_begin; for standing the others there. */
KC_API int32_t kc_race_start_pose(void* race, int32_t slot, float* position, float* right, float* up, float* forward);
/** The track's own ray (track.rayQuery): from origin along movement, in the game's frame. 1 and the hit, or 0. Changes nothing. */
KC_API int32_t kc_ray(void* race, const float* origin, const float* movement, int32_t includeWalls, float* point, float* normal);
/** Track.sampleRoute of the own kart, `metres` ahead: the point and, unless null, the road's direction and up, in the game's frame. 0: not sampled. */
KC_API int32_t kc_route_ahead(void* race, float metres, float* point, float* direction, float* up);
/** race.startAt on the client's clock; once. The countdown runs in its last 6 seconds. */
KC_API int32_t kc_race_schedule(void* race, double startAtMs);
/** finishDeadline and raceOverAt on the client's clock, negative while unknown; resultsReady once the results are there. */
KC_API void kc_race_end(void* race, double finishDeadlineMs, double raceOverAtMs, int32_t resultsReady);
/** The keys held now. Release before press when several buttons changed in a sample.
    Call in every tick, even when nothing changed: reversed steering is read here. */
KC_API void kc_race_keys(void* race, double nowMs, uint32_t keys);
/** Same as kc_race_keys with the intermediate held masks, as in kc_step_inputs. Does not advance time. */
KC_API void kc_race_inputs(void* race, double nowMs, uint32_t keys, const uint32_t* changes, int32_t count);
/** The same with the ordered presses themselves: (action, down) pairs, actions as in kc_step_events. */
KC_API void kc_race_key_events(void* race, double nowMs, const int32_t* actionDownPairs, int32_t count);
/** Lets go of everything and stops drifting (the window lost the focus). */
KC_API void kc_race_cancel_keys(void* race);
/** The bodies to collide with in the next step, only of racers whose newest frame has collision.active; none: count 0. */
KC_API void kc_race_peers(void* race, const KcPeer* peers, int32_t count);
/** computeCatchupScales, SlipstreamBoost and chargerDurationScale (race-driving-scales.ts); chargerDuration <= 0 leaves it as it is.
    Outside phase 2 the web passes 1, 1, 1, 1. Returns 0 (nothing changed) for a value the web would refuse. */
KC_API int32_t kc_race_scales(void* race, float catchupDrag, float catchupSteering, float draftAcceleration, float chargerDuration);
/** A giant-state message of another racer: 0 when it does not follow the state that racer has (the web ends the race then). */
KC_API int32_t kc_giant_receive(void* race, int32_t slot, int32_t main, int32_t extra, int32_t status, double nowMs);
/** The visualScaleMode of every frame that arrived (GiantKartEffect.nativeFlattenMode). */
KC_API void kc_giant_flatten(void* race, int32_t slot, int32_t mode);
/** The own place is not the first one: the giant's extra force. */
KC_API void kc_giant_behind(void* race, int32_t behind);
/** The room is finished: all go back to their size in the next step. */
KC_API void kc_giant_over(void* race);
/** Slot -1: the own kart. */
KC_API int32_t kc_giant_state(void* race, int32_t slot, KcGiantState* out);
/** Takes the states to send, three numbers each (main, extra, status), and what is to be drawn. Both return how many. */
KC_API int32_t kc_giant_packets(void* race, int32_t* out, int32_t capacity);
KC_API int32_t kc_giant_visuals(void* race, int32_t slot, KcGiantVisual* out, int32_t capacity);
/** Deathmatch: the service's word on the own life; respawnSlot >= 0 begins a new one at that place. */
KC_API void kc_race_life(void* race, int32_t alive, int32_t ended, double fallY, int32_t respawnSlot);
/** Below the arena, and held there until the service gives a new life. */
KC_API int32_t kc_race_fallen(void* race);
/** Measured frames per second (client-framerate), read only with adjustFramerate. Default 60. */
KC_API void kc_race_framerate(void* race, float fps);
/** One tick. Returns 1 while the kart drives or coasts, 0 while it stands. */
KC_API int32_t kc_race_step(void* race, double nowMs);
KC_API void kc_race_state(void* race, double nowMs, KcRaceState* out);
KC_API double kc_race_distance64(void* race);
KC_API void kc_race_network(void* race, KcNetwork* out);
/** Drift charge for the team gauge since the last call (consumeMultiplayerTeamCharge); add it up (float) and send it every 100 ms. */
KC_API float kc_team_charge(void* race);
/** The team's gauge from the service, 0..1. At 1 the boosters in the slots become team boosters. Up to 64 values wait. */
KC_API void kc_team_gauge(void* race, float target);

// ---- items: driving/item-mode.ts and item-effects.ts ----
// The effects (not the slots and boosters) also work without items, solo and in a multiplayer speed race: the race itself
// starts them where a track's water mines and springs catch the kart (kc_track_state). kc_item_state, kc_item_running,
// kc_item_events and kc_item_presses answer for a solo race as well; left and right shorten a bubble there too.

/** Effects, by the names of item-effects.ts. */
enum KcItemKind : int32_t {
  KC_EFFECT_SPIN = 0, KC_EFFECT_TRAP = 1, KC_EFFECT_LAUNCH = 2, KC_EFFECT_REVERSE = 3, KC_EFFECT_SLOW = 4, KC_EFFECT_SHRINK = 5, KC_EFFECT_BARRIER = 6, KC_EFFECT_PULL = 7,
  KC_EFFECT_KNOCKBACK = 8, KC_EFFECT_HOLD = 9, KC_EFFECT_KINDS = 10,
};

/** ItemEffectOptions. Start from kc_item_options, which sets "not given" everywhere. */
struct KcItemOptions {
  int32_t elapsedMs;            // time already gone since the effect's own start
  int32_t source;               // reverse, slow, shrink: the item behind it, hold: its use; 0 none
  int32_t mode;                 // reverse: 0 left/right, 1 forward/back, 2 both
  int32_t quick;                // trap: the quick escape
  int32_t afterBoost;           // trap: its end opens the escape boost (default 1); 2: only for a kart with useExtendedAfterBoosterMore
  int32_t escapeImmunityMs;     // -1 not given
  int32_t escapeMinimumMs;      // trap: left and right shorten it to this; -1 not given, -2 they do not shorten it
  int32_t direction;            // spin, launch: 1, -1; 0 not given
  int32_t airMs;                // launch: -1 not given
  float turns, height;          // NaN not given
  float speed;                  // knockback: NaN not given
  float acceleration, maximumSpeed;  // pull: NaN not given
};

struct KcItemState {
  int32_t slots[3], slotCapacity;
  int32_t immune, canUseItem;
  int32_t escapeShieldLeftMs, escapeBoostLeftMs;
  int32_t leftMs[10];           // per KcItemKind; 0 not running
  int32_t steeringInverted, forwardBackSwapped;
  int32_t held;                 // stands still in a bubble, explosion, barricade or field
  int32_t physicsState;         // 1 start booster, 3 booster, 16 magnet ...
  int32_t hasCameraBasis;       // the camera keeps this direction while the kart spins or flips
  float cameraRight[3], cameraForward[3], cameraUp[3];
};

struct KcItemEvent {
  int32_t kind;
  int32_t phase;                // 0 start, 1 end
  int32_t atMs;                 // race time
  int32_t reason;               // of an end: 1 expired, 2 escaped, 3 cleared, 4 replaced, 5 cancelled, 6 arrived, 7 target-lost
};
struct KcItemPress { int32_t direction; /* 0 left, 1 right, 2 up, 3 down */ int32_t atMs; };

// ---- 卡丁城 (client/src/city): a multiplayer race of kind KC_MODE_CITY that nobody ever finishes ----
//
// Design coordinates: x east, z south, y up; in the game's frame they lie at (x + offsetX, y, z - offsetZ). A pose is
// x, y, z and the heading in degrees, 0 north, clockwise. kc_rescue, water and a fall lead to the nearest road (event Reset).
/** After kc_race_begin, before the first step. `roads`: x, z, y, tangent x, z of every sample of the roads (roadSamplePoints);
    `kerbs`: the numbers of the triangles that only the wheels meet, not the kart's box. */
KC_API void kc_city_map(void* race, double offsetX, double offsetZ, double seaLevel, const double* roads, int32_t roadCount, const int32_t* kerbs, int32_t kerbCount);
/** Puts the kart onto the ground of a pose, as after a countdown. */
KC_API void kc_city_teleport(void* race, const double* pose);
/** The kart's own pose; `respawn` 1: where the last reset has put it, which the node wants to know. */
KC_API void kc_city_pose(void* race, double* pose, int32_t respawn);
/** The motion lock of the race: no drive, brakes on. A teleport and the start take it away again. */
KC_API void kc_city_lock(void* race, int32_t locked);
/** 1: a reset leads no farther than 140 m, beyond that comes the event ResetRefused. */
KC_API void kc_city_tank(void* race, int32_t empty);
/** The kart lets go of everything (hardCancelControls); the held keys stay held. */
KC_API void kc_city_release(void* race);
/** Another kart, given as the part of a scene file that is the kart's; a teleport has to follow. 0: kc_last_error. */
KC_API int32_t kc_city_kart(void* race, const uint8_t* part, int32_t size);
/** The walkable ground under a point of the game's frame, nearest to hintY; 0: none. */
KC_API int32_t kc_city_ground(void* race, double x, double z, double hintY, double* y);
/** A step of a rider on foot: `state` x, y, z, yaw in the game's frame (yaw 0 faces +z) is moved on. Returns 1 when it moves, 3 when it runs. */
KC_API int32_t kc_city_foot(void* race, double* state, double forward, double turn, int32_t run, double seconds, double* speed);

KC_API void kc_item_options(KcItemOptions* out);
/** Mirrors the service's slots (item numbers, -1 empty). 0: more than the capacity or no item number. */
KC_API int32_t kc_item_slots(void* race, const int32_t* items, int32_t count);
/** Starts an effect; options may be null. 0: the kart cannot take it now. A pull needs kc_item_pull_target first. */
KC_API int32_t kc_item_apply(void* race, int32_t kind, float durationMs, const KcItemOptions* options);
/** Where a pull pulls to, in the game's frame, every tick while it runs; null: the target is gone. */
KC_API void kc_item_pull_target(void* race, const float* position);
/** Ends an effect early; source 0: whatever caused it. */
KC_API int32_t kc_item_end(void* race, int32_t kind, int32_t source);
KC_API int32_t kc_item_has_source(void* race, int32_t kind, int32_t source);
/** How long ago a running effect began on its own timeline, and its whole length. 0: it does not run. */
KC_API int32_t kc_item_running(void* race, int32_t kind, double* sinceMs, double* lengthMs);
/** The talisman's keys were right: the hold of this use ends delayMs from now, others last on. useId 0: all of them. */
KC_API int32_t kc_item_escape_hold(void* race, int32_t delayMs, int32_t useId);
/** A used booster: 0 booster item, 1 special booster, 2 super shield; durationMs < 0: the kart's own time. */
KC_API int32_t kc_item_booster(void* race, int32_t kind, float durationMs);
/** The service refused the booster: takes it back. */
KC_API int32_t kc_item_cancel_booster(void* race);
KC_API void kc_item_state(void* race, KcItemState* out);
/** What happened since the last call; returns how many were written, the rest stays. */
KC_API int32_t kc_item_events(void* race, KcItemEvent* out, int32_t capacity);
/** Arrow keys pressed during a hold since the last call (the talisman). */
KC_API int32_t kc_item_presses(void* race, KcItemPress* out, int32_t capacity);
/** sizeof of KcState, KcRaceOptions, KcKartParameters, KcPeer, KcRaceState, KcNetwork, KcItemOptions, KcItemState, KcItemEvent, KcItemPress,
    KcTrackState, KcGiantState, KcGiantVisual, KcSoundState, KcFormulaState, KcFormulaNpc, KcMission, KcEntered, KcRival. */
KC_API int32_t kc_struct_size(int32_t index);
