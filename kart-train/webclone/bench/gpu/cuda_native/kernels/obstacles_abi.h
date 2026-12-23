#pragma once
// ============================================================================
// obstacles_abi.h — Versioned POD ABI & Flat Tensor Layout Specification for
// KartSim GPU CUDA Dynamic Obstacles, Crushers, Pads, 3D Rails & Triggers.
//
// Self-contained header (zero external repo header dependencies) shared by:
//   1. Device/Host 0-ULP kernels (`kernels/obstacles.cuh`)
//   2. C++ / PyBind11 CUDA orchestrator (`kart_cuda_ext.cpp`)
//   3. Map-agnostic Python asset packer (`obstacles_pack.py`)
//
// Every POD struct uses explicit 8-byte alignment and compile-time `sizeof` /
// `alignof` static assertions so C++17/20, nvcc CUDA, ctypes, and NumPy/Torch
// structured buffers have identical byte offsets across Linux & Windows.
// ============================================================================

#include <cstddef>
#include <cstdint>

namespace kart_gpu {
namespace obstacles {

// ----------------------------------------------------------------------------
// ABI Versioning & Global Capacity Constants
// ----------------------------------------------------------------------------
static constexpr uint32_t KART_OBSTACLES_ABI_VERSION = 2u;
static constexpr int32_t KART_MAX_PAIRED_OBSTACLES = 8;
static constexpr int32_t KART_MAX_TRACK_HAZARDS = 64;
static constexpr double KART_START_OBSTACLE_PHASE_MS = 464.0;
static constexpr double KART_OBSTACLE_THROTTLE_MS = 333.0;
static constexpr double KART_TRIGGER_REARM_MS = 3000.0;

// 299-map empirical upper bounds (audited across all 299 trainable maps:
// maxObs=41, maxNodes=1078, maxPrs=392, maxTris=1760, maxTop8Tris=1016).
static constexpr int32_t KART_EMPIRICAL_MAX_MODELS_299 = 41;
static constexpr int32_t KART_EMPIRICAL_MAX_NODES_299 = 1078;
static constexpr int32_t KART_EMPIRICAL_MAX_PRS_299 = 392;
static constexpr int32_t KART_EMPIRICAL_MAX_TRIS_299 = 1760;
static constexpr int32_t KART_EMPIRICAL_MAX_PAIRED_TRIS_299 = 1016;

// ----------------------------------------------------------------------------
// Enumerations (stored as fixed-width int32_t / uint32_t in all POD structs)
// ----------------------------------------------------------------------------

// Obstacle archetype classification (for coverage reporting & diagnostics)
enum ObstacleArchetype : int32_t {
  KART_OBS_ARCH_STATIC_OB = 0,          // Admitted `ob` mesh without PRS controller
  KART_OBS_ARCH_MOVING_WALL_GATE = 1,   // Linear translation / scale gate or wall
  KART_OBS_ARCH_PENDULUM_ROTATING = 2,  // Quaternion / Euler rotating or pendulum mesh
  KART_OBS_ARCH_CRUSHER_PRESS = 3       // `press` (directional) or `press100` (hard-stop)
};

// Crusher / press collision response mode (`obstacles.h` ObstacleModel::pressMode)
enum ObstaclePressMode : int32_t {
  KART_OBS_PRESS_NONE = 0,         // Ordinary rigid rebound / wall recoil
  KART_OBS_PRESS_HARD_STOP = 1,    // `press100`: zeros velocity + sets pressState=1 + pressProtected1C0
  KART_OBS_PRESS_DIRECTIONAL = 2   // `press`: activates pressState=1 (downward) or 2 (pinch) + autoReset
};

// Node marker bitmask (`admitMovingObstacle` markerProfile)
enum ObstacleMarkerBits : int32_t {
  KART_OBS_MARKER_OB = 1 << 0,
  KART_OBS_MARKER_INV = 1 << 1,
  KART_OBS_MARKER_PRESS = 1 << 2,
  KART_OBS_MARKER_PRESS100 = 1 << 3,
  KART_OBS_MARKER_EFFECT = 1 << 4,
  KART_OBS_MARKER_SCALE = 1 << 5,
  KART_OBS_MARKER_GRAVITY = 1 << 6
};

// PRS rotation track kind (`obstacles.h` PrsTrack::rotationKind)
enum PrsRotationKind : int32_t {
  KART_PRS_ROT_NONE = 0,
  KART_PRS_ROT_SINGLE_AXIS = 1,  // Single-axis Euler angle track (`rotation_axis` 0..2)
  KART_PRS_ROT_QUATERNION = 2,   // Type-1 4-float `(angle, ax, ay, az)` keyframe channel
  KART_PRS_ROT_EULER_XYZ = 3     // Type-4 composite 3-axis `(X, Y, Z)` scalar channels
};

// PRS cycle mode (`track-prs-animation.ts` mapTrackTime)
enum PrsCycleMode : int32_t {
  KART_PRS_CYCLE_REPEAT = 0,     // Modular wrap with elapsed anchor tracking
  KART_PRS_CYCLE_PING_PONG = 1,  // Alternating forward / reverse half-cycles
  KART_PRS_CYCLE_CLAMP = 2       // One-shot clamp to `[start, stop]`
};

// Road surface consumer / boost & jump pad classification
enum PadConsumerKind : int32_t {
  KART_PAD_NONE = 0,
  KART_PAD_BS = 1,        // `BS*` speed boost pad
  KART_PAD_JM = 2,        // `JM*` jump pad
  KART_PAD_DJ = 3,        // `DJ*` directional / drift jump pad
  KART_PAD_BH = 4,        // `BH*` blackhole / pull consumer
  KART_PAD_MZ = 5,        // `MZ*` magnet / zone consumer
  KART_PAD_BCHARGE = 6,   // `bcharge` nitro gauge charge pad
  KART_PAD_JUMP_KR = 7,   // Korean `점프` jump pad
  KART_PAD_RESET_KR = 8,  // Korean `리셋` out-of-bounds reset surface
  KART_PAD_DF = 9,        // `DF*` road factor / friction surface
  KART_PAD_MR = 10,       // `MR*` high-rebound road surface
  KART_PAD_HW = 11        // `HW*` high-wall road surface
};

// Route section surface tag kind (`route-tag.ts` routeSurfaceKind)
enum RouteSurfaceKind : int32_t {
  KART_ROUTE_SURF_NORMAL = 0,
  KART_ROUTE_SURF_RAIL = 1,       // `rail`
  KART_ROUTE_SURF_RAIL_RAIN = 2,  // `rail-rain`
  KART_ROUTE_SURF_UNCLOSED = 3,   // Unknown / unsupported special route tag
  KART_ROUTE_SURF_WARPNEXT = 4
};

// Vehicle 3D rail motionMode state machine (`driving_state.cpp`)
enum RailMotionMode : int32_t {
  KART_RAIL_MODE_ROAD = 0,          // Ordinary road driving
  KART_RAIL_MODE_CAPTURE_WAIT = 1,  // Armed by rail contact/section, counting delay/timeout
  KART_RAIL_MODE_LOCKED_ENTRY = 2,  // Full 3D rail spline locked (initial entry mode)
  KART_RAIL_MODE_LOCKED_CRUISE = 3, // Full 3D rail spline cruise
  KART_RAIL_MODE_RELEASE_4 = 4,     // Forced release mode 4 (0.3s return delay)
  KART_RAIL_MODE_RELEASE_5 = 5,     // Bad geometry release mode 5 (0.3s return delay)
  KART_RAIL_MODE_RELEASE_6 = 6      // Route rail-end release mode 6 (`railScalar2` delay)
};

// Track support status flags reported by `obstacles_pack.py`
enum TrackSupportFlags : uint32_t {
  KART_SUPPORT_OK = 0u,
  KART_UNSUPPORTED_MOVING_ROAD = 1u << 0,      // Animated road controller in slot 1
  KART_UNSUPPORTED_SPECIAL_SURFACE = 1u << 1,  // `warpnext` or unclosed route surface
  KART_UNSUPPORTED_RUNTIME_OBJECT = 1u << 2,   // Unclosed `warp` / `banana` / `ToLucci`
  KART_UNSUPPORTED_PRS_FORMAT = 1u << 3,       // Unknown PRS keyframe type
  KART_UNSUPPORTED_GAME_MODE = 1u << 4,        // Non-race mode (`flag` / `bigTrack`)
  KART_UNSUPPORTED_NO_LAPS = 1u << 5           // Track table lacks official lap count
};

enum TrackHazardKind : int32_t {
  KART_HAZARD_NONE = 0, KART_HAZARD_WATER_MINE = 1, KART_HAZARD_FORCE_ZONE = 2,
  KART_HAZARD_BANANA = 3, KART_HAZARD_MINE = 4, KART_HAZARD_MINE_HIDDEN = 5
};
enum TrackRaceMode : int32_t { KART_TRACK_MODE_SPEED = 0, KART_TRACK_MODE_TIME_ATTACK = 1, KART_TRACK_MODE_ITEM = 2 };
enum TrackHazardFlags : int32_t { KART_HAZARD_CARRIED = 1 << 0, KART_HAZARD_ONLY_ITEM_GAME = 1 << 1 };

// ----------------------------------------------------------------------------
// 1. Immutable Scene-Level POD Descriptors (Packed once per track)
// ----------------------------------------------------------------------------

// Multi-component keyframe channel (position width=3, scale width=3, quat width=4).
// Key times (`key_count` doubles) and flattened values (`key_count * width` doubles)
// reside in `ObstaclesSceneView::prs_f64_pool`.
struct alignas(8) PrsChannelABI {
  double range_start;   // [0..8)   First key time (or cached start)
  double range_stop;    // [8..16)  Last key time (or cached stop)
  int32_t present;      // [16..20) 1 if channel exists, 0 otherwise
  int32_t type;         // [20..24) Record format type (0, 1, or 3)
  int32_t width;        // [24..28) Component count (3 for Vec3, 4 for Quat)
  int32_t key_offset;   // [28..32) Offset in `prs_f64_pool` to `key_count` key times
  int32_t val_offset;   // [32..36) Offset in `prs_f64_pool` to `key_count * width` values
  int32_t key_count;    // [36..40) Number of keyframes
  int32_t reserved0;    // [40..44) Explicit zero padding
  int32_t reserved1;    // [44..48) Explicit zero padding
};
static_assert(sizeof(PrsChannelABI) == 48, "PrsChannelABI must be 48 bytes");
static_assert(alignof(PrsChannelABI) == 8, "PrsChannelABI must be 8-byte aligned");

// Scalar keyframe channel for composite Euler rotation axes (`type == 0` cubic Hermite,
// `type > 0` linear). Offsets index into `ObstaclesSceneView::prs_f64_pool`.
struct alignas(8) PrsScalarAxisABI {
  int32_t type;         // [0..4)   0 = cubic Hermite, >0 = linear
  int32_t key_count;    // [4..8)   Number of keyframes
  int32_t key_offset;   // [8..12)  Offset to `key_count` key times
  int32_t val_offset;   // [12..16) Offset to `key_count` values
  int32_t in_offset;    // [16..20) Offset to `key_count` incoming tangents
  int32_t out_offset;   // [20..24) Offset to `key_count` outgoing tangents
  double reserved_d0;   // [24..32) Explicit zero padding
};
static_assert(sizeof(PrsScalarAxisABI) == 32, "PrsScalarAxisABI must be 32 bytes");
static_assert(alignof(PrsScalarAxisABI) == 8, "PrsScalarAxisABI must be 8-byte aligned");

// Complete PRS animation controller attached to an `ObstacleNodeABI` or trigger node.
struct alignas(8) PrsTrackABI {
  double phase_word;          // [0..8)     Base phase word (signed int32 value as f64)
  double frequency;           // [8..16)    Ticks-per-millisecond multiplier
  double cycle_mode;          // [16..24)   0 = repeat, 1 = ping-pong, 2 = clamp
  double rotation_start;      // [24..32)   Rotation track first key time
  double rotation_stop;       // [32..40)   Rotation track last key time
  int32_t rotation_kind;      // [40..44)   `PrsRotationKind` (0..3)
  int32_t rotation_axis;      // [44..48)   Axis index (0..2) when `rotation_kind == 1`
  PrsChannelABI position;     // [48..96)   Vec3 position channel
  PrsChannelABI scale;        // [96..144)  Vec3 scale channel
  PrsChannelABI quaternion;   // [144..192) Vec4 `(angle, ax, ay, az)` channel
  PrsScalarAxisABI axes[3];   // [192..288) X/Y/Z scalar channels (`rotation_kind == 3`)
};
static_assert(sizeof(PrsTrackABI) == 288, "PrsTrackABI must be 288 bytes");
static_assert(alignof(PrsTrackABI) == 8, "PrsTrackABI must be 8-byte aligned");

// Scene-graph node in preorder traversal order (`parent_idx < local_node_idx`).
struct alignas(8) ObstacleNodeABI {
  double base_pos[3];     // [0..24)   Rest translation `(x, y, z)` in model y-up frame
  double base_scale[3];   // [24..48)  Rest scale `(sx, sy, sz)`
  double base_basis[9];   // [48..120) Row-major 3x3 rest rotation basis `basis[r*3 + c]`
  int32_t parent_idx;     // [120..124) Global index into `nodes[]`, or -1 if root
  int32_t prs_idx;        // [124..128) Global index into `prs_tracks[]`, or -1 if static
  int32_t owner_idx;      // [128..132) Owning model or trigger index
  int32_t flags;          // [132..136) Reserved node flags (0 = obstacle, 1 = trigger)
};
static_assert(sizeof(ObstacleNodeABI) == 136, "ObstacleNodeABI must be 136 bytes");
static_assert(alignof(ObstacleNodeABI) == 8, "ObstacleNodeABI must be 8-byte aligned");

// Local-space collision triangle bound to an animated scene-graph node.
struct alignas(8) ObstacleBindingABI {
  double local_a[3];        // [0..24)  Vertex A in model local coordinates
  double local_b[3];        // [24..48) Vertex B in model local coordinates (cull-adjusted)
  double local_c[3];        // [48..72) Vertex C in model local coordinates (cull-adjusted)
  int32_t owner_model;      // [72..76) Model index owning this triangle
  int32_t target_model;     // [76..80) Model index supplying the node matrix (`source.state`)
  int32_t target_node;      // [80..84) Local node index inside `target_model`
  int32_t global_node_idx;  // [84..88) Direct O(1) index into `nodes[]` / `node_matrices`
};
static_assert(sizeof(ObstacleBindingABI) == 88, "ObstacleBindingABI must be 88 bytes");
static_assert(alignof(ObstacleBindingABI) == 8, "ObstacleBindingABI must be 8-byte aligned");

// Top-level admitted `MovingObstacleAnimator` descriptor (`ToMovableObject` `type="obstacle"`).
struct alignas(8) ObstacleModelABI {
  double vel_factor;    // [0..8)   Collision rebound factor (`f32(velFactor)`, default 1.0)
  int32_t press_mode;   // [8..12)  `ObstaclePressMode` (0=none, 1=hard-stop, 2=directional)
  int32_t archetype;    // [12..16) `ObstacleArchetype` classification
  int32_t node_start;   // [16..20) Start index in `nodes[]`
  int32_t node_count;   // [20..24) Number of nodes in preorder subtree
  int32_t track_start;  // [24..28) Start index in `prs_tracks[]`
  int32_t track_count;  // [28..32) Number of PRS tracks in subtree
  int32_t bind_start;   // [32..36) Start index in `bindings[]`
  int32_t bind_count;   // [36..40) Number of collision triangles (`bindings`)
  int32_t marker_mask;  // [40..44) Bitmask of `ObstacleMarkerBits`
  int32_t reserved0;    // [44..48) Explicit zero padding
};
static_assert(sizeof(ObstacleModelABI) == 48, "ObstacleModelABI must be 48 bytes");
static_assert(alignof(ObstacleModelABI) == 8, "ObstacleModelABI must be 8-byte aligned");

// Boost / jump / pull road consumer & rail road-descriptor entry (`RoadDescriptor`).
struct alignas(8) PadConsumerABI {
  double params[4];       // [0..32)  Decoded numeric attributes (duration/strength/impulse)
  int32_t road_desc_idx;  // [32..36) Static road descriptor index
  int32_t kind;           // [36..40) `PadConsumerKind` enum
  int32_t rail_cfg_idx;   // [40..44) Resolved `rail_configs[]` index, or -1 if non-rail
  int32_t tri_count;      // [44..48) Number of static collision triangles using descriptor
};
static_assert(sizeof(PadConsumerABI) == 48, "PadConsumerABI must be 48 bytes");
static_assert(alignof(PadConsumerABI) == 8, "PadConsumerABI must be 8-byte aligned");

// `rail.bml` physics parameter record (`track.h` RailConfig).
struct alignas(8) RailConfigABI {
  double min_velocity;    // [0..8)   Minimum forward speed on rail (m/s * 3.6 -> km/h scale)
  double max_velocity;    // [8..16)  Maximum forward speed on rail
  double accel_factor;    // [16..24) Forward throttle acceleration multiplier
  double resist_factor;   // [24..32) Forward drag / resistance multiplier
  double gravity_factor;  // [32..40) Slope gravity projection multiplier
  uint32_t id_hash;       // [40..44) FNV-1a 32-bit hash of `id` string (0 for default)
  int32_t is_default;     // [44..48) 1 if `railConfig.defaultConfig`, 0 for named record
};
static_assert(sizeof(RailConfigABI) == 48, "RailConfigABI must be 48 bytes");
static_assert(alignof(RailConfigABI) == 8, "RailConfigABI must be 8-byte aligned");

// 3D route spline frame (`RouteFrame` in `track.h`).
struct alignas(8) RailFrameABI {
  double position[3];  // [0..24)  Spline centerline position `(x, y, z)`
  double forward[3];   // [24..48) Unit tangent direction
  double up[3];        // [48..72) Spline surface normal / up vector
};
static_assert(sizeof(RailFrameABI) == 72, "RailFrameABI must be 72 bytes");
static_assert(alignof(RailFrameABI) == 8, "RailFrameABI must be 8-byte aligned");

// Directed route section transition gate (`RouteEdge` in `track.h`).
struct alignas(8) RailEdgeABI {
  double tri0[9];          // [0..72)   Gate quad triangle 0 `(a.xyz, b.xyz, c.xyz)`
  double tri1[9];          // [72..144) Gate quad triangle 1 `(a.xyz, b.xyz, c.xyz)`
  double normal[3];        // [144..168) Gate plane normal
  int32_t target_section;  // [168..172) Destination section index
  int32_t is_final;        // [172..176) 1 if lap finish gate, 0 otherwise
};
static_assert(sizeof(RailEdgeABI) == 176, "RailEdgeABI must be 176 bytes");
static_assert(alignof(RailEdgeABI) == 8, "RailEdgeABI must be 8-byte aligned");

// Route section descriptor for 3D rail projection, lookahead, and surface tags.
struct alignas(8) RailSectionABI {
  double length;                 // [0..8)   Total polyline length of section
  int32_t surface_kind;          // [8..12)  `RouteSurfaceKind` (0, 1=rail, 2=rail-rain, 3)
  int32_t surface_includes_rail; // [12..16) 1 if `surface` substring contains `"rail"`
  int32_t frame_start;           // [16..20) Start index in `rail_frames[]`
  int32_t frame_count;           // [20..24) Number of `RailFrameABI` entries
  int32_t out_edge_start;        // [24..28) Start index in `rail_out_edges[]`
  int32_t out_edge_count;        // [28..32) Number of outgoing `RailEdgeABI` entries
  int32_t in_edge_start;         // [32..36) Start index in `rail_in_edges[]`
  int32_t in_edge_count;         // [36..40) Number of incoming `RailEdgeABI` entries
};
static_assert(sizeof(RailSectionABI) == 40, "RailSectionABI must be 40 bytes");
static_assert(alignof(RailSectionABI) == 8, "RailSectionABI must be 8-byte aligned");

// Local model vertex used to compute `MovingTrackEvent` bounding radius (`moving-track-event.ts`).
struct alignas(8) TriggerPointABI {
  double local_pos[3];      // [0..24) Local vertex `(x, y, z)`
  int32_t global_node_idx;  // [24..28) Direct index into `nodes[]` / `node_matrices`
  int32_t reserved0;        // [28..32) Explicit zero padding
};
static_assert(sizeof(TriggerPointABI) == 32, "TriggerPointABI must be 32 bytes");
static_assert(alignof(TriggerPointABI) == 8, "TriggerPointABI must be 8-byte aligned");

// Dynamic or static OBB event trigger (`ToMovableObject` `type="event"` for `scale` / `gravity`).
struct alignas(8) DynamicTriggerABI {
  double scale_percent;    // [0..8)   Target vehicle scalePercent `{60, 100, 180, 320}`
  double gravity_divisor;  // [8..16)  Target gravity divisor `{1, 1.5, 2, 3, 3.2, 5, 9}`
  double rearm_ms;         // [16..24) Rearm latch window in ms (default `3000.0`)
  int32_t has_scale;       // [24..28) 1 if trigger fires `triggerVehicleEventScale`
  int32_t has_gravity;     // [28..32) 1 if trigger fires `triggerVehicleEventGravity`
  int32_t node_start;      // [32..36) Start index in shared `nodes[]`
  int32_t node_count;      // [36..40) Number of nodes in trigger subtree
  int32_t track_start;     // [40..44) Start index in shared `prs_tracks[]`
  int32_t track_count;     // [44..48) Number of PRS tracks in trigger subtree
  int32_t bind_start;      // [48..52) Start index in `trigger_bindings[]`
  int32_t bind_count;      // [52..56) Number of OBB trigger triangles
  int32_t point_start;     // [56..60) Start index in `trigger_points[]`
  int32_t point_count;     // [60..64) Number of bounding-radius points
};

struct alignas(8) HazardDescriptorABI {
  int32_t id;
  int32_t kind;
  int32_t flags;
  int32_t anchor_node_idx;
  double client_pos[3];
  double radius;
  double effect_ms;
  double escape_shield_ms;
  double cooldown_ms;
};
static_assert(sizeof(HazardDescriptorABI) == 72 && alignof(HazardDescriptorABI) == 8, "HazardDescriptorABI");

struct alignas(8) HazardEnvStateABI {
  int32_t inside;
  int32_t triggered;
  int32_t has_prev;
  int32_t escape_held;
  double triggered_at_ms;
  double trap_remaining_ms;
  double trap_elapsed_ms;
  double knockback_remaining_ms;
  double spin_remaining_ms;
  double launch_remaining_ms;
  double escape_shield_remaining_ms;
  double prev_pos[3];
  double anchor_pos[3];
};
static_assert(sizeof(HazardEnvStateABI) == 120 && alignof(HazardEnvStateABI) == 8, "HazardEnvStateABI");
static_assert(sizeof(DynamicTriggerABI) == 64, "DynamicTriggerABI must be 64 bytes");
static_assert(alignof(DynamicTriggerABI) == 8, "DynamicTriggerABI must be 8-byte aligned");

struct alignas(8) KartWarpConfig {
  uint8_t in_type;
  uint8_t out_type;
  uint8_t out_fov_adjust;
  uint8_t reserved0;
  float out_time;
  float out_fov_base;
  float reserved1;
  float reserved2;
  float reserved3;
};
static_assert(sizeof(KartWarpConfig) == 24 && alignof(KartWarpConfig) == 8, "KartWarpConfig ABI");

struct alignas(8) KartWarpSectionTarget {
  int32_t dest_section;
  int32_t dest_is_rail;
  double position[3];
  double forward[3];
  double up[3];
};
static_assert(sizeof(KartWarpSectionTarget) == 80 && alignof(KartWarpSectionTarget) == 8, "KartWarpSectionTarget ABI");

// Moving road source triangle. Local source vertices follow the renderer's
// node hierarchy; `node_idx` addresses the final mesh node in `nodes[]`.
struct alignas(8) MovingRoadTriangleABI {
  double local_a[3];
  double local_b[3];
  double local_c[3];
  double auxiliary[3];
  int32_t node_idx;
  int32_t surface_code;
  int32_t rail_id;
  int32_t pad_consumer_idx;
  float road_factor;
  int32_t reserved0;
  float local_bounds_min[3];
  float local_bounds_max[3];
};
static_assert(sizeof(MovingRoadTriangleABI) == 144 && alignof(MovingRoadTriangleABI) == 8, "MovingRoadTriangleABI");

struct alignas(8) MovingRoadGroupABI {
  int32_t node_start;
  int32_t node_count;
  int32_t triangle_start;
  int32_t triangle_count;
};
static_assert(sizeof(MovingRoadGroupABI) == 16 && alignof(MovingRoadGroupABI) == 8, "MovingRoadGroupABI");

// ----------------------------------------------------------------------------
// 2. Mutable Per-Environment Runtime POD Structs (Batched across `[B, ...]`)
// ----------------------------------------------------------------------------

// Per-env, per-PRS-track runtime cycle anchor (`obstacles.h` PrsRuntime).
struct alignas(8) PrsRuntimeABI {
  double anchor;          // [0..8)   0.0 until first non-zero sample after reset
  double previous_cycle;  // [8..16)  Previous integer cycle index
  int32_t reverse_half;   // [16..20) 1 on odd ping-pong half-cycles, 0 otherwise
  int32_t reserved0;      // [20..24) Explicit zero padding
};
static_assert(sizeof(PrsRuntimeABI) == 24, "PrsRuntimeABI must be 24 bytes");
static_assert(alignof(PrsRuntimeABI) == 8, "PrsRuntimeABI must be 8-byte aligned");

// Per-env, per-model `MovingObstacleAnimator` state (`obstacles.h` ObstacleManager::State).
// Note: `center` and `radius` intentionally persist across `reset()`, matching `obstacles.cpp:265`.
struct alignas(8) ObstacleAnimStateABI {
  double last_update_ms;     // [0..8)   Last `toUint32(trunc(timeMs))` update timestamp
  double center[3];          // [8..32)  f32-averaged world triangle center
  double radius;             // [32..40) f32 bounding radius of `currentTriangles`
  int32_t current_tri_count; // [40..44) 0 after `reset()`, `bind_count` after first update
  int32_t reserved0;         // [44..48) Explicit zero padding
};
static_assert(sizeof(ObstacleAnimStateABI) == 48, "ObstacleAnimStateABI must be 48 bytes");
static_assert(alignof(ObstacleAnimStateABI) == 8, "ObstacleAnimStateABI must be 8-byte aligned");

// Per-env, per-binding triangle velocity & normal memory (`obstacles.h` Binding).
// Note: `normal` persists across `reset()` and degenerate poses, matching `obstacles.cpp:265,324`.
struct alignas(8) ObstacleBindStateABI {
  double normal[3];          // [0..24)  Last non-degenerate unit triangle normal
  double motion[3];          // [24..48) Linear surface velocity `(m/s)` in world space
  double prev_center[3];     // [48..72) Previous update's triangle centroid
  int32_t has_prev_center;   // [72..76) 0 after `reset()`, 1 after first triangle update
  int32_t reserved0;         // [76..80) Explicit zero padding
};
static_assert(sizeof(ObstacleBindStateABI) == 80, "ObstacleBindStateABI must be 80 bytes");
static_assert(alignof(ObstacleBindStateABI) == 8, "ObstacleBindStateABI must be 8-byte aligned");

// Per-environment moving-road history and transformed broadphase bounds.
struct alignas(8) MovingRoadRuntimeStateABI {
  double normal[3];
  double motion[3];
  double prev_center[3];
  float bounds_min[3];
  float bounds_max[3];
  int32_t has_prev_center;
  int32_t reserved0;
};
static_assert(sizeof(MovingRoadRuntimeStateABI) == 104 && alignof(MovingRoadRuntimeStateABI) == 8,
              "MovingRoadRuntimeStateABI");

// World-space animated obstacle triangle (`obstacles.h` ObstacleTriangle).
// All 21 geometry floats are produced via `f32(...)` in `obstacles.cpp` and convert
// losslessly (`0-ULP`) to `double`; `vel_factor` is stored as full `double` for exactness.
struct alignas(8) ObstacleTriangleABI {
  float a[3];          // [0..12)  World vertex A (exact IEEE-754 binary32)
  float b[3];          // [12..24) World vertex B
  float c[3];          // [24..36) World vertex C
  float ab[3];         // [36..48) Edge `f32(b - a)`
  float ac[3];         // [48..60) Edge `f32(c - a)`
  float normal[3];     // [60..72) Unit normal
  float motion[3];     // [72..84) Triangle velocity `(m/s)`
  int32_t press_mode;  // [84..88) `ObstaclePressMode`
  double vel_factor;   // [88..96) Rebound `velFactor`
};
static_assert(sizeof(ObstacleTriangleABI) == 96, "ObstacleTriangleABI must be 96 bytes");
static_assert(alignof(ObstacleTriangleABI) == 8, "ObstacleTriangleABI must be 8-byte aligned");

// Per-env 3D rail & route spline state (`vehicle.h` rail fields + `RouteSection` cursor).
struct alignas(8) RailEnvStateABI {
  int32_t motion_mode;               // [0..4)     `RailMotionMode` (0..6)
  int32_t has_rail_config;           // [4..8)     1 if `active_rail_cfg` is valid
  int32_t active_rail_cfg_idx;       // [8..12)    Index in `rail_configs[]` or -1
  int32_t has_rail_frame;            // [12..16)   1 if `rail_point` & `rail_frame` are valid
  int32_t rail_contact_cfg_idx;      // [16..20)   Wheel-0 `railContactDescriptor` config idx or -1
  int32_t rail_drift_boost_pending;  // [20..24)   `v.railDriftBoostPending`
  int32_t route_section;             // [24..28)   `v.routeSection`
  int32_t route_confirmed;           // [28..32)   `v.routeConfirmed`
  double route_distance;             // [32..40)   `v.routeDistance` along `route_section`
  double route_branch_choice;        // [40..48)   `v.routeBranchChoice`
  double rail_capture_delay;         // [48..56)   `v.railCaptureDelay` (`n_pack[66]`)
  double rail_capture_timeout;       // [56..64)   `v.railCaptureTimeout` (`n_pack[67]`)
  double rail_bad_geometry_timer;    // [64..72)   `v.railBadGeometryTimer` (`n_pack[68]`)
  double rail_return_delay;          // [72..80)   `v.railReturnDelay` (`n_pack[69]`)
  double rail_return_elapsed;        // [80..88)   `v.railReturnElapsed` (`n_pack[70]`)
  double rail_scalar_0;              // [88..96)   `v.railScalar0` (`n_pack[71]`: rail speed)
  double rail_scalar_1;              // [96..104)  `v.railScalar1` (`n_pack[72]`: lateral blend)
  double rail_scalar_2;              // [104..112) `v.railScalar2` (`n_pack[73]`: exit delay)
  double rail_point[3];              // [112..136) Sampled spline target position
  double rail_frame[9];              // [136..208) Row-major 3x3 spline basis `(right, dir, up)`
  double rail_rel_orient[9];         // [208..280) Row-major 3x3 relative body orientation
  RailConfigABI active_rail_cfg;     // [280..328) Active `RailConfig` values
};
static_assert(sizeof(RailEnvStateABI) == 328, "RailEnvStateABI must be 328 bytes");
static_assert(alignof(RailEnvStateABI) == 8, "RailEnvStateABI must be 8-byte aligned");

// Per-env, per-trigger `MovingTrackEvent` + `EventCollisionLatch` runtime state.
struct alignas(8) TriggerEnvStateABI {
  double rearm_anchor_ms;    // [0..8)   Timestamp when latch was last disarmed
  double last_update_ms;     // [8..16)  Last triangle pose update timestamp
  double center[3];          // [16..40) Averaged world triangle center
  double radius;             // [40..48) Bounding radius across `trigger_points`
  int32_t armed;             // [48..52) 1 if ready to trigger on OBB overlap
  int32_t has_rearm_anchor;  // [52..56) 1 if waiting out 3000ms rearm window
  int32_t active_tri_count;  // [56..60) Number of valid world triangles
  int32_t fire_count;        // [60..64) Cumulative trigger activations since reset
};
static_assert(sizeof(TriggerEnvStateABI) == 64, "TriggerEnvStateABI must be 64 bytes");
static_assert(alignof(TriggerEnvStateABI) == 8, "TriggerEnvStateABI must be 8-byte aligned");

struct alignas(8) KartWarpRuntimeState {
  uint8_t active;
  uint8_t phase;
  uint8_t pending_rail_landing;
  uint8_t warp_presentation_active;
  uint8_t warp_press_protected;
  uint8_t blocks_driving;
  uint8_t reserved0[2];
  float elapsed_ms;
  int32_t dest_section;
  double dest_pos[3];
  double dest_fwd[3];
  double dest_up[3];
};
static_assert(sizeof(KartWarpRuntimeState) == 88 && alignof(KartWarpRuntimeState) == 8, "KartWarpRuntimeState ABI");

// ----------------------------------------------------------------------------
// 3. Read-Only Device/Host Scene View & Mutable Batched Environment View
// ----------------------------------------------------------------------------

struct alignas(8) ObstaclesSceneView {
  uint32_t abi_version;        // Must equal `KART_OBSTACLES_ABI_VERSION`
  uint32_t support_flags;      // Bitmask of `TrackSupportFlags` (0 = 100% supported)

