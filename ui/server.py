# -*- coding: utf-8 -*-
"""Tela Studio - local web GUI for sfumato tela (stdlib only)."""
import csv
import hashlib
import http.server
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from pathlib import Path

BASE = Path(r"d:\tela")
UI_DIR = BASE / "ui"
OUT_DIR = BASE / "output"
UPLOAD_DIR = UI_DIR / "uploads"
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
TITLES_LOCK = threading.Lock()
POSELIB_DIR = Path(os.environ.get("TELA_POSELIB_DIR", r"D:\AI\姿态库"))
POSELIB_CACHE = {"mtime": None, "items": []}
POSELIB_LOCK = threading.Lock()
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
GPU_LOG_DIR = BASE / "cache" / "gpu"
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


def load_titles():
    try:
        data = json.loads(TITLES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _atomic_write_text(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def save_titles(data):
    try:
        _atomic_write_text(TITLES_FILE, json.dumps(data, ensure_ascii=False, indent=2))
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

for d in (OUT_DIR, UPLOAD_DIR, JOB_DIR, GPU_LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)

PROMPTS_FILE = UI_DIR / "prompts.json"
PROMPTS_LOCK = threading.Lock()


def _ref_text(scene):
    if scene == "beach":
        where = "stands barefoot on wet sand at the edge of the sea, gentle waves washing in behind him under a warm golden-hour sky"
        amb = "Waves crash softly on the shore, seagulls call in the distance, and wind brushes across the microphone."
        summary = "[reference generation] A live seaside performance clip of <Subject 1> singing on a beach at golden hour while ocean waves roll behind him."
        lines = ["海风很舒服，这首歌送给你们。", "夕阳快落山了，我们一起唱吧。", "谢谢你们，下次再见。"]
        shot = "Medium shot at 35mm handheld documentary framing"
    else:
        where = "stands center stage in a dark arena, blue and violet light bars glowing behind him"
        amb = "Low crowd cheers and soft stage ambience fill the room, distant applause with subtle arena reverb."
        summary = "[reference generation] A live concert clip of <Subject 1> performing on stage, singing into a handheld black microphone under dark stage lighting with blue and purple beams."
        lines = ["谢谢大家今天来到这里，这首歌送给你们。", "让我们一起把今晚唱到最后。", "谢谢你们，下次再见。"]
        shot = "Medium shot at 35mm documentary framing"
    defs = '<Subject 1>: The male singer from <Picture 1>, keeping his exact face, eyes, eyebrows, nose, lips, skin tone, short black hair, white printed T-shirt with "Evolution" lettering, white pants, white wristband glove on his right hand, and in-ear monitor.'
    ret = "<Subject 1> (throughout [Shot 1]): face, identity, hairstyle, white T-shirt, white pants, wristband and microphone — fully_preserved from <Picture 1>."
    def seg(say):
        return (f"subject_definitions:\n{defs}\n\nsummary:\n{summary}\n\nretention_analysis:\n{ret}\n\n"
                f"detailed_description:\n[Shot 1] {shot}, <Subject 1> {where}. He holds the black microphone close to his mouth, "
                f"sways his shoulders lightly to the rhythm, and sings warmly into the mic: <d>[Chinese] {say}</d> {amb}\n\n"
                f"non_diegetic_music: N/A")
    return "\n ||\n".join(seg(x) for x in lines)


def _plain_text(scene):
    if scene == "beach":
        return ("A male singer in a white printed T-shirt and white pants stands on a beach at golden hour, holding a black microphone "
                "and singing warmly to the camera. Handheld 35mm documentary framing, gentle ocean waves behind him, sea breeze in his hair, "
                "soft warm sunset light. Ambient sound of waves, seagulls and wind.")
    return ("A male singer in a white printed T-shirt and white pants performs on a dark concert stage under blue and purple light beams, "
            "holding a black microphone and singing to the camera. Handheld 35mm documentary framing, subtle crowd ambience and reverb.")


def _ref_duo_text():
    defs = ("<Subject 1>: The first person from <Picture 1>, keeping exact face, hairstyle and outfit.\n"
            "<Subject 2>: The second person from <Picture 2>, keeping exact face, hairstyle and outfit.")
    summary = "[reference generation] A live seaside performance clip of <Subject 1> and <Subject 2> singing together on a beach at golden hour while ocean waves roll behind them."
    ret = ("<Subject 1> (throughout [Shot 1]): face, identity, hairstyle and outfit — fully_preserved from <Picture 1>.\n"
           "<Subject 2> (throughout [Shot 1]): face, identity, hairstyle and outfit — fully_preserved from <Picture 2>.")
    lines = ["海风很舒服，这首歌送给你们。", "夕阳快落山了，我们一起唱吧。", "谢谢你们，下次再见。"]
    def seg(say):
        return (f"subject_definitions:\n{defs}\n\nsummary:\n{summary}\n\nretention_analysis:\n{ret}\n\n"
                f"detailed_description:\n[Shot 1] Medium shot at 35mm handheld documentary framing, <Subject 1> and <Subject 2> "
                f"stand side by side on wet sand at the edge of the sea, gentle waves washing in behind them under a warm golden-hour sky, "
                f"sea breeze ruffling their hair. They hold black microphones close to their mouths, glance at each other with a smile, "
                f"sway lightly to the rhythm and sing warmly together: <d>[Chinese] {say}</d> "
                f"Waves crash softly on the shore, seagulls call in the distance, and wind brushes across the microphones.\n\n"
                f"non_diegetic_music: N/A")
    return "\n ||\n".join(seg(x) for x in lines)


def _default_prompts():
    return [
        {"id": "builtin_ref_beach", "name": "海边唱歌（人物参考）", "mode": "ref", "text": _ref_text("beach")},
        {"id": "builtin_ref_stage", "name": "舞台唱歌（人物参考）", "mode": "ref", "text": _ref_text("stage")},
        {"id": "builtin_ref_duo", "name": "双人合唱（多人物参考）", "mode": "ref", "text": _ref_duo_text()},
        {"id": "builtin_i2v_beach", "name": "海边唱歌（首帧图生视频）", "mode": "i2v", "text": _plain_text("beach")},
        {"id": "builtin_t2v_stage", "name": "舞台唱歌（文生视频）", "mode": "t2v", "text": _plain_text("stage")},
    ]


def load_prompts():
    if not PROMPTS_FILE.exists():
        items = _default_prompts()
        save_prompts(items)
        return items
    try:
        data = json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            data = _default_prompts()
        if not any(p.get("id") == "builtin_ref_duo" for p in data):
            data.append({"id": "builtin_ref_duo", "name": "双人合唱（多人物参考）", "mode": "ref", "text": _ref_duo_text()})
            save_prompts(data)
        return data
    except Exception:
        return _default_prompts()


def save_prompts(items):
    _atomic_write_text(PROMPTS_FILE, json.dumps(items, ensure_ascii=False, indent=2))


def build_env():
    env = os.environ.copy()
    env["TELA_MODELS"] = str(BASE / "models")
    env["TELA_CACHE"] = str(BASE / "cache")
    env["TELA_OUTPUT_DIR"] = str(OUT_DIR)
    env["COMFYUI_MODELS"] = COMFY_MODELS
    env["PATH"] = str(BASE / "bin") + os.pathsep + env.get("PATH", "")
    return env


class Job:
    def __init__(self, req):
        raw_rid = os.path.basename(as_text(req.get("resume_id") or "").strip())
        if raw_rid and raw_rid not in (".", "..") and "/" not in raw_rid and "\\" not in raw_rid:
            self.id = raw_rid
        else:
            self.id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        try:
            self.resume_from = max(1, int(req.get("resume_from") or 1))
        except (TypeError, ValueError):
            self.resume_from = 1
        self.req = req
        self.status = "starting"
        self.phase = "准备中"
        self.log = []
        self.lock = threading.Lock()
        self.proc = None
        self.started = time.time()
        self.created = self.started
        self.ended = None
        self.out = ""
        self.out_name = ""
        try:
            raw_frames = int(req.get("frames", 73))
        except (TypeError, ValueError):
            raw_frames = 73
        self.frames = max(5, min(MAX_FRAMES, raw_frames))
        self.cancelled = False
        try:
            self.seg_total = max(1, min(MAX_CHAIN, int(req.get("chain", 1) or 1)))
        except (TypeError, ValueError):
            self.seg_total = 1
        m = req.get("merge", True)
        if isinstance(m, str):
            m = m.strip().lower() not in ("0", "false", "off", "no", "")
        self.merge = bool(m)
        c = req.get("chain_continue", False)
        if isinstance(c, str):
            c = c.strip().lower() in ("1", "true", "on", "yes")
        self.chain_continue = bool(c)
        self.title = as_text(req.get("title", "")).strip()[:80]
        self.outputs = []
        self.seg_index = 0
        self.local_percent = 0.0
        self.windows = 1
        self.steps = 0
        self.units_done = 0
        self.units_total = 0
        self.percent = 0.0
        self.stats = ""
        self.error = ""
        self.thread = None
        self.gpu_samples = []
        self.gpu_log = ""
        self.gpu_summary = None
        self._gpu_file = None

    def add_log(self, line):
        line = line.rstrip("\r\n")
        if not line:
            return
        with self.lock:
            self.log.append(line)
            if len(self.log) > 3000:
                self.log = self.log[-2000:]
        self.parse(line)

    def seg_prefix(self):
        return f"第 {self.seg_index}/{self.seg_total} 段 · " if self.seg_total > 1 else ""

    def set_progress(self, local, phase=None):
        self.local_percent = max(self.local_percent, min(99.0, local))
        if phase is not None:
            self.phase = phase
        if self.seg_total > 1:
            base = (max(1, self.seg_index) - 1) / self.seg_total * 100.0
            self.percent = min(99.0, base + self.local_percent / self.seg_total)
        else:
            self.percent = self.local_percent

    def parse(self, line):
        pref = self.seg_prefix()
        m = re.search(r"window_step phase=(\w+) window=(\d+)/(\d+) step=(\d+)/(\d+)", line)
        if m:
            _, wi, wn, st, sn = m.groups()
            wn, sn = int(wn), int(sn)
            self.windows = wn
            self.steps = sn
            self.units_total = wn * sn
            self.units_done += 1
            self.set_progress(100.0 * self.units_done / max(1, self.units_total),
                              f"{pref}采样中 · 窗口 {wi}/{wn} · 第 {st}/{sn} 步")
            if not self.cancelled:
                self.status = "running"
            return
        m = re.search(r"window_step phase=joint step=(\d+)/(\d+) windows=(\d+)", line)
        if m:
            st, sn, wn = map(int, m.groups())
            self.windows = wn
            self.steps = sn
            self.units_total = wn * sn
            self.units_done += wn
            self.set_progress(100.0 * self.units_done / max(1, self.units_total),
                              f"{pref}融合中 · 第 {st}/{sn} 步 · {wn} 窗口")
            if not self.cancelled:
                self.status = "running"
            return
        if "ready in" in line:
            self.set_progress(5.0, f"{pref}模型已加载，开始采样…")
            if not self.cancelled:
                self.status = "running"
        elif "text_encoder prefix" in line or "text_w4a8" in line:
            self.phase = f"{pref}编码提示词…"
        elif "video_vae loaded" in line or "decode video_vae" in line:
            self.set_progress(94.0, f"{pref}解码视频/音频…")
        elif line.startswith("stages ") or line.startswith("render · render"):
            self.stats = line
            self.set_progress(98.0)
        elif "context_window mode=" in line:
            m = re.search(r"windows=(\d+).*seq_steps=(\d+)/(\d+)", line)
            if m:
                self.windows = int(m.group(1))
                self.steps = int(m.group(3))
                self.units_total = self.windows * self.steps
            self.phase = f"{pref}初始化上下文窗口…"
        if line.lower().startswith("error") or "out of memory" in line.lower() or "failed" in line.lower():
            self.error = line

    def view(self):
        req = self.req
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "mode": req.get("mode", "ref"),
            "frames": self.frames,
            "chain": self.seg_total,
            "merge": self.merge,
            "chain_continue": self.chain_continue,
            "prompt": as_text(req.get("prompt", "")),
            "segment_prompts": [as_text(s) for s in (req.get("segment_prompts") or [])],
            "photos": [as_text(p) for p in (req.get("photos") or []) if p],
            "segment_photos": [
                [as_text(p) for p in seg if as_text(p).strip()]
                for seg in (req.get("segment_photos") or []) if isinstance(seg, list)
            ],
            "extend_source": as_text(req.get("extend_source") or ""),
            "resume_from": self.resume_from,
            "created": self.created,
        }

    def snapshot(self):
        with self.lock:
            return {
                "id": self.id,
                "status": self.status,
                "phase": self.phase,
                "percent": round(self.percent, 1),
                "frames": self.frames,
                "seg_index": self.seg_index,
                "seg_total": self.seg_total,
                "resume_from": self.resume_from,
                "windows": self.windows,
                "steps": self.steps,
                "units_done": self.units_done,
                "units_total": self.units_total,
                "started": self.started,
                "ended": self.ended,
                "elapsed": round((self.ended or time.time()) - self.started, 1),
                "out": self.out,
                "out_name": self.out_name,
                "outputs": list(self.outputs),
                "merge": self.merge,
                "chain_continue": self.chain_continue,
                "stats": self.stats,
                "error": self.error,
                "gpu_log": self.gpu_log,
                "gpu_summary": self.gpu_summary,
                "log": self.log[-400:],
                "req": {k: v for k, v in self.req.items() if k not in ("prompt", "segment_prompts")},
            }


CURRENT = None
LAST_FINISHED = None
QUEUE = []
TRASH = []
MERGING_CHAINS = set()
CURRENT_LOCK = threading.Lock()
DOCTOR_CACHE = None


def current_state_snapshot():
    with CURRENT_LOCK:
        cur = CURRENT if CURRENT else LAST_FINISHED
        snap = cur.snapshot() if cur else None
        qv = [q.view() for q in QUEUE]
        tv = [trash_view(t) for t in TRASH]
    return snap, qv, tv


def as_text(v):
    if isinstance(v, dict):
        v = v.get("value") or v.get("text") or ""
    return "" if v is None else str(v)


def build_cmd(req, job_id, prompt_text=None, out_file=None, extend_src=None, prompt_tag="", extend_span=None, frames_override=None, photos_override=None):
    mode = req.get("mode", "ref")
    try:
        frames = int(frames_override if frames_override is not None else req.get("frames", 73))
    except (TypeError, ValueError):
        frames = 73
    frames = max(5, min(MAX_FRAMES, frames))
    try:
        seed = int(req.get("seed", 1489))
    except (TypeError, ValueError):
        seed = 1489
    size = (req.get("size") or "0.92mp").strip()
    audio = req.get("audio", "generate")
    if photos_override:
        photos = [p for p in photos_override if p]
    else:
        photos = [p for p in (req.get("photos") or []) if p]
        if not photos and req.get("photo"):
            photos = [req["photo"]]
    photo = photos[0] if photos else ""
    prompt_file = JOB_DIR / f"{job_id}{prompt_tag}.txt"
    prompt_file.write_text(as_text(req.get("prompt", "")) if prompt_text is None else as_text(prompt_text), encoding="utf-8")
    if out_file is None:
        out_file = OUT_DIR / f"render_{job_id}.mp4"
    out_file = Path(out_file)
    out_name = out_file.name

    quant = ["--quant", "dit=w4a8", "--quant", "text=w4a8", "--quant", "vae-video-dec=int8"]
    common = quant + ["--cfg", "1.0", "--seed", str(seed), "--spark", "on", "--vram-budget", "8gb"]

    if mode == "ref":
        if not photos:
            raise ValueError("请先选择人物参考照片（可多选）")
        if len(photos) > 8:
            raise ValueError("最多支持 8 张人物参考照片")
        cmd = [
            str(TELA), "render",
            "--checkpoint", "minimax-h3-ref2va-int4.safetensors",
            "--lora", "pika_h3_flex_ref2va_v1_bf16.safetensors:1.0:branch",
            "--sampler", "lcm",
            "--knots", "1.0,0.972973,0.923077,0.8,0.571429,0.333333,0.0",
        ] + common
        for p in photos:
            cmd += ["--ref", f"{p}:0.92mp"]
    else:
        cmd = [
            str(TELA), "render",
            "--checkpoint", "minimax-h3-fl2va-int4.safetensors",
            "--lora", "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors:1.0:branch",
            "--sampler", "euler", "--steps", "8", "--shift", "6/3",
        ] + common
        if mode == "i2v":
            if not extend_src:
                if not photo:
                    raise ValueError("请先选择首帧图片")
                cmd += ["--first-frame", photo]
        else:
            audio = req.get("audio", "generate")

    cmd += ["--audio", audio, "--size", size, "--frames", str(frames)]
    if extend_src:
        cmd += ["--extend", f"{extend_src}:{EXTEND_SPAN if extend_span is None else extend_span}"]
    if frames > WINDOW_THRESHOLD:
        cmd += [
            "--window-frames", str(WINDOW_FRAMES),
            "--window-overlap", str(WINDOW_OVERLAP),
            "--window-blend", "warmup:4:5",
            "--window-rope", "local",
        ]
    cmd += ["--prompt", "@" + str(prompt_file), "-o", str(out_file)]
    return cmd, out_file, out_name


def _gpu_number(text):
    try:
        return round(float(text), 2)
    except (TypeError, ValueError):
        return None


def _gpu_int(text):
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def sample_gpu_once():
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        p = subprocess.run(
            [GPU_SMI, "--query-gpu=" + GPU_QUERY, "--format=csv,noheader,nounits"],
            capture_output=True, timeout=5, creationflags=flags,
        )
        lines = p.stdout.decode("utf-8", errors="replace").strip().splitlines()
        if p.returncode != 0 or not lines:
            return None
        parts = [x.strip() for x in lines[0].split(",")]
        if len(parts) < 9:
            return None
        return {
            "util_gpu": _gpu_number(parts[0]),
            "util_mem": _gpu_number(parts[1]),
            "mem_used": _gpu_number(parts[2]),
            "mem_total": _gpu_number(parts[3]),
            "power": _gpu_number(parts[4]),
            "temp": _gpu_number(parts[5]),
            "pcie_gen": _gpu_int(parts[6]),
            "pcie_width": _gpu_int(parts[7]),
            "sm_mhz": _gpu_number(parts[8]),
        }
    except Exception:
        return None


def start_gpu_monitor(job):
    stop = threading.Event()
    log_path = GPU_LOG_DIR / f"{job.id}.csv"
    job.gpu_log = str(log_path)
    writer = None
    try:
        f = open(log_path, "w", newline="", encoding="utf-8")
        writer = csv.writer(f)
        writer.writerow(GPU_CSV_HEADER)
        f.flush()
        job._gpu_file = f
    except OSError:
        job._gpu_file = None
    t0 = time.time()

    def loop():
        while True:
            s = sample_gpu_once()
            if s is not None:
                row = [
                    round(time.time() - t0, 2), job.phase,
                    1 if job.proc is not None else 0,
                    s["util_gpu"], s["util_mem"], s["mem_used"], s["mem_total"],
                    s["power"], s["temp"], s["pcie_gen"], s["pcie_width"], s["sm_mhz"],
                ]
                with job.lock:
                    job.gpu_samples.append(row)
                    if len(job.gpu_samples) > 20000:
                        job.gpu_samples = job.gpu_samples[-10000:]
                if writer is not None:
                    try:
                        writer.writerow(row)
                        job._gpu_file.flush()
                    except OSError:
                        pass
            if stop.wait(GPU_SAMPLE_INTERVAL):
                break

    job._gpu_thread = threading.Thread(target=loop, daemon=True)
    job._gpu_thread.start()
    return stop


def stop_gpu_monitor(job, stop):
    stop.set()
    th = getattr(job, "_gpu_thread", None)
    if th is not None:
        th.join(timeout=8)
    try:
        if job._gpu_file is not None:
            job._gpu_file.close()
    except OSError:
        pass
    job._gpu_file = None
    with job.lock:
        rows = list(job.gpu_samples)
    if not rows:
        job.gpu_summary = None
        return
    utils = [r[3] for r in rows if r[3] is not None]
    utils_tela = [r[3] for r in rows if r[3] is not None and r[2]]
    mems = [r[5] for r in rows if r[5] is not None]
    totals = [r[6] for r in rows if r[6] is not None]
    links = {}
    for r in rows:
        if r[9] is not None and r[10] is not None:
            k = f"Gen{int(r[9])} x{int(r[10])}"
            links[k] = links.get(k, 0) + 1
    summary = {
        "samples": len(rows),
        "duration_s": rows[-1][0],
        "tela_samples": sum(1 for r in rows if r[2]),
        "util_avg": round(sum(utils) / len(utils), 1) if utils else None,
        "util_avg_tela": round(sum(utils_tela) / len(utils_tela), 1) if utils_tela else None,
        "util_max": max(utils) if utils else None,
        "mem_used_max_mb": max(mems) if mems else None,
        "mem_total_mb": max(totals) if totals else None,
        "pcie": links,
        "log": job.gpu_log,
    }
    job.gpu_summary = summary
    parts = [
        f"[GPU 监控] 采样 {summary['samples']} 次 / {summary['duration_s']:.0f} 秒",
        f"GPU 平均 {summary['util_avg']}% / 峰值 {summary['util_max']}%",
    ]
    if summary["util_avg_tela"] is not None:
        parts.append(f"tela 运行期间平均 {summary['util_avg_tela']}%")
    if summary["mem_used_max_mb"] is not None:
        parts.append(f"显存峰值 {summary['mem_used_max_mb']:.0f}/{summary['mem_total_mb']:.0f} MB")
    if links:
        parts.append("PCIe " + "、".join(f"{k}×{v}" for k, v in links.items()))
    parts.append(f"记录: {job.gpu_log}")
    job.add_log(" · ".join(parts))


def _run_tela(job, cmd):
    if job.cancelled:
        return -1
    job.add_log("$ " + " ".join(cmd))
    creationflags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd, cwd=str(BASE), env=build_env(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )
    job.proc = proc
    try:
        for raw in iter(proc.stdout.readline, b""):
            job.add_log(raw.decode("utf-8", errors="replace"))
        return proc.wait()
    finally:
        job.proc = None


def probe_media_info(path):
    duration, has_audio, width, height = 0.0, False, 0, 0
    try:
        p = subprocess.run(
            [str(FFPROBE), "-v", "error",
             "-show_entries", "format=duration:stream=codec_type,width,height",
             "-of", "json", str(path)],
            capture_output=True, timeout=60, env=build_env(), creationflags=NO_WINDOW,
        )
        data = json.loads(p.stdout.decode("utf-8", errors="replace") or "{}")
        duration = float((data.get("format") or {}).get("duration") or 0)
        for s in (data.get("streams") or []):
            ct = s.get("codec_type")
            if ct == "audio":
                has_audio = True
            elif ct == "video" and not width:
                width = int(s.get("width") or 0)
                height = int(s.get("height") or 0)
    except Exception:
        pass
    return duration, has_audio, width, height


def probe_media(path):
    duration, has_audio, _, _ = probe_media_info(path)
    return duration, has_audio


def seg_url(job_id, fname):
    return "/segments/" + urllib.parse.quote(job_id) + "/" + urllib.parse.quote(fname)


_FRAMES_CACHE = {}


def video_frame_count(path):
    try:
        p = Path(path).resolve()
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        if key in _FRAMES_CACHE:
            return _FRAMES_CACHE[key]
        res = subprocess.run(
            [str(FFPROBE), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(p)],
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
        )
        n = int((res.stdout or "").strip().splitlines()[0])
        if n <= 0:
            raise ValueError
        _FRAMES_CACHE[key] = n
        return n
    except Exception:
        d, _ = probe_media(path)
        return int(round(d * 24))


def trim_video_frames(src, dst, start, end=None, job=None):
    """按帧精确裁剪视频并同步裁剪音频，保留 [start, end) 区间（24fps）"""
    if job and job.cancelled:
        return False, "已取消"
    try:
        _, has_audio = probe_media(src)
        if end is None:
            vf = f"trim=start_frame={start},setpts=PTS-STARTPTS"
        else:
            vf = f"trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS"
        cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf", vf]
        if has_audio:
            af = f"atrim=start={start / 24:.6f}"
            if end is not None:
                af += f":end={end / 24:.6f}"
            af += ",asetpts=PTS-STARTPTS"
            cmd += ["-af", af]
        cmd += ["-map", "0:v:0"]
        if has_audio:
            cmd += ["-map", "0:a:0"]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p"]
        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cmd += ["-movflags", "+faststart", str(dst)]
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd, cwd=str(BASE), env=build_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        if job:
            job.proc = proc
        try:
            out, _ = proc.communicate(timeout=600)
        finally:
            if job:
                job.proc = None
        if job and job.cancelled:
            return False, "已取消"
        if proc.returncode != 0 or not Path(dst).is_file():
            msg = (out or b"").decode("utf-8", errors="replace").strip()
            return False, msg.splitlines()[-1] if msg else f"ffmpeg 退出码 {proc.returncode}"
        return True, ""
    except Exception as e:
        return False, str(e)


def locked_span(frames):
    """tela --extend 可锁定的源画面长度：39 + 51k 且不超过源帧数"""
    if frames < EXTEND_SPAN:
        return 0
    return EXTEND_SPAN + ((frames - EXTEND_SPAN) // EXTEND_STEP) * EXTEND_STEP


def valid_span_ceil(raw):
    """不小于 raw 的最小合法输出帧数：39 + 51k"""
    if raw <= EXTEND_SPAN:
        return EXTEND_SPAN
    return EXTEND_SPAN + ((raw - EXTEND_SPAN + EXTEND_STEP - 1) // EXTEND_STEP) * EXTEND_STEP


def _save_job_meta(job):
    req = job.req if isinstance(job.req, dict) else {}
    raw_photos = [os.path.basename(as_text(p).strip()) for p in (req.get("photos") or []) if as_text(p).strip()]
    if not raw_photos and req.get("photo"):
        bn = os.path.basename(as_text(req.get("photo")).strip())
        if bn:
            raw_photos = [bn]
    seg_photos = []
    for seg in (req.get("segment_photos") or []):
        if isinstance(seg, list):
            seg_photos.append([os.path.basename(as_text(p).strip()) for p in seg if as_text(p).strip()])
        else:
            seg_photos.append([])
    meta = {
        "id": job.id,
        "title": job.title,
        "mode": req.get("mode", "ref"),
        "frames": job.frames,
        "size": as_text(req.get("size") or "0.92mp").strip(),
        "seed": req.get("seed", 1489),
        "audio": req.get("audio", "generate"),
        "chain": job.seg_total,
        "merge": bool(job.merge),
        "chain_continue": bool(job.chain_continue),
        "extend_source": as_text(req.get("extend_source") or "").strip(),
        "prompt": as_text(req.get("prompt", "")),
        "segment_prompts": [as_text(s) for s in (req.get("segment_prompts") or [])],
        "photos": raw_photos,
        "segment_photos": seg_photos,
        "ts": job.started,
    }
    try:
        JOB_DIR.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(JOB_DIR / f"{job.id}.meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    except Exception:
        pass


def _infer_mode_from_prompts(prompts):
    for t in (prompts or []):
        s = as_text(t)
        if "<Picture " in s or "<Subject " in s or "subject_definitions:" in s:
            return "ref"
    return ""


def _resolve_existing_photo_list(raw_list):
    valid, missing = [], []
    seen = set()
    up_root = UPLOAD_DIR.resolve()
    out_root = OUT_DIR.resolve()
    pose_root = POSELIB_DIR.resolve() if POSELIB_DIR.exists() else None
    for raw in (raw_list or []):
        s = as_text(raw).strip()
        if not s:
            continue
        found = None
        try:
            p = Path(s)
            if p.is_absolute() and p.is_file():
                rp = p.resolve()
                allowed = (
                    str(rp).startswith(str(up_root) + os.sep)
                    or str(rp).startswith(str(out_root) + os.sep)
                    or (pose_root is not None and str(rp).startswith(str(pose_root) + os.sep))
                )
                if allowed:
                    found = str(rp)
        except Exception:
            pass
        if not found:
            bn = os.path.basename(s)
            if bn and bn not in (".", ".."):
                cand = (UPLOAD_DIR / bn).resolve()
                if str(cand).startswith(str(up_root) + os.sep) and cand.is_file():
                    found = str(cand)
        if found:
            if found not in seen:
                seen.add(found)
                valid.append(found)
        else:
            bn = os.path.basename(s) or s
            if bn not in missing:
                missing.append(bn)
    return valid, missing


def _chain_generated_indices(job_id, manifest=None):
    generated = set()
    seg_dir = SEG_DIR / job_id
    if isinstance(manifest, dict):
        for s in (manifest.get("segments") or []):
            try:
                name = os.path.basename(str(s.get("name") or ""))
                if name and (seg_dir / name).is_file() and (seg_dir / name).stat().st_size > 0:
                    generated.add(int(s.get("index", 0)))
            except Exception:
                pass
    if seg_dir.is_dir():
        for fp in seg_dir.glob("seg_*.mp4"):
            mm = re.match(r"seg_(\d+)\.mp4$", fp.name)
            try:
                if mm and fp.stat().st_size > 0:
                    generated.add(int(mm.group(1)))
            except OSError:
                pass
    return generated


def get_history_prompt(kind, key):
    kind = "chain" if kind == "chain" else "single"
    raw_key = os.path.basename(as_text(key).strip())
    if not raw_key or raw_key in (".", ".."):
        return None
    if kind == "chain":
        job_id = raw_key
    else:
        m = re.match(r"^render_(.+)\.mp4$", raw_key, flags=re.IGNORECASE)
        job_id = m.group(1) if m else Path(raw_key).stem

    meta = {}
    meta_file = JOB_DIR / f"{job_id}.meta.json"
    if meta_file.is_file():
        try:
            d = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                meta = d
        except Exception:
            pass

    manifest = {}
    generated_indices = set()
    if kind == "chain":
        seg_dir = SEG_DIR / job_id
        mf = seg_dir / "manifest.json"
        if mf.is_file():
            try:
                d = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    manifest = d
            except Exception:
                pass
        generated_indices = _chain_generated_indices(job_id, manifest)

    with CURRENT_LOCK:
        is_running = bool(CURRENT and CURRENT.status in ("starting", "running") and CURRENT.id == job_id)
        is_queued = any(q.id == job_id for q in QUEUE)

    titles = load_titles()
    title = as_text(manifest.get("title") or meta.get("title") or (titles.get(raw_key, "") if kind == "single" else "")).strip()
    mode = as_text(meta.get("mode") or "").strip()
    frames = manifest.get("frames") or meta.get("frames")
    if not frames and kind == "single" and (OUT_DIR / raw_key).is_file():
        fc = video_frame_count(OUT_DIR / raw_key)
        if fc > 0:
            frames = fc
    size = as_text(meta.get("size") or "").strip()
    seed = meta.get("seed")
    audio = as_text(meta.get("audio") or "").strip()
    merge = manifest.get("merge") if "merge" in manifest else meta.get("merge")
    chain_continue = manifest.get("chain_continue") if "chain_continue" in manifest else meta.get("chain_continue")
    global_photos = [as_text(x).strip() for x in (meta.get("photos") or []) if as_text(x).strip()]
    meta_seg_photos = meta.get("segment_photos") if isinstance(meta.get("segment_photos"), list) else []

    segments = []
    if kind == "chain":
        by_idx = {}
        # 1) 先加载已写入的分段提示词文件（兼容全部旧记录）
        for fp in sorted(JOB_DIR.glob(f"{job_id}_seg*.txt")):
            mm = re.match(re.escape(job_id) + r"_seg(\d+)\.txt$", fp.name)
            if not mm:
                continue
            idx = int(mm.group(1))
            try:
                txt = fp.read_text(encoding="utf-8").strip()
            except Exception:
                txt = ""
            by_idx[idx] = txt
        # 2) 再补全 .meta.json 中计划但尚未执行到的分段提示词
        meta_prompts = meta.get("segment_prompts") if isinstance(meta.get("segment_prompts"), list) else []
        for i, txt in enumerate(meta_prompts, 1):
            t = as_text(txt).strip()
            if i not in by_idx and t:
                by_idx[i] = t
        if not by_idx and meta.get("prompt"):
            by_idx[1] = as_text(meta.get("prompt")).strip()

        max_gen = max(generated_indices) if generated_indices else 0
        try:
            mf_planned = int(manifest.get("seg_total") or 0)
        except (TypeError, ValueError):
            mf_planned = 0
        try:
            meta_planned = int(meta.get("chain") or 0)
        except (TypeError, ValueError):
            meta_planned = 0
        max_prompt_idx = max(by_idx.keys()) if by_idx else 0
        seg_planned = max(max_gen, mf_planned, meta_planned, max_prompt_idx, 1)
        seg_planned = min(MAX_CHAIN, seg_planned)
        for idx in range(1, seg_planned + 1):
            sp = meta_seg_photos[idx - 1] if (idx - 1 < len(meta_seg_photos) and isinstance(meta_seg_photos[idx - 1], list)) else []
            segments.append({
                "index": idx,
                "prompt": by_idx.get(idx, ""),
                "photos": [as_text(x).strip() for x in sp if as_text(x).strip()],
                "generated": idx in generated_indices,
            })
        raw_status = str(manifest.get("status") or "")
        if is_running:
            status = "running"
        elif is_queued:
            status = "queued"
        elif raw_status == "running":
            status = "interrupted"
        else:
            status = raw_status or "done"
        seg_done = len(generated_indices)
        has_final = bool(manifest.get("final") and (OUT_DIR / str(manifest.get("final"))).is_file())
        can_resume = (not is_running) and (not is_queued) and (
            seg_done < seg_planned or (bool(True if merge is None else merge) and not has_final and seg_done >= 2 and status != "done")
        )
    else:
        txt = ""
        pf = JOB_DIR / f"{job_id}.txt"
        if pf.is_file():
            try:
                txt = pf.read_text(encoding="utf-8").strip()
            except Exception:
                txt = ""
        if not txt and meta.get("prompt"):
            txt = as_text(meta.get("prompt")).strip()
        if not txt:
            pf1 = JOB_DIR / f"{job_id}_seg01.txt"
            if pf1.is_file():
                try:
                    txt = pf1.read_text(encoding="utf-8").strip()
                except Exception:
                    txt = ""
        if txt:
            segments.append({
                "index": 1,
                "prompt": txt,
                "photos": list(global_photos),
                "generated": True,
            })
        status = "done"
        seg_done = 1
        max_gen = 1
        seg_planned = 1
        can_resume = False

    has_prompt = any(bool(s["prompt"]) for s in segments)
    inferred_mode = mode if mode in ("ref", "i2v", "t2v") else _infer_mode_from_prompts([s["prompt"] for s in segments])

    valid_global, missing_global = _resolve_existing_photo_list(global_photos)
    valid_seg_any = False
    missing_photos = list(missing_global)
    for s in segments:
        vp, mp = _resolve_existing_photo_list(s.get("photos") or [])
        if vp:
            valid_seg_any = True
        for x in mp:
            if x not in missing_photos:
                missing_photos.append(x)
    has_saved_photos = bool(valid_global or valid_seg_any)

    # 构造与「导入提示词」完全兼容的 JSON 和 TXT 导出内容（忽略末尾未填写的空白占位段）
    export_obj = {}
    if title:
        export_obj["name"] = title
        export_obj["title"] = title
    else:
        export_obj["name"] = job_id
    eff_mode = mode if mode in ("ref", "i2v", "t2v") else inferred_mode
    if eff_mode in ("ref", "i2v", "t2v"):
        export_obj["mode"] = eff_mode
    if frames:
        export_obj["frames"] = frames

    last_non_empty = max((i for i, s in enumerate(segments, 1) if s["prompt"] or s["photos"]), default=0)
    export_segs = segments[:last_non_empty] if last_non_empty else []
    first_prompt = export_segs[0]["prompt"] if export_segs else ""
    if len(export_segs) > 1:
        if isinstance(merge, bool):
            export_obj["merge"] = merge
        if isinstance(chain_continue, bool):
            export_obj["chain_continue"] = chain_continue
        if global_photos:
            export_obj["photos"] = global_photos
        seg_arr = []
        txt_blocks = []
        for s in export_segs:
            ptxt = s["prompt"] or first_prompt
            if s["photos"]:
                seg_arr.append({"prompt": ptxt, "photos": s["photos"]})
            else:
                seg_arr.append({"prompt": ptxt})
            txt_blocks.append(f"--- 第{s['index']}段 ---\n{ptxt}")
        export_obj["segments"] = seg_arr
        export_txt = "\n\n".join(txt_blocks)
    elif len(export_segs) == 1:
        if global_photos:
            export_obj["photos"] = global_photos
        export_obj["text"] = export_segs[0]["prompt"]
        export_txt = export_segs[0]["prompt"]
    else:
        export_txt = ""

    return {
        "ok": True,
        "kind": kind,
        "key": raw_key,
        "id": job_id,
        "title": title,
        "status": status,
        "mode": mode,
        "inferred_mode": inferred_mode,
        "frames": frames,
        "size": size,
        "seed": seed,
        "audio": audio,
        "merge": merge,
        "chain_continue": chain_continue,
        "photos": global_photos,
        "has_saved_photos": has_saved_photos,
        "missing_saved_photos": missing_photos,
        "seg_done": seg_done,
        "max_generated_index": max_gen,
        "seg_planned": seg_planned,
        "can_resume": can_resume,
        "segments": segments,
        "has_prompt": has_prompt,
        "export_json": export_obj,
        "export_txt": export_txt,
    }


def save_history_prompt(data):
    kind = "chain" if as_text(data.get("kind")).strip() == "chain" else "single"
    raw_key = os.path.basename(as_text(data.get("key")).strip())
    if not raw_key or raw_key in (".", ".."):
        return None, "缺少历史记录标识", 400
    if kind == "chain":
        job_id = raw_key
        seg_dir = SEG_DIR / job_id
        if not seg_dir.is_dir():
            return None, "找不到该多段历史记录", 404
    else:
        target = (OUT_DIR / raw_key).resolve()
        root = OUT_DIR.resolve()
        if not (str(target).startswith(str(root) + os.sep) and target.is_file()):
            return None, "找不到该历史视频文件", 404
        m = re.match(r"^render_(.+)\.mp4$", raw_key, flags=re.IGNORECASE)
        job_id = m.group(1) if m else Path(raw_key).stem

    with CURRENT_LOCK:
        if CURRENT and CURRENT.status in ("starting", "running") and CURRENT.id == job_id:
            return None, "该任务正在生成中，请等待完成或停止后再修改提示词", 409

    meta = {}
    meta_file = JOB_DIR / f"{job_id}.meta.json"
    if meta_file.is_file():
        try:
            d = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                meta = d
        except Exception:
            pass

    JOB_DIR.mkdir(parents=True, exist_ok=True)
    if kind == "single":
        raw_segs = data.get("segments")
        if isinstance(raw_segs, list) and raw_segs:
            text = as_text(raw_segs[0]).strip()
        else:
            text = as_text(data.get("prompt")).strip()
        if not text:
            return None, "提示词内容不能为空", 400
        _atomic_write_text(JOB_DIR / f"{job_id}.txt", text)
        meta["id"] = job_id
        meta["prompt"] = text
        meta["segment_prompts"] = [text]
        if "title" in data:
            title = as_text(data.get("title")).strip()[:80]
            meta["title"] = title
            set_single_title(raw_key, title)
        _atomic_write_text(meta_file, json.dumps(meta, ensure_ascii=False, indent=2))
    else:
        raw_segs = data.get("segments")
        if not isinstance(raw_segs, list) or not raw_segs:
            return None, "请提供至少 1 段提示词", 400
        segs = [as_text(x).strip() for x in raw_segs[:MAX_CHAIN]]
        if not segs[0]:
            return None, "第 1 段主提示词不能为空", 400
        seg_dir = SEG_DIR / job_id
        mf = seg_dir / "manifest.json"
        manifest = {}
        if mf.is_file():
            try:
                d = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    manifest = d
            except Exception:
                pass
        generated = _chain_generated_indices(job_id, manifest)
        max_gen = max(generated) if generated else 0
        if len(segs) < max(1, max_gen):
            return None, f"已有前 {max_gen} 段已生成视频，计划总段数不能少于 {max_gen}", 400

        for idx, txt in enumerate(segs, 1):
            pf = JOB_DIR / f"{job_id}_seg{idx:02d}.txt"
            if txt:
                _atomic_write_text(pf, txt)
            elif idx > max_gen and pf.is_file():
                try:
                    pf.unlink()
                except OSError:
                    pass
        # 清理超出新总段数且尚未生成的旧提示词文件
        for fp in JOB_DIR.glob(f"{job_id}_seg*.txt"):
            mm = re.match(re.escape(job_id) + r"_seg(\d+)\.txt$", fp.name)
            if mm:
                k = int(mm.group(1))
                if k > len(segs) and k > max_gen:
                    try:
                        fp.unlink()
                    except OSError:
                        pass

        meta["id"] = job_id
        meta["prompt"] = segs[0]
        meta["segment_prompts"] = segs
        meta["chain"] = len(segs)
        if "frames" not in meta and manifest.get("frames"):
            meta["frames"] = manifest.get("frames")
        if "merge" not in meta and "merge" in manifest:
            meta["merge"] = bool(manifest.get("merge"))
        if "chain_continue" not in meta and "chain_continue" in manifest:
            meta["chain_continue"] = bool(manifest.get("chain_continue"))
        if isinstance(meta.get("segment_photos"), list):
            sp = meta["segment_photos"][:len(segs)]
            while len(sp) < len(segs):
                sp.append([])
            meta["segment_photos"] = sp
        if "title" in data:
            title = as_text(data.get("title")).strip()[:80]
            meta["title"] = title
            manifest["title"] = title
        elif "title" not in meta and manifest.get("title"):
            meta["title"] = manifest.get("title")
        _atomic_write_text(meta_file, json.dumps(meta, ensure_ascii=False, indent=2))

        if manifest:
            manifest["seg_total"] = len(segs)
            _atomic_write_text(mf, json.dumps(manifest, ensure_ascii=False, indent=2))

    info = get_history_prompt(kind, raw_key)
    if info is not None:
        info["saved"] = True
    return info, None, 200


def _build_req_from_history(kind, key, data, is_resume=False):
    kind = "chain" if (is_resume or kind == "chain") else "single"
    raw_key = os.path.basename(as_text(key).strip())
    if not raw_key or raw_key in (".", ".."):
        return None, None, "缺少历史记录标识", 400, False
    info = get_history_prompt(kind, raw_key)
    if info is None:
        return None, None, "找不到该历史记录", 404, False
    job_id = info["id"]
    if kind == "chain":
        seg_dir = SEG_DIR / job_id
        if not seg_dir.is_dir():
            return None, None, "找不到该多段任务目录", 404, False
    else:
        target = (OUT_DIR / raw_key).resolve()
        if not (str(target).startswith(str(OUT_DIR.resolve()) + os.sep) and target.is_file()):
            return None, None, "找不到该历史视频文件", 404, False

    meta = {}
    meta_file = JOB_DIR / f"{job_id}.meta.json"
    if meta_file.is_file():
        try:
            d = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                meta = d
        except Exception:
            pass
    manifest = {}
    if kind == "chain":
        mf = SEG_DIR / job_id / "manifest.json"
        if mf.is_file():
            try:
                d = json.loads(mf.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    manifest = d
            except Exception:
                pass

    segs_info = info.get("segments") or []
    if kind == "chain":
        raw_prompts = [as_text(s.get("prompt")).strip() for s in segs_info]
        if not raw_prompts or not raw_prompts[0]:
            return None, None, "该历史记录未找到主提示词，请先点击「编辑提示词」填写后再继续/生成", 400, False
        main_prompt = raw_prompts[0]
        total_segs = max(1, min(MAX_CHAIN, len(raw_prompts)))
        seg_prompts = [t if t else main_prompt for t in raw_prompts[:total_segs]]
    else:
        main_prompt = as_text(segs_info[0].get("prompt")).strip() if segs_info else ""
        if not main_prompt:
            return None, None, "该历史记录未找到提示词，请先点击「编辑提示词」补充后再重新生成", 400, False
        total_segs = 1
        seg_prompts = [main_prompt]

    meta_mode = as_text(meta.get("mode") or "").strip()
    inf_mode = as_text(info.get("inferred_mode") or "").strip()
    fb_mode = as_text(data.get("fallback_mode") or "").strip()
    mode = (
        meta_mode if meta_mode in ("ref", "i2v", "t2v")
        else (inf_mode if inf_mode in ("ref", "i2v", "t2v")
              else (fb_mode if fb_mode in ("ref", "i2v", "t2v") else "ref"))
    )

    frames_raw = manifest.get("frames") or meta.get("frames") or info.get("frames") or data.get("fallback_frames") or 73
    try:
        frames = max(5, min(MAX_FRAMES, int(frames_raw)))
    except (TypeError, ValueError):
        frames = 73

    size = as_text(meta.get("size") or data.get("fallback_size") or ("1280x704" if mode == "t2v" else "0.92mp")).strip()
    audio = as_text(meta.get("audio") or data.get("fallback_audio") or "generate").strip()
    if "merge" in manifest:
        merge = bool(manifest.get("merge"))
    elif "merge" in meta:
        merge = bool(meta.get("merge"))
    else:
        merge = True
    if "chain_continue" in manifest:
        chain_continue = bool(manifest.get("chain_continue"))
    elif "chain_continue" in meta:
        chain_continue = bool(meta.get("chain_continue"))
    else:
        chain_continue = False
    title = as_text(info.get("title") or "").strip()[:80]

    try:
        old_seed = int(meta.get("seed")) if meta.get("seed") not in (None, "") else 1489
    except (TypeError, ValueError):
        old_seed = 1489
    if is_resume:
        seed = old_seed
    else:
        new_seed = data.get("new_seed", True)
        if isinstance(new_seed, str):
            new_seed = new_seed.strip().lower() not in ("0", "false", "off", "no", "")
        seed = random.randint(1, 999999) if new_seed else old_seed

    # 解析参考图：优先使用原记录保存的参考图，旧记录或原图缺失时回退到左侧当前已选参考图
    global_photos, _ = _resolve_existing_photo_list(meta.get("photos") or [])
    seg_photos = []
    meta_sp = meta.get("segment_photos") if isinstance(meta.get("segment_photos"), list) else []
    for i in range(total_segs):
        raw_sp = meta_sp[i] if (i < len(meta_sp) and isinstance(meta_sp[i], list)) else []
        vp, _ = _resolve_existing_photo_list(raw_sp)
        seg_photos.append(vp)

    used_fallback_photos = False
    if mode != "t2v":
        max_p = 1 if mode == "i2v" else 8
        global_photos = global_photos[:max_p]
        seg_photos = [sp[:max_p] for sp in seg_photos]
        if not global_photos:
            fb_photos, _ = _resolve_existing_photo_list(data.get("fallback_photos") or [])
            if fb_photos:
                global_photos = fb_photos[:max_p]
                used_fallback_photos = True

    resume_from = 1
    if is_resume:
        if total_segs <= 1:
            return None, None, "单段视频无需继续生成，请点击「再生成一份」", 400, False
        seg_dir = SEG_DIR / job_id
        existing_count = 0
        for k in range(1, total_segs + 1):
            fp = seg_dir / f"seg_{k:02d}.mp4"
            if fp.is_file() and fp.stat().st_size > 0:
                existing_count += 1
            else:
                break
        resume_from = existing_count + 1
        has_final = bool(manifest.get("final") and (OUT_DIR / str(manifest.get("final"))).is_file())
        if existing_count >= total_segs and (not merge or has_final):
            return None, None, "该多段任务已全部生成完成；如需继续追加新段，请先在「编辑提示词」中增加分段，或直接点击「再生成一份」", 400, False
        if resume_from <= total_segs and chain_continue:
            if frames <= EXTEND_SPAN:
                return None, None, f"段间续写要求每段帧数大于 {EXTEND_SPAN}", 400, False
            gen_frames = ((frames + 16) // 17) * 17
            if EXTEND_SPAN + gen_frames > MAX_FRAMES:
                return None, None, f"段间续写每段最多 {MAX_FRAMES - EXTEND_SPAN} 帧", 400, False

    if mode != "t2v":
        need_indices = range(resume_from, total_segs + 1) if is_resume else range(1, total_segs + 1)
        for idx in need_indices:
            sp = seg_photos[idx - 1] if idx - 1 < len(seg_photos) else []
            if not sp and not global_photos:
                return (
                    None, None,
                    "该历史记录未保存参考图（或原参考图已删除），请先在左侧「人物参考照片」中选择参考图后再试",
                    400, True,
                )

    extend_source = ""
    if not is_resume and kind == "single":
        raw_ext = as_text(meta.get("extend_source") or "").strip()
        if raw_ext:
            try:
                p = Path(raw_ext).resolve()
                if p.suffix.lower() == ".mp4" and p.is_file() and str(p).startswith(str(OUT_DIR.resolve()) + os.sep):
                    extend_source = str(p)
            except Exception:
                pass

    req = {
        "mode": mode,
        "photos": global_photos,
        "photo": global_photos[0] if global_photos else "",
        "segment_photos": seg_photos if total_segs > 1 else [global_photos],
        "prompt": main_prompt,
        "segment_prompts": seg_prompts,
        "frames": frames,
        "chain": total_segs,
        "merge": merge,
        "chain_continue": chain_continue,
        "extend_source": extend_source,
        "title": title,
        "size": size,
        "seed": seed,
        "audio": audio,
    }
    if is_resume:
        req["resume_id"] = job_id
        req["resume_from"] = resume_from
    extra = {
        "used_fallback_photos": used_fallback_photos,
        "resume_from": resume_from,
        "total_segs": total_segs,
        "seed": seed,
        "mode": mode,
        "title": title,
    }
    return req, extra, None, 200, False


def write_manifest(job, seg_dir, status, seg_files):
    hello = job.req.get("fade", 0.3) if isinstance(job.req, dict) else 0.3
    try:
        fade = float(hello or 0.3)
    except (TypeError, ValueError):
        fade = 0.3
    m = {
        "id": job.id,
        "title": job.title,
        "ts": job.started,
        "status": status,
        "frames": job.frames,
        "seg_total": job.seg_total,
        "fade": 0.0,
        "merge": bool(job.merge),
        "chain_continue": bool(job.chain_continue),
        "source": as_text(job.req.get("extend_source") or "").strip(),
        "final": job.out_name if status == "done" and job.merge else "",
        "segments": [{"index": i, "name": f.name} for i, f in enumerate(seg_files, 1)],
    }
    try:
        (Path(seg_dir) / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def merge_segments(seg_files, out_file, fade=None, job=None):
    n = len(seg_files)
    if n == 1:
        shutil.copyfile(seg_files[0], out_file)
        return True, ""
    durs, audio_flags, dims = [], [], []
    for f in seg_files:
        d, a, w, h = probe_media_info(f)
        durs.append(d if d > 0 else 1.0)
        audio_flags.append(a)
        dims.append((w, h))
    use_audio = any(audio_flags)
    # 若各段分辨率不一致（例如 size=0.92mp 且每段参考图比例不同），统一等比缩放并补黑边到第 1 段尺寸
    valid_dims = [(max(2, (w // 2) * 2), max(2, (h // 2) * 2)) for w, h in dims if w > 0 and h > 0]
    target_dim = valid_dims[0] if valid_dims else None
    mixed_dims = target_dim is not None and len(set(valid_dims)) > 1
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error"]
    for f in seg_files:
        cmd += ["-i", str(f)]
    extra_idx = {}
    if use_audio:
        for i, has_a in enumerate(audio_flags):
            if not has_a:
                extra_idx[i] = n + len(extra_idx)
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    parts = []
    concat_in = []
    for i in range(n):
        if mixed_dims and target_dim:
            tw, th = target_dim
            vfilt = (
                f"[{i}:v]fps=24,scale={tw}:{th}:force_original_aspect_ratio=decrease,"
                f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
            )
        else:
            vfilt = f"[{i}:v]fps=24,scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
        parts.append(vfilt)
        concat_in.append(f"[v{i}]")
        if use_audio:
            if audio_flags[i]:
                parts.append(
                    f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]"
                )
            else:
                ei = extra_idx[i]
                parts.append(f"[{ei}:a]atrim=duration={durs[i]:.6f},asetpts=PTS-STARTPTS[a{i}]")
            concat_in.append(f"[a{i}]")
    if use_audio:
        parts.append("".join(concat_in) + f"concat=n={n}:v=1:a=1[vout][aout]")
        maps = ["-map", "[vout]", "-map", "[aout]"]
    else:
        parts.append("".join(concat_in) + f"concat=n={n}:v=1:a=0[vout]")
        maps = ["-map", "[vout]"]
    cmd += ["-filter_complex", ";".join(parts)] + maps
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p"]
    if use_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    cmd += ["-movflags", "+faststart", str(out_file)]
    if job:
        if mixed_dims and target_dim:
            job.add_log(f"    各段分辨率不同，已统一缩放适配至 {target_dim[0]}×{target_dim[1]}")
        job.add_log("$ " + " ".join(cmd))
    try:
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd, cwd=str(BASE), env=build_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        if job:
            job.proc = proc
        try:
            out, _ = proc.communicate(timeout=3600)
        finally:
            if job:
                job.proc = None
        if job and job.cancelled:
            return False, "已取消"
        if proc.returncode != 0:
            msg = out.decode("utf-8", errors="replace").strip()
            if job:
                job.add_log("[ffmpeg] " + (msg or f"退出码 {proc.returncode}"))
            return False, msg.splitlines()[-1] if msg else f"ffmpeg 退出码 {proc.returncode}"
        return True, ""
    except Exception as e:
        return False, str(e)


def run_job(job):
    stop_gpu = start_gpu_monitor(job)
    try:
        _run_job(job)
    finally:
        stop_gpu_monitor(job, stop_gpu)
        advance_queue(job)


def _run_job(job):
    req = job.req
    total = job.seg_total
    ext_path = None
    raw_src = as_text(req.get("extend_source") or "").strip()
    if raw_src:
        p = Path(raw_src).resolve()
        root = OUT_DIR.resolve()
        if p.suffix.lower() == ".mp4" and p.is_file() and str(p).startswith(str(root) + os.sep):
            ext_path = p
        else:
            job.status = "error"
            job.error = "续写源无效：需选择输出目录中已存在的 .mp4 文件"
            job.phase = "参数错误"
            job.ended = time.time()
            return
    if ext_path and total > 1:
        job.status = "error"
        job.error = "已选择续写源时请使用单段（段数选 1）；多段逐段续写请先清空续写源"
        job.phase = "参数错误"
        job.ended = time.time()
        return
    if ((total > 1 and job.chain_continue) or ext_path) and job.frames <= EXTEND_SPAN:
        job.status = "error"
        prefix = "段间续写要求" if total > 1 else "以已有成片续写要求"
        job.error = f"{prefix}每段帧数大于 {EXTEND_SPAN}（推荐至少 56 帧，约 2.4 秒）"
        job.phase = "参数错误"
        job.ended = time.time()
        return
    if total > 1 and job.chain_continue:
        gen_frames = ((job.frames + 16) // 17) * 17
        if EXTEND_SPAN + gen_frames > MAX_FRAMES:
            job.status = "error"
            job.error = f"段间续写每段最多 {MAX_FRAMES - EXTEND_SPAN} 帧（需预留 {EXTEND_SPAN} 帧衔接画面，总长不超过 {MAX_FRAMES} 帧）"
            job.phase = "参数错误"
            job.ended = time.time()
            return
    out_name = f"render_{job.id}.mp4"
    out_file = OUT_DIR / out_name
    job.out = str(out_file)
    job.out_name = out_name
    _save_job_meta(job)
    if not job.cancelled:
        job.status = "running"
    try:
        if total == 1:
            lock, target = 0, None
            if ext_path:
                lock = locked_span(video_frame_count(ext_path))
                if lock <= 0:
                    job.status = "error"
                    job.error = f"续写源视频不足 {EXTEND_SPAN} 帧，无法续写"
                    job.phase = "参数错误"
                    job.ended = time.time()
                    return
                target = valid_span_ceil(lock + job.frames)
                if target > MAX_FRAMES:
                    job.status = "error"
                    job.error = f"续写源需锁定 {lock} 帧 + 新生成 {job.frames} 帧，超出总长上限 {MAX_FRAMES} 帧（约 {MAX_FRAMES/24:.1f} 秒），请减少新增帧数"
                    job.phase = "参数错误"
                    job.ended = time.time()
                    return
                job.add_log(
                    f"===== 续写源：{ext_path}（锁定原片前 {lock} 帧 ≈ {lock/24:.2f} 秒，"
                    f"新生成 {target-lock} 帧 ≈ {(target-lock)/24:.2f} 秒，总长 {target} 帧 ≈ {target/24:.2f} 秒） ====="
                )
                job.frames = target
            cmd, out_file, out_name = build_cmd(
                req, job.id, extend_src=ext_path,
                extend_span=lock if lock else None, frames_override=target,
            )
            code = _run_tela(job, cmd)
            job.ended = time.time()
            if job.cancelled or job.status == "cancelled":
                job.status = "cancelled"
                job.phase = "已取消"
            elif code == 0 and out_file.exists():
                job.status = "done"
                job.percent = 100.0
                job.phase = "完成"
                if job.title:
                    set_single_title(out_file.name, job.title)
                job.outputs = [{
                    "label": "成片",
                    "name": out_file.name,
                    "url": "/files/" + urllib.parse.quote(out_file.name),
                }]
            else:
                job.status = "error"
                job.phase = "失败"
                if not job.error:
                    job.error = f"tela 退出码 {code}"
            return

        seg_dir = SEG_DIR / job.id
        seg_dir.mkdir(parents=True, exist_ok=True)
        main_prompt = as_text(req.get("prompt", ""))
        seg_prompts = req.get("segment_prompts") or []
        if not isinstance(seg_prompts, list):
            seg_prompts = []
        seg_photos_raw = req.get("segment_photos") or []
        if not isinstance(seg_photos_raw, list):
            seg_photos_raw = []
        seg_files, prev = [], None
        start_i = 1
        if job.resume_from > 1:
            for k in range(1, total + 1):
                fp = seg_dir / f"seg_{k:02d}.mp4"
                if fp.is_file() and fp.stat().st_size > 0:
                    seg_files.append(fp)
                    job.outputs.append({
                        "label": f"第 {k} 段",
                        "index": k,
                        "name": fp.name,
                        "url": seg_url(job.id, fp.name),
                    })
                else:
                    break
            start_i = len(seg_files) + 1
            if seg_files and job.chain_continue:
                prev = seg_files[-1]
            if seg_files:
                job.percent = len(seg_files) / total * 100.0
                job.add_log(
                    f"===== 继续生成任务 {job.id}：保留已有前 {len(seg_files)} 段，"
                    + (f"从第 {start_i}/{total} 段继续 =====" if start_i <= total else "所有分段均已就绪，直接进入拼接 =====")
                )
        write_manifest(job, seg_dir, "running", seg_files)
        work_dir = JOB_DIR / job.id
        try:
          for i in range(start_i, total + 1):
            if job.cancelled or job.status == "cancelled":
                break
            job.seg_index = i
            job.local_percent = 0.0
            job.units_done = 0
            job.units_total = 0
            job.windows = 1
            job.steps = 0
            job.stats = ""
            job.error = ""
            job.percent = (i - 1) / total * 100.0
            job.phase = f"第 {i}/{total} 段 · 准备中"
            text = as_text(seg_prompts[i - 1]).strip() if i - 1 < len(seg_prompts) else ""
            if not text:
                text = main_prompt
            seg_photo_paths = []
            if i - 1 < len(seg_photos_raw) and isinstance(seg_photos_raw[i - 1], list):
                seg_photo_paths = [as_text(p).strip() for p in seg_photos_raw[i - 1] if as_text(p).strip()]
            seg_out = seg_dir / f"seg_{i:02d}.mp4"
            span, tail_clip, run_out = 0, None, seg_out
            if prev:
                work_dir.mkdir(parents=True, exist_ok=True)
                span = EXTEND_SPAN
                prev_frames = video_frame_count(prev)
                if prev_frames < span:
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = f"上一段不足 {span} 帧，无法继续续写"
                    break
                tail_clip = work_dir / f"tail_{i:02d}.mp4"
                ok, msg = trim_video_frames(prev, tail_clip, prev_frames - span, job=job)
                if job.cancelled or job.status == "cancelled":
                    break
                if not ok:
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = "截取上一段末尾画面失败：" + (msg or "ffmpeg 出错")
                    break
                run_out = work_dir / f"seg_{i:02d}_raw.mp4"
                # tela 使用 --extend 时新生成帧数按 17 帧对齐，向上取整后再裁掉多余尾部以保持每段长度一致
                gen_frames = ((job.frames + 16) // 17) * 17
                cmd, run_out, _ = build_cmd(
                    req, job.id, prompt_text=text, out_file=run_out,
                    extend_src=tail_clip, prompt_tag=f"_seg{i:02d}",
                    extend_span=span, frames_override=span + gen_frames,
                    photos_override=seg_photo_paths or None,
                )
                job.add_log(
                    f"===== 第 {i}/{total} 段 · 续写自上一段末尾 {span} 帧（"
                    f"tela 输出 {span + gen_frames} 帧，随后裁掉前 {span} 帧锁定画面与多余尾部，保留新生成 {job.frames} 帧） ====="
                )
            else:
                cmd, run_out, _ = build_cmd(
                    req, job.id, prompt_text=text, out_file=run_out,
                    prompt_tag=f"_seg{i:02d}",
                    photos_override=seg_photo_paths or None,
                )
                label = "首段" if i == 1 else ("独立生成（不接续前段）" if not job.chain_continue else "首段")
                job.add_log(f"===== 第 {i}/{total} 段 · {label} =====")
            if seg_photo_paths:
                job.add_log("    本段单独指定参考图：" + "、".join(os.path.basename(p) for p in seg_photo_paths))
            code = _run_tela(job, cmd)
            if tail_clip is not None:
                try:
                    tail_clip.unlink()
                except OSError:
                    pass
            if job.cancelled or job.status == "cancelled":
                break
            if code != 0 or not run_out.exists():
                job.status = "error"
                job.phase = f"第 {i}/{total} 段失败"
                job.error = job.error or f"tela 退出码 {code}"
                break
            if span:
                ok, msg = trim_video_frames(run_out, seg_out, span, span + job.frames, job=job)
                try:
                    run_out.unlink()
                except OSError:
                    pass
                if job.cancelled or job.status == "cancelled":
                    break
                if not ok or not seg_out.exists():
                    job.status = "error"
                    job.phase = f"第 {i}/{total} 段失败"
                    job.error = "裁掉重复前缀失败：" + (msg or "ffmpeg 出错")
                    break
            seg_files.append(seg_out)
            prev = seg_out if job.chain_continue else None
            job.outputs.append({
                "label": f"第 {i} 段",
                "index": i,
                "name": seg_out.name,
                "url": seg_url(job.id, seg_out.name),
            })
            write_manifest(job, seg_dir, "running", seg_files)
        finally:
            try:
                if work_dir.is_dir() and not any(work_dir.iterdir()):
                    work_dir.rmdir()
            except OSError:
                pass
        if job.cancelled or job.status == "cancelled":
            job.status = "cancelled"
            write_manifest(job, seg_dir, "cancelled", seg_files)
            job.phase = "已取消"
            job.ended = time.time()
            return
        if job.status == "error":
            write_manifest(job, seg_dir, "error", seg_files)
            job.ended = time.time()
            return

        seg_outputs = [{
            "label": f"第 {i} 段",
            "index": i,
            "name": f.name,
            "url": seg_url(job.id, f.name),
        } for i, f in enumerate(seg_files, 1)]

        if not job.merge:
            job.out = ""
            job.out_name = ""
            job.outputs = seg_outputs
            job.status = "done"
            job.percent = 100.0
            job.phase = f"完成（{len(seg_files)} 段分段输出，未拼接）"
            job.ended = time.time()
            job.add_log(f"===== 全部 {len(seg_files)} 段已单独输出到 {seg_dir}（未拼接） =====")
            write_manifest(job, seg_dir, "done", seg_files)
            return

        job.phase = f"顺序拼接 {total} 段视频…"
        job.percent = 99.0
        job.proc = None
        job.add_log(f"===== 直接顺序拼接 {total} 段（无重叠、无转场） =====")
        ok, msg = merge_segments(seg_files, out_file, job=job)
        job.ended = time.time()
        if job.cancelled or job.status == "cancelled":
            job.status = "cancelled"
            write_manifest(job, seg_dir, "cancelled", seg_files)
            job.phase = "已取消"
        elif ok and out_file.exists():
            job.status = "done"
            job.percent = 100.0
            job.phase = "完成"
            job.outputs = [{
                "label": "成片",
                "name": out_name,
                "url": "/files/" + urllib.parse.quote(out_name),
            }] + seg_outputs
            write_manifest(job, seg_dir, "done", seg_files)
        else:
            write_manifest(job, seg_dir, "error", seg_files)
            job.status = "error"
            job.phase = "拼接失败"
            job.error = msg or "ffmpeg 拼接失败"
    except Exception as e:
        job.status = "error"
        job.error = str(e)
        job.ended = time.time()
        job.phase = "失败"


def enqueue_job(job):
    global CURRENT
    with CURRENT_LOCK:
        if CURRENT and CURRENT.status in ("starting", "running"):
            job.status = "queued"
            job.phase = "排队中"
            QUEUE.append(job)
            return False, len(QUEUE)
        job.status = "starting"
        job.phase = "准备中"
        CURRENT = job
        job.thread = threading.Thread(target=run_job, args=(job,), daemon=True)
        job.thread.start()
        return True, 0


def advance_queue(finished):
    global CURRENT, LAST_FINISHED
    with CURRENT_LOCK:
        LAST_FINISHED = finished
        if CURRENT is not finished:
            return
        CURRENT = None
        while QUEUE:
            nxt = QUEUE.pop(0)
            nxt.status = "starting"
            nxt.phase = "准备中"
            CURRENT = nxt
            nxt.thread = threading.Thread(target=run_job, args=(nxt,), daemon=True)
            nxt.thread.start()
            break


def trash_view(t):
    req = t.get("req") or {}
    chain = req.get("chain", 1)
    try:
        chain = max(1, min(MAX_CHAIN, int(chain or 1)))
    except (TypeError, ValueError):
        chain = 1
    m = req.get("merge", True)
    if isinstance(m, str):
        m = m.strip().lower() not in ("0", "false", "off", "no", "")
    c = req.get("chain_continue", False)
    if isinstance(c, str):
        c = c.strip().lower() in ("1", "true", "on", "yes")
    return {
        "id": t.get("id", ""),
        "title": t.get("title", ""),
        "mode": req.get("mode", "ref"),
        "frames": t.get("frames", req.get("frames", 73)),
        "chain": chain,
        "merge": bool(m),
        "chain_continue": bool(c),
        "prompt": as_text(req.get("prompt", "")),
        "segment_prompts": [as_text(s) for s in (req.get("segment_prompts") or [])],
        "photos": [as_text(p) for p in (req.get("photos") or []) if p],
        "segment_photos": [
            [as_text(p) for p in seg if as_text(p).strip()]
            for seg in (req.get("segment_photos") or []) if isinstance(seg, list)
        ],
        "extend_source": as_text(req.get("extend_source") or ""),
        "resume_from": int(req.get("resume_from") or 1),
        "created": t.get("created", t.get("trash_ts", 0)),
    }


def queue_trash_views():
    with CURRENT_LOCK:
        return [q.view() for q in QUEUE], [trash_view(t) for t in TRASH]


def _apply_edits(req, title, data):
    if "prompt" in data:
        req["prompt"] = as_text(data.get("prompt"))
    if "segment_prompts" in data and isinstance(data.get("segment_prompts"), list):
        req["segment_prompts"] = [as_text(s) for s in data["segment_prompts"]]
    if "chain" in data:
        try:
            chain = max(1, min(MAX_CHAIN, int(data.get("chain") or 1)))
        except (TypeError, ValueError):
            chain = None
        if chain is not None:
            req["chain"] = chain
    if "photos" in data and isinstance(data.get("photos"), list):
        photos = [as_text(p).strip() for p in data["photos"] if as_text(p).strip()]
        req["photos"] = photos
        req["photo"] = photos[0] if photos else ""
    if "segment_photos" in data and isinstance(data.get("segment_photos"), list):
        seg_photos = []
        for seg in data["segment_photos"]:
            if isinstance(seg, list):
                seg_photos.append([as_text(p).strip() for p in seg if as_text(p).strip()])
            else:
                seg_photos.append([])
        req["segment_photos"] = seg_photos
    if "title" in data:
        title = as_text(data.get("title")).strip()[:80]
        req["title"] = title
    return title


def get_doctor():
    global DOCTOR_CACHE
    if DOCTOR_CACHE is not None:
        return DOCTOR_CACHE
    try:
        p = subprocess.run([str(TELA), "doctor", "--json"], capture_output=True, timeout=60, env=build_env(), creationflags=NO_WINDOW)
        data = json.loads(p.stdout.decode("utf-8", errors="replace"))
        gpu = data.get("gpu", {})
        media = data.get("media", {})
        models = data.get("models", {})
        DOCTOR_CACHE = {
            "gpu": gpu.get("name", "?"),
            "cc": gpu.get("cc"),
            "vram_total_mb": gpu.get("vram_total_mb"),
            "vram_free_mb": gpu.get("vram_free_mb"),
            "ffmpeg": bool(media.get("ffmpeg")),
            "checkpoints": [c.get("name") for c in models.get("checkpoints", [])],
            "version": data.get("version", ""),
        }
    except Exception as e:
        DOCTOR_CACHE = {"error": str(e)}
    return DOCTOR_CACHE


def _read_manifests():
    out = []
    if not SEG_DIR.exists():
        return out
    for d in SEG_DIR.iterdir():
        if not d.is_dir():
            continue
        mf = d / "manifest.json"
        if not mf.is_file():
            continue
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
            if isinstance(m, dict):
                m["_dir"] = d
                out.append(m)
        except Exception:
            continue
    return out


def list_history():
    chain_finals = set()
    for m in _read_manifests():
        fin = m.get("final") or ""
        if fin and (OUT_DIR / fin).is_file():
            chain_finals.add(fin)
        # 多段任务对应的成片文件始终归属多段历史，避免继续生成期间在单段列表中重复出现
        d = m.get("_dir")
        if d is not None:
            chain_finals.add(f"render_{d.name}.mp4")
    titles = load_titles()
    items = []
    for p in sorted(OUT_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.name in chain_finals:
            continue
        st = p.stat()
        items.append({
            "name": p.name,
            "title": titles.get(p.name, ""),
            "url": "/files/" + urllib.parse.quote(p.name),
            "size_mb": round(st.st_size / 1048576, 2),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "ts": st.st_mtime,
            "kind": "single",
        })
    return items[:60]


def list_chains():
    with CURRENT_LOCK:
        active_id = CURRENT.id if (CURRENT and CURRENT.status in ("starting", "running")) else ""
        queued_ids = {q.id for q in QUEUE}
    items = []
    for m in _read_manifests():
        d = m["_dir"]
        raw_status = str(m.get("status") or "")
        if d.name == active_id:
            status = "running"
        elif d.name in queued_ids:
            status = "queued"
        elif raw_status == "running":
            status = "interrupted"
        else:
            status = raw_status or "done"
        raw_segs = m.get("segments") or []
        try:
            raw_segs = sorted(raw_segs, key=lambda s: int(s.get("index", 0)))
        except Exception:
            pass
        segs = []
        seen_names = set()
        for s in raw_segs:
            name = os.path.basename(str(s.get("name") or ""))
            fp = d / name
            if not name or name in seen_names or not fp.is_file() or fp.stat().st_size <= 0:
                continue
            seen_names.add(name)
            segs.append({
                "index": int(s.get("index", len(segs) + 1)),
                "name": name,
                "url": seg_url(d.name, name),
                "path": str(fp),
            })
        # 非运行中任务额外扫描目录里已落盘的 seg_*.mp4，防止中断前未及时写入 manifest 的分段漏显示
        if status != "running":
            for fp in sorted(d.glob("seg_*.mp4")):
                if fp.name in seen_names or not fp.is_file() or fp.stat().st_size <= 0:
                    continue
                mm = re.match(r"seg_(\d+)\.mp4$", fp.name)
                idx = int(mm.group(1)) if mm else (len(segs) + 1)
                seen_names.add(fp.name)
                segs.append({
                    "index": idx,
                    "name": fp.name,
                    "url": seg_url(d.name, fp.name),
                    "path": str(fp),
                })
            segs.sort(key=lambda x: x["index"])
        if not segs:
            continue
        final = m.get("final") or ""
        final_url = ""
        if final and (OUT_DIR / final).is_file():
            final_url = "/files/" + urllib.parse.quote(final)
        ts = float(m.get("ts") or d.stat().st_mtime)
        chain_title = str(m.get("title") or "")
        if not chain_title and final:
            chain_title = load_titles().get(final, "")
        try:
            seg_planned = max(len(segs), int(m.get("seg_total") or len(segs)))
        except (TypeError, ValueError):
            seg_planned = len(segs)
        want_merge = bool(m.get("merge", True))
        can_resume = status not in ("running", "queued") and (
            len(segs) < seg_planned or (want_merge and not bool(final_url) and len(segs) >= 2 and status != "done")
        )
        items.append({
            "id": d.name,
            "title": chain_title,
            "status": status,
            "ts": ts,
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)),
            "seg_total": len(segs),
            "seg_planned": seg_planned,
            "frames": m.get("frames"),
            "fade": m.get("fade"),
            "merge": want_merge,
            "chain_continue": bool(m.get("chain_continue", True)),
            "merged": bool(final_url),
            "can_resume": can_resume,
            "final": final if final_url else "",
            "final_url": final_url,
            "final_path": str(OUT_DIR / final) if final_url else "",
            "source": str(m.get("source") or ""),
            "dir": str(d),
            "segments": segs,
        })
    items.sort(key=lambda x: x["ts"], reverse=True)
    return items


def list_sources():
    titles = load_titles()
    chain_titles = {}
    for m in _read_manifests():
        fin = m.get("final") or ""
        if fin and (OUT_DIR / fin).is_file() and m.get("title"):
            chain_titles[fin] = m["title"]
    items = []
    for p in sorted(OUT_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append({
            "name": p.name,
            "title": titles.get(p.name, "") or chain_titles.get(p.name, ""),
            "path": str(p),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "size_mb": round(st.st_size / 1048576, 2),
            "frames": video_frame_count(p),
        })
    return items


# ---------- 参考图片自定义分类（保存在 uploads_meta.json） ----------
UPLOADS_META_FILE = UI_DIR / "uploads_meta.json"
UPLOADS_META_LOCK = threading.Lock()
DEFAULT_UPLOAD_CATEGORIES = ["人物", "姿势", "场景"]


def load_uploads_meta():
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
    return {"categories": cats, "pinned": pinned, "assign": assign}


def save_uploads_meta(meta):
    try:
        _atomic_write_text(UPLOADS_META_FILE, json.dumps(meta, ensure_ascii=False, indent=2))
    except Exception:
        pass


def list_uploads():
    meta = load_uploads_meta()
    assign = meta["assign"]
    items = []
    for p in sorted(UPLOAD_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:1000]:
        if p.is_file():
            st = p.stat()
            items.append({
                "name": p.name,
                "path": str(p),
                "url": "/uploads/" + urllib.parse.quote(p.name),
                "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                "mtime_ms": int(st.st_mtime * 1000),
                "size_kb": round(st.st_size / 1024, 1),
                "cats": assign.get(p.name, []),
            })
    return items


# ---------- 姿态库（只读本地静态项目 D:\AI\姿态库） ----------
def load_poselib_poses():
    f = POSELIB_DIR / "data" / "pose-zh.json"
    try:
        mtime = f.stat().st_mtime
    except OSError:
        return []
    with POSELIB_LOCK:
        if POSELIB_CACHE["mtime"] == mtime and POSELIB_CACHE["items"]:
            return POSELIB_CACHE["items"]
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = []
    for it in raw if isinstance(raw, list) else []:
        pid = as_text(it.get("id")).strip()
        if not pid:
            continue
        items.append({
            "id": pid,
            "system": as_text(it.get("体系")),
            "code": as_text(it.get("姿势编号")),
            "category": as_text(it.get("分类")),
            "name": as_text(it.get("姿势名称")),
            "angle": as_text(it.get("角度")),
            "thumb": as_text(it.get("缩略图")),
            "full": as_text(it.get("原图")),
            "search": as_text(it.get("检索")).lower(),
        })
    with POSELIB_LOCK:
        POSELIB_CACHE["mtime"] = mtime
        POSELIB_CACHE["items"] = items
    return items


def poselib_image_path(rel):
    rel = as_text(rel).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p]
    if len(parts) < 2 or parts[0] not in ("thumbs", "img") or ".." in parts:
        return None
    root = POSELIB_DIR.resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target if target.is_file() else None


POSE_ANGLE_ORDER = ["正面", "俯视", "仰视", "侧面", "斜侧"]


def load_poselib_groups():
    """把同一姿势的多个角度合并成一张卡片数据（key 为去掉角度后缀的 id）。"""
    groups = {}
    order = []
    for it in load_poselib_poses():
        key = re.sub(r"_(front|high|low|side|diag)$", "", it["id"])
        g = groups.get(key)
        if not g:
            g = {
                "key": key,
                "code": it["code"],
                "name": it["name"],
                "system": it["system"],
                "category": it["category"],
                "by_angle": {},
                "search": "",
            }
            groups[key] = g
            order.append(key)
        g["by_angle"][it["angle"]] = it
        g["search"] += " " + it["search"]
    result = []
    for key in order:
        g = groups[key]
        angles = []
        seen = set()
        for a in POSE_ANGLE_ORDER:
            if a in g["by_angle"]:
                seen.add(a)
                angles.append(g["by_angle"][a])
        for a, it in g["by_angle"].items():
            if a not in seen:
                angles.append(it)
        g["angles"] = [{
            "angle": it["angle"],
            "id": it["id"],
            "thumb_url": "/api/poselib/image?f=" + urllib.parse.quote(it["thumb"]),
            "full_url": "/api/poselib/image?f=" + urllib.parse.quote(it["full"]),
        } for it in angles]
        result.append(g)
    return result


def search_poselib(q="", system="", category="", limit=20, offset=0):
    all_groups = load_poselib_groups()
    systems = sorted({g["system"] for g in all_groups if g["system"]})
    categories = sorted({g["category"] for g in all_groups if g["category"]})
    groups = all_groups
    terms = [t for t in re.split(r"\s+", as_text(q).strip().lower()) if t]
    if terms:
        groups = [g for g in groups if all(t in g["search"] for t in terms)]
    if system:
        groups = [g for g in groups if g["system"] == system]
    if category:
        groups = [g for g in groups if g["category"] == category]
    total = len(groups)
    page = groups[offset:offset + limit]
    out = []
    for g in page:
        out.append({
            "key": g["key"],
            "code": g["code"],
            "name": g["name"],
            "system": g["system"],
            "category": g["category"],
            "angles": g["angles"],
        })
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": out,
        "systems": systems,
        "categories": categories,
        "available": bool(all_groups),
    }


def import_poselib_pose(pid):
    pid = as_text(pid).strip()
    it = next((x for x in load_poselib_poses() if x["id"] == pid), None)
    if not it:
        return None, "姿态库中找不到该姿势"
    src = poselib_image_path(it["full"]) or poselib_image_path(it["thumb"])
    if not src:
        return None, "该姿势的原图文件不存在"
    ext = src.suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        ext = ".png"
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", pid) or uuid.uuid4().hex[:8]
    name = f"pose_{safe_id}{ext}"
    target = UPLOAD_DIR / name
    if not target.exists():
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        try:
            with UPLOADS_META_LOCK:
                meta = load_uploads_meta()
                if "姿势" in meta["categories"] and not meta["assign"].get(name):
                    meta["assign"][name] = ["姿势"]
                    save_uploads_meta(meta)
        except Exception:
            pass
    st = target.stat()
    return {
        "name": name,
        "path": str(target),
        "url": "/uploads/" + urllib.parse.quote(name),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        "mtime_ms": int(st.st_mtime * 1000),
        "size_kb": round(st.st_size / 1024, 1),
        "cats": load_uploads_meta()["assign"].get(name, []),
    }, None


# ---------- JSON 导入：参考图 + 提示词（支持每段单独指定参考图） ----------
def _upload_item(p):
    st = p.stat()
    return {
        "name": p.name,
        "path": str(p),
        "url": "/uploads/" + urllib.parse.quote(p.name),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        "mtime_ms": int(st.st_mtime * 1000),
        "size_kb": round(st.st_size / 1024, 1),
        "cats": load_uploads_meta()["assign"].get(p.name, []),
    }


def resolve_photo_ref(ref):
    """把 JSON 中的参考图引用解析为已上传图片条目。
    支持：姿态库姿势 id（如 full_sexy_P001_diag）、uploads 中的文件名、本地图片绝对/相对路径。"""
    ref = as_text(ref).strip()
    if not ref:
        return None
    has_sep = bool(re.search(r"[\\/]", ref))
    if not has_sep and "." not in ref:
        item, _err = import_poselib_pose(ref)
        if item:
            return item
    if has_sep:
        p = Path(ref)
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            try:
                rp = p.resolve()
                if rp.parent == UPLOAD_DIR.resolve():
                    return _upload_item(rp)
            except Exception:
                pass
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            data = p.read_bytes()
            raw_name = re.sub(r"[/\\]+", "_", p.name)
            if raw_name and ".." not in raw_name:
                exact = UPLOAD_DIR / raw_name
                if exact.is_file():
                    try:
                        if exact.read_bytes() == data:
                            return _upload_item(exact)
                    except OSError:
                        pass
                else:
                    exact.write_bytes(data)
                    return _upload_item(exact)
            h = hashlib.sha1(data).hexdigest()[:8]
            safe_stem = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", p.stem).strip("_")[:40] or "img"
            target = UPLOAD_DIR / f"{safe_stem}_{h}{p.suffix.lower()}"
            if not target.exists():
                target.write_bytes(data)
            return _upload_item(target)
    name = ref.replace("\\", "/").rsplit("/", 1)[-1]
    if name and ".." not in name:
        cand = UPLOAD_DIR / name
        if cand.is_file():
            return _upload_item(cand)
        if not has_sep:
            # 兼容写成 pose_xxx.png 或 xxx.png 的姿态库 id
            stem = re.sub(r"\.(jpg|jpeg|png|webp|bmp)$", "", name, flags=re.IGNORECASE)
            stem = re.sub(r"^pose_", "", stem)
            if stem and stem != ref:
                item, _err = import_poselib_pose(stem)
                if item:
                    return item
    return None


def _ref_list(v):
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    out = []
    for x in v:
        s = as_text(x).strip()
        if s:
            out.append(s)
    return out


def normalize_import_json(obj):
    """解析导入 JSON：统一提取提示词与参考图（全局 photos + 每段 segment_photos）。"""
    if isinstance(obj, list):
        obj = {"segments": obj}
    if not isinstance(obj, dict):
        return None, ["JSON 格式不正确：需要对象或数组"]
    warnings = []
    missing = []
    cache = {}

    def resolve_many(refs, where):
        items = []
        for idx, r in enumerate(refs, 1):
            if r in cache:
                item = cache[r]
            else:
                item = resolve_photo_ref(r)
                cache[r] = item
            if item:
                items.append(item)
            else:
                warnings.append(r)
                missing.append({"where": where, "slot": idx, "ref": r})
        return items

    photos = resolve_many(_ref_list(obj.get("photos") or obj.get("images") or obj.get("refs") or []), "全局参考图")
    raw_segs = obj.get("segments")
    if raw_segs is None:
        raw_segs = obj.get("parts") or obj.get("prompts") or obj.get("shots")
    if not isinstance(raw_segs, list) or not raw_segs:
        single = obj.get("prompt") or obj.get("text") or ""
        raw_segs = [single] if single else []
    prompts, seg_photos = [], []
    for s in raw_segs:
        if isinstance(s, dict):
            txt = as_text(s.get("prompt") or s.get("text") or s.get("content") or "").strip()
            refs = _ref_list(s.get("photos") or s.get("images") or s.get("refs") or [])
        else:
            txt = as_text(s).strip()
            refs = []
        if not txt and not refs:
            continue
        if len(prompts) >= MAX_CHAIN:
            break
        seg_no = len(prompts) + 1
        prompts.append(txt)
        seg_photos.append(resolve_many(refs, f"第 {seg_no} 段"))
    if not any(prompts) and not photos and not any(seg_photos):
        if warnings:
            return None, ["未找到 JSON 中引用的参考图：" + "、".join(dict.fromkeys(warnings))]
        return None, ["JSON 中没有可导入的提示词或参考图"]
    frames = obj.get("frames")
    try:
        frames = int(frames) if frames is not None else None
    except (TypeError, ValueError):
        frames = None

    def _bool(v):
        if v is None:
            return None
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "on", "yes")
        return bool(v)

    mode = as_text(obj.get("mode") or "").strip().lower()
    if mode not in ("ref", "i2v", "t2v"):
        mode = ""
    return {
        "name": as_text(obj.get("name") or "").strip(),
        "title": as_text(obj.get("title") or "").strip()[:80],
        "mode": mode,
        "frames": frames,
        "merge": _bool(obj.get("merge")),
        "chain_continue": _bool(obj.get("chain_continue")),
        "segments": prompts,
        "photos": photos,
        "segment_photos": seg_photos,
        "warnings": list(dict.fromkeys(warnings)),
        "missing": missing,
    }, []


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, content_type=None):
        try:
            path = Path(path).resolve()
        except Exception:
            self.send_error(404)
            return
        if not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        ctype = content_type
        if not ctype:
            ext = path.suffix.lower().lstrip(".")
            ctype = {"mp4": "video/mp4", "png": "image/png", "jpg": "image/jpeg",
                     "jpeg": "image/jpeg", "webp": "image/webp", "bmp": "image/bmp"}.get(ext, "application/octet-stream")
            if ext in ("png", "jpg", "jpeg", "webp", "bmp"):
                try:
                    with open(path, "rb") as hf:
                        head = hf.read(12)
                    if head.startswith(b"\x89PNG\r\n\x1a\n"):
                        ctype = "image/png"
                    elif head.startswith(b"\xff\xd8\xff"):
                        ctype = "image/jpeg"
                    elif len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                        ctype = "image/webp"
                    elif head.startswith(b"BM"):
                        ctype = "image/bmp"
                except OSError:
                    pass
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        partial = False
        if rng and rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                a, b = m.groups()
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                elif b:
                    start = max(0, size - int(b))
                partial = True
        if start > end or start >= size:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            if path in ("/", "/index.html"):
                self.send_file(UI_DIR / "index.html", "text/html; charset=utf-8")
            elif path == "/api/ping":
                self.send_json({"app": "tela-studio"})
            elif path == "/api/state":
                snap, qv, tv = current_state_snapshot()
                umeta = load_uploads_meta()
                self.send_json({
                    "job": snap,
                    "queue": qv,
                    "trash": tv,
                    "doctor": get_doctor(),
                    "history": list_history(),
                    "chains": list_chains(),
                    "sources": list_sources(),
                    "uploads": list_uploads(),
                    "upload_categories": umeta["categories"],
                    "upload_pinned": umeta["pinned"],
                    "prompts": load_prompts(),
                })
            elif path == "/api/job":
                snap, qv, tv = current_state_snapshot()
                self.send_json({
                    "job": snap,
                    "queue": qv,
                    "trash": tv,
                })
            elif path == "/api/history":
                self.send_json({"history": list_history(), "chains": list_chains(), "sources": list_sources()})
            elif path == "/api/history/prompt":
                qs = urllib.parse.parse_qs(parsed.query)
                kind = (qs.get("kind") or ["single"])[0]
                key = (qs.get("key") or [""])[0]
                info = get_history_prompt(kind, key)
                if info is None:
                    self.send_json({"error": "缺少历史记录标识"}, 400)
                    return
                self.send_json(info)
            elif path == "/api/prompts":
                self.send_json({"prompts": load_prompts()})
            elif path == "/api/uploads":
                umeta = load_uploads_meta()
                self.send_json({"uploads": list_uploads(), "categories": umeta["categories"], "pinned": umeta["pinned"]})
            elif path == "/api/poselib/poses":
                qs = urllib.parse.parse_qs(parsed.query)

                def q1(k, default=""):
                    return (qs.get(k) or [default])[0]

                try:
                    limit = max(1, min(200, int(q1("limit", "60"))))
                    offset = max(0, int(q1("offset", "0")))
                except ValueError:
                    limit, offset = 60, 0
                self.send_json(search_poselib(q1("q"), q1("system"), q1("category"), limit, offset))
            elif path == "/api/poselib/image":
                qs = urllib.parse.parse_qs(parsed.query)
                target = poselib_image_path((qs.get("f") or [""])[0])
                if not target:
                    self.send_error(404)
                    return
                self.send_file(target)
            elif path == "/prompt_import_template.txt":
                self.send_file(UI_DIR / "prompt_import_template.txt", "text/plain; charset=utf-8")
            elif path == "/prompt_import_template.json":
                self.send_file(UI_DIR / "prompt_import_template.json", "application/json; charset=utf-8")
            elif path.startswith("/files/"):
                name = path[len("/files/"):]
                if "/" in name or "\\" in name or ".." in name:
                    self.send_error(400)
                    return
                self.send_file(OUT_DIR / name)
            elif path.startswith("/segments/"):
                rel = path[len("/segments/"):]
                parts = rel.split("/")
                if len(parts) != 2 or any((not p) or ("/" in p) or ("\\" in p) or (".." in p) for p in parts):
                    self.send_error(400)
                    return
                root = SEG_DIR.resolve()
                target = (SEG_DIR / parts[0] / parts[1]).resolve()
                if not str(target).startswith(str(root) + os.sep):
                    self.send_error(400)
                    return
                self.send_file(target)
            elif path.startswith("/uploads/"):
                name = path[len("/uploads/"):]
                if "/" in name or "\\" in name or ".." in name:
                    self.send_error(400)
                    return
                self.send_file(UPLOAD_DIR / name)
            else:
                self.send_error(404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        global CURRENT
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            if path == "/api/upload":
                raw_name = (qs.get("name") or ["upload.jpg"])[0]
                ext = Path(raw_name).suffix.lower()
                if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
                    ext = ".jpg"
                name = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6] + ext
                target = UPLOAD_DIR / name
                target.write_bytes(body)
                st = target.stat()
                self.send_json({
                    "name": name,
                    "path": str(target),
                    "url": "/uploads/" + urllib.parse.quote(name),
                    "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                    "mtime_ms": int(st.st_mtime * 1000),
                })
            elif path == "/api/poselib/import":
                data = json.loads(body.decode("utf-8") or "{}")
                item, err = import_poselib_pose(data.get("id"))
                if err:
                    self.send_json({"error": err}, 404)
                    return
                self.send_json({"ok": True, "item": item})
            elif path == "/api/import/json":
                data = json.loads(body.decode("utf-8") or "{}")
                obj = data.get("json") if isinstance(data, dict) and "json" in data else data
                plan, errs = normalize_import_json(obj)
                if plan is None:
                    self.send_json({"error": "；".join(errs)}, 400)
                    return
                self.send_json({"ok": True, "plan": plan})
            elif path == "/api/render":
                req = json.loads(body.decode("utf-8") or "{}")
                force_queue = bool(req.pop("queue_only", False))
                job = Job(req)
                if force_queue:
                    with CURRENT_LOCK:
                        job.status = "queued"
                        job.phase = "排队中"
                        QUEUE.append(job)
                        started, pos = False, len(QUEUE)
                else:
                    started, pos = enqueue_job(job)
                cur_snap, qv, tv = current_state_snapshot()
                self.send_json({
                    "job": job.snapshot() if started else cur_snap,
                    "queued": not started,
                    "position": pos,
                    "queue": qv,
                    "trash": tv,
                })
            elif path == "/api/queue/start":
                started_job = None
                with CURRENT_LOCK:
                    if CURRENT and CURRENT.status in ("starting", "running"):
                        self.send_json({"error": "当前已有任务在运行"}, 409)
                        return
                    if not QUEUE:
                        self.send_json({"error": "队列为空"}, 400)
                        return
                    nxt = QUEUE.pop(0)
                    nxt.status = "starting"
                    nxt.phase = "准备中"
                    CURRENT = nxt
                    nxt.thread = threading.Thread(target=run_job, args=(nxt,), daemon=True)
                    nxt.thread.start()
                    started_job = nxt
                    qv = [q.view() for q in QUEUE]
                    tv = [trash_view(t) for t in TRASH]
                self.send_json({"ok": True, "job": started_job.snapshot(), "queue": qv, "trash": tv})
            elif path == "/api/queue/reorder":
                data = json.loads(body.decode("utf-8") or "{}")
                ids = data.get("ids")
                if not isinstance(ids, list):
                    self.send_json({"error": "缺少顺序列表"}, 400)
                    return
                with CURRENT_LOCK:
                    by_id = {q.id: q for q in QUEUE}
                    new_q = [by_id[i] for i in ids if i in by_id]
                    want = set(ids)
                    for q in QUEUE:
                        if q.id not in want:
                            new_q.append(q)
                    QUEUE[:] = new_q
                    qv = [q.view() for q in QUEUE]
                self.send_json({"ok": True, "queue": qv, "trash": [trash_view(t) for t in TRASH]})
            elif path in ("/api/queue/update", "/api/trash/update"):
                data = json.loads(body.decode("utf-8") or "{}")
                jid = as_text(data.get("id")).strip()
                is_trash = path.startswith("/api/trash")
                found = False
                with CURRENT_LOCK:
                    if is_trash:
                        t = next((x for x in TRASH if x.get("id") == jid), None)
                        if t is not None:
                            req_dict = t.setdefault("req", {})
                            if not isinstance(req_dict, dict):
                                req_dict = {}
                                t["req"] = req_dict
                            t["title"] = _apply_edits(req_dict, t.get("title", ""), data)
                            found = True
                    else:
                        q = next((x for x in QUEUE if x.id == jid), None)
                        if q is not None:
                            q.title = _apply_edits(q.req, q.title, data)
                            try:
                                q.seg_total = max(1, min(MAX_CHAIN, int(q.req.get("chain", 1) or 1)))
                            except (TypeError, ValueError):
                                q.seg_total = 1
                            found = True
                    qv = [q.view() for q in QUEUE]
                    tv = [trash_view(t) for t in TRASH]
                if not found:
                    self.send_json({"error": "找不到该任务"}, 404)
                    return
                self.send_json({"ok": True, "queue": qv, "trash": tv})
            elif path == "/api/queue/remove":
                data = json.loads(body.decode("utf-8") or "{}")
                jid = as_text(data.get("id")).strip()
                with CURRENT_LOCK:
                    idx = next((i for i, q in enumerate(QUEUE) if q.id == jid), None)
                    if idx is None:
                        self.send_json({"error": "队列中找不到该任务"}, 404)
                        return
                    q = QUEUE.pop(idx)
                    TRASH.append({
                        "id": q.id,
                        "title": q.title,
                        "frames": q.frames,
                        "created": q.created,
                        "trash_ts": time.time(),
                        "req": q.req,
                    })
                    qv = [x.view() for x in QUEUE]
                    tv = [trash_view(t) for t in TRASH]
                self.send_json({"ok": True, "queue": qv, "trash": tv})
            elif path == "/api/trash/restore":
                data = json.loads(body.decode("utf-8") or "{}")
                jid = as_text(data.get("id")).strip()
                with CURRENT_LOCK:
                    idx = next((i for i, t in enumerate(TRASH) if t.get("id") == jid), None)
                    if idx is None:
                        self.send_json({"error": "删除列表中找不到该任务"}, 404)
                        return
                    t = TRASH.pop(idx)
                    req_copy = dict(t.get("req") or {})
                    if t.get("title") and not req_copy.get("title"):
                        req_copy["title"] = t.get("title")
                    job = Job(req_copy)
                    job.id = t.get("id") or job.id
                    job.created = t.get("created", time.time())
                    job.status = "queued"
                    job.phase = "排队中"
                    QUEUE.append(job)
                    qv = [x.view() for x in QUEUE]
                    tv = [trash_view(x) for x in TRASH]
                self.send_json({"ok": True, "queue": qv, "trash": tv})
            elif path == "/api/trash/delete":
                data = json.loads(body.decode("utf-8") or "{}")
                jid = as_text(data.get("id")).strip()
                with CURRENT_LOCK:
                    before = len(TRASH)
                    TRASH[:] = [t for t in TRASH if t.get("id") != jid]
                    if len(TRASH) == before:
                        self.send_json({"error": "删除列表中找不到该任务"}, 404)
                        return
                    qv = [q.view() for q in QUEUE]
                    tv = [trash_view(t) for t in TRASH]
                self.send_json({"ok": True, "queue": qv, "trash": tv})
            elif path == "/api/cancel":
                with CURRENT_LOCK:
                    job = CURRENT
                    proc = None
                    if job and job.status in ("starting", "running"):
                        job.cancelled = True
                        job.status = "cancelled"
                        job.phase = "正在停止…"
                        proc = job.proc
                if job and job.cancelled:
                    try:
                        if proc and os.name == "nt":
                            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                           capture_output=True, timeout=15, creationflags=NO_WINDOW)
                        elif proc:
                            proc.kill()
                    except Exception:
                        pass
                    job.add_log("[已停止] 用户手动停止任务")
                snap = job.snapshot() if job else None
                self.send_json({"ok": True, "job": snap})
            elif path == "/api/prompts/save":
                data = json.loads(body.decode("utf-8") or "{}")
                name = (data.get("name") or "").strip()
                text = data.get("text") or ""
                mode = data.get("mode") or "ref"
                pid = data.get("id") or ""
                if not name:
                    self.send_json({"error": "请填写提示词名称"}, 400)
                    return
                with PROMPTS_LOCK:
                    items = load_prompts()
                    if pid:
                        found = False
                        for it in items:
                            if it.get("id") == pid:
                                it["name"] = name
                                it["mode"] = mode
                                it["text"] = text
                                found = True
                                break
                        if not found:
                            items.append({"id": uuid.uuid4().hex[:10], "name": name, "mode": mode, "text": text})
                    else:
                        items.append({"id": uuid.uuid4().hex[:10], "name": name, "mode": mode, "text": text})
                    save_prompts(items)
                self.send_json({"ok": True, "prompts": items})
            elif path == "/api/prompts/delete":
                data = json.loads(body.decode("utf-8") or "{}")
                pid = data.get("id") or ""
                with PROMPTS_LOCK:
                    items = [it for it in load_prompts() if it.get("id") != pid]
                    save_prompts(items)
                self.send_json({"ok": True, "prompts": items})
            elif path == "/api/uploads/delete":
                data = json.loads(body.decode("utf-8") or "{}")
                names = data.get("names")
                if not isinstance(names, list):
                    names = [data.get("name") or ""]
                in_use_names = set()
                with CURRENT_LOCK:
                    active_jobs = list(QUEUE)
                    if CURRENT and CURRENT.status in ("starting", "running"):
                        active_jobs.append(CURRENT)
                    for aj in active_jobs:
                        r = aj.req or {}
                        refs = list(r.get("photos") or [])
                        if r.get("photo"):
                            refs.append(r.get("photo"))
                        for seg in (r.get("segment_photos") or []):
                            if isinstance(seg, list):
                                refs.extend(seg)
                        for p in refs:
                            bn = os.path.basename(as_text(p).strip())
                            if bn:
                                in_use_names.add(bn)
                blocked = [os.path.basename(str(raw or "")) for raw in names if os.path.basename(str(raw or "")) in in_use_names]
                if blocked:
                    self.send_json({
                        "error": "以下图片正在被运行中或排队中的任务使用，无法删除：" + "、".join(dict.fromkeys(blocked)),
                        "in_use": list(dict.fromkeys(blocked)),
                    }, 409)
                    return
                deleted = []
                root = UPLOAD_DIR.resolve()
                for raw in names:
                    name = os.path.basename(str(raw or ""))
                    if not name or name in (".", ".."):
                        continue
                    target = (UPLOAD_DIR / name).resolve()
                    if str(target).startswith(str(root) + os.sep) and target.is_file():
                        target.unlink()
                        deleted.append(name)
                if deleted:
                    with UPLOADS_META_LOCK:
                        meta = load_uploads_meta()
                        for name in deleted:
                            meta["assign"].pop(name, None)
                        save_uploads_meta(meta)
                umeta = load_uploads_meta()
                self.send_json({"ok": True, "deleted": deleted, "uploads": list_uploads(), "categories": umeta["categories"], "pinned": umeta["pinned"]})
            elif path == "/api/uploads/categories":
                data = json.loads(body.decode("utf-8") or "{}")
                raw_cats = data.get("categories")
                if not isinstance(raw_cats, list):
                    self.send_json({"error": "缺少分类列表"}, 400)
                    return
                rename_info = data.get("rename") if isinstance(data.get("rename"), dict) else None
                rename_from = as_text(rename_info.get("from")).strip()[:20] if rename_info else ""
                rename_to = as_text(rename_info.get("to")).strip()[:20] if rename_info else ""
                raw_pinned = data.get("pinned") if isinstance(data.get("pinned"), list) else None
                with UPLOADS_META_LOCK:
                    meta = load_uploads_meta()
                    cats = list(dict.fromkeys(as_text(c).strip()[:20] for c in raw_cats if as_text(c).strip()))[:50]
                    meta["categories"] = cats
                    base_pinned = raw_pinned if raw_pinned is not None else meta.get("pinned", [])
                    mapped_pinned = [rename_to if (rename_from and rename_to and x == rename_from) else x for x in base_pinned]
                    meta["pinned"] = [x for x in dict.fromkeys(as_text(c).strip()[:20] for c in mapped_pinned if as_text(c).strip()) if x in cats]
                    assign = {}
                    for k, v in meta["assign"].items():
                        mapped = [rename_to if (rename_from and rename_to and x == rename_from) else x for x in v]
                        vs = [x for x in dict.fromkeys(mapped) if x in cats]
                        if vs:
                            assign[k] = vs
                    meta["assign"] = assign
                    save_uploads_meta(meta)
                self.send_json({"ok": True, "categories": cats, "pinned": meta["pinned"], "uploads": list_uploads()})
            elif path == "/api/uploads/categories/assign":
                data = json.loads(body.decode("utf-8") or "{}")
                names = data.get("names") if isinstance(data.get("names"), list) else [data.get("name") or ""]
                has_delta = isinstance(data.get("add"), list) or isinstance(data.get("remove"), list)
                raw_cats = data.get("categories") if isinstance(data.get("categories"), list) else []
                raw_add = data.get("add") if isinstance(data.get("add"), list) else []
                raw_rem = data.get("remove") if isinstance(data.get("remove"), list) else []
                with UPLOADS_META_LOCK:
                    meta = load_uploads_meta()
                    valid_set = set(meta["categories"])
                    cats = [x for x in dict.fromkeys(as_text(c).strip() for c in raw_cats if as_text(c).strip()) if x in valid_set]
                    add_cats = [x for x in dict.fromkeys(as_text(c).strip() for c in raw_add if as_text(c).strip()) if x in valid_set]
                    rem_set = {as_text(c).strip() for c in raw_rem if as_text(c).strip()}
                    changed = 0
                    for raw in names:
                        name = os.path.basename(as_text(raw).strip())
                        if not name or not (UPLOAD_DIR / name).is_file():
                            continue
                        if has_delta:
                            cur = [x for x in meta["assign"].get(name, []) if x in valid_set and x not in rem_set]
                            for a in add_cats:
                                if a not in cur:
                                    cur.append(a)
                            new_cats = cur
                        else:
                            new_cats = cats
                        if new_cats:
                            meta["assign"][name] = new_cats
                        else:
                            meta["assign"].pop(name, None)
                        changed += 1
                    save_uploads_meta(meta)
                self.send_json({"ok": True, "changed": changed, "categories": meta["categories"], "pinned": meta["pinned"], "uploads": list_uploads()})
            elif path == "/api/uploads/replace":
                raw_name = os.path.basename(as_text((qs.get("name") or [""])[0]).strip())
                if not raw_name:
                    self.send_json({"error": "缺少图片名称"}, 400)
                    return
                root = UPLOAD_DIR.resolve()
                target = (UPLOAD_DIR / raw_name).resolve()
                if not (str(target).startswith(str(root) + os.sep) and target.is_file()):
                    self.send_json({"error": "找不到要替换的图片"}, 404)
                    return
                if not body:
                    self.send_json({"error": "图片内容为空"}, 400)
                    return
                # 若新图片格式与原文件扩展名不一致，尽量转码成与原扩展名一致的格式，避免原生读取器按后缀解析失败
                ext = target.suffix.lower()
                out_bytes = body
                actual_ext = ""
                if body.startswith(b"\x89PNG\r\n\x1a\n"):
                    actual_ext = ".png"
                elif body.startswith(b"\xff\xd8\xff"):
                    actual_ext = ".jpg"
                elif len(body) >= 12 and body[:4] == b"RIFF" and body[8:12] == b"WEBP":
                    actual_ext = ".webp"
                elif body.startswith(b"BM"):
                    actual_ext = ".bmp"
                norm_target_ext = ".jpg" if ext == ".jpeg" else ext
                if actual_ext and actual_ext != norm_target_ext:
                    try:
                        from PIL import Image
                        im = Image.open(io.BytesIO(body))
                        buf = io.BytesIO()
                        fmt_map = {".jpg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".bmp": "BMP"}
                        fmt = fmt_map.get(norm_target_ext)
                        if fmt:
                            if fmt in ("JPEG", "BMP") and im.mode not in ("RGB", "L"):
                                im = im.convert("RGB")
                            save_kw = {"quality": 95} if fmt == "JPEG" else {}
                            im.save(buf, format=fmt, **save_kw)
                            out_bytes = buf.getvalue()
                    except Exception:
                        pass
                target.write_bytes(out_bytes)
                umeta = load_uploads_meta()
                self.send_json({
                    "ok": True,
                    "item": _upload_item(target),
                    "uploads": list_uploads(),
                    "categories": umeta["categories"],
                    "pinned": umeta["pinned"],
                })
            elif path == "/api/openfolder":
                if os.name == "nt":
                    os.startfile(str(OUT_DIR))
                self.send_json({"ok": True})
            elif path == "/api/rename":
                data = json.loads(body.decode("utf-8") or "{}")
                kind = as_text(data.get("kind")).strip()
                key = as_text(data.get("name")).strip()
                title = as_text(data.get("title")).strip()[:80]
                if not key:
                    self.send_json({"error": "缺少名称参数"}, 400)
                    return
                if kind == "chain":
                    cid = os.path.basename(key)
                    mf = SEG_DIR / cid / "manifest.json"
                    if not mf.is_file():
                        self.send_json({"error": "找不到该续写任务记录"}, 404)
                        return
                    try:
                        m = json.loads(mf.read_text(encoding="utf-8"))
                    except Exception:
                        self.send_json({"error": "记录文件损坏"}, 500)
                        return
                    m["title"] = title
                    try:
                        mf.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception as e:
                        self.send_json({"error": "保存标题失败：" + str(e)}, 500)
                        return
                    self.send_json({"ok": True, "title": title})
                    return
                name = os.path.basename(key)
                target = (OUT_DIR / name).resolve()
                root = OUT_DIR.resolve()
                if not (str(target).startswith(str(root) + os.sep) and target.is_file()):
                    self.send_json({"error": "找不到该视频文件"}, 404)
                    return
                set_single_title(name, title)
                self.send_json({"ok": True, "title": title})
            elif path == "/api/openpath":
                data = json.loads(body.decode("utf-8") or "{}")
                raw = as_text(data.get("path")).strip()
                if not raw:
                    self.send_json({"error": "缺少路径参数"}, 400)
                    return
                root = OUT_DIR.resolve()
                target = Path(raw).resolve()
                if not (str(target) == str(root) or str(target).startswith(str(root) + os.sep)):
                    self.send_json({"error": "路径不在输出目录内"}, 400)
                    return
                if not target.exists():
                    self.send_json({"error": "路径不存在：" + str(target)}, 404)
                    return
                if os.name == "nt":
                    if target.is_file():
                        subprocess.Popen(["explorer", f"/select,{target}"])
                    else:
                        os.startfile(str(target))
                self.send_json({"ok": True, "path": str(target)})
            elif path == "/api/history/prompt/save":
                data = json.loads(body.decode("utf-8") or "{}")
                info, err, code = save_history_prompt(data)
                if err:
                    self.send_json({"error": err}, code)
                    return
                self.send_json(info)
            elif path == "/api/history/resume":
                data = json.loads(body.decode("utf-8") or "{}")
                cid = os.path.basename(as_text(data.get("id") or data.get("key") or "").strip())
                force_queue = bool(data.get("queue_only", False))
                req, extra, err, code, need_photos = _build_req_from_history("chain", cid, data, is_resume=True)
                if err:
                    payload = {"error": err}
                    if need_photos:
                        payload["need_photos"] = True
                    self.send_json(payload, code)
                    return
                with CURRENT_LOCK:
                    if CURRENT and CURRENT.status in ("starting", "running") and CURRENT.id == cid:
                        self.send_json({"error": "该分段任务正在运行中，请勿重复继续生成"}, 409)
                        return
                    if any(q.id == cid for q in QUEUE):
                        self.send_json({"error": "该分段任务已在生成队列中，请勿重复添加"}, 409)
                        return
                    if cid in MERGING_CHAINS:
                        self.send_json({"error": "该任务正在拼接中，请稍候"}, 409)
                        return
                    job = Job(req)
                    if force_queue or (CURRENT and CURRENT.status in ("starting", "running")):
                        job.status = "queued"
                        job.phase = "排队中"
                        QUEUE.append(job)
                        started, pos = False, len(QUEUE)
                    else:
                        job.status = "starting"
                        job.phase = "准备中"
                        CURRENT = job
                        job.thread = threading.Thread(target=run_job, args=(job,), daemon=True)
                        job.thread.start()
                        started, pos = True, 0
                cur_snap, qv, tv = current_state_snapshot()
                self.send_json({
                    "ok": True,
                    "job": job.snapshot() if started else cur_snap,
                    "queued": not started,
                    "position": pos,
                    "queue": qv,
                    "trash": tv,
                    "used_fallback_photos": extra["used_fallback_photos"],
                    "resume_from": extra["resume_from"],
                    "total_segs": extra["total_segs"],
                })
            elif path == "/api/history/regenerate":
                data = json.loads(body.decode("utf-8") or "{}")
                kind = as_text(data.get("kind") or "single").strip()
                key = as_text(data.get("key") or data.get("id") or "").strip()
                force_queue = bool(data.get("queue_only", False))
                req, extra, err, code, need_photos = _build_req_from_history(kind, key, data, is_resume=False)
                if err:
                    payload = {"error": err}
                    if need_photos:
                        payload["need_photos"] = True
                    self.send_json(payload, code)
                    return
                job = Job(req)
                if force_queue:
                    with CURRENT_LOCK:
                        job.status = "queued"
                        job.phase = "排队中"
                        QUEUE.append(job)
                        started, pos = False, len(QUEUE)
                else:
                    started, pos = enqueue_job(job)
                cur_snap, qv, tv = current_state_snapshot()
                self.send_json({
                    "ok": True,
                    "job": job.snapshot() if started else cur_snap,
                    "queued": not started,
                    "position": pos,
                    "queue": qv,
                    "trash": tv,
                    "used_fallback_photos": extra["used_fallback_photos"],
                    "seed": extra["seed"],
                    "total_segs": extra["total_segs"],
                })
            elif path == "/api/chain/merge":
                data = json.loads(body.decode("utf-8") or "{}")
                cid = os.path.basename(as_text(data.get("id")).strip())
                if not cid or cid in (".", ".."):
                    self.send_json({"error": "缺少任务编号"}, 400)
                    return
                with CURRENT_LOCK:
                    if CURRENT and CURRENT.status in ("starting", "running"):
                        self.send_json({"error": "已有任务在运行，请等待完成后再拼接"}, 409)
                        return
                    if cid in MERGING_CHAINS:
                        self.send_json({"error": "该任务正在拼接中，请稍候"}, 409)
                        return
                    MERGING_CHAINS.add(cid)
                try:
                    d = SEG_DIR / cid
                    mf = d / "manifest.json"
                    if not mf.is_file():
                        self.send_json({"error": "找不到该续写任务的分段记录"}, 404)
                        return
                    try:
                        m = json.loads(mf.read_text(encoding="utf-8"))
                    except Exception:
                        self.send_json({"error": "分段记录损坏"}, 500)
                        return
                    raw_segs = m.get("segments") or []
                    try:
                        raw_segs = sorted(raw_segs, key=lambda s: int(s.get("index", 0)))
                    except Exception:
                        pass
                    seg_files = []
                    seen_names = set()
                    for s in raw_segs:
                        name = os.path.basename(str(s.get("name") or ""))
                        f = d / name
                        if name and name not in seen_names and f.is_file() and f.stat().st_size > 0:
                            seen_names.add(name)
                            seg_files.append(f)
                    for fp in sorted(d.glob("seg_*.mp4")):
                        if fp.name not in seen_names and fp.is_file() and fp.stat().st_size > 0:
                            seen_names.add(fp.name)
                            seg_files.append(fp)
                    if not seg_files:
                        self.send_json({"error": "没有可拼接的分段视频文件"}, 400)
                        return
                    if len(seg_files) == 1:
                        self.send_json({"error": "只有 1 段视频，无需拼接"}, 400)
                        return
                    out_name = f"render_{cid}.mp4"
                    out_file = OUT_DIR / out_name
                    ok, msg = merge_segments(seg_files, out_file)
                    if not ok or not out_file.exists():
                        self.send_json({"error": "拼接失败：" + (msg or "ffmpeg 出错")}, 500)
                        return
                    m["merge"] = True
                    m["final"] = out_name
                    m["fade"] = 0.0
                    m["segments"] = [{"index": idx, "name": f.name} for idx, f in enumerate(seg_files, 1)]
                    try:
                        planned = int(m.get("seg_total") or len(seg_files))
                    except (TypeError, ValueError):
                        planned = len(seg_files)
                    if len(seg_files) >= planned:
                        m["status"] = "done"
                    elif m.get("status") == "running":
                        m["status"] = "interrupted"
                    try:
                        _atomic_write_text(mf, json.dumps(m, ensure_ascii=False, indent=2))
                    except Exception:
                        pass
                finally:
                    with CURRENT_LOCK:
                        MERGING_CHAINS.discard(cid)
                self.send_json({
                    "ok": True,
                    "id": cid,
                    "final": out_name,
                    "url": "/files/" + urllib.parse.quote(out_name),
                })
            else:
                self.send_error(404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)


class AppServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def _existing_instance(port):
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == "tela-studio"
    except Exception:
        return False


def _should_open_browser():
    if os.environ.get("TELA_GUI_NO_BROWSER") == "1":
        return False
    return os.environ.get("TELA_GUI_OPEN_BROWSER") == "1"


def main():
    port = int(os.environ.get("TELA_GUI_PORT", "7860"))
    if _existing_instance(port):
        url = f"http://127.0.0.1:{port}"
        print(f"Tela Studio already running at {url}")
        if _should_open_browser():
            webbrowser.open(url)
        return
    server = None
    for p in range(port, port + 12):
        try:
            server = AppServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    if server is None:
        print("No free port found")
        sys.exit(1)
    url = f"http://127.0.0.1:{port}"
    print(f"Tela Studio running at {url}")
    if _should_open_browser():
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
