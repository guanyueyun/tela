# -*- coding: utf-8 -*-
"""历史视频自定义标题的持久化。"""
import json
import threading

from .config import TITLES_FILE
from .utils import atomic_write_text


TITLES_LOCK = threading.Lock()


def load_titles():
    try:
        data = json.loads(TITLES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_titles(data):
    try:
        atomic_write_text(TITLES_FILE, json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        pass


def set_single_title(name, title):
    with TITLES_LOCK:
        d = load_titles()
        if title:
            d[name] = title
        else:
            d.pop(name, None)
        save_titles(d)
