# -*- coding: utf-8 -*-
"""渲染提交、生成队列、删除列表与停止任务。"""
import json
import os
import subprocess
import threading
import time

from .. import state
from ..config import MAX_CHAIN, NO_WINDOW
from ..utils import as_text
from ..job import Job
from ..job_queue import apply_edits, current_state_snapshot, enqueue_job, run_job, trash_view
from ..trash_store import save_trash


def handle_post_render(handler, path, parsed, qs, body):
    """POST /api/render"""
    req = handler.read_json_dict(body)
    if req is None:
        return
    force_queue = bool(req.pop("queue_only", False))
    job = Job(req)
    with state.CURRENT_LOCK:
        if (state.CURRENT and state.CURRENT.status in ("starting", "running") and state.CURRENT.id == job.id) \
                or any(q.id == job.id for q in state.QUEUE) or job.id in state.MERGING_CHAINS:
            handler.send_json({"error": "同编号任务正在运行、排队或拼接中，请勿重复提交"}, 409)
            return
        if force_queue or (state.CURRENT and state.CURRENT.status in ("starting", "running")) or state.MERGING_CHAINS:
            job.status = "queued"
            job.phase = "排队中"
            state.QUEUE.append(job)
            started, pos = False, len(state.QUEUE)
        else:
            job.status = "starting"
            job.phase = "准备中"
            state.CURRENT = job
            job.thread = threading.Thread(target=run_job, args=(job,), daemon=True)
            job.thread.start()
            started, pos = True, 0
    cur_snap, qv, tv = current_state_snapshot()
    handler.send_json({
        "ok": True,
        "job": job.snapshot() if started else cur_snap,
        "queued": not started,
        "position": pos,
        "queue": qv,
        "trash": tv,
    })


def handle_post_queue_start(handler, path, parsed, qs, body):
    """POST /api/queue/start"""
    started_job = None
    with state.CURRENT_LOCK:
        if state.CURRENT and state.CURRENT.status in ("starting", "running"):
            handler.send_json({"error": "当前已有任务在运行"}, 409)
            return
        if state.MERGING_CHAINS:
            handler.send_json({"error": "当前有分段视频正在拼接，请稍候再启动队列"}, 409)
            return
        if not state.QUEUE:
            handler.send_json({"error": "队列为空"}, 400)
            return
        nxt = state.QUEUE.pop(0)
        nxt.status = "starting"
        nxt.phase = "准备中"
        state.CURRENT = nxt
        nxt.thread = threading.Thread(target=run_job, args=(nxt,), daemon=True)
        nxt.thread.start()
        started_job = nxt
        qv = [q.view() for q in state.QUEUE]
        tv = [trash_view(t) for t in state.TRASH]
    handler.send_json({"ok": True, "job": started_job.snapshot(), "queue": qv, "trash": tv})


def handle_post_queue_reorder(handler, path, parsed, qs, body):
    """POST /api/queue/reorder"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    ids = data.get("ids")
    if not isinstance(ids, list):
        handler.send_json({"error": "缺少顺序列表"}, 400)
        return
    with state.CURRENT_LOCK:
        by_id = {q.id: q for q in state.QUEUE}
        seen = set()
        new_q = []
        for i in ids:
            if i in by_id and i not in seen:
                seen.add(i)
                new_q.append(by_id[i])
        for q in state.QUEUE:
            if q.id not in seen:
                seen.add(q.id)
                new_q.append(q)
        state.QUEUE[:] = new_q
        qv = [q.view() for q in state.QUEUE]
        tv = [trash_view(t) for t in state.TRASH]
    handler.send_json({"ok": True, "queue": qv, "trash": tv})


def handle_post_queue_update(handler, path, parsed, qs, body):
    """POST /api/queue/update、/api/trash/update"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    jid = as_text(data.get("id")).strip()
    is_trash = path.startswith("/api/trash")
    found = False
    with state.CURRENT_LOCK:
        if is_trash:
            t = next((x for x in state.TRASH if x.get("id") == jid), None)
            if t is not None:
                req_dict = t.setdefault("req", {})
                if not isinstance(req_dict, dict):
                    req_dict = {}
                    t["req"] = req_dict
                t["title"] = apply_edits(req_dict, t.get("title", ""), data)
                save_trash(state.TRASH)
                found = True
        else:
            q = next((x for x in state.QUEUE if x.id == jid), None)
            if q is not None:
                q.title = apply_edits(q.req, q.title, data)
                try:
                    q.seg_total = max(1, min(MAX_CHAIN, int(q.req.get("chain", 1) or 1)))
                except (TypeError, ValueError):
                    q.seg_total = 1
                found = True
        qv = [q.view() for q in state.QUEUE]
        tv = [trash_view(t) for t in state.TRASH]
    if not found:
        handler.send_json({"error": "找不到该任务"}, 404)
        return
    handler.send_json({"ok": True, "queue": qv, "trash": tv})


