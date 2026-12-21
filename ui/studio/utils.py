# -*- coding: utf-8 -*-
"""通用小工具：文本转换、原子写文件、子进程环境。"""
import os
import threading
from pathlib import Path

from .config import BASE, COMFY_MODELS, OUT_DIR


def atomic_write_text(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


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
