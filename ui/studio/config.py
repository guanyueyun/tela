# -*- coding: utf-8 -*-
"""路径、模型参数与全局常量。"""
import os
import shutil
from pathlib import Path


BASE = Path(__file__).resolve().parent.parent.parent
UI_DIR = BASE / "ui"
OUT_DIR = BASE / "output"
UPLOAD_DIR = UI_DIR / "uploads"
VOICE_DIR = UI_DIR / "voice_refs"
JOB_DIR = UI_DIR / "jobs"
TELA = BASE / "bin" / "tela.exe"
FFMPEG = BASE / "bin" / "ffmpeg.exe"
FFPROBE = BASE / "bin" / "ffprobe.exe"
COMFY_MODELS = r"E:\code\AI\comfyui\ComfyUI-aki-v3\ComfyUI\models"
DEFAULT_PHOTO = OUT_DIR / "ref_person.jpg"
WINDOW_THRESHOLD = 141
WINDOW_FRAMES = 124
WINDOW_OVERLAP = 22
WINDOW_STRIDE = 102
EXTEND_SPAN = 39
EXTEND_STEP = 51
MAX_FRAMES = 651
MAX_CHAIN = 20
SEG_DIR = OUT_DIR / "segments"
TITLES_FILE = OUT_DIR / ".titles.json"
TRASH_FILE = UI_DIR / "trash.json"
POSELIB_DIR = Path(os.environ.get("TELA_POSELIB_DIR", r"D:\AI\姿态库"))
VOICE_SEP_DIR = Path(os.environ.get("TELA_VOICE_SEP_DIR") or (BASE / "cache" / "voice_sep"))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
GPU_LOG_DIR = BASE / "cache" / "gpu"
LOG_DIR = BASE / "cache" / "logs"
JOB_LOG_DIR = LOG_DIR / "jobs"
GPU_SAMPLE_INTERVAL = 2.0
GPU_SMI = shutil.which("nvidia-smi") or "nvidia-smi"
GPU_QUERY = (
    "utilization.gpu,utilization.memory,memory.used,memory.total,power.draw,"
    "temperature.gpu,pcie.link.gen.current,pcie.link.width.current,clocks.current.sm"
)
GPU_CSV_HEADER = [
    "elapsed_s", "phase", "tela", "util_gpu_pct", "util_mem_pct",
    "mem_used_mb", "mem_total_mb", "power_w", "temp_c",
    "pcie_gen", "pcie_width", "sm_mhz",
]


for d in (OUT_DIR, UPLOAD_DIR, VOICE_DIR, JOB_DIR, GPU_LOG_DIR, LOG_DIR, JOB_LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)