  // Moving obstacles (`ToMovableObject` `type="obstacle"`)
  int32_t num_models;
  int32_t num_nodes;           // Total nodes across obstacles + dynamic triggers
  int32_t num_prs_tracks;      // Total PRS tracks across obstacles + dynamic triggers
  int32_t num_bindings;        // Total obstacle triangle bindings
  int32_t max_committed_tris;  // Sum of top-8 largest `bind_count` models (`<= num_bindings`)
  int32_t prs_f64_pool_len;

  const ObstacleModelABI* models;
  const ObstacleNodeABI* nodes;
  const PrsTrackABI* prs_tracks;
  const ObstacleBindingABI* bindings;
  const double* prs_f64_pool;

  // Road descriptors / boost & jump pads + static triangle -> pad/rail lookup
  int32_t num_pad_consumers;
  int32_t num_static_tri_pad_map;  // Optional per-static-triangle index into `pad_consumers`
  const PadConsumerABI* pad_consumers;
  const int32_t* static_tri_to_pad;

  // 3D Rails (`rail.bml` + route sections/frames/edges)
  int32_t num_rail_configs;
  int32_t default_rail_cfg_idx;    // Index into `rail_configs[]`, or -1
  int32_t has_rail_capture_dist;
  int32_t num_rail_sections;
  int32_t num_rail_frames;
  int32_t num_rail_out_edges;
  int32_t num_rail_in_edges;
  int32_t first_section;
  double rail_capture_distance;    // Custom `railCaptureDistance`, or 0 when unset
  const RailConfigABI* rail_configs;
  const RailSectionABI* rail_sections;
  const RailFrameABI* rail_frames;
  const RailEdgeABI* rail_out_edges;
  const RailEdgeABI* rail_in_edges;

