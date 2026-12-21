# -*- coding: utf-8 -*-
"""通用小工具：文本转换、原子写文件、子进程环境。"""
import os
import threading
import time
from pathlib import Path

from .config import BASE, COMFY_MODELS, OUT_DIR


def is_within_dir(target, root):
    try:
        t = Path(target).resolve()
        r = Path(root).resolve()
        return t != r and t.is_relative_to(r)
    except Exception:
        return False


def _replace_with_retry(tmp, path):
    last_err = None
    for attempt in range(4):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last_err = e
            time.sleep(0.03 * (attempt + 1))
    raise last_err


def atomic_write_text(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        _replace_with_retry(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_bytes(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        _replace_with_retry(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def build_env():
    env = os.environ.copy()
    env["TELA_MODELS"] = str(BASE / "models")
    env["TELA_CACHE"] = str(BASE / "cache")
    env["TELA_OUTPUT_DIR"] = str(OUT_DIR)
    env["COMFYUI_MODELS"] = COMFY_MODELS
    env["PATH"] = str(BASE / "bin") + os.pathsep + env.get("PATH", "")
    return env


def as_text(v):
    if isinstance(v, dict):
        v = v.get("value") or v.get("text") or ""
    return "" if v is None else str(v)
