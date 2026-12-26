"""Runs an exporter page in headless Chrome against the local game resources and collects what it posts back."""
from __future__ import annotations

import mimetypes
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

from physics_scene import CLIENT, GAME, HERE, RESOURCES, WORK, run

SITE = RESOURCES / "webclone" / "site"
CHROMES = (os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           shutil.which("google-chrome"), shutil.which("chromium"),
           r"C:\Program Files\Google\Chrome\Application\chrome.exe")


def bundle(page):
    script = WORK / f"{Path(page).stem}.bundle.js"
    WORK.mkdir(exist_ok=True)
    run(["node", HERE / "export" / "build.mjs", GAME, CLIENT, HERE / "export" / page, script])
    return script


def export(page, query, expect, timeout=240):
    """The body the page posts to /out/<expect>."""
    result = {}
    session(page, bundle(page), query, expect, result.__setitem__, timeout)
    return result[expect]


def session(page, script, query, last, receive, timeout):
    """Runs the page and hands each thing it posts to receive(name, body) until it posts /out/<last>; raises with the
    page's own error text when it posts /out/error. `timeout` is the longest wait for the next thing."""
    chrome = next((path for path in CHROMES if path and Path(path).exists()), None)
    if not chrome:
        raise SystemExit("the exporter needs Google Chrome (or set CHROME to a Chromium binary)")
    events, pieces = queue.Queue(), []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            name, body = unquote(self.path.removeprefix("/out/")), self.rfile.read(int(self.headers["Content-Length"]))
            if name.startswith("piece/"):  # of one item, in order: the page waits for each answer
                pieces.append(body)
            else:
                events.put((name, b"".join([*pieces, body]) if name.startswith("item/") else body))
                pieces.clear()
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            route = unquote(urlsplit(self.path).path)
            if route == "/":
                body = b"<!doctype html><meta charset=utf-8><script type=module src=/page.js></script>"
                return self.answer(200, "text/html", body)
            path = script if route == "/page.js" else (SITE / route.lstrip("/")).resolve()
            if path != script and not (path.is_relative_to(SITE.resolve()) or path.is_relative_to((SITE / "p3553").resolve())):
                return self.answer(404, "text/plain", b"")
            if not path.is_file():
                return self.answer(404, "text/plain", b"")
            kind = "text/javascript" if path.suffix == ".js" else mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            size, asked = path.stat().st_size, re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            start, end = (int(asked[1]), min(int(asked[2] or size - 1), size - 1)) if asked else (0, size - 1)
            with path.open("rb") as source:
                source.seek(start)
                body = source.read(end - start + 1)
            self.answer(206 if asked else 200, kind, body, {"Content-Range": f"bytes {start}-{end}/{size}"} if asked else {})

        def answer(self, status, kind, body, extra=None):
            try:
                self.send_response(status)
                for key, value in {"Content-Type": kind, "Content-Length": str(len(body)), "Accept-Ranges": "bytes", **(extra or {})}.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    class Server(ThreadingHTTPServer):
        request_queue_size = 256  # a page opens many files at once
        daemon_threads = True

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="kart-export-", ignore_cleanup_errors=True) as profile:
        address = f"http://127.0.0.1:{server.server_address[1]}/?{urlencode(query)}"
        browser = subprocess.Popen([chrome, "--headless=new", f"--user-data-dir={profile}", "--no-first-run", "--no-proxy-server",
                                    "--enable-unsafe-swiftshader", address], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while True:
                try:
                    name, body = events.get(timeout=timeout)
                except queue.Empty:
                    raise RuntimeError(f"{page} said nothing for {timeout} s") from None
                if name == "error":
                    raise RuntimeError(f"{page} failed: {body.decode('utf-8', 'replace')}")
                receive(name, body)
                if name == last:
                    return
        finally:
            browser.terminate()
            try:
                browser.wait(20)
            except subprocess.TimeoutExpired:  # a busy machine
                browser.kill()
                browser.wait()
            server.shutdown()
            server.server_close()
