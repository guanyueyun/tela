# -*- coding: utf-8 -*-
"""本地姿态库的索引、检索与导入。"""
import json
import re
import shutil
import threading
import time
import urllib.parse
import uuid

from .config import POSELIB_DIR, UPLOAD_DIR
from .utils import as_text
from .uploads import UPLOADS_META_LOCK, load_uploads_meta, save_uploads_meta


POSELIB_CACHE = {"mtime": None, "items": []}
POSELIB_LOCK = threading.Lock()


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
    meta = None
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
            meta = None
    st = target.stat()
    if meta is None:
        meta = load_uploads_meta()
    return {
        "name": name,
        "path": str(target),
        "url": "/uploads/" + urllib.parse.quote(name),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        "mtime_ms": int(st.st_mtime * 1000),
        "size_kb": round(st.st_size / 1024, 1),
        "cats": meta["assign"].get(name, []),
        "pose": name in set(meta.get("pose") or []),
    }, None
