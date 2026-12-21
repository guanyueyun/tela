# -*- coding: utf-8 -*-
"""JSON 提示词导入解析与参考图引用解析。"""
import hashlib
import re
from pathlib import Path

from .config import MAX_CHAIN, UPLOAD_DIR
from .utils import as_text
from .uploads import upload_item
from .poselib import import_poselib_pose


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
                if p.stat().st_size > 30 * 1024 * 1024:
                    return None
                rp = p.resolve()
                if rp.parent == UPLOAD_DIR.resolve():
                    return upload_item(rp)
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
                            return upload_item(exact)
                    except OSError:
                        pass
                else:
                    exact.write_bytes(data)
                    return upload_item(exact)
            h = hashlib.sha1(data).hexdigest()[:8]
            safe_stem = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", p.stem).strip("_")[:40] or "img"
            target = UPLOAD_DIR / f"{safe_stem}_{h}{p.suffix.lower()}"
            if not target.exists():
                target.write_bytes(data)
            return upload_item(target)
    name = ref.replace("\\", "/").rsplit("/", 1)[-1]
    if name and ".." not in name:
        cand = UPLOAD_DIR / name
        if cand.is_file():
            return upload_item(cand)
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
        slots = []
        for idx, r in enumerate(refs, 1):
            if r in cache:
                item = cache[r]
            else:
                item = resolve_photo_ref(r)
                cache[r] = item
            if item:
                items.append(item)
                slots.append(item)
            else:
                warnings.append(r)
                missing.append({"where": where, "slot": idx, "ref": r})
                slots.append({"missing": True, "ref": r, "name": r, "slot": idx})
        return items, slots

    photos, photo_slots = resolve_many(_ref_list(obj.get("photos") or obj.get("images") or obj.get("refs") or []), "全局参考图")
    raw_segs = obj.get("segments")
    if raw_segs is None:
        raw_segs = obj.get("parts") or obj.get("prompts") or obj.get("shots")
    if not isinstance(raw_segs, list) or not raw_segs:
        single = obj.get("prompt") or obj.get("text") or ""
        raw_segs = [single] if single else []
    prompts, seg_photos, seg_photo_slots = [], [], []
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
        sp_items, sp_slots = resolve_many(refs, f"第 {seg_no} 段")
        seg_photos.append(sp_items)
        seg_photo_slots.append(sp_slots)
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
        "photo_slots": photo_slots,
        "segment_photos": seg_photos,
        "segment_photo_slots": seg_photo_slots,
        "warnings": list(dict.fromkeys(warnings)),
        "missing": missing,
    }, []
