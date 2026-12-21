# -*- coding: utf-8 -*-
"""HTTP 请求处理：负责响应输出与路由分发，具体业务见 routes/ 下各模块。"""
import http.server
import json
import re
import time
import urllib.parse
from pathlib import Path

from . import routes
from .logging_setup import get_logger


MAX_BODY_BYTES = 128 * 1024 * 1024
log = get_logger("http")
_QUIET_GET_PATHS = {"/api/job", "/api/ping", "/api/state"}
_SECRET_RE = re.compile(r'("(?:api_key|key|password|token)"\s*:\s*")[^"]*(")', re.I)


def _body_preview(body, content_type=""):
    """请求体摘要（脱敏并截断，二进制只记录大小）。"""
    if not body:
        return ""
    ctype = (content_type or "").lower()
    head = body.lstrip()[:1]
    if "json" in ctype or head in (b"{", b"["):
        text = body[:8192].decode("utf-8", "replace")
        text = _SECRET_RE.sub(r"\1***\2", text)
        text = " ".join(text.split())
        return text[:500] + ("…" if len(text) > 500 else "")
    return f"<{len(body)} bytes>"


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def send_response(self, code, message=None):
        self._resp_status = code
        super().send_response(code, message)

    def log_message(self, fmt, *args):
        pass

    def _log_access(self, method, path, query, body, start):
        ms = (time.perf_counter() - start) * 1000.0
        status = getattr(self, "_resp_status", 0) or 0
        err = getattr(self, "_last_error", "") or ""
        if path.startswith("/api/"):
            if status >= 500:
                lvl = log.error
            elif status >= 400:
                lvl = log.warning
            elif method == "GET" and path in _QUIET_GET_PATHS:
                lvl = log.debug
            else:
                lvl = log.info
            q = ("?" + query) if query else ""
            extra = ""
            if body:
                extra += " body=" + _body_preview(body, self.headers.get("Content-Type", ""))
            if err:
                extra += " error=" + " ".join(str(err).split())[:800]
            lvl("%s %s%s -> %s %.1fms%s", method, path, q, status, ms, extra)
        elif status >= 400:
            log.warning("%s %s -> %s %.1fms", method, path, status, ms)
        else:
            log.debug("%s %s -> %s %.1fms", method, path, status, ms)

    def read_json_dict(self, body):
        try:
            text = body.decode("utf-8") if body else "{}"
            data = json.loads(text or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json({"error": "请求体不是有效的 UTF-8 JSON"}, 400)
            return None
        if not isinstance(data, dict):
            self.send_json({"error": "请求体 JSON 必须为对象"}, 400)
            return None
        return data

    def send_json(self, obj, code=200):
        if code >= 400 and isinstance(obj, dict):
            self._last_error = str(obj.get("error") or "")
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
        rng = self.headers.get("Range")
        if size == 0:
            if rng:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */0")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        start, end = 0, size - 1
        partial = False
        if rng and rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                a, b = m.groups()
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                    partial = True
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
        start = time.perf_counter()
        self._resp_status = 0
        self._last_error = ""
        try:
            fn = routes.find_get(path)
            if fn is None:
                if path.startswith("/api/"):
                    self.send_json({"error": "接口不存在"}, 404)
                else:
                    self.send_error(404)
                return
            fn(self, path, parsed, urllib.parse.parse_qs(parsed.query), b"")
        except Exception as e:
            self._last_error = str(e)
            log.exception("处理 GET 异常: %s%s（客户端=%s）", path,
                          ("?" + parsed.query) if parsed.query else "", self.client_address[0])
            try:
                self.send_json({"error": str(e)}, 500)
            except Exception:
                log.exception("发送 GET 500 响应失败: %s", path)
        finally:
            self._log_access("GET", path, parsed.query, b"", start)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)
        start = time.perf_counter()
        self._resp_status = 0
        self._last_error = ""
        raw_len = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_len)
        except ValueError:
            log.warning("POST %s 无效的 Content-Length: %r", path, raw_len)
            self.send_json({"error": "无效的 Content-Length"}, 400)
            return
        if length < 0:
            log.warning("POST %s 无效的 Content-Length: %d", path, length)
            self.send_json({"error": "无效的 Content-Length"}, 400)
            return
        if length > MAX_BODY_BYTES:
            log.warning("POST %s 请求体过大: %d bytes", path, length)
            self.send_json({"error": f"请求体过大（上限 {MAX_BODY_BYTES // (1024 * 1024)} MB）"}, 413)
            return
        body = self.rfile.read(length) if length else b""
        try:
            fn = routes.find_post(path)
            if fn is None:
                if path.startswith("/api/"):
                    self.send_json({"error": "接口不存在"}, 404)
                else:
                    self.send_error(404)
                return
            fn(self, path, parsed, qs, body)
        except Exception as e:
            self._last_error = str(e)
            log.exception("处理 POST 异常: %s（客户端=%s 请求体=%s）", path,
                          self.client_address[0], _body_preview(body, self.headers.get("Content-Type", "")))
            try:
                self.send_json({"error": str(e)}, 500)
            except Exception:
                log.exception("发送 POST 500 响应失败: %s", path)
        finally:
            self._log_access("POST", path, parsed.query, body, start)
