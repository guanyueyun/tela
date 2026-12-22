# -*- coding: utf-8 -*-
"""历史记录：提示词查看编辑、继续生成、再生成、拼接、重命名。"""
import json
import os
import re
import shutil
import threading
import urllib.parse

from .. import state
from ..config import JOB_DIR, OUT_DIR, SEG_DIR
from ..utils import as_text, atomic_write_text, is_within_dir
from ..titles import set_single_title
from ..job import Job
from ..media import merge_segments
from ..history import list_chains, list_history, list_sources, remove_favorite, set_favorite
from ..history_prompt import build_req_from_history, get_history_prompt, save_history_prompt
from ..job_queue import current_state_snapshot, enqueue_job, run_job


def handle_get_history(handler, path, parsed, qs, body):
    """GET /api/history"""
    handler.send_json({"history": list_history(), "chains": list_chains(), "sources": list_sources()})


def handle_get_history_prompt(handler, path, parsed, qs, body):
    """GET /api/history/prompt"""
    kind = (qs.get("kind") or ["single"])[0]
    key = (qs.get("key") or [""])[0]
    info = get_history_prompt(kind, key)
    if info is None:
        handler.send_json({"error": "缺少历史记录标识"}, 400)
        return
    handler.send_json(info)


def _sync_meta_title(job_id, title):
    if not job_id:
        return
    mf = JOB_DIR / f"{job_id}.meta.json"
    if not mf.is_file():
        return
    try:
        d = json.loads(mf.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d["title"] = title
            atomic_write_text(mf, json.dumps(d, ensure_ascii=False, indent=2))
    except Exception:
        pass


def handle_post_rename(handler, path, parsed, qs, body):
    """POST /api/rename"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    kind = as_text(data.get("kind")).strip()
    key = as_text(data.get("name")).strip()
    title = as_text(data.get("title")).strip()[:80]
    if not key:
        handler.send_json({"error": "缺少名称参数"}, 400)
        return
    if kind == "chain":
        cid = os.path.basename(key)
        mf = SEG_DIR / cid / "manifest.json"
        if not mf.is_file():
            handler.send_json({"error": "找不到该续写任务记录"}, 404)
            return
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            handler.send_json({"error": "记录文件损坏"}, 500)
            return
        m["title"] = title
        try:
            atomic_write_text(mf, json.dumps(m, ensure_ascii=False, indent=2))
        except Exception as e:
            handler.send_json({"error": "保存标题失败：" + str(e)}, 500)
            return
        _sync_meta_title(cid, title)
        handler.send_json({"ok": True, "title": title})
        return
    name = os.path.basename(key)
    target = (OUT_DIR / name).resolve()
    if not (is_within_dir(target, OUT_DIR) and target.is_file()):
        handler.send_json({"error": "找不到该视频文件"}, 404)
        return
    set_single_title(name, title)
    if name.lower().startswith("render_") and name.lower().endswith(".mp4"):
        _sync_meta_title(name[7:-4], title)
    handler.send_json({"ok": True, "title": title})


def handle_post_history_prompt_save(handler, path, parsed, qs, body):
    """POST /api/history/prompt/save"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    info, err, code = save_history_prompt(data)
    if err:
        handler.send_json({"error": err}, code)
        return
    handler.send_json(info)


def handle_post_history_resume(handler, path, parsed, qs, body):
    """POST /api/history/resume"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    cid = os.path.basename(as_text(data.get("id") or data.get("key") or "").strip())
    force_queue = bool(data.get("queue_only", False))
    req, extra, err, code, need_photos = build_req_from_history("chain", cid, data, is_resume=True)
    if err:
        payload = {"error": err}
        if need_photos:
            payload["need_photos"] = True
        handler.send_json(payload, code)
        return
    with state.CURRENT_LOCK:
        if state.CURRENT and state.CURRENT.status in ("starting", "running") and state.CURRENT.id == cid:
            handler.send_json({"error": "该分段任务正在运行中，请勿重复继续生成"}, 409)
            return
        if any(q.id == cid for q in state.QUEUE):
            handler.send_json({"error": "该分段任务已在生成队列中，请勿重复添加"}, 409)
            return
        if cid in state.MERGING_CHAINS:
            handler.send_json({"error": "该任务正在拼接中，请稍候"}, 409)
            return
        job = Job(req)
        if force_queue or (state.CURRENT and state.CURRENT.status in ("starting", "running")):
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
        "used_fallback_photos": extra["used_fallback_photos"],
        "resume_from": extra["resume_from"],
        "total_segs": extra["total_segs"],
    })


def handle_post_history_regenerate(handler, path, parsed, qs, body):
    """POST /api/history/regenerate"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    kind = as_text(data.get("kind") or "single").strip()
    key = as_text(data.get("key") or data.get("id") or "").strip()
    force_queue = bool(data.get("queue_only", False))
    req, extra, err, code, need_photos = build_req_from_history(kind, key, data, is_resume=False)
    if err:
        payload = {"error": err}
        if need_photos:
            payload["need_photos"] = True
        handler.send_json(payload, code)
        return
    job = Job(req)
    if force_queue:
        with state.CURRENT_LOCK:
            job.status = "queued"
            job.phase = "排队中"
            state.QUEUE.append(job)
            started, pos = False, len(state.QUEUE)
    else:
        started, pos = enqueue_job(job)
    cur_snap, qv, tv = current_state_snapshot()
    handler.send_json({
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


def handle_post_chain_merge(handler, path, parsed, qs, body):
    """POST /api/chain/merge"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    cid = os.path.basename(as_text(data.get("id")).strip())
    if not cid or cid in (".", ".."):
        handler.send_json({"error": "缺少任务编号"}, 400)
        return
    with state.CURRENT_LOCK:
        if state.CURRENT and state.CURRENT.status in ("starting", "running"):
            handler.send_json({"error": "已有任务在运行，请等待完成后再拼接"}, 409)
            return
        if cid in state.MERGING_CHAINS:
            handler.send_json({"error": "该任务正在拼接中，请稍候"}, 409)
            return
        state.MERGING_CHAINS.add(cid)
    try:
        d = SEG_DIR / cid
        mf = d / "manifest.json"
        if not mf.is_file():
            handler.send_json({"error": "找不到该续写任务的分段记录"}, 404)
            return
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            handler.send_json({"error": "分段记录损坏"}, 500)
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
            handler.send_json({"error": "没有可拼接的分段视频文件"}, 400)
            return
        if len(seg_files) == 1:
            handler.send_json({"error": "只有 1 段视频，无需拼接"}, 400)
            return
        out_name = f"render_{cid}.mp4"
        out_file = OUT_DIR / out_name
        merge_tmp = out_file.with_name(out_file.stem + ".tmp.mp4")
        try:
            merge_tmp.unlink(missing_ok=True)
        except OSError:
            pass
        ok, msg = merge_segments(seg_files, merge_tmp)
        if not ok or not merge_tmp.exists() or merge_tmp.stat().st_size == 0:
            try:
                merge_tmp.unlink(missing_ok=True)
            except OSError:
                pass
            handler.send_json({"error": "拼接失败：" + (msg or "ffmpeg 出错")}, 500)
            return
        os.replace(merge_tmp, out_file)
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
            atomic_write_text(mf, json.dumps(m, ensure_ascii=False, indent=2))
        except Exception:
            pass
    finally:
        with state.CURRENT_LOCK:
            state.MERGING_CHAINS.discard(cid)
    handler.send_json({
        "ok": True,
        "id": cid,
        "final": out_name,
        "url": "/files/" + urllib.parse.quote(out_name),
    })


def handle_post_history_favorite(handler, path, parsed, qs, body):
    """POST /api/history/favorite  切换历史作品收藏状态"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    kind = "chain" if as_text(data.get("kind")).strip() == "chain" else "single"
    key = os.path.basename(as_text(data.get("key") or data.get("name") or "").strip())
    if not key or key in (".", ".."):
        handler.send_json({"error": "缺少历史记录标识"}, 400)
        return
    if kind == "chain":
        seg_dir = (SEG_DIR / key).resolve()
        if not (is_within_dir(seg_dir, SEG_DIR) and seg_dir.is_dir()):
            handler.send_json({"error": "找不到该续写任务记录"}, 404)
            return
    else:
        target = (OUT_DIR / key).resolve()
        if not (is_within_dir(target, OUT_DIR) and target.is_file()):
            handler.send_json({"error": "找不到该历史视频文件"}, 404)
            return
    fav_arg = data.get("favorite") if isinstance(data.get("favorite"), bool) else None
    try:
        state_on, fav = set_favorite(kind, key, fav_arg)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    handler.send_json({"ok": True, "kind": kind, "key": key, "favorite": state_on, "favorites": fav})


def _unlink_quiet(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def handle_post_history_delete(handler, path, parsed, qs, body):
    """POST /api/history/delete  永久删除历史作品及其视频/分段/提示词记录"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    kind = "chain" if as_text(data.get("kind")).strip() == "chain" else "single"
    key = os.path.basename(as_text(data.get("key") or data.get("name") or "").strip())
    if not key or key in (".", ".."):
        handler.send_json({"error": "缺少历史记录标识"}, 400)
        return
    if kind == "chain":
        cid = key
        seg_dir = (SEG_DIR / cid).resolve()
        if not (is_within_dir(seg_dir, SEG_DIR) and seg_dir.is_dir()):
            handler.send_json({"error": "找不到该续写任务的分段记录"}, 404)
            return
        job_id = cid
    else:
        target = (OUT_DIR / key).resolve()
        if not (is_within_dir(target, OUT_DIR) and target.is_file()):
            handler.send_json({"error": "找不到该历史视频文件"}, 404)
            return
        m = re.match(r"^render_(.+)\.mp4$", key, flags=re.IGNORECASE)
        job_id = m.group(1) if m else os.path.splitext(key)[0]
    with state.CURRENT_LOCK:
        if state.CURRENT and state.CURRENT.status in ("starting", "running") and state.CURRENT.id == job_id:
            handler.send_json({"error": "该任务正在生成中，请等待完成或停止后再删除"}, 409)
            return
        if any(q.id == job_id for q in state.QUEUE):
            handler.send_json({"error": "该任务正在队列中等待执行，请先移除或等待完成后再删除"}, 409)
            return
        if job_id in state.MERGING_CHAINS:
            handler.send_json({"error": "该任务正在拼接中，请稍候再删除"}, 409)
            return
    deleted_names = []
    deleted_paths = []
    try:
        if kind == "chain":
            mf = seg_dir / "manifest.json"
            manifest = {}
            if mf.is_file():
                try:
                    d = json.loads(mf.read_text(encoding="utf-8"))
                    if isinstance(d, dict):
                        manifest = d
                except Exception:
                    pass
            final_name = os.path.basename(as_text(manifest.get("final") or "").strip())
            if not final_name:
                final_name = f"render_{cid}.mp4"
            seg_names = set()
            for s in (manifest.get("segments") or []):
                if isinstance(s, dict):
                    n = os.path.basename(as_text(s.get("name") or "").strip())
                    if n:
                        seg_names.add(n)
            for fp in seg_dir.glob("seg_*.mp4"):
                seg_names.add(fp.name)
            deleted_names.extend(sorted(seg_names))
            final_path = (OUT_DIR / final_name).resolve()
            if is_within_dir(final_path, OUT_DIR) and final_path.is_file():
                final_path.unlink()
                deleted_names.append(final_name)
                deleted_paths.append(str(final_path))
            shutil.rmtree(seg_dir)
            deleted_paths.append(str(seg_dir))
            set_single_title(final_name, "")
            _unlink_quiet(JOB_DIR / f"{cid}.meta.json")
            _unlink_quiet(JOB_DIR / f"{cid}.txt")
            for fp in JOB_DIR.glob(f"{cid}_seg*.txt"):
                _unlink_quiet(fp)
            remove_favorite("chain", cid)
        else:
            target = (OUT_DIR / key).resolve()
            target.unlink()
            deleted_names.append(key)
            deleted_paths.append(str(target))
            set_single_title(key, "")
            _unlink_quiet(JOB_DIR / f"{job_id}.meta.json")
            _unlink_quiet(JOB_DIR / f"{job_id}.txt")
            remove_favorite("single", key)
    except OSError as e:
        handler.send_json({"error": "删除失败：" + str(e)}, 500)
        return
    handler.send_json({
        "ok": True,
        "kind": kind,
        "key": key,
        "deleted": deleted_names,
        "deleted_paths": deleted_paths,
    })


GET_ROUTES = {
    "/api/history": handle_get_history,
    "/api/history/prompt": handle_get_history_prompt,
}
POST_ROUTES = {
    "/api/rename": handle_post_rename,
    "/api/history/favorite": handle_post_history_favorite,
    "/api/history/delete": handle_post_history_delete,
    "/api/history/prompt/save": handle_post_history_prompt_save,
    "/api/history/resume": handle_post_history_resume,
    "/api/history/regenerate": handle_post_history_regenerate,
    "/api/chain/merge": handle_post_chain_merge,
}
GET_PREFIX_ROUTES = []
