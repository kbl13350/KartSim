"""3D section viewer. Shared game/2D reference paths are opened read-only.

python webclone/map-viewer/serve.py --resource-root D:/proj/kart-share
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import mimetypes
import re
import shutil
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
LEGACY_TRACKS = ("beach_R04", "village_R01", "mine_R01")
MISSING_PREVIEW = b'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180"><rect width="320" height="180" fill="#26394e"/><path d="M100 125l35-65 40 50 30-35 30 50z" fill="#526d88"/><text x="160" y="155" text-anchor="middle" fill="#b0c4d8" font-family="sans-serif" font-size="14">No preview</text></svg>'


def valid_track_id(track):
    return isinstance(track, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", track) is not None


def runtime_section_payload(track):
    if not valid_track_id(track):
        raise ValueError("Invalid runtime track ID")
    return json.dumps({"track": track, "source": "runtime"}, separators=(",", ":")).encode("utf-8")


VIRTUAL_WALL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}-vw-[A-Za-z0-9_-]{1,32}$")
VIRTUAL_SLUG = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
VIRTUAL_WALL_LIMIT = 1 << 20


def virtual_slug(name):
    """The same visible-name rule the editor uses; the file stem is stable and safe."""
    text = str(name or "").strip()
    if not text:
        raise ValueError("虚拟地图名称不能为空")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-_")[:32]
    if VIRTUAL_SLUG.fullmatch(slug):
        return slug
    # Chinese names are common; keep a stable ASCII ID instead of rejecting them.
    value = 2166136261
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 16777619) & 0xFFFFFFFF
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    encoded = ""
    while True:
        encoded = alphabet[value % 36] + encoded
        value //= 36
        if value == 0:
            break
    return f"w{encoded}"[:32]


def virtual_wall_document(track, name, walls):
    if not valid_track_id(track):
        raise ValueError("Invalid track ID")
    if not isinstance(walls, list) or len(walls) > 500:
        raise ValueError("虚拟墙需要是 0-500 段的数组")
    cleaned = []
    for index, wall in enumerate(walls):
        if not isinstance(wall, dict) or not isinstance(wall.get("a"), list) or not isinstance(wall.get("b"), list):
            raise ValueError(f"第 {index + 1} 段虚拟墙缺少两端坐标")
        for key in ("a", "b"):
            if len(wall[key]) != 3 or not all(isinstance(value, (int, float)) and math.isfinite(value)
                                               for value in wall[key]):
                raise ValueError(f"第 {index + 1} 段虚拟墙的 {key} 坐标无效")
        if math.hypot(wall["b"][0] - wall["a"][0], wall["b"][2] - wall["a"][2]) < 0.05:
            raise ValueError(f"第 {index + 1} 段虚拟墙太短")
        height, thickness = wall.get("height", 1.6), wall.get("thickness", 0.2)
        if not isinstance(height, (int, float)) or not math.isfinite(height) or not 0.1 <= height <= 20:
            raise ValueError(f"第 {index + 1} 段虚拟墙高度无效")
        if not isinstance(thickness, (int, float)) or not math.isfinite(thickness) or not 0.02 <= thickness <= 2:
            raise ValueError(f"第 {index + 1} 段虚拟墙厚度无效")
        cleaned.append({"id": str(wall.get("id", f"w{index + 1}"))[:64],
                        "a": [float(value) for value in wall["a"]],
                        "b": [float(value) for value in wall["b"]],
                        "height": float(height), "thickness": float(thickness)})
    slug = virtual_slug(name)
    return {"version": 1, "track": track, "name": str(name).strip()[:80], "slug": slug, "walls": cleaned}


def section_payload(path, expected_track=None):
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if (not valid_track_id(data.get("track")) or data.get("status") != "ok"
            or (expected_track is not None and data.get("track") != expected_track)):
        raise ValueError(f"Expected a successful {expected_track or 'valid track'} section export")
    if not data.get("segments") or not data.get("surfacePartition", {}).get("patches"):
        raise ValueError("Section export is missing 3D segments or collision patches")
    # Omit the redundant XZ projection and all other maps.
    payload = {key: data[key] for key in (
        "track", "startSegment", "segments", "edges", "surfacePartition", "audit",
    )}
    payload["provenance"] = {"file": path.name, "sha256": hashlib.sha256(raw).hexdigest()}
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def byte_range(header, size):
    """A single HTTP byte range; reject invalid/multiple ranges explicitly."""
    if not header:
        return 0, size - 1, False
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if not match or not any(match.groups()) or size <= 0:
        raise ValueError("Invalid range")
    left, right = match.groups()
    if left:
        start, end = int(left), min(int(right), size - 1) if right else size - 1
    else:
        length = int(right)
        if length <= 0:
            raise ValueError("Invalid suffix range")
        start, end = max(0, size - length), size - 1
    if start >= size or start > end:
        raise ValueError("Unsatisfiable range")
    return start, end, True


def make_handler(resource_root, bundle, sections, default_track="beach_R04", virtual_dir=None):
    if not valid_track_id(default_track):
        raise ValueError("Invalid default track ID")
    catalog = json.dumps({"defaultTrack": default_track, "discovery": "native-resource-library",
                          "referenceTracks": list(sections)}, separators=(",", ":")).encode("utf-8")
    resource_dirs = [resource_root / "webclone" / "site",
                     resource_root / "webclone" / "KartSim-src" / "mirror"]
    local_files = {"/": HERE / "index.html", "/index.html": HERE / "index.html",
                   "/style.css": HERE / "style.css", "/viewer.js": bundle,
                   "/map-viewer.js": bundle.parent / "map-viewer.js"}
    # Walls belong to the trainer, not to the read-only game resources.  A
    # standalone viewer may point --resource-root at another checkout, so the
    # caller decides; the panel passes the same checkout either way.
    virtual_dir = (virtual_dir or resource_root / "webclone" / "rl" / "virtual-walls").resolve()
    preview_dir = (resource_root / "webclone" / "rl" / "track-img").resolve()
    # Index once to preserve the panel's case-insensitive IDs on all platforms.
    previews = {path.stem.lower(): path for path in preview_dir.glob("*.png") if path.is_file()
                and path.resolve().is_relative_to(preview_dir)}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if args and str(args[1] if len(args) > 1 else "") not in ("200", "206", "304"):
                super().log_message(fmt, *args)

        def do_HEAD(self):
            self._get(head=True)

        def do_GET(self):
            self._get()

        def _json(self, status, payload, head=False):
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def _virtual_walls(self, request, head=False):
            query = parse_qs(request.query)
            track = query.get("track", [default_track])[0]
            if not valid_track_id(track):
                self._json(404, {"error": "Invalid track ID"}, head)
                return
            wall_id = query.get("id", [""])[0]
            if wall_id:
                if not VIRTUAL_WALL_ID.fullmatch(wall_id) or not wall_id.startswith(f"{track}-vw-"):
                    self._json(404, {"error": "Invalid virtual map ID"}, head)
                    return
                path = virtual_dir / f"{wall_id}.json"
                try:
                    if not path.is_file() or not path.resolve().is_relative_to(virtual_dir):
                        raise FileNotFoundError
                    data = json.loads(path.read_text("utf-8"))
                except (OSError, ValueError):
                    self._json(404, {"error": "Virtual map not found"}, head)
                    return
                data["id"] = wall_id
                data["slug"] = wall_id.rsplit("-vw-", 1)[1]
                self._json(200, data, head)
                return
            entries = []
            if virtual_dir.is_dir():
                for path in sorted(virtual_dir.glob(f"{track}-vw-*.json")):
                    try:
                        data = json.loads(path.read_text("utf-8"))
                        walls = data.get("walls")
                        if data.get("track") != track or not isinstance(walls, list):
                            continue
                        entries.append({"id": path.stem, "slug": data.get("slug") or path.stem.rsplit("-vw-", 1)[1],
                                        "name": str(data.get("name") or path.stem),
                                        "count": len(walls), "updated": path.stat().st_mtime})
                    except (OSError, ValueError):
                        continue
            self._json(200, {"track": track, "maps": entries}, head)

        def do_POST(self):
            request = urlsplit(self.path)
            route = unquote(request.path)
            if route != "/api/virtual-walls":
                self.send_error(501)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > VIRTUAL_WALL_LIMIT:
                self._json(413, {"error": "虚拟墙请求为空或超过 1 MB"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("虚拟墙请求需要是一个对象")
                track = parse_qs(request.query).get("track", [body.get("track", "")])[0]
                if body.get("track") not in (None, track):
                    raise ValueError("请求里的赛道与查询参数不一致")
                document = virtual_wall_document(track, body.get("name"), body.get("walls"))
            except (ValueError, UnicodeDecodeError) as error:
                self._json(400, {"error": str(error)})
                return
            virtual_dir.mkdir(parents=True, exist_ok=True)
            path = virtual_dir / f"{track}-vw-{document['slug']}.json"
            temporary = None
            try:
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=virtual_dir,
                                                 prefix=".virtual-walls-", suffix=".tmp", delete=False) as handle:
                    json.dump(document, handle, ensure_ascii=False, separators=(",", ":"))
                    temporary = Path(handle.name)
                temporary.replace(path)
            except OSError as error:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
                self._json(500, {"error": f"保存失败：{error}"})
                return
            self._json(200, {"ok": True, "id": path.stem, "mapId": path.stem,
                             "slug": document["slug"], "count": len(document["walls"])})

        def _get(self, head=False):
            request = urlsplit(self.path)
            route = unquote(request.path)
            if "\\" in route or ".." in route.split("/"):
                self.send_error(404)
                return
            if route == "/api/virtual-walls":
                self._virtual_walls(request, head)
                return
            if route in ("/api/sections", "/api/tracks"):
                if route == "/api/tracks":
                    payload = catalog
                else:
                    track = parse_qs(request.query).get("track", [default_track])[0]
                    if not valid_track_id(track):
                        self.send_error(404, "Invalid track ID")
                        return
                    # No filenames are constructed from this request. Resource
                    # existence and exact variant path are checked in the native
                    # browser catalog, never guessed from the requested ID.
                    payload = sections.get(track) or runtime_section_payload(track)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if not head:
                    self.wfile.write(payload)
                return
            if route == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            target = local_files.get(route)
            if re.fullmatch(r"/chunks/[A-Za-z0-9_-]+\.js", route):
                candidate = (bundle.parent / route.lstrip("/")).resolve()
                if candidate.is_relative_to((bundle.parent / "chunks").resolve()) and candidate.is_file():
                    target = candidate
            if route.startswith("/img/"):
                track = route[len("/img/"):]
                if not valid_track_id(track):
                    self.send_error(404, "Invalid preview ID")
                    return
                key = track.lower()
                target = previews.get(key) or (previews.get(key[:-4]) if key.endswith("_rvs") else None)
                if target is None:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/svg+xml")
                    self.send_header("Content-Length", str(len(MISSING_PREVIEW)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    if not head:
                        self.wfile.write(MISSING_PREVIEW)
                    return
            if target is None and route.startswith(("/p3553/", "/__p3553/", "/assets/")):
                for directory in resource_dirs:
                    candidate = (directory / route.lstrip("/")).resolve()
                    if candidate.is_relative_to(directory.resolve()) and candidate.is_file():
                        target = candidate
                        break
            if target is None or not target.is_file():
                self.send_error(404)
                return
            size = target.stat().st_size
            try:
                start, end, partial = byte_range(self.headers.get("Range"), size)
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if target.suffix in (".js", ".mjs"):
                content_type = "text/javascript; charset=utf-8"
            length = max(0, end - start + 1)
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-cache")
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if not head:
                try:
                    with target.open("rb") as source:
                        source.seek(start)
                        remaining = length
                        while remaining:
                            chunk = source.read(min(remaining, 1 << 20))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resource-root", type=Path, default=ROOT,
                        help="Existing share checkout: game sources, node_modules and site (read-only)")
    parser.add_argument("--track", default="beach_R04", help="Default map ID from the native resource catalog")
    parser.add_argument("--sections", type=Path, help="Override the default track's existing 2D JSON export (read-only)")
    parser.add_argument("--port", type=int, default=8799)
    args = parser.parse_args()
    if not valid_track_id(args.track):
        parser.error("Invalid --track ID")
    resource_root = args.resource_root.resolve()
    client = resource_root / "webclone" / "KartSim-src" / "client"
    if not (client / "node_modules" / "esbuild").is_dir():
        parser.error("Game sources/esbuild not found. Set --resource-root to an existing installed checkout.")
    sections, section_paths = {}, {}
    for track in dict.fromkeys([*LEGACY_TRACKS, args.track] if args.sections else LEGACY_TRACKS):
        sections_path = ((args.sections if track == args.track else None)
                         or resource_root / "webclone" / "rl" / "section-visualizer" / f"{track}.json")
        if not sections_path.is_file():
            if args.sections and track == args.track:
                parser.error(f"{track}.json not found. Set --sections to the existing 2D export; this tool never generates it.")
            continue
        sections[track] = section_payload(sections_path, track)
        section_paths[track] = sections_path.resolve()
    cache = ROOT / ".cache" / "map-viewer"
    cache.mkdir(parents=True, exist_ok=True)
    bundle = cache / "viewer.js"
    node = resource_root / ".tools" / "node" / "node.exe"
    node_command = str(node) if node.is_file() else shutil.which("node")
    if not node_command:
        parser.error("Node.js is required")
    subprocess.run([node_command, str(HERE / "build.mjs"), str(client), str(bundle)],
                   cwd=ROOT, check=True)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(
        resource_root, bundle, sections, args.track, ROOT / "webclone" / "rl" / "virtual-walls"))
    print(f"3D section viewer: http://127.0.0.1:{args.port}/", flush=True)
    print(f"Read-only game/resources: {resource_root}", flush=True)
    print("Maps: discovered from mounted native resource metadata; runtime snapshots stay in browser memory", flush=True)
    for track, sections_path in section_paths.items():
        print(f"Read-only section export [{track}]: {sections_path}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
