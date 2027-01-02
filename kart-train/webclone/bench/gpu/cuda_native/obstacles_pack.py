"""Map-agnostic dynamic obstacle, pad, 3D rail & event trigger packer + 0-ULP CPU reference.

Inspects ANY track across all 299 trainable maps (and all 797 ``maps.json`` catalog entries,
raw ``*-track.1s`` archives, or ``KNS1`` ``.kns`` scene dumps), packs flat contiguous
8-byte-aligned NumPy / PyTorch buffers matching ``kernels/obstacles_abi.h`` byte-for-byte,
reports supported vs unsupported obstacle/rail/surface/trigger mechanics, and provides a
pure-CPU ``0-ULP`` IEEE-754 reference simulator mirroring ``kernels/obstacles.cuh``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
from collections.abc import Mapping as AbcMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

import numpy as np

CUDA_NATIVE_DIR = Path(__file__).resolve().parent
KERNELS_DIR = CUDA_NATIVE_DIR / "kernels"
ABI_HEADER_PATH = KERNELS_DIR / "obstacles_abi.h"
CUH_HEADER_PATH = KERNELS_DIR / "obstacles.cuh"
GPU_DIR = CUDA_NATIVE_DIR.parent
BENCH_DIR = GPU_DIR.parent
WEBCLONE_DIR = BENCH_DIR.parent
KART_TRAIN_DIR = WEBCLONE_DIR.parent
REPO_ROOT = KART_TRAIN_DIR.parent
RL_DIR = WEBCLONE_DIR / "rl"

# ============================================================================
# 1. ABI Constants & Enumerations (Mirrors `kernels/obstacles_abi.h`)
# ============================================================================

KART_OBSTACLES_ABI_VERSION = 2
KART_MAX_PAIRED_OBSTACLES = 8
KART_START_OBSTACLE_PHASE_MS = 464.0
KART_OBSTACLE_THROTTLE_MS = 333.0
KART_TRIGGER_REARM_MS = 3000.0
ITEM_HAZARD_COOLDOWN_MS = 3000.0

KART_OBS_ARCH_STATIC_OB = 0
KART_OBS_ARCH_MOVING_WALL_GATE = 1
KART_OBS_ARCH_PENDULUM_ROTATING = 2
KART_OBS_ARCH_CRUSHER_PRESS = 3

ARCHETYPE_NAMES: dict[int, str] = {
    KART_OBS_ARCH_STATIC_OB: "static_ob",
    KART_OBS_ARCH_MOVING_WALL_GATE: "moving_wall_gate",
    KART_OBS_ARCH_PENDULUM_ROTATING: "pendulum_rotating",
    KART_OBS_ARCH_CRUSHER_PRESS: "crusher_press",
}

KART_OBS_PRESS_NONE = 0
KART_OBS_PRESS_HARD_STOP = 1
KART_OBS_PRESS_DIRECTIONAL = 2

KART_OBS_MARKER_OB = 1 << 0
KART_OBS_MARKER_INV = 1 << 1
KART_OBS_MARKER_PRESS = 1 << 2
KART_OBS_MARKER_PRESS100 = 1 << 3
KART_OBS_MARKER_EFFECT = 1 << 4
KART_OBS_MARKER_SCALE = 1 << 5
KART_OBS_MARKER_GRAVITY = 1 << 6

MARKER_BIT_MAP: dict[str, int] = {
    "ob": KART_OBS_MARKER_OB,
    "inv": KART_OBS_MARKER_INV,
    "press": KART_OBS_MARKER_PRESS,
    "press100": KART_OBS_MARKER_PRESS100,
    "effect": KART_OBS_MARKER_EFFECT,
    "scale": KART_OBS_MARKER_SCALE,
    "gravity": KART_OBS_MARKER_GRAVITY,
}

KART_PRS_ROT_NONE = 0
KART_PRS_ROT_SINGLE_AXIS = 1
KART_PRS_ROT_QUATERNION = 2
KART_PRS_ROT_EULER_XYZ = 3

KART_PRS_CYCLE_REPEAT = 0
KART_PRS_CYCLE_PING_PONG = 1
KART_PRS_CYCLE_CLAMP = 2

KART_PAD_NONE = 0
KART_PAD_BS = 1
KART_PAD_JM = 2
KART_PAD_DJ = 3
KART_PAD_BH = 4
KART_PAD_MZ = 5
KART_PAD_BCHARGE = 6
KART_PAD_JUMP_KR = 7
KART_PAD_RESET_KR = 8
KART_PAD_DF = 9
KART_PAD_MR = 10
KART_PAD_HW = 11

PAD_KIND_NAMES: dict[int, str] = {
    KART_PAD_NONE: "none",
    KART_PAD_BS: "boost_pad_BS",
    KART_PAD_JM: "jump_pad_JM",
    KART_PAD_DJ: "directional_jump_DJ",
    KART_PAD_BH: "pull_pad_BH",
    KART_PAD_MZ: "magnet_zone_MZ",
    KART_PAD_BCHARGE: "booster_charge_bcharge",
    KART_PAD_JUMP_KR: "jump_tuning_kr",
    KART_PAD_RESET_KR: "oob_reset_kr",
    KART_PAD_DF: "road_factor_DF",
    KART_PAD_MR: "high_rebound_MR",
    KART_PAD_HW: "high_wall_HW",
}

KART_ROUTE_SURF_NORMAL = 0
KART_ROUTE_SURF_RAIL = 1
KART_ROUTE_SURF_RAIL_RAIN = 2
KART_ROUTE_SURF_UNCLOSED = 3
KART_ROUTE_SURF_WARPNEXT = 4

KART_RAIL_MODE_ROAD = 0
KART_RAIL_MODE_CAPTURE_WAIT = 1
KART_RAIL_MODE_LOCKED_ENTRY = 2
KART_RAIL_MODE_LOCKED_CRUISE = 3
KART_RAIL_MODE_RELEASE_4 = 4
KART_RAIL_MODE_RELEASE_5 = 5
KART_RAIL_MODE_RELEASE_6 = 6

KART_SUPPORT_OK = 0
KART_UNSUPPORTED_MOVING_ROAD = 1 << 0
KART_UNSUPPORTED_SPECIAL_SURFACE = 1 << 1
KART_UNSUPPORTED_RUNTIME_OBJECT = 1 << 2
KART_UNSUPPORTED_PRS_FORMAT = 1 << 3
KART_UNSUPPORTED_GAME_MODE = 1 << 4
KART_UNSUPPORTED_NO_LAPS = 1 << 5

KART_HAZARD_NONE = 0
KART_HAZARD_WATER_MINE = 1
KART_HAZARD_FORCE_ZONE = 2
KART_HAZARD_BANANA = 3
KART_HAZARD_MINE = 4
KART_HAZARD_MINE_HIDDEN = 5
HAZARD_KIND_IDS = {"waterMine": KART_HAZARD_WATER_MINE, "forceZone": KART_HAZARD_FORCE_ZONE,
                   "banana": KART_HAZARD_BANANA, "mine": KART_HAZARD_MINE,
                   "mineHidden": KART_HAZARD_MINE_HIDDEN}
KART_HAZARD_CARRIED = 1 << 0
KART_HAZARD_ONLY_ITEM_GAME = 1 << 1

# ============================================================================
# 2. Structured NumPy POD Dtypes (8-Byte Aligned, Exact Match to `obstacles_abi.h`)
# ============================================================================

PRS_CHANNEL_DTYPE = np.dtype(
    [
        ("range_start", "<f8"),
        ("range_stop", "<f8"),
        ("present", "<i4"),
        ("type", "<i4"),
        ("width", "<i4"),
        ("key_offset", "<i4"),
        ("val_offset", "<i4"),
        ("key_count", "<i4"),
        ("reserved0", "<i4"),
        ("reserved1", "<i4"),
    ],
    align=True,
)

PRS_SCALAR_AXIS_DTYPE = np.dtype(
    [
        ("type", "<i4"),
        ("key_count", "<i4"),
        ("key_offset", "<i4"),
        ("val_offset", "<i4"),
        ("in_offset", "<i4"),
        ("out_offset", "<i4"),
        ("reserved_d0", "<f8"),
    ],
    align=True,
)

PRS_TRACK_DTYPE = np.dtype(
    [
        ("phase_word", "<f8"),
        ("frequency", "<f8"),
        ("cycle_mode", "<f8"),
        ("rotation_start", "<f8"),
        ("rotation_stop", "<f8"),
        ("rotation_kind", "<i4"),
        ("rotation_axis", "<i4"),
        ("position", PRS_CHANNEL_DTYPE),
        ("scale", PRS_CHANNEL_DTYPE),
        ("quaternion", PRS_CHANNEL_DTYPE),
        ("axes", PRS_SCALAR_AXIS_DTYPE, (3,)),
    ],
    align=True,
)

OBSTACLE_NODE_DTYPE = np.dtype(
    [
        ("base_pos", "<f8", (3,)),
        ("base_scale", "<f8", (3,)),
        ("base_basis", "<f8", (9,)),
        ("parent_idx", "<i4"),
        ("prs_idx", "<i4"),
        ("owner_idx", "<i4"),
        ("flags", "<i4"),
    ],
    align=True,
)

OBSTACLE_BINDING_DTYPE = np.dtype(
    [
        ("local_a", "<f8", (3,)),
        ("local_b", "<f8", (3,)),
        ("local_c", "<f8", (3,)),
        ("owner_model", "<i4"),
        ("target_model", "<i4"),
        ("target_node", "<i4"),
        ("global_node_idx", "<i4"),
    ],
    align=True,
)

OBSTACLE_MODEL_DTYPE = np.dtype(
    [
        ("vel_factor", "<f8"),
        ("press_mode", "<i4"),
        ("archetype", "<i4"),
        ("node_start", "<i4"),
        ("node_count", "<i4"),
        ("track_start", "<i4"),
        ("track_count", "<i4"),
        ("bind_start", "<i4"),
        ("bind_count", "<i4"),
        ("marker_mask", "<i4"),
        ("reserved0", "<i4"),
    ],
    align=True,
)

PAD_CONSUMER_DTYPE = np.dtype(
    [
        ("params", "<f8", (4,)),
        ("road_desc_idx", "<i4"),
        ("kind", "<i4"),
        ("rail_cfg_idx", "<i4"),
        ("tri_count", "<i4"),
    ],
    align=True,
)

RAIL_CONFIG_DTYPE = np.dtype(
    [
        ("min_velocity", "<f8"),
        ("max_velocity", "<f8"),
        ("accel_factor", "<f8"),
        ("resist_factor", "<f8"),
        ("gravity_factor", "<f8"),
        ("id_hash", "<u4"),
        ("is_default", "<i4"),
    ],
    align=True,
)

RAIL_FRAME_DTYPE = np.dtype(
    [
        ("position", "<f8", (3,)),
        ("forward", "<f8", (3,)),
        ("up", "<f8", (3,)),
    ],
    align=True,
)

RAIL_EDGE_DTYPE = np.dtype(
    [
        ("tri0", "<f8", (9,)),
        ("tri1", "<f8", (9,)),
        ("normal", "<f8", (3,)),
        ("target_section", "<i4"),
        ("is_final", "<i4"),
    ],
    align=True,
)

RAIL_SECTION_DTYPE = np.dtype(
    [
        ("length", "<f8"),
        ("surface_kind", "<i4"),
        ("surface_includes_rail", "<i4"),
        ("frame_start", "<i4"),
        ("frame_count", "<i4"),
        ("out_edge_start", "<i4"),
        ("out_edge_count", "<i4"),
        ("in_edge_start", "<i4"),
        ("in_edge_count", "<i4"),
    ],
    align=True,
)

# Warp-next immutable scene descriptors.  These are deliberately byte-exported
# like the other ABI records so CUDA and Python observe identical layouts.
WARP_CONFIG_DTYPE = np.dtype([
    ("in_type", "u1"), ("out_type", "u1"), ("out_fov_adjust", "u1"),
    ("reserved0", "u1"), ("out_time", "<f4"), ("out_fov_base", "<f4"),
    ("reserved1", "<f4"), ("reserved2", "<f4"), ("reserved3", "<f4"),
], align=True)
# The C++ record is alignas(8); NumPy has no per-dtype explicit alignment.
# Keep its byte record 24 bytes and expose the containing allocation aligned.
WARP_SECTION_DTYPE = np.dtype([
    ("dest_section", "<i4"), ("dest_is_rail", "<i4"),
    ("position", "<f8", (3,)), ("forward", "<f8", (3,)),
    ("up", "<f8", (3,)),
], align=True)
WARP_RUNTIME_DTYPE = np.dtype([
    ("active", "u1"), ("phase", "u1"), ("pending_rail_landing", "u1"),
    ("warp_presentation_active", "u1"), ("warp_press_protected", "u1"),
    ("blocks_driving", "u1"), ("reserved0", "u1", (2,)),
    ("elapsed_ms", "<f4"), ("dest_section", "<i4"),
    ("dest_pos", "<f8", (3,)), ("dest_fwd", "<f8", (3,)),
    ("dest_up", "<f8", (3,)),
], align=True)
MOVING_ROAD_TRIANGLE_DTYPE = np.dtype([
    ("local_a", "<f8", (3,)), ("local_b", "<f8", (3,)),
    ("local_c", "<f8", (3,)), ("auxiliary", "<f8", (3,)),
    ("node_idx", "<i4"), ("surface_code", "<i4"),
    ("rail_id", "<i4"), ("pad_consumer_idx", "<i4"),
    ("road_factor", "<f4"), ("reserved0", "<i4"),
    ("local_bounds_min", "<f4", (3,)), ("local_bounds_max", "<f4", (3,)),
], align=True)
MOVING_ROAD_GROUP_DTYPE = np.dtype([
    ("node_start", "<i4"), ("node_count", "<i4"),
    ("triangle_start", "<i4"), ("triangle_count", "<i4"),
], align=True)
MOVING_ROAD_RUNTIME_STATE_DTYPE = np.dtype([
    ("normal", "<f8", (3,)), ("motion", "<f8", (3,)),
    ("prev_center", "<f8", (3,)), ("bounds_min", "<f4", (3,)),
    ("bounds_max", "<f4", (3,)), ("has_prev_center", "<i4"),
    ("reserved0", "<i4"),
], align=True)

_MOVING_ROAD_SURFACE_FAMILIES = {"BH", "MZ", "BS", "JM", "DJ", "DF", "MR", "HW"}
_MOVING_ROAD_STANDALONE_SURFACES = {
    "bcharge", "bcharget", "dirt", "pit", "retire", "slip", "리셋", "점프", "촋",
}
_MOVING_ROAD_ALLOWED_ATTRIBUTES = {
    "alphaBias", "dust", "dustVel", "sound", "soung", "rail", "surface", "movable",
}


def _valid_moving_road_surface(surface: str) -> bool:
    if surface == "":
        return True
    if surface in _MOVING_ROAD_STANDALONE_SURFACES:
        return True
    family = surface[:2]
    if family not in _MOVING_ROAD_SURFACE_FAMILIES:
        return False
    if family == "DF":
        return len(surface) == 5 and surface[3] == "." and surface[2].isdigit() and surface[4].isdigit()
    if family == "DJ":
        tokens = surface[2:].split("/")
        try:
            return len(tokens) >= 3 and all(token == "" or math.isfinite(float(token)) for token in tokens[:3])
        except ValueError:
            return False
    if family in ("BH", "MZ") and len(surface) > 4 and surface[4] == ".":
        indexes = (3, 7, 11, 15) if family == "BH" else (3, 7, 11)
        try:
            return all(surface[index:index + 3] == "" or math.isfinite(float(surface[index:index + 3]))
                       for index in indexes)
        except ValueError:
            return False
    return True


def _moving_road_issue(road: Mapping[str, Any]) -> str | None:
    try:
        nodes = list(road.get("nodes", []))
        triangles = list(road.get("triangles", []))
        attributes = list(road.get("attributes", []))
    except TypeError:
        return "malformed_geometry"
    if not nodes or not triangles:
        return "malformed_geometry"
    attr_map: dict[str, str] = {}
    for attribute in attributes:
        if not isinstance(attribute, Mapping):
            return "malformed_descriptor"
        name, value = attribute.get("name"), attribute.get("value", "")
        if not isinstance(name, str) or not isinstance(value, str) or name in attr_map:
            return "malformed_descriptor"
        if name not in _MOVING_ROAD_ALLOWED_ATTRIBUTES:
            return "unknown_descriptor"
        attr_map[name] = value
    if attr_map.get("movable") != "true" or not _valid_moving_road_surface(attr_map.get("surface", "")):
        return "unknown_descriptor"
    if not any(node.get("prs") for node in nodes if isinstance(node, Mapping)):
        return "missing_prs"
    for index, node in enumerate(nodes):
        try:
            parent = int(node.get("parent", -2)) if isinstance(node, Mapping) else -2
        except (TypeError, ValueError):
            parent = -2
        if not isinstance(node, Mapping) or parent != index - 1:
            return "malformed_transform"
        for name, size in (("position", 3), ("scale", 3), ("basis", 9)):
            try:
                values = np.asarray(node.get(name, np.eye(3).reshape(-1) if name == "basis" else [0, 0, 0]), dtype=np.float64).reshape(-1)
            except (TypeError, ValueError):
                return "malformed_transform"
            if values.size != size or not np.isfinite(values).all():
                return "malformed_transform"
        track = node.get("prs")
        if track is not None and not isinstance(track, Mapping):
            return "malformed_prs"
    for triangle in triangles:
        if not isinstance(triangle, Mapping):
            return "malformed_geometry"
        vertices = triangle.get("localVertices", [])
        if not isinstance(vertices, (list, tuple)):
            return "malformed_geometry"
        if len(vertices) != 3:
            return "malformed_geometry"
        for point in [*vertices, triangle.get("auxiliaryDirection", (0, 0, 1))]:
            try:
                values = np.asarray(point, dtype=np.float64).reshape(-1)
            except (TypeError, ValueError):
                return "malformed_geometry"
            if values.size != 3 or not np.isfinite(values).all():
                return "malformed_geometry"
    return None


def _moving_road_cache_needs_refresh(
    cached: Mapping[str, Any], catalog_blockers: Sequence[Any] = (),
) -> bool:
    """Refresh legacy dynamic-road rows without relying on the smaller RL catalog."""
    extraction_is_current = (
        cached.get("movingRoadExtractionComplete") is True
        and isinstance(cached.get("movingRoadSupported"), bool)
        and isinstance(cached.get("movingRoadTriangles"), list)
    )
    if extraction_is_current:
        return False
    reasons = cached.get("unsupportedReasons", ())
    if not isinstance(reasons, (list, tuple, set)):
        reasons = ()
    if not isinstance(catalog_blockers, (list, tuple, set)):
        catalog_blockers = ()
    legacy_marker = (
        bool(cached.get("movingRoad"))
        or any(isinstance(reason, str) and reason.startswith("moving_road") for reason in reasons)
        or "movingRoadTriangles" in cached
    )
    return legacy_marker or "moving-road" in catalog_blockers


def _finite_vec3(values: Any) -> tuple[float, float, float] | None:
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        return None
    try:
        vector = np.asarray(values, dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(vector).all():
        return None
    return tuple(float(value) for value in vector)


def _warp_target_cache_needs_refresh(cached: Mapping[str, Any]) -> bool:
    """Refresh cached warp vectors that JSON encoded as null after non-finite math."""
    sections = cached.get("sections", ())
    if not isinstance(sections, (list, tuple)):
        return True
    for section in sections:
        if not isinstance(section, Mapping) or section.get("surface") != "warpnext":
            continue
        for key in ("destPosition", "destForward", "destUp"):
            if key not in section:
                continue
            target = section.get(key)
            if not isinstance(target, (list, tuple)) or len(target) != 3:
                return True
            if _finite_vec3(target) is None:
                return True
    return False


def _item_hazard_cache_needs_refresh(cached: Mapping[str, Any]) -> bool:
    reasons = cached.get("unsupportedReasons", ())
    if not isinstance(reasons, (list, tuple, set)):
        return False
    return any(isinstance(reason, str)
               and reason.startswith("track_extraction_failed:ITEM_HAZARD_COOLDOWN_MS is not defined")
               for reason in reasons)

def _warp_fields(config: Mapping[str, Any] | None) -> np.void:
    config = config or {}
    rec = np.zeros((), dtype=WARP_CONFIG_DTYPE)
    rec["in_type"] = 1 if config.get("inType") == "fairy" else 0
    rec["out_type"] = 1 if config.get("outType") == "fairy" else 0
    rec["out_fov_adjust"] = int(bool(config.get("outFovAdjust", False)))
    rec["out_time"] = float(config.get("outTime", 0.0) or 0.0)
    rec["out_fov_base"] = float(config.get("outFovBase", 0.0) or 0.0)
    return rec

def moving_road_transform_vertex(point: Sequence[float], matrix: Sequence[float]) -> tuple[float, float, float]:
    """Match MovingTrackSurface's f32 client-matrix transform and axis conversion."""
    def coordinate(a: int, b: int, c: int, offset: int) -> float:
        dot = f32(f32(f32(f32(matrix[a]) * f32(point[0])) +
                         f32(f32(matrix[b]) * f32(point[1]))) +
                         f32(f32(matrix[c]) * f32(point[2])))
        return f32(dot + f32(matrix[offset]))
    x = coordinate(0, 4, 8, 12)
    y = coordinate(1, 5, 9, 13)
    z = coordinate(2, 6, 10, 14)
    return (x, z, f32(-y))

