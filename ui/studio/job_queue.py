# -*- coding: utf-8 -*-
"""任务调度：启动、排队、推进队列与删除列表视图。"""
import threading
import time

from . import state
from .config import MAX_CHAIN
from .logging_setup import get_logger
from .utils import as_text
from .gpu import start_gpu_monitor, stop_gpu_monitor
from .runner import execute_job


log = get_logger("queue")


def current_state_snapshot():
    with state.CURRENT_LOCK:
        cur = state.CURRENT if state.CURRENT else state.LAST_FINISHED
        snap = cur.snapshot() if cur else None
        qv = [q.view() for q in state.QUEUE]
        tv = [trash_view(t) for t in state.TRASH]
    return snap, qv, tv


def run_job(job):
    t0 = time.time()
    stop_gpu = start_gpu_monitor(job)
    try:
        execute_job(job)
    except Exception as e:
        log.exception("任务线程未捕获异常: job=%s error=%s", job.id, e)
        if job.ended is None:
            job.status = "error"
            job.error = str(e)
            job.phase = "失败"
            job.ended = time.time()
    finally:
        try:
            stop_gpu_monitor(job, stop_gpu)
        except Exception:
            log.exception("停止 GPU 监控异常: job=%s", job.id)
        log.info("任务线程结束: job=%s status=%s error=%s 耗时=%.1fs",
                 job.id, job.status, job.error or "-", time.time() - t0)
        advance_queue(job)


def enqueue_job(job):
    with state.CURRENT_LOCK:
        if (state.CURRENT and state.CURRENT.status in ("starting", "running")) or state.MERGING_CHAINS:
            job.status = "queued"
            job.phase = "排队中"
            state.QUEUE.append(job)
            log.info("任务已加入队列: job=%s 队列长度=%d（当前任务=%s）",
                     job.id, len(state.QUEUE), state.CURRENT.id if state.CURRENT else "-")
            return False, len(state.QUEUE)
        job.status = "starting"
        job.phase = "准备中"
        state.CURRENT = job
        log.info("任务立即启动: job=%s", job.id)
        job.thread = threading.Thread(target=run_job, args=(job,), daemon=True)
        job.thread.start()
        return True, 0


def advance_queue(finished):
    with state.CURRENT_LOCK:
        state.LAST_FINISHED = finished
        if state.CURRENT is not finished:
            return
        state.CURRENT = None
        if state.MERGING_CHAINS:
            log.info("有分段拼接任务进行中，暂不启动队列: 剩余队列=%d", len(state.QUEUE))
            return
        while state.QUEUE:
            nxt = state.QUEUE.pop(0)
            nxt.status = "starting"
            nxt.phase = "准备中"
            state.CURRENT = nxt
            log.info("队列推进，启动下一任务: job=%s 剩余队列=%d", nxt.id, len(state.QUEUE))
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
    try:
        resume_from = max(1, int(req.get("resume_from") or 1))
    except (TypeError, ValueError):
        resume_from = 1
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
        "resume_from": resume_from,
        "created": t.get("created", t.get("trash_ts", 0)),
    }


def queue_trash_views():
    with state.CURRENT_LOCK:
        return [q.view() for q in state.QUEUE], [trash_view(t) for t in state.TRASH]


def apply_edits(req, title, data):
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
