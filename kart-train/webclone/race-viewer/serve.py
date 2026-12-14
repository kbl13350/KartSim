"""Local read-only 3D spectator for a recorded shared-world eight-AI race.

python webclone/race-viewer/serve.py --resource-root D:/proj/kart-share
"""
from __future__ import annotations

import argparse
import gzip
import mimetypes
import re
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def load_race(replay_path, node):
    # The producer, HTTP boundary and browser all use exactly the same JS contract.
    checked = subprocess.run([str(node), str(HERE.parent / 'race/race-format-cli.mjs'), str(replay_path)],
                             capture_output=True, check=False)
    if checked.returncode:
        raise ValueError(checked.stderr.decode('utf-8', errors='replace').strip())
    return checked.stdout


def make_handler(resource_root, bundle, replay_path, node=None):
    raw = load_race(replay_path, node or shutil.which('node'))
    compressed = gzip.compress(raw, compresslevel=5)
    resource_dirs = [resource_root / 'webclone' / 'site', resource_root / 'webclone' / 'KartSim-src' / 'mirror']
    files = {'/': HERE / 'index.html', '/index.html': HERE / 'index.html',
             '/style.css': HERE / 'style.css', '/viewer.js': bundle}
    # Upstream source uses the release worker name; the installed build fingerprints it again.
    worker_route = '/assets/VorbisDecodeWorker-IhDQFtip.js'
    for directory in resource_dirs:
        candidates = sorted((directory / 'assets').glob('VorbisDecodeWorker-IhDQFtip*.js'))
        if len(candidates) == 1:
            files[worker_route] = candidates[0]
            break

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if len(args) > 1 and str(args[1]) not in ('200', '206', '304'):
                super().log_message(fmt, *args)

        def do_GET(self):
            self.get(head=False)

        def do_HEAD(self):
            self.get(head=True)

        def get(self, head):
            route = unquote(urlsplit(self.path).path)
            if '\\' in route or '..' in route.split('/'):
                self.send_error(404)
                return
            if route == '/favicon.ico':
                self.send_response(204)
                self.end_headers()
                return
            if route in ('/api/race', '/api/replay'):
                use_gzip = 'gzip' in self.headers.get('Accept-Encoding', '')
                payload = compressed if use_gzip else raw
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(payload)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Vary', 'Accept-Encoding')
                if use_gzip:
                    self.send_header('Content-Encoding', 'gzip')
                self.end_headers()
                if not head:
                    self.wfile.write(payload)
                return
            target = files.get(route)
            if target is None and route.startswith(('/p3553/', '/__p3553/', '/assets/')):
                rel = route.lstrip('/')
                mount = rel.split('/', 1)[0]
                for directory in resource_dirs:
                    mount_root = (directory / mount).resolve()
                    candidate = (directory / rel).resolve()
                    if (candidate.is_relative_to(directory.resolve()) or candidate.is_relative_to(mount_root)) and candidate.is_file():
                        target = candidate
                        break
            if target is None or not target.is_file():
                self.send_error(404)
                return
            size = target.stat().st_size
            start, end, partial = 0, size - 1, False
            if self.headers.get('Range'):
                match = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers['Range'])
                if not match:
                    self.send_error(416)
                    return
                start = int(match[1])
                end = min(int(match[2]), size - 1) if match[2] else size - 1
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header('Content-Range', f'bytes */{size}')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                partial = True
            content_type = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
            if target.suffix in ('.js', '.mjs'):
                content_type = 'text/javascript; charset=utf-8'
            length = max(0, end - start + 1)
            self.send_response(206 if partial else 200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(length))
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Cache-Control', 'no-cache')
            if partial:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.end_headers()
            if not head:
                try:
                    with target.open('rb') as source:
                        source.seek(start)
                        while length:
                            chunk = source.read(min(length, 1 << 20))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            length -= len(chunk)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

    return Handler


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resource-root', type=Path, default=ROOT)
    default_replay = ROOT / 'webclone/local/race-probe/village_R01-v1.json'
    if not default_replay.is_file():
        default_replay = ROOT / 'webclone/local/race-probe/village_R01-slipstream.json'
    parser.add_argument('--replay', type=Path, default=default_replay)
    parser.add_argument('--port', type=int, default=8801)
    args = parser.parse_args()
    resource_root = args.resource_root.resolve()
    client = resource_root / 'webclone/KartSim-src/client'
    if not args.replay.is_file():
        parser.error(f'找不到八车比赛轨迹：{args.replay}')
    if not (client / 'node_modules/esbuild').is_dir():
        parser.error('游戏资源未安装；请指定 --resource-root')
    bundle = ROOT / '.cache/race-viewer/viewer.js'
    bundled_node = resource_root / '.tools/node/node.exe'
    node = str(bundled_node) if bundled_node.is_file() else shutil.which('node')
    if not node:
        parser.error('找不到 Node.js')
    subprocess.run([node, str(HERE / 'build.mjs'), str(client), str(bundle)], check=True)
    try:
        handler = make_handler(resource_root, bundle, args.replay, node)
    except ValueError as error:
        parser.error(str(error))
    server = ThreadingHTTPServer(('127.0.0.1', args.port), handler)
    print(f'八个 AI 比赛观战：http://127.0.0.1:{args.port}/', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
