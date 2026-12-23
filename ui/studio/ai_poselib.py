# -*- coding: utf-8 -*-
"""AI 姿态库匹配与识别：根据整体/分段描述从本地姿态库挑选最匹配的姿势参考图并自动导入。"""
import json
import re
import threading
import time

from .ai_prompt import (
    AI_DESC_SINGLE_MAX_TOKENS,
    _chat_completion,
    _resolve_request_context,
    log,
)
from .poselib import (
    POSE_ANGLE_ORDER,
    import_poselib_pose,
    load_poselib_groups,
    load_poselib_poses,
)
from .utils import as_text


_POSE_INDEX_LOCK = threading.Lock()
_POSE_INDEX_CACHE = {"count": -1, "by_safe_id": {}, "by_id": {}, "groups_by_key": {}}
_ANGLE_ALIASES = {
    "front": "正面",
    "high": "俯视",
    "low": "仰视",
    "side": "侧面",
    "diag": "斜侧",
    "斜侧视角": "斜侧",
    "侧面视角": "侧面",
    "正面视角": "正面",
    "俯视视角": "俯视",
    "仰视视角": "仰视",
}


def _ensure_pose_index():
    poses = load_poselib_poses()
    with _POSE_INDEX_LOCK:
        if _POSE_INDEX_CACHE["count"] == len(poses) and _POSE_INDEX_CACHE["by_id"]:
            return _POSE_INDEX_CACHE
        by_id = {}
        by_safe_id = {}
        for it in poses:
            pid = it["id"]
            by_id[pid] = it
            safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", pid)
            by_safe_id[safe_id.lower()] = it
        groups_by_key = {g["key"]: g for g in load_poselib_groups()}
        _POSE_INDEX_CACHE["count"] = len(poses)
        _POSE_INDEX_CACHE["by_id"] = by_id
        _POSE_INDEX_CACHE["by_safe_id"] = by_safe_id
        _POSE_INDEX_CACHE["groups_by_key"] = groups_by_key
        return _POSE_INDEX_CACHE


def poselib_status():
    groups = load_poselib_groups()
    poses = load_poselib_poses()
    return {
        "available": bool(groups),
        "group_count": len(groups),
        "pose_count": len(poses),
    }


def lookup_pose_by_filename(filename):
    """根据上传文件名（如 pose_pair60_P003_diag.png）反查姿态库元数据。"""
    name = as_text(filename).strip()
    if not name:
        return None
    base = re.split(r"[\\/]", name)[-1]
    if not base.lower().startswith("pose_"):
        return None
    stem = re.sub(r"\.[^.]+$", "", base)
    safe_id = stem[5:].lower()
    if not safe_id:
        return None
    idx = _ensure_pose_index()
    it = idx["by_safe_id"].get(safe_id)
    if not it:
        return None
    key = re.sub(r"_(front|high|low|side|diag)$", "", it["id"])
    return {
        "id": it["id"],
        "key": key,
        "code": it["code"],
        "name": it["name"],
        "system": it["system"],
        "category": it["category"],
        "angle": it["angle"],
    }


def format_pose_label(pose):
    if not isinstance(pose, dict):
        return ""
    parts = [pose.get("code"), pose.get("category"), pose.get("name")]
    head = " · ".join(p for p in parts if p)
    angle = pose.get("angle") or ""
    if angle:
        return f"{head}（{angle}视角）" if head else f"{angle}视角"
    return head


def _build_pose_catalog_text(groups):
    lines = []
    for g in groups:
        lines.append(f"{g['key']}|{g['system']}|{g['category']}|{g['name']}")
    return "\n".join(lines)


def _normalize_angle(raw_angle, group):
    a = as_text(raw_angle).strip()
    if a in _ANGLE_ALIASES:
        a = _ANGLE_ALIASES[a]
    elif a.lower() in _ANGLE_ALIASES:
        a = _ANGLE_ALIASES[a.lower()]
    avail = [x["angle"] for x in (group.get("angles") or [])]
    if a in avail:
        return a
    for cand in ("斜侧", "侧面", "正面"):
        if cand in avail:
            return cand
    return avail[0] if avail else ""


