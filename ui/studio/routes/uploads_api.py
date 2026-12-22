# -*- coding: utf-8 -*-
"""参考图片上传、删除、替换与分类。"""
import io
import json
import os
import time
import urllib.parse
import uuid
from pathlib import Path

from .. import state
from ..config import UPLOAD_DIR
from ..utils import as_text, atomic_write_bytes, is_within_dir
from ..uploads import UPLOADS_META_LOCK, list_uploads, load_uploads_meta, save_uploads_meta, upload_item
from ..voice_refs import unbind_images


def _active_in_use_image_names():
    in_use_names = set()
    with state.CURRENT_LOCK:
        active_jobs = list(state.QUEUE)
        if state.CURRENT and state.CURRENT.status in ("starting", "running"):
            active_jobs.append(state.CURRENT)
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
    return in_use_names


def handle_get_uploads(handler, path, parsed, qs, body):
    """GET /api/uploads"""
    umeta = load_uploads_meta()
    handler.send_json({"uploads": list_uploads(umeta), "categories": umeta["categories"], "pinned": umeta["pinned"]})


def handle_post_upload(handler, path, parsed, qs, body):
    """POST /api/upload"""
    if not body:
        handler.send_json({"error": "图片内容为空"}, 400)
        return
    raw_name = (qs.get("name") or ["upload.jpg"])[0]
    ext = Path(raw_name).suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        ext = ".jpg"
    name = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6] + ext
    target = UPLOAD_DIR / name
    atomic_write_bytes(target, body)
    st = target.stat()
    handler.send_json({
        "ok": True,
        "name": name,
        "path": str(target),
        "url": "/uploads/" + urllib.parse.quote(name),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        "mtime_ms": int(st.st_mtime * 1000),
        "size_kb": round(st.st_size / 1024, 1),
        "cats": [],
        "pose": False,
    })


def handle_post_uploads_delete(handler, path, parsed, qs, body):
    """POST /api/uploads/delete"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    names = data.get("names")
    if not isinstance(names, list):
        names = [data.get("name") or ""]
    in_use_names = _active_in_use_image_names()
    blocked = [os.path.basename(str(raw or "")) for raw in names if os.path.basename(str(raw or "")) in in_use_names]
    if blocked:
        handler.send_json({
            "error": "以下图片正在被运行中或排队中的任务使用，无法删除：" + "、".join(dict.fromkeys(blocked)),
            "in_use": list(dict.fromkeys(blocked)),
        }, 409)
        return
    deleted = []
    failed = []
    try:
        for raw in names:
            name = os.path.basename(str(raw or ""))
            if not name or name in (".", ".."):
                continue
            target = (UPLOAD_DIR / name).resolve()
            if is_within_dir(target, UPLOAD_DIR) and target.is_file():
                try:
                    target.unlink()
                    deleted.append(name)
                except OSError:
                    failed.append(name)
    finally:
        if deleted:
            with UPLOADS_META_LOCK:
                meta = load_uploads_meta()
                for name in deleted:
                    meta["assign"].pop(name, None)
                if meta.get("pose"):
                    meta["pose"] = [x for x in meta["pose"] if x not in deleted]
                save_uploads_meta(meta)
            unbind_images(deleted)
    umeta = load_uploads_meta()
    res = {"ok": len(failed) == 0, "deleted": deleted, "uploads": list_uploads(umeta), "categories": umeta["categories"], "pinned": umeta["pinned"]}
    if failed:
        res["error"] = "以下图片正被系统占用，删除失败：" + "、".join(failed)
        handler.send_json(res, 409)
        return
    handler.send_json(res)


def handle_post_uploads_categories(handler, path, parsed, qs, body):
    """POST /api/uploads/categories"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    raw_cats = data.get("categories")
    if not isinstance(raw_cats, list):
        handler.send_json({"error": "缺少分类列表"}, 400)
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
    handler.send_json({"ok": True, "categories": cats, "pinned": meta["pinned"], "uploads": list_uploads(meta)})


def handle_post_uploads_categories_assign(handler, path, parsed, qs, body):
    """POST /api/uploads/categories/assign"""
    data = handler.read_json_dict(body)
    if data is None:
        return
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
    handler.send_json({"ok": True, "changed": changed, "categories": meta["categories"], "pinned": meta["pinned"], "uploads": list_uploads(meta)})


def handle_post_uploads_pose(handler, path, parsed, qs, body):
    """POST /api/uploads/pose  手动设置/取消图片的「姿势参考图」标记"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    names = data.get("names") if isinstance(data.get("names"), list) else [data.get("name") or ""]
    pose_on = bool(data.get("pose", True))
    with UPLOADS_META_LOCK:
        meta = load_uploads_meta()
        cur = list(meta.get("pose") or [])
        changed = 0
        for raw in names:
            name = os.path.basename(as_text(raw).strip())
            if not name or not (UPLOAD_DIR / name).is_file():
                continue
            if pose_on:
                if name not in cur:
                    cur.append(name)
                    changed += 1
            elif name in cur:
                cur = [x for x in cur if x != name]
                changed += 1
        meta["pose"] = cur
        save_uploads_meta(meta)
    handler.send_json({
        "ok": True,
        "changed": changed,
        "categories": meta["categories"],
        "pinned": meta["pinned"],
        "uploads": list_uploads(meta),
    })


def handle_post_uploads_replace(handler, path, parsed, qs, body):
    """POST /api/uploads/replace"""
    raw_name = os.path.basename(as_text((qs.get("name") or [""])[0]).strip())
    if not raw_name:
        handler.send_json({"error": "缺少图片名称"}, 400)
        return
    target = (UPLOAD_DIR / raw_name).resolve()
    if not (is_within_dir(target, UPLOAD_DIR) and target.is_file()):
        handler.send_json({"error": "找不到要替换的图片"}, 404)
        return
    if raw_name in _active_in_use_image_names():
        handler.send_json({"error": "该图片正在被运行中或排队中的任务使用，无法替换"}, 409)
        return
    if not body:
        handler.send_json({"error": "图片内容为空"}, 400)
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
    atomic_write_bytes(target, out_bytes)
    umeta = load_uploads_meta()
    handler.send_json({
        "ok": True,
        "item": upload_item(target, umeta),
        "uploads": list_uploads(umeta),
        "categories": umeta["categories"],
        "pinned": umeta["pinned"],
    })


GET_ROUTES = {
    "/api/uploads": handle_get_uploads,
}
POST_ROUTES = {
    "/api/upload": handle_post_upload,
    "/api/uploads/delete": handle_post_uploads_delete,
    "/api/uploads/categories": handle_post_uploads_categories,
    "/api/uploads/categories/assign": handle_post_uploads_categories_assign,
    "/api/uploads/pose": handle_post_uploads_pose,
    "/api/uploads/replace": handle_post_uploads_replace,
}
GET_PREFIX_ROUTES = []
