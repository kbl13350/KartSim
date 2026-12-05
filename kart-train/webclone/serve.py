#!/usr/bin/env python3
"""Serve the mirrored kartweb.app locally.

  python webclone/serve.py                 # offline: static files + mocks from api/
  python webclone/serve.py --online        # proxy /api and /multiplayer to the live site
  python webclone/serve.py --port 8787

Offline mode answers read-only GETs from webclone/api/*.json and returns 501 for
things that need a real backend (rooms, websockets, purchases).
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import posixpath
import urllib.error
import urllib.parse
import urllib.request
import appearance
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(ROOT, "site")
API_DUMP = os.path.join(ROOT, "api")
UPSTREAM = "https://kartweb.app"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

ONLINE = False


def offline_driver_name():
    try:
        return appearance.load().get("driverName") or appearance.DEFAULT_DRIVER_NAME
    except (OSError, ValueError):
        return appearance.DEFAULT_DRIVER_NAME


def offline_mock_payload(path, raw, api_dump=API_DUMP):
    """Local identity and cosmetic ownership; never changes the online account."""
    try:
        payload = json.loads(raw)
        if path == "/api/inventory":
            payload = appearance.unlock_inventory(payload, api_dump)
        with open(os.path.join(api_dump, "api_account.json"), encoding="utf-8") as account_file:
            nickname = json.load(account_file).get("account", {}).get("nickname")
        driver_name = offline_driver_name()

        def visit(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in {"nickname", "displayName"} and nickname and child == nickname:
                        value[key] = driver_name
                    else:
                        visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(payload)
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")
    except (OSError, ValueError, AttributeError):
        return raw


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "KartSimClone/1.0"

    def log_message(self, fmt, *args):  # quieter
        if os.environ.get("CLONE_VERBOSE"):
            print("  " + fmt % args)

    # ---------- helpers ----------
    def _send(self, status, body: bytes, ctype="application/octet-stream", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _static(self, path: str):
        path = urllib.parse.unquote(path.split("?")[0])
        if path == "/":
            path = "/index.html"
        rel = posixpath.normpath(path).lstrip("/")
        if rel.startswith(".."):
            return self._json(403, {"error": "forbidden"})
        full = os.path.join(SITE, rel.replace("/", os.sep))
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        if not os.path.isfile(full):
            # SPA fallback
            idx = os.path.join(SITE, "index.html")
            if os.path.isfile(idx) and not os.path.splitext(path)[1]:
                return self._send(200, open(idx, "rb").read(), "text/html; charset=utf-8")
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith(".js"):
            ctype = "text/javascript; charset=utf-8"
        if full.endswith(".wasm"):
            ctype = "application/wasm"
        size = os.path.getsize(full)
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            start_s, _, end_s = rng[6:].partition("-")
            start = int(start_s or 0)
            end = int(end_s) if end_s else size - 1
            end = min(end, size - 1)
            with open(full, "rb") as f:
                f.seek(start)
                data = f.read(end - start + 1)
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
            self.send_header("Cross-Origin-Resource-Policy", "cross-origin")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
            return
        self._send(200, open(full, "rb").read(), ctype, {"Accept-Ranges": "bytes"})

    def _proxy(self, body: bytes | None = None):
        url = UPSTREAM + self.path
        headers = {
            "User-Agent": UA, "Referer": UPSTREAM + "/", "Origin": UPSTREAM,
            "Accept": self.headers.get("Accept", "*/*"),
        }
        if self.headers.get("Authorization"):
            headers["Authorization"] = self.headers["Authorization"]
        if self.headers.get("Content-Type"):
            headers["Content-Type"] = self.headers["Content-Type"]
        req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=120) as r:
                data = r.read()
                self.send_response(r.status)
                self.send_header("Content-Type", r.headers.get("Content-Type", "application/octet-stream"))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
        except urllib.error.HTTPError as e:
            data = e.read()
            self._send(e.code, data, e.headers.get("Content-Type", "application/json"))
        except Exception as e:  # noqa: BLE001
            self._json(502, {"error": "UPSTREAM_FAILED", "detail": str(e)[:200]})

    def _mock(self, path: str, query: str):
        base = path.strip("/").replace("/", "_")
        cand = os.path.join(API_DUMP, base + ".json")
        if os.path.isfile(cand):
            with open(cand, "rb") as source:
                raw = source.read()
            raw = offline_mock_payload(path, raw)
            return self._send(200, raw, "application/json; charset=utf-8")
        # 离线模式：未抓到的读接口给空对象，避免把启动流程卡死
        if os.environ.get("CLONE_VERBOSE"):
            print(f"  [mock] {path} -> {{}}")
        return self._json(200, {})


    def _offline_post(self, path: str, body: bytes):
        """离线登录与写操作的桩，让客户端能走到车库/单人局。"""
        if path.endswith("/multiplayer/auth/login") or path.endswith("/multiplayer/auth/register"):
            try:
                payload = json.loads(body or b"{}")
            except Exception:  # noqa: BLE001
                payload = {}
            name = str(payload.get("username") or "offline")
            return self._json(200, {
                "account": {"username": name, "nickname": offline_driver_name(), "admin": False},
                # 客户端校验 /^[A-Za-z0-9_-]{43}$/，必须正好 43 位
                "token": "offline_" + "0" * 35,
            })
        if path.endswith("/multiplayer/auth/logout"):
            return self._json(200, {})
        if os.environ.get("CLONE_VERBOSE"):
            print(f"  [mock] POST {path} -> {{}}")
        return self._json(200, {})

    # ---------- methods ----------
    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith(("/api/", "/multiplayer/", "/__p3553/")):
            if ONLINE:
                return self._proxy()
            if path.startswith("/__p3553/"):
                name = path.rstrip("/").rsplit("/", 1)[-1]
                cand = os.path.join(SITE, "__p3553", name)
                if os.path.isfile(cand):
                    return self._send(200, open(cand, "rb").read(), "application/octet-stream")
                if name == "resources":
                    p = os.path.join(ROOT, "probe2", "___p3553_resources.json")
                    if os.path.isfile(p):
                        return self._send(200, open(p, "rb").read(), "application/octet-stream")
                return self._json(404, {"error": "NO_SUCH_INDEX", "path": path})
            return self._mock(path, self.path)
        m = getattr(self, "_static")
        m(path)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        path = self.path.split("?")[0]
        if path.startswith(("/api/", "/multiplayer/")):
            if ONLINE:
                return self._proxy(body)
            return self._offline_post(path, body)
        return self._json(404, {"error": "not found"})

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()


def main():
    global ONLINE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--online", action="store_true", help="proxy api/websocket to live site")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    ONLINE = a.online
    print(f"serving {SITE}")
    print(f"mode: {'ONLINE PROXY -> ' + UPSTREAM if ONLINE else 'OFFLINE (mocks from api/)'}")
    print(f"open http://{a.host}:{a.port}/")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    import urllib.parse  # noqa: F401
    main()
