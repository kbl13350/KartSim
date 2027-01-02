"""Map-agnostic & kart-agnostic track, vehicle, garage-build, and obstacle-pack resolver.

Supports all 299 repository tracks (from ``rl/maps.json``), virtual-wall variants (``<track>-vw-<slug>``),
optional dynamic obstacle/rail tensor packs from ``bench.gpu.cuda_native.obstacles_pack`` when available,
and any kart item ID / system key / garage build code — with zero hardcoded track or kart constants and
fail-closed STRICT Scheme-A purity validation.
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import torch

# Both the package import from kart-train and the CLI from webclone are supported.
if __package__ == "webclone.gpu_engine":
    from ..rl.fingering import physics_version as read_physics_version
else:
    from rl.fingering import physics_version as read_physics_version

_THIS_FILE = Path(__file__).resolve()
GPU_ENGINE_DIR = _THIS_FILE.parent
WEBCLONE_DIR = GPU_ENGINE_DIR.parent
KART_TRAIN_DIR = WEBCLONE_DIR.parent
RL_DIR = WEBCLONE_DIR / "rl"
BENCH_DIR = WEBCLONE_DIR / "bench"
GPU_DIR = BENCH_DIR / "gpu"
M4_DIR = GPU_DIR / "m4"
CUDA_NATIVE_DIR = GPU_DIR / "cuda_native"
CLIENT_DIR = KART_TRAIN_DIR.parent / "client"
SITE_DIR = WEBCLONE_DIR / "site"
DEFAULT_CACHE_ROOT = KART_TRAIN_DIR / ".cache" / "gpu-assets"

_VW_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]*)-vw-([A-Za-z0-9_-]{1,32})$", re.IGNORECASE)

# STRICT Scheme-A forbidden external competitor / reference tokens (fail-closed).
_FORBIDDEN_SCHEME_A_RE = re.compile(
    r"(?:"
    r"omystico"
    r"|_top6_dataset"
    r"|top6_ref"
    r"|ksv[\-_]ref"
    r"|样本"
    r"|competitor[_\-]?intel"
    r"|v18_exp_shards"
    r"|pure[\-_]cpp20"
    r"|wr_tube|wr_ref|reftube|ref_tube|leaderboard_wr|teacher_wr|pro_ghost"
    r"|(?:^|[\\/_\-=])id[=_\-]?(?:385|389|390)(?:$|[\\/_\-.])"
    r")",
    re.IGNORECASE,
)


def ensure_webclone_sys_path(webclone: str | Path | None = None) -> Path:
    """Ensure ``webclone``, ``rl``, and ``bench/gpu/m*`` directories are importable."""
    root = (Path(webclone) if webclone is not None else WEBCLONE_DIR).resolve()
    gpu_dir = root / "bench" / "gpu"
    for p in (
        root,
        root / "rl",
        gpu_dir / "m4",
        gpu_dir / "m3",
        gpu_dir / "m2",
        gpu_dir,
    ):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    return root


def is_scheme_a_clean(*items: Any) -> bool:
    """Return True iff every provided path or string is STRICT Scheme-A clean."""
    for item in items:
        if item is None:
            continue
        text = str(item).strip()
        if not text:
            continue
        norm = text.replace("\\", "/")
        if _FORBIDDEN_SCHEME_A_RE.search(norm):
            return False
    return True


def assert_scheme_a_clean(*items: Any) -> None:
    """Fail-closed STRICT Scheme-A purity guard blocking any external competitor reference."""
    for item in items:
        if item is None:
            continue
        text = str(item).strip()
        if not text:
            continue
        norm = text.replace("\\", "/")
        m = _FORBIDDEN_SCHEME_A_RE.search(norm)
        if m is not None:
            raise ValueError(
                f"STRICT Scheme-A violation: forbidden external reference token {m.group(0)!r} in {text!r}"
            )


def assert_scheme_a_json_doc(doc: Mapping[str, Any], *, source_path: str | Path | None = None) -> None:
    """Verify both ``source_path`` and embedded trajectory JSON metadata satisfy STRICT Scheme A."""
    if source_path is not None:
        assert_scheme_a_clean(source_path)
    read_physics_version(doc)
    race = doc.get("race") if isinstance(doc.get("race"), Mapping) else {}
    model = doc.get("model") if isinstance(doc.get("model"), Mapping) else {}
    notes = race.get("notes") if isinstance(race.get("notes"), Sequence) and not isinstance(race.get("notes"), str) else ()
    assert_scheme_a_clean(
        doc.get("source"),
        doc.get("origin"),
        doc.get("seed_source"),
        race.get("trackName"),
        model.get("job"),
        model.get("checkpoint"),
        " ".join(str(x) for x in notes),
    )


def strip_track_id(track: str | Path) -> str:
    """Normalize a track ID or ``*-track.1s`` path into its canonical stem."""
    raw = str(track or "").strip()
    if not raw:
        raise ValueError("Track identifier cannot be empty.")
    name = re.split(r"[\\/]", raw)[-1]
    return re.sub(r"-track\.1s$", "", name, flags=re.IGNORECASE)


def split_virtual_wall_track(track: str | Path) -> tuple[str, str]:
    """Return ``(base_track_id, virtual_wall_slug)`` (``slug == ''`` when no ``-vw-`` suffix)."""
    stripped = strip_track_id(track)
    m = _VW_RE.fullmatch(stripped)
    if m is not None:
        return m.group(1), m.group(2)
    return stripped, ""


@dataclass(frozen=True)
class TrackSpec:
    """Generic metadata & capability descriptor for any KartSim track."""

    track_id: str
    base_track_id: str
    virtual_wall_slug: str = ""
    virtual_walls_path: str = ""
    display_name: str = ""
    game_type: str = "speed"
    default_laps: int = 2
    laps: int = 2
    sections: int = 0
    difficulty: int = 0
    trainable: bool = True
    blockers: tuple[str, ...] = ()
    relaxed_blockers: tuple[str, ...] = ()
    rail_triangles: int = 0
    surface_kinds: dict[str, int] = field(default_factory=dict)
    in_static_blocklist: bool = False
    has_dynamic_obstacles: bool = False
    has_rails: bool = False
    in_catalog: bool = False


@dataclass(frozen=True)
class KartSpec:
    """Generic vehicle profile & garage-build descriptor for any KartSim kart."""

    kart_id: int
    internal_id: str = ""
    system_key: str = ""
    engine_grade: int | None = None
    kart_build: str = ""
    kart_build_label: str = ""
    body: dict[str, Any] = field(default_factory=dict)
    visual: dict[str, Any] = field(default_factory=dict)
    box: dict[str, Any] = field(default_factory=dict)
    clip_ms: dict[str, int] = field(default_factory=dict)
    has_profile: bool = False


@dataclass(frozen=True)
class ObstaclePackBundle:
    """Packed dynamic-obstacle & rail arrays when ``obstacles_pack.py`` is available."""

    track_id: str
    available: bool
    supported: bool
    has_obstacles: bool
    has_rails: bool
    has_hazards: bool = False
    arrays: dict[str, np.ndarray] = field(default_factory=dict)
    unsupported_types: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)
    native_bundle: Any = None

    @property
    def is_empty(self) -> bool:
        """Keep static maps on the legacy no-pack path even if empty ABI arrays exist."""
        if self.native_bundle is not None:
            return bool(getattr(self.native_bundle, "is_empty", False))
        return not (
            self.has_obstacles
            or self.has_rails
            or self.has_hazards
            or any(np.asarray(array).size > 0 for array in self.arrays.values())
        )

    def to_torch(self, device: str | torch.device = "cpu") -> dict[str, torch.Tensor]:
        """Materialize contiguous PyTorch tensors on ``device`` preserving exact dtype."""
        dev = torch.device(device)
        out: dict[str, torch.Tensor] = {}
        for k, arr in self.arrays.items():
            np_arr = np.ascontiguousarray(arr)
            out[k] = torch.as_tensor(np_arr, device=dev).contiguous()
        return out


@dataclass(frozen=True)
class ResolvedTrackKart:
    """Combined resolved track, kart, race rules, and optional packed obstacle bundle."""

    track: TrackSpec
    kart: KartSpec
    tick_ms: int = 8
    race_speed: int = 7
    race_version: str = "国服"
    race_booster: bool = False
    param: str = "practiceV1-param.xml"
    dual_boost_auto: bool = False
    equal_branches: bool = False
    shortcut_walls: bool = False
    allow_route_surfaces: tuple[str, ...] = ()
    obstacles: ObstaclePackBundle | None = None
    assets: Any = None
    track_meta: Any = None
    physics_version: int = 2


def _coerce_obstacle_bundle(track_spec: TrackSpec, raw: Any) -> ObstaclePackBundle:
    """Normalize output from ``bench.gpu.cuda_native.obstacles_pack`` into ``ObstaclePackBundle``."""
    arrays: dict[str, np.ndarray] = {}
    summary: dict[str, Any] = {}
    unsupported: list[str] = []
    supported = True

    if isinstance(raw, Mapping):
        src_dict = dict(raw)
    elif hasattr(raw, "__dict__") or dataclasses_is_instance(raw):
        src_dict = {
            k: getattr(raw, k)
            for k in dir(raw)
            if not k.startswith("_") and not callable(getattr(raw, k))
        }
    else:
        src_dict = {"result": raw}

    for k, v in src_dict.items():
        if isinstance(v, np.ndarray):
            arrays[k] = np.ascontiguousarray(v)
        elif isinstance(v, torch.Tensor):
            arrays[k] = np.ascontiguousarray(v.detach().cpu().numpy())
        elif k in ("tensors", "arrays", "buffers", "packed") and isinstance(v, Mapping):
            for sk, sv in v.items():
                if isinstance(sv, np.ndarray):
                    arrays[str(sk)] = np.ascontiguousarray(sv)
                elif isinstance(sv, torch.Tensor):
                    arrays[str(sk)] = np.ascontiguousarray(sv.detach().cpu().numpy())
        elif k in ("unsupported", "unsupported_types", "unsupported_kinds") and isinstance(v, Sequence) and not isinstance(v, str):
            unsupported.extend(str(x) for x in v)
        elif k in ("supported", "is_supported", "all_supported") and isinstance(v, bool):
            supported = bool(v)
        elif isinstance(v, (int, float, str, bool, list, dict)) or v is None:
            summary[k] = v

    if unsupported:
        supported = False  # explicit unsupported types mark the pack unsupported

    raw_has_obstacles = getattr(raw, "has_moving_obstacles", None)
    raw_has_rails = getattr(raw, "has_rails", None)
    raw_hazards = int(getattr(raw, "num_hazards", 0) or 0) > 0
    has_obs_data = bool(
        summary.get("num_obstacles", 0)
        or summary.get("n_obstacles", 0)
        or any(arr.size > 0 and "obs" in key.lower() for key, arr in arrays.items())
    )
    has_rail_data = bool(
        summary.get("num_rails", 0)
        or summary.get("n_rails", 0)
        or any(arr.size > 0 and "rail" in key.lower() for key, arr in arrays.items())
    )
    has_obs = bool(raw_has_obstacles) if isinstance(raw_has_obstacles, (bool, np.bool_)) else has_obs_data
    has_rails = bool(raw_has_rails) if isinstance(raw_has_rails, (bool, np.bool_)) else has_rail_data
    return ObstaclePackBundle(
        track_id=track_spec.track_id,
        available=True,
        supported=bool(supported and len(unsupported) == 0),
        has_obstacles=has_obs,
        has_rails=has_rails,
        has_hazards=raw_hazards or int(summary.get("num_hazards", 0) or 0) > 0,
        arrays=arrays,
        unsupported_types=tuple(unsupported),
        summary=summary,
        native_bundle=raw if (callable(getattr(raw, "to_cuda_native_dict", None))
                              and callable(getattr(raw, "allocate_env_state", None))) else None,
    )


def dataclasses_is_instance(obj: Any) -> bool:
    return hasattr(obj, "__dataclass_fields__")


def pack_track_obstacles(
    track_spec: TrackSpec,
    *,
    webclone: Path | None = None,
    assets: Any = None,
) -> ObstaclePackBundle:
    """Pack dynamic obstacles & rails via ``bench.gpu.cuda_native.obstacles_pack`` when available."""
    root = ensure_webclone_sys_path(webclone)
    mod = None
    for mod_name in ("bench.gpu.cuda_native.obstacles_pack", "obstacles_pack"):
        try:
            mod = importlib.import_module(mod_name)
            break
        except ImportError:
            continue

    if mod is None:
        return ObstaclePackBundle(
            track_id=track_spec.track_id,
            available=False,
            supported=not track_spec.in_static_blocklist,
            has_obstacles=track_spec.has_dynamic_obstacles,
            has_rails=track_spec.has_rails,
            arrays={},
            unsupported_types=("dynamic_obstacles_unloaded",) if track_spec.in_static_blocklist else (),
            has_hazards=False,
            summary={"reason": "obstacles_pack_not_installed"},
        )

    fn_candidates = (
        "pack_track_obstacles",
        "pack_obstacles_for_track",
        "pack_obstacles",
        "load_track_obstacles",
        "pack_track",
    )
    target_fn = None
    for fn_name in fn_candidates:
        cand = getattr(mod, fn_name, None)
        if callable(cand):
            target_fn = cand
            break

    if target_fn is None:
        packer_cls = getattr(mod, "ObstaclePacker", None)
        if packer_cls is not None:
            packer = packer_cls(webclone=root) if "webclone" in inspect.signature(packer_cls).parameters else packer_cls()
            for m_name in ("pack_track", "pack"):
                if hasattr(packer, m_name):
                    target_fn = getattr(packer, m_name)
                    break

    if target_fn is None:
        return ObstaclePackBundle(
            track_id=track_spec.track_id,
            available=True,
            supported=not track_spec.in_static_blocklist,
            has_obstacles=track_spec.has_dynamic_obstacles,
            has_rails=track_spec.has_rails,
            has_hazards=False,
            arrays={},
            summary={"reason": "no_pack_entrypoint_found"},
        )

    sig = inspect.signature(target_fn)
    kwargs: dict[str, Any] = {}
    params = sig.parameters
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    optional_map: dict[str, Any] = {
        "webclone": root,
        "webclone_dir": root,
        "assets": assets,
        "tris_path": getattr(assets, "tris", None) if assets is not None else None,
        "meta_path": getattr(assets, "meta", None) if assets is not None else None,
        "init_path": getattr(assets, "init", None) if assets is not None else None,
    }
    for k, v in optional_map.items():
        if v is not None and (k in params or accepts_var_kw):
            if k in params:
                kwargs[k] = v

    try:
        raw = target_fn(track_spec.base_track_id, **kwargs)
        return _coerce_obstacle_bundle(track_spec, raw)
    except Exception as exc:  # noqa: BLE001
        return ObstaclePackBundle(
            track_id=track_spec.track_id,
            available=True,
            supported=False,
            has_obstacles=track_spec.has_dynamic_obstacles,
            has_rails=track_spec.has_rails,
            arrays={},
            unsupported_types=(type(exc).__name__,),
            summary={"error": str(exc)},
        )


def _obstacle_pack_supports_track(track_spec: TrackSpec, bundle: ObstaclePackBundle) -> bool:
    """Confirm this track has an executable, feature-complete CUDA-native pack."""
    native = getattr(bundle, "native_bundle", None)
    summary = getattr(bundle, "summary", {})
    summary = summary if isinstance(summary, Mapping) else {}
    supported_types = set(getattr(bundle, "supported_types", ()) or ())
    supported_types.update(summary.get("supported_types", ()) or ())
    pad_consumers = max(
        int(summary.get("num_pad_consumers", 0) or 0),
        int(getattr(native, "num_pad_consumers", 0) or 0),
    )
    has_supported_payload = bool(supported_types) or pad_consumers > 0
    return bool(
        bundle.available
        and bundle.supported
        and not tuple(getattr(bundle, "unsupported_types", ()) or ())
        and native is not None
        and callable(getattr(native, "to_cuda_native_dict", None))
        and callable(getattr(native, "allocate_env_state", None))
        and (not track_spec.has_dynamic_obstacles or bundle.has_obstacles or bundle.has_rails
             or bool(getattr(bundle, "has_hazards", False))
             or has_supported_payload
             or bool(getattr(native, "has_triggers", False))
             or int(getattr(native, "num_hazards", 0) or 0) > 0
             or bool(getattr(native, "has_moving_roads", False))
             or bool(getattr(native, "has_warpnext", False)))
        and (not track_spec.has_rails or bundle.has_rails)
        and ("moving-road" not in track_spec.blockers
             or bool(getattr(native, "has_moving_roads", False)))
        and ("road-descriptor" not in track_spec.blockers
             or bool(getattr(native, "has_moving_roads", False)))
    )


class TrackKartCatalog:
    """Repository-wide generic resolver for all 299 tracks and all karts."""

    def __init__(self, webclone: str | Path | None = None) -> None:
        self.webclone = ensure_webclone_sys_path(Path(webclone) if webclone is not None else None)
        self.rl_dir = self.webclone / "rl"
        self.bench_dir = self.webclone / "bench"
        self.upstream_client_dir = self.webclone / "KartSim-src" / "client"
        self.repo_client_dir = self.webclone.parent.parent / "client"
        self.client_dir = (
            self.upstream_client_dir
            if (self.upstream_client_dir / "kart-profiles.json").is_file()
            or (self.upstream_client_dir / "package.json").is_file()
            else self.repo_client_dir
        )
        self._maps_by_lower: dict[str, dict[str, Any]] | None = None
        self._blocklist_by_lower: dict[str, dict[str, Any]] | None = None
        self._kart_profiles: dict[str, dict[str, Any]] | None = None

    def _load_maps_table(self) -> dict[str, dict[str, Any]]:
        if self._maps_by_lower is not None:
            return self._maps_by_lower
        maps_path = self.rl_dir / "maps.json"
        table: dict[str, dict[str, Any]] = {}
        if maps_path.is_file():
            rows = json.loads(maps_path.read_text(encoding="utf-8"))
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("track"):
                        tid = str(row["track"]).strip()
                        table[tid.lower()] = row
        self._maps_by_lower = table
        return table

    def _load_blocklist_table(self) -> dict[str, dict[str, Any]]:
        if self._blocklist_by_lower is not None:
            return self._blocklist_by_lower
        bl_path = self.rl_dir / "gpu-live-blocklist.json"
        table: dict[str, dict[str, Any]] = {}
        if bl_path.is_file():
            doc = json.loads(bl_path.read_text(encoding="utf-8"))
            tracks = doc.get("tracks") if isinstance(doc, dict) else None
            if isinstance(tracks, list):
                for entry in tracks:
                    if isinstance(entry, dict) and entry.get("track"):
                        table[str(entry["track"]).strip().lower()] = entry
                    elif isinstance(entry, str) and entry.strip():
                        table[entry.strip().lower()] = {"track": entry.strip()}
        self._blocklist_by_lower = table
        return table

    def _load_kart_profiles(self) -> dict[str, dict[str, Any]]:
        if self._kart_profiles is not None:
            return self._kart_profiles
        candidates = (
            self.upstream_client_dir / "kart-profiles.json",
            self.repo_client_dir / "kart-profiles.json",
            self.bench_dir / "kart-profiles.json",
            self.webclone.parent / ".cache" / "gpu-assets" / "_bin" / "kart-profiles.json",
        )
        profiles: dict[str, dict[str, Any]] = {}
        for cand in candidates:
            if cand.is_file():
                try:
                    doc = json.loads(cand.read_text(encoding="utf-8"))
                    raw_p = doc.get("profiles") if isinstance(doc, dict) else None
                    if isinstance(raw_p, dict):
                        profiles = {str(k): dict(v) for k, v in raw_p.items() if isinstance(v, dict)}
                        break
                except (OSError, ValueError):
                    continue
        self._kart_profiles = profiles
        return profiles

    def _resolve_virtual_walls_path(self, raw_track: str, virtual_walls: str = "") -> str:
        if virtual_walls:
            assert_scheme_a_clean(virtual_walls)
            p = Path(virtual_walls)
            if p.is_file():
                return str(p.resolve())
            for base in (self.client_dir, self.rl_dir, self.rl_dir / "virtual-walls"):
                alt = base / virtual_walls
                if alt.is_file():
                    return str(alt.resolve())
            raise FileNotFoundError(f"Virtual walls file not found: {virtual_walls}")
        stripped = strip_track_id(raw_track)
        if _VW_RE.fullmatch(stripped):
            for cand in (
                self.rl_dir / "virtual-walls" / f"{stripped}.json",
                self.rl_dir / f"{stripped}.json",
            ):
                if cand.is_file():
                    return str(cand.resolve())
            raise FileNotFoundError(f"Virtual walls file not found for track variant {stripped!r}")
        return ""

    def list_tracks(
        self,
        *,
        trainable_only: bool = False,
        game_type: str | None = None,
        include_obstacle_tracks: bool = True,
    ) -> list[TrackSpec]:
        """List all repository tracks (up to all 299 entries in ``maps.json``)."""
        maps_tbl = self._load_maps_table()
        specs: list[TrackSpec] = []
        want_gt = str(game_type).strip().lower() if game_type else ""
        for key in sorted(maps_tbl.keys()):
            row = maps_tbl[key]
            spec = self.resolve_track(str(row["track"]), strict_blocklist=False)
            if trainable_only and not spec.trainable:
                continue
            if want_gt and spec.game_type.lower() != want_gt:
                continue
            if (not include_obstacle_tracks) and spec.in_static_blocklist:
                continue
            specs.append(spec)
        return specs

    def resolve_track(
        self,
        track: str | Path,
        *,
        laps: int | None = None,
        virtual_walls: str = "",
        strict_blocklist: bool = True,
    ) -> TrackSpec:
        """Resolve any track ID, virtual-wall slug, or ``.1s`` path into a ``TrackSpec``."""
        assert_scheme_a_clean(track)
        raw_str = str(track or "").strip()
        base_raw, vw_slug = split_virtual_wall_track(raw_str)
        maps_tbl = self._load_maps_table()
        bl_tbl = self._load_blocklist_table()

        row = maps_tbl.get(base_raw.lower())
        canonical_base = str(row["track"]) if row is not None else base_raw
        canonical_id = f"{canonical_base}-vw-{vw_slug}" if vw_slug else canonical_base
        vw_path = self._resolve_virtual_walls_path(canonical_id, virtual_walls)

        bl_entry = bl_tbl.get(canonical_base.lower())
        in_bl = bl_entry is not None

        if row is not None:
            raw_laps = int(row.get("laps") or 0)
            def_laps = raw_laps if raw_laps > 0 else 2
            eff_laps = int(laps) if (laps is not None and int(laps) > 0) else def_laps
            blockers = tuple(str(x) for x in (row.get("blockers") or ()))
            relaxed = tuple(str(x) for x in (row.get("relaxedBlockers") or ()))
            rail_tris = int(row.get("railTriangles") or 0)
            surf = {str(k): int(v) for k, v in (row.get("surfaceKinds") or {}).items()}
            has_mov = bool(
                (bl_entry and bl_entry.get("movingObstacleOnly"))
                or any("moving" in b.lower() or "movable" in b.lower() for b in (*blockers, *relaxed))
            )
            has_rails = bool(
                rail_tris > 0
                or "rail" in surf
                or (bl_entry and bl_entry.get("railTriangles"))
            )
            spec = TrackSpec(
                track_id=canonical_id,
                base_track_id=canonical_base,
                virtual_wall_slug=vw_slug,
                virtual_walls_path=vw_path,
                display_name=str(row.get("name") or ""),
                game_type=str(row.get("gameType") or "speed"),
                default_laps=def_laps,
                laps=eff_laps,
                sections=int(row.get("sections") or 0),
                difficulty=int(row.get("difficulty") or 0),
                trainable=bool(row.get("trainable", False)),
                blockers=blockers,
                relaxed_blockers=relaxed,
                rail_triangles=rail_tris,
                surface_kinds=surf,
                in_static_blocklist=in_bl,
                has_dynamic_obstacles=has_mov,
                has_rails=has_rails,
                in_catalog=True,
            )
        else:
            eff_laps = int(laps) if (laps is not None and int(laps) > 0) else 2
            spec = TrackSpec(
                track_id=canonical_id,
                base_track_id=canonical_base,
                virtual_wall_slug=vw_slug,
                virtual_walls_path=vw_path,
                default_laps=eff_laps,
                laps=eff_laps,
                in_static_blocklist=in_bl,
                has_dynamic_obstacles=bool(bl_entry and bl_entry.get("movingObstacleOnly")),
                has_rails=bool(bl_entry and bl_entry.get("railTriangles")),
                in_catalog=False,
            )

        if strict_blocklist:
            needs_support = (spec.in_static_blocklist or spec.has_dynamic_obstacles or spec.has_rails
                             or bool(spec.blockers) or bool(spec.relaxed_blockers))
            if needs_support:
                obs_bundle = pack_track_obstacles(spec, webclone=self.webclone)
                if not _obstacle_pack_supports_track(spec, obs_bundle):
                    raise ValueError(
                        f"Track {spec.track_id!r} requires supported dynamic obstacle/rail assets; "
                        f"support={obs_bundle.supported}, unsupported={obs_bundle.unsupported_types}, "
                        f"summary={obs_bundle.summary}"
                    )
        return spec

    def list_karts(self) -> list[int]:
        """Return sorted list of all kart item IDs discovered in ``kart-profiles.json``."""
        profiles = self._load_kart_profiles()
        ids: list[int] = []
        for k, row in profiles.items():
            try:
                ids.append(int(row.get("itemId", k)))
            except (TypeError, ValueError):
                continue
        return sorted(set(ids))

    def resolve_kart(
        self,
        kart: int | str,
        *,
        kart_build: str = "",
        validate_capability: bool = True,
        allow_unknown_kart: bool = False,
    ) -> KartSpec:
        """Resolve any kart ``itemId``, ``internalId``, or ``systemKey`` + garage build code."""
        assert_scheme_a_clean(kart, kart_build)
        profiles = self._load_kart_profiles()
        kart_id: int | None = None
        profile_row: dict[str, Any] | None = None

        if isinstance(kart, (int, np.integer)) and not isinstance(kart, bool):
            kart_id = int(kart)
            profile_row = profiles.get(str(kart_id))
        else:
            raw_s = str(kart or "").strip()
            if not raw_s:
                raise ValueError("Kart identifier cannot be empty.")
            if re.fullmatch(r"\d+", raw_s):
                kart_id = int(raw_s)
                profile_row = profiles.get(str(kart_id))
            else:
                low = raw_s.lower()
                for row in profiles.values():
                    if (
                        str(row.get("systemKey") or "").lower() == low
                        or str(row.get("internalId") or "").lower() == low
                    ):
                        kart_id = int(row["itemId"])
                        profile_row = row
                        break
                if kart_id is None:
                    raise ValueError(f"Unknown kart identifier {raw_s!r} (not a numeric itemId or known profile key).")

        if kart_id < 0:
            raise ValueError(f"Kart itemId must be >= 0, got {kart_id}.")
        if profile_row is None and not allow_unknown_kart:
            raise ValueError(f"Unknown kart itemId {kart_id}; no kart profile is available.")

        import kart_build as kb_mod  # noqa: PLC0415

        norm_build = kb_mod.normalize(kart_build)
        if norm_build and validate_capability:
            grade = int(profile_row["engineGrade"]) if (profile_row and profile_row.get("engineGrade") is not None) else None
            name_hint = str(profile_row.get("systemKey") or "") if profile_row else ""
            able = kb_mod.kart_capability(self.client_dir, kart_id, grade=grade, name=name_hint)
            if able is not None or kart_id == 0:
                norm_build = kb_mod.check(norm_build, able, kart=kart_id)
        build_lbl = kb_mod.label(norm_build)

        if profile_row is not None:
            clip_ms = {str(k): int(v) for k, v in (profile_row.get("clipMs") or {}).items()}
            eg = profile_row.get("engineGrade")
            return KartSpec(
                kart_id=kart_id,
                internal_id=str(profile_row.get("internalId") or ""),
                system_key=str(profile_row.get("systemKey") or ""),
                engine_grade=int(eg) if isinstance(eg, int) and not isinstance(eg, bool) else None,
                kart_build=norm_build,
                kart_build_label=build_lbl,
                body=dict(profile_row.get("body") or {}),
                visual=dict(profile_row.get("visual") or {}),
                box=dict(profile_row.get("box") or {}),
                clip_ms=clip_ms,
                has_profile=True,
            )

        return KartSpec(
            kart_id=kart_id,
            kart_build=norm_build,
            kart_build_label=build_lbl,
            has_profile=False,
        )

    def infer_from_seed_json(self, seed_json: str | Path) -> dict[str, Any]:
        """Extract track, kart, build, laps, and timing metadata from a STRICT Scheme-A seed JSON."""
        p = Path(seed_json)
        assert_scheme_a_clean(p)
        if not p.is_file():
            raise FileNotFoundError(f"Seed JSON not found: {p}")
        doc = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(doc, Mapping):
            raise ValueError(f"Expected JSON object in {p}, got {type(doc).__name__}")
        assert_scheme_a_json_doc(doc, source_path=p)

        race = doc.get("race") if isinstance(doc.get("race"), Mapping) else {}
        timing = doc.get("timing") if isinstance(doc.get("timing"), Mapping) else {}
        kart_blk = race.get("kart") if isinstance(race.get("kart"), Mapping) else {}

        track_val = race.get("trackId") or race.get("track") or doc.get("trackId") or doc.get("track")
        kart_val = kart_blk.get("itemId")
        if kart_val is None:
            kart_val = race.get("kartItemId", doc.get("kart"))
        build_val = str(kart_blk.get("build") or race.get("kartBuild") or doc.get("kartBuild") or "")
        laps_val = race.get("laps", doc.get("laps"))
        tick_ms_val = timing.get("tickMs", doc.get("tickMs", 8))
        speed_val = race.get("speedGrade", doc.get("raceSpeed", 7))
        ver_val = str(race.get("version") or doc.get("raceVersion") or "国服")
        booster_val = bool(race.get("booster", doc.get("raceBooster", False)))
        dual_auto = bool(race.get("dualBoostAuto", doc.get("dualBoostAuto", False)))

        return {
            "track": str(track_val).strip() if track_val else None,
            "kart": int(kart_val) if kart_val is not None else None,
            "kart_build": build_val,
            "laps": int(laps_val) if (laps_val is not None and int(laps_val) > 0) else None,
            "tick_ms": int(tick_ms_val) if tick_ms_val is not None else 8,
            "race_speed": int(speed_val) if speed_val is not None else 7,
            "race_version": ver_val,
            "physics_version": read_physics_version(doc),
            "race_booster": booster_val,
            "dual_boost_auto": dual_auto,
        }

    def resolve(
        self,
        *,
        track: str | Path | None = None,
        kart: int | str | None = None,
        seed_json: str | Path | None = None,
        laps: int | None = None,
        tick_ms: int | None = None,
        kart_build: str = "",
        race_speed: int | None = None,
        race_version: str = "",
        race_booster: bool | None = None,
        param: str = "practiceV1-param.xml",
        dual_boost_auto: bool = False,
        virtual_walls: str = "",
        equal_branches: bool = False,
        shortcut_walls: bool = False,
        allow_route_surfaces: Sequence[str] = (),
        strict_blocklist: bool = True,
        load_assets: bool = False,
        cache_root: str | Path | None = None,
        physics_version: int | None = None,
    ) -> ResolvedTrackKart:
        """Resolve a complete ``ResolvedTrackKart`` from explicit args and/or a Scheme-A seed JSON."""
        inferred: dict[str, Any] = {}
        if seed_json is not None and str(seed_json).strip():
            inferred = self.infer_from_seed_json(seed_json)

        eff_track = track if (track is not None and str(track).strip()) else inferred.get("track")
        eff_kart = kart if (kart is not None and str(kart).strip() != "") else inferred.get("kart")
        if eff_track is None:
            raise ValueError("Track must be specified explicitly via track= or inferred from seed_json=.")
        if eff_kart is None:
            raise ValueError("Kart must be specified explicitly via kart= or inferred from seed_json=.")

        seed_version = inferred.get("physics_version")
        version = seed_version or 2
        if physics_version is not None:
            version = read_physics_version({"physicsVersion": physics_version})
        if seed_version is not None and version != seed_version:
            raise ValueError(f"Requested physicsVersion {version} differs from the seed version {seed_version}")
        eff_build = kart_build if kart_build else str(inferred.get("kart_build") or "")
        eff_laps = laps if (laps is not None and int(laps) > 0) else inferred.get("laps")
        eff_tick_ms = int(tick_ms if tick_ms is not None else (inferred.get("tick_ms") or 8))
        eff_speed = int(race_speed if race_speed is not None else (inferred.get("race_speed") or 7))
        eff_ver = str(race_version if race_version else (inferred.get("race_version") or "国服"))
        eff_booster = bool(race_booster if race_booster is not None else inferred.get("race_booster", False))
        eff_dual_auto = bool(dual_boost_auto or inferred.get("dual_boost_auto", False))

        track_spec = self.resolve_track(
            eff_track,
            laps=eff_laps,
            virtual_walls=virtual_walls,
            # Validate after optional assets are loaded so obstacle/rail packers
            # can consume their geometry paths instead of silently downgrading.
            strict_blocklist=False,
        )
        kart_spec = self.resolve_kart(eff_kart, kart_build=eff_build)

        obs_bundle = pack_track_obstacles(track_spec, webclone=self.webclone)
        needs_dynamic_support = bool(
            track_spec.in_static_blocklist or track_spec.has_dynamic_obstacles or track_spec.has_rails
            or bool(track_spec.blockers) or bool(track_spec.relaxed_blockers)
            or bool(getattr(obs_bundle, "has_hazards", False))
            or bool(getattr(obs_bundle, "has_warpnext", False))
        )
        pack_supported = _obstacle_pack_supports_track(track_spec, obs_bundle)
        if strict_blocklist and needs_dynamic_support and not pack_supported:
            raise ValueError(
                f"Track {track_spec.track_id!r} requires supported dynamic obstacle/rail assets; "
                f"support={obs_bundle.supported}, unsupported={obs_bundle.unsupported_types}, "
                f"summary={obs_bundle.summary}"
            )

        assets_obj = None
        meta_obj = None
        if load_assets:
            from gpu_assets import ensure_gpu_assets  # noqa: PLC0415
            from track_meta import TrackMeta  # noqa: PLC0415

            assets_obj = ensure_gpu_assets(
                track_spec.track_id,
                param=param,
                tick_ms=eff_tick_ms,
                physics_version=version,
                kart=kart_spec.kart_id,
                kart_explicit=True,
                kart_build=kart_spec.kart_build,
                race_booster=eff_booster,
                race_speed=eff_speed,
                race_version=eff_ver,
                laps=track_spec.laps,
                equal_branches=equal_branches,
                shortcut_walls=shortcut_walls,
                virtual_walls=track_spec.virtual_walls_path,
                allow_route_surfaces=tuple(allow_route_surfaces),
                cache_root=cache_root,
                allow_dynamic_supported=pack_supported,
                dynamic_support=obs_bundle if pack_supported else None,
            )
            if Path(assets_obj.meta).is_file():
                meta_obj = TrackMeta(assets_obj.meta)

        return ResolvedTrackKart(
            track=track_spec,
            kart=kart_spec,
            tick_ms=eff_tick_ms,
            race_speed=eff_speed,
            race_version=eff_ver,
            race_booster=eff_booster,
            param=param,
            dual_boost_auto=eff_dual_auto,
            equal_branches=equal_branches,
            shortcut_walls=shortcut_walls,
            allow_route_surfaces=tuple(str(s) for s in allow_route_surfaces if s),
            obstacles=obs_bundle,
            assets=assets_obj,
            track_meta=meta_obj,
            physics_version=version,
        )


def resolve_track(
    track: str | Path,
    *,
    laps: int | None = None,
    virtual_walls: str = "",
    strict_blocklist: bool = True,
    webclone: str | Path | None = None,
) -> TrackSpec:
    """Convenience wrapper resolving a ``TrackSpec`` via ``TrackKartCatalog``."""
    return TrackKartCatalog(webclone).resolve_track(
        track,
        laps=laps,
        virtual_walls=virtual_walls,
        strict_blocklist=strict_blocklist,
    )


def resolve_kart(
    kart: int | str,
    *,
    kart_build: str = "",
    validate_capability: bool = True,
    allow_unknown_kart: bool = False,
    webclone: str | Path | None = None,
) -> KartSpec:
    """Convenience wrapper resolving a ``KartSpec`` via ``TrackKartCatalog``."""
    return TrackKartCatalog(webclone).resolve_kart(
        kart,
        kart_build=kart_build,
        validate_capability=validate_capability,
        allow_unknown_kart=allow_unknown_kart,
    )


def resolve_track_and_kart(
    track: str | Path | None = None,
    kart: int | str | None = None,
    **kwargs: Any,
) -> ResolvedTrackKart:
    """Convenience wrapper resolving a ``ResolvedTrackKart`` via ``TrackKartCatalog``."""
    webclone = kwargs.pop("webclone", None)
    return TrackKartCatalog(webclone).resolve(track=track, kart=kart, **kwargs)
