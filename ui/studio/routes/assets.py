# -*- coding: utf-8 -*-
"""前端静态资源（/static/ 下的 CSS / JS）。"""
import os

from ..config import UI_DIR

STATIC_DIR = UI_DIR / "static"

CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def handle_get_static_file(handler, path, parsed, qs, body):
    """GET /static/<子路径>"""
    rel = path[len("/static/"):]
    parts = rel.split("/")
    if not rel or any((not p) or p in (".", "..") or ("\\" in p) for p in parts):
        handler.send_error(400)
        return
    root = STATIC_DIR.resolve()
    target = STATIC_DIR.joinpath(*parts).resolve()
    if not str(target).startswith(str(root) + os.sep):
        handler.send_error(400)
        return
    handler.send_file(target, CONTENT_TYPES.get(target.suffix.lower()))


GET_ROUTES = {}
POST_ROUTES = {}
GET_PREFIX_ROUTES = [
    ("/static/", handle_get_static_file),
]