  // Dynamic OBB event triggers (`type="event"` scale / gravity)
  int32_t num_triggers;
  int32_t num_trigger_bindings;
  int32_t num_trigger_points;
  int32_t num_hazard_nodes;
  const DynamicTriggerABI* triggers;
  const ObstacleBindingABI* trigger_bindings;
  const TriggerPointABI* trigger_points;
  int32_t has_warpnext;
  int32_t num_hazards;
  int32_t race_mode;
  const HazardDescriptorABI* hazards;
  const KartWarpConfig* warp_config;
  const KartWarpSectionTarget* warp_sections;
  int32_t num_moving_road_groups;
  int32_t num_moving_road_triangles;
  const MovingRoadGroupABI* moving_road_groups;
  const MovingRoadTriangleABI* moving_road_triangles;
};

// Batched `[B, ...]` mutable workspace pointers on GPU or CPU.
// All arrays are flat row-major with environment `e in [0, num_envs)` as outermost axis.
struct alignas(8) ObstaclesEnvView {
  int32_t num_envs;
  int32_t max_committed_tris;  // Stride of `committed_tris` per env (`>= scene.max_committed_tris`)

  // Moving obstacle runtime state (`num_models > 0 || num_triggers > 0`)
  double* node_matrices;               // `[B, num_nodes, 16]` column-major f64 world matrices
  PrsRuntimeABI* prs_runtimes;         // `[B, num_prs_tracks]`
  ObstacleAnimStateABI* anim_states;   // `[B, num_models]`
  ObstacleBindStateABI* bind_states;   // `[B, num_bindings]`
  ObstacleTriangleABI* current_tris;   // `[B, num_bindings]` per-animator latest triangles
  ObstacleTriangleABI* committed_tris; // `[B, max_committed_tris]` active snapshot for ray/OBB
  int32_t* committed_tri_count;        // `[B]` active triangle count in `committed_tris`
  int32_t* paired_flag;                // `[B]` `ObstacleManager::paired` (0 or 1)
  int32_t* has_pending_flag;           // `[B]` `ObstacleManager::hasPending` (0 or 1)
  int32_t* pending_count;              // `[B]` count in `[0, 8]`
  int32_t* pending_models;             // `[B, 8]` registered animator indices

