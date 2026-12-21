# -*- coding: utf-8 -*-
"""打开本地文件夹 / 文件位置。"""
import json
import os
import subprocess
from pathlib import Path

from ..config import OUT_DIR
from ..utils import as_text, is_within_dir


def handle_post_openfolder(handler, path, parsed, qs, body):
    """POST /api/openfolder"""
    if os.name == "nt":
        os.startfile(str(OUT_DIR))
    handler.send_json({"ok": True})


def handle_post_openpath(handler, path, parsed, qs, body):
    """POST /api/openpath"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    raw = as_text(data.get("path")).strip()
    if not raw:
        handler.send_json({"error": "缺少路径参数"}, 400)
        return
    root = OUT_DIR.resolve()
    target = Path(raw).resolve()
    if not (target == root or is_within_dir(target, root)):
        handler.send_json({"error": "路径不在输出目录内"}, 400)
        return
    if not target.exists():
        handler.send_json({"error": "路径不存在：" + str(target)}, 404)
        return
    if os.name == "nt":
        if target.is_file():
            subprocess.Popen(["explorer", f"/select,{target}"])
        else:
            os.startfile(str(target))
    handler.send_json({"ok": True, "path": str(target)})


GET_ROUTES = {}
POST_ROUTES = {
    "/api/openfolder": handle_post_openfolder,
    "/api/openpath": handle_post_openpath,
}
GET_PREFIX_ROUTES = []