def _resolve_group(raw_key, groups, groups_by_key):
    key = as_text(raw_key).strip()
    if not key:
        return None
    if key in groups_by_key:
        return groups_by_key[key]
    stripped = re.sub(r"_(front|high|low|side|diag)$", "", key)
    if stripped in groups_by_key:
        return groups_by_key[stripped]
    low = key.lower()
    for g in groups:
        if g["key"].lower() == low or g["code"].lower() == low:
            return g
    return None


def _extract_json_array(text):
    raw = as_text(text).strip()
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict) and isinstance(obj.get("matches"), list):
            return obj["matches"]
    except json.JSONDecodeError:
        pass
    m = re.search(r"\[[\s\S]*\]", raw)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, list):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def _parse_target_indices(data, segs):
    valid = [s["index"] for s in segs]
    raw_list = data.get("target_indices")
    if isinstance(raw_list, list) and raw_list:
        out = []
        seen = set()
        for item in raw_list:
            try:
                k = int(item)
            except (TypeError, ValueError):
                continue
            if k in valid and k not in seen:
                seen.add(k)
                out.append(k)
        if out:
            return sorted(out)
    raw_target = data.get("target", "all")
    if raw_target in (None, "", "all"):
        return valid
    try:
        k = int(raw_target)
    except (TypeError, ValueError):
        raise ValueError("目标分段不正确")
    if k not in valid:
        raise ValueError("目标分段不存在")
    return [k]


