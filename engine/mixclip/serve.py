"""The review screen's local server.

Serves the UI folder, plus a fixed set of named media files under /media/<name> with HTTP Range support (Python's
built-in server has none, and without it the browser cannot seek inside a long video). Binds to 127.0.0.1 only.
Only the media names it was given are served: nothing else on the drive is reachable through /media/.
"""
from __future__ import annotations

import functools
import json
import mimetypes
import re
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

CHUNK = 1 << 20
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


class _Handler(SimpleHTTPRequestHandler):
    media: dict[str, Path] = {}
    api = None

    def log_message(self, fmt, *args):  # quiet: the screen polls a lot
        pass

    def send_response(self, code, message=None):
        self._code = code
        super().send_response(code, message)

    def end_headers(self):
        # screen files: the browser checks for a newer copy every time, so an update shows on the next reload
        if not self.path.startswith("/media/"):
            self.send_header("Cache-Control", "no-cache")   # screen files and each set's data: always the newest
        elif getattr(self, "_code", 200) >= 400:
            self.send_header("Cache-Control", "no-store")   # "no video yet" is never kept and handed to a player later
        super().end_headers()

    def do_HEAD(self):
        return super().do_HEAD() if self._from_the_screen("GET") else self.send_error(403)

    def do_GET(self):
        if not self._from_the_screen("GET"):   # everything, not just the API: a website can point its name at this
            return self.send_error(403)        # computer and ask for the set's video or pictures
        self.server.last_seen = time.monotonic()
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        if path == "/api/ping":                # the open screen says it's still there (see quit_when_idle)
            w = parse_qs(parts.query).get("w", [""])[0]
            if 0 < len(w) <= 64:
                with self.server.win_lock:
                    self.server.windows[w] = time.monotonic(); self.server.had_window = True
            self.send_response(204); self.end_headers(); return
        if path.startswith("/api/"):
            return self._api("GET", path)
        if path.startswith("/media/"):
            return self._media(path[len("/media/"):])
        if path.startswith("/set/"):
            file = self.api.set_file(path[len("/set/"):]) if self.api is not None and hasattr(self.api, "set_file") else None
            return self._send_file(file, path)
        if path.startswith("/logos/"):
            file = self.api.logo_file(path[len("/logos/"):]) if self.api is not None and hasattr(self.api, "logo_file") else None
            return self._send_file(file, path)
        if path.startswith("/own-fonts/"):
            file = self.api.font_file(path[len("/own-fonts/"):]) if self.api is not None and hasattr(self.api, "font_file") else None
            return self._send_file(file, path)
        return super().do_GET()

    def do_PUT(self):
        self.server.last_seen = time.monotonic()
        return self._api("PUT", unquote(urlsplit(self.path).path))

    def do_POST(self):
        self.server.last_seen = time.monotonic()
        path = unquote(urlsplit(self.path).path)
        if path == "/api/bye":                 # a window closing (or reloading): see quit_when_idle
            if not self._from_the_screen("POST"):
                return self.send_error(403)
            n = int(self.headers.get("Content-Length") or 0)
            try:
                w = json.loads(self.rfile.read(min(n, 1000)) or b"{}").get("w", "")
            except (ValueError, AttributeError):
                w = ""
            with self.server.win_lock:
                self.server.windows.pop(w, None)
            self.send_response(204); self.end_headers(); return
        return self._api("POST", path)

    def _from_the_screen(self, method: str) -> bool:
        """Only the screen itself may use the API: this machine's address, and for changes, a JSON request from our
        own page (a website open in the same browser can't send one without the browser asking us first)."""
        port = self.server.server_address[1]
        ours = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host", "") not in ours:
            return False
        if method == "GET":
            return True
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {f"http://{h}" for h in ours}:
            return False
        return self.headers.get("Content-Type", "").split(";")[0].strip() == "application/json"

    def _api(self, method: str, path: str):
        if self.api is None or not path.startswith("/api/"):
            return self.send_error(404 if method == "GET" else 405)
        if not self._from_the_screen(method):
            return self.send_error(403)
        n = int(self.headers.get("Content-Length") or 0)
        big = {("POST", "/api/voice"): 60_000_000, ("POST", "/api/logos"): 30_000_000,   # a recording or a picture, as base64
               ("PUT", "/api/review"): 30_000_000, ("POST", "/api/export"): 30_000_000}   # hundreds of captioned clips
        if n > big.get((method, path), 1_000_000):
            while n > 0 and (got := self.rfile.read(min(n, CHUNK))):   # let the page finish sending, so it hears the answer
                n -= len(got)
            return self._json(413, {"error": "that's too big to send to MixClip"})
        body = self.rfile.read(n) if n else b""
        return self._json(*self.api.handle(method, path, body))

    def _json(self, status: int, obj):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _media(self, name: str):
        if self.api is not None and hasattr(self.api, "media_path"):
            file = self.api.media_path(name)   # follows whichever set is open
        else:
            file = self.media.get(name)
        return self._send_file(file, name)

    def _send_file(self, file, name: str):
        if file is None or not file.is_file():
            return self.send_error(404)
        size = file.stat().st_size
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = _RANGE.match(rng.strip())
            if not m or (not m.group(1) and not m.group(2)):
                return self._unsatisfiable(size)
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:  # suffix range: the last N bytes
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                return self._unsatisfiable(size)
            status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with file.open("rb") as f:
            f.seek(start)
            left = length
            try:
                while left > 0:
                    buf = f.read(min(CHUNK, left))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    left -= len(buf)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                pass  # the browser moved on to another range: normal while seeking

    def _unsatisfiable(self, size: int):
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Length", "0")
        self.end_headers()


