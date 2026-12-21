# -*- coding: utf-8 -*-
"""tela doctor 环境检测（带缓存）。"""
import json
import subprocess
import threading

from .config import NO_WINDOW, TELA
from .utils import build_env


DOCTOR_CACHE = None
DOCTOR_LOCK = threading.Lock()


def get_doctor():
    global DOCTOR_CACHE
    with DOCTOR_LOCK:
        if DOCTOR_CACHE is not None:
            return DOCTOR_CACHE
    try:
        p = subprocess.run([str(TELA), "doctor", "--json"], capture_output=True, timeout=60, env=build_env(), creationflags=NO_WINDOW)
        data = json.loads(p.stdout.decode("utf-8", errors="replace"))
        gpu = data.get("gpu", {})
        media = data.get("media", {})
        models = data.get("models", {})
        res = {
            "gpu": gpu.get("name", "?"),
            "cc": gpu.get("cc"),
            "vram_total_mb": gpu.get("vram_total_mb"),
            "vram_free_mb": gpu.get("vram_free_mb"),
            "ffmpeg": bool(media.get("ffmpeg")),
            "checkpoints": [c.get("name") for c in models.get("checkpoints", [])],
            "version": data.get("version", ""),
        }
        with DOCTOR_LOCK:
            DOCTOR_CACHE = res
        return res
    except Exception as e:
        return {"error": str(e)}