def match_ai_poses(data):
    """调用 AI 从本地姿态库为指定分段挑选最匹配的姿势与视角，并自动导入为参考图。"""
    t0 = time.time()
    groups = load_poselib_groups()
    if not groups:
        raise ValueError("本地姿态库不可用，请确认 D:\\AI\\姿态库\\data\\pose-zh.json 是否存在")
    cfg, mode, frames, segs, global_instruction, chain_continue, _target, seamless_merge = _resolve_request_context(data)
    if mode == "t2v":
        raise ValueError("文生视频模式无需姿势参考图")
    target_indices = _parse_target_indices(data, segs)
    if not global_instruction and not any(s["instruction"] or s["existing"] for s in segs):
        raise ValueError("请先填写整体描述或分段描述，再让 AI 匹配姿势参考图")
    # 分段视频合并开启时，所有分段必须共用同一个姿势参考，避免段间身体位置/机位跳变
    ask_indices = [target_indices[0]] if (seamless_merge and len(target_indices) > 1) else target_indices

    catalog_text = _build_pose_catalog_text(groups)
    angle_list_str = " / ".join(POSE_ANGLE_ORDER)
    seamless_rule = (
        "6. 分段视频合并已开启：全部目标分段必须共用同一个姿势参考（相同 key 与 angle），只输出第 1 个目标分段的匹配结果即可，保持全片身体位置与机位连续。\n"
        if seamless_merge and len(target_indices) > 1
        else ""
    )
    system = (
        "你是视频分镜姿态匹配助手。你的任务是根据用户的整体描述与各分段描述，从给定的本地姿态库目录中，为每个目标分段挑选 1 个最贴合动作、体位与机位视角的姿势（key + angle）。\n\n"
        "严格要求：\n"
        "1. 只能从下方姿态库目录中挑选真实存在的 key，严禁编造 key。\n"
        f"2. angle 必须从以下 5 个视角中选择最贴合镜头描述的一项：{angle_list_str}（若描述未明确视角，优先选「斜侧」或「正面」）。\n"
        "3. 根据人物数量选择对应体系：双人互动/双人亲密场景优先选「双人缠绵」体系；单人镜头选「全身单人・性感系」「全身单人・标准系」或「上半身单人」体系。\n"
        "4. 多段连续场景应尽量为不同分段挑选不同且节奏递进的姿势，避免相邻分段重复同一个 key（除非描述明确要求保持同一体位）。\n"
        "5. 只输出纯 JSON 数组，不要 markdown 代码块，不要任何额外解释文字。格式：\n"
        '[{"index": 1, "key": "pair60_P001", "angle": "斜侧", "reason": "简短中文理由"}]\n'
        + seamless_rule
    )

    user_lines = [
        f"需要匹配姿势的目标分段编号：{', '.join(str(k) for k in ask_indices)}",
        "",
        "整体描述：",
        global_instruction or "未填写",
        "",
        "各分段描述：",
    ]
    target_set = set(ask_indices)
    for s in segs:
        idx = s["index"]
        mark = "【需匹配】" if idx in target_set else "（上下文参考，无需输出）"
        desc = s["instruction"] or (s["existing"][:240] if s["existing"] else "未填写")
        user_lines.append(f"- 第 {idx} 段 {mark}：{desc}")
    user_lines += [
        "",
        "本地姿态库目录（格式：key|体系|分类|姿势名称）：",
        catalog_text,
        "",
        f"请为上述 {len(ask_indices)} 个目标分段输出 JSON 数组。",
    ]
    user = "\n".join(user_lines)

    log.info(
        "AI 匹配姿势参考图开始: model=%s segs=%d targets=%s ask=%s seamless_merge=%s catalog_groups=%d",
        cfg["model"], len(segs), target_indices, ask_indices, seamless_merge, len(groups),
    )
    text, _trunc = _chat_completion(cfg, system, user, AI_DESC_SINGLE_MAX_TOKENS)
    parsed = _extract_json_array(text)
    if not parsed:
        log.error("AI 匹配姿势返回格式异常: 前 600 字符=%s", " ".join(text[:600].split()))
        raise RuntimeError("AI 返回的姿势匹配结果格式异常，请重试")

    idx_cache = _ensure_pose_index()
    groups_by_key = idx_cache["groups_by_key"]
    by_seg = {}
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        try:
            seg_no = int(entry.get("index"))
        except (TypeError, ValueError):
            continue
        if seg_no not in target_set or seg_no in by_seg:
            continue
        g = _resolve_group(entry.get("key"), groups, groups_by_key)
        if not g:
            continue
        angle = _normalize_angle(entry.get("angle"), g)
        ang_obj = next((a for a in g["angles"] if a["angle"] == angle), g["angles"][0] if g["angles"] else None)
        if not ang_obj:
            continue
        by_seg[seg_no] = {
            "group": g,
            "angle": ang_obj,
            "reason": as_text(entry.get("reason")).strip()[:120],
        }

    matches = []
    shared_pick = by_seg.get(ask_indices[0]) if (seamless_merge and ask_indices) else None
    for seg_no in target_indices:
        picked = by_seg.get(seg_no) or shared_pick
        if not picked:
            continue
        g = picked["group"]
        ang_obj = picked["angle"]
        item, err = import_poselib_pose(ang_obj["id"])
        if err or not item:
            log.warning("AI 匹配姿势导入失败: seg=%d pose_id=%s err=%s", seg_no, ang_obj["id"], err)
            continue
        matches.append({
            "index": seg_no,
            "id": ang_obj["id"],
            "key": g["key"],
            "code": g["code"],
            "name": g["name"],
            "system": g["system"],
            "category": g["category"],
            "angle": ang_obj["angle"],
            "thumb_url": ang_obj["thumb_url"],
            "full_url": ang_obj["full_url"],
            "reason": picked["reason"],
            "item": item,
        })

    if not matches:
        raise RuntimeError("AI 未能从姿态库匹配到有效的姿势参考图，请重试")

    log.info(
        "AI 匹配姿势参考图完成: 耗时=%.2fs 匹配=%d/%d 段",
        time.time() - t0, len(matches), len(target_indices),
    )
    return {
        "matches": matches,
        "model": cfg["model"],
        "requested": len(target_indices),
        "matched": len(matches),
    }
