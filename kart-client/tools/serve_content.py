"""Serves kart-client/Content/ at /kart-client/ and passes everything else on to a KartSim server: for playing at home
and for tests, where the server's own web address does not have the resources.

    python3 tools/serve_content.py http://127.0.0.1:8787 [--port 8788] [--lan] [--updates Builds/update/kart-client]

Without --lan only this computer can connect. The update files and the old packs can coexist.
"""
import argparse
import http.client
import os
import re
import shutil
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

CONTENT = Path(os.environ.get("KARTSIM_CONTENT") or Path(__file__).resolve().parent.parent / "Content")
PACK = re.compile(r"/kart-client/((?:tracks|karts|riders|items|items/tracks|wear|driving|rooms|sounds|solo)/[A-Za-z0-9_~-]+\.kpk|music/[A-Za-z0-9_-]+\.ogg)")
UPDATE = re.compile(r"/kart-client/(latest|files/([0-9a-f]{2})/\2[0-9a-f]{30})")
ONE_HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade", "te", "trailer", "proxy-authorization", "proxy-authenticate", "content-length", "host"}


def handler(target, updates=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def pack(self, path):
            if not path or not path.is_file():
                return self.send_error(404)
            with path.open("rb") as source:
                size = os.fstat(source.fileno()).st_size
                # The launcher resumes a .part file with a single open-ended range.
                resume = re.fullmatch(r"bytes=(\d{1,19})-", self.headers.get("Range", "")) if path.name != "latest" else None
                offset = int(resume[1]) if resume else 0
                if resume and offset >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206 if resume else 200)
                if resume:
                    self.send_header("Content-Range", f"bytes {offset}-{size - 1}/{size}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size - offset))
                self.end_headers()
                if self.command != "HEAD":
                    source.seek(offset)
                    shutil.copyfileobj(source, self.wfile)

        def forward(self):
            route = unquote(urlsplit(self.path).path)
            if route.startswith("/kart-client/"):
                update = UPDATE.fullmatch(route)
                if update and updates:
                    return self.pack(updates / update[1])
                match = PACK.fullmatch(route)
                return self.pack(CONTENT / match[1] if match else None)
            if self.headers.get("Upgrade", "").lower() == "websocket":
                return self.line()
            size = int(self.headers.get("Content-Length") or 0)
            if size > 4 << 20:
                return self.send_error(413)
            body = self.rfile.read(size) if size else None
            kind = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
            link = kind(target.hostname, target.port, timeout=30)
            try:
                link.request(self.command, self.path, body, {key: value for key, value in self.headers.items() if key.lower() not in ONE_HOP})
                answer = link.getresponse()
                data = answer.read()
            except OSError:
                return self.send_error(502)
            finally:
                link.close()
            self.send_response(answer.status)
            for key, value in answer.getheaders():
                if key.lower() not in ONE_HOP | {"server", "date"}:
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def line(self):
            """Rooms, friends and the city keep a line open: what either side says is handed on as it is."""
            self.close_connection = True
            try:
                far = socket.create_connection((target.hostname, target.port or (443 if target.scheme == "https" else 80)), 30)
                if target.scheme == "https":
                    far = ssl.create_default_context().wrap_socket(far, server_hostname=target.hostname)
            except OSError:
                return self.send_error(502)
            far.settimeout(None)
            near = self.connection
            asked = "".join(f"{key}: {value}\r\n" for key, value in self.headers.items() if key.lower() != "host")
            far.sendall(f"GET {self.path} HTTP/1.1\r\nHost: {target.netloc}\r\n{asked}\r\n".encode("latin-1"))

            def hand(source, to):
                try:
                    while part := source.recv(65536):
                        to.sendall(part)
                except OSError:
                    pass
                for end in (source, to):
                    try:
                        end.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

            back = threading.Thread(target=hand, args=(far, near), daemon=True)
            back.start()
            hand(near, far)
            back.join()
            far.close()

        do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = forward

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--lan", action="store_true")
    parser.add_argument("--updates", type=Path, default=Path(__file__).resolve().parent.parent / "Builds/update/kart-client")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("0.0.0.0" if args.lan else "127.0.0.1", args.port), handler(urlsplit(args.server), args.updates))
    print(f"http://{'<this computer>' if args.lan else '127.0.0.1'}:{args.port}  ->  {args.server}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