def handle_post_queue_remove(handler, path, parsed, qs, body):
    """POST /api/queue/remove"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    jid = as_text(data.get("id")).strip()
    with state.CURRENT_LOCK:
        idx = next((i for i, q in enumerate(state.QUEUE) if q.id == jid), None)
        if idx is None:
            handler.send_json({"error": "队列中找不到该任务"}, 404)
            return
        q = state.QUEUE.pop(idx)
        state.TRASH.append({
            "id": q.id,
            "title": q.title,
            "frames": q.frames,
            "created": q.created,
            "trash_ts": time.time(),
            "req": q.req,
        })
        save_trash(state.TRASH)
        qv = [x.view() for x in state.QUEUE]
        tv = [trash_view(t) for t in state.TRASH]
    handler.send_json({"ok": True, "queue": qv, "trash": tv})


def handle_post_trash_restore(handler, path, parsed, qs, body):
    """POST /api/trash/restore"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    jid = as_text(data.get("id")).strip()
    with state.CURRENT_LOCK:
        idx = next((i for i, t in enumerate(state.TRASH) if t.get("id") == jid), None)
        if idx is None:
            handler.send_json({"error": "删除列表中找不到该任务"}, 404)
            return
        t = state.TRASH[idx]
        req_copy = dict(t.get("req") or {})
        if t.get("title") and not req_copy.get("title"):
            req_copy["title"] = t.get("title")
        job = Job(req_copy)
        orig_id = t.get("id") or job.id
        in_conflict = (
            (state.CURRENT and state.CURRENT.status in ("starting", "running") and state.CURRENT.id == orig_id)
            or any(q.id == orig_id for q in state.QUEUE)
            or orig_id in state.MERGING_CHAINS
        )
        if in_conflict:
            if req_copy.get("resume_id"):
                handler.send_json({"error": "同编号续写任务正在运行、排队或拼接中，无法恢复"}, 409)
                return
        else:
            job.id = orig_id
        state.TRASH.pop(idx)
        job.created = t.get("created", time.time())
        job.status = "queued"
        job.phase = "排队中"
        state.QUEUE.append(job)
        save_trash(state.TRASH)
        qv = [x.view() for x in state.QUEUE]
        tv = [trash_view(x) for x in state.TRASH]
    handler.send_json({"ok": True, "queue": qv, "trash": tv})


def handle_post_trash_delete(handler, path, parsed, qs, body):
    """POST /api/trash/delete"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    jid = as_text(data.get("id")).strip()
    with state.CURRENT_LOCK:
        before = len(state.TRASH)
        state.TRASH[:] = [t for t in state.TRASH if t.get("id") != jid]
        if len(state.TRASH) == before:
            handler.send_json({"error": "删除列表中找不到该任务"}, 404)
            return
        save_trash(state.TRASH)
        qv = [q.view() for q in state.QUEUE]
        tv = [trash_view(t) for t in state.TRASH]
    handler.send_json({"ok": True, "queue": qv, "trash": tv})


def handle_post_cancel(handler, path, parsed, qs, body):
    """POST /api/cancel"""
    with state.CURRENT_LOCK:
        job = state.CURRENT
        proc = None
        if job and job.status in ("starting", "running"):
            proc = job.mark_cancelled("正在停止…")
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
    handler.send_json({"ok": True, "job": snap})


GET_ROUTES = {}
POST_ROUTES = {
    "/api/render": handle_post_render,
    "/api/queue/start": handle_post_queue_start,
    "/api/queue/reorder": handle_post_queue_reorder,
    "/api/queue/update": handle_post_queue_update,
    "/api/trash/update": handle_post_queue_update,
    "/api/queue/remove": handle_post_queue_remove,
    "/api/trash/restore": handle_post_trash_restore,
    "/api/trash/delete": handle_post_trash_delete,
    "/api/cancel": handle_post_cancel,
}
GET_PREFIX_ROUTES = []
