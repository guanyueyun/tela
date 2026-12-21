# -*- coding: utf-8 -*-
"""删除列表（回收站）的本地 JSON 持久化。"""
import json

from .config import TRASH_FILE
from .utils import as_text, atomic_write_text


def _normalize_trash_item(item):
    if not isinstance(item, dict):
        return None
    jid = as_text(item.get("id")).strip()
    if not jid:
        return None
    req = item.get("req")
    if not isinstance(req, dict):
        req = {}
    return {
        "id": jid,
        "title": as_text(item.get("title", "")).strip()[:80],
        "frames": item.get("frames", req.get("frames", 73)),
        "created": item.get("created", item.get("trash_ts", 0)),
        "trash_ts": item.get("trash_ts", item.get("created", 0)),
        "req": req,
    }


def load_trash():
    try:
        if not TRASH_FILE.is_file():
            return []
        raw = json.loads(TRASH_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return []
        items = []
        seen = set()
        for entry in raw:
            norm = _normalize_trash_item(entry)
            if norm and norm["id"] not in seen:
                seen.add(norm["id"])
                items.append(norm)
        return items
    except Exception:
        return []


def save_trash(items):
    try:
        data = list(items) if isinstance(items, list) else []
        atomic_write_text(
            TRASH_FILE,
            json.dumps(data, ensure_ascii=False, indent=2, default=str),
        )
    except Exception:
        pass
