# -*- coding: utf-8 -*-
"""nvidia-smi 采样与 GPU 使用情况统计。"""
import csv
import os
import subprocess
import threading
import time

from .config import GPU_CSV_HEADER, GPU_LOG_DIR, GPU_QUERY, GPU_SAMPLE_INTERVAL, GPU_SMI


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
    t0 = time.time()

    def loop():
        f = None
        writer = None
        try:
            f = open(log_path, "w", newline="", encoding="utf-8")
            writer = csv.writer(f)
            writer.writerow(GPU_CSV_HEADER)
            f.flush()
        except OSError:
            f = None
            writer = None
        try:
            while True:
                s = sample_gpu_once()
                if s is not None:
                    with job.lock:
                        phase = job.phase
                        has_proc = 1 if job.proc is not None else 0
                    row = [
                        round(time.time() - t0, 2), phase,
                        has_proc,
                        s["util_gpu"], s["util_mem"], s["mem_used"], s["mem_total"],
                        s["power"], s["temp"], s["pcie_gen"], s["pcie_width"], s["sm_mhz"],
                    ]
                    with job.lock:
                        job.gpu_samples.append(row)
                        if len(job.gpu_samples) > 20000:
                            job.gpu_samples = job.gpu_samples[-10000:]
                    if writer is not None and f is not None:
                        try:
                            writer.writerow(row)
                            f.flush()
                        except (OSError, ValueError):
                            pass
                if stop.wait(GPU_SAMPLE_INTERVAL):
                    break
        finally:
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass

    job._gpu_thread = threading.Thread(target=loop, daemon=True)
    job._gpu_thread.start()
    return stop


def stop_gpu_monitor(job, stop):
    stop.set()
    th = getattr(job, "_gpu_thread", None)
    if th is not None:
        th.join(timeout=8)
    with job.lock:
        rows = list(job.gpu_samples)
    if not rows:
        with job.lock:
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
    with job.lock:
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