class _OnePerPort(ThreadingHTTPServer):
    """The standard server asks for SO_REUSEADDR, which on Windows lets a second server take a port that is already
    in use, silently. Ask for the port exclusively instead, so a second launch fails with an error. Elsewhere it refuses
    a second server anyway, and without it the port stays shut for half a minute after MixClip closes."""

    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows only
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(ui_dir: Path, media: dict[str, Path], port: int = 8795, api=None) -> ThreadingHTTPServer:
    handler = type("Handler", (_Handler,), {"media": {k: Path(v) for k, v in media.items()}, "api": api})
    srv = _OnePerPort(("127.0.0.1", port), functools.partial(handler, directory=str(ui_dir)))
    srv.daemon_threads = True
    srv.last_seen, srv.api = time.monotonic(), api
    srv.windows, srv.had_window, srv.win_lock = {}, False, threading.Lock()   # open screens, by the id each one pings with
    return srv


def quit_when_idle(srv: ThreadingHTTPServer, idle: float = 600, every: float = 15, grace: float = 15) -> threading.Thread:
    """For the installed app, which runs without a window of its own. Each open screen pings with its own id (every
    30 s; a hidden one at least once a minute) and says bye when it closes. Once the last one has said bye, the server
    stops after `grace` seconds without a request (a reload says bye and hello again within a moment). A screen that
    vanished without a bye counts as gone after `idle` seconds; before any screen has said hello, the server waits
    `idle` seconds too. Never while the API is busy (an export, a set getting ready, a people scan): closing the window
    mid-export lets the export finish. If the computer was asleep, the clock ran on but no window could ping: they get
    their time again."""
    def watch():
        before = time.monotonic()
        while True:
            time.sleep(every)
            gap, before = time.monotonic() - before, time.monotonic()
            if gap > every + 20:
                with srv.win_lock:
                    srv.windows = {w: before for w in srv.windows}
                srv.last_seen = before
                continue
            api = getattr(srv, "api", None)
            if api is not None and hasattr(api, "busy") and api.busy():
                continue
            now = time.monotonic()
            with srv.win_lock:
                for w in [w for w, t in srv.windows.items() if now - t >= idle]:
                    del srv.windows[w]
                live, had = bool(srv.windows), srv.had_window
            if live or now - srv.last_seen < (grace if had else idle):
                continue
            srv.shutdown()
            return
    t = threading.Thread(target=watch, daemon=True, name="quit-when-idle")
    t.start()
    return t