  // 3D Rail runtime state (`[B]`, optional if track has no rails)
  RailEnvStateABI* rail_states;        // `[B]`

  // Dynamic OBB trigger runtime state (`[B, num_triggers]` / `[B, num_trigger_bindings]`)
  TriggerEnvStateABI* trigger_states;       // `[B, num_triggers]`
  ObstacleBindStateABI* trigger_bind_states;// `[B, num_trigger_bindings]`
  ObstacleTriangleABI* trigger_tris;        // `[B, num_trigger_bindings]`
  KartWarpRuntimeState* warp_states;        // `[B]`, active only with has_warpnext
  ObstacleTriangleABI* moving_road_tris;    // `[B, num_moving_road_triangles]` current world pose
  MovingRoadRuntimeStateABI* moving_road_bind_states; // `[B, num_moving_road_triangles]` history and bounds
  double* moving_road_last_update_ms;      // `[B]` previous effective race timestamp
  HazardEnvStateABI* hazard_states;         // `[B, num_hazards]`, optional scenery hazards
  float* prev_act;                          // Existing env previous action vector for escape input transitions
  int32_t* decoded;                         // Existing decoded control vector (steer index 0)
};

// Bridge POD struct carrying the kart pose, collision shape, tuning, and runtime
// fields read/mutated by obstacle OBB collisions, crushers, pads, 3D rails, and
// dynamic scale/gravity triggers (`89 * 8 + 26 * 4 = 816` bytes, 8-byte aligned).
struct alignas(8) ObstacleKartStateABI {
  // Body pose & velocity (18 doubles = 144B)
  double pos[3];
  double vel[3];
  double ang_vel[3];
  double right[3];
  double forward[3];
  double up[3];

