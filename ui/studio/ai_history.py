# -*- coding: utf-8 -*-
"""AI 整体描述历史记录：本地 JSON 持久化（支持去重、置顶、重命名与清理）。"""
import json
import threading
import time
import uuid

from .config import UI_DIR
from .utils import as_text, atomic_write_text


GLOBAL_HISTORY_FILE = UI_DIR / "ai_global_history.json"
GLOBAL_HISTORY_LOCK = threading.RLock()
MAX_GLOBAL_HISTORY_ITEMS = 100
MAX_TEXT_CHARS = 4000
MAX_TITLE_CHARS = 80
VALID_SOURCES = ("ai", "used", "manual")


def _sort_items(items):
    items.sort(key=lambda x: (1 if x.get("pinned") else 0, float(x.get("updated_at") or 0)), reverse=True)
    return items


def _normalize_item(raw):
    if not isinstance(raw, dict):
        return None
    text = as_text(raw.get("text")).strip()[:MAX_TEXT_CHARS]
    if not text:
        return None
    item_id = as_text(raw.get("id")).strip()[:64] or ("gh_" + uuid.uuid4().hex[:10])
    title = as_text(raw.get("title")).strip()[:MAX_TITLE_CHARS]
    source = as_text(raw.get("source")).strip().lower()
    if source not in VALID_SOURCES:
        source = "manual"
    now = int(time.time())
    try:
        created_at = int(raw.get("created_at") or now)
    except (TypeError, ValueError):
        created_at = now
    try:
        updated_at = int(raw.get("updated_at") or created_at)
    except (TypeError, ValueError):
        updated_at = created_at
    return {
        "id": item_id,
        "text": text,
        "title": title,
        "source": source,
        "pinned": bool(raw.get("pinned")),
        "created_at": created_at,
        "updated_at": updated_at,
    }


def _load_unlocked():
    if not GLOBAL_HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(GLOBAL_HISTORY_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
    except Exception:
        return []
    out = []
    seen_ids = set()
    for raw in data:
        item = _normalize_item(raw)
        if not item or item["id"] in seen_ids:
            continue
        seen_ids.add(item["id"])
        out.append(item)
    return _sort_items(out)


def _save_unlocked(items):
    GLOBAL_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(GLOBAL_HISTORY_FILE, json.dumps(_sort_items(items), ensure_ascii=False, indent=2) + "\n")


def _trim_unlocked(items):
    pinned = [x for x in items if x.get("pinned")]
    unpinned = [x for x in items if not x.get("pinned")]
    return _sort_items(pinned + unpinned[:MAX_GLOBAL_HISTORY_ITEMS])


def list_global_history():
    with GLOBAL_HISTORY_LOCK:
        return _load_unlocked()


def add_global_history(text, source="manual", title=""):
    clean_text = as_text(text).strip()[:MAX_TEXT_CHARS]
    if not clean_text:
        raise ValueError("整体描述为空，无法保存到历史记录")
    clean_source = as_text(source).strip().lower()
    if clean_source not in VALID_SOURCES:
        clean_source = "manual"
    clean_title = as_text(title).strip()[:MAX_TITLE_CHARS]
    now = int(time.time())
    with GLOBAL_HISTORY_LOCK:
        items = _load_unlocked()
        existing = next((x for x in items if x["text"] == clean_text), None)
        if existing is not None:
            existing["updated_at"] = now
            if clean_title:
                existing["title"] = clean_title
            if existing["source"] == "used" and clean_source in ("ai", "manual"):
                existing["source"] = clean_source
            item = existing
        else:
            item = {
                "id": "gh_" + time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6],
                "text": clean_text,
                "title": clean_title,
                "source": clean_source,
                "pinned": False,
                "created_at": now,
                "updated_at": now,
            }
            items.insert(0, item)
        items = _trim_unlocked(items)
        _save_unlocked(items)
        return item, items


def update_global_history(item_id, pinned=None, title=None):
    target_id = as_text(item_id).strip()
    if not target_id:
        raise ValueError("缺少历史记录 ID")
    with GLOBAL_HISTORY_LOCK:
        items = _load_unlocked()
        found = next((x for x in items if x["id"] == target_id), None)
        if found is None:
            raise ValueError("未找到对应的历史记录")
        if pinned is not None:
            found["pinned"] = bool(pinned)
        if title is not None:
            found["title"] = as_text(title).strip()[:MAX_TITLE_CHARS]
        _save_unlocked(items)
        return found, items


def delete_global_history(item_id):
    target_id = as_text(item_id).strip()
    if not target_id:
        raise ValueError("缺少历史记录 ID")
    with GLOBAL_HISTORY_LOCK:
        items = _load_unlocked()
        new_items = [x for x in items if x["id"] != target_id]
        if len(new_items) == len(items):
            raise ValueError("未找到对应的历史记录")
        _save_unlocked(new_items)
        return new_items


def clear_global_history(keep_pinned=True):
    with GLOBAL_HISTORY_LOCK:
        items = _load_unlocked()
        new_items = [x for x in items if x.get("pinned")] if keep_pinned else []
        _save_unlocked(new_items)
        return new_items