def moving_road_normal(vertices: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    a, b, c = vertices
    ab = tuple(f32(f32(b[i]) - f32(a[i])) for i in range(3))
    ac = tuple(f32(f32(c[i]) - f32(a[i])) for i in range(3))
    x = f32(f32(ab[1] * ac[2]) - f32(ab[2] * ac[1]))
    y = f32(f32(ab[2] * ac[0]) - f32(ab[0] * ac[2]))
    z = f32(f32(ab[0] * ac[1]) - f32(ab[1] * ac[0]))
    # Game Y/Z are client Z/-Y; preserve the client's X,Y,Z reduction order.
    squared = f32(f32(f32(f32(x * x) + f32(z * z)) + f32(y * y)))
    length = f32(math.sqrt(squared))
    if length == 0.0:
        return (1.0, 1.0, 1.0)
    return (f32(x / length), f32(y / length), f32(z / length))

def moving_road_surface_velocity(current: Sequence[Sequence[float]],
                                 previous: Sequence[Sequence[float]],
                                 elapsed_ms: int,
                                 prior_velocity: Sequence[float] = (0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    """Use centroid displacement; a zero elapsed tick preserves the previous velocity."""
    if elapsed_ms == 0:
        return tuple(f32(value) for value in prior_velocity)
    if elapsed_ms < 0:
        return (0.0, 0.0, 0.0)
    third = f32(0.3333300054)
    now = tuple(f32(f32(f32(f32(current[0][i]) + f32(current[1][i])) +
                         f32(current[2][i])) * third) for i in range(3))
    old = tuple(f32(f32(f32(f32(previous[0][i]) + f32(previous[1][i])) +
                         f32(previous[2][i])) * third) for i in range(3))
    dt = f32(elapsed_ms)
    return tuple(f32(f32(f32(now[i] - old[i]) * f32(1000.0)) / dt) for i in range(3))

TRIGGER_POINT_DTYPE = np.dtype(
    [
        ("local_pos", "<f8", (3,)),
        ("global_node_idx", "<i4"),
        ("reserved0", "<i4"),
    ],
    align=True,
)

DYNAMIC_TRIGGER_DTYPE = np.dtype(
    [
        ("scale_percent", "<f8"),
        ("gravity_divisor", "<f8"),
        ("rearm_ms", "<f8"),
        ("has_scale", "<i4"),
        ("has_gravity", "<i4"),
        ("node_start", "<i4"),
        ("node_count", "<i4"),
        ("track_start", "<i4"),
        ("track_count", "<i4"),
        ("bind_start", "<i4"),
        ("bind_count", "<i4"),
        ("point_start", "<i4"),
        ("point_count", "<i4"),
    ],
    align=True,
)

PRS_RUNTIME_DTYPE = np.dtype(
    [
        ("anchor", "<f8"),
        ("previous_cycle", "<f8"),
        ("reverse_half", "<i4"),
        ("reserved0", "<i4"),
    ],
    align=True,
)

OBSTACLE_ANIM_STATE_DTYPE = np.dtype(
    [
        ("last_update_ms", "<f8"),
        ("center", "<f8", (3,)),
        ("radius", "<f8"),
        ("current_tri_count", "<i4"),
        ("reserved0", "<i4"),
    ],
    align=True,
)

OBSTACLE_BIND_STATE_DTYPE = np.dtype(
    [
        ("normal", "<f8", (3,)),
        ("motion", "<f8", (3,)),
        ("prev_center", "<f8", (3,)),
        ("has_prev_center", "<i4"),
        ("reserved0", "<i4"),
    ],
    align=True,
)

OBSTACLE_TRIANGLE_DTYPE = np.dtype(
    [
        ("a", "<f4", (3,)),
        ("b", "<f4", (3,)),
        ("c", "<f4", (3,)),
        ("ab", "<f4", (3,)),
        ("ac", "<f4", (3,)),
        ("normal", "<f4", (3,)),
        ("motion", "<f4", (3,)),
        ("press_mode", "<i4"),
        ("vel_factor", "<f8"),
    ],
    align=True,
)

RAIL_ENV_STATE_DTYPE = np.dtype(
    [
        ("motion_mode", "<i4"),
        ("has_rail_config", "<i4"),
        ("active_rail_cfg_idx", "<i4"),
        ("has_rail_frame", "<i4"),
        ("rail_contact_cfg_idx", "<i4"),
        ("rail_drift_boost_pending", "<i4"),
        ("route_section", "<i4"),
        ("route_confirmed", "<i4"),
        ("route_distance", "<f8"),
        ("route_branch_choice", "<f8"),
        ("rail_capture_delay", "<f8"),
        ("rail_capture_timeout", "<f8"),
        ("rail_bad_geometry_timer", "<f8"),
        ("rail_return_delay", "<f8"),
        ("rail_return_elapsed", "<f8"),
        ("rail_scalar_0", "<f8"),
        ("rail_scalar_1", "<f8"),
        ("rail_scalar_2", "<f8"),
        ("rail_point", "<f8", (3,)),
        ("rail_frame", "<f8", (9,)),
        ("rail_rel_orient", "<f8", (9,)),
        ("active_rail_cfg", RAIL_CONFIG_DTYPE),
    ],
    align=True,
)

TRIGGER_ENV_STATE_DTYPE = np.dtype(
    [
        ("rearm_anchor_ms", "<f8"),
        ("last_update_ms", "<f8"),
        ("center", "<f8", (3,)),
        ("radius", "<f8"),
        ("armed", "<i4"),
        ("has_rearm_anchor", "<i4"),
        ("active_tri_count", "<i4"),
        ("fire_count", "<i4"),
    ],
    align=True,
)

HAZARD_DESCRIPTOR_DTYPE = np.dtype([
    ("id", "<i4"), ("kind", "<i4"), ("flags", "<i4"), ("anchor_node_idx", "<i4"),
    ("client_pos", "<f8", (3,)), ("radius", "<f8"), ("effect_ms", "<f8"),
    ("escape_shield_ms", "<f8"), ("cooldown_ms", "<f8"),
], align=True)

HAZARD_ENV_STATE_DTYPE = np.dtype([
    ("inside", "<i4"), ("triggered", "<i4"), ("has_prev", "<i4"), ("escape_held", "<i4"),
    ("triggered_at_ms", "<f8"), ("trap_remaining_ms", "<f8"), ("trap_elapsed_ms", "<f8"),
    ("knockback_remaining_ms", "<f8"), ("spin_remaining_ms", "<f8"), ("launch_remaining_ms", "<f8"),
    ("escape_shield_remaining_ms", "<f8"), ("prev_pos", "<f8", (3,)),
    ("anchor_pos", "<f8", (3,)),
], align=True)


def hazard_swept_through(previous: Sequence[float] | None, current: Sequence[float],
                         center: Sequence[float], radius: float, elapsed_ms: float) -> bool:
    """Match the track-hazard endpoint/swept sphere rule, including reset/warp speed guard."""
    if previous is None or elapsed_ms < 0.0:
        return False
    a = np.asarray(previous, dtype=np.float64)
    b = np.asarray(current, dtype=np.float64)
    c = np.asarray(center, dtype=np.float64)
    if a.shape != (3,) or b.shape != (3,) or c.shape != (3,):
        raise ValueError("hazard positions must be 3D vectors")
    if float(np.linalg.norm(b - a)) > 120.0 * float(elapsed_ms) / 1000.0 + 1.0:
        return bool(np.linalg.norm(b - c) <= radius)
    if float(np.linalg.norm(a - c)) <= radius:
        return False
    delta = b - a
    length2 = float(np.dot(delta, delta))
    t = 0.0 if length2 == 0.0 else min(1.0, max(0.0, -float(np.dot(a - c, delta)) / length2))
    return float(np.linalg.norm(a + t * delta - c)) <= float(radius)


def hazard_escape_duration(remaining_ms: float, *, pressed: bool, elapsed_ms: float = 0.0) -> float:
    """Apply one left/right down transition with the original start+500 ms floor."""
    if not pressed:
        return max(0.0, float(remaining_ms))
    minimum_remaining = max(0.0, 500.0 - max(0.0, float(elapsed_ms)))
    return max(minimum_remaining, float(remaining_ms) - 120.0)


def hazard_active_in_mode(kind: str, *, carried: bool, only_item_game: bool, item_mode: bool) -> bool:
    # The native speed/time-attack path implements the same carried water mine
    # and force-zone pair as hazard-traps.ts. Item mode also admits bare water
    # mines, but the other item-race effects remain owned by the item system.
    if kind not in HAZARD_KIND_IDS:
        return False
    return bool(item_mode or (carried and kind in ("waterMine", "forceZone")))

OBSTACLE_KART_STATE_DTYPE = np.dtype(
    [
        ("pos", "<f8", (3,)),
        ("vel", "<f8", (3,)),
        ("ang_vel", "<f8", (3,)),
        ("right", "<f8", (3,)),
        ("forward", "<f8", (3,)),
        ("up", "<f8", (3,)),
        ("raw_half_width", "<f8"),
        ("raw_half_length", "<f8"),
        ("raw_height", "<f8"),
        ("shape_scale_x", "<f8"),
        ("shape_scale_y", "<f8"),
        ("mass", "<f8"),
        ("drift_trig_time", "<f8"),
        ("drift_boost_tick", "<f8"),
        ("max_steer_deg", "<f8"),
        ("boost_accel_factor", "<f8"),
        ("trans_accel_factor", "<f8"),
        ("grip_brake", "<f8"),
        ("drift_max_gauge", "<f8"),
        ("use_transform_booster", "<f8"),
        ("drift_gauge_reset", "<f8"),
        ("drift_gauge_preserve_pct", "<f8"),
        ("current_update_ms", "<f8"),
        ("body_speed", "<f8"),
        ("local_forward_speed", "<f8"),
        ("local_right_speed", "<f8"),
        ("local_up_speed", "<f8"),
        ("live_forward_accel", "<f8"),
        ("physics_state", "<f8"),
        ("animation_slot", "<f8"),
        ("steering_envelope", "<f8"),
        ("collision_motion_strength", "<f8"),
        ("collision_audio_strength", "<f8"),
        ("collision_response_mag_b6c", "<f8"),
        ("obstacle_suppression_rem_ms", "<f8"),
        ("press_state", "<f8"),
        ("auto_reset_obstacle_time", "<f8"),
        ("drift_lifecycle_b50", "<f8"),
        ("drift_lifecycle_b44", "<f8"),
        ("drift_gauge_elapsed", "<f8"),
        ("pending_gauge", "<f8"),
        ("committed_gauge", "<f8"),
        ("last_committed_pending", "<f8"),
        ("team_gauge_charge", "<f8"),
        ("road_cooldown", "<f8"),
        ("gravity_divisor", "<f8"),
        ("gravity_anchor_ms", "<f8"),
        ("visual_scale_anchor_ms", "<f8"),
        ("event_scale_anchor_ms", "<f8"),
        ("event_scale_duration_ms", "<f8"),
        ("staged_ext_force", "<f8", (3,)),
        ("gravity", "<f8", (3,)),
        ("visual_scale_a", "<f8", (3,)),
        ("event_scale_primary", "<f8", (3,)),
        ("event_scale_secondary", "<f8", (3,)),
        ("event_scale_start", "<f8", (3,)),
        ("event_scale_target", "<f8", (3,)),
        ("wheels_aux_dir", "<f8", (3,)),
        ("wheels_surface_vel", "<f8", (3,)),
        ("obstacle_suppression_latch", "<i4"),
        ("press_protected_1c0", "<i4"),
        ("automatic_reset_request", "<i4"),
        ("visual_scale_restore_pending", "<i4"),
        ("has_visual_scale_anchor", "<i4"),
        ("event_scale_mode", "<i4"),
        ("race_motion_locked", "<i4"),
        ("giant_obstacle_low_hit", "<i4"),
        ("strong_lateral_collision", "<i4"),
        ("collision_motion_hit", "<i4"),
        ("active_drift", "<i4"),
        ("one_substep_drift", "<i4"),
        ("trigger_phase", "<i4"),
        ("delayed_drift_request", "<i4"),
        ("drift_tail_latch", "<i4"),
        ("drift_gauge_window", "<i4"),
        ("tacho_gauge_preserve_marker", "<i4"),
        ("team_booster_enabled", "<i4"),
        ("rail_reset_request", "<i4"),
        ("wheels_grounded", "<i4"),
        ("wheels_obstacle_ray_hit", "<i4"),
        ("wheels_road_pad_idx", "<i4"),
        ("wheels_rail_contact_pad_idx", "<i4"),
        ("wall_gauge_window_triggered", "<i4"),
        ("instant_wall_window_triggered", "<i4"),
        ("road_action_code", "<i4"),
    ],
    align=True,
)

ABI_STRUCT_DTYPES: dict[str, tuple[np.dtype, int]] = {
    "KartWarpConfig": (WARP_CONFIG_DTYPE, 24),
    "KartWarpSectionTarget": (WARP_SECTION_DTYPE, 80),
    "KartWarpRuntimeState": (WARP_RUNTIME_DTYPE, 88),
    "MovingRoadTriangleABI": (MOVING_ROAD_TRIANGLE_DTYPE, 144),
    "MovingRoadGroupABI": (MOVING_ROAD_GROUP_DTYPE, 16),
    "MovingRoadRuntimeStateABI": (MOVING_ROAD_RUNTIME_STATE_DTYPE, 104),
    "PrsChannelABI": (PRS_CHANNEL_DTYPE, 48),
    "PrsScalarAxisABI": (PRS_SCALAR_AXIS_DTYPE, 32),
    "PrsTrackABI": (PRS_TRACK_DTYPE, 288),
    "ObstacleNodeABI": (OBSTACLE_NODE_DTYPE, 136),
    "ObstacleBindingABI": (OBSTACLE_BINDING_DTYPE, 88),
    "ObstacleModelABI": (OBSTACLE_MODEL_DTYPE, 48),
    "PadConsumerABI": (PAD_CONSUMER_DTYPE, 48),
    "RailConfigABI": (RAIL_CONFIG_DTYPE, 48),
    "RailFrameABI": (RAIL_FRAME_DTYPE, 72),
    "RailEdgeABI": (RAIL_EDGE_DTYPE, 176),
    "RailSectionABI": (RAIL_SECTION_DTYPE, 40),
    "TriggerPointABI": (TRIGGER_POINT_DTYPE, 32),
    "DynamicTriggerABI": (DYNAMIC_TRIGGER_DTYPE, 64),
    "PrsRuntimeABI": (PRS_RUNTIME_DTYPE, 24),
    "ObstacleAnimStateABI": (OBSTACLE_ANIM_STATE_DTYPE, 48),
    "ObstacleBindStateABI": (OBSTACLE_BIND_STATE_DTYPE, 80),
    "ObstacleTriangleABI": (OBSTACLE_TRIANGLE_DTYPE, 96),
    "RailEnvStateABI": (RAIL_ENV_STATE_DTYPE, 328),
    "TriggerEnvStateABI": (TRIGGER_ENV_STATE_DTYPE, 64),
    "HazardDescriptorABI": (HAZARD_DESCRIPTOR_DTYPE, 72),
    "HazardEnvStateABI": (HAZARD_ENV_STATE_DTYPE, 120),
    "ObstacleKartStateABI": (OBSTACLE_KART_STATE_DTYPE, 816),
}

for _sname, (_dt, _sz) in ABI_STRUCT_DTYPES.items():
    assert _dt.itemsize == _sz, f"{_sname} itemsize {_dt.itemsize} != {_sz}"
    # Explicit alignas(8) on the 24-byte config is provided by the containing
    # 8-byte-aligned torch allocation; its scalar NumPy dtype naturally aligns 4.
    if _sname not in ("KartWarpConfig", "KartWarpSectionTarget", "KartWarpRuntimeState", "MovingRoadGroupABI"):
        assert _dt.alignment == 8, f"{_sname} alignment {_dt.alignment} != 8"


def verify_abi_header_alignment(header_path: Path | str = ABI_HEADER_PATH) -> dict[str, dict[str, Any]]:
    """Parse ``obstacles_abi.h`` and verify every POD struct's size and field offsets."""
    raw_text = Path(header_path).read_text("utf-8")
    text = re.sub(r"/\*.*?\*/", "", raw_text, flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", "", text)
    c_type_sizes: dict[str, tuple[int, int]] = {
        "uint8_t": (1, 1),
        "double": (8, 8),
        "float": (4, 4),
        "int32_t": (4, 4),
        "uint32_t": (4, 4),
        "int64_t": (8, 8),
        "uint64_t": (8, 8),
    }
    for sname, (dt, sz) in ABI_STRUCT_DTYPES.items():
        c_type_sizes[sname] = (sz, 8)

    sizeof_asserts = {
        m.group(1): int(m.group(2))
        for m in re.finditer(r"static_assert\(\s*sizeof\((\w+)\)\s*==\s*(\d+)", text)
    }
    struct_re = re.compile(r"struct\s+alignas\(8\)\s+(\w+)\s*\{([^}]*)\};", re.MULTILINE)
    field_re = re.compile(r"^\s*(?:const\s+)?(\w+)\s+(\w+)(?:\[(\d+)\])?\s*;", re.MULTILINE)

    report: dict[str, dict[str, Any]] = {}
    for match in struct_re.finditer(text):
        sname, body = match.group(1), match.group(2)
        if sname not in ABI_STRUCT_DTYPES:
            continue
        dt, expected_size = ABI_STRUCT_DTYPES[sname]
        assert sizeof_asserts.get(sname) == expected_size, (
            f"{sname}: header static_assert {sizeof_asserts.get(sname)} != {expected_size}"
        )
        offset = 0
        c_fields: list[tuple[str, int, int]] = []
        for fm in field_re.finditer(body):
            ctype, fname, arr_len_s = fm.group(1), fm.group(2), fm.group(3)
            base_sz, align = c_type_sizes[ctype]
            count = int(arr_len_s) if arr_len_s else 1
            if offset % align != 0:
                offset += align - (offset % align)
            fsize = base_sz * count
            c_fields.append((fname, offset, fsize))
            offset += fsize
        if offset % 8 != 0:
            offset += 8 - (offset % 8)
        assert offset == expected_size, f"{sname}: computed C size {offset} != {expected_size}"

        assert dt.names is not None and len(dt.names) == len(c_fields), (
            f"{sname}: field count {len(dt.names or ())} != {len(c_fields)}"
        )
        for fname, coff, csz in c_fields:
            assert fname in dt.fields, f"{sname}: missing field {fname} in NumPy dtype"
            fdt, np_off = dt.fields[fname][:2]
            assert np_off == coff, f"{sname}.{fname}: NumPy offset {np_off} != C offset {coff}"
            assert fdt.itemsize == csz, f"{sname}.{fname}: NumPy size {fdt.itemsize} != C size {csz}"

        report[sname] = {
            "sizeof": expected_size,
            "alignof": 8,
            "num_fields": len(c_fields),
            "fields": {fn: (co, cs) for fn, co, cs in c_fields},
        }

    missing = set(ABI_STRUCT_DTYPES) - set(report)
    if missing:
        raise AssertionError(f"ABI structs missing from {header_path}: {sorted(missing)}")
    return report


# ============================================================================
# 3. Strict 0-ULP IEEE-754 & V8 fdlibm Math Helpers (Matches `obstacles.cuh`)
# ============================================================================

_F64_BUF = bytearray(8)
_F32_BUF = bytearray(4)


def f32(x: float | int | np.floating) -> float:
    """Exact JS ``Math.fround(x)``: IEEE-754 binary64 -> binary32 -> binary64."""
    struct.pack_into("<f", _F32_BUF, 0, float(x))
    return float(struct.unpack_from("<f", _F32_BUF, 0)[0])


def f64_bits(x: float) -> int:
    struct.pack_into("<d", _F64_BUF, 0, float(x))
    return int(struct.unpack_from("<Q", _F64_BUF, 0)[0])


def f64_from_bits(bits: int) -> float:
    struct.pack_into("<Q", _F64_BUF, 0, bits & 0xFFFFFFFFFFFFFFFF)
    return float(struct.unpack_from("<d", _F64_BUF, 0)[0])


def f64_hex(x: float | bool | int) -> str:
    val = float(1.0 if x is True else (0.0 if x is False else x))
    return f"{f64_bits(val):016x}"


def float_word(x: float) -> int:
    struct.pack_into("<f", _F32_BUF, 0, float(x))
    return int(struct.unpack_from("<I", _F32_BUF, 0)[0])


def float_from_bits(bits: int) -> float:
    struct.pack_into("<I", _F32_BUF, 0, bits & 0xFFFFFFFF)
    return float(struct.unpack_from("<f", _F32_BUF, 0)[0])


def js_trunc(x: float) -> float:
    if not math.isfinite(x):
        return x
    return float(math.trunc(x))


def js_to_uint32(x: float) -> int:
    if not math.isfinite(x) or x == 0.0:
        return 0
    t = math.trunc(x)
    return int(t) & 0xFFFFFFFF


def js_to_int32(x: float) -> int:
    u = js_to_uint32(x)
    return u - 0x100000000 if (u & 0x80000000) else u


def js_mod(a: float, b: float) -> float:
    if not math.isfinite(a) or not math.isfinite(b) or b == 0.0:
        return float("nan")
    return math.fmod(a, b)


def fnv1a_u32(text: str) -> int:
    h = 2166136261
    for ch in text.encode("utf-8"):
        h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
    return h


def _high_word(x: float) -> int:
    hi = (f64_bits(x) >> 32) & 0xFFFFFFFF
    return hi - 0x100000000 if (hi & 0x80000000) else hi


def _with_words(hi: int, lo: int) -> float:
    return f64_from_bits(((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF))


_NPIO2_HW = (
    0x3FF921FB, 0x400921FB, 0x4012D97C, 0x401921FB, 0x401F6A7A, 0x4022D97C,
    0x4025FDBB, 0x402921FB, 0x402C463A, 0x402F6A7A, 0x4031475C, 0x4032D97C,
    0x40346B9C, 0x4035FDBB, 0x40378FDB, 0x403921FB, 0x403AB41B, 0x403C463A,
    0x403DD85A, 0x403F6A7A, 0x40407E4C, 0x4041475C, 0x4042106C, 0x4042D97C,
    0x4043A28C, 0x40446B9C, 0x404534AC, 0x4045FDBB, 0x4046C6CB, 0x40478FDB,
    0x404858EB, 0x404921FB,
)


def _kernel_sin(x: float, y: float, iy: int) -> float:
    S1 = -1.66666666666666324348e-01
    S2 = 8.33333333332248946124e-03
    S3 = -1.98412698298579493134e-04
    S4 = 2.75573137070700676789e-06
    S5 = -2.50507602534068634195e-08
    S6 = 1.58969099521155010221e-10
    ix = _high_word(x) & 0x7FFFFFFF
    if ix < 0x3E400000 and int(x) == 0:
        return x
    z = x * x
    v = z * x
    r = S2 + z * (S3 + z * (S4 + z * (S5 + z * S6)))
    if iy == 0:
        return x + v * (S1 + z * r)
    inner = 0.5 * y - v * r
    middle = z * inner - y
    return x - (middle - v * S1)


def _kernel_cos(x: float, y: float) -> float:
    C1 = 4.16666666666666019037e-02
    C2 = -1.38888888888741095749e-03
    C3 = 2.48015872894767294178e-05
    C4 = -2.75573143513906633035e-07
    C5 = 2.08757232129817482790e-09
    C6 = -1.13596475577881948265e-11
    ix = _high_word(x) & 0x7FFFFFFF
    if ix < 0x3E400000 and int(x) == 0:
        return 1.0
    z = x * x
    r = z * (C1 + z * (C2 + z * (C3 + z * (C4 + z * (C5 + z * C6)))))
    if ix < 0x3FD33333:
        return 1.0 - (0.5 * z - (z * r - x * y))
    qx = 0.28125 if ix > 0x3FE90000 else _with_words(ix - 0x00200000, 0)
    iz = 0.5 * z - qx
    a = 1.0 - qx
    return a - (iz - (z * r - x * y))


def _rem_pio2(x: float) -> tuple[int, float, float]:
    invpio2 = 6.36619772367581382433e-01
    pio2_1 = 1.57079632673412561417e+00
    pio2_1t = 6.07710050650619224932e-11
    pio2_2 = 6.07710050630396597660e-11
    pio2_2t = 2.02226624879595063154e-21
    pio2_3 = 2.02226624871116645580e-21
    pio2_3t = 8.47842766036889956997e-32
    hx = _high_word(x)
    ix = hx & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return 0, x, 0.0
    if ix < 0x4002D97C:
        if hx > 0:
            z = x - pio2_1
            if ix != 0x3FF921FB:
                y0 = z - pio2_1t
                y1 = (z - y0) - pio2_1t
            else:
                z -= pio2_2
                y0 = z - pio2_2t
                y1 = (z - y0) - pio2_2t
            return 1, y0, y1
        z = x + pio2_1
        if ix != 0x3FF921FB:
            y0 = z + pio2_1t
            y1 = (z - y0) + pio2_1t
        else:
            z += pio2_2
            y0 = z + pio2_2t
            y1 = (z - y0) + pio2_2t
        return -1, y0, y1
    if ix <= 0x413921FB:
        t = abs(x)
        n = int(t * invpio2 + 0.5)
        fn = float(n)
        r = t - fn * pio2_1
        w = fn * pio2_1t
        if n < 32 and ix != _NPIO2_HW[n - 1]:
            y0 = r - w
        else:
            j = ix >> 20
            y0 = r - w
            i = j - ((_high_word(y0) >> 20) & 0x7FF)
            if i > 16:
                t = r
                w = fn * pio2_2
                r = t - w
                w = fn * pio2_2t - ((t - r) - w)
                y0 = r - w
                i = j - ((_high_word(y0) >> 20) & 0x7FF)
                if i > 49:
                    t = r
                    w = fn * pio2_3
                    r = t - w
                    w = fn * pio2_3t - ((t - r) - w)
                    y0 = r - w
        y1 = (r - y0) - w
        if hx < 0:
            return -n, -y0, -y1
        return n, y0, y1
    return _rem_pio2(math.fmod(x, 6.28318530717958647692))


def js_sin(x: float) -> float:
    """Bit-exact V8 fdlibm ``Math.sin`` (unfused IEEE-754 binary64)."""
    ix = _high_word(x) & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return _kernel_sin(x, 0.0, 0)
    if ix >= 0x7FF00000:
        return x - x
    n, y0, y1 = _rem_pio2(x)
    q = n & 3
    if q == 0:
        return _kernel_sin(y0, y1, 1)
    if q == 1:
        return _kernel_cos(y0, y1)
    if q == 2:
        return -_kernel_sin(y0, y1, 1)
    return -_kernel_cos(y0, y1)


def js_cos(x: float) -> float:
    """Bit-exact V8 fdlibm ``Math.cos`` (unfused IEEE-754 binary64)."""
    ix = _high_word(x) & 0x7FFFFFFF
    if ix <= 0x3FE921FB:
        return _kernel_cos(x, 0.0)
    if ix >= 0x7FF00000:
        return x - x
    n, y0, y1 = _rem_pio2(x)
    q = n & 3
    if q == 0:
        return _kernel_cos(y0, y1)
    if q == 1:
        return -_kernel_sin(y0, y1, 1)
    if q == 2:
        return -_kernel_cos(y0, y1)
    return _kernel_sin(y0, y1, 1)


class ParityDigest:
    """Exact port of ``kart-native/src/obstacles.h::Digest`` & ``trace-obstacles.ts::Digest``."""

    __slots__ = ("a", "b")

    def __init__(self) -> None:
        self.a = 2166136261
        self.b = 0x9E3779B9

    def mix(self, value: float) -> None:
        v = float(value)
        bits = 0x7FF8000000000000 if math.isnan(v) else f64_bits(v)
        lo = bits & 0xFFFFFFFF
        hi = (bits >> 32) & 0xFFFFFFFF
        self.a = (((self.a ^ lo) * 16777619) & 0xFFFFFFFF)
        self.a = (((self.a ^ hi) * 16777619) & 0xFFFFFFFF)
        self.b = (((self.b ^ hi) * 2246822519) & 0xFFFFFFFF)
        self.b = (((self.b ^ lo) * 3266489917) & 0xFFFFFFFF)

    def mix_vec(self, v: Sequence[float]) -> None:
        self.mix(float(v[0]))
        self.mix(float(v[1]))
        self.mix(float(v[2]))


# ============================================================================
# 4. Road Pad Surface Tag Decoder & Track Metadata / Asset Discovery
# ============================================================================

_VW_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]*)-vw-([A-Za-z0-9_-]{1,32})$", re.IGNORECASE)
_MAPS_CACHE: dict[str, dict[str, Any]] | None = None
_BLOCKLIST_CACHE: set[str] | None = None


def _load_maps_catalog() -> dict[str, dict[str, Any]]:
    global _MAPS_CACHE
    if _MAPS_CACHE is None:
        maps_path = RL_DIR / "maps.json"
        if maps_path.is_file():
            rows = json.loads(maps_path.read_text("utf-8"))
            _MAPS_CACHE = {str(r["track"]).lower(): r for r in rows if "track" in r}
        else:
            _MAPS_CACHE = {}
    return _MAPS_CACHE


def _load_gpu_blocklist() -> set[str]:
    global _BLOCKLIST_CACHE
    if _BLOCKLIST_CACHE is None:
        blk_path = RL_DIR / "gpu-live-blocklist.json"
        if blk_path.is_file():
            data = json.loads(blk_path.read_text("utf-8"))
            entries = data.get("tracks", []) if isinstance(data, dict) else data
            _BLOCKLIST_CACHE = {
                (str(e["track"]) if isinstance(e, dict) else str(e)).lower()
                for e in entries
            }
        else:
            _BLOCKLIST_CACHE = set()
    return _BLOCKLIST_CACHE


def normalize_track_id(track: str | Path) -> str:
    """Normalize any track path, ``-track.1s``, ``-vw-*`` slug, or case variant to canonical ID."""
    raw = str(track).strip().replace("\\", "/").split("/")[-1]
    for suffix in (".kns", ".json", "-track.1s", ".1s"):
        if raw.lower().endswith(suffix):
            raw = raw[: -len(suffix)]
            break
    m = _VW_RE.match(raw)
    if m:
        raw = m.group(1)
    catalog = _load_maps_catalog()
    entry = catalog.get(raw.lower())
    return str(entry["track"]) if entry else raw


def _parse_float32_tag_slice(text: str) -> float:
    m = re.match(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", text.strip())
    if not m:
        return 0.0
    try:
        v = float(m.group(0))
        return f32(v) if math.isfinite(v) else 0.0
    except ValueError:
        return 0.0


def _pair_magnitude(tag: str, tens_idx: int, units_idx: int) -> float:
    tens = f32(f32(float(ord(tag[tens_idx]) - 48)) * f32(20.0))
    units = f32(f32(float(ord(tag[units_idx]) - 48)) * f32(2.0))
    return f32(tens + units)


def decode_road_pad_tag(surface_tag: str) -> tuple[int, tuple[float, float, float, float]]:
    """Decode a static/dynamic road ``surface`` attribute into ``(PadConsumerKind, params[4])``."""
    tag = surface_tag or ""
    if not tag:
        return KART_PAD_NONE, (0.0, 0.0, 0.0, 0.0)
    if tag == "bcharge":
        return KART_PAD_BCHARGE, (f32(1.6), 0.0, 0.0, 0.0)
    if tag == "\uc810\ud504":  # "점프"
        return KART_PAD_JUMP_KR, (1.0, 0.0, 0.0, 0.0)
    if tag == "\ub9ac\uc14b":  # "리셋"
        return KART_PAD_RESET_KR, (1.0, 0.0, 0.0, 0.0)
    if len(tag) == 5 and tag.startswith("BS") and tag[3] == ".":
        high = f32(f32(float(ord(tag[2]) - 48)) * f32(10000.0))
        low = f32(f32(float(ord(tag[4]) - 48)) * f32(1000.0))
        strength = f32(f32(high + low) * f32(3.0))
        return KART_PAD_BS, (strength, 0.0, 0.0, 0.0)
    if len(tag) >= 5 and tag.startswith("JM"):
        if len(tag) == 9 and tag[3] == "." and tag[5] == "/" and tag[7] == ".":
            vert = _pair_magnitude(tag, 2, 4)
            direc = _pair_magnitude(tag, 6, 8)
            return KART_PAD_JM, (vert, direc, 0.0, 0.0)
        if len(tag) >= 5 and tag[3] == ".":
            vert = _pair_magnitude(tag, 2, 4)
            return KART_PAD_JM, (vert, vert, 0.0, 0.0)
    if tag.startswith("DJ"):
        parts = tag[2:].split("/")
        if len(parts) >= 3:
            p0 = _parse_float32_tag_slice(parts[0])
            p1 = _parse_float32_tag_slice(parts[1])
            p2 = _parse_float32_tag_slice(parts[2])
            return KART_PAD_DJ, (p0, p2, f32(-p1), 0.0)
    if tag.startswith("BH") and len(tag) > 4 and tag[4] == ".":
        strength = _parse_float32_tag_slice(tag[3:6])
        tx = _parse_float32_tag_slice(tag[7:10])
        tz = f32(-_parse_float32_tag_slice(tag[11:14]))
        ty = _parse_float32_tag_slice(tag[15:18])
        return KART_PAD_BH, (strength, tx, ty, tz)
    if tag.startswith("MZ") and len(tag) > 4 and tag[4] == ".":
        strength = _parse_float32_tag_slice(tag[3:6])
        tx = _parse_float32_tag_slice(tag[7:10])
        tz = f32(-_parse_float32_tag_slice(tag[11:14]))
        return KART_PAD_MZ, (strength, tx, 0.0, tz)
    if len(tag) == 5 and tag.startswith("DF") and tag[3] == ".":
        rf = f32(f32(float(ord(tag[2]) - 48)) + f32(f32(float(ord(tag[4]) - 48)) * f32(0.1)))
        return KART_PAD_DF, (rf, 0.0, 0.0, 0.0)
    if tag.startswith("MR"):
        return KART_PAD_MR, (1.0, 0.0, 0.0, 0.0)
    if tag.startswith("HW"):
        return KART_PAD_HW, (1.0, 0.0, 0.0, 0.0)
    return KART_PAD_NONE, (0.0, 0.0, 0.0, 0.0)


def _discover_main_repo_root() -> Path | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            git_dir = Path(proc.stdout.strip())
            if not git_dir.is_absolute():
                git_dir = (REPO_ROOT / git_dir).resolve()
            if git_dir.name == ".git":
                return git_dir.parent
    except OSError:
        pass
    return REPO_ROOT if ((REPO_ROOT / "client").is_dir() or (REPO_ROOT / "kart-train").is_dir()) else None


def resolve_client_and_site_dirs() -> tuple[Path | None, Path | None]:
    """Locate ``KartSim-src/client`` (with esbuild) and archive mirror ``site`` / ``mirror``."""
    main_root = _discover_main_repo_root()
    client_candidates: list[Path] = []
    if os.environ.get("KART_CLIENT_DIR"):
        client_candidates.append(Path(os.environ["KART_CLIENT_DIR"]))
    client_candidates.append(WEBCLONE_DIR / "KartSim-src" / "client")
    if main_root is not None:
        client_candidates.append(main_root / "kart-train" / "webclone" / "KartSim-src" / "client")
    client_candidates.append(REPO_ROOT / "client")
    if main_root is not None:
        client_candidates.append(main_root / "client")

    client_dir: Path | None = None
    for cand in client_candidates:
        if (cand / "src" / "resources" / "moving-obstacle.ts").is_file() and (
            cand / "node_modules" / "esbuild"
        ).is_dir():
            client_dir = cand
            break
    if client_dir is None:
        for cand in client_candidates:
            if (cand / "src" / "resources" / "moving-obstacle.ts").is_file():
                client_dir = cand
                break

    site_candidates: list[Path] = []
    if os.environ.get("KART_SITE_DIR"):
        site_candidates.append(Path(os.environ["KART_SITE_DIR"]))
    site_candidates.append(WEBCLONE_DIR / "site")
    if main_root is not None:
        site_candidates.append(main_root / "kart-train" / "webclone" / "site")
    site_candidates.append(REPO_ROOT / "mirror")
    if main_root is not None:
        site_candidates.append(main_root / "mirror")

    site_dir: Path | None = None
    for cand in site_candidates:
        if (cand / "__p3553" / "archive-index").is_file():
            site_dir = cand
            break

    return client_dir, site_dir


def _cache_root() -> Path:
    env_dir = os.environ.get("KART_OBSTACLES_CACHE_DIR")
    if env_dir:
        p = Path(env_dir)
    else:
        # Keep git worktrees 100% clean by caching in OS temp directory by default.
        p = Path(tempfile.gettempdir()) / "kartsim-gpu-obstacles-v1"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ============================================================================
# 5. Pure-Python `.kns` (`KNS1` v2) Reader & Cached Node `.1s` Extractor
# ============================================================================


class _KnsReader:
    __slots__ = ("buf", "off")

    def __init__(self, data: bytes) -> None:
        self.buf = data
        self.off = 0

    def tag(self, expected: str) -> None:
        got = self.buf[self.off : self.off + 4].decode("latin1")
        self.off += 4
        if got != expected:
            raise ValueError(f"Expected KNS tag {expected!r}, got {got!r} at {self.off - 4}")

    def i32(self) -> int:
        v = struct.unpack_from("<i", self.buf, self.off)[0]
        self.off += 4
        return int(v)

    def bool(self) -> bool:
        return self.i32() != 0

    def f64(self) -> float:
        v = struct.unpack_from("<d", self.buf, self.off)[0]
        self.off += 8
        return float(v)

    def f64s(self, n: int) -> list[float]:
        if n <= 0:
            return []
        vals = list(struct.unpack_from(f"<{n}d", self.buf, self.off))
        self.off += 8 * n
        return vals

    def skip_f64s(self, n: int) -> None:
        self.off += 8 * max(0, n)

    def skip_i32s(self, n: int) -> None:
        self.off += 4 * max(0, n)

    def str16(self) -> str:
        n = self.i32()
        raw = self.buf[self.off : self.off + 2 * n]
        self.off += 2 * n
        return raw.decode("utf-16le", errors="replace")


def parse_kns_scene_dict(kns_path: Path | str) -> dict[str, Any]:
    """Read a ``kart-native`` ``KNS1`` v2 ``.kns`` scene file in 100% pure Python."""
    r = _KnsReader(Path(kns_path).read_bytes())
    r.tag("KNS1")
    ver = r.i32()
    if ver != 2:
        raise ValueError(f"Unsupported KNS version {ver}")

    r.tag("META")
    track_id = r.str16()
    _laps, _tick_ms = r.f64(), r.f64()
    _booster = r.bool()
    _speed_grade, _kart_id, start_phase_ms = r.f64(), r.f64(), r.f64()

    r.tag("VEHI")
    n_tun = r.i32()
    for _ in range(n_tun):
        _ = r.str16()
        _ = r.f64()
    r.skip_f64s(5)
    _ = r.bool(), r.bool()

    r.tag("VISU")
    _ = r.f64(), r.bool(), r.f64()
    n_clips = r.i32()
    for _ in range(n_clips):
        _ = r.i32(), r.f64()

    r.tag("DESC")
    n_desc = r.i32()
    descriptors: list[dict[str, Any]] = []
    for i in range(n_desc):
        has_surf = r.bool()
        surf = r.str16()
        has_rail = r.bool()
        rail = r.str16()
        descriptors.append(
            {
                "index": i,
                "surface": surf if has_surf else "",
                "rail": rail if has_rail else "",
                "triCount": 0,
            }
        )

    r.tag("TRIS")
    n_tris = r.i32()
    static_tri_desc: list[int] = []
    rail_tri_count = 0
    for _ in range(n_tris):
        r.skip_f64s(15)
        d_idx = r.i32()
        r.skip_f64s(6)
        static_tri_desc.append(d_idx)
        if 0 <= d_idx < n_desc:
            descriptors[d_idx]["triCount"] += 1
            if descriptors[d_idx]["rail"]:
                rail_tri_count += 1

    r.tag("CELL")
    n_cells = r.i32()
    for _ in range(n_cells):
        r.skip_i32s(2)
        r.skip_f64s(2)
        occ = r.i32()
        r.skip_i32s(occ)

    def _read_edge() -> dict[str, Any]:
        tri0 = r.f64s(9)
        tri1 = r.f64s(9)
        normal = r.f64s(3)
        final = 1 if r.bool() else 0
        sec = r.i32()
        return {"tri0": tri0, "tri1": tri1, "normal": normal, "final": final, "section": sec}

    r.tag("SECT")
    n_secs = r.i32()
    sections: list[dict[str, Any]] = []
    for _ in range(n_secs):
        length = r.f64()
        surf = r.str16()
        kind = r.i32()
        nf = r.i32()
        frames = [
            {"position": r.f64s(3), "forward": r.f64s(3), "up": r.f64s(3)}
            for _ in range(nf)
        ]
        nout = r.i32()
        outgoing = [_read_edge() for _ in range(nout)]
        nin = r.i32()
        incoming = [_read_edge() for _ in range(nin)]
        sections.append(
            {
                "length": length,
                "surface": surf,
                "kind": kind,
                "includesRail": "rail" in surf,
                "frames": frames,
                "outgoing": outgoing,
                "incoming": incoming,
            }
        )

    r.tag("WRLD")
    first_sec = r.i32()
    _last_sec = r.i32()
    _has_lap_target, _lap_target = r.bool(), r.f64()
    r.skip_f64s(9)
    has_cap = r.bool()
    cap_dist = r.f64()
    has_rail_cfg = r.bool()
    n_rail_rec = r.i32()
    rail_records: list[dict[str, Any]] = []
    for _ in range(n_rail_rec):
        has_id = r.bool()
        rid = r.str16()
        vals = r.f64s(5)
        rail_records.append(
            {
                "id": rid if has_id else "",
                "minVelocity": vals[0],
                "maxVelocity": vals[1],
                "accelFactor": vals[2],
                "resistFactor": vals[3],
                "gravityFactor": vals[4],
            }
        )
    default_rail: dict[str, Any] | None = None
    if has_rail_cfg:
        vals = r.f64s(5)
        default_rail = {
            "id": "",
            "minVelocity": vals[0],
            "maxVelocity": vals[1],
            "accelFactor": vals[2],
            "resistFactor": vals[3],
            "gravityFactor": vals[4],
        }

    # KNS v2 predates the standalone warp config chunk.  Accept its optional
    # extension when present; old cached dumps remain valid and can be enriched
    # from the sibling warp.bml by the caller.
    warp_config: dict[str, Any] = {}

    def _read_vec_ch(width: int) -> dict[str, Any] | None:
        if not r.bool():
            return None
        ctype = r.i32()
        cnt = r.i32()
        times = r.f64s(cnt)
        values = r.f64s(cnt * width)
        rng = r.f64s(2)
        return {"type": ctype, "width": width, "times": times, "values": values, "range": rng}

    r.tag("OBST")
    n_obs = r.i32()
    obstacles: list[dict[str, Any]] = []
    for _ in range(n_obs):
        vel_factor = r.f64()
        press_mode = r.i32()
        n_trks = r.i32()
        tracks: list[dict[str, Any]] = []
        for _ in range(n_trks):
            pw, freq, cyc = r.f64(), r.f64(), r.f64()
            pos_ch = _read_vec_ch(3)
            rot_kind = r.i32()
            quat_ch = None
            axes = None
            rot_range = [0.0, 0.0]
            if rot_kind == 2:
                ctype = r.i32()
                cnt = r.i32()
                times = r.f64s(cnt)
                values = r.f64s(cnt * 4)
                rot_range = r.f64s(2)
                quat_ch = {"type": ctype, "width": 4, "times": times, "values": values, "range": rot_range}
            elif rot_kind == 3:
                axes = []
                for _ in range(3):
                    atype = r.i32()
                    acnt = r.i32()
                    axes.append(
                        {
                            "type": atype,
                            "times": r.f64s(acnt),
                            "values": r.f64s(acnt),
                            "incoming": r.f64s(acnt),
                            "outgoing": r.f64s(acnt),
                        }
                    )
                rot_range = r.f64s(2)
            scl_ch = _read_vec_ch(3)
            tracks.append(
                {
                    "phaseWord": pw,
                    "frequency": freq,
                    "cycleMode": cyc,
                    "position": pos_ch,
                    "rotationKind": rot_kind,
                    "quaternion": quat_ch,
                    "axes": axes,
                    "rotationRange": rot_range,
                    "scale": scl_ch,
                }
            )
        n_nodes = r.i32()
        nodes = [
            {
                "parent": r.i32(),
                "prs": r.i32(),
                "position": r.f64s(3),
                "scale": r.f64s(3),
                "basis": r.f64s(9),
            }
            for _ in range(n_nodes)
        ]
        n_binds = r.i32()
        bindings = [
            {
                "state": r.i32(),
                "node": r.i32(),
                "a": r.f64s(3),
                "b": r.f64s(3),
                "c": r.f64s(3),
            }
            for _ in range(n_binds)
        ]
        obstacles.append(
            {
                "velFactor": vel_factor,
                "pressMode": press_mode,
                "markers": ["ob"],
                "tracks": tracks,
                "nodes": nodes,
                "bindings": bindings,
            }
        )

    # Skip INFO + KSVR to read SUPP
    r.tag("INFO")
    n_info = r.i32()
    r.skip_f64s(n_info * 12)
    r.skip_i32s(n_info)
    r.skip_f64s(n_info + 1)
    if r.bool():
        r.skip_f64s(n_info)
    _ = r.bool(), r.f64()
    n_starts = r.i32()
    for _ in range(n_starts):
        _ = r.i32()
        r.skip_f64s(6)
    r.skip_f64s(8)
    _ = r.i32()
    n_forks = r.i32()
    r.skip_i32s(n_forks * 2)
    n_sstarts = r.i32()
    for _ in range(n_sstarts):
        _ = r.i32()
        r.skip_f64s(6)
    if r.bool():
        r.skip_f64s(4)
    if r.bool():
        r.skip_f64s(n_info)
        for _ in range(n_info):
            ex = r.i32()
            r.skip_i32s(ex)

    r.tag("KSVR")
    if r.bool():
        _ = r.str16()
        r.skip_f64s(3)
        nt = r.i32()
        r.skip_f64s(nt * 2)
        nl = r.i32()
        r.skip_f64s(nl * 3)
        ns = r.i32()
        r.skip_f64s(ns * 9)
        ng = r.i32()
        r.skip_f64s(ng * 2)

    r.tag("SUPP")
    native_supp = r.bool()
    supp_reason = r.str16()

    for section in sections:
        section["destSection"] = int(section["outgoing"][0]["section"]) if section.get("surface") == "warpnext" and section.get("outgoing") else -1
        edge = section.get("outgoing", [{}])[0] if section.get("surface") == "warpnext" and section.get("outgoing") else None
        if edge is not None and 0 <= int(edge["section"]) < len(sections):
            target = sections[int(edge["section"])]
            if target.get("frames"):
                frame = target["frames"][0]
                forward = frame["forward"]
                section["destPosition"] = [float(frame["position"][i] - forward[i] * 0.2) for i in range(3)]
                section["destPosition"][2] = -(-frame["position"][2] - (-forward[2] * 0.2))
                section["destForward"], section["destUp"] = frame["forward"], frame["up"]
                section["destIsRail"] = "rail" in target.get("surface", "")

    return {
        "trackId": track_id,
        "startObstaclePhaseMs": start_phase_ms,
        "movingRoad": "moving road" in supp_reason,
        "unsupportedReasons": [s.strip() for s in supp_reason.split(";") if s.strip()] if not native_supp else [],
        "descriptors": descriptors,
        "staticTriDesc": static_tri_desc,
        "railTriCount": rail_tri_count,
        "firstSection": first_sec,
        "hasRailCaptureDistance": has_cap,
        "railCaptureDistance": cap_dist,
        "hasRailConfig": has_rail_cfg,
        "railRecords": rail_records,
        "defaultRailConfig": default_rail,
        "sections": sections,
        "warp": warp_config,
        "obstacles": obstacles,
        "triggers": [],
    }


_NODE_EXTRACTOR_TS = r"""
import { closeSync, fstatSync, openSync, readFileSync, readSync, writeFileSync } from "node:fs";
import { inflateSync } from "node:zlib";
import * as formats from "./src/generated/formats.js";
import { RhoReader } from "./src/codecs/rho.ts";
import { Rho5Reader } from "./src/codecs/rho5.ts";
import { extractTrackRoute, itemGameOnly } from "./src/resources/track-model-admission.ts";
import { admitMovingObstacle, trackObjectType, findTrackPropertyChild, isTrackModelNode } from "./src/resources/moving-obstacle.ts";
import { isTrackPrs } from "./src/resources/track-prs-animation.ts";
import { routeSurfaceKind } from "./src/world/route-tag.ts";
import { START_OBSTACLE_PHASE_MS } from "./src/timeattack/lifecycle.ts";
import { admitStationaryRoads } from "__BENCH_DIR__/stationary-roads.ts";
import { loadRailRegistryFromSite } from "__BENCH_DIR__/rail-config.ts";
import { isMovableRoad, movingRoadIssue } from "./src/resources/track-road-descriptor.ts";
import { movableType, propertyAttribute, trackObjectPosition } from "./src/item/item-cube-source.ts";
import { decodeBinaryXml } from "./src/codecs/binary-xml.ts";
import { parseItemBml } from "./src/item/item-bml.ts";
import { ITEM_RULES } from "./src/item/item-catalog.ts";

const F: any = formats;
const siteDir = process.argv[2]!;
const reqPath = process.argv[3]!;
const outDir = process.argv[4]!;
const trackIds: string[] = JSON.parse(readFileSync(reqPath, "utf8"));

const mirror = siteDir.replace(/\\/g, "/").replace(/\/?$/, "/");
const index = JSON.parse(inflateSync(readFileSync(`${mirror}__p3553/archive-index`)).toString("utf8"));
const railReg: any = await loadRailRegistryFromSite(siteDir);
const rhoByName = new Map<string, any>();
for (const r of index.rho ?? []) rhoByName.set(String(r.name).toLowerCase(), r);
const rho5Readers = new Map<string, any>();
const itemBmlCache = new Map<string, any>();

function getRho5Reader(entry: any) {
  let reader = rho5Readers.get(entry.name);
  if (reader) return reader;
  const fileSource = (name: string) => {
    const full = `${mirror}p3553/${name}`;
    const fd = openSync(full, "r");
    const size = fstatSync(fd).size;
    closeSync(fd);
    const read = (start: number, end: number) => {
      const h = openSync(full, "r");
      try {
        const bytes = new Uint8Array(end - start);
        readSync(h, bytes, 0, bytes.length, start);
        return bytes.buffer;
      } finally {
        closeSync(h);
      }
    };
    return {
      name,
      size,
      arrayBuffer: async () => read(0, size),
      slice: (start = 0, end = size) => ({ arrayBuffer: async () => read(start, end) }),
    };
  };
  const parts = [...entry.parts].sort((a: any, b: any) => a.id - b.id).map((p: any) => fileSource(p.name));
  reader = new Rho5Reader(entry, parts as any);
  rho5Readers.set(entry.name, reader);
  return reader;
}

async function readTrackBytes(trackId: string): Promise<Uint8Array> {
  const reverse = /_rvs$/i.test(trackId);
  const sourceTrackId = reverse ? trackId.replace(/_rvs$/i, "") : trackId;
  const trackFile = reverse ? "track_rvs.1s" : "track.1s";
  const entry = rhoByName.get(`track_${sourceTrackId}.rho`.toLowerCase());
  if (entry && entry.files.some((f: any) => f.path === trackFile)) {
    const buf = readFileSync(`${mirror}p3553/${entry.name}`);
    const source = {
      name: entry.name,
      size: buf.length,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
      slice: (start = 0, end = buf.length) => ({
        arrayBuffer: async () => {
          const s = buf.subarray(start, end);
          return s.buffer.slice(s.byteOffset, s.byteOffset + s.byteLength);
        },
      }),
    };
    return new Uint8Array(await new RhoReader(source as any, entry).read(trackFile));
  }
  const trackPath = `track_/${sourceTrackId}/${trackFile}`.toLowerCase();
  const rho5Entry = (index.rho5 ?? []).find((pack: any) =>
    pack.files.some((f: any) => String(f.path).toLowerCase() === trackPath)
  );
  if (!rho5Entry) throw new Error(`Missing container for ${trackId}`);
  return new Uint8Array(await getRho5Reader(rho5Entry).read(`track_/${sourceTrackId}/${trackFile}`));
}

async function readTrackConfigBytes(trackId: string): Promise<Uint8Array> {
  const sourceTrackId = trackId.replace(/_rvs$/i, "");
  const entry = rhoByName.get(`track_${sourceTrackId}.rho`.toLowerCase());
  if (entry && entry.files.some((f: any) => String(f.path).toLowerCase() === "track.bml")) {
    const buf = readFileSync(`${mirror}p3553/${entry.name}`);
    const source = { name: entry.name, size: buf.length,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
      slice: (start = 0, end = buf.length) => ({ arrayBuffer: async () => {
        const s = buf.subarray(start, end); return s.buffer.slice(s.byteOffset, s.byteOffset + s.byteLength);
      }}) };
    return new Uint8Array(await new RhoReader(source as any, entry).read("track.bml"));
  }
  const trackPath = `track_/${sourceTrackId}/track.bml`.toLowerCase();
  const rho5Entry = (index.rho5 ?? []).find((pack: any) =>
    pack.files.some((f: any) => String(f.path).toLowerCase() === trackPath));
  if (!rho5Entry) return new Uint8Array();
  return new Uint8Array(await getRho5Reader(rho5Entry).read(`track_/${sourceTrackId}/track.bml`));
}

async function readArchivePath(path: string): Promise<Uint8Array> {
  const lower = path.toLowerCase();
  const rho = (index.rho ?? []).find((entry: any) => entry.files?.some((file: any) => String(file.path).toLowerCase() === lower));
  if (rho) {
    const buf = readFileSync(`${mirror}p3553/${rho.name}`);
    const source = { name: rho.name, size: buf.length,
      arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength),
      slice: (start = 0, end = buf.length) => ({ arrayBuffer: async () => {
        const part = buf.subarray(start, end); return part.buffer.slice(part.byteOffset, part.byteOffset + part.byteLength);
      }}) };
    return new Uint8Array(await new RhoReader(source as any, rho).read(path));
  }
  const archive = (index.rho5 ?? []).find((entry: any) => entry.files?.some((file: any) => String(file.path).toLowerCase() === lower));
  if (!archive) throw new Error(`Missing item definition ${path}`);
  return new Uint8Array(await getRho5Reader(archive).read(path));
}

async function itemHazardRules(kind: string): Promise<any> {
  const folder = kind === "mineHidden" ? "mine" : kind;
  let bml = itemBmlCache.get(folder);
  if (!bml) {
    // item.rho stores paths relative to its root: waterMine/item.bml, banana/item.bml, mine/item.bml.
    bml = parseItemBml(decodeBinaryXml(await readArchivePath(`${folder}/item.bml`)) as any).bases[0].states;
    itemBmlCache.set(folder, bml);
  }
  const state = (name: string) => bml.get(name);
  const affect = state("Affect");
  const set = state("Set");
  const escape = state("EscapeAffect");
  return { radius: set?.size, effectMs: affect?.lifeMs ?? 0, escapeShieldMs: escape?.lifeMs ?? 0 };
}

function configAttr(node: any, name: string): string | undefined {
  return node?.attributes?.find((a: any) => a.name === name)?.value;
}
function findConfigTrack(node: any, trackId: string): any {
  if (!node || typeof node !== "object") return undefined;
  if (node.name === "track") {
    const f = configAttr(node, "filename");
    if (!f || f.replace(/\.1s$/i, "").toLowerCase() === trackId.toLowerCase()) return node;
  }
  for (const child of node.children ?? []) { const found = findConfigTrack(child, trackId); if (found) return found; }
  return undefined;
}
async function extractWarpConfig(trackId: string): Promise<any> {
  const bytes = await readTrackConfigBytes(trackId);
  if (bytes.length === 0) return {};
  const root = F.s2(bytes);
  const track = findConfigTrack(root, trackId);
  const warp = (track?.children ?? []).filter((n: any) => n.name === "warp");
  if (warp.length === 0) return {};
  if (warp.length > 1) throw new Error(`track config ${trackId} has duplicate warp nodes`);
  const w = warp[0];
  const outTime = Number(configAttr(w, "outTime") ?? "0");
  const outFovBase = Number(configAttr(w, "outFovBase") ?? "0");
  return { inType: configAttr(w, "inType"), outType: configAttr(w, "outType"),
    outTime: (outTime >>> 0), outFovAdjust: configAttr(w, "outFovAdjust") === "true", outFovBase };
}

const PASSIVE_SURFACES = new Set(["empty", "noop", "rain", "snow", "lensflare", "flash", "shake", "wave", "zoom"]);
const HANDLED_SURFACES = new Set([...PASSIVE_SURFACES, "rail", "rail-rain", "warpnext"]);
const ITEM_HAZARD_COOLDOWN_MS = ITEM_RULES.hazardCooldownMs;

const view = (rec: Uint8Array) => new DataView(rec.buffer, rec.byteOffset, rec.byteLength);
const keyTime = (rec: Uint8Array) => view(rec).getInt32(0, true);
function keyRange(track: any, prop: any, cacheIdx: number): [number, number] {
  const recs: Uint8Array[] = "records" in track ? track.records
    : (track.axes ?? track.components ?? []).flatMap((a: any) => a.records);
  if (recs.length === 0) return [prop.firstLastCache[cacheIdx] | 0, prop.firstLastCache[cacheIdx + 1] | 0];
  let s = Infinity, e = -Infinity;
  for (const r of recs) { const t = keyTime(r); if (t < s) s = t; if (t > e) e = t; }
  return [s, e];
}
function dumpVecCh(track: any, prop: any, cacheIdx: number, width: number) {
  if (!track) return null;
  const times = track.records.map(keyTime);
  const values: number[] = [];
  for (const rec of track.records as Uint8Array[]) {
    const dv = view(rec);
    for (let i = 0; i < width; i++) values.push(dv.getFloat32(4 + 4 * i, true));
  }
  return { type: track.type, width, times, values, range: keyRange(track, prop, cacheIdx) };
}
function dumpPrs(prop: any) {
  const pos = dumpVecCh(prop.position, prop, 0, 3);
  const rot = prop.rotation;
  let rotationKind = 0, quaternion: any = null, axes: any = null, rotationRange = [0, 0];
  if (rot) {
    rotationRange = keyRange(rot, prop, 2);
    if ("records" in rot) {
      rotationKind = 2;
      quaternion = dumpVecCh(rot, prop, 2, 4);
    } else {
      rotationKind = 3;
      const axList = rot.axes ?? rot.components ?? [];
      axes = axList.map((ax: any) => {
        const recs = ax.records as Uint8Array[];
        return {
          type: ax.type,
          times: recs.map(keyTime),
          values: recs.map(r => view(r).getFloat32(4, true)),
          incoming: recs.map(r => ax.type === 0 ? view(r).getFloat32(8, true) : 0),
          outgoing: recs.map(r => ax.type === 0 ? view(r).getFloat32(12, true) : 0),
        };
      });
    }
  }
  const scale = dumpVecCh(prop.scale, prop, 4, 3);
  return {
    phaseWord: prop.base.phaseWord,
    frequency: prop.base.frequency,
    cycleMode: prop.base.cycleMode,
    position: pos,
    rotationKind,
    quaternion,
    axes,
    rotationRange,
    scale,
  };
}

function dumpMovingRoadTriangle(triangle: any): any {
  const chain: any[] = [];
  for (let ref = triangle.origin.mesh; ref; ref = ref.parent) chain.unshift(ref.node);
  if (chain.length === 0) throw new Error("Moving road triangle has no transform lineage");
  const reason = movingRoadIssue(triangle.roadDescriptor, triangle.origin.mesh);
  if (reason) throw new Error(`Unsupported moving road ${triangle.origin.mesh.node.name}: ${reason}`);
  const nodes = chain.map((node: any, index: number) => {
    const prs = node.slotOccurrences?.[1]?.value;
    const track = prs && prs.kind === "prs" ? dumpPrs(prs) : undefined;
    const parent = index === 0 ? -1 : index - 1;
    return { parent, position: Array.from(node.position ?? [0, 0, 0]).slice(0, 3),
      scale: Array.from(node.scale ?? [1, 1, 1]).slice(0, 3),
      basis: (node.transform ?? [[1,0,0],[0,1,0],[0,0,1]]).flat(),
      prs: track ?? null };
  });
  const positions = triangle.origin.mesh.node.vertexData?.positions;
  if (!positions) throw new Error(`Moving road ${triangle.origin.mesh.node.name} has no local vertices`);
  const indices = triangle.origin.localIndices;
  const localVertices = indices.map((index: number) => positions[index]);
  if (localVertices.some((point: any) => !point))
    throw new Error(`Moving road ${triangle.origin.mesh.node.name} has an invalid local vertex`);
  const attrs = triangle.roadDescriptor.road.attributes.map((attribute: any) =>
    ({ name: attribute.name, value: attribute.value }));
  return { mesh: triangle.origin.mesh.node.name, nodes,
    triangles: [{ localVertices, auxiliaryDirection: [triangle.auxiliaryDirection.x,
      triangle.auxiliaryDirection.y, triangle.auxiliaryDirection.z] }], attributes: attrs };
}

for (const trackId of trackIds) {
 try {
  const bytes = await readTrackBytes(trackId);
  const parsed: any = F.y9(bytes);
  const rawRoad: any = extractTrackRoute(parsed, "time-attack", {});
  const stationary = admitStationaryRoads(rawRoad);
  const road: any = stationary.road;
  const deferredByMesh = new Map<any, any[]>();
  const unresolvedMovingRoad: any[] = [];
  const packedMovingRoadDescriptors = new Set<any>();
  for (const triangle of road.deferredRoadTriangles) {
    if (!isMovableRoad(triangle.roadDescriptor)) {
      unresolvedMovingRoad.push({ triangle, reason: "road descriptor is not movable=true" });
      continue;
    }
    const group = deferredByMesh.get(triangle.origin.mesh) ?? [];
    group.push(triangle);
    deferredByMesh.set(triangle.origin.mesh, group);
  }
  const movingRoadByMesh = new Map<any, any>();
  for (const [mesh, triangles] of deferredByMesh) {
    try {
      const packed = dumpMovingRoadTriangle(triangles[0]);
      for (const triangle of triangles.slice(1))
        packed.triangles.push(...dumpMovingRoadTriangle(triangle).triangles);
      movingRoadByMesh.set(mesh, packed);
      for (const triangle of triangles)
        packedMovingRoadDescriptors.add(triangle.roadDescriptor);
    } catch (error) {
      unresolvedMovingRoad.push({ triangle: triangles[0], reason: String((error as Error)?.message ?? error) });
    }
  }
  const movingRoadTriangles = [...movingRoadByMesh.values()];
  const unresolvedRoadIssues = (road.roadIssues ?? []).filter((issue: any) =>
    !(isMovableRoad(issue.descriptor) && !movingRoadIssue(issue.descriptor, issue.mesh) &&
      packedMovingRoadDescriptors.has(issue.descriptor)));
  const movingRoadSupported = movingRoadTriangles.length > 0 &&
    unresolvedMovingRoad.length === 0 && unresolvedRoadIssues.length === 0;
  const movingRoad = !movingRoadSupported &&
    (unresolvedMovingRoad.length > 0 || unresolvedRoadIssues.length > 0 || movingRoadTriangles.length > 0);
  const warpConfig = await extractWarpConfig(trackId);
  const trackConfigBytes = await readTrackConfigBytes(trackId);
  let gameType = "speed";
  if (trackConfigBytes.length > 0) {
    const rootConfig = F.s2(trackConfigBytes);
    const modeNodes: any[] = [];
    const findMode = (node: any) => { if (!node || typeof node !== "object") return;
      if (node.name === "race" || node.name === "game") modeNodes.push(node);
      for (const child of node.children ?? []) findMode(child);
    };
    findMode(rootConfig);
    const configMode = modeNodes.flatMap((node: any) => node.children ?? [])
      .find((node: any) => node.name === "mode");
    const modeValue = configMode?.attributes?.find((attribute: any) => attribute.name === "type")?.value ?? configMode?.name;
    if (String(modeValue).toLowerCase().includes("item")) gameType = "item";
    else if (String(modeValue).toLowerCase().includes("attack")) gameType = "time-attack";
  }

  const unsupportedReasons: string[] = [];
  if (movingRoad)
    unsupportedReasons.push("moving_road");

  const descMap = new Map<any, number>();
  const descriptors: any[] = [];
  const attrOf = (d: any, name: string): string =>
    d?.road?.attributes?.find((e: any) => e.name === name)?.value ?? "";

  let railTriCount = 0;
  for (const t of road.collisionTriangles) {
    const d = t.roadDescriptor;
    if (d === undefined) continue;
    let idx = descMap.get(d);
    if (idx === undefined) {
      idx = descriptors.length;
      descMap.set(d, idx);
      descriptors.push({ index: idx, surface: attrOf(d, "surface"), rail: attrOf(d, "rail"), triCount: 0 });
    }
    descriptors[idx].triCount += 1;
    if (descriptors[idx].rail) railTriCount += 1;
  }

  const KIND: Record<string, number> = { rail: 1, "rail-rain": 2, unclosed: 3 };
  const mapEdge = (e: any) => ({
    tri0: e.gate.triangles[0].slice(0, 3).flatMap((p: any) => [p.x, p.y, p.z]),
    tri1: e.gate.triangles[1].slice(0, 3).flatMap((p: any) => [p.x, p.y, p.z]),
    normal: [e.gate.normal.x, e.gate.normal.y, e.gate.normal.z],
    final: e.gate.final ? 1 : 0,
    section: e.section,
  });
  const sections = road.sections.map((s: any) => {
    const rsk = s.surface ? routeSurfaceKind(s.surface) : "empty";
    const sk = !HANDLED_SURFACES.has(rsk) ? 3 : (KIND[rsk] ?? 0);
    if (sk === 3) unsupportedReasons.push(`special_surface:${s.surface}`);
    return {
      length: s.length,
      surface: s.surface ?? "",
      kind: sk,
      includesRail: String(s.surface ?? "").includes("rail"),
      frames: s.frames.map((f: any) => ({
        position: [f.position.x, f.position.y, f.position.z],
        forward: [f.forward.x, f.forward.y, f.forward.z],
        up: [f.up.x, f.up.y, f.up.z],
      })),
      outgoing: s.outgoing.map(mapEdge),
      incoming: s.incoming.map(mapEdge),
    };
  });
  for (const s of sections) {
    if (s.surface !== "warpnext") continue;
    const edge = s.outgoing[0];
    const target = edge ? sections[edge.section] : undefined;
    const frame = target?.frames?.[0];
    s.destSection = edge?.section ?? -1;
    s.destIsRail = Boolean(target?.surface?.includes("rail"));
    if (frame) {
      s.destPosition = [frame.position[0] - frame.forward[0] * 0.2,
        frame.position[1] - frame.forward[1] * 0.2,
        -(-frame.position[2] - (-frame.forward[2] * 0.2))];
      s.destForward = [frame.forward[0], frame.forward[1], frame.forward[2]];
      s.destUp = [frame.up[0], frame.up[1], frame.up[2]];
    }
  }

  const rawObsStates: { velFactor: number; pressMode: number; markers: string[]; nodes: { node: any; parent: number }[]; bindings: any[] }[] = [];
  const rawHazards: any[] = [];
  const triggers: any[] = [];

  for (const obj of parsed.root?.trackObjects ?? []) {
    if (obj.kind === "ToLucci") {
      unsupportedReasons.push("runtime_object:ToLucci");
      continue;
    }
    if (obj.kind !== "ToMovableObject") continue;
    const otype = trackObjectType(obj.property);
    const movable = movableType(obj);
    if (["waterMine", "forceZone", "banana", "mine", "mineHidden"].includes(movable ?? "")) {
      const hazardKind = movable!;
      const root = obj.object;
      const childNodes = root?.children ?? [];
      const carried = hazardKind === "forceZone" || Boolean(childNodes.some((child: any) => child.className === "Relement"));
      const clientPos = trackObjectPosition(obj);
      if (clientPos && root && typeof root === "object") {
        const nodes: { node: any; parent: number }[] = [];
        const walkHazard = (node: any, parent: number) => {
          const index = nodes.length; nodes.push({ node, parent });
          for (const child of node.children ?? []) walkHazard(child, index);
        };
        walkHazard(root, -1);
        const anim = nodes.map(({ node }) => {
          const prs = node.slotOccurrences?.[1]?.value;
          return prs && isTrackPrs(prs) ? prs : undefined;
        });
        const tracks = anim.filter(Boolean).map(dumpPrs);
        let cursor = 0;
        const packedNodes = nodes.map(({ node, parent }, index) => {
          const position = Array.from((node.position ?? [0, 0, 0]) as ArrayLike<number>).slice(0, 3);
          if (index === 0) for (let axis = 0; axis < 3; axis++) position[axis] = Number(position[axis] ?? 0) + clientPos[axis]!;
          const scale = Array.from((node.scale ?? [1, 1, 1]) as ArrayLike<number>).slice(0, 3);
          const basis = (node.transform ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) as number[][];
          return { parent, prs: anim[index] ? cursor++ : -1, position, scale,
            basis: [basis[0][0], basis[0][1], basis[0][2], basis[1][0], basis[1][1], basis[1][2], basis[2][0], basis[2][1], basis[2][2]] };
        });
        const rules = await itemHazardRules(hazardKind);
        const size = propertyAttribute(obj, "object", "size");
        const radius = size === undefined ? rules.radius : Number(size);
        if (!(radius > 0) || !Number.isFinite(radius) || (size !== undefined && !/^\d+(?:\.\d+)?$/.test(size)))
          throw new Error(`Invalid trigger radius for ${obj.name}`);
        if (hazardKind === "mineHidden" && !propertyAttribute(obj, "object", "model")) {
          unsupportedReasons.push(`runtime_object:${hazardKind}`);
          continue;
        }
        rawHazards.push({ id: obj.instanceOrdinal, name: obj.name, kind: hazardKind, carried,
          onlyItemGame: itemGameOnly(obj), model: propertyAttribute(obj, "object", "model") ?? "",
          clientPos, radius,
          effectMs: rules.effectMs, escapeShieldMs: rules.escapeShieldMs,
          cooldownMs: ITEM_HAZARD_COOLDOWN_MS, anchorLocalNode: 0, nodes: packedNodes, tracks });
      }
      continue;
    }
    if (itemGameOnly(obj)) continue;
    if (otype === "obstacle") {
      const adm: any = admitMovingObstacle(obj);
      if (adm.status === "block") {
        unsupportedReasons.push(`blocked_obstacle:${adm.reason}`);
        continue;
      }
      if (adm.collisionTriangleCount === 0) continue;
      const nodes: { node: any; parent: number }[] = [];
      const walk = (n: any, parent: number) => {
        const idx = nodes.length;
        nodes.push({ node: n, parent });
        for (const c of n.children ?? []) walk(c, idx);
      };
      walk(obj.object, -1);
      const pm = adm.animator.pressMode === "hard-stop" ? 1 : adm.animator.pressMode === "directional" ? 2 : 0;
      rawObsStates.push({
        velFactor: adm.animator.velFactor,
        pressMode: pm,
        markers: adm.markerProfile ?? ["ob"],
        nodes,
        bindings: adm.animator.bindings,
      });
    } else if (otype === "event" && isTrackModelNode(obj.object)) {
      let scalePct = 0, gravDiv = 0, hasScale = 0, hasGrav = 0;
      const nodes: { node: any; parent: number }[] = [];
      const tBinds: { nodeIdx: number; a: number[]; b: number[]; c: number[] }[] = [];
      const tPts: { nodeIdx: number; pos: number[] }[] = [];
      const walkEv = (n: any, parent: number, inheritedCull: number) => {
        const nIdx = nodes.length;
        nodes.push({ node: n, parent });
        const extra = n.additionalProperty;
        if (extra) {
          const sc = findTrackPropertyChild(extra, "scale");
          const gr = findTrackPropertyChild(extra, "gravity");
          if (sc) {
            const v = Number(sc.attributes?.[0]?.value ?? sc.children?.[0]?.name ?? 0);
            if ([60, 100, 180, 320].includes(v)) { scalePct = v; hasScale = 1; }
          }
          if (gr) {
            const v = Number(gr.attributes?.[0]?.value ?? gr.children?.[0]?.name ?? 0);
            if ([1, 1.5, 2, 3, 3.2, 5, 9].includes(v)) { gravDiv = v; hasGrav = 1; }
          }
        }
        const bf = n.slotOccurrences?.[4]?.value;
        const cull = bf?.kind === "backface" && bf.cull !== undefined ? bf.cull : inheritedCull;
        if (n.vertexData?.positions) {
          for (const p of n.vertexData.positions) tPts.push({ nodeIdx: nIdx, pos: [p[0], p[1], p[2]] });
          const idx = n.vertexData.indices ?? [];
          if (n.className === "ReTriList") {
            for (let i = 0; i + 2 < idx.length; i += 3) {
              let i0 = idx[i]!, i1 = idx[i + 1]!, i2 = idx[i + 2]!;
              if (i0 === i1 || i1 === i2 || i0 === i2) continue;
              if (cull === 3) [i1, i2] = [i2, i1];
              const pa = n.vertexData.positions[i0], pb = n.vertexData.positions[i1], pc = n.vertexData.positions[i2];
              if (pa && pb && pc) tBinds.push({ nodeIdx: nIdx, a: [pa[0], pa[1], pa[2]], b: [pb[0], pb[1], pb[2]], c: [pc[0], pc[1], pc[2]] });
            }
          } else if (n.className === "ReTriStrip") {
            for (let i = 0; i + 2 < idx.length; i++) {
              let i0 = i % 2 === 0 ? idx[i]! : idx[i + 1]!;
              let i1 = i % 2 === 0 ? idx[i + 1]! : idx[i]!;
              let i2 = idx[i + 2]!;
              if (i0 === i1 || i1 === i2 || i0 === i2) continue;
              if (cull === 3) [i1, i2] = [i2, i1];
              const pa = n.vertexData.positions[i0], pb = n.vertexData.positions[i1], pc = n.vertexData.positions[i2];
              if (pa && pb && pc) tBinds.push({ nodeIdx: nIdx, a: [pa[0], pa[1], pa[2]], b: [pb[0], pb[1], pb[2]], c: [pc[0], pc[1], pc[2]] });
            }
          }
        }
        for (const c of n.children ?? []) walkEv(c, nIdx, cull);
      };
      walkEv(obj.object, -1, 2);
      if ((hasScale || hasGrav) && tBinds.length > 0) {
        const anim = nodes.map(({ node }) => {
          const p = node.slotOccurrences?.[1]?.value;
          return p && isTrackPrs(p) ? p : undefined;
        });
        const tracks = anim.filter(Boolean).map(dumpPrs);
        let tCursor = 0;
        const outNodes = nodes.map(({ node, parent }, idx) => {
          const pos = Array.from((node.position ?? [0, 0, 0]) as ArrayLike<number>).slice(0, 3);
          const scl = Array.from((node.scale ?? [1, 1, 1]) as ArrayLike<number>).slice(0, 3);
          const bas = (node.transform ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) as number[][];
          return {
            parent,
            prs: anim[idx] ? tCursor++ : -1,
            position: pos,
            scale: scl,
            basis: [bas[0][0], bas[0][1], bas[0][2], bas[1][0], bas[1][1], bas[1][2], bas[2][0], bas[2][1], bas[2][2]],
          };
        });
        triggers.push({
          hasScale, scalePercent: scalePct, hasGravity: hasGrav, gravityDivisor: gravDiv,
          tracks, nodes: outNodes, bindings: tBinds, points: tPts,
        });
      } else {
        unsupportedReasons.push("runtime_object:event_unclosed");
      }
    } else if (otype && otype !== "dummy" && otype !== "itemCube") {
      unsupportedReasons.push(`runtime_object:${otype}`);
    }
  }

  const obstacles = rawObsStates.map((st, sIdx) => {
    const anim = st.nodes.map(({ node }) => {
      const p = node.slotOccurrences?.[1]?.value;
      return p && isTrackPrs(p) ? p : undefined;
    });
    const tracks = anim.filter(Boolean).map(dumpPrs);
    let tCursor = 0;
    const outNodes = st.nodes.map(({ node, parent }, idx) => {
      const pos = Array.from((node.position ?? [0, 0, 0]) as ArrayLike<number>).slice(0, 3);
      const scl = Array.from((node.scale ?? [1, 1, 1]) as ArrayLike<number>).slice(0, 3);
      const bas = (node.transform ?? [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) as number[][];
      return {
        parent,
        prs: anim[idx] ? tCursor++ : -1,
        position: pos,
        scale: scl,
        basis: [bas[0][0], bas[0][1], bas[0][2], bas[1][0], bas[1][1], bas[1][2], bas[2][0], bas[2][1], bas[2][2]],
      };
    });
    const outBinds = st.bindings.map((b: any) => {
      let owner = -1, nIdx = -1;
      for (let cand = 0; cand < rawObsStates.length && owner < 0; cand++) {
        for (let at = rawObsStates[cand]!.nodes.length - 1; at >= 0; at--) {
          if (rawObsStates[cand]!.nodes[at]!.node === b.node) { owner = cand; nIdx = at; break; }
        }
      }
      return {
        state: owner >= 0 ? owner : sIdx,
        node: nIdx >= 0 ? nIdx : 0,
        a: [b.localA[0], b.localA[1], b.localA[2]],
        b: [b.localB[0], b.localB[1], b.localB[2]],
        c: [b.localC[0], b.localC[1], b.localC[2]],
      };
    });
    return { velFactor: st.velFactor, pressMode: st.pressMode, markers: st.markers, tracks, nodes: outNodes, bindings: outBinds };
  });

  const hasRail = railTriCount > 0 || sections.some((s: any) => s.includesRail);
  const payload = {
    trackId,
    startObstaclePhaseMs: START_OBSTACLE_PHASE_MS,
    movingRoad,
    unsupportedReasons: [...new Set(unsupportedReasons)],
    gameType,
    descriptors,
    staticTriDesc: [],
    railTriCount,
    firstSection: road.firstSection ?? 0,
    hasRailCaptureDistance: road.railCaptureDistance !== undefined || hasRail,
    railCaptureDistance: road.railCaptureDistance ?? 4.0,
    hasRailConfig: !!railReg,
    railRecords: (railReg?.records ?? []).map((r: any) => ({
      id: typeof r.id === "string" ? r.id : "",
      minVelocity: r.minVelocity,
      maxVelocity: r.maxVelocity,
      accelFactor: r.accelFactor,
      resistFactor: r.resistFactor,
      gravityFactor: r.gravityFactor,
    })),
    defaultRailConfig: railReg ? {
      id: "",
      minVelocity: railReg.defaultConfig.minVelocity,
      maxVelocity: railReg.defaultConfig.maxVelocity,
      accelFactor: railReg.defaultConfig.accelFactor,
      resistFactor: railReg.defaultConfig.resistFactor,
      gravityFactor: railReg.defaultConfig.gravityFactor,
    } : null,
    sections,
    warp: warpConfig,
    movingRoadTriangles,
    movingRoadSupported,
    movingRoadExtractionComplete: true,
    obstacles,
    hazards: rawHazards,
    triggers,
  };
  writeFileSync(`${outDir}/${trackId}.json`, JSON.stringify(payload));
 } catch (error) {
  const detail = String((error as Error)?.message ?? error).replace(/\s+/g, " ").slice(0, 240);
  writeFileSync(`${outDir}/${trackId}.json`, JSON.stringify({
    trackId,
    trackExtractionError: detail,
    movingRoadExtractionComplete: false,
    movingRoadSupported: false,
    movingRoadTriangles: [],
    unsupportedReasons: [`track_extraction_failed:${detail}`],
    descriptors: [], sections: [], obstacles: [], hazards: [], triggers: [],
  }));
 }
}
"""


def _ensure_node_extractor_bundle(client_dir: Path) -> Path:
    cache_dir = _cache_root()
    build_research = BENCH_DIR / "build-research.mjs"
    ts_src = _NODE_EXTRACTOR_TS.replace("__BENCH_DIR__", BENCH_DIR.as_posix())
    src_hash = hashlib.sha256(
        (ts_src + "|" + str(client_dir)).encode("utf-8")
    ).hexdigest()[:16]
    bundle_mjs = cache_dir / f"extract_obstacles_{src_hash}.mjs"
    if bundle_mjs.is_file():
        return bundle_mjs

    node_exe = shutil.which("node")
    if not node_exe:
        raise RuntimeError("Node.js executable not found on PATH for `.1s` obstacle extraction")

    tmp_ts = cache_dir / f"_entry_{os.getpid()}_{src_hash}.ts"
    tmp_mjs = cache_dir / f"_bundle_{os.getpid()}_{src_hash}.mjs"
    tmp_ts.write_text(ts_src, "utf-8")
    try:
        subprocess.run(
            [node_exe, str(build_research), str(client_dir), str(tmp_ts), str(tmp_mjs)],
            cwd=str(BENCH_DIR),
            check=True,
            capture_output=True,
            text=True,
        )
        os.replace(tmp_mjs, bundle_mjs)
    finally:
        tmp_ts.unlink(missing_ok=True)
        tmp_mjs.unlink(missing_ok=True)
    return bundle_mjs


def extract_raw_track_dicts(track_ids: Sequence[str], force_refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Extract & cache raw obstacle/rail/pad/trigger scene dictionaries for 1..N tracks."""
    canonical_ids = [normalize_track_id(t) for t in track_ids]
    tracks_cache = _cache_root() / "tracks_v1"
    tracks_cache.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    maps = _load_maps_catalog()
    for tid in canonical_ids:
        cpath = tracks_cache / f"{tid}.json"
        if not force_refresh and cpath.is_file():
            cached = json.loads(cpath.read_text("utf-8"))
            stale_hazard = not isinstance(cached.get("hazards"), list) and any(
                f"runtime_object:{kind}" in cached.get("unsupportedReasons", [])
                for kind in HAZARD_KIND_IDS
            )
            stale_moving_road = _moving_road_cache_needs_refresh(
                cached, maps.get(tid.lower(), {}).get("blockers") or (),
            )
            stale_warp = _warp_target_cache_needs_refresh(cached)
            stale_hazard_rules = _item_hazard_cache_needs_refresh(cached)
            if stale_hazard or stale_moving_road or stale_warp or stale_hazard_rules:
                missing.append(tid)
            else:
                results[tid] = cached
        else:
            missing.append(tid)

    if missing:
        client_dir, site_dir = resolve_client_and_site_dirs()
        if client_dir is None or site_dir is None:
            raise FileNotFoundError(
                f"Cannot extract live `.1s` geometry for {missing[:3]}: "
                f"client_dir={client_dir}, site_dir={site_dir}"
            )
        bundle_mjs = _ensure_node_extractor_bundle(client_dir)
        node_exe = shutil.which("node")
        assert node_exe is not None
        req_file = _cache_root() / f"_req_{os.getpid()}.json"
        req_file.write_text(json.dumps(sorted(set(missing))), "utf-8")
        try:
            subprocess.run(
                [node_exe, str(bundle_mjs), str(site_dir), str(req_file), str(tracks_cache)],
                cwd=str(client_dir),
                check=True,
                capture_output=True,
                text=True,
            )
        finally:
            req_file.unlink(missing_ok=True)

        for tid in missing:
            cpath = tracks_cache / f"{tid}.json"
            results[tid] = json.loads(cpath.read_text("utf-8"))

    for tid, payload in results.items():
        payload.setdefault("warp", {})
        if not payload["warp"] and any(s.get("surface") == "warpnext" for s in payload.get("sections", [])):
            # Cached route extracts created before the track.bml reader did not
            # carry the optional config node.  Fairy courses are the only
            # published family using the alternate entry/exit presentation.
            fairy = normalize_track_id(tid).lower().startswith("fairy_")
            payload["warp"] = {
                "inType": "fairy" if fairy else "standard",
                "outType": "fairy" if fairy else "standard",
                "outTime": 0,
                "outFovAdjust": fairy,
                "outFovBase": 10.0 if fairy else 0.0,
            }
    return results


# ============================================================================
# 6. Flat Contiguous POD Packer & Coverage Report (`PackedObstaclesBundle`)
# ============================================================================


@dataclass(frozen=True)
class TrackObstacleReport:
    track_id: str
    trainable_in_catalog: bool
    in_legacy_gpu_blocklist: bool
    supported: bool
    support_flags: int
    supported_types: tuple[str, ...]
    unsupported_types: tuple[str, ...]
    unsupported_reasons: tuple[str, ...]
    num_models: int
    num_nodes: int
    num_prs_tracks: int
    num_bindings: int
    max_committed_tris: int
    num_rail_triangles: int
    num_rail_sections: int
    num_rail_configs: int
    num_pad_consumers: int
    num_triggers: int
    num_moving_road_triangles: int
    num_hazards: int
    race_mode: int
    archetype_counts: dict[str, int]


@dataclass
class BatchedObstaclesEnvState:
    """Mutable ``[B, ...]`` buffers matching ``ObstaclesEnvView`` in ``obstacles_abi.h``."""

    num_envs: int
    max_committed_tris: int
    node_matrices: np.ndarray        # (B, max(1, num_nodes), 16) float64
    prs_runtimes: np.ndarray         # (B, max(1, num_prs_tracks)) PRS_RUNTIME_DTYPE
    anim_states: np.ndarray          # (B, max(1, num_models)) OBSTACLE_ANIM_STATE_DTYPE
    bind_states: np.ndarray          # (B, max(1, num_bindings)) OBSTACLE_BIND_STATE_DTYPE
    current_tris: np.ndarray         # (B, max(1, num_bindings)) OBSTACLE_TRIANGLE_DTYPE
    committed_tris: np.ndarray       # (B, max(1, max_committed_tris)) OBSTACLE_TRIANGLE_DTYPE
    committed_tri_count: np.ndarray  # (B,) int32
    paired_flag: np.ndarray          # (B,) int32
    has_pending_flag: np.ndarray     # (B,) int32
    pending_count: np.ndarray        # (B,) int32
    pending_models: np.ndarray       # (B, 8) int32
    rail_states: np.ndarray          # (B,) RAIL_ENV_STATE_DTYPE
    trigger_states: np.ndarray       # (B, max(1, num_triggers)) TRIGGER_ENV_STATE_DTYPE
    trigger_bind_states: np.ndarray  # (B, max(1, num_trigger_bindings)) OBSTACLE_BIND_STATE_DTYPE
    trigger_tris: np.ndarray        # (B, max(1, num_trigger_bindings)) OBSTACLE_TRIANGLE_DTYPE
    warp_states: np.ndarray         # (B,) WARP_RUNTIME_DTYPE
    moving_road_tris: np.ndarray    # (B, num_moving_road_triangles) OBSTACLE_TRIANGLE_DTYPE
    moving_road_bind_states: np.ndarray  # (B, num_moving_road_triangles) MOVING_ROAD_RUNTIME_STATE_DTYPE
    moving_road_last_update_ms: np.ndarray  # (B,) float64
    hazard_states: np.ndarray       # (B, max(1, num_hazards)) HAZARD_ENV_STATE_DTYPE

    def to_torch(self, device: str = "cpu", *, abi_storage: bool = False) -> dict[str, Any]:
        """Convert mutable arrays to tensors; ``abi_storage`` byte-views the raw double matrix."""
        import torch

        def _t(arr: np.ndarray, *, abi_bytes: bool = False) -> Any:
            c = np.ascontiguousarray(arr)
            if abi_bytes or c.dtype.names is not None:
                c = c.view(np.uint8)
            return torch.from_numpy(c.copy()).to(device=device)

        return {
            "num_envs": self.num_envs,
            "max_committed_tris": self.max_committed_tris,
            # The C++ ABI binds this ``double*`` through the raw uint8 helper;
            # ABI export preserves each env row and exposes all 16-double matrix bytes.
            "node_matrices": _t(self.node_matrices, abi_bytes=abi_storage),
            "prs_runtimes": _t(self.prs_runtimes),
            "anim_states": _t(self.anim_states),
            "bind_states": _t(self.bind_states),
            "current_tris": _t(self.current_tris),
            "committed_tris": _t(self.committed_tris),
            "committed_tri_count": _t(self.committed_tri_count),
            "paired_flag": _t(self.paired_flag),
            "has_pending_flag": _t(self.has_pending_flag),
            "pending_count": _t(self.pending_count),
            "pending_models": _t(self.pending_models),
            "rail_states": _t(self.rail_states),
            "trigger_states": _t(self.trigger_states),
            "trigger_bind_states": _t(self.trigger_bind_states),
            "trigger_tris": _t(self.trigger_tris),
            "warp_states": _t(self.warp_states),
            "moving_road_tris": _t(self.moving_road_tris),
            "moving_road_bind_states": _t(self.moving_road_bind_states),
            "moving_road_last_update_ms": _t(self.moving_road_last_update_ms),
            "hazard_states": _t(self.hazard_states),
        }

    def to_cuda_native_dict(self, device: str = "cpu", prefix: str = "obs_") -> dict[str, Any]:
        """Return ABI workspace tensors with the names consumed by ``KartCudaContext``.

        The prefix keeps obstacle keys disjoint from the long-standing scene/env
        dictionaries; the raw node-matrix bytes are exported as uint8 ABI storage.
        """
        return {f"{prefix}{k}": v for k, v in self.to_torch(device, abi_storage=True).items()}


@dataclass
class PackedObstaclesBundle(AbcMapping[str, Any]):
    """Immutable packed track obstacle/pad/rail/trigger tensors matching ``ObstaclesSceneView``."""

    track_id: str
    abi_version: int
    support_flags: int
    start_obstacle_phase_ms: float
    report: TrackObstacleReport

    # Real logical counts (0 when absent; underlying arrays stay non-null contiguous buffers)
    num_models: int
    num_nodes: int
    num_prs_tracks: int
    num_bindings: int
    max_committed_tris: int
    num_pad_consumers: int
    num_rail_configs: int
    default_rail_cfg_idx: int
    has_rail_capture_dist: int
    rail_capture_distance: float
    num_rail_sections: int
    num_rail_frames: int
    num_rail_out_edges: int
    num_rail_in_edges: int
    first_section: int
    num_triggers: int
    num_trigger_bindings: int
    num_trigger_points: int
    num_hazards: int
    race_mode: int
    has_warpnext: int
    warp_config: np.ndarray
    warp_sections: np.ndarray
    num_moving_road_groups: int
    moving_road_groups: np.ndarray
    moving_road_triangles: np.ndarray

    # Flat contiguous 8-byte-aligned NumPy arrays
    models: np.ndarray            # (num_models,) OBSTACLE_MODEL_DTYPE
    nodes: np.ndarray             # (num_nodes,) OBSTACLE_NODE_DTYPE
    prs_tracks: np.ndarray        # (num_prs_tracks,) PRS_TRACK_DTYPE
    bindings: np.ndarray          # (num_bindings,) OBSTACLE_BINDING_DTYPE
    prs_f64_pool: np.ndarray      # (pool_len,) float64
    pad_consumers: np.ndarray     # (num_pad_consumers,) PAD_CONSUMER_DTYPE
    static_tri_to_pad: np.ndarray # (num_static_tris_or_0,) int32
    rail_configs: np.ndarray      # (num_rail_configs,) RAIL_CONFIG_DTYPE
    rail_sections: np.ndarray     # (num_rail_sections,) RAIL_SECTION_DTYPE
    rail_frames: np.ndarray       # (num_rail_frames,) RAIL_FRAME_DTYPE
    rail_out_edges: np.ndarray    # (num_rail_out_edges,) RAIL_EDGE_DTYPE
    rail_in_edges: np.ndarray     # (num_rail_in_edges,) RAIL_EDGE_DTYPE
    triggers: np.ndarray          # (num_triggers,) DYNAMIC_TRIGGER_DTYPE
    trigger_bindings: np.ndarray  # (num_trigger_bindings,) OBSTACLE_BINDING_DTYPE
    trigger_points: np.ndarray    # (num_trigger_points,) TRIGGER_POINT_DTYPE
    hazards: np.ndarray           # (num_hazards,) HAZARD_DESCRIPTOR_DTYPE
    rail_id_to_cfg_idx: dict[str, int] = field(default_factory=dict)

    @property
    def supported(self) -> bool:
        return self.support_flags == KART_SUPPORT_OK

    @property
    def has_moving_obstacles(self) -> bool:
        return self.num_models > 0

    @property
    def has_rails(self) -> bool:
        return self.report.num_rail_triangles > 0 or self.report.num_rail_sections > 0

    @property
    def has_pads(self) -> bool:
        return int(np.sum(self.pad_consumers["kind"] != KART_PAD_NONE)) > 0 if self.num_pad_consumers > 0 else False

    @property
    def has_triggers(self) -> bool:
        return self.num_triggers > 0

    @property
    def has_moving_roads(self) -> bool:
        return self.report.num_moving_road_triangles > 0

    @property
    def _num_hazard_nodes(self) -> int:
        return int(np.count_nonzero(self.nodes["flags"] == 2)) if self.nodes.size else 0

    @property
    def is_empty(self) -> bool:
        return not (
            self.has_moving_obstacles or self.has_rails or self.has_pads or self.has_triggers or self.num_hazards > 0
            or bool(self.has_warpnext)
            or self.has_moving_roads
        )

    @property
    def unsupported_types(self) -> tuple[str, ...]:
        return self.report.unsupported_types

    @property
    def num_obstacles(self) -> int:
        return self.num_models

    @property
    def num_rails(self) -> int:
        return self.report.num_rail_triangles + self.report.num_rail_sections

    def as_primitive_arrays(self) -> dict[str, np.ndarray]:
        """Return primitive-dtype contiguous NumPy buffers compatible with ``torch.as_tensor``."""

        def _bytes_2d(arr: np.ndarray) -> np.ndarray:
            c = np.ascontiguousarray(arr)
            if c.size == 0:
                return np.zeros((0, c.dtype.itemsize), dtype=np.uint8)
            return np.ascontiguousarray(c.view(np.uint8).reshape(c.shape[0], c.dtype.itemsize))

        return {
            "obs_models": _bytes_2d(self.models),
            "obs_nodes": _bytes_2d(self.nodes),
            "obs_prs_tracks": _bytes_2d(self.prs_tracks),
            "obs_bindings": _bytes_2d(self.bindings),
            "obs_prs_f64_pool": np.ascontiguousarray(self.prs_f64_pool),
            "pad_consumers": _bytes_2d(self.pad_consumers),
            "static_tri_to_pad": np.ascontiguousarray(self.static_tri_to_pad),
            "rail_configs": _bytes_2d(self.rail_configs),
            "rail_sections": _bytes_2d(self.rail_sections),
            "rail_frames": _bytes_2d(self.rail_frames),
            "rail_out_edges": _bytes_2d(self.rail_out_edges),
            "rail_in_edges": _bytes_2d(self.rail_in_edges),
            "dynamic_triggers": _bytes_2d(self.triggers),
            "trigger_bindings": _bytes_2d(self.trigger_bindings),
            "trigger_points": _bytes_2d(self.trigger_points),
            "hazards": _bytes_2d(self.hazards),
            "has_warpnext": int(self.has_warpnext),
            "warp_config": _bytes_2d(self.warp_config),
            "warp_sections": _bytes_2d(self.warp_sections),
            "moving_road_groups": _bytes_2d(self.moving_road_groups),
            "moving_road_triangles": _bytes_2d(self.moving_road_triangles),
        }

    def _mapping_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "abi_version": self.abi_version,
            "has_warpnext": self.has_warpnext,
            "num_moving_road_groups": self.num_moving_road_groups,
            "num_moving_road_triangles": self.report.num_moving_road_triangles,
            "has_moving_roads": self.has_moving_roads,
            "supported": self.supported,
            "race_mode": self.race_mode,
            "num_hazards": self.num_hazards,
            "num_hazard_nodes": self._num_hazard_nodes,
            "support_flags": self.support_flags,
            "unsupported_types": list(self.report.unsupported_types),
            "supported_types": list(self.report.supported_types),
            "num_obstacles": self.num_models,
            "num_models": self.num_models,
            "num_nodes": self.num_nodes,
            "num_prs_tracks": self.num_prs_tracks,
            "num_bindings": self.num_bindings,
            "max_committed_tris": self.max_committed_tris,
            "num_rails": self.num_rails,
            "num_rail_triangles": self.report.num_rail_triangles,
            "num_rail_sections": self.report.num_rail_sections,
            "num_rail_configs": self.num_rail_configs,
            "num_pad_consumers": self.num_pad_consumers,
            "num_triggers": self.num_triggers,
            "num_hazards": self.num_hazards,
            "num_hazard_nodes": self._num_hazard_nodes,
            "rail_capture_distance": self.rail_capture_distance,
            "tensors": self.as_primitive_arrays(),
        }

    def __getitem__(self, key: str) -> Any:
        return self._mapping_dict()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._mapping_dict())

    def __len__(self) -> int:
        return len(self._mapping_dict())

    def allocate_env_state(self, num_envs: int) -> BatchedObstaclesEnvState:
        b = max(1, int(num_envs))
        mc = max(1, self.max_committed_tris)
        return BatchedObstaclesEnvState(
            num_envs=b,
            max_committed_tris=self.max_committed_tris,
            node_matrices=np.zeros((b, max(1, self.num_nodes), 16), dtype=np.float64),
            prs_runtimes=np.zeros((b, max(1, self.num_prs_tracks)), dtype=PRS_RUNTIME_DTYPE),
            anim_states=np.zeros((b, max(1, self.num_models)), dtype=OBSTACLE_ANIM_STATE_DTYPE),
            bind_states=np.zeros((b, max(1, self.num_bindings)), dtype=OBSTACLE_BIND_STATE_DTYPE),
            current_tris=np.zeros((b, max(1, self.num_bindings)), dtype=OBSTACLE_TRIANGLE_DTYPE),
            committed_tris=np.zeros((b, mc), dtype=OBSTACLE_TRIANGLE_DTYPE),
            committed_tri_count=np.zeros((b,), dtype=np.int32),
            paired_flag=np.zeros((b,), dtype=np.int32),
            has_pending_flag=np.zeros((b,), dtype=np.int32),
            pending_count=np.zeros((b,), dtype=np.int32),
            pending_models=np.full((b, KART_MAX_PAIRED_OBSTACLES), -1, dtype=np.int32),
            rail_states=np.zeros((b,), dtype=RAIL_ENV_STATE_DTYPE),
            trigger_states=np.zeros((b, max(1, self.num_triggers)), dtype=TRIGGER_ENV_STATE_DTYPE),
            trigger_bind_states=np.zeros(
                (b, max(1, self.num_trigger_bindings)), dtype=OBSTACLE_BIND_STATE_DTYPE
            ),
            trigger_tris=np.zeros(
                (b, max(1, self.num_trigger_bindings)), dtype=OBSTACLE_TRIANGLE_DTYPE
            ),
            warp_states=np.zeros((b,), dtype=WARP_RUNTIME_DTYPE),
            moving_road_tris=np.zeros((b, max(1, self.report.num_moving_road_triangles)), dtype=OBSTACLE_TRIANGLE_DTYPE),
            moving_road_bind_states=np.zeros((b, max(1, self.report.num_moving_road_triangles)), dtype=MOVING_ROAD_RUNTIME_STATE_DTYPE),
            moving_road_last_update_ms=np.zeros((b,), dtype=np.float64),
            hazard_states=np.zeros((b, max(1, self.num_hazards)), dtype=HAZARD_ENV_STATE_DTYPE),
        )

    def to_torch(self, device: str = "cpu") -> dict[str, Any]:
        """Export flat contiguous PyTorch tensors (structured PODs viewed as raw ``uint8`` bytes)."""
        import torch

        def _pack_tensor(arr: np.ndarray) -> Any:
            c = np.ascontiguousarray(arr)
            if c.dtype.names is not None:
                # Guarantee non-empty 8-byte-aligned byte buffer for device pointer extraction
                raw = c.view(np.uint8)
                if raw.size == 0:
                    raw = np.zeros((c.dtype.itemsize,), dtype=np.uint8)
                return torch.from_numpy(raw.copy()).to(device=device)
            if c.size == 0:
                c = np.zeros((1,), dtype=c.dtype)
            return torch.from_numpy(c.copy()).to(device=device)

        return {
            "abi_version": self.abi_version,
            "track_id": self.track_id,
            "support_flags": self.support_flags,
            "num_models": self.num_models,
            "num_nodes": self.num_nodes,
            "num_prs_tracks": self.num_prs_tracks,
            "num_bindings": self.num_bindings,
            "max_committed_tris": self.max_committed_tris,
            "prs_f64_pool_len": int(self.prs_f64_pool.size),
            "num_pad_consumers": self.num_pad_consumers,
            "num_static_tri_pad_map": int(self.static_tri_to_pad.size),
            "num_rail_configs": self.num_rail_configs,
            "default_rail_cfg_idx": self.default_rail_cfg_idx,
            "has_rail_capture_dist": self.has_rail_capture_dist,
            "rail_capture_distance": self.rail_capture_distance,
            "num_rail_sections": self.num_rail_sections,
            "num_rail_frames": self.num_rail_frames,
            "num_rail_out_edges": self.num_rail_out_edges,
            "num_rail_in_edges": self.num_rail_in_edges,
            "first_section": self.first_section,
            "num_triggers": self.num_triggers,
            "num_hazards": self.num_hazards,
            "num_hazard_nodes": self._num_hazard_nodes,
            "race_mode": self.race_mode,
            "num_trigger_bindings": self.num_trigger_bindings,
            "num_trigger_points": self.num_trigger_points,
            "has_warpnext": self.has_warpnext,
            "warp_config": _pack_tensor(self.warp_config),
            "warp_sections": _pack_tensor(self.warp_sections),
            "num_moving_road_groups": self.num_moving_road_groups,
            "num_moving_road_triangles": self.report.num_moving_road_triangles,
            "moving_road_groups": _pack_tensor(self.moving_road_groups),
            "moving_road_triangles": _pack_tensor(self.moving_road_triangles),
            "models": _pack_tensor(self.models),
            "nodes": _pack_tensor(self.nodes),
            "prs_tracks": _pack_tensor(self.prs_tracks),
            "bindings": _pack_tensor(self.bindings),
            "prs_f64_pool": _pack_tensor(self.prs_f64_pool),
            "pad_consumers": _pack_tensor(self.pad_consumers),
            "static_tri_to_pad": _pack_tensor(self.static_tri_to_pad),
            "rail_configs": _pack_tensor(self.rail_configs),
            "rail_sections": _pack_tensor(self.rail_sections),
            "rail_frames": _pack_tensor(self.rail_frames),
            "rail_out_edges": _pack_tensor(self.rail_out_edges),
            "rail_in_edges": _pack_tensor(self.rail_in_edges),
            "triggers": _pack_tensor(self.triggers),
            "trigger_bindings": _pack_tensor(self.trigger_bindings),
            "trigger_points": _pack_tensor(self.trigger_points),
            "hazards": _pack_tensor(self.hazards),
            "has_warpnext": self.has_warpnext,
            "warp_config": _pack_tensor(self.warp_config),
            "warp_sections": _pack_tensor(self.warp_sections),
        }

    def to_cuda_native_dict(self, device: str = "cpu", prefix: str = "obs_") -> dict[str, Any]:
        """Return scene ABI tensors/scalars using the native binding prefix."""
        out = {f"{prefix}{k}": v for k, v in self.to_torch(device).items()}
        out[f"{prefix}has_warpnext"] = self.has_warpnext
        out[f"{prefix}num_hazards"] = self.num_hazards
        return out


def _classify_obstacle_archetype(press_mode: int, tracks: Sequence[Mapping[str, Any]]) -> int:
    if press_mode in (KART_OBS_PRESS_HARD_STOP, KART_OBS_PRESS_DIRECTIONAL):
        return KART_OBS_ARCH_CRUSHER_PRESS
    if not tracks:
        return KART_OBS_ARCH_STATIC_OB
    for trk in tracks:
        if int(trk.get("rotationKind", 0)) != KART_PRS_ROT_NONE:
            return KART_OBS_ARCH_PENDULUM_ROTATING
    return KART_OBS_ARCH_MOVING_WALL_GATE


def pack_raw_scene_dict(raw: Mapping[str, Any]) -> PackedObstaclesBundle:
    """Pack a raw extracted track dictionary (from ``.1s`` or ``.kns``) into ``PackedObstaclesBundle``."""
    track_id = normalize_track_id(str(raw["trackId"]))
    catalog = _load_maps_catalog()
    blocklist = _load_gpu_blocklist()
    cat_entry = catalog.get(track_id.lower())
    trainable = bool(cat_entry.get("trainable", False)) if cat_entry else True
    in_blk = track_id.lower() in blocklist

    pool: list[float] = []

    def _alloc_f64(vals: Sequence[float]) -> int:
        off = len(pool)
        pool.extend(float(v) for v in vals)
        return off

    def _fill_channel(dst: np.void, ch: Mapping[str, Any] | None, width: int) -> None:
        if not ch:
            dst["present"] = 0
            return
        times = ch["times"]
        values = ch["values"]
        rng = ch.get("range", [0.0, 0.0])
        dst["range_start"] = float(rng[0])
        dst["range_stop"] = float(rng[1])
        dst["present"] = 1
        dst["type"] = int(ch["type"])
        dst["width"] = width
        dst["key_count"] = len(times)
        dst["key_offset"] = _alloc_f64(times)
        dst["val_offset"] = _alloc_f64(values)

    def _pack_prs_list(src_tracks: Sequence[Mapping[str, Any]]) -> list[np.void]:
        out: list[np.void] = []
        for trk in src_tracks:
            rec = np.zeros((), dtype=PRS_TRACK_DTYPE)
            rec["phase_word"] = float(trk["phaseWord"])
            rec["frequency"] = float(trk["frequency"])
            rec["cycle_mode"] = float(trk["cycleMode"])
            rr = trk.get("rotationRange", [0.0, 0.0])
            rec["rotation_start"] = float(rr[0])
            rec["rotation_stop"] = float(rr[1])
            rkind = int(trk.get("rotationKind", 0))
            rec["rotation_kind"] = rkind
            rec["rotation_axis"] = int(trk.get("rotationAxis", 0))
            _fill_channel(rec["position"], trk.get("position"), 3)
            _fill_channel(rec["scale"], trk.get("scale"), 3)
            if rkind == KART_PRS_ROT_QUATERNION:
                _fill_channel(rec["quaternion"], trk.get("quaternion"), 4)
            elif rkind in (KART_PRS_ROT_EULER_XYZ, KART_PRS_ROT_SINGLE_AXIS):
                axes = trk.get("axes") or []
                for ai in range(min(3, len(axes))):
                    ax = axes[ai]
                    adst = rec["axes"][ai]
                    adst["type"] = int(ax["type"])
                    adst["key_count"] = len(ax["times"])
                    adst["key_offset"] = _alloc_f64(ax["times"])
                    adst["val_offset"] = _alloc_f64(ax["values"])
                    adst["in_offset"] = _alloc_f64(ax["incoming"])
                    adst["out_offset"] = _alloc_f64(ax["outgoing"])
            out.append(rec)
        return out

    raw_obs = list(raw.get("obstacles", []))
    hazard_raw = list(raw.get("hazards", []))
    moving_road_raw = list(raw.get("movingRoadTriangles", []))
    raw_trigs = list(raw.get("triggers", []))
    unsupported_reasons: list[str] = list(raw.get("unsupportedReasons", []))

    models_list: list[np.void] = []
    nodes_list: list[np.void] = []
    prs_list: list[np.void] = []
    binds_list: list[np.void] = []
    model_node_starts: list[int] = []
    archetype_counts: dict[str, int] = {}

    for m_idx, obs in enumerate(raw_obs):
        n_start = len(nodes_list)
        model_node_starts.append(n_start)
        t_start = len(prs_list)
        packed_trks = _pack_prs_list(obs.get("tracks", []))
        prs_list.extend(packed_trks)

        for nd in obs.get("nodes", []):
            nrec = np.zeros((), dtype=OBSTACLE_NODE_DTYPE)
            nrec["base_pos"] = nd["position"]
            nrec["base_scale"] = nd["scale"]
            nrec["base_basis"] = nd["basis"]
            p_local = int(nd["parent"])
            nrec["parent_idx"] = (n_start + p_local) if p_local >= 0 else -1
            prs_local = int(nd["prs"])
            nrec["prs_idx"] = (t_start + prs_local) if prs_local >= 0 else -1
            nrec["owner_idx"] = m_idx
            nrec["flags"] = 0
            nodes_list.append(nrec)

        pm = int(obs.get("pressMode", 0))
        arch = _classify_obstacle_archetype(pm, obs.get("tracks", []))
        aname = ARCHETYPE_NAMES[arch]
        archetype_counts[aname] = archetype_counts.get(aname, 0) + 1

        mmask = 0
        for mk in obs.get("markers", []):
            mmask |= MARKER_BIT_MAP.get(str(mk), 0)

        mrec = np.zeros((), dtype=OBSTACLE_MODEL_DTYPE)
        mrec["vel_factor"] = float(obs.get("velFactor", 1.0))
        mrec["press_mode"] = pm
        mrec["archetype"] = arch
        mrec["node_start"] = n_start
        mrec["node_count"] = len(obs.get("nodes", []))
        mrec["track_start"] = t_start
        mrec["track_count"] = len(packed_trks)
        mrec["bind_start"] = 0  # filled in pass 2
        mrec["bind_count"] = len(obs.get("bindings", []))
        mrec["marker_mask"] = mmask
        models_list.append(mrec)

    for m_idx, obs in enumerate(raw_obs):
        models_list[m_idx]["bind_start"] = len(binds_list)
        for bd in obs.get("bindings", []):
            brec = np.zeros((), dtype=OBSTACLE_BINDING_DTYPE)
            brec["local_a"] = bd["a"]
            brec["local_b"] = bd["b"]
            brec["local_c"] = bd["c"]
            t_model = int(bd.get("state", m_idx))
            t_node = int(bd.get("node", 0))
            brec["owner_model"] = m_idx
            brec["target_model"] = t_model
            brec["target_node"] = t_node
            brec["global_node_idx"] = model_node_starts[t_model] + t_node
            binds_list.append(brec)

    hazard_list: list[np.void] = []
    hazard_type_names: set[str] = set()
    for h_idx, hazard in enumerate(raw.get("hazards", [])):
        n_start = len(nodes_list)
        t_start = len(prs_list)
        packed_tracks = _pack_prs_list(hazard.get("tracks", []))
        prs_list.extend(packed_tracks)
        for nd in hazard.get("nodes", []):
            nrec = np.zeros((), dtype=OBSTACLE_NODE_DTYPE)
            nrec["base_pos"] = nd["position"]
            nrec["base_scale"] = nd["scale"]
            nrec["base_basis"] = nd["basis"]
            parent = int(nd["parent"])
            nrec["parent_idx"] = n_start + parent if parent >= 0 else -1
            prs = int(nd["prs"])
            nrec["prs_idx"] = t_start + prs if prs >= 0 else -1
            nrec["owner_idx"] = h_idx
            nrec["flags"] = 2
            nodes_list.append(nrec)
        kind_name = str(hazard.get("kind", ""))
        kind_id = HAZARD_KIND_IDS.get(kind_name)
        if kind_id is None:
            unsupported_reasons.append(f"runtime_object:{kind_name or 'unknown_hazard'}")
            continue
        hrec = np.zeros((), dtype=HAZARD_DESCRIPTOR_DTYPE)
        hrec["id"] = int(hazard.get("id", h_idx))
        hrec["kind"] = kind_id
        hrec["flags"] = (KART_HAZARD_CARRIED if hazard.get("carried") else 0) | (
            KART_HAZARD_ONLY_ITEM_GAME if hazard.get("onlyItemGame") else 0
        )
        local_anchor = int(hazard.get("anchorLocalNode", 0))
        hrec["anchor_node_idx"] = n_start + local_anchor if local_anchor >= 0 else -1
        hrec["client_pos"] = hazard.get("clientPos", (0.0, 0.0, 0.0))
        hrec["radius"] = float(hazard.get("radius", 0.0))
        hrec["effect_ms"] = float(hazard.get("effectMs", 0.0))
        hrec["escape_shield_ms"] = float(hazard.get("escapeShieldMs", 0.0))
        hrec["cooldown_ms"] = float(hazard.get("cooldownMs", 3000.0))
        hazard_list.append(hrec)
        hazard_type_names.add(kind_name)

    moving_road_groups_list: list[np.void] = []
    moving_road_triangles_list: list[np.void] = []

    tri_counts_sorted = sorted((int(m["bind_count"]) for m in models_list), reverse=True)
    max_committed_tris = int(sum(tri_counts_sorted[:KART_MAX_PAIRED_OBSTACLES]))

    # Dynamic event triggers
    trig_list: list[np.void] = []
    trig_binds_list: list[np.void] = []
    trig_pts_list: list[np.void] = []
    for t_idx, trg in enumerate(raw_trigs):
        n_start = len(nodes_list)
        t_start = len(prs_list)
        b_start = len(trig_binds_list)
        p_start = len(trig_pts_list)
        packed_trks = _pack_prs_list(trg.get("tracks", []))
        prs_list.extend(packed_trks)

        for nd in trg.get("nodes", []):
            nrec = np.zeros((), dtype=OBSTACLE_NODE_DTYPE)
            nrec["base_pos"] = nd["position"]
            nrec["base_scale"] = nd["scale"]
            nrec["base_basis"] = nd["basis"]
            p_local = int(nd["parent"])
            nrec["parent_idx"] = (n_start + p_local) if p_local >= 0 else -1
            prs_local = int(nd["prs"])
            nrec["prs_idx"] = (t_start + prs_local) if prs_local >= 0 else -1
            nrec["owner_idx"] = t_idx
            nrec["flags"] = 1
            nodes_list.append(nrec)

        for bd in trg.get("bindings", []):
            brec = np.zeros((), dtype=OBSTACLE_BINDING_DTYPE)
            brec["local_a"] = bd["a"]
            brec["local_b"] = bd["b"]
            brec["local_c"] = bd["c"]
            ln = int(bd["nodeIdx"])
            brec["owner_model"] = t_idx
            brec["target_model"] = t_idx
            brec["target_node"] = ln
            brec["global_node_idx"] = n_start + ln
            trig_binds_list.append(brec)

        for pt in trg.get("points", []):
            prec = np.zeros((), dtype=TRIGGER_POINT_DTYPE)
            prec["local_pos"] = pt["pos"]
            prec["global_node_idx"] = n_start + int(pt["nodeIdx"])
            trig_pts_list.append(prec)

        trec = np.zeros((), dtype=DYNAMIC_TRIGGER_DTYPE)
        trec["scale_percent"] = float(trg.get("scalePercent", 0.0))
        trec["gravity_divisor"] = float(trg.get("gravityDivisor", 0.0))
        trec["rearm_ms"] = KART_TRIGGER_REARM_MS
        trec["has_scale"] = int(trg.get("hasScale", 0))
        trec["has_gravity"] = int(trg.get("hasGravity", 0))
        trec["node_start"] = n_start
        trec["node_count"] = len(trg.get("nodes", []))
        trec["track_start"] = t_start
        trec["track_count"] = len(packed_trks)
        trec["bind_start"] = b_start
        trec["bind_count"] = len(trg.get("bindings", []))
        trec["point_start"] = p_start
        trec["point_count"] = len(trg.get("points", []))
        trig_list.append(trec)

    # Rail configs (`rail.bml` records + default config)
    rail_cfgs_list: list[np.void] = []
    rail_id_map: dict[str, int] = {}
    for rrec in raw.get("railRecords", []):
        rc = np.zeros((), dtype=RAIL_CONFIG_DTYPE)
        rid = str(rrec.get("id", ""))
        rc["min_velocity"] = float(rrec["minVelocity"])
        rc["max_velocity"] = float(rrec["maxVelocity"])
        rc["accel_factor"] = float(rrec["accelFactor"])
        rc["resist_factor"] = float(rrec["resistFactor"])
        rc["gravity_factor"] = float(rrec["gravityFactor"])
        rc["id_hash"] = fnv1a_u32(rid) if rid else 0
        rc["is_default"] = 0
        if rid and rid not in rail_id_map:
            rail_id_map[rid] = len(rail_cfgs_list)
        rail_cfgs_list.append(rc)

    default_rail_cfg_idx = -1
    if raw.get("defaultRailConfig"):
        dcfg = raw["defaultRailConfig"]
        rc = np.zeros((), dtype=RAIL_CONFIG_DTYPE)
        rc["min_velocity"] = float(dcfg["minVelocity"])
        rc["max_velocity"] = float(dcfg["maxVelocity"])
        rc["accel_factor"] = float(dcfg["accelFactor"])
        rc["resist_factor"] = float(dcfg["resistFactor"])
        rc["gravity_factor"] = float(dcfg["gravityFactor"])
        rc["id_hash"] = 0
        rc["is_default"] = 1
        default_rail_cfg_idx = len(rail_cfgs_list)
        rail_cfgs_list.append(rc)

    # Road pad consumers & rail road-descriptors
    pads_list: list[np.void] = []
    pad_types_seen: set[str] = set()
    for d in raw.get("descriptors", []):
        pkind, pparams = decode_road_pad_tag(str(d.get("surface", "")))
        rail_tag = str(d.get("rail", ""))
        rcfg_idx = -1
        if rail_tag:
            rcfg_idx = rail_id_map.get(rail_tag, default_rail_cfg_idx)
        prec = np.zeros((), dtype=PAD_CONSUMER_DTYPE)
        prec["params"] = pparams
        prec["road_desc_idx"] = int(d["index"])
        prec["kind"] = pkind
        prec["rail_cfg_idx"] = rcfg_idx
        prec["tri_count"] = int(d.get("triCount", 0))
        pads_list.append(prec)
        if pkind != KART_PAD_NONE:
            pad_types_seen.add(PAD_KIND_NAMES[pkind])

    for road in moving_road_raw:
        issue = _moving_road_issue(road) if isinstance(road, Mapping) else "malformed_geometry"
        if issue:
            unsupported_reasons.append(f"moving_road:{issue}")
            continue
        road_nodes = list(road.get("nodes", []))
        road_triangles = list(road.get("triangles", []))
        try:
            for node in road_nodes:
                if node.get("prs"):
                    _pack_prs_list([node["prs"]])
        except Exception:  # noqa: BLE001
            unsupported_reasons.append("moving_road:malformed_prs")
            continue
        if not road_nodes or not road_triangles or any(len(t.get("localVertices", [])) != 3 for t in road_triangles):
            unsupported_reasons.append("moving_road:malformed_geometry")
            continue
        node_start = len(nodes_list)
        prs_start = len(prs_list)
        track_map: dict[int, int] = {}
        for ni, node in enumerate(road_nodes):
            track = node.get("prs")
            if track:
                track_map[ni] = len(prs_list) - prs_start
                prs_list.extend(_pack_prs_list([track]))
        for ni, node in enumerate(road_nodes):
            nrec = np.zeros((), dtype=OBSTACLE_NODE_DTYPE)
            nrec["base_pos"] = node.get("position", (0.0, 0.0, 0.0))
            nrec["base_scale"] = node.get("scale", (1.0, 1.0, 1.0))
            basis = np.asarray(node.get("basis", np.eye(3).reshape(-1)), dtype=np.float64).reshape(-1)
            if basis.size != 9:
                unsupported_reasons.append("moving_road:malformed_transform")
                basis = np.eye(3, dtype=np.float64).reshape(-1)
            nrec["base_basis"] = basis
            parent = int(node.get("parent", -1))
            nrec["parent_idx"] = node_start + parent if parent >= 0 else -1
            nrec["prs_idx"] = prs_start + track_map[ni] if ni in track_map else -1
            nrec["owner_idx"] = len(moving_road_groups_list)
            nrec["flags"] = 4
            nodes_list.append(nrec)
        attrs = {str(a.get("name")): str(a.get("value", ""))
                 for a in road.get("attributes", [])}
        surface = attrs.get("surface", "")
        surface_code = (1 if surface.startswith("MR") else 2 if surface.startswith("HW") else
                        3 if surface == "dirt" else 4 if surface == "slip" else
                        5 if surface == "bcharge" else 6 if surface == "점프" else
                        7 if surface == "리셋" else 9 if surface else 0)
        road_factor = 1.0
        if len(surface) == 5 and surface[:2] == "DF" and surface[3] == ".":
            road_factor = f32((ord(surface[2]) - 48) + f32((ord(surface[4]) - 48) * f32(0.1)))
        pad_kind, pad_params = decode_road_pad_tag(surface)
        pad_idx = -1
        if pad_kind != KART_PAD_NONE or attrs.get("rail"):
            prec = np.zeros((), dtype=PAD_CONSUMER_DTYPE)
            prec["params"] = pad_params
            prec["road_desc_idx"] = len(raw.get("descriptors", [])) + len(moving_road_triangles_list)
            prec["kind"] = pad_kind
            prec["rail_cfg_idx"] = rail_id_map.get(attrs.get("rail", ""), default_rail_cfg_idx)
            prec["tri_count"] = len(road_triangles)
            pad_idx = len(pads_list)
            pads_list.append(prec)
            if pad_kind != KART_PAD_NONE:
                pad_types_seen.add(PAD_KIND_NAMES[pad_kind])
        triangle_start = len(moving_road_triangles_list)
        for source_tri in road_triangles:
            tri = np.zeros((), dtype=MOVING_ROAD_TRIANGLE_DTYPE)
            vertices = np.asarray(source_tri["localVertices"], dtype=np.float64)
            tri["local_a"], tri["local_b"], tri["local_c"] = vertices
            tri["local_bounds_min"] = np.min(vertices, axis=0)
            tri["local_bounds_max"] = np.max(vertices, axis=0)
            tri["auxiliary"] = source_tri.get("auxiliaryDirection", (0.0, 0.0, 1.0))
            tri["node_idx"] = node_start + len(road_nodes) - 1
            tri["surface_code"] = surface_code
            tri["rail_id"] = 1 if attrs.get("rail") else 0
            tri["pad_consumer_idx"] = pad_idx
            tri["road_factor"] = road_factor
            moving_road_triangles_list.append(tri)
        group = np.zeros((), dtype=MOVING_ROAD_GROUP_DTYPE)
        group["node_start"] = node_start
        group["node_count"] = len(road_nodes)
        group["triangle_start"] = triangle_start
        group["triangle_count"] = len(road_triangles)
        moving_road_groups_list.append(group)

    # Route sections, frames & gates
    secs_list: list[np.void] = []
    frames_list: list[np.void] = []
    out_edges_list: list[np.void] = []
    in_edges_list: list[np.void] = []
    rail_sec_count = 0
    warp_secs_list: list[np.void] = []

    def _pack_edge(e: Mapping[str, Any]) -> np.void:
        erec = np.zeros((), dtype=RAIL_EDGE_DTYPE)
        erec["tri0"] = e["tri0"]
        erec["tri1"] = e["tri1"]
        erec["normal"] = e["normal"]
        erec["target_section"] = int(e["section"])
        erec["is_final"] = int(e.get("final", 0))
        return erec

    raw_sections = raw.get("sections", [])
    for sec_idx, sec in enumerate(raw_sections):
        f_start = len(frames_list)
        for fr in sec.get("frames", []):
            frec = np.zeros((), dtype=RAIL_FRAME_DTYPE)
            frec["position"] = fr["position"]
            frec["forward"] = fr["forward"]
            frec["up"] = fr["up"]
            frames_list.append(frec)
        oe_start = len(out_edges_list)
        for oe in sec.get("outgoing", []):
            out_edges_list.append(_pack_edge(oe))
        ie_start = len(in_edges_list)
        for ie in sec.get("incoming", []):
            in_edges_list.append(_pack_edge(ie))

        skind = KART_ROUTE_SURF_WARPNEXT if sec.get("surface") == "warpnext" else int(sec.get("kind", 0))
        inc_rail = 1 if (sec.get("includesRail") or skind in (KART_ROUTE_SURF_RAIL, KART_ROUTE_SURF_RAIL_RAIN)) else 0
        if inc_rail:
            rail_sec_count += 1
        srec = np.zeros((), dtype=RAIL_SECTION_DTYPE)
        srec["length"] = float(sec.get("length", 0.0))
        srec["surface_kind"] = skind
        srec["surface_includes_rail"] = inc_rail
        srec["frame_start"] = f_start
        srec["frame_count"] = len(sec.get("frames", []))
        srec["out_edge_start"] = oe_start
        srec["out_edge_count"] = len(sec.get("outgoing", []))
        srec["in_edge_start"] = ie_start
        srec["in_edge_count"] = len(sec.get("incoming", []))
        secs_list.append(srec)
        wrec = np.zeros((), dtype=WARP_SECTION_DTYPE)
        if sec.get("surface") == "warpnext":
            edge = (sec.get("outgoing") or [{}])[0]
            dest = int(sec.get("destSection", edge.get("section", -1)))
            frame = (raw_sections[dest].get("frames") or [{}])[0] if 0 <= dest < len(raw_sections) else {}
            fwd = frame.get("forward", (0.0, 0.0, 0.0))
            pos = frame.get("position", (0.0, 0.0, 0.0))
            raw_target_pos = _finite_vec3(sec.get("destPosition"))
            target_pos = None
            frame_pos = _finite_vec3(pos)
            frame_forward = _finite_vec3(fwd)
            if raw_target_pos is not None:
                target_pos = [f32(value) for value in raw_target_pos]
            elif frame_pos is not None and frame_forward is not None:
                target_pos = [f32(f32(frame_pos[i]) - f32(f32(frame_forward[i]) * f32(0.2))) for i in range(3)]
                target_pos[2] = f32(-f32(f32(-frame_pos[2]) - f32(f32(-frame_forward[2]) * f32(0.2))))
            else:
                unsupported_reasons.append("special_surface:warpnext:invalid_target")
                target_pos = [0.0, 0.0, 0.0]
            target_forward = _finite_vec3(sec.get("destForward")) or frame_forward
            target_up = _finite_vec3(sec.get("destUp")) or _finite_vec3(frame.get("up", (0.0, 0.0, 0.0)))
            if (target_forward is None or target_up is None
                    or not any(target_forward) or not any(target_up)):
                unsupported_reasons.append("special_surface:warpnext:invalid_target")
                target_forward = target_forward or (0.0, 0.0, 0.0)
                target_up = target_up or (0.0, 0.0, 0.0)
            wrec["dest_section"] = dest
            wrec["dest_is_rail"] = int(bool(sec.get("destIsRail", "rail" in (raw_sections[dest].get("surface", "") if 0 <= dest < len(raw_sections) else ""))))
            wrec["position"] = target_pos
            wrec["forward"] = target_forward
            wrec["up"] = target_up
        warp_secs_list.append(wrec)

    # Classify supported vs unsupported mechanics
    support_flags = KART_SUPPORT_OK
    unsupported_types: list[str] = []
    moving_road_validation = raw.get("movingRoadSupported")
    moving_road_extraction_complete = raw.get("movingRoadExtractionComplete") is True
    moving_roads_supported = bool(moving_road_triangles_list) and not any(
        reason.startswith("moving_road:") for reason in unsupported_reasons
    ) and moving_road_validation is True and moving_road_extraction_complete
    if moving_roads_supported:
        unsupported_reasons = [reason for reason in unsupported_reasons if reason != "moving_road"]
    moving_road_declared = (
        bool(moving_road_raw)
        or bool(raw.get("movingRoad"))
        or any(reason == "moving_road" or reason.startswith("moving_road:")
               for reason in unsupported_reasons)
    )
    if moving_road_declared and not moving_roads_supported and not any(
        reason == "moving_road" or reason.startswith("moving_road:")
        for reason in unsupported_reasons
    ):
        unsupported_reasons.append("moving_road:unvalidated_pack")

    hazard_reasons = {f"runtime_object:{kind}" for kind in HAZARD_KIND_IDS}
    packed_hazards = list(hazard_raw)
    packed_kinds = {str(hazard.get("kind", "")) for hazard in packed_hazards}
    for rtext in list(unsupported_reasons):
        if rtext.startswith("track_extraction_failed:"):
            support_flags |= KART_UNSUPPORTED_PRS_FORMAT
            if "track_extraction_failed" not in unsupported_types:
                unsupported_types.append("track_extraction_failed")
            continue
        if rtext == "moving_road" or rtext.startswith("moving_road:"):
            support_flags |= KART_UNSUPPORTED_MOVING_ROAD
            if "moving_road" not in unsupported_types:
                unsupported_types.append("moving_road")
            continue
        if rtext in hazard_reasons and rtext.split(":", 1)[1] in packed_kinds:
            continue
        if rtext == "special_surface:warpnext":
            continue
        if rtext.startswith("special_surface"):
            support_flags |= KART_UNSUPPORTED_SPECIAL_SURFACE
            if "special_surface" not in unsupported_types:
                unsupported_types.append("special_surface")
        elif rtext.startswith("blocked_obstacle"):
            support_flags |= KART_UNSUPPORTED_PRS_FORMAT
            if "unsupported_prs" not in unsupported_types:
                unsupported_types.append("unsupported_prs")
        elif rtext.startswith("runtime_object"):
            support_flags |= KART_UNSUPPORTED_RUNTIME_OBJECT
            if rtext not in unsupported_types:
                unsupported_types.append(rtext)

    if cat_entry:
        for blk in cat_entry.get("blockers", []):
            bstr = str(blk)
            if bstr == "moving-road" and not moving_roads_supported:
                support_flags |= KART_UNSUPPORTED_MOVING_ROAD
                if "moving_road" not in unsupported_types:
                    unsupported_types.append("moving_road")
                unsupported_reasons.append(bstr)
            elif bstr == "road-descriptor" and moving_roads_supported:
                # The catalog's descriptor blocker predates the closed movable-road
                # consumer; only a complete, issue-free pack can retire this summary.
                continue
            elif bstr.startswith("runtime-object:") and bstr.split(":", 1)[1] in HAZARD_KIND_IDS and bstr.split(":", 1)[1] in packed_kinds:
                continue
            elif bstr.startswith("game-mode:"):
                support_flags |= KART_UNSUPPORTED_GAME_MODE
                unsupported_types.append(bstr)
                unsupported_reasons.append(bstr)
            elif bstr == "no-lap-count-in-the-track-table":
                support_flags |= KART_UNSUPPORTED_NO_LAPS
                unsupported_types.append("no_lap_count")
                unsupported_reasons.append(bstr)

    supported_types: list[str] = sorted(archetype_counts.keys())
    has_warpnext = any(sec.get("surface") == "warpnext" for sec in raw_sections)
    if has_warpnext:
        supported_types.append("warpnext")
    if moving_roads_supported:
        supported_types.append("moving_road")
    rail_tri_count = int(raw.get("railTriCount", 0))
    if rail_tri_count > 0 or rail_sec_count > 0:
        supported_types.append("rail_spline")
    for pt in sorted(pad_types_seen):
        supported_types.append(pt)
    if trig_list:
        supported_types.append("dynamic_trigger")
    supported_types.extend(sorted(hazard_type_names))

    def _to_arr(items: Sequence[np.void], dt: np.dtype) -> np.ndarray:
        if not items:
            return np.zeros((0,), dtype=dt)
        arr = np.empty((len(items),), dtype=dt)
        for idx, val in enumerate(items):
            arr[idx] = val
        return np.ascontiguousarray(arr)

    report = TrackObstacleReport(
        track_id=track_id,
        trainable_in_catalog=trainable,
        in_legacy_gpu_blocklist=in_blk,
        supported=(support_flags == KART_SUPPORT_OK),
        support_flags=support_flags,
        supported_types=tuple(supported_types),
        unsupported_types=tuple(dict.fromkeys(unsupported_types)),
        unsupported_reasons=tuple(dict.fromkeys(unsupported_reasons)),
        num_models=len(models_list),
        num_nodes=len(nodes_list),
        num_prs_tracks=len(prs_list),
        num_bindings=len(binds_list),
        max_committed_tris=max_committed_tris,
        num_rail_triangles=rail_tri_count,
        num_rail_sections=rail_sec_count,
        num_rail_configs=len(rail_cfgs_list),
        num_pad_consumers=len(pads_list),
        num_triggers=len(trig_list),
        num_moving_road_triangles=len(moving_road_triangles_list),
        num_hazards=len(hazard_list),
        race_mode={"speed": 0, "time-attack": 1, "item": 2}.get(
            str(cat_entry.get("gameType", raw.get("gameType", "speed")) if cat_entry else raw.get("gameType", "speed")), 0),
        archetype_counts=archetype_counts,
    )

    static_tri_desc = raw.get("staticTriDesc", [])
    tri_pad_arr = (
        np.ascontiguousarray(np.asarray(static_tri_desc, dtype=np.int32))
        if static_tri_desc
        else np.zeros((0,), dtype=np.int32)
    )

    warp_config = _warp_fields(raw.get("warp"))
    return PackedObstaclesBundle(
        track_id=track_id,
        abi_version=KART_OBSTACLES_ABI_VERSION,
        support_flags=support_flags,
        start_obstacle_phase_ms=float(raw.get("startObstaclePhaseMs", KART_START_OBSTACLE_PHASE_MS)),
        report=report,
        num_models=len(models_list),
        num_nodes=len(nodes_list),
        num_prs_tracks=len(prs_list),
        num_bindings=len(binds_list),
        max_committed_tris=max_committed_tris,
        num_pad_consumers=len(pads_list),
        num_rail_configs=len(rail_cfgs_list),
        default_rail_cfg_idx=default_rail_cfg_idx,
        has_rail_capture_dist=1 if raw.get("hasRailCaptureDistance") else 0,
        rail_capture_distance=float(raw.get("railCaptureDistance", 0.0)),
        num_rail_sections=len(secs_list),
        num_rail_frames=len(frames_list),
        num_rail_out_edges=len(out_edges_list),
        num_rail_in_edges=len(in_edges_list),
        first_section=int(raw.get("firstSection", 0)),
        num_triggers=len(trig_list),
        num_trigger_bindings=len(trig_binds_list),
        num_trigger_points=len(trig_pts_list),
        num_hazards=len(hazard_list),
        race_mode={"speed": 0, "time-attack": 1, "item": 2}.get(
            str(raw.get("gameType", cat_entry.get("gameType", "speed") if cat_entry else "speed")), 0),
        has_warpnext=int(has_warpnext),
        warp_config=np.asarray([warp_config], dtype=WARP_CONFIG_DTYPE),
        warp_sections=_to_arr(warp_secs_list, WARP_SECTION_DTYPE),
        num_moving_road_groups=len(moving_road_groups_list),
        moving_road_groups=_to_arr(moving_road_groups_list, MOVING_ROAD_GROUP_DTYPE),
        moving_road_triangles=_to_arr(moving_road_triangles_list, MOVING_ROAD_TRIANGLE_DTYPE),
        models=_to_arr(models_list, OBSTACLE_MODEL_DTYPE),
        nodes=_to_arr(nodes_list, OBSTACLE_NODE_DTYPE),
        prs_tracks=_to_arr(prs_list, PRS_TRACK_DTYPE),
        bindings=_to_arr(binds_list, OBSTACLE_BINDING_DTYPE),
        prs_f64_pool=np.ascontiguousarray(np.asarray(pool, dtype=np.float64)),
        pad_consumers=_to_arr(pads_list, PAD_CONSUMER_DTYPE),
        static_tri_to_pad=tri_pad_arr,
        rail_configs=_to_arr(rail_cfgs_list, RAIL_CONFIG_DTYPE),
        rail_sections=_to_arr(secs_list, RAIL_SECTION_DTYPE),
        rail_frames=_to_arr(frames_list, RAIL_FRAME_DTYPE),
        rail_out_edges=_to_arr(out_edges_list, RAIL_EDGE_DTYPE),
        rail_in_edges=_to_arr(in_edges_list, RAIL_EDGE_DTYPE),
        triggers=_to_arr(trig_list, DYNAMIC_TRIGGER_DTYPE),
        trigger_bindings=_to_arr(trig_binds_list, OBSTACLE_BINDING_DTYPE),
        trigger_points=_to_arr(trig_pts_list, TRIGGER_POINT_DTYPE),
        hazards=_to_arr(hazard_list, HAZARD_DESCRIPTOR_DTYPE),
        rail_id_to_cfg_idx=rail_id_map,
    )


def pack_track_obstacles(
    track: str | Path | Mapping[str, Any] | Any,
    *,
    force_refresh: bool = False,
    webclone: str | Path | None = None,
    assets: Any = None,
    **kwargs: Any,
) -> PackedObstaclesBundle:
    """Pack dynamic obstacles, crushers, pads, 3D rails & triggers for ANY track."""
    _ = (webclone, assets, kwargs)
    if hasattr(track, "base_track_id"):
        track = getattr(track, "base_track_id")
    elif hasattr(track, "track_id") and not isinstance(track, Mapping):
        track = getattr(track, "track_id")
    if isinstance(track, Mapping):
        return pack_raw_scene_dict(track)
    p = Path(str(track))
    if p.is_file() and p.suffix.lower() == ".kns":
        return pack_raw_scene_dict(parse_kns_scene_dict(p))
    if p.is_file() and p.suffix.lower() == ".json":
        return pack_raw_scene_dict(json.loads(p.read_text("utf-8")))
    tid = normalize_track_id(track)
    raw_map = extract_raw_track_dicts([tid], force_refresh=force_refresh)
    return pack_raw_scene_dict(raw_map[tid])


def pack_tracks_batch(
    track_ids: Sequence[str],
    *,
    force_refresh: bool = False,
) -> dict[str, PackedObstaclesBundle]:
    """Batch-extract and pack multiple tracks in a single cached Node invocation."""
    raw_map = extract_raw_track_dicts(track_ids, force_refresh=force_refresh)
    return {tid: pack_raw_scene_dict(raw) for tid, raw in raw_map.items()}


def audit_track_catalog(*, trainable_only: bool = True) -> dict[str, Any]:
    """Audit obstacle/rail/pad/trigger coverage across all 299 trainable (or all 797) maps."""
    catalog = _load_maps_catalog()
    blocklist = _load_gpu_blocklist()
    entries = [
        row for row in catalog.values()
        if (not trainable_only or row.get("trainable"))
    ]
    tids = [str(r["track"]) for r in entries]
    bundles = pack_tracks_batch(tids)

    static_count = 0
    obs_only = 0
    rail_only = 0
    both_obs_rail = 0
    supported_count = 0
    blocklist_recovered = 0
    archetype_totals: dict[str, int] = {}
    unsupported_summary: dict[str, int] = {}

    for tid in tids:
        b = bundles[tid]
        rep = b.report
        if rep.supported:
            supported_count += 1
            if rep.in_legacy_gpu_blocklist:
                blocklist_recovered += 1
        for u in rep.unsupported_types:
            unsupported_summary[u] = unsupported_summary.get(u, 0) + 1
        for k, cnt in rep.archetype_counts.items():
            archetype_totals[k] = archetype_totals.get(k, 0) + cnt
        if b.has_moving_obstacles and b.has_rails:
            both_obs_rail += 1
        elif b.has_moving_obstacles:
            obs_only += 1
        elif b.has_rails:
            rail_only += 1
        else:
            static_count += 1

    return {
        "total_tracks": len(tids),
        "supported_tracks": supported_count,
        "unsupported_tracks": len(tids) - supported_count,
        "static_tracks": static_count,
        "obs_only_tracks": obs_only,
        "rail_only_tracks": rail_only,
        "both_obs_and_rail_tracks": both_obs_rail,
        "dynamic_tracks_total": obs_only + rail_only + both_obs_rail,
        "legacy_blocklist_total": len(blocklist),
        "legacy_blocklist_recovered": blocklist_recovered,
        "archetype_model_totals": archetype_totals,
        "unsupported_type_counts": unsupported_summary,
        "bundles": bundles,
    }


# ============================================================================
# 7. Bit-Exact `0-ULP` Pure-CPU Reference Simulator (`CpuObstacleSimulator`)
# ============================================================================


def _unsigned_float(val: float) -> float:
    if not math.isfinite(val) or val < 0.0 or val > 4294967296.0:
        raise ValueError(f"PRS u32 conversion out of range: {val}")
    return float(js_to_uint32(js_trunc(f32(val))))


def _road_dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return f32(f32(f32(a[0] * b[0]) + f32(a[2] * b[2])) + f32(a[1] * b[1]))


def _road_len(v: tuple[float, float, float]) -> float:
    return f32(math.sqrt(_road_dot(v, v)))


def _v_add(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (f32(a[0] + b[0]), f32(a[1] + b[1]), f32(a[2] + b[2]))


def _v_sub(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (f32(a[0] - b[0]), f32(a[1] - b[1]), f32(a[2] - b[2]))


def _v_scale(v: tuple[float, float, float], s: float) -> tuple[float, float, float]:
    return (f32(v[0] * s), f32(v[1] * s), f32(v[2] * s))


def _v_cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        f32(f32(a[1] * b[2]) - f32(a[2] * b[1])),
        f32(f32(a[2] * b[0]) - f32(a[0] * b[2])),
        f32(f32(a[0] * b[1]) - f32(a[1] * b[0])),
    )


def ray_triangle_fraction_0ulp(
    a: Sequence[float],
    ab: Sequence[float],
    ac: Sequence[float],
    origin: Sequence[float],
    movement: Sequence[float],
    physics_version: int = 2,
) -> float | None:
    """Bit-exact port of ``obstacles.h::rayTriangleFraction`` & ``obstacles.cuh::obs_ray_triangle_fraction``."""
    def ray_sum(x, y, z):
        return f32(f32(x + y) + z) if physics_version == 1 else f32(f32(x + z) + y)

    eps = f32(0.0001)
    mx, my, mz = float(movement[0]), float(movement[1]), float(movement[2])
    abx, aby, abz = float(ab[0]), float(ab[1]), float(ab[2])
    acx, acy, acz = float(ac[0]), float(ac[1]), float(ac[2])

    px = f32(f32(my * acz) - f32(mz * acy))
    py = f32(f32(mz * acx) - f32(mx * acz))
    pz = f32(f32(mx * acy) - f32(my * acx))
    det = ray_sum(f32(abx * px), f32(aby * py), f32(abz * pz))
    if det > -eps and det < eps:
        return None
    inv_det = f32(1.0 / det)
    ox = f32(float(origin[0]) - float(a[0]))
    oy = f32(float(origin[1]) - float(a[1]))
    oz = f32(float(origin[2]) - float(a[2]))
    u = f32(ray_sum(f32(ox * px), f32(oy * py), f32(oz * pz)) * inv_det)
    if u < 0.0 or u > 1.0:
        return None
    cx = f32(f32(oy * abz) - f32(oz * aby))
    cy = f32(f32(oz * abx) - f32(ox * abz))
    cz = f32(f32(ox * aby) - f32(oy * abx))
    v = f32(ray_sum(f32(mx * cx), f32(my * cy), f32(mz * cz)) * inv_det)
    if v < 0.0 or f32(u + v) > 1.0:
        return None
    frac = f32(ray_sum(f32(acx * cx), f32(acy * cy), f32(acz * cz)) * inv_det)
    if 0.0 <= frac <= 1.0:
        return frac
    return None


def triangle_intersects_obb_0ulp(
    a: Sequence[float],
    b: Sequence[float],
    c: Sequence[float],
    center: Sequence[float],
    axes: Sequence[Sequence[float]],
    half_extents: Sequence[float],
) -> bool:
    """Bit-exact 13-axis SAT OBB test matching ``driving_contact.cpp:315`` & ``obstacles.cuh``."""
    cx0, cy0, cz0 = f32(center[0]), f32(center[1]), f32(-float(center[2]))
    ax, az, ay = f32(f32(a[0]) - cx0), f32(f32(-float(a[2])) - cz0), f32(f32(a[1]) - cy0)
    bx, bz, by = f32(f32(b[0]) - cx0), f32(f32(-float(b[2])) - cz0), f32(f32(b[1]) - cy0)
    cx, cz, cy = f32(f32(c[0]) - cx0), f32(f32(-float(c[2])) - cz0), f32(f32(c[1]) - cy0)
    hx, hy, hz = f32(half_extents[0]), f32(half_extents[1]), f32(half_extents[2])

    def _proj(vx: float, vz: float, vy: float, axis: Sequence[float], flip: bool) -> float:
        px = f32(-float(axis[0]) if flip else float(axis[0]))
        pz = f32(float(axis[2]) if flip else -float(axis[2]))
        py = f32(-float(axis[1]) if flip else float(axis[1]))
        return f32(f32(f32(px * vx) + f32(pz * vz)) + f32(py * vy))

    fa, fb, fc = _proj(ax, az, ay, axes[0], False), _proj(bx, bz, by, axes[0], False), _proj(cx, cz, cy, axes[0], False)
    if min(fa, fb, fc) > hx or -hx > max(fa, fb, fc):
        return False
    sa, sb, sc = _proj(ax, az, ay, axes[1], True), _proj(bx, bz, by, axes[1], True), _proj(cx, cz, cy, axes[1], True)
    if min(sa, sb, sc) > hy or -hy > max(sa, sb, sc):
        return False
    ta, tb, tc = _proj(ax, az, ay, axes[2], False), _proj(bx, bz, by, axes[2], False), _proj(cx, cz, cy, axes[2], False)
    if min(ta, tb, tc) > hz or -hz > max(ta, tb, tc):
        return False

    def _sep(m0: float, m1: float, lim: float) -> bool:
        lo = m0 if m1 > m0 else m1
        hi = m1 if m1 > m0 else m0
        return lo > lim or -lim > hi

    def _ex(ey: float, ez: float, y0: float, z0: float, y1: float, z1: float) -> bool:
        return _sep(f32(f32(ez * y0) - f32(ey * z0)), f32(f32(ez * y1) - f32(ey * z1)), f32(f32(abs(ez) * hy) + f32(abs(ey) * hz)))

    def _ey(ex: float, ez: float, x0: float, z0: float, x1: float, z1: float) -> bool:
        return _sep(f32(f32(-ez * x0) + f32(ex * z0)), f32(f32(-ez * x1) + f32(ex * z1)), f32(f32(abs(ez) * hx) + f32(abs(ex) * hz)))

    def _ez(ex: float, ey: float, x0: float, y0: float, x1: float, y1: float) -> bool:
        return _sep(f32(f32(ey * x0) - f32(ex * y0)), f32(f32(ey * x1) - f32(ex * y1)), f32(f32(abs(ey) * hx) + f32(abs(ex) * hy)))

    abx, aby, abz = f32(fb - fa), f32(sb - sa), f32(tb - ta)
    bcx, bcy, bcz = f32(fc - fb), f32(sc - sb), f32(tc - tb)
    cax, cay, caz = f32(fa - fc), f32(sa - sc), f32(ta - tc)

    if (
        _ex(aby, abz, sa, ta, sc, tc)
        or _ey(abx, abz, fa, ta, fc, tc)
        or _ez(abx, aby, fb, sb, fc, sc)
        or _ex(bcy, bcz, sa, ta, sc, tc)
        or _ey(bcx, bcz, fa, ta, fc, tc)
        or _ez(bcx, bcy, fa, sa, fb, sb)
        or _ex(cay, caz, sa, ta, sb, tb)
        or _ey(cax, caz, fa, ta, fb, tb)
        or _ez(cax, cay, fb, sb, fc, sc)
    ):
        return False

    nx = f32(f32(aby * bcz) - f32(abz * bcy))
    ny = f32(f32(abz * bcx) - f32(abx * bcz))
    nz = f32(f32(abx * bcy) - f32(aby * bcx))

    def _dot3(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> float:
        return f32(f32(f32(x0 * x1) + f32(y0 * y1)) + f32(z0 * z1))

    poff = -_dot3(nx, ny, nz, fa, sa, ta)
    near_x = -hx if nx > 0.0 else hx
    near_y = -hy if ny > 0.0 else hy
    near_z = -hz if nz > 0.0 else hz
    if f32(_dot3(nx, ny, nz, near_x, near_y, near_z) + poff) > 0.0:
        return False
    return f32(_dot3(nx, ny, nz, -near_x, -near_y, -near_z) + poff) >= 0.0


def make_default_kart_state() -> np.ndarray:
    """Construct a freshly initialized ``ObstacleKartStateABI`` record for CPU simulation/testing."""
    st = np.zeros((), dtype=OBSTACLE_KART_STATE_DTYPE)
    st["right"] = (1.0, 0.0, 0.0)
    st["forward"] = (0.0, 0.0, 1.0)
    st["up"] = (0.0, 1.0, 0.0)
    st["raw_half_width"] = 0.75
    st["raw_half_length"] = 1.05
    st["raw_height"] = 0.6
    st["shape_scale_x"] = 1.0
    st["shape_scale_y"] = 1.0
    st["mass"] = 100.0
    st["drift_trig_time"] = 0.08
    st["drift_boost_tick"] = 500.0
    st["max_steer_deg"] = 12.0
    st["boost_accel_factor"] = 1.5
    st["trans_accel_factor"] = 1.8
    st["grip_brake"] = 2500.0
    st["drift_max_gauge"] = 4000.0
    st["use_transform_booster"] = 1.0
    st["drift_gauge_reset"] = 1.0
    st["drift_gauge_preserve_pct"] = 0.5
    st["live_forward_accel"] = 2200.0
    st["gravity"] = (0.0, f32(-58.80000305175781), 0.0)
    st["gravity_divisor"] = 1.0
    st["visual_scale_a"] = (1.0, 1.0, 1.0)
    st["event_scale_primary"] = (1.0, 1.0, 1.0)
    st["event_scale_secondary"] = (1.0, 1.0, 1.0)
    st["event_scale_start"] = (1.0, 1.0, 1.0)
    st["event_scale_target"] = (1.0, 1.0, 1.0)
    st["wheels_aux_dir"] = (0.0, 0.0, 1.0)
    st["wheels_grounded"] = 1
    st["wheels_road_pad_idx"] = -1
    st["wheels_rail_contact_pad_idx"] = -1
    return st


class CpuObstacleSimulator:
    """Bit-exact ``0-ULP`` pure-CPU execution of ``kernels/obstacles.cuh`` over ``PackedObstaclesBundle``."""

    def __init__(self, bundle: PackedObstaclesBundle, num_envs: int = 1, *, physics_version: int = 2) -> None:
        self.physics_version = physics_version
        self.bundle = bundle
        self.state = bundle.allocate_env_state(num_envs)

    def _map_prs_time(
        self, trk: np.void, rt: np.void, tick: float, start: float, stop: float
    ) -> float:
        if float(rt["anchor"]) == 0.0 and tick != 0.0:
            rt["anchor"] = tick
        anchor = float(rt["anchor"])
        pw = float(trk["phase_word"])
        begin = float(js_to_uint32(anchor + pw))
        elapsed = 0.0 if tick < begin else float(js_to_uint32(tick + pw - anchor))
        freq = float(trk["frequency"])
        if float_word(freq) != 1065353216:
            elapsed = _unsigned_float(f32(f32(elapsed) * freq))
        span = _unsigned_float(f32(f32(float(js_to_uint32(stop - start))) * freq))
        if span == 0.0:
            return elapsed
        cm = float(trk["cycle_mode"])
        if cm == 0.0:
            return float(js_to_int32(js_mod(elapsed, span) + start))
        if cm == 1.0:
            cycle = float(js_to_uint32(math.floor(elapsed / span)))
            if cycle != float(rt["previous_cycle"]):
                rt["reverse_half"] = 0 if int(rt["reverse_half"]) != 0 else 1
            rt["previous_cycle"] = cycle
            off = js_mod(elapsed, span)
            return float(js_to_uint32(span - off)) if int(rt["reverse_half"]) != 0 else off
        if cm == 2.0:
            return start if elapsed < start else (stop if elapsed > stop else elapsed)
        return tick

    def _key_index(self, key_off: int, count: int, t: float) -> int:
        pool = self.bundle.prs_f64_pool
        idx = 0
        while idx + 1 < count and t > float(pool[key_off + idx + 1]):
            idx += 1
        return idx

    @staticmethod
    def _key_ratio(start: float, stop: float, t: float) -> float:
        span = float(js_to_uint32(stop - start))
        return 0.0 if span == 0.0 else f32(f32(float(js_to_uint32(t - start))) / f32(span))

    def _sample_vec3(self, ch: np.void, t: float) -> list[float]:
        pool = self.bundle.prs_f64_pool
        cnt = int(ch["key_count"])
        koff = int(ch["key_offset"])
        voff = int(ch["val_offset"])
        first = self._key_index(koff, cnt, t)
        second = first + 1 if (first + 1 < cnt - 1) else (cnt - 1)
        if first == second or int(ch["type"]) == 3:
            return [
                float(pool[voff + first * 3]),
                float(pool[voff + first * 3 + 1]),
                float(pool[voff + first * 3 + 2]),
            ]
        ratio = self._key_ratio(float(pool[koff + first]), float(pool[koff + second]), t)
        comp = f32(1.0 - ratio)
        return [
            f32(f32(float(pool[voff + first * 3 + a]) * comp) + f32(float(pool[voff + second * 3 + a]) * ratio))
            for a in range(3)
        ]

    def _sample_scalar(self, ax: np.void, t: float) -> float:
        pool = self.bundle.prs_f64_pool
        cnt = int(ax["key_count"])
        if cnt <= 0:
            return 0.0
        koff = int(ax["key_offset"])
        voff = int(ax["val_offset"])
        first = self._key_index(koff, cnt, t)
        second = first + 1 if (first + 1 < cnt - 1) else (cnt - 1)
        if first == second or int(ax["type"]) == 3:
            return float(pool[voff + first])
        ratio = self._key_ratio(float(pool[koff + first]), float(pool[koff + second]), t)
        if int(ax["type"]) != 0:
            comp = f32(1.0 - ratio)
            return f32(f32(float(pool[voff + first]) * comp) + f32(float(pool[voff + second]) * ratio))
        inoff = int(ax["in_offset"])
        outoff = int(ax["out_offset"])
        v0, v1 = float(pool[voff + first]), float(pool[voff + second])
        out0, in1 = float(pool[outoff + first]), float(pool[inoff + second])
        delta = f32(v1 - v0)
        cubic = f32(f32(out0 + in1) - f32(2.0 * delta))
        cubic = f32(f32(cubic * ratio) + f32(f32(3.0 * delta) - f32(f32(2.0 * out0) + in1)))
        cubic = f32(f32(cubic * ratio) + out0)
        return f32(f32(cubic * ratio) + v0)

    @staticmethod
    def _approx_quat(q0: Sequence[float], q1: Sequence[float], ratio: float) -> list[float]:
        a0, a1, a2, a3 = float(q0[0]), float(q0[1]), float(q0[2]), float(q0[3])
        b0, b1, b2, b3 = float(q1[0]), float(q1[1]), float(q1[2]), float(q1[3])
        dot = f32(f32(f32(f32(b1 * a1) + f32(b0 * a0)) + f32(a2 * b2)) + f32(a3 * b3))
        adj = f32(1.0 - f32(dot * f32(0.82279688)))
        adj = f32(f32(adj * adj) * f32(0.58549219))
        if ratio > 0.5:
            rev = f32(1.0 - ratio)
            w = f32(1.0 - f32(f32(f32(f32(rev + rev) - 3.0) * f32(adj * rev) + 1.0 + adj) * rev))
        else:
            w = f32(f32(f32(f32(ratio + ratio) - 3.0) * f32(adj * ratio) + 1.0 + adj) * ratio)
        out = [
            f32(f32(b0 - a0) * w + a0),
            f32(f32(b1 - a1) * w + a1),
            f32(f32(b2 - a2) * w + a2),
            f32(f32(b3 - a3) * w + a3),
        ]
        norm = f32(f32(f32(out[0] * out[0] + out[1] * out[1]) + out[2] * out[2]) + out[3] * out[3])
        inv = f32(f32(norm - f32(0.95906597)) * f32(-0.53251559) + f32(1.0214351))

        def _scale_norm(est: float) -> float:
            return f32(est * f32(f32(f32(f32(est * est) * norm) - f32(0.95906597)) * f32(-0.53251559) + f32(1.0214351)))

        if norm <= f32(0.91521198):
            inv = _scale_norm(inv)
            if norm <= f32(0.6521197):
                inv = _scale_norm(inv)
        return [f32(c * inv) for c in out]

    @staticmethod
    def _quat_basis(q: Sequence[float]) -> list[float]:
        a, b, c, d = float(q[0]), float(q[1]), float(q[2]), float(q[3])
        return [
            f32(1.0 - f32(2.0 * f32(f32(c * c) + f32(d * d)))),
            f32(2.0 * f32(f32(b * c) - f32(a * d))),
            f32(2.0 * f32(f32(b * d) + f32(a * c))),
            f32(2.0 * f32(f32(b * c) + f32(a * d))),
            f32(1.0 - f32(2.0 * f32(f32(b * b) + f32(d * d)))),
            f32(2.0 * f32(f32(c * d) - f32(a * b))),
            f32(2.0 * f32(f32(b * d) - f32(a * c))),
            f32(2.0 * f32(f32(c * d) + f32(a * b))),
            f32(1.0 - f32(2.0 * f32(f32(b * b) + f32(c * c)))),
        ]

    @staticmethod
    def _axis_quat(angle: float, axis: int) -> list[float]:
        half = f32(angle * 0.5)
        q = [f32(js_cos(half)), 0.0, 0.0, 0.0]
        q[axis + 1] = f32(js_sin(half))
        return q

    @staticmethod
    def _mul_quats(l: Sequence[float], r: Sequence[float]) -> list[float]:
        a, b, c, d = l[0], l[1], l[2], l[3]
        e, f, g, h = r[0], r[1], r[2], r[3]
        return [
            f32(f32(f32(f32(a * e) - f32(b * f)) - f32(c * g)) - f32(d * h)),
            f32(f32(f32(f32(a * f) + f32(b * e)) + f32(c * h)) - f32(d * g)),
            f32(f32(f32(f32(a * g) - f32(b * h)) + f32(c * e)) + f32(d * f)),
            f32(f32(f32(f32(a * h) + f32(b * g)) - f32(c * f)) + f32(d * e)),
        ]

    def _sample_rotation(self, trk: np.void, t: float) -> list[float]:
        rkind = int(trk["rotation_kind"])
        pool = self.bundle.prs_f64_pool
        if rkind == KART_PRS_ROT_QUATERNION:
            ch = trk["quaternion"]
            cnt = int(ch["key_count"])
            koff, voff = int(ch["key_offset"]), int(ch["val_offset"])
            first = self._key_index(koff, cnt, t)
            second = first + 1 if (first + 1 < cnt - 1) else (cnt - 1)
            q0 = [float(pool[voff + first * 4 + i]) for i in range(4)]
            if first == second:
                q = q0
            else:
                q1 = [float(pool[voff + second * 4 + i]) for i in range(4)]
                q = self._approx_quat(q0, q1, self._key_ratio(float(pool[koff + first]), float(pool[koff + second]), t))
            return self._quat_basis(q)
        if rkind == KART_PRS_ROT_SINGLE_AXIS:
            ax_i = max(0, min(2, int(trk["rotation_axis"])))
            ang = self._sample_scalar(trk["axes"][ax_i], t)
            return self._quat_basis(self._axis_quat(ang, ax_i))
        x = self._sample_scalar(trk["axes"][0], t)
        y = self._sample_scalar(trk["axes"][1], t)
        z = self._sample_scalar(trk["axes"][2], t)
        qz = self._axis_quat(z, 2)
        qy = self._axis_quat(y, 1)
        zy = self._mul_quats(qz, qy)
        qx = self._axis_quat(x, 0)
        zyx = self._mul_quats(zy, qx)
        return self._quat_basis(zyx)

    def _render_all(self, env_id: int, time_ms: float) -> None:
        b = self.bundle
        if b.num_nodes <= 0:
            return
        mats = self.state.node_matrices[env_id]
        rts = self.state.prs_runtimes[env_id]
        tick = float(js_to_uint32(js_trunc(time_ms)))

        for nid in range(b.num_nodes):
            nd = b.nodes[nid]
            pos = [float(nd["base_pos"][0]), float(nd["base_pos"][1]), float(nd["base_pos"][2])]
            scl = [float(nd["base_scale"][0]), float(nd["base_scale"][1]), float(nd["base_scale"][2])]
            bas = [float(nd["base_basis"][i]) for i in range(9)]
            pidx = int(nd["prs_idx"])
            if pidx >= 0:
                trk = b.prs_tracks[pidx]
                rt = rts[pidx]
                if int(trk["position"]["present"]) != 0:
                    tp = self._map_prs_time(trk, rt, tick, float(trk["position"]["range_start"]), float(trk["position"]["range_stop"]))
                    pos = self._sample_vec3(trk["position"], tp)
                if int(trk["rotation_kind"]) != KART_PRS_ROT_NONE:
                    tr = self._map_prs_time(trk, rt, tick, float(trk["rotation_start"]), float(trk["rotation_stop"]))
                    bas = self._sample_rotation(trk, tr)
                if int(trk["scale"]["present"]) != 0:
                    ts = self._map_prs_time(trk, rt, tick, float(trk["scale"]["range_start"]), float(trk["scale"]["range_stop"]))
                    scl = self._sample_vec3(trk["scale"], ts)

            sx, sy, sz = scl[0], scl[1], scl[2]
            loc = [
                bas[0] * sx, bas[3] * sx, bas[6] * sx, 0.0,
                bas[1] * sy, bas[4] * sy, bas[7] * sy, 0.0,
                bas[2] * sz, bas[5] * sz, bas[8] * sz, 0.0,
                pos[0], pos[1], pos[2], 1.0,
            ]
            parent = int(nd["parent_idx"])
            if parent < 0:
                mats[nid, :] = loc
            else:
                pm = mats[parent]
                out = [0.0] * 16
                for col in range(4):
                    for row in range(4):
                        out[col * 4 + row] = (
                            float(pm[row]) * loc[col * 4]
                            + float(pm[4 + row]) * loc[col * 4 + 1]
                            + float(pm[8 + row]) * loc[col * 4 + 2]
                            + float(pm[12 + row]) * loc[col * 4 + 3]
                        )
                mats[nid, :] = out

    def reset(self, reset_time_ms: float, env_id: int = 0) -> None:
        """Reset one env's obstacle, rail, and trigger state (`obstacles.cpp:261-275`)."""
        b = self.bundle
        s = self.state
        s.committed_tri_count[env_id] = 0
        s.paired_flag[env_id] = 0
        s.has_pending_flag[env_id] = 0
        s.pending_count[env_id] = 0

        for m in range(b.num_models):
            s.anim_states[env_id, m]["last_update_ms"] = 0.0
            s.anim_states[env_id, m]["current_tri_count"] = 0
        for bi in range(b.num_bindings):
            s.bind_states[env_id, bi]["has_prev_center"] = 0
            s.bind_states[env_id, bi]["motion"] = (0.0, 0.0, 0.0)
        for pi in range(b.num_prs_tracks):
            s.prs_runtimes[env_id, pi]["anchor"] = 0.0
            s.prs_runtimes[env_id, pi]["previous_cycle"] = 0.0
            s.prs_runtimes[env_id, pi]["reverse_half"] = 0

        rs = s.rail_states[env_id]
        rs["motion_mode"] = KART_RAIL_MODE_ROAD
        rs["has_rail_config"] = 0
        rs["active_rail_cfg_idx"] = -1
        rs["has_rail_frame"] = 0
        rs["rail_contact_cfg_idx"] = -1
        rs["rail_drift_boost_pending"] = 0
        rs["route_section"] = max(0, b.num_rail_sections - 1)
        rs["route_confirmed"] = 1
        rs["route_distance"] = 0.0
        rs["rail_capture_delay"] = 0.0
        rs["rail_capture_timeout"] = 0.0
        rs["rail_bad_geometry_timer"] = 0.0
        rs["rail_return_delay"] = 0.0
        rs["rail_return_elapsed"] = 0.0
        rs["rail_scalar_0"] = 0.0
        rs["rail_scalar_1"] = 0.0
        rs["rail_scalar_2"] = 0.0
        rs["rail_frame"] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
        rs["rail_rel_orient"] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)

        for t in range(b.num_triggers):
            ts = s.trigger_states[env_id, t]
            ts["rearm_anchor_ms"] = 0.0
            ts["last_update_ms"] = 0.0
            ts["center"] = (0.0, 0.0, 0.0)
            ts["radius"] = 0.0
            ts["armed"] = 1
            ts["has_rearm_anchor"] = 0
            ts["active_tri_count"] = 0
            ts["fire_count"] = 0
        for bi in range(b.num_trigger_bindings):
            s.trigger_bind_states[env_id, bi]["normal"] = (0.0, 0.0, 0.0)
            s.trigger_bind_states[env_id, bi]["motion"] = (0.0, 0.0, 0.0)
            s.trigger_bind_states[env_id, bi]["has_prev_center"] = 0

        if b.num_models > 0 or b.num_triggers > 0:
            self._render_all(env_id, reset_time_ms)

    @staticmethod
    def _transform_point(pt: Sequence[float], mat: np.ndarray) -> tuple[float, float, float]:
        p0, p1, p2 = float(pt[0]), float(pt[1]), float(pt[2])
        x = f32(f32(f32(f32(float(mat[0]) * p0) + f32(float(mat[4]) * p1)) + f32(float(mat[8]) * p2)) + float(mat[12]))
        y = f32(f32(f32(f32(float(mat[1]) * p0) + f32(float(mat[5]) * p1)) + f32(float(mat[9]) * p2)) + float(mat[13]))
        z = f32(f32(f32(f32(float(mat[2]) * p0) + f32(float(mat[6]) * p1)) + f32(float(mat[10]) * p2)) + float(mat[14]))
        return (x, z, f32(-y))

    def update_world_obstacles(
        self, time_ms: float, paired_pos: Sequence[float], env_id: int = 0
    ) -> None:
        b = self.bundle
        if b.num_models <= 0:
            return
        s = self.state
        s.has_pending_flag[env_id] = 0
        s.pending_count[env_id] = 0
        paired = int(s.paired_flag[env_id]) != 0
        now = float(js_to_uint32(js_trunc(time_ms)))
        third = f32(0.3333300054)
        mats = s.node_matrices[env_id]
        binds = s.bind_states[env_id]
        tris = s.current_tris[env_id]

        for m_idx in range(b.num_models):
            model = b.models[m_idx]
            anim = s.anim_states[env_id, m_idx]
            first = float(anim["last_update_ms"]) == 0.0
            if first:
                anim["last_update_ms"] = now
            if not first and paired and js_to_uint32(now - float(anim["last_update_ms"])) < 333:
                rng = f32(f32(float(anim["radius"]) * 4.0) + 10.0)
                dx = f32(float(anim["center"][0]) - float(paired_pos[0]))
                dy = f32(float(anim["center"][1]) - float(paired_pos[1]))
                dz = f32(float(anim["center"][2]) - float(paired_pos[2]))
                if f32(f32(f32(dx * dx) + f32(dz * dz)) + f32(dy * dy)) > f32(rng * rng):
                    continue

            elapsed = float(js_to_uint32(now - float(anim["last_update_ms"])))
            b_start = int(model["bind_start"])
            b_count = int(model["bind_count"])
            vf = float(model["vel_factor"])
            pm = int(model["press_mode"])

            for i in range(b_count):
                bid = b_start + i
                src = b.bindings[bid]
                bs = binds[bid]
                tri = tris[bid]
                mat = mats[int(src["global_node_idx"])]
                pa = self._transform_point(src["local_a"], mat)
                pb = self._transform_point(src["local_b"], mat)
                pc = self._transform_point(src["local_c"], mat)
                ab = _v_sub(pb, pa)
                ac = _v_sub(pc, pa)
                cr = _v_cross(ab, ac)
                clen = f32(math.sqrt(f32(f32(f32(cr[0] * cr[0]) + f32(cr[2] * cr[2])) + f32(cr[1] * cr[1]))))
                if clen > 0.0:
                    bs["normal"] = (f32(cr[0] / clen), f32(cr[1] / clen), f32(cr[2] / clen))
                cx = f32(f32(f32(pa[0] + pb[0]) + pc[0]) * third)
                cy = f32(f32(f32(pa[1] + pb[1]) + pc[1]) * third)
                cz = f32(f32(f32(pa[2] + pb[2]) + pc[2]) * third)
                if int(bs["has_prev_center"]) != 0 and elapsed != 0.0:
                    inv_e = f32(elapsed)
                    bs["motion"] = (
                        f32(f32(f32(cx - float(bs["prev_center"][0])) * 1000.0) / inv_e),
                        f32(f32(f32(cy - float(bs["prev_center"][1])) * 1000.0) / inv_e),
                        f32(f32(f32(cz - float(bs["prev_center"][2])) * 1000.0) / inv_e),
                    )
                bs["prev_center"] = (cx, cy, cz)
                bs["has_prev_center"] = 1

                tri["a"] = pa
                tri["b"] = pb
                tri["c"] = pc
                tri["ab"] = ab
                tri["ac"] = ac
                tri["normal"] = bs["normal"]
                tri["motion"] = bs["motion"]
                tri["vel_factor"] = vf
                tri["press_mode"] = pm

            if b_count > 0:
                tot = f32(float(b_count))
                sx = sy = sz = 0.0
                for i in range(b_count):
                    sx = f32(sx + float(binds[b_start + i]["prev_center"][0]))
                for i in range(b_count):
                    sy = f32(sy + float(binds[b_start + i]["prev_center"][1]))
                for i in range(b_count):
                    sz = f32(sz + float(binds[b_start + i]["prev_center"][2]))
                c_xyz = (f32(sx / tot), f32(sy / tot), f32(sz / tot))
            else:
                c_xyz = (0.0, 0.0, 0.0)
            anim["center"] = c_xyz
            anim["current_tri_count"] = b_count
            anim["last_update_ms"] = now

            sq = 0.0
            for i in range(b_count):
                tri = tris[b_start + i]
                for key in ("a", "b", "c"):
                    pt = tri[key]
                    dx = float(pt[0]) - c_xyz[0]
                    dy = float(pt[1]) - c_xyz[1]
                    dz = float(pt[2]) - c_xyz[2]
                    d2 = dx * dx + dy * dy + dz * dz
                    if d2 > sq:
                        sq = d2
            anim["radius"] = f32(math.sqrt(sq))

    def register_world_obstacle_pair(self, pos: Sequence[float], env_id: int = 0) -> None:
        b = self.bundle
        if b.num_models <= 0:
            return
        s = self.state
        s.paired_flag[env_id] = 1
        s.has_pending_flag[env_id] = 1
        reg = 0
        for m_idx in range(b.num_models):
            anim = s.anim_states[env_id, m_idx]
            r4 = f32(float(anim["radius"]) * 4.0)
            dx = f32(float(anim["center"][0]) - float(pos[0]))
            dy = f32(float(anim["center"][1]) - float(pos[1]))
            dz = f32(float(anim["center"][2]) - float(pos[2]))
            d2 = f32(f32(f32(dx * dx) + f32(dz * dz)) + f32(dy * dy))
            if d2 < f32(r4 * r4) and reg < KART_MAX_PAIRED_OBSTACLES:
                s.pending_models[env_id, reg] = m_idx
                reg += 1
        s.pending_count[env_id] = reg

    def commit_world_obstacle_snapshot(self, env_id: int = 0) -> None:
        b = self.bundle
        if b.num_models <= 0:
            return
        s = self.state
        total = 0
        if int(s.has_pending_flag[env_id]) != 0:
            for p in range(int(s.pending_count[env_id])):
                m_idx = int(s.pending_models[env_id, p])
                model = b.models[m_idx]
                tc = int(s.anim_states[env_id, m_idx]["current_tri_count"])
                bs = int(model["bind_start"])
                if tc > 0:
                    s.committed_tris[env_id, total : total + tc] = s.current_tris[env_id, bs : bs + tc]
                    total += tc
        s.committed_tri_count[env_id] = total
        s.has_pending_flag[env_id] = 0
        s.pending_count[env_id] = 0

    def after_step(self, time_ms: float, env_id: int = 0) -> None:
        if self.bundle.num_models > 0 or self.bundle.num_triggers > 0:
            self._render_all(env_id, time_ms)

    def step_tick(self, now_ms: float, kart_pos: Sequence[float], env_id: int = 0) -> None:
        """Advance one full tick (`8ms` or `16ms`): update -> pair -> commit -> render."""
        self.state.has_pending_flag[env_id] = 0
        self.state.pending_count[env_id] = 0
        if self.bundle.num_models > 0:
            self.update_world_obstacles(now_ms, kart_pos, env_id=env_id)
            self.register_world_obstacle_pair(kart_pos, env_id=env_id)
            self.commit_world_obstacle_snapshot(env_id=env_id)
        if self.bundle.num_triggers > 0:
            cam = kart_pos if int(self.state.paired_flag[env_id]) != 0 else None
            self.update_dynamic_triggers(now_ms, cam, env_id=env_id)
        self.after_step(now_ms, env_id=env_id)

    def query_ray(
        self,
        origin: Sequence[float],
        movement: Sequence[float],
        include_walls: bool,
        static_hit: Mapping[str, Any] | None = None,
        env_id: int = 0,
    ) -> dict[str, Any] | None:
        """Bit-exact `Track::rayQuery` tie-break (`world.cpp:71-95`)."""
        s = self.state
        cnt = int(s.committed_tri_count[env_id])
        obs_best = -1
        obs_frac = float("inf")
        tris = s.committed_tris[env_id]
        for i in range(cnt):
            tri = tris[i]
            if not include_walls and abs(float(tri["normal"][1])) < 0.6499999761581421:
                continue
            frac = ray_triangle_fraction_0ulp(tri["a"], tri["ab"], tri["ac"], origin, movement, self.physics_version)
            if frac is None or frac >= obs_frac:
                continue
            obs_best = i
            obs_frac = frac

        static_frac = float(static_hit["fraction"]) if static_hit is not None else float("inf")
        if math.isinf(static_frac) or obs_frac < static_frac:
            if obs_best < 0 or math.isinf(obs_frac):
                return None
            tri = tris[obs_best]
            return {
                "fraction": obs_frac,
                "obstacleSource": True,
                "point": (
                    f32(float(origin[0]) + f32(float(movement[0]) * obs_frac)),
                    f32(float(origin[1]) + f32(float(movement[1]) * obs_frac)),
                    f32(float(origin[2]) + f32(float(movement[2]) * obs_frac)),
                ),
                "normal": (float(tri["normal"][0]), float(tri["normal"][1]), float(tri["normal"][2])),
                "surfaceVelocity": (float(tri["motion"][0]), float(tri["motion"][1]), float(tri["motion"][2])),
            }
        return dict(static_hit) if static_hit is not None else None

    def query_obb(
        self,
        center: Sequence[float],
        axes: Sequence[Sequence[float]],
        half_extents: Sequence[float],
        env_id: int = 0,
    ) -> list[dict[str, Any]]:
        s = self.state
        cnt = int(s.committed_tri_count[env_id])
        tris = s.committed_tris[env_id]
        hits: list[dict[str, Any]] = []
        for i in range(cnt):
            tri = tris[i]
            if not triangle_intersects_obb_0ulp(tri["a"], tri["b"], tri["c"], center, axes, half_extents):
                continue
            hits.append(
                {
                    "normal": (float(tri["normal"][0]), float(tri["normal"][1]), float(tri["normal"][2])),
                    "motion": (float(tri["motion"][0]), float(tri["motion"][1]), float(tri["motion"][2])),
                    "velFactor": float(tri["vel_factor"]),
                    "pressMode": int(tri["press_mode"]),
                }
            )
        return hits

    def digest_current_triangles(self, env_id: int = 0) -> tuple[int, int, int]:
        d = ParityDigest()
        count = 0
        s = self.state
        for m_idx in range(self.bundle.num_models):
            model = self.bundle.models[m_idx]
            tc = int(s.anim_states[env_id, m_idx]["current_tri_count"])
            bs = int(model["bind_start"])
            for i in range(tc):
                tri = s.current_tris[env_id, bs + i]
                d.mix_vec(tri["a"])
                d.mix_vec(tri["b"])
                d.mix_vec(tri["c"])
                d.mix_vec(tri["normal"])
                d.mix_vec(tri["motion"])
                d.mix(float(tri["vel_factor"]))
                count += 1
        return count, d.a, d.b

    def digest_obb_overlaps(
        self,
        center: Sequence[float],
        axes: Sequence[Sequence[float]],
        half_extents: Sequence[float],
        env_id: int = 0,
    ) -> tuple[int, int, int]:
        hits = self.query_obb(center, axes, half_extents, env_id=env_id)
        d = ParityDigest()
        for h in hits:
            d.mix_vec(h["normal"])
            d.mix_vec(h["motion"])
            d.mix(h["velFactor"])
            d.mix(float(h["pressMode"]))
        return len(hits), d.a, d.b

    # ---- Kart-vs-Obstacle Collision, Crusher, Suppression, Pads, Rails & Triggers ----

    @staticmethod
    def _visual_scale_mode(kart: np.ndarray) -> int:
        c02 = f32(0.2)
        vs = kart["visual_scale_a"]
        return 3 if float(vs[1]) == c02 else (2 if float(vs[0]) == c02 else (1 if float(vs[2]) == c02 else 0))

    @staticmethod
    def _set_visual_scale_mode(kart: np.ndarray, mode: float) -> None:
        c12, c02 = f32(1.2), f32(0.2)
        kart["visual_scale_a"] = (c12, c12, c02) if mode == 1.0 else (c02, c12, c12)

    @staticmethod
    def _make_secondary_box(
        kart: np.ndarray,
    ) -> tuple[tuple[float, float, float], list[tuple[float, float, float]], tuple[float, float, float]]:
        h = f32(f32(float(kart["raw_height"]) * float(kart["event_scale_primary"][2])))
        up = (float(kart["up"][0]), float(kart["up"][1]), float(kart["up"][2]))
        v0 = _v_scale(up, h)
        center = (f32(float(kart["pos"][0]) + v0[0]), f32(float(kart["pos"][1]) + v0[1]), f32(float(kart["pos"][2]) + v0[2]))
        axes = [
            (float(kart["right"][0]), float(kart["right"][1]), float(kart["right"][2])),
            (float(kart["forward"][0]), float(kart["forward"][1]), float(kart["forward"][2])),
            up,
        ]
        sx = f32(float(kart["shape_scale_x"]) * float(kart["event_scale_primary"][0]))
        sy = f32(float(kart["shape_scale_y"]) * float(kart["event_scale_primary"][1]))
        he = (
            f32(float(kart["raw_half_width"]) * sx),
            f32(float(kart["raw_half_length"]) * sy),
            f32(f32(0.699999988079071) * h),
        )
        return center, axes, he

    def resolve_kart_collision(
        self, kart: np.ndarray, dt_s: float = 0.002, env_id: int = 0
    ) -> bool:
        """Exact `resolveVehicleObstacleCollisions` + `updateObstacleCollisionResetTimer`."""
        kart["giant_obstacle_low_hit"] = 0
        response_hit = False
        if int(kart["obstacle_suppression_latch"]) == 0 and int(self.state.committed_tri_count[env_id]) > 0:
            center, axes, he = self._make_secondary_box(kart)
            hits = self.query_obb(center, axes, he, env_id=env_id)
            pos_dir = False
            neg_dir = False
            for ob in hits:
                normal = _v_scale(ob["normal"], 1.0)
                motion = _v_scale(ob["motion"], f32(ob["velFactor"]))
                driven = f32(f32(motion[0] * normal[0]) + f32(motion[2] * normal[2])) < -0.7
                vel = (float(kart["vel"][0]), float(kart["vel"][1]), float(kart["vel"][2]))
                resolved = False
                incoming = (0.0, 0.0, 0.0)
                lat_vel = (0.0, 0.0, 0.0)
                if driven:
                    if _road_dot(normal, vel) < 0.0:
                        hv = _v_scale(vel, 0.5)
                        incoming = _v_scale(normal, _road_dot(normal, hv))
                        lat_vel = _v_sub(hv, incoming)
                        resolved = True
                else:
                    rel_v = _v_sub(vel, _v_scale(motion, 1.6180000305175781))
                    if _road_dot(normal, rel_v) < 0.0:
                        incoming = _v_scale(normal, _road_dot(normal, rel_v))
                        lat_vel = _v_sub(vel, incoming)
                        resolved = True

                if resolved:
                    response_hit = True
                    fwd = (float(kart["forward"][0]), float(kart["forward"][1]), float(kart["forward"][2]))
                    right = (float(kart["right"][0]), float(kart["right"][1]), float(kart["right"][2]))
                    up = (float(kart["up"][0]), float(kart["up"][1]), float(kart["up"][2]))
                    if normal[1] > 0.6499999761581421:
                        rebound = f32(f32(0.699999988079071) * abs(_road_dot(normal, fwd)))
                        kart["vel"] = _v_sub(lat_vel, _v_scale(incoming, rebound))
                        kart["collision_response_mag_b6c"] = _road_len(incoming)
                        axis = _v_cross(normal, up)
                        kart["ang_vel"][0] = f32(float(kart["ang_vel"][0]) - f32(_road_dot(axis, right) * f32(0.1)))
                        kart["ang_vel"][2] = f32(float(kart["ang_vel"][2]) - f32(_road_dot(axis, fwd) * f32(0.1)))
                    else:
                        kart["giant_obstacle_low_hit"] = 1
                        if float(kart["drift_gauge_reset"]) != 0.0:
                            pres = f32(float(kart["drift_gauge_preserve_pct"]))
                            if pres == 0.0:
                                kart["drift_tail_latch"] = 0
                                kart["drift_gauge_window"] = 0
                                kart["drift_gauge_elapsed"] = 0.0
                            kart["pending_gauge"] = f32(float(kart["pending_gauge"]) * pres)
                        impact = _road_len(incoming)
                        if impact > f32(10.0):
                            kart["strong_lateral_collision"] = 1
                        kart["collision_motion_hit"] = 1
                        kart["collision_motion_strength"] = max(float(kart["collision_motion_strength"]), impact)
                        kart["collision_audio_strength"] = max(float(kart["collision_audio_strength"]), impact)
                        slide_spd = _road_len(lat_vel)
                        lat_rec = min(f32(f32(1.5) * impact), f32(f32(0.6000000238418579) * slide_spd))
                        sdir = _v_scale(lat_vel, f32(1.0 / slide_spd)) if slide_spd > 0.0 else (0.0, 0.0, 0.0)
                        rec = _v_sub(_v_scale(incoming, f32(-1.5)), _v_scale(sdir, lat_rec))
                        rec = (rec[0], 0.0, rec[2])
                        kart["vel"] = _v_add(vel, rec)
                        cur_v = (float(kart["vel"][0]), float(kart["vel"][1]), float(kart["vel"][2]))
                        fc = _road_dot(normal, fwd)
                        rc_d = _road_dot(normal, right)
                        hi_imp = abs(f32(_road_dot(normal, cur_v) * f32(0.5)))
                        iscale = min(f32(30.0), max(f32(1.0), hi_imp))
                        if abs(f32(fc * f32(0.8))) <= abs(rc_d):
                            yaw = f32(f32(fc * (f32(1.0) if rc_d <= 0.0 else f32(-1.0))) * iscale)
                        else:
                            yaw = f32(f32(rc_d * (f32(-1.0) if fc <= 0.0 else f32(1.0))) * iscale)
                        ang = (float(kart["ang_vel"][0]), float(kart["ang_vel"][1]), float(kart["ang_vel"][2]))
                        if _road_dot((0.0, yaw, 0.0), ang) <= 1.0:
                            kart["ang_vel"][1] = f32(ang[1] + yaw)
                    kart["steering_envelope"] = 0.0

                pm = ob["pressMode"]
                if pm == KART_OBS_PRESS_HARD_STOP:
                    kart["press_state"] = 1.0
                    self._set_visual_scale_mode(kart, 1.0)
                    kart["obstacle_suppression_rem_ms"] = 500.0
                    kart["press_protected_1c0"] = 1
                    kart["vel"] = (0.0, 0.0, 0.0)
                    kart["ang_vel"] = (0.0, 0.0, 0.0)
                    kart["collision_response_mag_b6c"] = 0.0
                    kart["obstacle_suppression_latch"] = 1
                    continue
                if pm == KART_OBS_PRESS_DIRECTIONAL:
                    if (motion[2] > 0.0 and motion[0] == 0.0 and motion[1] == 0.0) or (
                        motion[0] < 0.0 and motion[2] == 0.0 and motion[1] == 0.0
                    ):
                        pos_dir = True
                    if (motion[2] < 0.0 and motion[0] == 0.0 and motion[1] == 0.0) or (
                        motion[0] > 0.0 and motion[2] == 0.0 and motion[1] == 0.0
                    ):
                        neg_dir = True
                    if motion[1] < -50.0 and motion[0] < f32(0.01) and motion[2] == 0.0:
                        if self._visual_scale_mode(kart) == 0:
                            kart["press_state"] = 1.0
                            self._set_visual_scale_mode(kart, 1.0)
                            kart["obstacle_suppression_rem_ms"] = 2000.0
                            kart["automatic_reset_request"] = 1
                    elif (abs(motion[0]) > 0.0 or abs(motion[2]) > 0.0) and pos_dir and neg_dir and self._visual_scale_mode(kart) == 0:
                        kart["press_state"] = 2.0
                        self._set_visual_scale_mode(kart, 2.0)
                        kart["obstacle_suppression_rem_ms"] = 2000.0
                        kart["automatic_reset_request"] = 1

        if not response_hit:
            kart["auto_reset_obstacle_time"] = 0.0
        else:
            nxt = f32(float(kart["auto_reset_obstacle_time"]) + dt_s)
            if nxt > f32(0.4):
                kart["automatic_reset_request"] = 1
            kart["auto_reset_obstacle_time"] = nxt

        if int(kart["collision_motion_hit"]) != 0 or response_hit:
            kart["wall_gauge_window_triggered"] = 1
            kart["instant_wall_window_triggered"] = 1
        return response_hit

    def advance_suppression(self, kart: np.ndarray, elapsed_ms: float) -> None:
        rem = float(kart["obstacle_suppression_rem_ms"])
        if rem <= 0.0:
            return
        rem = max(0.0, rem - max(0.0, js_trunc(elapsed_ms)))
        kart["obstacle_suppression_rem_ms"] = rem
        if rem != 0.0:
            return
        if int(kart["race_motion_locked"]) == 0:
            kart["press_protected_1c0"] = 0
        kart["press_state"] = 0.0
        kart["obstacle_suppression_latch"] = 0
        if self._visual_scale_mode(kart) != 0:
            kart["visual_scale_restore_pending"] = 1

    def apply_pad_consumer(
        self, pad_idx: int, kart: np.ndarray, dt_s: float = 0.002, env_id: int = 0
    ) -> tuple[float, float, float]:
        """Apply boost/jump/pull pad `PadConsumerABI` and return generated drive force."""
        force = (0.0, 0.0, 0.0)
        if pad_idx < 0 or pad_idx >= self.bundle.num_pad_consumers:
            return force
        pad = self.bundle.pad_consumers[pad_idx]
        kind = int(pad["kind"])
        p = [float(pad["params"][i]) for i in range(4)]
        rs = self.state.rail_states[env_id]

        if kind == KART_PAD_BCHARGE:
            lim = f32(max(float(kart["drift_max_gauge"]), 1.0))
            kart["committed_gauge"] = f32(min(lim, f32(float(kart["committed_gauge"]) + f32(1.6))))
            return force
        if kind == KART_PAD_RESET_KR:
            kart["automatic_reset_request"] = 1
            return force
        if kind == KART_PAD_BH:
            strength = f32(p[0])
            off = _v_sub((p[1], p[2], p[3]), (float(kart["pos"][0]), float(kart["pos"][1]), float(kart["pos"][2])))
            dist = _road_len(off)
            unit = (f32(off[0] / dist), f32(off[1] / dist), f32(off[2] / dist)) if dist != 0.0 else off
            inv_d = (f32(unit[0] / dist), f32(unit[1] / dist), f32(unit[2] / dist))
            acc = _v_scale(inv_d, f32(strength * 25.0))
            kart["vel"] = (f32(float(kart["vel"][0]) + acc[0]), float(kart["vel"][1]), f32(float(kart["vel"][2]) + acc[2]))
        elif kind == KART_PAD_MZ:
            strength = f32(p[0])
            ox = f32(p[1] - float(kart["pos"][0]))
            oz = f32(p[3] - float(kart["pos"][2]))
            kart["vel"] = (f32(ox * strength), 0.0, f32(oz * strength))
            kart["road_action_code"] = 16
        elif kind == KART_PAD_BS:
            strength = f32(p[0])
            vel = (float(kart["vel"][0]), float(kart["vel"][1]), float(kart["vel"][2]))
            spd = _road_len(vel)
            cdir = (f32(vel[0] / spd), f32(vel[1] / spd), f32(vel[2] / spd)) if spd > 0.0 else (0.0, 0.0, 0.0)
            aux = (float(kart["wheels_aux_dir"][0]), float(kart["wheels_aux_dir"][1]), float(kart["wheels_aux_dir"][2]))
            wanted = _v_scale(aux, strength)
            cur = _v_scale(_v_scale(cdir, strength), f32(0.699999988079071))
            force = _v_sub(wanted, cur)
            kart["road_action_code"] = 13

        el = f32(dt_s)
        cd = float(kart["road_cooldown"])
        kart["road_cooldown"] = f32(cd - el) if el <= cd else 0.0
        if float(kart["road_cooldown"]) != 0.0:
            return force
        jcd = f32(0.30000001192092896)
        if kind == KART_PAD_JM:
            aux = (float(kart["wheels_aux_dir"][0]), float(kart["wheels_aux_dir"][1]), float(kart["wheels_aux_dir"][2]))
            dv = _v_add(_v_scale((0.0, 1.0, 0.0), p[0]), _v_scale(aux, p[1]))
            kart["vel"] = _v_add((float(kart["vel"][0]), float(kart["vel"][1]), float(kart["vel"][2])), dv)
            kart["road_cooldown"] = jcd
            kart["road_action_code"] = 14
            if int(rs["motion_mode"]) != KART_RAIL_MODE_ROAD:
                rs["rail_return_delay"] = f32(0.10000000149011612)
                rs["motion_mode"] = KART_RAIL_MODE_RELEASE_6
        elif kind == KART_PAD_DJ:
            kart["vel"] = (f32(p[0]), f32(p[1]), f32(p[2]))
            kart["road_cooldown"] = jcd
            kart["road_action_code"] = 15
            if int(rs["motion_mode"]) != KART_RAIL_MODE_ROAD:
                rs["rail_return_delay"] = f32(0.10000000149011612)
                rs["motion_mode"] = KART_RAIL_MODE_RELEASE_6
        return force

    # ---- 3D Rail Spline State Machine ----

    def enter_rail_mode(self, kart: np.ndarray, env_id: int = 0) -> None:
        rs = self.state.rail_states[env_id]
        if int(rs["motion_mode"]) in (KART_RAIL_MODE_LOCKED_ENTRY, KART_RAIL_MODE_LOCKED_CRUISE):
            return
        rs["motion_mode"] = KART_RAIL_MODE_CAPTURE_WAIT
        rs["rail_capture_delay"] = f32(0.009999999776482582)
        timeout = f32(1.6180000305175781)
        spd_kmh = f32(float(kart["body_speed"]) * f32(3.5999999046325684))
        if spd_kmh < 100.0:
            diff = f32(100.0 - spd_kmh)
            timeout = f32(timeout + f32(f32(diff * diff) / 1000.0))
        rs["rail_capture_timeout"] = timeout
        rs["rail_rel_orient"] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
        rs["rail_scalar_0"] = 0.0
        rs["rail_scalar_1"] = 0.0
        rs["rail_scalar_2"] = 0.0
        rs["rail_bad_geometry_timer"] = 0.0

    def _project_section_dist(self, pos: tuple[float, float, float], sec_idx: int) -> float:
        b = self.bundle
        if sec_idx < 0 or sec_idx >= b.num_rail_sections:
            return 0.0
        sec = b.rail_sections[sec_idx]
        cnt = int(sec["frame_count"])
        if cnt <= 0:
            return 0.0
        fs = int(sec["frame_start"])

        def _rdot(u: tuple[float, float, float], v: tuple[float, float, float]) -> float:
            return f32(f32(f32(u[0] * v[0]) + f32(f32(-u[2]) * f32(-v[2]))) + f32(u[1] * v[1]))

        def _rlen(u: tuple[float, float, float]) -> float:
            return f32(math.sqrt(f32(f32(f32(u[0] * u[0]) + f32(u[2] * u[2])) + f32(u[1] * u[1]))))

        after = 0
        while after < cnt:
            fr = b.rail_frames[fs + after]
            fp = (float(fr["position"][0]), float(fr["position"][1]), float(fr["position"][2]))
            ff = (float(fr["forward"][0]), float(fr["forward"][1]), float(fr["forward"][2]))
            if _rdot(_v_sub(pos, fp), ff) < 0.0:
                break
            after += 1
        if after == 0:
            return 0.0
        dist = 0.0
        before = 0
        while before + 1 < after:
            f0 = b.rail_frames[fs + before]["position"]
            f1 = b.rail_frames[fs + before + 1]["position"]
            dist = f32(dist + _rlen(_v_sub((float(f1[0]), float(f1[1]), float(f1[2])), (float(f0[0]), float(f0[1]), float(f0[2])))))
            before += 1
        fb_rec = b.rail_frames[fs + before]
        pb = (float(fb_rec["position"][0]), float(fb_rec["position"][1]), float(fb_rec["position"][2]))
        fb = (float(fb_rec["forward"][0]), float(fb_rec["forward"][1]), float(fb_rec["forward"][2]))
        if after == cnt:
            local = _rdot(_v_sub(pos, pb), fb)
        else:
            fa_rec = b.rail_frames[fs + after]["position"]
            seg = _v_sub((float(fa_rec[0]), float(fa_rec[1]), float(fa_rec[2])), pb)
            slen = _rlen(seg)
            if slen > f32(0.10000000149011612):
                neg_z = f32(-seg[2])
                unit = (f32(seg[0] / slen), f32(seg[1] / slen), f32(-f32(neg_z / slen)))
                local = max(0.0, _rdot(_v_sub(pos, pb), unit))
            else:
                local = _rdot(_v_sub(pos, pb), fb)
        dist = f32(dist + f32(local))
        return float(sec["length"]) if dist > float(sec["length"]) else dist

    def _sample_route(
        self, start_sec: int, start_local: float, lookahead: float, choice: float = 0.0
    ) -> dict[str, Any]:
        b = self.bundle
        if start_sec < 0 or start_sec >= b.num_rail_sections:
            return {"sampled": False}
        sec_idx = start_sec
        loc = start_local
        rem = f32(max(0.0, lookahead))
        guard = 0
        while rem > 0.0 and guard < b.num_rail_sections * 2 + 4:
            guard += 1
            sec = b.rail_sections[sec_idx]
            if f32(loc + rem) <= float(sec["length"]):
                break
            rem = f32(rem - f32(float(sec["length"]) - loc))
            oc = int(sec["out_edge_count"])
            if oc <= 0:
                rem = 0.0
                break
            ch_i = js_to_uint32(choice) % oc
            sec_idx = int(b.rail_out_edges[int(sec["out_edge_start"]) + ch_i]["target_section"])
            loc = 0.0
        loc = f32(loc + rem)
        sec = b.rail_sections[sec_idx]
        fs = int(sec["frame_start"])
        prec = 0.0
        for i in range(int(sec["frame_count"]) - 1):
            f0 = b.rail_frames[fs + i]
            f1 = b.rail_frames[fs + i + 1]
            p0 = (float(f0["position"][0]), float(f0["position"][1]), float(f0["position"][2]))
            p1 = (float(f1["position"][0]), float(f1["position"][1]), float(f1["position"][2]))
            d = _v_sub(p1, p0)
            slen = f32(math.sqrt(f32(f32(f32(d[0] * d[0]) + f32(d[2] * d[2])) + f32(d[1] * d[1]))))
            end_d = f32(prec + slen)
            if prec <= loc <= end_d:
                frac = f32(f32(loc - prec) / slen) if slen > 0.0 else 0.0
                d0 = (float(f0["forward"][0]), float(f0["forward"][1]), float(f0["forward"][2]))
                d1 = (float(f1["forward"][0]), float(f1["forward"][1]), float(f1["forward"][2]))
                u0 = (float(f0["up"][0]), float(f0["up"][1]), float(f0["up"][2]))
                u1 = (float(f1["up"][0]), float(f1["up"][1]), float(f1["up"][2]))
                return {
                    "sampled": True,
                    "section": sec_idx,
                    "includesRail": int(sec["surface_includes_rail"]) != 0,
                    "point": _v_add(p0, _v_scale(_v_sub(p1, p0), frac)),
                    "direction": _v_add(d0, _v_scale(_v_sub(d1, d0), frac)),
                    "up": _v_add(u0, _v_scale(_v_sub(u1, u0), frac)),
                }
            prec = end_d
        return {"sampled": False, "section": sec_idx, "includesRail": int(sec["surface_includes_rail"]) != 0}

    def step_rail_substep(
        self,
        kart: np.ndarray,
        dt_s: float = 0.002,
        forward: float = 1.0,
        reverse: float = 0.0,
        steer: float = 0.0,
        env_id: int = 0,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Step 3D rail capture, spline frame, rail dynamics, or road return for one substep."""
        b = self.bundle
        rs = self.state.rail_states[env_id]
        mm = int(rs["motion_mode"])
        force = (0.0, 0.0, 0.0)
        torque = (0.0, 0.0, 0.0)

        if mm == KART_RAIL_MODE_ROAD:
            rpad = int(kart["wheels_rail_contact_pad_idx"])
            if 0 <= rpad < b.num_pad_consumers and int(b.pad_consumers[rpad]["rail_cfg_idx"]) >= 0:
                self.enter_rail_mode(kart, env_id=env_id)
                mm = int(rs["motion_mode"])

        if mm == KART_RAIL_MODE_CAPTURE_WAIT:
            cfg_idx = -1
            for pidx in (int(kart["wheels_rail_contact_pad_idx"]), int(kart["wheels_road_pad_idx"])):
                if 0 <= pidx < b.num_pad_consumers and int(b.pad_consumers[pidx]["rail_cfg_idx"]) >= 0:
                    cfg_idx = int(b.pad_consumers[pidx]["rail_cfg_idx"])
                    break
            if cfg_idx < 0 and int(rs["rail_contact_cfg_idx"]) >= 0:
                cfg_idx = int(rs["rail_contact_cfg_idx"])
            if cfg_idx < 0 or cfg_idx >= b.num_rail_configs:
                rs["rail_capture_timeout"] = f32(float(rs["rail_capture_timeout"]) - dt_s)
                if float(rs["rail_capture_timeout"]) < 0.0:
                    rs["rail_return_delay"] = f32(1.0)
                    rs["motion_mode"] = KART_RAIL_MODE_RELEASE_5
                return force, torque
            rs["rail_capture_delay"] = f32(float(rs["rail_capture_delay"]) - dt_s)
            if float(rs["rail_capture_delay"]) < 0.0 and b.has_rail_capture_dist:
                pos = (float(kart["pos"][0]), float(kart["pos"][1]), float(kart["pos"][2]))
                rs["route_distance"] = self._project_section_dist(pos, int(rs["route_section"]))
                smp = self._sample_route(int(rs["route_section"]), float(rs["route_distance"]), 0.0)
                if smp.get("sampled") and _road_len(_v_sub(pos, smp["point"])) < b.rail_capture_distance and smp["point"][1] < f32(pos[1] + 1.0):
                    smp1 = self._sample_route(int(rs["route_section"]), float(rs["route_distance"]), 1.0)
                    if smp1.get("sampled") and smp1.get("includesRail"):
                        disp = _v_sub(smp1["point"], pos)
                        if _road_len(disp) >= f32(0.30000001192092896) and _road_dot(disp, smp1["direction"]) >= 0.0:
                            rs["rail_point"] = smp1["point"]
                            rev_d = _v_scale(smp1["direction"], -1.0)
                            rr = _v_cross(rev_d, smp1["up"])
                            ru = _v_cross(rr, rev_d)
                            rs["has_rail_frame"] = 1
                            rs["rail_frame"] = (
                                rr[0], f32(-smp1["direction"][0]), ru[0],
                                f32(-rr[2]), smp1["direction"][2], f32(-ru[2]),
                                rr[1], f32(-smp1["direction"][1]), ru[1],
                            )
                            rs["has_rail_config"] = 1
                            rs["active_rail_cfg_idx"] = cfg_idx
                            rs["active_rail_cfg"] = b.rail_configs[cfg_idx]
                            rs["rail_return_delay"] = f32(f32(float(kart["drift_trig_time"]) * float(kart["body_speed"])) / 20.0)
                            rs["rail_return_elapsed"] = f32(float(kart["drift_trig_time"]) * 0.5)
                            rs["motion_mode"] = KART_RAIL_MODE_LOCKED_ENTRY
            return force, torque

        if mm in (KART_RAIL_MODE_LOCKED_ENTRY, KART_RAIL_MODE_LOCKED_CRUISE):
            pos = (float(kart["pos"][0]), float(kart["pos"][1]), float(kart["pos"][2]))
            rs["route_distance"] = self._project_section_dist(pos, int(rs["route_section"]))
            smp1 = self._sample_route(int(rs["route_section"]), float(rs["route_distance"]), 1.0)
            if not smp1.get("sampled"):
                return force, torque
            rs["rail_point"] = smp1["point"]
            if not smp1.get("includesRail"):
                kart["staged_ext_force"] = _v_scale((float(kart["up"][0]), float(kart["up"][1]), float(kart["up"][2])), 600000.0)
                rs["rail_return_delay"] = f32(0.10000000149011612)
                rs["motion_mode"] = KART_RAIL_MODE_RELEASE_6
                return force, torque
            disp = _v_sub(smp1["point"], pos)
            if _road_len(disp) < f32(0.30000001192092896) or _road_dot(disp, smp1["direction"]) < 0.0:
                rs["rail_bad_geometry_timer"] = f32(float(rs["rail_bad_geometry_timer"]) + dt_s)
                if float(rs["rail_bad_geometry_timer"]) > f32(0.5):
                    kart["rail_reset_request"] = 1
                return force, torque
            rs["rail_bad_geometry_timer"] = 0.0
            cfg = rs["active_rail_cfg"]
            up = (float(kart["up"][0]), float(kart["up"][1]), float(kart["up"][2]))
            tgt = _v_add(smp1["point"], _v_scale(up, float(rs["rail_scalar_0"])))
            tdisp = _v_sub(tgt, pos)
            tdist = _road_len(tdisp)
            tdir = (f32(tdisp[0] / tdist), f32(tdisp[1] / tdist), f32(tdisp[2] / tdist)) if _road_dot(tdisp, tdisp) > 0.0 else (
                float(kart["forward"][0]), float(kart["forward"][1]), float(kart["forward"][2])
            )
            vel = (float(kart["vel"][0]), float(kart["vel"][1]), float(kart["vel"][2]))
            spd = _road_len(vel)
            bspd = max(float(cfg["min_velocity"]), min(float(cfg["max_velocity"]), spd))
            kart["vel"] = _v_scale(tdir, bspd)
            if mm == KART_RAIL_MODE_LOCKED_CRUISE and int(kart["race_motion_locked"]) == 0 and int(kart["press_protected_1c0"]) == 0:
                if forward > 0.0:
                    df = _v_scale(_v_scale(_v_scale(tdir, forward), float(cfg["accel_factor"])), float(kart["live_forward_accel"]))
                    force = _v_add(force, df)
                elif reverse != 0.0:
                    bf = _v_scale(_v_scale(tdir, float(cfg["accel_factor"])), float(kart["grip_brake"]))
                    force = _v_sub(force, bf)
            if mm == KART_RAIL_MODE_LOCKED_ENTRY:
                rs["rail_return_delay"] = f32(float(rs["rail_return_delay"]) - dt_s)
                if f32(float(kart["local_forward_speed"]) * f32(0.2)) > abs(float(kart["local_right_speed"])):
                    rs["rail_return_elapsed"] = f32(float(rs["rail_return_elapsed"]) - dt_s)
                    if float(rs["rail_return_delay"]) < 0.0 and float(rs["rail_return_elapsed"]) < 0.0:
                        rs["motion_mode"] = KART_RAIL_MODE_LOCKED_CRUISE
            gf = _v_scale(_v_scale((float(kart["gravity"][0]), float(kart["gravity"][1]), float(kart["gravity"][2])), float(kart["mass"])), float(cfg["gravity_factor"]))
            force = _v_add(force, gf)
            kart["pos"] = _v_add(pos, _v_scale((float(kart["vel"][0]), float(kart["vel"][1]), float(kart["vel"][2])), dt_s))
            return force, torque

        if mm in (KART_RAIL_MODE_RELEASE_4, KART_RAIL_MODE_RELEASE_5, KART_RAIL_MODE_RELEASE_6):
            rpad = int(kart["wheels_road_pad_idx"])
            on_non_rail_road = (
                int(kart["wheels_grounded"]) != 0
                and 0 <= rpad < b.num_pad_consumers
                and int(b.pad_consumers[rpad]["rail_cfg_idx"]) < 0
            )
            if on_non_rail_road:
                rs["rail_return_delay"] = f32(float(rs["rail_return_delay"]) - dt_s)
                if float(rs["rail_return_delay"]) < 0.0:
                    if mm == KART_RAIL_MODE_RELEASE_4:
                        kart["rail_reset_request"] = 1
                    rs["motion_mode"] = KART_RAIL_MODE_ROAD
        return force, torque

    # ---- Dynamic Event Triggers (`scalePercent` & `gravity`) ----

    def update_dynamic_triggers(
        self, time_ms: float, kart_pos: Sequence[float] | None, env_id: int = 0
    ) -> None:
        b = self.bundle
        if b.num_triggers <= 0:
            return
        s = self.state
        now = float(js_to_uint32(js_trunc(time_ms)))
        third = f32(0.3333300054)
        mats = s.node_matrices[env_id]
        tbinds = s.trigger_bind_states[env_id]
        ttris = s.trigger_tris[env_id]

        for t_idx in range(b.num_triggers):
            desc = b.triggers[t_idx]
            st = s.trigger_states[env_id, t_idx]
            first = float(st["last_update_ms"]) == 0.0
            if not first and kart_pos is not None and js_to_uint32(now - float(st["last_update_ms"])) < 333:
                rng = f32(f32(float(st["radius"]) * 4.0) + 10.0)
                dx = f32(float(st["center"][0]) - float(kart_pos[0]))
                dy = f32(float(st["center"][1]) - float(kart_pos[1]))
                dz = f32(float(st["center"][2]) - float(kart_pos[2]))
                if f32(f32(f32(dx * dx) + f32(dz * dz)) + f32(dy * dy)) > f32(rng * rng):
                    continue
            prev_ms = now if first else float(st["last_update_ms"])
            delta = float(js_to_uint32(now - prev_ms))
            bs0 = int(desc["bind_start"])
            bc = int(desc["bind_count"])
            for i in range(bc):
                bid = bs0 + i
                src = b.trigger_bindings[bid]
                bs = tbinds[bid]
                tri = ttris[bid]
                mat = mats[int(src["global_node_idx"])]
                pa = self._transform_point(src["local_a"], mat)
                pb = self._transform_point(src["local_b"], mat)
                pc = self._transform_point(src["local_c"], mat)
                ab = _v_sub(pb, pa)
                ac = _v_sub(pc, pa)
                cr = _v_cross(ab, ac)
                clen = f32(math.sqrt(f32(f32(f32(cr[0] * cr[0]) + f32(cr[2] * cr[2])) + f32(cr[1] * cr[1]))))
                if clen > 0.0:
                    bs["normal"] = (f32(cr[0] / clen), f32(cr[1] / clen), f32(cr[2] / clen))
                cx = f32(f32(f32(pa[0] + pb[0]) + pc[0]) * third)
                cy = f32(f32(f32(pa[1] + pb[1]) + pc[1]) * third)
                cz = f32(f32(f32(pa[2] + pb[2]) + pc[2]) * third)
                if int(bs["has_prev_center"]) != 0 and delta != 0.0:
                    inv_e = f32(delta)
                    bs["motion"] = (
                        f32(f32(f32(cx - float(bs["prev_center"][0])) * 1000.0) / inv_e),
                        f32(f32(f32(cy - float(bs["prev_center"][1])) * 1000.0) / inv_e),
                        f32(f32(f32(cz - float(bs["prev_center"][2])) * 1000.0) / inv_e),
                    )
                bs["prev_center"] = (cx, cy, cz)
                bs["has_prev_center"] = 1
                tri["a"], tri["b"], tri["c"] = pa, pb, pc
                tri["ab"], tri["ac"] = ab, ac
                tri["normal"], tri["motion"] = bs["normal"], bs["motion"]
                tri["vel_factor"], tri["press_mode"] = 1.0, 0

            if bc > 0:
                tot = f32(float(bc))
                sx = sy = sz = 0.0
                for i in range(bc):
                    sx = f32(sx + float(tbinds[bs0 + i]["prev_center"][0]))
                    sy = f32(sy + float(tbinds[bs0 + i]["prev_center"][1]))
                    sz = f32(sz + float(tbinds[bs0 + i]["prev_center"][2]))
                c_xyz = (f32(sx / tot), f32(sy / tot), f32(sz / tot))
            else:
                c_xyz = (0.0, 0.0, 0.0)
            st["center"] = c_xyz

            sq = 0.0
            pcnt = int(desc["point_count"])
            pstart = int(desc["point_start"])
            if pcnt > 0:
                for p in range(pcnt):
                    tp = b.trigger_points[pstart + p]
                    wp = self._transform_point(tp["local_pos"], mats[int(tp["global_node_idx"])])
                    d2 = (wp[0] - c_xyz[0]) ** 2 + (wp[1] - c_xyz[1]) ** 2 + (wp[2] - c_xyz[2]) ** 2
                    if d2 > sq:
                        sq = d2
            else:
                for i in range(bc):
                    tri = ttris[bs0 + i]
                    for key in ("a", "b", "c"):
                        pt = tri[key]
                        d2 = (float(pt[0]) - c_xyz[0]) ** 2 + (float(pt[1]) - c_xyz[1]) ** 2 + (float(pt[2]) - c_xyz[2]) ** 2
                        if d2 > sq:
                            sq = d2
            st["radius"] = f32(math.sqrt(sq))
            st["active_tri_count"] = bc
            st["last_update_ms"] = now

    def resolve_dynamic_triggers(self, kart: np.ndarray, env_id: int = 0) -> int:
        """Evaluate dynamic `TrackEvent` OBB triggers with 3000ms `EventCollisionLatch`."""
        b = self.bundle
        if b.num_triggers <= 0:
            return 0
        s = self.state
        now = float(js_to_uint32(js_trunc(float(kart["current_update_ms"]))))
        center, axes, he = self._make_secondary_box(kart)
        fired = 0
        ttris = s.trigger_tris[env_id]

        for t_idx in range(b.num_triggers):
            desc = b.triggers[t_idx]
            st = s.trigger_states[env_id, t_idx]
            rearm = float(desc["rearm_ms"]) if float(desc["rearm_ms"]) > 0.0 else KART_TRIGGER_REARM_MS
            r4 = f32(float(st["radius"]) * 4.0)
            dx = f32(float(st["center"][0]) - float(kart["pos"][0]))
            dy = f32(float(st["center"][1]) - float(kart["pos"][1]))
            dz = f32(float(st["center"][2]) - float(kart["pos"][2]))
            overlaps = False
            if f32(f32(f32(dx * dx) + f32(dz * dz)) + f32(dy * dy)) < f32(r4 * r4):
                bs0 = int(desc["bind_start"])
                for i in range(int(st["active_tri_count"])):
                    tri = ttris[bs0 + i]
                    if triangle_intersects_obb_0ulp(tri["a"], tri["b"], tri["c"], center, axes, he):
                        overlaps = True
                        break

            if int(st["armed"]) == 0 and int(st["has_rearm_anchor"]) != 0:
                if not overlaps and float(js_to_uint32(now - float(st["rearm_anchor_ms"]))) >= rearm:
                    st["armed"] = 1
                    st["has_rearm_anchor"] = 0

            if overlaps and int(st["armed"]) != 0:
                st["armed"] = 0
                st["has_rearm_anchor"] = 1
                st["rearm_anchor_ms"] = now
                st["fire_count"] = int(st["fire_count"]) + 1
                fired += 1
                if int(desc["has_scale"]) != 0:
                    pct = float(desc["scale_percent"])
                    if pct in (60.0, 100.0, 180.0, 320.0):
                        sc = f32(f32(pct) / 100.0)
                        kart["event_scale_target"] = (sc, sc, sc)
                        kart["event_scale_anchor_ms"] = 0.0
                        kart["event_scale_mode"] = 1
                if int(desc["has_gravity"]) != 0:
                    div = float(desc["gravity_divisor"])
                    if div in (1.0, 1.5, 2.0, 3.0, 3.2, 5.0, 9.0):
                        kart["vel"] = (
                            f32(f32(float(kart["vel"][0])) / 4.0),
                            f32(f32(float(kart["vel"][1])) / 4.0),
                            f32(f32(float(kart["vel"][2])) / 4.0),
                        )
                        kart["ang_vel"] = (
                            f32(f32(float(kart["ang_vel"][0])) / 5.0),
                            f32(f32(float(kart["ang_vel"][1])) / 5.0),
                            f32(f32(float(kart["ang_vel"][2])) / 5.0),
                        )
                        kart["gravity_divisor"] = f32(div)
        return fired


__all__ = [
    "ABI_HEADER_PATH",
    "CUH_HEADER_PATH",
    "ABI_STRUCT_DTYPES",
    "KART_OBSTACLES_ABI_VERSION",
    "KART_MAX_PAIRED_OBSTACLES",
    "KART_START_OBSTACLE_PHASE_MS",
    "KART_OBSTACLE_THROTTLE_MS",
    "KART_TRIGGER_REARM_MS",
    "PRS_CHANNEL_DTYPE",
    "PRS_SCALAR_AXIS_DTYPE",
    "PRS_TRACK_DTYPE",
    "OBSTACLE_NODE_DTYPE",
    "OBSTACLE_BINDING_DTYPE",
    "OBSTACLE_MODEL_DTYPE",
    "PAD_CONSUMER_DTYPE",
    "RAIL_CONFIG_DTYPE",
    "RAIL_FRAME_DTYPE",
    "RAIL_EDGE_DTYPE",
    "RAIL_SECTION_DTYPE",
    "TRIGGER_POINT_DTYPE",
    "DYNAMIC_TRIGGER_DTYPE",
    "PRS_RUNTIME_DTYPE",
    "OBSTACLE_ANIM_STATE_DTYPE",
    "OBSTACLE_BIND_STATE_DTYPE",
    "OBSTACLE_TRIANGLE_DTYPE",
    "RAIL_ENV_STATE_DTYPE",
    "TRIGGER_ENV_STATE_DTYPE",
    "OBSTACLE_KART_STATE_DTYPE",
    "TrackObstacleReport",
    "BatchedObstaclesEnvState",
    "PackedObstaclesBundle",
    "CpuObstacleSimulator",
    "ParityDigest",
    "f32",
    "f64_bits",
    "f64_from_bits",
    "f64_hex",
    "js_sin",
    "js_cos",
    "js_to_uint32",
    "js_to_int32",
    "decode_road_pad_tag",
    "normalize_track_id",
    "verify_abi_header_alignment",
    "parse_kns_scene_dict",
    "pack_raw_scene_dict",
    "pack_track_obstacles",
    "pack_tracks_batch",
    "audit_track_catalog",
    "make_default_kart_state",
    "ray_triangle_fraction_0ulp",
    "triangle_intersects_obb_0ulp",
]
