"""Automatic cached GPU scene, route metadata, and vehicle template exporter.

When ``KART_GPU_TRACE`` / ``KART_GPU_META`` / ``KART_GPU_TRIS`` / ``KART_GPU_CELLS``
are not set, this module bundles ``bench/gpu/dump_init.ts`` once via
``build-research.mjs`` against the installed source client and caches the
lightweight ``init.json`` (~15 KB), ``meta.json``, ``tris.json``, and
``cells.json`` under ``kart-train/.cache/gpu-assets/<cache_key>/`` under an
OS-level file lock so concurrent worker launches never race.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Sequence

try:
    from .blocklist import assert_supported, load_blocklist
except ImportError:  # direct script execution
    from blocklist import assert_supported, load_blocklist  # type: ignore


M4_DIR = Path(__file__).resolve().parent
GPU_DIR = M4_DIR.parent
BENCH_DIR = GPU_DIR.parent
WEBCLONE_DIR = BENCH_DIR.parent
KART_TRAIN_DIR = WEBCLONE_DIR.parent
RL_DIR = WEBCLONE_DIR / "rl"
SITE_DIR = WEBCLONE_DIR / "site"
DEFAULT_CACHE_ROOT = KART_TRAIN_DIR / ".cache" / "gpu-assets"


def worker_physics_version(argv: Sequence[str]) -> int:
    """Worker argv matches env-server.ts. Fresh runs omit the final slot."""
    version = argv[39] if len(argv) > 39 else "2"
    if version not in ("1", "2"):
        raise ValueError("physicsVersion must be 1 or 2")
    return int(version)


def _client_has_esbuild(client_dir: Path) -> bool:
    if not (client_dir / "package.json").is_file():
        return False
    return any(
        (node_modules / "esbuild" / "package.json").is_file()
        for node_modules in (client_dir / "node_modules", client_dir.parent / "node_modules",
                             client_dir.parent.parent / "node_modules")
    )


_CLIENT_CANDIDATES = (
    WEBCLONE_DIR / "KartSim-src" / "client",
    WEBCLONE_DIR / "client",
    KART_TRAIN_DIR.parent / "client",
)
CLIENT_DIR = next((path for path in _CLIENT_CANDIDATES if _client_has_esbuild(path)),
                  next((path for path in _CLIENT_CANDIDATES if (path / "package.json").is_file()),
                       _CLIENT_CANDIDATES[0]))

DUMP_INIT_TS = GPU_DIR / "dump_init.ts"
BUILD_RESEARCH_MJS = BENCH_DIR / "build-research.mjs"

_VW_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_-]*)-vw-([A-Za-z0-9_-]{1,32})$", re.IGNORECASE)
_CANONICAL_TRACKS: dict[str, str] | None = None


def _canonical_track_case(track_id: str) -> str:
    global _CANONICAL_TRACKS
    if _CANONICAL_TRACKS is None:
        maps_json = RL_DIR / "maps.json"
        if maps_json.is_file():
            try:
                rows = json.loads(maps_json.read_text("utf-8"))
                _CANONICAL_TRACKS = {str(r["track"]).lower(): str(r["track"]) for r in rows if "track" in r}
            except (OSError, ValueError, TypeError):
                _CANONICAL_TRACKS = {}
        else:
            _CANONICAL_TRACKS = {}
    return _CANONICAL_TRACKS.get(track_id.lower(), track_id)

_BENCH_DEPS = (
    DUMP_INIT_TS,
    BUILD_RESEARCH_MJS,
    BENCH_DIR / "kartenv.ts",
    CLIENT_DIR / "src/world/physics-version.ts",
    CLIENT_DIR / "src/world/obstacle-surface.ts",
    CLIENT_DIR / "src/world/collision-routing.ts",
    CLIENT_DIR / "src/world/static-track-surface.ts",
    CLIENT_DIR / "src/world/moving-track-surface.ts",
    BENCH_DIR / "kartrl.ts",
    BENCH_DIR / "kart-profile.ts",
    BENCH_DIR / "kart-build.ts",
    BENCH_DIR / "rail-config.ts",
    BENCH_DIR / "route-shortcuts.ts",
    BENCH_DIR / "finish-context.ts",
    BENCH_DIR / "virtual-walls.mjs",
)


@dataclass(frozen=True)
class GpuAssets:
    init: str
    meta: str
    tris: str
    cells: str
    cache_dir: str
    track_id: str

    @property
    def trace(self) -> str:
        return self.init

    def __getitem__(self, key: str) -> str:
        if key in ("init", "trace"):
            return self.init
        if key in ("meta", "tris", "cells", "cache_dir", "track_id"):
            return getattr(self, key)
        raise KeyError(key)

    def __contains__(self, key: object) -> bool:
        return key in ("init", "trace", "meta", "tris", "cells", "cache_dir", "track_id")

    def keys(self) -> tuple[str, ...]:
        return ("init", "trace", "meta", "tris", "cells", "cache_dir", "track_id")

    def as_dict(self) -> dict[str, str]:
        return {
            "init": self.init,
            "trace": self.init,
            "meta": self.meta,
            "tris": self.tris,
            "cells": self.cells,
            "cache_dir": self.cache_dir,
            "track_id": self.track_id,
        }


def strip_track_id(track: str) -> str:
    """Match env-server.ts: basename without ``-track.1s``."""
    name = re.split(r"[\\/]", str(track or "").strip())[-1]
    return re.sub(r"-track\.1s$", "", name, flags=re.IGNORECASE)


def base_track_id(track_id: str) -> str:
    """Strip ``-vw-<slug>`` virtual-wall suffix if present."""
    stripped = strip_track_id(track_id)
    match = _VW_RE.fullmatch(stripped)
    return match.group(1) if match else stripped


def check_track_supported(
    track: str,
    *,
    allow_dynamic_supported: bool = False,
    dynamic_support: object | None = None,
) -> str:
    """Validate against gpu-live-blocklist.json (case-insensitive) and return canonical base trackId."""
    base_id = base_track_id(track)
    assert_supported(
        track,
        allow_dynamic_supported=allow_dynamic_supported,
        dynamic_support=dynamic_support,
    )
    return _canonical_track_case(base_id)


@contextlib.contextmanager
def _file_lock(lock_path: Path, timeout_s: float = 300.0) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    deadline = time.monotonic() + timeout_s
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for GPU asset lock: {lock_path}")
                    time.sleep(0.05)
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for GPU asset lock: {lock_path}")
                    time.sleep(0.05)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _run_node(args: list[str], cwd: Path) -> str:
    env = {**os.environ, "KART_RESOURCE_ROOT": str(KART_TRAIN_DIR)}
    result = subprocess.run(
        ["node", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"GPU asset exporter failed ({' '.join(['node', *args])}):\n{detail}")
    return result.stdout


def _has_verified_native_moving_roads(track_id: str, support: object | None) -> bool:
    if support is None:
        return False
    native = getattr(support, "native_bundle", None) or support
    packed_track = getattr(support, "track_id", None) or getattr(native, "track_id", None)
    if not packed_track or str(packed_track).lower() != track_id.lower():
        return False
    if getattr(support, "available", True) is False or not bool(
        getattr(support, "supported", getattr(native, "supported", False))
    ):
        return False
    if getattr(support, "unsupported_types", ()) or getattr(native, "unsupported_types", ()):
        return False
    if not callable(getattr(native, "to_cuda_native_dict", None)) or not callable(
        getattr(native, "allocate_env_state", None)
    ):
        return False
    return bool(getattr(native, "has_moving_roads", False))


def _ensure_kart_profiles_in_client() -> Path:
    profiles_json = CLIENT_DIR / "kart-profiles.json"
    if profiles_json.is_file():
        return profiles_json
    # Fallback on a clean checkout where train.prepare() has never generated kart-profiles.json yet.
    sys.path.insert(0, str(RL_DIR))
    import train as _train  # type: ignore

    _train.ensure_kart_profiles()
    return profiles_json


def _source_digest() -> str:
    h = hashlib.sha256()
    for path in _BENCH_DEPS:
        if path.is_file():
            st = path.stat()
            h.update(f"{path.name}:{st.st_size}:{st.st_mtime_ns};".encode("utf-8"))
    stamp = CLIENT_DIR / "kart-profiles.sha256"
    if stamp.is_file():
        h.update(stamp.read_bytes())
    return h.hexdigest()[:16]


def _ensure_bundle(root: Path) -> Path:
    bin_dir = root / "_bin"
    bundle_mjs = bin_dir / "dump_init.mjs"
    stamp_file = bin_dir / "bundle.sha256"
    profiles_src = _ensure_kart_profiles_in_client()
    profiles_dst = bin_dir / "kart-profiles.json"
    wanted = _source_digest()

    if (
        bundle_mjs.is_file()
        and profiles_dst.is_file()
        and stamp_file.is_file()
        and stamp_file.read_text("utf-8").strip() == wanted
        and profiles_dst.stat().st_size == profiles_src.stat().st_size
    ):
        return bundle_mjs

    with _file_lock(bin_dir / ".bundle.lock"):
        if (
            bundle_mjs.is_file()
            and profiles_dst.is_file()
            and stamp_file.is_file()
            and stamp_file.read_text("utf-8").strip() == wanted
            and profiles_dst.stat().st_size == profiles_src.stat().st_size
        ):
            return bundle_mjs
        bin_dir.mkdir(parents=True, exist_ok=True)
        tmp_mjs = bin_dir / f"dump_init.{os.getpid()}.mjs"
        try:
            _run_node(
                [str(BUILD_RESEARCH_MJS), str(CLIENT_DIR), str(DUMP_INIT_TS), str(tmp_mjs)],
                cwd=BENCH_DIR,
            )
            tmp_mjs.replace(bundle_mjs)
        finally:
            tmp_mjs.unlink(missing_ok=True)
        if not profiles_dst.is_file() or profiles_dst.stat().st_size != profiles_src.stat().st_size:
            tmp_prof = bin_dir / f"kart-profiles.{os.getpid()}.json"
            shutil.copyfile(profiles_src, tmp_prof)
            tmp_prof.replace(profiles_dst)
        stamp_file.write_text(wanted, encoding="utf-8")
    return bundle_mjs


def _resolve_virtual_walls(raw_track: str, virtual_walls: str) -> str:
    if virtual_walls:
        cand = Path(virtual_walls)
        if cand.is_file():
            return str(cand.resolve())
        for base in (CLIENT_DIR, RL_DIR, RL_DIR / "virtual-walls"):
            alt = base / virtual_walls
            if alt.is_file():
                return str(alt.resolve())
        raise FileNotFoundError(f"Virtual walls file not found: {virtual_walls}")
    stripped = strip_track_id(raw_track)
    if _VW_RE.fullmatch(stripped):
        for cand in (RL_DIR / "virtual-walls" / f"{stripped}.json", RL_DIR / f"{stripped}.json"):
            if cand.is_file():
                return str(cand.resolve())
        raise FileNotFoundError(f"Virtual walls file not found for map {stripped}")
    return ""


def _resolve_track_file(track: str, base_id: str) -> Path:
    raw = Path(track)
    if raw.suffix.lower() == ".1s" and raw.is_file():
        return raw.resolve()
    in_client = CLIENT_DIR / (raw.name if raw.suffix.lower() == ".1s" else f"{base_id}-track.1s")
    return in_client


def _trace_matches_request(
    trace_path: str,
    *,
    track_id: str = "",
    laps: int | None = None,
    tick_ms: int = 16,
    physics_version: int = 2,
    kart: int,
    kart_explicit: bool,
    kart_build: str,
    race_booster: bool,
    race_speed: int,
    race_version: str,
) -> bool:
    try:
        with open(trace_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError:
        return False
    if isinstance(data.get("physicsVersion"), bool) or data.get("physicsVersion", 1) != physics_version:
        return False
    if int(data.get("tickMs", 16)) != int(tick_ms):
        return False
    if track_id and "trackId" in data and str(data["trackId"]).lower() != str(track_id).lower():
        return False
    if laps is not None and "laps" in data and int(data["laps"]) != int(laps):
        return False
    trace_kart = data.get("kartItemId")
    if trace_kart is None:
        trace_kart = (data.get("profile") or {}).get("itemId")
    if kart_explicit or kart != 0:
        if trace_kart is not None and int(trace_kart) != int(kart):
            return False
    if str(data.get("kartBuild", "")) != str(kart_build or ""):
        return False
    if "speedGrade" in data and int(data["speedGrade"]) != int(race_speed):
        return False
    elif race_speed != 7:
        return False
    if "speedVersion" in data and str(data["speedVersion"]) != str(race_version):
        return False
    elif race_version != "国服":
        return False
    if bool(data.get("teamBooster", False)) != bool(race_booster):
        return False
    return True


def ensure_gpu_assets(
    track: str,
    *,
    param: str = "practiceV1-param.xml",
    tick_ms: int = 16,
    physics_version: int = 2,
    kart: int = 0,
    kart_explicit: bool = False,
    kart_build: str = "",
    race_booster: bool = False,
    race_speed: int = 7,
    race_version: str = "国服",
    laps: int = 2,
    equal_branches: bool = False,
    shortcut_walls: bool = False,
    virtual_walls: str = "",
    allow_route_surfaces: Sequence[str] = (),
    cache_root: str | Path | None = None,
    allow_dynamic_supported: bool = False,
    dynamic_support: object | None = None,
) -> GpuAssets:
    """Return cached (or freshly exported) GPU track & vehicle template paths."""
    base_id = check_track_supported(
        track,
        allow_dynamic_supported=allow_dynamic_supported,
        dynamic_support=dynamic_support,
    )
    allow_native_moving_roads = bool(
        allow_dynamic_supported and _has_verified_native_moving_roads(base_id, dynamic_support)
    )
    if equal_branches and base_id.lower() != "village_i02":
        raise ValueError("Equal branch progress is currently enabled only for village_I02")

    vw_path = _resolve_virtual_walls(track, virtual_walls)
    vw_hash = hashlib.sha256(Path(vw_path).read_bytes()).hexdigest()[:12] if vw_path else ""
    surfaces = tuple(sorted(s for s in allow_route_surfaces if s))

    env_trace = os.environ.get("KART_GPU_TRACE", "").strip()
    env_meta = os.environ.get("KART_GPU_META", "").strip()
    env_tris = os.environ.get("KART_GPU_TRIS", "").strip()
    env_cells = os.environ.get("KART_GPU_CELLS", "").strip()

    use_env_trace = False
    if env_trace:
        if _trace_matches_request(
            env_trace,
            track_id=base_id,
            laps=int(laps),
            tick_ms=int(tick_ms),
            physics_version=physics_version,
            kart=int(kart),
            kart_explicit=kart_explicit,
            kart_build=kart_build,
            race_booster=bool(race_booster),
            race_speed=int(race_speed),
            race_version=race_version or "国服",
        ):
            use_env_trace = True
        else:
            print(
                f"WARNING: KART_GPU_TRACE ({env_trace}) does not match requested kart={kart} "
                f"build={kart_build!r} speed={race_speed} version={race_version!r} physicsVersion={physics_version} "
                f"booster={int(bool(race_booster))}; "
                "exporting matching vehicle init template.",
                file=sys.stderr,
                flush=True,
            )

    if use_env_trace and env_meta and env_tris and env_cells:
        return GpuAssets(
            init=env_trace,
            meta=env_meta,
            tris=env_tris,
            cells=env_cells,
            cache_dir="",
            track_id=base_id,
        )

    env_cache = os.environ.get("KART_GPU_CACHE_DIR", "").strip()
    root = Path(cache_root) if cache_root is not None else (Path(env_cache) if env_cache else DEFAULT_CACHE_ROOT)
    root.mkdir(parents=True, exist_ok=True)

    src_ver = _source_digest()
    key_payload = {
        "schema": "kart-gpu-assets-v2",
        "physicsVersion": physics_version,
        "src": src_ver,
        "track": base_id.lower(),
        "param": param,
        "kart": int(kart),
        "build": kart_build or "",
        "booster": bool(race_booster),
        "speed": int(race_speed),
        "version": race_version or "国服",
        "laps": int(laps),
        "equalBranches": bool(equal_branches),
        "shortcutWalls": bool(shortcut_walls),
        "virtualWalls": vw_hash,
        "surfaces": list(surfaces),
    }
    if allow_native_moving_roads:
        key_payload["allowNativeMovingRoads"] = True
    if int(tick_ms) != 16:
        key_payload["tickMs"] = int(tick_ms)
    digest = hashlib.sha256(json.dumps(key_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    safe_track = re.sub(r"[^A-Za-z0-9_-]", "_", base_id)
    tick_tag = f"_t{int(tick_ms)}ms" if int(tick_ms) != 16 else ""
    cache_dir = root / f"{safe_track}_k{int(kart)}_s{int(race_speed)}{tick_tag}_{digest}"

    init_path = Path(env_trace) if use_env_trace else (cache_dir / "init.json")
    meta_path = Path(env_meta) if env_meta else (cache_dir / "meta.json")
    tris_path = Path(env_tris) if env_tris else (cache_dir / "tris.json")
    cells_path = Path(env_cells) if env_cells else (cache_dir / "cells.json")
    ready_path = cache_dir / ".ready"

    need_export = (
        (not use_env_trace and not init_path.is_file())
        or (not env_meta and not meta_path.is_file())
        or (not env_tris and not tris_path.is_file())
        or (not env_cells and not cells_path.is_file())
    )

    if need_export and (
        os.environ.get("KART_GPU_PREBUILT", "").strip() in ("1", "true", "yes")
        or not (SITE_DIR / "p3553").is_dir()
    ):
        prefix = f"{safe_track}_k{int(kart)}_s{int(race_speed)}{tick_tag}_"
        want_no_src = {k: v for k, v in key_payload.items() if k != "src"}
        for cand_dir in sorted(root.glob(f"{prefix}*")):
            cand_ready = cand_dir / ".ready"
            if not cand_ready.is_file():
                continue
            try:
                cand_payload = json.loads(cand_ready.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            if {k: v for k, v in cand_payload.items() if k != "src"} != want_no_src:
                continue
            c_init = Path(env_trace) if use_env_trace else (cand_dir / "init.json")
            c_meta = Path(env_meta) if env_meta else (cand_dir / "meta.json")
            c_tris = Path(env_tris) if env_tris else (cand_dir / "tris.json")
            c_cells = Path(env_cells) if env_cells else (cand_dir / "cells.json")
            if c_init.is_file() and c_meta.is_file() and c_tris.is_file() and c_cells.is_file():
                return GpuAssets(
                    init=str(c_init),
                    meta=str(c_meta),
                    tris=str(c_tris),
                    cells=str(c_cells),
                    cache_dir=str(cand_dir),
                    track_id=base_id,
                )

    if need_export:
        bundle_mjs = _ensure_bundle(root)
        cache_dir.mkdir(parents=True, exist_ok=True)
        with _file_lock(cache_dir / ".export.lock"):
            want_init = "" if (use_env_trace or init_path.is_file()) else str(init_path)
            want_meta = "" if (env_meta or meta_path.is_file()) else str(meta_path)
            want_tris = "" if (env_tris or tris_path.is_file()) else str(tris_path)
            want_cells = "" if (env_cells or cells_path.is_file()) else str(cells_path)
            if want_init or want_meta or want_tris or want_cells:
                track_file = _resolve_track_file(track, base_id)
                extract_out = root / "_tracks" / f"{base_id}-track.1s"
                pid = os.getpid()
                tmp_init = f"{want_init}.{pid}.tmp" if want_init else ""
                tmp_meta = f"{want_meta}.{pid}.tmp" if want_meta else ""
                tmp_tris = f"{want_tris}.{pid}.tmp" if want_tris else ""
                tmp_cells = f"{want_cells}.{pid}.tmp" if want_cells else ""
                cfg = {
                    "trackId": base_id,
                    "trackFile": str(track_file),
                    "extractTrackOut": str(extract_out),
                    "mirrorDir": str(SITE_DIR),
                    "param": param,
                    "laps": int(laps),
                    "tickMs": int(tick_ms),
                    "physicsVersion": physics_version,
                    "kartItemId": int(kart),
                    "kartBuild": kart_build or "",
                    "booster": bool(race_booster),
                    "speedGrade": int(race_speed),
                    "version": race_version or "国服",
                    "equalBranches": bool(equal_branches),
                    "shortcutWalls": bool(shortcut_walls),
                    "virtualWalls": vw_path,
                    "allowRouteSurfaces": list(surfaces),
                    "allowNativeMovingRoads": allow_native_moving_roads,
                    "outInit": tmp_init,
                    "outMeta": tmp_meta,
                    "outTris": tmp_tris,
                    "outCells": tmp_cells,
                }
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".json", dir=str(cache_dir), delete=False, encoding="utf-8"
                ) as cfg_fh:
                    json.dump(cfg, cfg_fh, ensure_ascii=False)
                    cfg_path = Path(cfg_fh.name)
                try:
                    _run_node([str(bundle_mjs), str(cfg_path)], cwd=CLIENT_DIR)
                    for tmp_p, dst_p in (
                        (tmp_init, want_init),
                        (tmp_meta, want_meta),
                        (tmp_tris, want_tris),
                        (tmp_cells, want_cells),
                    ):
                        if tmp_p and dst_p:
                            Path(tmp_p).replace(Path(dst_p))
                    ready_path.write_text(json.dumps(key_payload, ensure_ascii=False), encoding="utf-8")
                finally:
                    cfg_path.unlink(missing_ok=True)
                    for tmp_p in (tmp_init, tmp_meta, tmp_tris, tmp_cells):
                        if tmp_p:
                            Path(tmp_p).unlink(missing_ok=True)

    return GpuAssets(
        init=str(init_path),
        meta=str(meta_path),
        tris=str(tris_path),
        cells=str(cells_path),
        cache_dir=str(cache_dir),
        track_id=base_id,
    )
