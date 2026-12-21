"""One-command zero-dependency 3D race video renderer with Broadcast AI HUD + native SFX/BGM.

Platform support:
    Currently tested and supported on Windows only (auto-discovers Windows Chrome/Edge
    installations and launches headless Chromium with `--use-angle=d3d11`). macOS and
    Linux are not currently verified.

Usage:
    python kart-train/webclone/race-viewer/render_video.py \
      (--fingering <path.json> | --race <race.json>) \
      (--out <output.mp4> | --audio-only <out.wav>) \
      [--mode auto|webcodecs|cdp] [--audio 1|0] [--mux-audio-into <existing.mp4>] \
      [--fps 60] [--width 1920] [--height 1080] [--start-s -1.0] [--max-seconds 0] \
      [--camera play] [--encoder auto|x264|nvenc] [--workers 1] [--bitrate 18000000] [--title "..."]
"""
from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def load_serve_module():
    spec = importlib.util.spec_from_file_location('race_viewer_serve', HERE / 'serve.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def find_node(resource_root: Path) -> str:
    bundled = resource_root / '.tools' / 'node' / ('node.exe' if os.name == 'nt' else 'node')
    if bundled.is_file():
        return str(bundled)
    found = shutil.which('node')
    if not found:
        raise RuntimeError('找不到 Node.js（需要 Node.js 22+）')
    return found


def find_ffmpeg() -> str:
    found = shutil.which('ffmpeg')
    if not found:
        raise RuntimeError('找不到 ffmpeg，请确认 ffmpeg 已加入 PATH')
    return found


def find_browser() -> str:
    candidates = [
        Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe'),
        Path(r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe'),
        Path(r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'),
        Path(r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'),
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ('chrome', 'google-chrome', 'msedge', 'chromium', 'chromium-browser'):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError('找不到 Chrome 或 Edge 浏览器')


def resolve_encoder(choice: str, ffmpeg_bin: str) -> str:
    if choice == 'x264':
        return 'libx264'
    if choice == 'nvenc':
        return 'h264_nvenc'
    try:
        probe = subprocess.run(
            [ffmpeg_bin, '-hide_banner', '-loglevel', 'error',
             '-f', 'lavfi', '-i', 'color=c=black:s=64x64:d=0.05',
             '-frames:v', '1', '-c:v', 'h264_nvenc', '-f', 'null', '-'],
            capture_output=True,
            timeout=8,
            check=False,
        )
        if probe.returncode == 0:
            return 'h264_nvenc'
    except (OSError, subprocess.SubprocessError):
        pass
    return 'libx264'


def extract_fingering_track_id(fingering_path: Path) -> str:
    doc = json.loads(fingering_path.read_text(encoding='utf-8'))
    track_id = (
        doc.get('race', {}).get('trackId')
        or doc.get('track')
        or doc.get('conversion', {}).get('sourceConfiguration', {}).get('track')
    )
    if not isinstance(track_id, str) or not track_id.strip():
        raise ValueError(f'无法从指法 JSON 解析 trackId：{fingering_path}')
    return track_id.strip()


def resolve_track_file(track_id: str, resource_root: Path, client: Path) -> Path:
    base_id = re.sub(r'_rvs$', '', track_id, flags=re.IGNORECASE)
    names = [f'{track_id}-track.1s']
    if base_id != track_id:
        names.append(f'{base_id}-track.1s')

    search_dirs = [
        ROOT / '.cache' / 'gpu-assets' / '_tracks',
        resource_root / '.cache' / 'gpu-assets' / '_tracks',
        client,
        resource_root / 'webclone' / 'KartSim-src' / 'client',
    ]
    for directory in search_dirs:
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate

    m4_dir = ROOT / 'webclone' / 'bench' / 'gpu' / 'm4'
    script = m4_dir / 'gpu_assets.py'
    if script.is_file():
        if str(m4_dir) not in sys.path:
            sys.path.insert(0, str(m4_dir))
        spec = importlib.util.spec_from_file_location('_kart_gpu_assets', script)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
            ensure = getattr(mod, 'ensure_gpu_assets', None)
            if callable(ensure):
                ensure(track_id, allow_dynamic_supported=True)
                for directory in search_dirs:
                    for name in names:
                        candidate = directory / name
                        if candidate.is_file():
                            return candidate
        except Exception:
            pass

    raise FileNotFoundError(
        f'找不到赛道文件 {track_id}-track.1s（已检查 .cache/gpu-assets/_tracks/ 与 KartSim-src/client/）'
    )


def ensure_viewer_bundle(client: Path, node: str) -> Path:
    bundle = ROOT / '.cache' / 'race-viewer' / 'viewer.js'
    sources = [p for p in HERE.iterdir() if p.suffix in ('.js', '.mjs') and not p.name.startswith('test-')]
    newest_src = max((p.stat().st_mtime for p in sources), default=0.0)
    if not bundle.is_file() or bundle.stat().st_mtime < newest_src:
        subprocess.run([node, str(HERE / 'build.mjs'), str(client), str(bundle)], check=True)
    return bundle


def ensure_fingering_converter(client: Path, node: str) -> Path:
    out_dir = ROOT / '.cache' / 'race-viewer'
    out_file = out_dir / 'fingering-to-race.mjs'
    profiles_dst = out_dir / 'kart-profiles.json'
    src_file = HERE / 'fingering-to-race.ts'
    needs_build = (
        not out_file.is_file()
        or not profiles_dst.is_file()
        or out_file.stat().st_mtime < src_file.stat().st_mtime
    )
    if not needs_build:
        return out_file

    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(client / 'kart-profiles.json', profiles_dst)
    build_script = r"""
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import path from 'node:path';
const [entry, clientDir, outFile] = process.argv.slice(1);
const req = createRequire(path.join(path.resolve(clientDir), 'package.json'));
const { build } = req('esbuild');
const benchDir = path.resolve(path.dirname(entry), '../bench');
await build({
  entryPoints: [entry],
  outfile: outFile,
  bundle: true,
  platform: 'node',
  format: 'esm',
  target: 'node22',
  nodePaths: [path.join(path.resolve(clientDir), 'node_modules')],
  loader: { '.csv': 'text', '.txt': 'text', '.kml': 'text', '.xml': 'text' },
  plugins: [{
    name: 'installed-client',
    setup(b) {
      b.onResolve({ filter: /^\.\/src\// }, args => ({
        path: path.resolve(clientDir, args.path) + (path.extname(args.path) ? '' : '.ts'),
      }));
      b.onResolve({ filter: /^\.\/(action-space|finish-context)$/ }, args => ({
        path: path.join(benchDir, `${args.path}.ts`),
      }));
      b.onResolve({ filter: /\?(raw|url)$/ }, args => ({
        path: path.resolve(args.resolveDir, args.path.replace(/\?(raw|url)$/, '')),
        namespace: 'raw',
      }));
      b.onLoad({ filter: /.*/, namespace: 'raw' }, args => ({
        contents: `export default ${JSON.stringify(readFileSync(args.path, 'utf8'))};`,
        loader: 'js',
      }));
    },
  }],
  logLevel: 'warning',
});
"""
    subprocess.run(
        [node, '--input-type=module', '-e', build_script, str(src_file), str(client), str(out_file)],
        check=True,
    )
    return out_file


def wait_for_devtools_port(user_data_dir: Path, browser_proc: subprocess.Popen, timeout_s: float = 20.0) -> int:
    port_file = user_data_dir / 'DevToolsActivePort'
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if browser_proc.poll() is not None:
            raise RuntimeError(f'浏览器提前退出（exit={browser_proc.returncode}）')
        if port_file.is_file():
            try:
                lines = port_file.read_text(encoding='utf-8').splitlines()
                if lines and lines[0].strip().isdigit():
                    return int(lines[0].strip())
            except OSError:
                pass
        time.sleep(0.1)
    raise TimeoutError('等待 Chrome DevToolsActivePort 超时')


def launch_headless_browser(browser_bin: str, width: int, height: int, user_data_dir: Path) -> tuple[subprocess.Popen, int]:
    user_data_dir.mkdir(parents=True, exist_ok=True)
    chrome_args = [
        browser_bin,
        '--headless=new',
        '--use-gl=angle',
        '--use-angle=d3d11',
        '--enable-webgl',
        '--ignore-gpu-blocklist',
        '--hide-scrollbars',
        '--mute-audio',
        '--no-first-run',
        '--no-default-browser-check',
        '--disable-background-timer-throttling',
        '--disable-renderer-backgrounding',
        f'--window-size={width},{height}',
        '--remote-debugging-port=0',
        f'--user-data-dir={user_data_dir}',
        'about:blank',
    ]
    proc = subprocess.Popen(
        chrome_args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    cdp_port = wait_for_devtools_port(user_data_dir, proc)
    return proc, cdp_port


def read_race_timing(race_path: Path) -> tuple[float, str, bool]:
    doc = json.loads(race_path.read_text(encoding='utf-8'))
    meta = doc.get('metadata') or {}
    tick_ms = float(meta.get('tickMs') or 16)
    ticks = meta.get('ticks')
    if ticks is None:
        frames = doc.get('frames') or []
        ticks = frames[-1].get('tick', 0) if frames else 0
    duration = (float(ticks) * tick_ms) / 1000.0
    track_id = str((meta.get('track') or {}).get('id') or '')
    standings = doc.get('standings') or []
    has_finished = any(isinstance(row, dict) and row.get('raceMs') is not None for row in standings)
    return duration, track_id, has_finished


def compute_total_frames(duration: float, start_s: float, max_seconds: float, fps: int, has_finished: bool = True) -> int:
    hold_tail_sec = 4.0 if has_finished else 1.5
    span_sec = max_seconds if max_seconds > 0 else max(0.1, (duration + hold_tail_sec) - start_s)
    return max(1, math.floor(span_sec * fps + 0.5))


def terminate_process(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


class HighBacklogHTTPServer(ThreadingHTTPServer):
    """Avoid Windows listen(5) SYN drops when 4-8 Chrome workers fetch game packs concurrently."""
    request_queue_size = 128
    daemon_threads = True
    allow_reuse_address = True


class RenderSink:
    """Thread-safe local upload receiver for sharded H.264 Annex-B chunks and 16-bit PCM WAV audio."""

    def __init__(self, shard_dir: Path, audio_wav_path: Path, total_frames: int = 0):
        self.shard_dir = shard_dir
        self.audio_wav_path = audio_wav_path
        self.total_frames = total_frames
        self.lock = threading.Lock()
        self.video_fps: dict[int, object] = {}
        self.shard_paths: dict[int, Path] = {}
        self.worker_frames: dict[int, int] = {}
        self.video_bytes = 0
        self.audio_bytes = 0
        self.first_chunk_time: float | None = None
        self.done_payloads: dict[int, dict] = {}

    def shard_path(self, worker_id: int) -> Path:
        return self.shard_dir / f'shard_{worker_id:02d}.h264'

    def write_chunk(self, data: bytes, worker_id: int, frame: int | None, total: int | None) -> None:
        with self.lock:
            fp = self.video_fps.get(worker_id)
            if fp is None:
                path = self.shard_path(worker_id)
                path.parent.mkdir(parents=True, exist_ok=True)
                fp = path.open('wb')
                self.video_fps[worker_id] = fp
                self.shard_paths[worker_id] = path
                if self.first_chunk_time is None:
                    self.first_chunk_time = time.monotonic()
            fp.write(data)
            self.video_bytes += len(data)
            if frame is not None:
                self.worker_frames[worker_id] = max(self.worker_frames.get(worker_id, 0), frame)
            elapsed = max(0.01, time.monotonic() - (self.first_chunk_time or time.monotonic()))
            mb = self.video_bytes / (1024 * 1024)
            global_done = sum(self.worker_frames.values())
            global_total = self.total_frames or (total or global_done)
            if frame is not None and total:
                rate = global_done / elapsed
                print(
                    f'[webcodecs#{worker_id}] shard {frame}/{total} (total {global_done}/{global_total}, {rate:.1f} fps, {mb:.1f} MB)',
                    file=sys.stderr,
                    flush=True,
                )

    def finish_video(self, worker_id: int, payload: dict) -> None:
        with self.lock:
            fp = self.video_fps.pop(worker_id, None)
            if fp is not None:
                fp.flush()
                fp.close()
            self.done_payloads[worker_id] = payload

    def write_audio(self, data: bytes) -> None:
        with self.lock:
            self.audio_wav_path.parent.mkdir(parents=True, exist_ok=True)
            self.audio_wav_path.write_bytes(data)
            self.audio_bytes = len(data)
            print(
                f'[audio] received 48kHz stereo WAV ({len(data) / (1024 * 1024):.2f} MB)',
                file=sys.stderr,
                flush=True,
            )

    def close(self) -> None:
        with self.lock:
            for fp in self.video_fps.values():
                try:
                    fp.close()
                except OSError:
                    pass
            self.video_fps.clear()


def make_render_handler(base_handler, sink: RenderSink):
    class RenderHandler(base_handler):
        def do_POST(self):
            parsed = urlsplit(self.path)
            route = parsed.path
            length = int(self.headers.get('Content-Length') or '0')
            body = self.rfile.read(length) if length > 0 else b''
            qs = parse_qs(parsed.query)
            worker_id = int(qs['worker'][0]) if 'worker' in qs and qs['worker'][0].isdigit() else 0

            if route == '/__render_chunk':
                frame = int(qs['frame'][0]) if 'frame' in qs and qs['frame'][0].isdigit() else None
                total = int(qs['total'][0]) if 'total' in qs and qs['total'][0].isdigit() else None
                sink.write_chunk(body, worker_id, frame, total)
                self.send_response(204)
                self.end_headers()
                return

            if route == '/__render_done':
                payload = json.loads(body.decode('utf-8')) if body else {}
                sink.finish_video(worker_id, payload)
                resp = b'{"ok":true}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            if route == '/__render_audio':
                sink.write_audio(body)
                resp = b'{"ok":true}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            self.send_error(404)

    return RenderHandler


def run_ffmpeg_or_raise(cmd: list[str], label: str) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', check=False)
    if res.returncode != 0:
        raise RuntimeError(f'{label}失败：{res.stderr.strip()}')


def mux_h264_and_audio(ffmpeg_bin: str, video_h264: Path, audio_wav: Path | None, out_path: Path, fps: int) -> None:
    cmd = [
        ffmpeg_bin,
        '-y',
        '-hide_banner',
        '-loglevel', 'error',
        '-fflags', '+genpts',
        '-r', str(fps),
        '-f', 'h264',
        '-i', str(video_h264),
    ]
    if audio_wav is not None and audio_wav.is_file() and audio_wav.stat().st_size > 44:
        cmd += [
            '-i', str(audio_wav),
            '-map', '0:v:0',
            '-map', '1:a:0',
            '-c:v', 'copy',
            '-c:a', 'aac',
            '-b:a', '192k',
        ]
    else:
        cmd += ['-c:v', 'copy']
    cmd += ['-video_track_timescale', '90000', '-movflags', '+faststart', str(out_path)]
    run_ffmpeg_or_raise(cmd, 'WebCodecs MP4 封装')


def mux_mp4_and_audio(ffmpeg_bin: str, video_mp4: Path, audio_wav: Path, out_path: Path) -> None:
    tmp_out = out_path
    in_place = video_mp4.resolve() == out_path.resolve()
    if in_place:
        tmp_out = out_path.with_suffix('.mux_tmp.mp4')
    cmd = [
        ffmpeg_bin,
        '-y',
        '-hide_banner',
        '-loglevel', 'error',
        '-i', str(video_mp4),
        '-i', str(audio_wav),
        '-map', '0:v:0',
        '-map', '1:a:0',
        '-c:v', 'copy',
        '-c:a', 'aac',
        '-b:a', '192k',
        '-shortest',
        '-movflags', '+faststart',
        str(tmp_out),
    ]
    run_ffmpeg_or_raise(cmd, 'MP4 音视频混流')
    if in_place:
        os.replace(tmp_out, out_path)


def render_video(
    *,
    fingering_path: Path | None,
    race_path: Path | None,
    out_path: Path | None,
    resource_root: Path,
    mode: str = 'auto',
    audio: bool = True,
    audio_only: Path | None = None,
    mux_audio_into: Path | None = None,
    fps: int = 60,
    width: int = 1920,
    height: int = 1080,
    start_s: float = -3.2,
    max_seconds: float = 0.0,
    camera: str = 'play',
    broadcast: bool = True,
    encoder: str = 'auto',
    workers: int = 1,
    bitrate: int = 18_000_000,
    title: str = '',
) -> dict:
    if bool(fingering_path) == bool(race_path):
        raise ValueError('必须且只能指定 --fingering 或 --race 之一')
    if not audio_only and not out_path:
        raise ValueError('必须指定 --out <output.mp4> 或 --audio-only <out.wav>')
    if not (1 <= workers <= 8):
        raise ValueError(f'--workers 必须在 1..8 范围内（收到 {workers}）')

    resource_root = resource_root.resolve()
    client = resource_root / 'webclone' / 'KartSim-src' / 'client'
    if not (client / 'node_modules' / 'esbuild').is_dir():
        raise RuntimeError(f'客户端依赖未安装：{client}')

    node = find_node(resource_root)
    ffmpeg_bin = find_ffmpeg()
    browser_bin = find_browser()
    bundle = ensure_viewer_bundle(client, node)

    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
    if audio_only is not None:
        audio_only = audio_only.resolve()
        audio_only.parent.mkdir(parents=True, exist_ok=True)
    if mux_audio_into is not None:
        mux_audio_into = mux_audio_into.resolve()
        if not mux_audio_into.is_file():
            raise FileNotFoundError(f'找不到待补音轨的视频文件：{mux_audio_into}')

    serve = load_serve_module()
    temp_dir = Path(tempfile.mkdtemp(prefix='kart-render-'))
    video_h264_path = temp_dir / 'video.h264'
    audio_wav_path = audio_only if audio_only is not None else (temp_dir / 'audio.wav')
    sink = RenderSink(temp_dir, audio_wav_path)

    server = None
    server_thread = None
    browser_procs: list[subprocess.Popen] = []
    capture_procs: list[subprocess.Popen] = []
    wall_started = time.monotonic()

    try:
        effective_race = race_path.resolve() if race_path else (temp_dir / 'converted_race.json')
        if fingering_path:
            fingering_path = fingering_path.resolve()
            track_id = extract_fingering_track_id(fingering_path)
            track_file = resolve_track_file(track_id, resource_root, client)
            converter = ensure_fingering_converter(client, node)
            print(f'[render] converting fingering -> kart-race ({track_id})...', file=sys.stderr, flush=True)
            conv = subprocess.run(
                [node, str(converter), str(track_file), str(fingering_path), str(effective_race)],
                capture_output=True,
                text=True,
                encoding='utf-8',
                check=False,
            )
            if conv.returncode != 0:
                raise RuntimeError(f'指法转换失败：{conv.stderr.strip() or conv.stdout.strip()}')
            print(f'[render] converted: {conv.stdout.strip()}', file=sys.stderr, flush=True)

        duration, race_track_id, has_finished = read_race_timing(effective_race)
        total_frames = compute_total_frames(duration, start_s, max_seconds, fps, has_finished)
        sink.total_frames = total_frames

        base_handler = serve.make_handler(resource_root, bundle, effective_race, node)
        handler = make_render_handler(base_handler, sink)
        server = HighBacklogHTTPServer(('127.0.0.1', 0), handler)
        server_port = server.server_port
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        # Standalone audio-only or mux-audio-into existing MP4 path.
        if audio_only is not None or mux_audio_into is not None:
            query = {'render': '1', 'mode': 'audio-only', 'camera': camera, 'broadcast': '0'}
            viewer_url = f'http://127.0.0.1:{server_port}/?{urlencode(query)}'
            browser_proc, cdp_port = launch_headless_browser(
                browser_bin, 640, 360, temp_dir / 'chrome-audio',
            )
            browser_procs.append(browser_proc)
            cap = subprocess.run(
                [
                    node, str(HERE / 'capture_cdp.mjs'),
                    '--mode', 'audio-only',
                    '--port', str(cdp_port),
                    '--url', viewer_url,
                    '--start-s', str(start_s),
                    '--max-seconds', str(max_seconds),
                ],
                stdout=subprocess.PIPE,
                stderr=None,
                text=True,
                encoding='utf-8',
                check=False,
            )
            if cap.returncode != 0:
                raise RuntimeError(f'离线音频渲染失败（exit={cap.returncode}）')
            audio_info = json.loads(cap.stdout.strip().splitlines()[-1])
            if not audio_wav_path.is_file() or audio_wav_path.stat().st_size <= 44:
                raise RuntimeError('未收到离线音频 WAV 数据')

            if mux_audio_into is not None and out_path is not None:
                mux_mp4_and_audio(ffmpeg_bin, mux_audio_into, audio_wav_path, out_path)
                return {
                    'ok': True,
                    'mode': 'mux-audio',
                    'out': str(out_path),
                    'sourceVideo': str(mux_audio_into),
                    'audio': audio_info,
                    'wallSeconds': round(time.monotonic() - wall_started, 2),
                }
            return {
                'ok': True,
                'mode': 'audio-only',
                'out': str(audio_wav_path),
                'audio': audio_info,
                'wallSeconds': round(time.monotonic() - wall_started, 2),
            }

        # 1. Try WebCodecs GPU hardware direct H.264 pipeline first (supports --workers 1..8).
        if mode in ('auto', 'webcodecs'):
            effective_wc_workers = min(workers, total_frames)
            base_count, remainder = divmod(total_frames, effective_wc_workers)
            wc_shards: list[tuple[int, int, int]] = []
            cursor = 0
            for idx in range(effective_wc_workers):
                count = base_count + (1 if idx < remainder else 0)
                wc_shards.append((idx, cursor, count))
                cursor += count

            query = {
                'render': '1',
                'mode': 'webcodecs',
                'camera': camera,
                'broadcast': '1' if broadcast else '0',
            }
            if title:
                query['title'] = title
            viewer_url = f'http://127.0.0.1:{server_port}/?{urlencode(query)}'

            if effective_wc_workers > 1:
                print(
                    f'[render] launching {effective_wc_workers} parallel WebCodecs GPU workers for {total_frames} frames '
                    f'({width}x{height}@{fps}fps)...',
                    file=sys.stderr,
                    flush=True,
                )

            wc_browsers: list[subprocess.Popen] = []
            wc_ports: list[int] = []
            wc_procs: list[subprocess.Popen] = []
            encode_phase_started = time.monotonic()
            for idx, _, _ in wc_shards:
                proc, port = launch_headless_browser(
                    browser_bin, width, height, temp_dir / f'chrome-webcodecs-{idx:02d}',
                )
                browser_procs.append(proc)
                wc_browsers.append(proc)
                wc_ports.append(port)

            for (idx, frame_start, frame_count), cdp_port in zip(wc_shards, wc_ports):
                wc_cmd = [
                    node, str(HERE / 'capture_cdp.mjs'),
                    '--mode', 'webcodecs',
                    '--port', str(cdp_port),
                    '--url', viewer_url,
                    '--width', str(width),
                    '--height', str(height),
                    '--fps', str(fps),
                    '--start-s', str(start_s),
                    '--max-seconds', str(max_seconds),
                    '--frame-start', str(frame_start),
                    '--frame-count', str(frame_count),
                    '--total-frames', str(total_frames),
                    '--worker-id', str(idx),
                    '--bitrate', str(bitrate),
                    '--broadcast', '1' if broadcast else '0',
                    '--audio', '1' if (audio and idx == 0) else '0',
                ]
                if title:
                    wc_cmd += ['--title', title]
                cap_proc = subprocess.Popen(
                    wc_cmd,
                    stdout=subprocess.PIPE,
                    stderr=None,
                    text=True,
                    encoding='utf-8',
                )
                capture_procs.append(cap_proc)
                wc_procs.append(cap_proc)

            wc_summaries: list[dict] = []
            wc_failures: list[str] = []
            fallback_reason = ''
            for idx, cap_proc in enumerate(wc_procs):
                stdout_data, _ = cap_proc.communicate()
                lines = (stdout_data or '').strip().splitlines()
                parsed_line = None
                if lines:
                    try:
                        parsed_line = json.loads(lines[-1])
                    except json.JSONDecodeError:
                        pass
                if cap_proc.returncode == 0 and isinstance(parsed_line, dict) and parsed_line.get('ok'):
                    wc_summaries.append(parsed_line)
                else:
                    reason = (parsed_line or {}).get('fallbackReason', f'exit={cap_proc.returncode}')
                    if not fallback_reason:
                        fallback_reason = reason
                    wc_failures.append(f'worker#{idx}: {reason}')

            for proc in wc_browsers:
                terminate_process(proc)
            sink.close()

            all_shards_present = not wc_failures and all(
                sink.shard_path(idx).is_file() and sink.shard_path(idx).stat().st_size > 0
                for idx, _, _ in wc_shards
            )
            if all_shards_present:
                # Join self-contained Annex-B IDR shards sequentially into video.h264, then lossless mux with audio.
                with video_h264_path.open('wb') as dst:
                    for idx, _, _ in wc_shards:
                        with sink.shard_path(idx).open('rb') as src:
                            shutil.copyfileobj(src, dst, length=1024 * 1024)
                audio_file = audio_wav_path if (audio and audio_wav_path.is_file()) else None
                mux_h264_and_audio(ffmpeg_bin, video_h264_path, audio_file, out_path, fps)

                encode_wall = round(time.monotonic() - encode_phase_started, 2)
                total_wall = round(time.monotonic() - wall_started, 2)
                rendered_frames = sum(int(s.get('frames', 0)) for s in wc_summaries) or total_frames
                max_worker_encode = max((float(s.get('wallSeconds', 0.0)) for s in wc_summaries), default=encode_wall)
                effective_fps = round(rendered_frames / max(0.01, max_worker_encode), 2)
                audio_info = next((s.get('audio') for s in wc_summaries if s.get('audio')), None)
                return {
                    'ok': True,
                    'mode': 'webcodecs',
                    'workers': effective_wc_workers,
                    'out': str(out_path),
                    'frames': rendered_frames,
                    'bytes': video_h264_path.stat().st_size,
                    'width': width,
                    'height': height,
                    'fps': fps,
                    'trackId': wc_summaries[0].get('trackId', race_track_id),
                    'duration': duration,
                    'encodeWallSeconds': round(max_worker_encode, 2),
                    'effectiveFps': effective_fps,
                    'perWorker': [
                        {
                            'workerId': s.get('workerId', i),
                            'codec': s.get('codec'),
                            'hardwareAcceleration': s.get('hardwareAcceleration'),
                            'frames': s.get('frames'),
                            'wallSeconds': s.get('wallSeconds'),
                            'avgFps': s.get('avgFps'),
                        }
                        for i, s in enumerate(wc_summaries)
                    ],
                    'audio': audio_info,
                    'totalWallSeconds': total_wall,
                }

            if mode == 'webcodecs':
                raise RuntimeError(f'WebCodecs 导出失败：{"; ".join(wc_failures) or fallback_reason}')
            print(
                f'[render] WebCodecs unavailable ({fallback_reason or "; ".join(wc_failures)}), falling back to CDP...',
                file=sys.stderr,
                flush=True,
            )

        # 2. CDP fallback / explicit --mode cdp (supports --workers 1..8 + optional audio mux).
        resolved_encoder = resolve_encoder(encoder, ffmpeg_bin)
        effective_workers = min(workers, total_frames)
        query = {
            'render': '1',
            'mode': 'cdp',
            'camera': camera,
            'broadcast': '1' if broadcast else '0',
        }
        if title:
            query['title'] = title
        viewer_url = f'http://127.0.0.1:{server_port}/?{urlencode(query)}'
        video_only_out = (temp_dir / 'cdp_video.mp4') if audio else out_path

        if effective_workers == 1:
            browser_proc, cdp_port = launch_headless_browser(
                browser_bin, width, height, temp_dir / 'chrome-profile',
            )
            browser_procs.append(browser_proc)
            capture_cmd = [
                node, str(HERE / 'capture_cdp.mjs'),
                '--mode', 'cdp',
                '--port', str(cdp_port),
                '--url', viewer_url,
                '--out', str(video_only_out),
                '--width', str(width),
                '--height', str(height),
                '--fps', str(fps),
                '--start-s', str(start_s),
                '--max-seconds', str(max_seconds),
                '--audio', '1' if audio else '0',
                '--encoder', resolved_encoder,
                '--ffmpeg', ffmpeg_bin,
            ]
            capture = subprocess.run(
                capture_cmd,
                stdout=subprocess.PIPE,
                stderr=None,
                text=True,
                encoding='utf-8',
                check=False,
            )
            if capture.returncode != 0:
                raise RuntimeError(f'视频抓取失败（exit={capture.returncode}）')
            summary = json.loads(capture.stdout.strip().splitlines()[-1])
            if audio and audio_wav_path.is_file() and audio_wav_path.stat().st_size > 44:
                mux_mp4_and_audio(ffmpeg_bin, video_only_out, audio_wav_path, out_path)
            elif video_only_out != out_path:
                shutil.move(str(video_only_out), str(out_path))
            summary['out'] = str(out_path)
            summary['workers'] = 1
            return summary

        base_count, remainder = divmod(total_frames, effective_workers)
        shards: list[tuple[int, int, int, Path]] = []
        cursor = 0
        for idx in range(effective_workers):
            count = base_count + (1 if idx < remainder else 0)
            shards.append((idx, cursor, count, temp_dir / f'shard_{idx:02d}.mp4'))
            cursor += count

        print(
            f'[render] launching {effective_workers} parallel Chrome workers for {total_frames} frames '
            f'({width}x{height}@{fps}fps encoder={resolved_encoder})...',
            file=sys.stderr,
            flush=True,
        )

        cdp_ports: list[int] = []
        for idx, _, _, _ in shards:
            proc, port = launch_headless_browser(
                browser_bin, width, height, temp_dir / f'chrome-profile-{idx:02d}',
            )
            browser_procs.append(proc)
            cdp_ports.append(port)

        for (idx, frame_start, frame_count, shard_path), cdp_port in zip(shards, cdp_ports):
            capture_cmd = [
                node, str(HERE / 'capture_cdp.mjs'),
                '--mode', 'cdp',
                '--port', str(cdp_port),
                '--url', viewer_url,
                '--out', str(shard_path),
                '--width', str(width),
                '--height', str(height),
                '--fps', str(fps),
                '--start-s', str(start_s),
                '--max-seconds', str(max_seconds),
                '--frame-start', str(frame_start),
                '--frame-count', str(frame_count),
                '--worker-id', str(idx),
                '--audio', '1' if (audio and idx == 0) else '0',
                '--encoder', resolved_encoder,
                '--ffmpeg', ffmpeg_bin,
            ]
            cap_proc = subprocess.Popen(
                capture_cmd,
                stdout=subprocess.PIPE,
                stderr=None,
                text=True,
                encoding='utf-8',
            )
            capture_procs.append(cap_proc)

        shard_summaries: list[dict] = []
        failures: list[str] = []
        for idx, cap_proc in enumerate(capture_procs):
            stdout_data, _ = cap_proc.communicate()
            if cap_proc.returncode != 0:
                failures.append(f'worker#{idx} exit={cap_proc.returncode}')
            else:
                lines = (stdout_data or '').strip().splitlines()
                if lines:
                    shard_summaries.append(json.loads(lines[-1]))

        if failures:
            raise RuntimeError(f'并行渲染分片失败：{", ".join(failures)}')

        concat_list = temp_dir / 'concat.txt'
        concat_lines = []
        for _, _, _, shard_path in shards:
            if not shard_path.is_file():
                raise RuntimeError(f'缺少分片文件：{shard_path}')
            escaped = shard_path.as_posix().replace("'", "'\\''")
            concat_lines.append(f"file '{escaped}'")
        concat_list.write_text('\n'.join(concat_lines) + '\n', encoding='utf-8')

        concat_cmd = [
            ffmpeg_bin, '-y', '-hide_banner', '-loglevel', 'error',
            '-f', 'concat', '-safe', '0', '-i', str(concat_list),
            '-c', 'copy', '-movflags', '+faststart', str(video_only_out),
        ]
        run_ffmpeg_or_raise(concat_cmd, '分片拼接')

        if audio and audio_wav_path.is_file() and audio_wav_path.stat().st_size > 44:
            mux_mp4_and_audio(ffmpeg_bin, video_only_out, audio_wav_path, out_path)
        elif video_only_out != out_path:
            shutil.move(str(video_only_out), str(out_path))

        wall_total = round(time.monotonic() - wall_started, 2)
        rendered_frames = sum(int(s.get('frames', 0)) for s in shard_summaries) or total_frames
        audio_info = next((s.get('audio') for s in shard_summaries if s.get('audio')), None)
        return {
            'ok': True,
            'mode': 'cdp',
            'out': str(out_path),
            'frames': rendered_frames,
            'width': width,
            'height': height,
            'fps': fps,
            'encoder': resolved_encoder,
            'trackId': (shard_summaries[0].get('trackId') if shard_summaries else race_track_id),
            'duration': duration,
            'workers': effective_workers,
            'audio': audio_info,
            'wallSeconds': wall_total,
        }
    finally:
        sink.close()
        for cap_proc in capture_procs:
            terminate_process(cap_proc)
        for browser_proc in browser_procs:
            terminate_process(browser_proc)
        if server is not None:
            server.shutdown()
            server.server_close()
        if server_thread is not None:
            server_thread.join(timeout=2)
        shutil.rmtree(temp_dir, ignore_errors=True)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='Render a KartSim 3D race MP4 with Broadcast AI HUD & native SFX/BGM')
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument('--fingering', type=Path, help='指法 JSON 路径（kart-ai-live-trajectory-v1 或 8ms 指法）')
    source_group.add_argument('--race', type=Path, help='48 列 kart-race JSON 路径')
    parser.add_argument('--out', type=Path, default=None, help='输出 MP4 路径')
    parser.add_argument('--audio-only', type=Path, default=None, help='仅导出 48kHz 立体声 WAV 音轨路径')
    parser.add_argument('--mux-audio-into', type=Path, default=None, help='为已有无声 MP4 无损混流官方原版 SFX + BGM')
    parser.add_argument('--mode', type=str, default='auto', choices=['auto', 'webcodecs', 'cdp'],
                        help='渲染管线（默认 auto 优先 WebCodecs GPU 直出，不可用时回退 CDP）')
    parser.add_argument('--audio', type=int, default=1, choices=[0, 1], help='是否混流官方车体音效与赛道 BGM（默认 1）')
    parser.add_argument('--resource-root', type=Path, default=ROOT, help='资源根目录（默认 kart-train）')
    parser.add_argument('--fps', type=int, default=60, help='帧率（默认 60）')
    parser.add_argument('--width', type=int, default=1920, help='视频宽度（默认 1920）')
    parser.add_argument('--height', type=int, default=1080, help='视频高度（默认 1080）')
    parser.add_argument('--start-s', type=float, default=-3.2, help='起始时间秒（默认 -3.2，完整覆盖 3-2-1-GO 倒计时）')
    parser.add_argument('--max-seconds', type=float, default=0.0, help='最长渲染秒数（0 表示完整渲染）')
    parser.add_argument('--camera', type=str, default='play',
                        choices=['play', 'follow', 'leader', 'pack', 'overview', 'free'],
                        help='镜头模式（默认 play）')
    parser.add_argument('--broadcast', type=int, default=1, choices=[0, 1], help='是否启用播报 HUD（默认 1）')
    parser.add_argument('--encoder', type=str, default='auto', choices=['auto', 'x264', 'nvenc'],
                        help='CDP 模式编码器（默认 auto）')
    parser.add_argument('--workers', type=int, default=1, help='CDP 模式并行 Chrome 分片数（1..8，默认 1）')
    parser.add_argument('--bitrate', type=int, default=18_000_000, help='WebCodecs 目标码率 bps（默认 18000000）')
    parser.add_argument('--title', type=str, default='', help='自定义顶部横幅标题（可选）')
    args = parser.parse_args(argv)

    summary = render_video(
        fingering_path=args.fingering,
        race_path=args.race,
        out_path=args.out,
        resource_root=args.resource_root,
        mode=args.mode,
        audio=bool(args.audio),
        audio_only=args.audio_only,
        mux_audio_into=args.mux_audio_into,
        fps=args.fps,
        width=args.width,
        height=args.height,
        start_s=args.start_s,
        max_seconds=args.max_seconds,
        camera=args.camera,
        broadcast=bool(args.broadcast),
        encoder=args.encoder,
        workers=args.workers,
        bitrate=args.bitrate,
        title=args.title,
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
