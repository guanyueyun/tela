# -*- coding: utf-8 -*-
"""渲染任务对象：进度解析与状态快照。"""
import os
import re
import threading
import time
import uuid

from .config import MAX_CHAIN, MAX_FRAMES
from .utils import as_text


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
        self.seamless = False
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

    def set_proc(self, proc):
        with self.lock:
            if self.cancelled or self.status == "cancelled":
                return False
            self.proc = proc
            return True

    def clear_proc(self):
        with self.lock:
            self.proc = None

    def mark_cancelled(self, phase="正在停止…"):
        with self.lock:
            self.cancelled = True
            self.status = "cancelled"
            if phase is not None:
                self.phase = phase
            return self.proc

    def mark_running(self):
        with self.lock:
            if not self.cancelled and self.status != "cancelled":
                self.status = "running"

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
        m = re.search(r"\bshot i=(\d+)/(\d+)\s+frames=(\d+)", line)
        if m:
            i, n = int(m.group(1)), int(m.group(2))
            self.seg_total = n
            self.seg_index = min(n, i + 1) if i < n else n
            self.percent = min(99.0, 100.0 * i / max(1, n))
            self.local_percent = 0.0
            self.units_done = 0
            self.units_total = 0
            self.windows = 1
            self.steps = 0
            self.phase = (
                f"第 {i}/{n} 段 · 完成"
                if i >= n
                else f"第 {i}/{n} 段 · 完成，准备第 {i + 1} 段…"
            )
            if not self.cancelled:
                self.status = "running"
            return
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
