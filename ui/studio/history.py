# -*- coding: utf-8 -*-
"""历史记录：输出文件、分段任务清单与续写源列表。"""
import json
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path

from . import state
from .config import JOB_DIR, OUT_DIR, SEG_DIR, UI_DIR
from .utils import as_text, atomic_write_text
from .titles import load_titles
from .media import video_frame_count
from .voice_refs import snapshot_audio_refs


FAVORITES_FILE = UI_DIR / "history_favorites.json"
FAVORITES_LOCK = threading.Lock()


def _normalize_favorites(data):
    out = {"single": [], "chain": []}
    if not isinstance(data, dict):
        return out
    for kind in ("single", "chain"):
        raw = data.get(kind) if isinstance(data.get(kind), list) else []
        seen = set()
        for v in raw:
            n = os.path.basename(as_text(v).strip())
            if n and n not in (".", "..") and n not in seen:
                seen.add(n)
                out[kind].append(n)
    return out


def _load_favorites_unlocked():
    try:
        data = json.loads(FAVORITES_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    return _normalize_favorites(data)


def _save_favorites_unlocked(fav):
    try:
        atomic_write_text(FAVORITES_FILE, json.dumps(fav, ensure_ascii=False, indent=2))
    except Exception:
        pass


def load_favorites():
    with FAVORITES_LOCK:
        return _load_favorites_unlocked()


def set_favorite(kind, key, favorite=None):
    kind = "chain" if as_text(kind).strip() == "chain" else "single"
    name = os.path.basename(as_text(key).strip())
    if not name or name in (".", ".."):
        raise ValueError("缺少历史记录标识")
    with FAVORITES_LOCK:
        fav = _load_favorites_unlocked()
        arr = fav[kind]
        state_on = (name not in arr) if favorite is None else bool(favorite)
        if state_on and name not in arr:
            arr.append(name)
        elif not state_on and name in arr:
            arr.remove(name)
        _save_favorites_unlocked(fav)
        return state_on, fav


def remove_favorite(kind, key):
    try:
        set_favorite(kind, key, False)
    except Exception:
        pass


def seg_url(job_id, fname):
    return "/segments/" + urllib.parse.quote(job_id) + "/" + urllib.parse.quote(fname)


def save_job_meta(job):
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
    audio_refs = snapshot_audio_refs(raw_photos) if (req.get("mode", "ref") == "ref" and req.get("audio", "generate") != "none") else []
    meta = {
        "id": job.id,
        "title": job.title,
        "mode": req.get("mode", "ref"),
        "frames": job.frames,
        "size": as_text(req.get("size") or "0.92mp").strip(),
        "seed": req.get("seed", 1489),
        "audio": req.get("audio", "generate"),
        "audio_refs": audio_refs,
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
        atomic_write_text(JOB_DIR / f"{job.id}.meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    except Exception:
        pass


def chain_generated_indices(job_id, manifest=None):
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
        "seamless": bool(getattr(job, "seamless", False)),
        "source": as_text(job.req.get("extend_source") or "").strip(),
        "final": job.out_name if status == "done" and job.merge else "",
        "segments": [{"index": i, "name": f.name} for i, f in enumerate(seg_files, 1)],
    }
    try:
        atomic_write_text(Path(seg_dir) / "manifest.json", json.dumps(m, ensure_ascii=False, indent=2))
    except Exception:
        pass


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
    fav_single = set(load_favorites()["single"])
    files = []
    for p in OUT_DIR.glob("*.mp4"):
        if p.name in chain_finals:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_mtime, p, st))
    files.sort(key=lambda x: x[0], reverse=True)
    items = []
    for _, p, st in files:
        is_fav = p.name in fav_single
        if len(items) >= 60 and not is_fav:
            continue
        items.append({
            "name": p.name,
            "title": titles.get(p.name, ""),
            "url": "/files/" + urllib.parse.quote(p.name),
            "size_mb": round(st.st_size / 1048576, 2),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "ts": st.st_mtime,
            "kind": "single",
            "favorite": is_fav,
        })
    return items


def list_chains():
    with state.CURRENT_LOCK:
        active_id = state.CURRENT.id if (state.CURRENT and state.CURRENT.status in ("starting", "running")) else ""
        queued_ids = {q.id for q in state.QUEUE}
    titles = load_titles()
    fav_chain = set(load_favorites()["chain"])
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
            try:
                seg_idx = int(s.get("index", len(segs) + 1))
            except (TypeError, ValueError):
                seg_idx = len(segs) + 1
            segs.append({
                "index": seg_idx,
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
            chain_title = titles.get(final, "")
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
            "favorite": d.name in fav_chain,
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
    files = []
    for p in OUT_DIR.glob("*.mp4"):
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_mtime, p, st))
    files.sort(key=lambda x: x[0], reverse=True)
    items = []
    for _, p, st in files:
        items.append({
            "name": p.name,
            "title": titles.get(p.name, "") or chain_titles.get(p.name, ""),
            "path": str(p),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "size_mb": round(st.st_size / 1048576, 2),
            "frames": video_frame_count(p),
        })
    return items
