# -*- coding: utf-8 -*-
"""参考图片上传目录与分类元数据。"""
import json
import os
import threading
import time
import urllib.parse

from .config import UI_DIR, UPLOAD_DIR
from .utils import as_text, atomic_write_text


# ---------- 参考图片自定义分类（保存在 uploads_meta.json） ----------
UPLOADS_META_FILE = UI_DIR / "uploads_meta.json"
UPLOADS_META_LOCK = threading.RLock()
DEFAULT_UPLOAD_CATEGORIES = ["人物", "姿势", "场景"]


def load_uploads_meta():
    with UPLOADS_META_LOCK:
        try:
            data = json.loads(UPLOADS_META_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        raw_cats = data.get("categories")
        if not isinstance(raw_cats, list):
            raw_cats = list(DEFAULT_UPLOAD_CATEGORIES)
        cats = list(dict.fromkeys(as_text(c).strip()[:20] for c in raw_cats if as_text(c).strip()))[:50]
        raw_pinned = data.get("pinned")
        if isinstance(raw_pinned, list):
            pinned = [x for x in dict.fromkeys(as_text(c).strip()[:20] for c in raw_pinned if as_text(c).strip()) if x in cats]
        else:
            pinned = [c for c in DEFAULT_UPLOAD_CATEGORIES if c in cats]
        raw_assign = data.get("assign") if isinstance(data.get("assign"), dict) else {}
        assign = {}
        for k, v in raw_assign.items():
            if not isinstance(v, list):
                continue
            vs = [x for x in dict.fromkeys(as_text(x).strip() for x in v if as_text(x).strip()) if x in cats]
            if vs:
                assign[as_text(k)] = vs
        raw_pose = data.get("pose") if isinstance(data.get("pose"), list) else []
        pose = []
        for x in raw_pose:
            n = os.path.basename(as_text(x).strip())
            if n and n not in pose:
                pose.append(n)
        return {"categories": cats, "pinned": pinned, "assign": assign, "pose": pose}


def save_uploads_meta(meta):
    try:
        atomic_write_text(UPLOADS_META_FILE, json.dumps(meta, ensure_ascii=False, indent=2))
    except Exception:
        pass


def list_uploads(meta=None):
    if meta is None:
        meta = load_uploads_meta()
    assign = meta["assign"]
    pose_set = set(meta.get("pose") or [])
    entries = []
    for p in UPLOAD_DIR.iterdir():
        try:
            if not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue
        entries.append((st.st_mtime, p, st))
    entries.sort(key=lambda x: x[0], reverse=True)
    items = []
    for _, p, st in entries[:1000]:
        items.append({
            "name": p.name,
            "path": str(p),
            "url": "/uploads/" + urllib.parse.quote(p.name),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "mtime_ms": int(st.st_mtime * 1000),
            "size_kb": round(st.st_size / 1024, 1),
            "cats": assign.get(p.name, []),
            "pose": p.name in pose_set,
        })
    return items


# ---------- JSON 导入：参考图 + 提示词（支持每段单独指定参考图） ----------
def upload_item(p, meta=None):
    st = p.stat()
    if meta is None:
        meta = load_uploads_meta()
    return {
        "name": p.name,
        "path": str(p),
        "url": "/uploads/" + urllib.parse.quote(p.name),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        "mtime_ms": int(st.st_mtime * 1000),
        "size_kb": round(st.st_size / 1024, 1),
        "cats": meta["assign"].get(p.name, []),
        "pose": p.name in set(meta.get("pose") or []),
    }
