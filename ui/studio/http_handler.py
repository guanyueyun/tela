# -*- coding: utf-8 -*-
"""HTTP 请求处理：负责响应输出与路由分发，具体业务见 routes/ 下各模块。"""
import http.server
import json
import re
import urllib.parse
from pathlib import Path

from . import routes


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, content_type=None):
        try:
            path = Path(path).resolve()
        except Exception:
            self.send_error(404)
            return
        if not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        ctype = content_type
        if not ctype:
            ext = path.suffix.lower().lstrip(".")
            ctype = {"mp4": "video/mp4", "png": "image/png", "jpg": "image/jpeg",
                     "jpeg": "image/jpeg", "webp": "image/webp", "bmp": "image/bmp",
                     "wav": "audio/wav", "mp3": "audio/mpeg", "m4a": "audio/mp4",
                     "aac": "audio/aac", "flac": "audio/flac", "ogg": "audio/ogg"}.get(ext, "application/octet-stream")
            if ext in ("png", "jpg", "jpeg", "webp", "bmp"):
                try:
                    with open(path, "rb") as hf:
                        head = hf.read(12)
                    if head.startswith(b"\x89PNG\r\n\x1a\n"):
                        ctype = "image/png"
                    elif head.startswith(b"\xff\xd8\xff"):
                        ctype = "image/jpeg"
                    elif len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                        ctype = "image/webp"
                    elif head.startswith(b"BM"):
                        ctype = "image/bmp"
                except OSError:
                    pass
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        partial = False
        if rng and rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                a, b = m.groups()
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                elif b:
                    start = max(0, size - int(b))
                partial = True
        if start > end or start >= size:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            fn = routes.find_get(path)
            if fn is None:
                self.send_error(404)
                return
            fn(self, path, parsed, urllib.parse.parse_qs(parsed.query), b"")
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            fn = routes.find_post(path)
            if fn is None:
                self.send_error(404)
                return
            fn(self, path, parsed, qs, body)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)