  // Collision shape & kart tuning (16 doubles = 128B)
  double raw_half_width;
  double raw_half_length;
  double raw_height;
  double shape_scale_x;
  double shape_scale_y;
  double mass;
  double drift_trig_time;
  double drift_boost_tick;
  double max_steer_deg;
  double boost_accel_factor;
  double trans_accel_factor;
  double grip_brake;
  double drift_max_gauge;
  double use_transform_booster;
  double drift_gauge_reset;
  double drift_gauge_preserve_pct;

  // Runtime scalars & vectors (28 + 27 = 55 doubles = 440B)
  double current_update_ms;
  double body_speed;
  double local_forward_speed;
  double local_right_speed;
  double local_up_speed;
  double live_forward_accel;
  double physics_state;
  double animation_slot;
  double steering_envelope;
  double collision_motion_strength;
  double collision_audio_strength;
  double collision_response_mag_b6c;
  double obstacle_suppression_rem_ms;
  double press_state;
  double auto_reset_obstacle_time;
  double drift_lifecycle_b50;
  double drift_lifecycle_b44;
  double drift_gauge_elapsed;
  double pending_gauge;
  double committed_gauge;
  double last_committed_pending;
  double team_gauge_charge;
  double road_cooldown;
  double gravity_divisor;
  double gravity_anchor_ms;
  double visual_scale_anchor_ms;
  double event_scale_anchor_ms;
  double event_scale_duration_ms;
  double staged_ext_force[3];
  double gravity[3];
  double visual_scale_a[3];
  double event_scale_primary[3];
  double event_scale_secondary[3];
  double event_scale_start[3];
  double event_scale_target[3];
  double wheels_aux_dir[3];
  double wheels_surface_vel[3];

  // Runtime boolean/index flags (26 int32_t = 104B)
  int32_t obstacle_suppression_latch;
  int32_t press_protected_1c0;
  int32_t automatic_reset_request;
  int32_t visual_scale_restore_pending;
  int32_t has_visual_scale_anchor;
  int32_t event_scale_mode;
  int32_t race_motion_locked;
  int32_t giant_obstacle_low_hit;
  int32_t strong_lateral_collision;
  int32_t collision_motion_hit;
  int32_t active_drift;
  int32_t one_substep_drift;
  int32_t trigger_phase;
  int32_t delayed_drift_request;
  int32_t drift_tail_latch;
  int32_t drift_gauge_window;
  int32_t tacho_gauge_preserve_marker;
  int32_t team_booster_enabled;
  int32_t rail_reset_request;
  int32_t wheels_grounded;
  int32_t wheels_obstacle_ray_hit;
  int32_t wheels_road_pad_idx;
  int32_t wheels_rail_contact_pad_idx;
  int32_t wall_gauge_window_triggered;
  int32_t instant_wall_window_triggered;
  int32_t road_action_code;
};
static_assert(sizeof(ObstacleKartStateABI) == 816, "ObstacleKartStateABI must be 816 bytes");
static_assert(alignof(ObstacleKartStateABI) == 8, "ObstacleKartStateABI must be 8-byte aligned");

}  // namespace obstacles
}  // namespace kart_gpu
