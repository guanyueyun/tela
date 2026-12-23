# -*- coding: utf-8 -*-
"""AI 生成提示词：调用 OpenAI 兼容接口，按 Tela Studio / MiniMax-H3 规范产出提示词。"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import UI_DIR
from .logging_setup import get_logger
from .utils import as_text, atomic_write_text
from .voice_refs import strip_voice_prompt
from .ai_h3_rules import (
    MODE_NAMES,
    build_h3_system_prompt,
    dialogue_budget_rule,
    dialogue_targets,
    duration_text,
    effective_seconds,
    normalize_style_preset,
    style_presets_info,
    validate_h3_output,
)
from .ai_ref_library import (
    inspect_ref_dirs,
    normalize_ref_dirs,
    retrieve_reference_context,
)


log = get_logger("ai")
AI_CONFIG_FILE = UI_DIR / "ai_config.json"
AI_CONFIG_LOCK = threading.Lock()
DEFAULT_AI_BASE_URL = "https://api.initapi.ai/v1"
DEFAULT_AI_MODEL = "deepseek-v4.1-flash-abliterated"
DEFAULT_AI_REASONING_EFFORT = "auto"
VALID_REASONING_EFFORTS = ("auto", "default", "none", "minimal", "low", "medium", "high")
AI_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_INSTRUCTION_CHARS = 4000
MAX_EXISTING_CHARS = 8000
MAX_SEGMENTS = 20
MAX_FRAMES = 651
# 段数超过该值时改为逐段并发生成：单次生成 5+ 段输出过长，容易触发长度上限或超时
AI_PARALLEL_THRESHOLD = 4
AI_PARALLEL_WORKERS = 3
AI_SINGLE_MAX_TOKENS = 12288
AI_DESC_SINGLE_MAX_TOKENS = 8192
AI_MAX_TOKENS_CAP = 16384
AI_REQUEST_TIMEOUT = 120

_CAP_LOCK = threading.Lock()
_UNSUPPORTED_REASONING = set()
_UNSUPPORTED_STREAM = set()
_MODEL_MAX_TOKENS_CAP = {}
DIALOGUE_WARN_RE = re.compile(
    r"存在重复台词|跨段重复台词|分段断点|只有 \d+ 句不同台词|台词内容偏少|台词偏多|台词偏长|未明确描述语速/音量/语气|"
    r"音色可能绑定到错误人物|台词时间点|台词.*格式不规范|身体融合|前后朝向|朝向锚点|朝向表述冲突|姿势描述过于极端"
)


def normalize_reasoning_effort(raw):
    val = as_text(raw).strip().lower()
    if not val:
        return DEFAULT_AI_REASONING_EFFORT
    return val if val in VALID_REASONING_EFFORTS else DEFAULT_AI_REASONING_EFFORT


def _new_model_id():
    return "m_" + uuid.uuid4().hex[:10]


def _load_ai_config_file():
    try:
        data = json.loads(AI_CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _normalize_stored_profiles(stored):
    """把配置文件的模型方案规范化为列表，兼容旧版单模型字段。返回 (profiles, active_id)。"""
    profiles = []
    raw_models = stored.get("models")
    if isinstance(raw_models, list) and raw_models:
        seen = set()
        for item in raw_models[:20]:
            if not isinstance(item, dict):
                continue
            model = as_text(item.get("model") or "").strip() or DEFAULT_AI_MODEL
            base_url = as_text(item.get("base_url") or DEFAULT_AI_BASE_URL).strip().rstrip("/") or DEFAULT_AI_BASE_URL
            pid = as_text(item.get("id") or "").strip()
            if not pid or pid in seen:
                pid = _new_model_id()
                while pid in seen:
                    pid = _new_model_id()
            seen.add(pid)
            profiles.append({
                "id": pid,
                "name": as_text(item.get("name") or "").strip()[:60] or model[:60],
                "base_url": base_url,
                "api_key": as_text(item.get("api_key") or "").strip(),
                "model": model,
                "reasoning_effort": normalize_reasoning_effort(item.get("reasoning_effort")),
            })
    if not profiles:
        model = as_text(stored.get("model") or DEFAULT_AI_MODEL).strip() or DEFAULT_AI_MODEL
        base_url = as_text(stored.get("base_url") or DEFAULT_AI_BASE_URL).strip().rstrip("/") or DEFAULT_AI_BASE_URL
        profiles.append({
            "id": "default",
            "name": as_text(stored.get("name") or "").strip()[:60] or model[:60],
            "base_url": base_url,
            "api_key": as_text(stored.get("api_key") or "").strip(),
            "model": model,
            "reasoning_effort": normalize_reasoning_effort(stored.get("reasoning_effort")),
        })
    active_id = as_text(stored.get("active_model") or stored.get("active_model_id") or "").strip()
    if not any(p["id"] == active_id for p in profiles):
        active_id = profiles[0]["id"]
    return profiles, active_id


def load_ai_config():
    stored = _load_ai_config_file()
    profiles, active_id = _normalize_stored_profiles(stored)
    active = next((p for p in profiles if p["id"] == active_id), profiles[0])
    base_url = as_text(os.environ.get("TELA_AI_BASE_URL") or active["base_url"] or DEFAULT_AI_BASE_URL).strip().rstrip("/")
    api_key = as_text(os.environ.get("TELA_AI_API_KEY") or active["api_key"] or "").strip()
    model = as_text(os.environ.get("TELA_AI_MODEL") or active["model"] or DEFAULT_AI_MODEL).strip()
    env_refs = os.environ.get("TELA_AI_REF_DIRS")
    ref_dirs = normalize_ref_dirs(env_refs if env_refs is not None else stored.get("ref_dirs"))
    env_reason = os.environ.get("TELA_AI_REASONING_EFFORT")
    reasoning_effort = normalize_reasoning_effort(
        env_reason if env_reason is not None else active["reasoning_effort"]
    )
    return {
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "ref_dirs": ref_dirs,
        "reasoning_effort": reasoning_effort,
        "model_id": active_id,
        "profiles": profiles,
    }


def _mask_key(key):
    if not key:
        return ""
    if len(key) <= 10:
        return "*" * len(key)
    return key[:6] + "****" + key[-4:]


def ai_status():
    from .ai_poselib import poselib_status
    cfg = load_ai_config()
    ref_status = inspect_ref_dirs(cfg["ref_dirs"])
    active_id = cfg.get("model_id") or ""
    models_out = []
    for p in cfg.get("profiles") or []:
        item = {
            "id": p["id"],
            "name": p["name"],
            "model": p["model"],
            "base_url": p["base_url"],
            "api_key_hint": _mask_key(p["api_key"]),
            "configured": bool(p["api_key"]),
            "reasoning_effort": p["reasoning_effort"],
        }
        if p["id"] == active_id:
            # 环境变量覆盖时，激活方案展示实际生效的值
            item["model"] = cfg["model"]
            item["base_url"] = cfg["base_url"]
            item["configured"] = bool(cfg["api_key"])
            item["api_key_hint"] = _mask_key(cfg["api_key"])
            item["reasoning_effort"] = cfg["reasoning_effort"]
        models_out.append(item)
    return {
        "configured": bool(cfg["api_key"]),
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "api_key_hint": _mask_key(cfg["api_key"]),
        "ref_dirs": cfg["ref_dirs"],
        "ref_status": ref_status,
        "poselib_status": poselib_status(),
        "reasoning_effort": cfg["reasoning_effort"],
        "style_presets": style_presets_info(),
        "models": models_out,
        "active_model_id": active_id,
    }


def _write_ai_config(profiles, active_id, ref_dirs):
    cfg = {
        "active_model": active_id,
        "models": profiles,
        "ref_dirs": ref_dirs,
    }
    AI_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(AI_CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")


def save_ai_config(data):
    if not isinstance(data, dict):
        raise ValueError("请求格式不正确")
    with AI_CONFIG_LOCK:
        stored = _load_ai_config_file()
        stored_profiles, stored_active = _normalize_stored_profiles(stored)
        stored_by_id = {p["id"]: p for p in stored_profiles}

        if isinstance(data.get("models"), list):
            raw_models = data["models"][:20]
            if not raw_models:
                raise ValueError("请至少保留一个模型方案")
            profiles = []
            seen = set()
            for idx, item in enumerate(raw_models):
                if not isinstance(item, dict):
                    raise ValueError(f"第 {idx + 1} 个模型方案格式不正确")
                orig_id = as_text(item.get("id") or "").strip()
                old = stored_by_id.get(orig_id) if (orig_id and orig_id not in seen) else None
                pid = orig_id if (orig_id and orig_id not in seen) else _new_model_id()
                while pid in seen:
                    pid = _new_model_id()
                seen.add(pid)
                base_url = as_text(item.get("base_url") or "").strip().rstrip("/")
                if not base_url:
                    raise ValueError(f"第 {idx + 1} 个模型方案的接口地址不能为空")
                if not re.match(r"^https?://", base_url, re.I):
                    raise ValueError(f"第 {idx + 1} 个模型方案的接口地址需以 http:// 或 https:// 开头")
                model = as_text(item.get("model") or "").strip()
                if not model:
                    raise ValueError(f"第 {idx + 1} 个模型方案的模型名称不能为空")
                api_key = as_text(item.get("api_key") or "").strip()
                if not api_key and old:
                    api_key = old["api_key"]
                if len(base_url) > 300 or len(model) > 120 or len(api_key) > 400:
                    raise ValueError("配置内容过长")
                profiles.append({
                    "id": pid,
                    "name": as_text(item.get("name") or "").strip()[:60] or model[:60],
                    "base_url": base_url,
                    "api_key": api_key,
                    "model": model,
                    "reasoning_effort": normalize_reasoning_effort(item.get("reasoning_effort")),
                })
            active_id = ""
            try:
                active_index = int(data.get("active_index"))
            except (TypeError, ValueError):
                active_index = -1
            if 0 <= active_index < len(profiles):
                active_id = profiles[active_index]["id"]
            if not active_id:
                want = as_text(data.get("active_model") or data.get("active_model_id") or "").strip()
                if any(p["id"] == want for p in profiles):
                    active_id = want
                elif any(p["id"] == stored_active for p in profiles):
                    active_id = stored_active
                else:
                    active_id = profiles[0]["id"]
        else:
            # 兼容旧版单模型字段请求：更新当前激活的方案
            profiles = [dict(p) for p in stored_profiles]
            active = next((p for p in profiles if p["id"] == stored_active), profiles[0])
            base_url = as_text(data.get("base_url") if "base_url" in data else active["base_url"]).strip().rstrip("/")
            if not base_url:
                base_url = DEFAULT_AI_BASE_URL
            if not re.match(r"^https?://", base_url, re.I):
                raise ValueError("接口地址需以 http:// 或 https:// 开头")
            model = as_text(data.get("model") if "model" in data else active["model"]).strip()
            if not model:
                raise ValueError("模型名称不能为空")
            if data.get("clear_api_key"):
                api_key = ""
            else:
                api_key = as_text(data.get("api_key") or "").strip() or active["api_key"]
            if len(base_url) > 300 or len(model) > 120 or len(api_key) > 400:
                raise ValueError("配置内容过长")
            name = as_text(data.get("name") if "name" in data else active["name"]).strip()[:60] or model[:60]
            reasoning_effort = normalize_reasoning_effort(
                data.get("reasoning_effort") if "reasoning_effort" in data else active["reasoning_effort"]
            )
            active.update({
                "name": name,
                "base_url": base_url,
                "api_key": api_key,
                "model": model,
                "reasoning_effort": reasoning_effort,
            })
            active_id = active["id"]

        ref_dirs = normalize_ref_dirs(data.get("ref_dirs")) if "ref_dirs" in data else normalize_ref_dirs(stored.get("ref_dirs"))
        _write_ai_config(profiles, active_id, ref_dirs)
        active_profile = next((p for p in profiles if p["id"] == active_id), profiles[0])
        log.info("AI 模型配置已保存: active=%s model=%s base_url=%s reasoning=%s api_key=%s 方案数=%d ref_dirs=%s",
                 active_id, active_profile["model"], active_profile["base_url"],
                 active_profile["reasoning_effort"], _mask_key(active_profile["api_key"]) or "未设置",
                 len(profiles), ref_dirs)
    return ai_status()


def switch_ai_model(model_id):
    pid = as_text(model_id).strip()
    if not pid:
        raise ValueError("请选择要切换的模型方案")
    with AI_CONFIG_LOCK:
        stored = _load_ai_config_file()
        profiles, _active_id = _normalize_stored_profiles(stored)
        target = next((p for p in profiles if p["id"] == pid), None)
        if not target:
            raise ValueError("模型方案不存在，请刷新后重试")
        _write_ai_config(profiles, pid, normalize_ref_dirs(stored.get("ref_dirs")))
        log.info("AI 模型已切换: id=%s model=%s base_url=%s", pid, target["model"], target["base_url"])
    return ai_status()


def build_system_prompt(mode, frames, seg_count, target, chain_continue, style_preset="standard", optimize=False, seamless_merge=False):
    return build_h3_system_prompt(
        mode, frames, seg_count, target, chain_continue,
        style_preset=style_preset, optimize=optimize, seamless_merge=seamless_merge,
    )


SEG_MARKER_RE = re.compile(r"^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*(\d+)[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$", re.M)
SEG_ALT_HEADING_RE = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*|\*\*[ \t]*)?第[ \t]*(\d+)[ \t]*段[ \t]*(?:\*\*)?[ \t]*[:：]?[ \t]*$", re.M)
SEG_SECTION_START_RE = re.compile(r"(?m)^(?:subject_definitions:|integrated_multimodal_description:)")


def normalize_ai_output(text, segments):
    """规范化多段输出：统一段标记，并补全缺失的「第 1 段」标记。"""
    if segments <= 1:
        return text
    # 把「## 第1段」「**第2段**」「第3段：」等整行标题统一成标准标记
    text = SEG_ALT_HEADING_RE.sub(lambda m: f"--- 第{m.group(1)}段 ---", text).strip()
    marks = list(SEG_MARKER_RE.finditer(text))
    if marks:
        if marks[0].start() > 0 and marks[0].group(1) != "1":
            text = "--- 第1段 ---\n" + text
        return text
    # 模型完全没写段标记时，按重复的段首字段拆分
    starts = list(SEG_SECTION_START_RE.finditer(text))
    if len(starts) == segments:
        chunks = []
        for i, m in enumerate(starts):
            end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
            chunks.append(text[m.start():end].strip())
        text = "\n\n".join(f"--- 第{i + 1}段 ---\n{c}" for i, c in enumerate(chunks))
    return text


def _strip_leading_segment_marker(text):
    return re.sub(r"^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*\d+[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*\n+", "", text).strip()


DIALOGUE_SCRIPT_SYSTEM = """你是中文短剧台词编剧。请根据给定的场景、人物、时长与语气要求，写出恰好指定数量与字数的中文台词。
硬性要求：
1. 严格满足要求的句数与总字数：每句 6-9 个汉字（不含标点），总字数必须达到要求范围；不要写 3-5 字的过短句子。
2. 每句台词必须用词不同、意思不同，禁止重复或近似重复；也禁止与全片其他分段已使用的台词重复或近似重复。
3. 台词口语化、自然、贴合人物关系、场景氛围与情绪；安静私密场景用轻柔、亲密、舒缓的短句，不要喊叫、不要激烈争吵。台词内容必须与画面中的姿势、动作、人物状态一致，不要提到画面中不存在的动作或物件（例如画面只是相拥就不要说揉肩、倒水、走路等）。
4. 若提供了「上一段最后台词」，本段台词要自然承接对话语境，但禁止重复上一段说过的任何句子。
5. 只输出 JSON 字符串数组，例如 ["第一句台词", "第二句台词"]；不要输出编号、解释、markdown 代码块或其他文字。"""


def _clean_script_line(raw):
    s = as_text(raw).strip()
    s = re.sub(r"^\s*(?:\d+[.、)]|[-*•])\s*", "", s)
    s = re.sub(r"^\s*\[[^\]]*\]\s*", "", s)
    s = s.strip().strip('"“”「」\'')
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _script_units(s):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", s or ""))
    words = len(re.findall(r"[A-Za-z][A-Za-z'\-]*", s or ""))
    return cjk + words * 2


def _parse_dialogue_script(text):
    raw = as_text(text).strip()
    raw = re.sub(r"^```[a-zA-Z]*\s*\n", "", raw)
    raw = re.sub(r"\n```\s*$", "", raw).strip()
    m = re.search(r"\[.*\]", raw, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, list):
                return [_clean_script_line(x) for x in obj if as_text(x).strip()]
        except Exception:
            pass
    out = []
    for line in raw.splitlines():
        s = _clean_script_line(line)
        if s:
            out.append(s)
    return out


def _segment_needs_dialogue(seg, global_instruction):
    photos = seg.get("photos") or []
    has_voice = any(isinstance(p, dict) and p.get("voice") and not p.get("pose") for p in photos)
    if has_voice:
        return True
    blob = (seg.get("instruction") or "") + " " + (global_instruction or "")
    if re.search(r"沉默|不要说话|不说话|无台词|没有台词|silent|no dialogue|no speech", blob, re.I):
        return False
    if "<d>" in (seg.get("existing") or "").lower():
        return True
    if re.search(r"说话|台词|对白|开口|呢喃|耳语|低语|呻吟|speak|talk|say|dialogue|whisper|murmur", blob, re.I):
        return True
    return False


def _existing_dialogue_lines(seg):
    out = []
    raw = (seg or {}).get("existing") or ""
    for m in re.finditer(r"<d>(.*?)</d>", raw, re.S | re.I):
        s = _clean_script_line(re.sub(r"^\s*\[[^\]]*\]\s*", "", m.group(1)))
        if s and s not in out:
            out.append(s)
    return out


def _generate_dialogue_script(cfg, frames, seg, global_instruction, used_lines=None, prev_lines=None):
    """用一次聚焦的 AI 调用生成符合时长字数预算的台词列表，保证每句不同且字数足够，避免 H3 重复短句。"""
    eff_sec = effective_seconds(frames)
    min_lines, max_lines, min_chars, max_chars, _tail = dialogue_targets(eff_sec)
    existing_raw = seg.get("existing") or ""
    existing_lines = []
    for m in re.finditer(r"<d>(.*?)</d>", existing_raw, re.S | re.I):
        s = _clean_script_line(re.sub(r"^\s*\[[^\]]*\]\s*", "", m.group(1)))
        if s and s not in existing_lines:
            existing_lines.append(s)
    voice_infos = []
    for p in seg.get("photos") or []:
        if isinstance(p, dict) and p.get("voice") and not p.get("pose"):
            voice_infos.append(f"<Subject {p['subject']}> (S{p['subject']})，音色：{p['voice']}")
    user_lines = [
        f"片段时长：{duration_text(frames)}（{eff_sec:.2f} 秒）",
        f"台词要求：恰好 {min_lines}-{max_lines} 句；每句 6-9 个汉字（不含标点）；总字数 {min_chars}-{max_chars} 个汉字。",
        "场景整体要求：" + (global_instruction or "未填写"),
        "本段要求：" + (seg.get("instruction") or "未填写"),
    ]
    if voice_infos:
        user_lines.append("说话人：" + "；".join(voice_infos) + "（台词由该人物说出，内容与语气要贴合其音色与场景）")
    if prev_lines:
        user_lines.append("上一段最后台词（仅用于自然承接对话语境，本段禁止重复这些句子）：" + " / ".join(prev_lines))
    if used_lines:
        user_lines.append("全片前面分段已使用的台词（本段禁止重复或近似重复，必须换用不同措辞）：" + " / ".join(used_lines))
    if existing_lines:
        user_lines.append("现有台词（保留原意与情绪，可扩写、补足或改写为足够句数，但禁止重复）：" + " / ".join(existing_lines))
    if existing_raw:
        user_lines.append("现有提示词节选（仅供把握场景与人物，不要照抄结构）：\n" + existing_raw[:900])
    user_lines.append("请直接输出 JSON 字符串数组，不要输出其他内容。")
    user = "\n".join(user_lines)
    used_keys = {_clean_script_line(x) for x in (used_lines or []) if _clean_script_line(x)}
    best = []
    for attempt in range(3):
        try:
            text, _tr = _chat_completion(cfg, DIALOGUE_SCRIPT_SYSTEM, user, 1024)
        except Exception as e:
            log.warning("AI 台词脚本生成失败（第 %d 次）: %s", attempt + 1, e)
            continue
        lines = _parse_dialogue_script(text)
        uniq = []
        for l in lines:
            if l and l not in uniq and l not in used_keys:
                uniq.append(l)
        total = sum(_script_units(x) for x in uniq)
        best_score = (len(best) >= min_lines, sum(_script_units(x) for x in best))
        cur_score = (len(uniq) >= min_lines, total)
        if not best or cur_score > best_score:
            best = uniq
        if min_lines <= len(uniq) <= max_lines + 1 and total >= min_chars:
            log.info("AI 台词脚本生成完成: %d 句 / %d 字（目标 %d-%d 句 / %d-%d 字）",
                     len(uniq), total, min_lines, max_lines, min_chars, max_chars)
            return uniq
        user += (
            f"\n上一次返回不合格（{len(uniq)} 句，共 {total} 字）：必须恰好 {min_lines}-{max_lines} 句、"
            f"每句 6-9 个汉字、总字数至少 {min_chars} 个汉字、不得重复，也不得与已使用台词重复。请重新输出完整 JSON 数组。"
        )
    log.warning("AI 台词脚本未完全达标，使用最佳结果: %d 句 / %d 字", len(best), sum(_script_units(x) for x in best))
    return best


def _prepare_dialogue_scripts(cfg, frames, segs, global_instruction, target, seamless_merge=False):
    """为需要台词的目标分段生成台词脚本（多段时并发；无缝合并模式按顺序生成并排除前面分段已用台词）。"""
    targets = [s for s in segs if target in ("all", s["index"]) and _segment_needs_dialogue(s, global_instruction)]
    if not targets:
        return {}
    if seamless_merge:
        targets = sorted(targets, key=lambda s: s["index"])
        out = {}
        used_lines = []
        prev_lines = []
        # 先收集目标分段之前各段现有提示词中的台词，避免与历史台词重复
        for s in segs:
            if s["index"] >= targets[0]["index"]:
                break
            for line in _existing_dialogue_lines(s):
                if line not in used_lines:
                    used_lines.append(line)
        if used_lines:
            prev_lines = used_lines[-2:]
        for s in targets:
            try:
                lines = _generate_dialogue_script(
                    cfg, frames, s, global_instruction,
                    used_lines=list(used_lines), prev_lines=list(prev_lines),
                )
                out[s["index"]] = lines
                for line in lines:
                    if line not in used_lines:
                        used_lines.append(line)
                prev_lines = lines[-2:] if lines else prev_lines
            except Exception as e:
                log.warning("第 %d 段台词脚本生成失败: %s", s["index"], e)
        return out
    if len(targets) == 1:
        s = targets[0]
        return {s["index"]: _generate_dialogue_script(cfg, frames, s, global_instruction)}
    out = {}
    with ThreadPoolExecutor(max_workers=min(3, len(targets)), thread_name_prefix="ai-lines") as pool:
        futs = {pool.submit(_generate_dialogue_script, cfg, frames, s, global_instruction): s["index"] for s in targets}
        for fut in as_completed(futs):
            idx = futs[fut]
            try:
                out[idx] = fut.result()
            except Exception as e:
                log.warning("第 %d 段台词脚本生成失败: %s", idx, e)
    return out


POSE_ANGLE_GUIDE = {
    "front": "正面视角：镜头看到人物正面（脸和胸部面向镜头，背部被身体遮挡）",
    "high": "俯视视角：镜头从上方俯拍，必须写清谁在前/后以及身体前后方向，避免前后颠倒",
    "low": "仰视视角：镜头从下方仰拍，必须写清身体前后方向与谁面向/背对镜头",
    "side": "侧面视角：镜头看到人物侧面轮廓，请写明左侧还是右侧面向镜头，以及胸部/臀部朝向画面哪一侧",
    "diag": "斜侧视角：镜头看到斜侧轮廓，请明确是前斜侧还是后斜侧，以及谁面向/背对镜头",
    "正面": "正面视角：镜头看到人物正面（脸和胸部面向镜头，背部被身体遮挡）",
    "俯视": "俯视视角：镜头从上方俯拍，必须写清谁在前/后以及身体前后方向，避免前后颠倒",
    "仰视": "仰视视角：镜头从下方仰拍，必须写清身体前后方向与谁面向/背对镜头",
    "侧面": "侧面视角：镜头看到人物侧面轮廓，请写明左侧还是右侧面向镜头，以及胸部/臀部朝向画面哪一侧",
    "斜侧": "斜侧视角：镜头看到斜侧轮廓，请明确是前斜侧还是后斜侧，以及谁面向/背对镜头",
}


def pose_orientation_hint(pose):
    """根据姿势库名称/角度给出确定性的镜头朝向提示，避免 AI 猜错前后方向。"""
    name = as_text(pose.get("name") or "")
    angle = as_text(pose.get("angle") or "").strip().lower()
    if re.search(r"后入|背后|背向|背对|俯卧|趴", name):
        return "该姿势为背面/后侧视角：镜头看到女性后背与臀部，胸部位于身体另一侧、不直接露给镜头；男性在女性身后。"
    if re.search(r"侧卧|侧位|侧向|立位贴身|骑乘", name) or angle in ("side", "侧面"):
        return "该姿势为侧面视角：镜头看到两人侧面轮廓，女性背/臀朝向远离男性的一侧，胸部朝下或远离镜头不直接暴露；请写明左/右侧。"
    if re.search(r"传教士|仰卧|面对面", name) or angle in ("front", "正面"):
        return "该姿势为正面/前侧视角：女性仰卧或面向镜头，脸和胸部朝向镜头/上方，背部被遮挡；请明确说明。"
    if angle in ("high", "俯视"):
        return "该姿势为俯视视角：镜头从上往下，必须写清谁在前/后以及身体前后方向，避免前后颠倒。"
    if angle in ("low", "仰视"):
        return "该姿势为仰视视角：镜头从下往上，必须写清谁在前/后与谁面向/背对镜头。"
    return "请根据姿势参考图明确镜头看到的是正面/背面/侧面以及两人前后朝向。"


def _append_segment_detail(lines, s, mode, frames=None, dialogue_scripts=None, seamless_merge=False, total_segs=None):
    from .ai_poselib import format_pose_label
    i = s["index"]
    lines.append(f"【第 {i} 段】")
    char_cnt = len([p for p in (s.get("photos") or []) if isinstance(p, dict) and not p.get("pose")])
    if mode == "ref":
        if s["photos"]:
            parts = []
            for p in s["photos"]:
                subj = p["subject"]
                pose = p.get("pose")
                if pose:
                    plabel = format_pose_label(pose) or "姿势参考"
                    angle_key = as_text(pose.get("angle") or "").strip().lower()
                    guide = POSE_ANGLE_GUIDE.get(angle_key, "请按该姿势参考图明确镜头看到的是正面/背面/侧面以及身体前后朝向")
                    orient_hint = pose_orientation_hint(pose)
                    parts.append(
                        f"<Picture {subj}>（【姿势与机位参考图，非人物外观参考】：{plabel}；{guide}；{orient_hint} — "
                        "仅参考人体姿势、肢体位置与机位角度，严禁沿用线条画风/人偶外观/白底，也不要作为独立人物角色 <Subject>；"
                        "若参考图是背面/后斜侧/侧面视角，提示词必须保持同一视角，禁止翻转成正面；"
                        "极端折叠或扭曲姿势请改写成稳定自然的近似姿势）"
                    )
                elif p.get("voice"):
                    parts.append(
                        f"<Picture {subj}> / <Subject {subj}>（已绑定音色：{p['voice']}，说话人用 (S{subj})；"
                        "summary 必须以 [reference generation + audio reference] 开头并提及 <Audio N>，台词必须写成 "
                        "<Subject N> (SN) says, <d>[语言] 台词</d>；<d> 内必须是真实可读的台词句子，禁止只写呻吟/拟声词/省略号，"
                        "呻吟喘息写到正文或 overall_soundscape，否则 H3 会直接复用参考音频；"
                        "音色只由参考音色决定，正文不要写具体音色/音高形容词（如 sweet/bright/high-pitched/deep/husky/airy）；"
                        "但必须明确写出贴合场景的语气/情绪/音量/语速/停顿（安静私密场景用 soft/quiet/gentle/tender/slow/unhurried/with natural pauses），"
                        "参考音色只参考音色，不要复制参考音频的语速/音量/情绪/表达方式；"
                        "不要堆叠改变发声质量的描述（whisper/breathy/breath-broken/trembling/shaky/nasal/muffled 等，除非用户明确要求）；"
                        "每句台词只说一次，禁止重复或循环同一句，请严格按下方「本段时长与台词节奏」的台词数量与总字数预算安排（每句约 6-9 字，按预算写足句数），句间留自然停顿，否则 H3 会重复同一句填充时长；"
                        "summary 与 detailed_description 中请用 <Audio N> 明确引用该音色参考"
                        "（如 using <Audio 1> strictly as the voice-timbre reference without copying its speaking rate, volume, or emotion），"
                        "但不要手写 <Audio N> is the voice-timbre reference... 定义行或 <Audio N>: reference - ... 保留行（由程序自动注入）；"
                        "编号必须严格按参考图顺序（第 1 张人物图 = <Picture 1> = <Subject 1>，第 2 张 = <Picture 2> = <Subject 2>），不要按性别或角色重排编号；"
                        f"注意：这张参考图（第 {subj} 张）绑定了音色「{p['voice']}」，因此 <Subject {subj}> (S{subj}) 必须是说话人，"
                        f"请把 <Subject {subj}> 写成与该音色相符的人物（如音色为女声则写成女性），台词只能由 <Subject {subj}> (S{subj}) 说出并引用 <Audio K>；"
                        "其他人物不得说话，也不得引用该 <Audio K>）"
                    )
                else:
                    parts.append(f"<Picture {subj}> / <Subject {subj}>（未绑定音色，AI 自动音色）")
            lines.append("- 本段参考图：" + "；".join(parts))
            if char_cnt >= 2:
                lines.append(
                    "- 双人解剖/朝向硬性要求：两具身体是独立个体，只在明确写出的接触点接触，其余部位轮廓分离清晰；"
                    "必须为每个 <Subject N> 写明面向/背对镜头的方向、脸部朝向、胸部与臀部相对镜头及对方的位置与遮挡关系（只有脸/胸真正朝镜头才写 faces the camera；侧面写 left/right profile faces the camera；背面写 back/buttocks face the camera 且 chest faces away from the camera，禁止同一人同时写 faces the camera 和 back/buttocks face the camera）；"
                    "背对/侧面视角时，镜头看到的是后背/侧身，胸部位于身体另一侧、不直接暴露给镜头（可由后方伸来的手抚摸/覆盖，但被身体遮挡）；从背后环抱时是后面的人伸手到前面人的腰部/髋部/肋骨/胸前且被身体遮挡，前面的人手放在自己腿/床面或对方腿上；"
                    "背向坐位/坐在怀里时必须写明：两人朝同一方向背对镜头，女性坐在男性正前方、后背贴男性胸口，男性胸口朝向女性后背，镜头从后方拍两人，两人都不转向镜头；"
                    "禁止 bodies connected/merged/fused、connection unbroken、overlapping bodies 等易融合表述；"
                    "姿势参考若是背面/侧面必须保持该视角不得翻转成正面；膝盖抵肩、躯干平行地面等极端折叠改为稳定自然近似（膝盖自然弯曲、躯干适度前倾、关节在正常范围）；"
                    "人物参考照片可能是正面照，仅用于脸/发型/身体身份，不决定镜头角度；若姿势为背面/侧面，必须按姿势参考写背面/侧面，不能照抄参考照片的正面朝向；"
                    "臀部永远是骨盆后侧、位于腹部背面，不得写到身体前面；"
                    "为每个 <Subject N> 写明左右手各自位置与接触点、左右腿/膝盖/脚的位置与接触面；避免 pressed tightly/flush/intertwined/tangled/locked together 等易融合表述；"
                    "在 detailed_description 末尾写一句 Camera & anatomy anchor 总结每个 Subject 的镜头朝向、胸部/臀部位置、谁在前/后以及两具身体保持分离；"
                    "优先稳定的侧面或后斜侧中景/四分之三机位，画面要么全身双脚完整入镜，要么干净裁切在大腿中部/腰部，不要把残缺的脚或多余肢体硬塞进画面。"
                )
        else:
            lines.append("- 本段参考图：未选择（请用 1-2 个通用 <Subject N> / <Picture N> 编写）")
    elif mode == "i2v":
        if s["photos"]:
            pose = s["photos"][0].get("pose")
            if pose:
                lines.append(f"- 本段首帧图：已选择，对应 <Picture 1>（姿势参考：{format_pose_label(pose)}）")
            else:
                lines.append("- 本段首帧图：已选择，对应 <Picture 1>")
        else:
            lines.append("- 本段首帧图：未选择")
    else:
        lines.append("- 本段参考图：文生视频无需参考图")
    multi_total = total_segs or 0
    if seamless_merge and (multi_total > 1 or i > 1):
        if i == 1:
            lines.append(
                "- 衔接：全片第 1 段（分段视频合并已开启：结尾必须停在动作进行中，保持姿势/机位/光线/环境声连续，"
                "便于第 2 段从最后一帧无缝接续；不要以完成动作、淡出、黑场、the end 或 final shot 收尾）"
            )
        else:
            lines.append(
                "- 衔接：无缝接续上一段最后一帧（必须保持相同的姿势/位置/机位/景别/光线/服装道具状态/环境声与动作阶段；"
                "正文必须以 [Shot 1] 开头，紧跟一句复述当前连续状态，再推进本段新动作；禁止重新开场、禁止重置姿势、禁止重复上一段动作或台词）"
            )
    elif i == 1:
        lines.append("- 衔接：全片第 1 段")
    elif s.get("continue_from_prev"):
        lines.append("- 衔接：接续上一段末尾画面继续发展")
    else:
        lines.append("- 衔接：独立片段（不接续上一段画面）")
    if frames:
        eff_sec = effective_seconds(frames)
        lines.append(
            f"- 本段时长与台词节奏：{duration_text(frames)}；{dialogue_budget_rule(eff_sec)} "
            "每句台词只出现一次，禁止重复；必须严格按以上台词数量与总字数预算安排（每句约 6-9 字，按预算写足句数），句间留自然停顿；语气/音量/语速必须贴合场景（安静私密场景用轻柔小声、清晰不急促，不要高音量或快速说话）。"
        )
    script = (dialogue_scripts or {}).get(i)
    if script:
        lines.append(
            "- 本段必须使用的台词（严格按顺序全部使用，每句只说一次，不得增删改、不得重复；"
            "每句必须写成 <Subject N> (SN) says, ... <d>[语言] 台词</d> 并放在明确时间点）："
        )
        for idx, line in enumerate(script, 1):
            lines.append(f"  {idx}. {line}")
    if s["instruction"]:
        lines.append("- 本段要求：" + s["instruction"])
    else:
        default_note = "（第 2 段起请精确承接上一段结尾状态继续，不要重新开场或重复动作/台词）" if seamless_merge and i > 1 else (
            "（第 2 段起请自然承接上一段）" if i > 1 else "（请根据整体要求创作）"
        )
        lines.append("- 本段要求：未填写" + default_note)
    if s["existing"]:
        lines.append("- 现有提示词（作为修改基础：保留有效结构与细节，只改动要求调整的部分）：")
        lines.append(s["existing"])
    else:
        lines.append("- 现有提示词：无")
    lines.append("")


def build_user_message(global_instruction, mode, frames, segs, target, chain_continue, ref_context="", focus_target=None, optimize=False, dialogue_scripts=None, seamless_merge=False, prev_generated=""):
    lines = []
    if optimize:
        lines.append("当前任务：优化现有提示词（保留原提示词的核心剧情、人物、动作、场景、台词含义与参考图/音色用途，按 H3 规范修复结构与表达，不要无故重写或新增剧情）。")
        if global_instruction:
            lines += ["额外优化要求 / 全局描述：", global_instruction, ""]
        else:
            lines += ["额外优化要求：无（仅按 H3 规范与画面/时长/参考配置优化）", ""]
    elif global_instruction:
        lines += ["用户整体要求 / 全局描述：", global_instruction, ""]
    else:
        lines += ["用户整体要求：未填写（请根据各分段配置创作）", ""]
    if seamless_merge and len(segs) > 1:
        cont_line = (
            f"续写方式：分段视频合并（无缝衔接）—— 全片按一条连续长镜头拆分为 {len(segs)} 段，"
            "段间零重叠、零重复、无跳变；第 2 段起必须精确承接上一段最后一帧的姿态、位置、机位、光线、环境声与动作阶段，"
            "禁止重新开场、禁止重复动作或台词；合并后须像一次连续生成"
        )
    else:
        cont_line = "续写方式：" + ("段间续写（第 2 段起接续上一段末尾画面）" if chain_continue and len(segs) > 1 else "每段独立生成")
    lines += [
        f"生成模式：{MODE_NAMES.get(mode, mode)}",
        f"总段数：{len(segs)}",
        f"每段时长：{duration_text(frames)}",
        cont_line,
        "台词与表演：每句台词只说一次，禁止重复或循环同一句；台词数量与长度按每段时长安排（慢速、句间停顿）；语气/音量/语速需贴合场景（安静私密场景用轻柔小声、慢速不急促，避免高音量、语速过快或复制参考音频的表达方式）。",
        "",
    ]
    if focus_target is not None:
        # 把跨段共享的参考库与全片概览前置，最大化命中上游 Prompt Cache，再把目标段完整配置放在末尾
        if ref_context:
            lines += ["---", ref_context, "---", ""]
        if len(segs) > 1:
            lines.append("全片各段概览（仅用于把握前后衔接与整体风格一致，不要输出非目标段）：")
            for s in segs:
                brief = " ".join((s["instruction"] or "").split())[:120]
                lines.append(f"- 第 {s['index']} 段：{brief or '未填写'}")
            lines.append("")
        ts = next((s for s in segs if s["index"] == focus_target), None)
        if seamless_merge and ts is not None and len(segs) > 1:
            prev_s = next((x for x in segs if x["index"] == ts["index"] - 1), None)
            next_s = next((x for x in segs if x["index"] == ts["index"] + 1), None)
            if prev_s is not None:
                lines.append("上一段（本段必须精确承接其最后一帧状态）：")
                lines.append("- 上一段要求：" + (prev_s["instruction"] or "未填写"))
                if prev_s["existing"]:
                    lines.append("- 上一段现有提示词结尾（仅供把握衔接状态，不要照抄）：")
                    lines.append(prev_s["existing"][-1200:])
                lines.append("")
            if next_s is not None:
                lines.append("下一段（本段结尾须自然交棒，停在动作进行中）：")
                lines.append("- 下一段要求：" + (next_s["instruction"] or "未填写"))
                lines.append("")
            if prev_generated:
                lines.append("上一段已生成提示词结尾（本段必须精确承接其最后一帧状态，不要照抄）：")
                lines.append(prev_generated[-1200:])
                lines.append("")
        lines.append(f"当前需要生成的目标分段配置（请严格使用本段的参考图、音色与要求）：")
        if ts is not None:
            _append_segment_detail(
                lines, ts, mode, frames, dialogue_scripts,
                seamless_merge=seamless_merge, total_segs=len(segs),
            )
    else:
        lines.append("分段配置（每段的参考图与音色按该段实际生效的图片计算，请严格使用）：")
        for s in segs:
            _append_segment_detail(
                lines, s, mode, frames, dialogue_scripts,
                seamless_merge=seamless_merge, total_segs=len(segs),
            )
    if target == "all":
        if optimize:
            if len(segs) > 1:
                lines.append(f"任务：请逐一优化以上全部 {len(segs)} 段的现有提示词，严格使用 --- 第1段 --- 至 --- 第{len(segs)}段 --- 标记，每段完整包含规定字段；保留各段原意与设定，不要新增无关剧情。")
            else:
                lines.append("任务：请优化以上现有提示词，保留原意与设定，只按 H3 规范修复结构与表达。")
        elif len(segs) > 1:
            extra = "；分段视频合并已开启：全片须按一条连续长镜头规划，段间零重叠、零重复，合并后像一次连续生成" if seamless_merge else ""
            lines.append(f"任务：请根据以上最终配置生成全部 {len(segs)} 段提示词，严格使用 --- 第1段 --- 至 --- 第{len(segs)}段 --- 标记，每段完整包含规定字段{extra}。")
        else:
            lines.append("任务：请根据以上最终配置生成提示词。")
    elif optimize:
        lines.append(f"任务：请只输出【第 {target} 段】优化后的提示词，不要输出段标记，也不要输出其他段；必须保留该段现有提示词的核心内容与设定，重点修复 H3 规范、结构与表达，不要无故重写。")
    else:
        lines.append(f"任务：请只输出【第 {target} 段】的提示词，不要输出段标记，也不要输出其他段。")
        if seamless_merge and len(segs) > 1:
            lines.append("分段视频合并已开启：本段必须与前后段无缝衔接（正文以 [Shot 1] 开头并复述上一段最后一帧状态、结尾停在动作进行中交棒下一段），禁止重复其他段动作或台词。")
        ts = next((s for s in segs if s["index"] == target), None)
        if ts and ts["existing"]:
            lines.append("该段提供了现有提示词：请在此基础上按要求修改（保留有效的字段结构、参考图/音色/台词等细节，只改动需要调整的部分；若本段要求为空，则按整体要求优化，不要无故重写）。")
        elif ts and not ts["instruction"] and not global_instruction:
            lines.append("请根据该段配置与前后段规划补全该段提示词。")
    if ref_context and focus_target is None:
        lines += ["", "---", ref_context]
    return "\n".join(lines)


def _normalize_photos(raw):
    from .ai_poselib import lookup_pose_by_filename
    photos = []
    for p in (raw or [])[:8]:
        if not isinstance(p, dict):
            continue
        try:
            subj = int(p.get("subject"))
        except (TypeError, ValueError):
            continue
        if 1 <= subj <= 8:
            name = as_text(p.get("name") or "").strip()[:160]
            pose = lookup_pose_by_filename(name) if name else None
            if not pose and p.get("is_pose"):
                pose = {
                    "id": "",
                    "key": "",
                    "code": as_text(p.get("pose_code") or "").strip()[:32],
                    "name": as_text(p.get("pose_name") or "").strip()[:80],
                    "system": "",
                    "category": "",
                    "angle": as_text(p.get("pose_angle") or "").strip()[:24],
                }
            photos.append({
                "subject": subj,
                "voice": "" if pose else as_text(p.get("voice") or "").strip()[:80],
                "name": name,
                "pose": pose,
            })
    photos.sort(key=lambda x: x["subject"])
    return photos


def _collect_voice_refs(mode, segs, target="all"):
    """返回本次生成涉及的各分段绑定音色（渲染时会由程序自动注入 Audio 定义块）。"""
    if mode != "ref":
        return []
    out = []
    for s in segs:
        if target not in ("all", s["index"]):
            continue
        for p in s.get("photos") or []:
            if not isinstance(p, dict) or p.get("pose") or not p.get("voice"):
                continue
            out.append({
                "segment": s["index"],
                "subject": p["subject"],
                "voice": p["voice"],
            })
    return out


def _parse_segments(data):
    raw = data.get("segments")
    segs = []
    if isinstance(raw, list):
        seen_idx = set()
        for pos, item in enumerate(raw[:MAX_SEGMENTS]):
            if not isinstance(item, dict):
                continue
            try:
                idx = int(item.get("index") or (pos + 1))
            except (TypeError, ValueError):
                idx = pos + 1
            idx = max(1, min(MAX_SEGMENTS, idx))
            if idx in seen_idx:
                continue
            seen_idx.add(idx)
            segs.append({
                "index": idx,
                "instruction": as_text(item.get("instruction")).strip()[:MAX_INSTRUCTION_CHARS],
                "existing": strip_voice_prompt(as_text(item.get("existing")).strip())[:MAX_EXISTING_CHARS],
                "photos": _normalize_photos(item.get("photos")),
                "continue_from_prev": bool(item.get("continue_from_prev")),
            })
        segs.sort(key=lambda s: s["index"])
    else:
        # 兼容旧请求格式：instruction + segments(数字) + photo_count + voices
        legacy_instr = as_text(data.get("instruction")).strip()[:MAX_INSTRUCTION_CHARS]
        try:
            count = int(raw or 1)
        except (TypeError, ValueError):
            count = 1
        count = max(1, min(MAX_SEGMENTS, count))
        try:
            photo_count = int(data.get("photo_count") or 0)
        except (TypeError, ValueError):
            photo_count = 0
        photo_count = max(0, min(8, photo_count))
        voice_map = {}
        for v in (data.get("voices") or []):
            if not isinstance(v, dict):
                continue
            try:
                subj = int(v.get("subject"))
            except (TypeError, ValueError):
                continue
            if 1 <= subj <= 8:
                voice_map[subj] = as_text(v.get("title") or "").strip()[:80]
        photos = [{"subject": i + 1, "voice": voice_map.get(i + 1, "")} for i in range(photo_count)]
        chain_cont = bool(data.get("chain_continue"))
        segs = [{
            "index": i + 1,
            "instruction": legacy_instr,
            "existing": "",
            "photos": photos,
            "continue_from_prev": chain_cont and i > 0,
        } for i in range(count)]
    if not segs:
        raise ValueError("请至少配置一个分段")
    return segs


def _resolve_request_context(data):
    cfg = load_ai_config()
    if not cfg["api_key"]:
        raise ValueError("未配置 AI 接口密钥，请在 ui/ai_config.json 中填写 api_key")
    mode = as_text(data.get("mode") or "ref").strip()
    if mode not in ("ref", "i2v", "t2v"):
        mode = "ref"
    try:
        frames = int(data.get("frames") or 73)
    except (TypeError, ValueError):
        frames = 73
    frames = max(5, min(MAX_FRAMES, frames))
    segs = _parse_segments(data)
    global_instruction = as_text(data.get("global_instruction") or data.get("instruction")).strip()[:MAX_INSTRUCTION_CHARS]
    seamless_merge = bool(data.get("merge_segments") or data.get("seamless_merge"))
    chain_continue = bool(data.get("chain_continue")) or seamless_merge
    raw_target = data.get("target", "all")
    if raw_target in (None, "", "all"):
        target = "all"
    elif raw_target == "global":
        target = "global"
    else:
        try:
            target = int(raw_target)
        except (TypeError, ValueError):
            raise ValueError("目标分段不正确")
        if target not in [s["index"] for s in segs]:
            raise ValueError("目标分段不存在")
    return cfg, mode, frames, segs, global_instruction, chain_continue, target, seamless_merge


def _extract_content_piece(val):
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        parts = []
        for item in val:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                txt = item.get("text")
                if txt is None:
                    txt = item.get("content")
                if isinstance(txt, str):
                    parts.append(txt)
        return "".join(parts)
    return as_text(val)


def _strip_code_fences(text):
    text = as_text(text).strip()
    text = re.sub(r"^```[a-zA-Z]*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text).strip()
    return text


def _parse_json_completion(raw):
    obj = json.loads(raw)
    if isinstance(obj, dict) and obj.get("error") and not obj.get("choices"):
        err = obj["error"]
        msg = err.get("message") if isinstance(err, dict) else as_text(err)
        raise RuntimeError(f"AI 接口返回错误：{msg or raw[:300]}")
    choice = obj["choices"][0]
    msg_obj = choice.get("message") or {}
    content = _extract_content_piece(msg_obj.get("content"))
    reasoning = _extract_content_piece(msg_obj.get("reasoning_content") or msg_obj.get("reasoning"))
    finish_reason = as_text(choice.get("finish_reason") or "").strip().lower()
    usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
    return content, reasoning, finish_reason, usage, raw[:800]


def _read_completion_response(resp, t_start):
    """读取上游响应：支持 SSE 流式分片（防网关空闲断开）并自动兼容纯 JSON 响应。"""
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype and "text/event-stream" not in ctype:
        raw = resp.read().decode("utf-8", "replace")
        ttft = time.time() - t_start
        content, reasoning, finish_reason, usage, preview = _parse_json_completion(raw)
        return content, reasoning, finish_reason, usage, preview, ttft, len(raw), False

    content_parts = []
    reasoning_parts = []
    finish_reason = ""
    usage = {}
    preview_chunks = []
    preview_len = 0
    total_bytes = 0
    ttft = None
    saw_sse = False
    non_sse_lines = []

    while True:
        raw_line = resp.readline()
        if not raw_line:
            break
        total_bytes += len(raw_line)
        line_str = raw_line.decode("utf-8", "replace")
        stripped = line_str.strip()
        if not stripped:
            continue
        if preview_len < 800:
            preview_chunks.append(stripped)
            preview_len += len(stripped) + 1
        if not saw_sse:
            if stripped.startswith(("data:", "event:", ":", "id:", "retry:")):
                saw_sse = True
            else:
                # 上游忽略了 stream=true 或在 event-stream 头下直接返回了 JSON
                non_sse_lines.append(line_str)
                rest = resp.read().decode("utf-8", "replace")
                raw = "".join(non_sse_lines) + rest
                ttft = time.time() - t_start
                content, reasoning, finish_reason, usage, preview = _parse_json_completion(raw)
                return content, reasoning, finish_reason, usage, preview, ttft, len(raw), False
        if stripped.startswith(":") or not stripped.startswith("data:"):
            continue
        data_str = stripped[5:].strip()
        if not data_str:
            continue
        if data_str == "[DONE]":
            break
        if ttft is None:
            ttft = time.time() - t_start
        try:
            obj = json.loads(data_str)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("error") and not obj.get("choices"):
            err = obj["error"]
            msg = err.get("message") if isinstance(err, dict) else as_text(err)
            raise RuntimeError(f"AI 接口流式返回错误：{msg or data_str[:300]}")
        if isinstance(obj.get("usage"), dict) and obj["usage"]:
            usage = obj["usage"]
        choices = obj.get("choices")
        if not isinstance(choices, list) or not choices:
            continue
        ch = choices[0] if isinstance(choices[0], dict) else {}
        fr = as_text(ch.get("finish_reason") or "").strip().lower()
        if fr:
            finish_reason = fr
        delta = ch.get("delta") if isinstance(ch.get("delta"), dict) else ch.get("message")
        if isinstance(delta, dict):
            c_piece = _extract_content_piece(delta.get("content"))
            if c_piece:
                content_parts.append(c_piece)
            r_piece = _extract_content_piece(delta.get("reasoning_content") or delta.get("reasoning"))
            if r_piece:
                reasoning_parts.append(r_piece)

    if ttft is None:
        ttft = time.time() - t_start
    preview = " ".join(preview_chunks)[:800]
    return "".join(content_parts), "".join(reasoning_parts), finish_reason, usage, preview, ttft, total_bytes, True


_MAX_TOKENS_CAP_RE = re.compile(
    r"(?:<=|less than or equal to|at most|maximum(?:\s+allowed)?(?:\s+is|\s+of|:)?|exceeds?(?:\s+the)?(?:\s+maximum)?(?:\s+of)?|\[\s*\d+\s*,\s*)(\d{3,6})",
    re.I,
)


def _step_down_max_tokens(detail, cur_max):
    m = _MAX_TOKENS_CAP_RE.search(detail or "")
    if m:
        cap = int(m.group(1))
        if 1024 <= cap < cur_max:
            return cap
    for cand in (8192, 4096):
        if cand < cur_max:
            return cand
    return None


def _resolve_initial_reasoning_effort(cfg):
    pref = normalize_reasoning_effort(cfg.get("reasoning_effort"))
    if pref == "auto":
        return "none"
    if pref == "default":
        return ""
    return pref


def _reasoning_tokens_of(usage):
    if not isinstance(usage, dict):
        return 0
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict):
        try:
            return int(details.get("reasoning_tokens") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def _request_completion_once(cfg, system, user, max_tokens, reasoning_effort):
    url = cfg["base_url"] + "/chat/completions"
    model_key = (cfg["base_url"], cfg["model"])
    with _CAP_LOCK:
        known_cap = _MODEL_MAX_TOKENS_CAP.get(model_key)
        use_stream = model_key not in _UNSUPPORTED_STREAM
        effort = reasoning_effort
        if effort and (cfg["base_url"], cfg["model"], effort) in _UNSUPPORTED_REASONING:
            effort = ""
    cur_max = min(max_tokens, known_cap) if known_cap else max_tokens

    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream, application/json",
        "Authorization": "Bearer " + cfg["api_key"],
        "User-Agent": AI_USER_AGENT,
    }

    last_err = ""
    net_attempts = 0
    compat_attempts = 0

    while True:
        payload = {
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.7,
            "max_tokens": cur_max,
            "stream": use_stream,
        }
        if effort:
            payload["reasoning_effort"] = effort
        body_bytes = json.dumps(payload).encode("utf-8")
        log.info(
            "AI 接口请求: model=%s url=%s stream=%s reasoning=%s max_tokens=%d system_chars=%d user_chars=%d payload_bytes=%d",
            cfg["model"], url, use_stream, effort or "default", cur_max, len(system), len(user), len(body_bytes),
        )
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        t_attempt = time.time()
        try:
            with urllib.request.urlopen(req, timeout=AI_REQUEST_TIMEOUT) as resp:
                http_code = resp.status
                content, reasoning, finish_reason, usage, preview, ttft, resp_size, was_sse = _read_completion_response(resp, t_attempt)
            elapsed = time.time() - t_attempt
            log.info(
                "AI 接口响应: HTTP %s attempt=%d/3 stream=%s ttft=%.2fs 耗时=%.2fs 响应字节=%d",
                http_code, net_attempts + 1, was_sse, ttft, elapsed, resp_size,
            )
            return {
                "content": content,
                "reasoning": reasoning,
                "finish_reason": finish_reason,
                "usage": usage,
                "preview": preview,
                "max_tokens": cur_max,
                "reasoning_effort": effort,
            }
        except urllib.error.HTTPError as e:
            elapsed = time.time() - t_attempt
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:2000]
            except Exception:
                pass
            detail_low = detail.lower()
            # 对不支持 reasoning_effort / 过大 max_tokens / stream 的兼容接口做自动降级重试
            if e.code in (400, 422) and compat_attempts < 3:
                if "max_tokens" in detail_low or "max_completion_tokens" in detail_low:
                    next_cap = _step_down_max_tokens(detail, cur_max)
                    if next_cap:
                        compat_attempts += 1
                        with _CAP_LOCK:
                            _MODEL_MAX_TOKENS_CAP[model_key] = next_cap
                        log.warning("AI 接口 max_tokens=%d 超出模型限制（HTTP %s），自动降级为 %d 重试: %s",
                                    cur_max, e.code, next_cap, " ".join(detail.split())[:400])
                        cur_max = next_cap
                        continue
                if effort and (
                    "reasoning_effort" in detail_low
                    or "reasoning" in detail_low
                    or (
                        not any(k in detail_low for k in ("model", "messages", "api_key", "quota", "balance"))
                        and any(k in detail_low for k in ("unrecognized", "unknown", "unexpected", "extra_forbidden", "not supported"))
                    )
                ):
                    compat_attempts += 1
                    with _CAP_LOCK:
                        _UNSUPPORTED_REASONING.add((cfg["base_url"], cfg["model"], effort))
                    log.warning("AI 接口不支持 reasoning_effort=%s（HTTP %s），自动改为默认参数重试: %s",
                                effort, e.code, " ".join(detail.split())[:400])
                    effort = ""
                    continue
                if use_stream and "stream" in detail_low:
                    compat_attempts += 1
                    with _CAP_LOCK:
                        _UNSUPPORTED_STREAM.add(model_key)
                    log.warning("AI 接口不支持流式响应（HTTP %s），自动切换非流式重试: %s",
                                e.code, " ".join(detail.split())[:400])
                    use_stream = False
                    continue

            msg = f"AI 接口返回错误（HTTP {e.code}）：{detail or e.reason}"
            retryable = e.code >= 500 or e.code == 429
            if retryable and net_attempts < 2:
                net_attempts += 1
                last_err = msg
                wait_s = (2.0 if e.code == 429 else 1.5) * net_attempts
                log.warning("AI 接口临时错误: attempt=%d/3 HTTP %s 耗时=%.2fs model=%s url=%s detail=%s；%.1fs 后重试",
                            net_attempts, e.code, elapsed, cfg["model"], url,
                            " ".join(detail.split())[:800], wait_s)
                time.sleep(wait_s)
                continue
            log.error("AI 接口返回错误: attempt=%d/3 HTTP %s 耗时=%.2fs model=%s url=%s detail=%s",
                      net_attempts + 1, e.code, elapsed, cfg["model"], url, " ".join(detail.split())[:1500])
            raise RuntimeError(msg)
        except Exception as e:
            elapsed = time.time() - t_attempt
            last_err = str(e) if isinstance(e, RuntimeError) and str(e).startswith("AI 接口") else f"AI 接口请求失败：{e}"
            if net_attempts < 2:
                net_attempts += 1
                wait_s = 1.5 * net_attempts
                log.warning("AI 接口请求异常: attempt=%d/3 耗时=%.2fs model=%s url=%s %s: %s；%.1fs 后重试",
                            net_attempts, elapsed, cfg["model"], url, type(e).__name__, e, wait_s, exc_info=True)
                time.sleep(wait_s)
                continue
            log.error("AI 接口请求最终失败: attempt=%d/3 耗时=%.2fs model=%s url=%s %s: %s",
                      net_attempts + 1, elapsed, cfg["model"], url, type(e).__name__, e, exc_info=True)
            raise RuntimeError(last_err)


def _chat_completion(cfg, system, user, max_tokens=AI_SINGLE_MAX_TOKENS):
    cur_max = max_tokens
    cur_effort = _resolve_initial_reasoning_effort(cfg)
    best_fallback = None  # (text, truncated)

    for recovery in range(2):
        res = _request_completion_once(cfg, system, user, cur_max, cur_effort)
        text = _strip_code_fences(res["content"])
        reason_chars = len(res["reasoning"])
        finish_reason = res["finish_reason"]
        usage = res["usage"]
        reason_toks = _reasoning_tokens_of(usage)
        used_max = res["max_tokens"]
        used_effort = res["reasoning_effort"]
        truncated = finish_reason == "length"

        if not text:
            reason_exhausted = truncated and (reason_chars > 0 or reason_toks > 0)
            log.error(
                "AI 返回内容为空: recovery=%d/2 finish_reason=%s reasoning_chars=%d reasoning_tokens=%d max_tokens=%d usage=%s 响应前 800 字符=%s",
                recovery + 1, finish_reason or "-", reason_chars, reason_toks, used_max, usage,
                " ".join(res["preview"].split()),
            )
            if recovery == 0:
                cur_max = min(AI_MAX_TOKENS_CAP, max(used_max * 2, AI_SINGLE_MAX_TOKENS))
                if used_effort != "none":
                    cur_effort = "none"
                log.warning(
                    "AI 返回正文为空（%s），自动调整为 max_tokens=%d reasoning=%s 重试",
                    "思考内容耗尽长度上限" if reason_exhausted else "空响应",
                    cur_max, cur_effort or "default",
                )
                continue
            if best_fallback is not None:
                return best_fallback
            if reason_exhausted:
                raise RuntimeError(
                    f"AI 思考过程耗尽输出长度上限（max_tokens={used_max}），未生成正文；请在「模型配置」中保持「自动优化」关闭冗长思考，或更换模型"
                )
            raise RuntimeError("AI 返回内容为空，请重试")

        # 若因思考占用大量额度导致正文截断，自动尝试提高额度并关闭思考重试一次（保留已有结果兜底）
        if truncated and recovery == 0 and (reason_chars > len(text) or reason_toks >= used_max // 2):
            best_fallback = (text, True)
            next_max = min(AI_MAX_TOKENS_CAP, max(used_max * 2, AI_SINGLE_MAX_TOKENS))
            next_effort = "none" if used_effort != "none" else used_effort
            if next_max > used_max or next_effort != used_effort:
                log.warning(
                    "AI 思考占用过多长度导致正文截断（content=%d chars, reasoning=%d chars, max_tokens=%d），自动调整为 max_tokens=%d reasoning=%s 重试",
                    len(text), reason_chars, used_max, next_max, next_effort or "default",
                )
                cur_max = next_max
                cur_effort = next_effort
                continue

        if best_fallback is not None and truncated and len(text) < len(best_fallback[0]):
            text, truncated = best_fallback

        log.info(
            "AI 回复解析完成: chars=%d reasoning_chars=%d finish_reason=%s truncated=%s usage=%s",
            len(text), reason_chars, finish_reason or "-", truncated, usage,
        )
        return text, truncated

    if best_fallback is not None:
        return best_fallback
    raise RuntimeError("AI 返回内容为空，请重试")


def _dialogue_warnings(warnings):
    return [w for w in (warnings or []) if DIALOGUE_WARN_RE.search(w)]


def _dialogue_stats(text, segs, target):
    """统计目标提示词中的台词句数（去重）与总字数（中文按字、英文按词*2）。"""
    chunks = []
    if target == "all" and len(segs) > 1:
        marks = list(re.finditer(r"(?m)^[ \t]*(?:-{3,}|={3,})[ \t]*第[ \t]*(\d+)[ \t]*段[ \t]*(?:-{3,}|={3,})[ \t]*$", text or ""))
        if marks:
            for i, m in enumerate(marks):
                end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
                chunks.append(text[m.end():end])
        else:
            chunks = [text or ""]
    else:
        chunks = [text or ""]
    total_lines = 0
    total_units = 0
    per = []
    for body in chunks:
        raw_lines = [m.group(1).strip() for m in re.finditer(r"<d>(.*?)</d>", body, re.S | re.I)]
        keys = []
        units = 0
        for raw in raw_lines:
            s = re.sub(r"\[[^\]]*\]", "", raw)
            key = re.sub(r"[\s…\.。,，!！?？~～\-—、；;：:'\"“”‘’（）()\[\]【】]+", "", s).lower()
            if key and key not in keys:
                keys.append(key)
            units += len(re.findall(r"[\u4e00-\u9fff]", s)) + len(re.findall(r"[A-Za-z][A-Za-z'\-]*", s)) * 2
        total_lines += len(keys)
        total_units += units
        per.append((len(keys), units, len(raw_lines)))
    return {"lines": total_lines, "units": total_units, "raw_lines": sum(x[2] for x in per), "per": per}


def _build_dialogue_repair_message(original_user, draft_text, mode, frames, segs, target, stats=None, dialogue_scripts=None, seamless_merge=False):
    eff_sec = effective_seconds(frames)
    budget = dialogue_budget_rule(eff_sec)
    min_lines, max_lines, min_chars, max_chars, _tail = dialogue_targets(eff_sec)
    multi = target == "all" and len(segs) > 1
    scope = "各段" if multi else "本段"
    voice_notes = []
    script_notes = []
    anatomy_notes = []
    seamless_notes = []
    if seamless_merge and len(segs) > 1:
        seamless_notes.append(
            "分段视频合并已开启：全部段落必须像一条连续长镜头拆分，跨段禁止重复或近似重复台词/动作；"
            "第 2 段起开头必须承接上一段最后一帧的姿势、位置、机位、光线、环境声与动作阶段，"
            "每段结尾停在动作进行中交棒下一段，不得出现 fade out / the end / final shot 等收尾。"
        )
    for s in segs:
        if target not in ("all", s["index"]):
            continue
        char_cnt = len([p for p in (s.get("photos") or []) if isinstance(p, dict) and not p.get("pose")])
        if char_cnt >= 2:
            anatomy_notes.append(
                f"第 {s['index']} 段为双人场景：必须为每个 <Subject N> 写清面向/背对镜头的方向、脸部朝向、胸部/臀部相对镜头与对方的位置及遮挡关系；"
                "两具身体是独立个体，仅在明确指定的接触点接触，轮廓边界清晰；删除 bodies connected/merged/fused、connection unbroken、overlapping bodies 等易融合表述；"
                "只有脸/胸真正朝向镜头才写 faces the camera；侧面写 left/right profile faces the camera；背面写 back/buttocks face the camera 且 chest faces away from the camera，禁止同一人同时写 faces the camera 与 back/buttocks face the camera；"
                "若某人背对镜头/背对对方，镜头看到其后背/臀部，胸部位于身体另一侧、不直接暴露给镜头（可由后方伸来的手抚摸/覆盖但被身体遮挡）；从背后环抱时是后面的人伸手到前面人的腰/髋/肋骨/胸前且被身体遮挡，前面的人手放在自己腿/床面或对方腿上；"
                "背向坐位/坐在怀里时必须写明：两人朝同一方向背对镜头，女性坐在男性正前方、后背贴男性胸口，男性胸口朝向女性后背，镜头从后方拍两人，两人都不转向镜头；"
                "姿势参考的背面/侧面视角不得翻转成正面；膝盖抵肩、躯干平行地面等极端折叠姿势改为稳定自然的近似（膝盖自然弯曲、躯干适度前倾）；"
                "优先侧面或后斜侧中景机位，确保两人的头、肩、手、髋和腿都能分辨清楚。"
            )
        script = (dialogue_scripts or {}).get(s["index"])
        if script:
            script_notes.append(
                f"第 {s['index']} 段必须逐字使用以下指定台词（按顺序全部使用，每句只说一次，不得改字、增删或重复）："
                + " / ".join(script)
            )
        for p in s.get("photos") or []:
            if isinstance(p, dict) and p.get("voice") and not p.get("pose") and p.get("subject"):
                voice_notes.append(
                    f"第 {s['index']} 段：<Subject {p['subject']}> (S{p['subject']}) 绑定音色「{p['voice']}」，"
                    f"说话人必须是 <Subject {p['subject']}> (S{p['subject']})，请把该 Subject 写成与音色相符的人物（女声写女性/男声写男性），"
                    f"台词只能由 <Subject {p['subject']}> 说出并引用 <Audio K>，其他 Subject 不得引用该 <Audio K>；"
                    "所有 Subject 编号必须与参考图顺序一致（第 N 张人物图 = <Picture N> = <Subject N>），不得按性别习惯重排编号。"
                )
    stats_line = ""
    if stats and not multi:
        stats_line = (
            f"上一版实际只有 {stats['lines']} 句不同台词（共 {stats['units']} 个汉字/词单位），"
            f"未达到本段要求：{min_lines}-{max_lines} 句不同台词、总计 {min_chars}-{max_chars} 个汉字。"
        )
    lines = [
        f"上一版提示词草稿没有满足{scope}的台词、表演或双人解剖/朝向要求。请直接输出修正后的完整提示词："
        "保持原有分段标记、字段结构、画面/人物/姿势/参考图说明、<Picture N>/<Subject N>/<Audio N> 引用不变，只修正台词、表演与解剖/朝向描述。",
        f"时长与预算：{duration_text(frames)}；{budget}",
        stats_line,
        f"必须做到：{scope}严格写 {min_lines}-{max_lines} 句不同台词，每句 6-9 个汉字，总字数必须达到 {min_chars}-{max_chars} 个汉字；"
        "每句用词不同、只出现一次，禁止重复或循环同一句；不要只写很短（3-5 字）的句子，必须扩写为 6-9 字的完整口语句子，并按预算补足句数；"
        "每句放在明确时间点（At/around 00:xx.x），句间留短停顿，最后一句结束时间至少早于片段结束 2 秒；"
        "每条台词必须严格写成 <Subject N> (SN) says, ... <d>[语言] 台词</d>（says 紧跟说话人编号，不要用 She says / saying / continues 等变体）；"
        "明确写出贴合场景的语气/情绪/音量/语速（安静私密场景用 soft/quiet/hushed、slow/unhurried、tender、low indoor volume，"
        "不要堆叠 whisper/breathy/trembling 等改变发声质量的词，不要高音量或急促）。",
    ]
    lines += anatomy_notes
    lines += script_notes
    lines += voice_notes
    lines += seamless_notes
    lines += [
        "不要输出解释或 markdown 代码块。",
        "",
        "上一版草稿：",
        draft_text,
    ]
    return "\n".join(lines)


STRICT_SPEAKER_SAYS_RE = re.compile(r"<Subject\s+(\d+)>\s*\(S\d+\)\s+says\b[^\n]{0,320}<d>", re.I)


def _normalize_dialogue_speaker_tags(text, segs, target):
    """确保每条 <d> 前都有严格的 `<Subject N> (SN) says,` 格式；缺失时按绑定音色人物自动补全。"""
    if not text:
        return text
    seg_map = {s["index"]: s for s in segs}

    def voice_subject(seg):
        if seg:
            for p in seg.get("photos") or []:
                if isinstance(p, dict) and p.get("voice") and not p.get("pose") and p.get("subject"):
                    return int(p["subject"])
        return None

    def fix_body(body, seg):
        if "<d>" not in body.lower():
            return body
        v_subj = voice_subject(seg)
        out = []
        pos = 0
        for m in re.finditer(r"<d>", body, re.I):
            if m.start() < pos:
                continue
            look = body[max(0, m.start() - 320):m.start() + 3]
            if STRICT_SPEAKER_SAYS_RE.search(look):
                continue
            if v_subj is not None:
                subj = v_subj
            else:
                near = re.findall(r"<Subject\s+(\d+)>", body[max(0, m.start() - 240):m.start()], re.I)
                subj = int(near[-1]) if near else 1
            out.append(body[pos:m.start()])
            out.append(f"<Subject {subj}> (S{subj}) says, ")
            pos = m.start()
        out.append(body[pos:])
        return "".join(out)

    if target != "all" or len(segs) <= 1:
        seg = seg_map.get(target if isinstance(target, int) else segs[0]["index"], segs[0])
        return fix_body(text, seg)
    marks = list(SEG_MARKER_RE.finditer(text))
    if not marks:
        return fix_body(text, segs[0])
    out = [text[:marks[0].start()]]
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        idx = int(m.group(1))
        out.append(text[m.start():m.end()])
        out.append(fix_body(text[m.end():end], seg_map.get(idx)))
    return "".join(out)


FUSION_REPLACEMENTS = [
    (r"\b(?:their\s+)?bodies?\s+(?:remaining\s+|remain\s+|are\s+|stay\s+)?connected\b", "their bodies remaining clearly separated"),
    (r"\bconnection\s+(?:remains?|stays?)\s+unbroken\b", "contact limited to the named contact points"),
    (r"\b(?:their\s+)?bodies?\s+(?:joined|merged|fused|blended)\s+(?:together|as\s+one|into\s+one)\b", "their bodies remaining clearly separated"),
    (r"\bmerged\s+bodies?\b", "clearly separated bodies"),
    (r"\bfused\s+bodies?\b", "clearly separated bodies"),
    (r"\boverlapping\s+bodies\b", "two clearly separated bodies with the nearer body cleanly occluding the farther one"),
    (r"\bbodies\s+overlapping\b", "two clearly separated bodies with the nearer body cleanly occluding the farther one"),
    (r"\b(?:pressed|pressing)\s+(?:tightly|flush|closely)\s+(?:together|against\s+each\s+other)\b", "touching only at the named contact points with a clear contour between them"),
    (r"\bbodies?\s+(?:pressed|pressing)\s+(?:tightly|flush|closely)\b", "bodies touching only at the named contact points with a clear contour"),
    (r"\b(?:their\s+)?bodies?\s+(?:intertwined|entwined|tangled|locked\s+together|molded\s+together|melted\s+together)\b", "their bodies remaining clearly separated"),
    (r"\blimbs?\s+(?:intertwined|entwined|tangled)\b", "limbs clearly separated"),
    (r"\b(?:joined|connected|fused)\s+at\s+the\s+(?:hips?|pelvis|waist|groin)\b", "in close contact at the named contact point with a clear contour"),
    (r"\bmelt(?:ing|ed)?\s+into\s+(?:each\s+other|one)\b", "remaining clearly separated"),
    (r"\bbodies?\s+(?:sliding|merging|melting)\s+into\s+(?:each\s+other|one)\b", "bodies remaining clearly separated"),
]


def _replace_fusion_phrases(text):
    out = text or ""
    for pat, repl in FUSION_REPLACEMENTS:
        def _sub(m, _repl=repl):
            s = _repl
            if m.group(0)[:1].isupper():
                s = s[:1].upper() + s[1:]
            return s
        out = re.sub(pat, _sub, out, flags=re.I)
    return out


def _pose_orientation_category(seg):
    for p in seg.get("photos") or []:
        if not isinstance(p, dict) or not p.get("pose"):
            continue
        pose = p["pose"]
        blob = " ".join(as_text(pose.get(k) or "") for k in ("category", "name"))
        angle = as_text(pose.get("angle") or "").strip().lower()
        if re.search(r"后入|背向|背后|背对|俯卧|趴|prone", blob, re.I):
            return "rear"
        if re.search(r"侧卧|侧位|侧向|立位贴身|骑乘", blob) or angle in ("side", "侧面"):
            return "side"
        if re.search(r"传教士|仰卧|面对面", blob) or angle in ("front", "正面"):
            return "front"
        if angle in ("diag", "斜侧"):
            return "side"
    return "unknown"


def _detect_subject_roles(chunk):
    roles = {}
    subjects = sorted({int(x) for x in re.findall(r"<Subject\s+(\d+)>", chunk or "", re.I)})
    if len(subjects) < 2:
        return roles
    defs = {}
    for m in re.finditer(r"(?m)^[ \t]*<Subject\s+(\d+)>[ \t]*:[ \t]*(.*)$", chunk or "", re.I):
        n = int(m.group(1))
        if n not in defs:
            defs[n] = m.group(2) or ""
    female_re = re.compile(r"^\s*(?:an?\s+)?(?:adult\s+|young\s+|middle[- ]aged\s+|petite\s+|slender\s+|tall\s+|muscular\s+|lean\s+|beautiful\s+|pretty\s+|handsome\s+)*(?:woman|female|girl|lady|wife|girlfriend)\b", re.I)
    male_re = re.compile(r"^\s*(?:an?\s+)?(?:adult\s+|young\s+|middle[- ]aged\s+|petite\s+|slender\s+|tall\s+|muscular\s+|lean\s+|beautiful\s+|pretty\s+|handsome\s+)*(?:man|male|boy|guy|husband|boyfriend)\b", re.I)
    for n, desc in defs.items():
        head = desc[:160]
        if "female" not in roles and (female_re.search(head) or re.match(r"^\s*(?:she|her)\b", head, re.I)):
            roles["female"] = n
        if "male" not in roles and (male_re.search(head) or re.match(r"^\s*(?:he|his)\b", head, re.I)):
            roles["male"] = n
    if "female" not in roles or "male" not in roles:
        for n, desc in defs.items():
            head = desc[:220]
            if "female" not in roles and re.search(r"\b(?:woman|female|girl|she|her)\b", head, re.I) and n != roles.get("male"):
                roles["female"] = n
            if "male" not in roles and re.search(r"\b(?:man|male|boy|he|his)\b", head, re.I) and n != roles.get("female"):
                roles["male"] = n
    rest = [n for n in subjects if n not in (roles.get("female"), roles.get("male"))]
    if "female" not in roles and rest:
        roles["female"] = rest.pop(0)
    if "male" not in roles and rest:
        roles["male"] = rest.pop(0)
    return roles


def _replace_prompt_section(text, headings, new_content_fn):
    pat = re.compile(r"(?m)^[ \t]*(" + "|".join(re.escape(h) for h in headings) + r")[ \t]*(.*)$", re.I)
    m = pat.search(text or "")
    if not m:
        return text
    heading = m.group(1)
    inline = (m.group(2) or "").strip()
    content_start = m.start(2) if inline else m.end()
    all_heads = (
        "subject_definitions:", "summary:", "retention_analysis:", "detailed_description:",
        "integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:",
    )
    next_pat = re.compile(r"(?m)^[ \t]*(?:" + "|".join(re.escape(h) for h in all_heads) + r")[ \t]*", re.I)
    nxt = next_pat.search(text, content_start)
    end = nxt.start() if nxt else len(text)
    body = ((inline + "\n") if inline else "") + text[content_start:end]
    new_body = new_content_fn(body.strip())
    prefix = text[:m.start()]
    sep = "" if not prefix or prefix.endswith("\n\n") else ("\n" if prefix.endswith("\n") else "\n\n")
    rest = text[end:]
    return prefix + sep + heading + "\n" + new_body + ("\n\n" + rest.lstrip("\n") if rest.strip() else "\n")


SHOT1_ANY_RE = re.compile(r"\[Shot\s+1\]", re.I)


def _ensure_shot1_marker(text, segs, target):
    """确保每段正文包含 [Shot 1] 起始镜头标记（缺失时自动补在描述字段开头）。"""
    if not text:
        return text

    def fix_chunk(chunk):
        if not chunk or SHOT1_ANY_RE.search(chunk):
            return chunk
        return _replace_prompt_section(
            chunk,
            ("detailed_description:", "integrated_multimodal_description:"),
            lambda body: ("[Shot 1] " + body).strip() if body else "[Shot 1]",
        )

    if target != "all" or len(segs) <= 1:
        return fix_chunk(text)
    marks = list(SEG_MARKER_RE.finditer(text))
    if not marks:
        return fix_chunk(text)
    parts = [text[:marks[0].start()]]
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        parts.append(text[m.start():m.end()])
        parts.append(fix_chunk(text[m.end():end]))
    return "".join(parts)


def _postprocess_two_person_prompt(text, segs, target):
    """对双人提示词做确定性后处理：替换易融合表述，并在 detailed_description 末尾补充朝向/分离锚点。"""
    if not text:
        return text
    seg_map = {s["index"]: s for s in segs}

    def process_chunk(chunk, seg):
        if not seg:
            return chunk
        char_cnt = len([p for p in (seg.get("photos") or []) if isinstance(p, dict) and not p.get("pose")])
        if char_cnt < 2:
            return chunk
        out = _replace_fusion_phrases(chunk)
        roles = _detect_subject_roles(out)
        f_subj = roles.get("female")
        m_subj = roles.get("male")
        if not f_subj or not m_subj:
            return out
        orient = _pose_orientation_category(seg)
        if orient == "rear":
            anchor = (
                f"Camera & anatomy anchor: the camera views <Subject {f_subj}> from behind/rear three-quarter; "
                f"her back and buttocks face the camera, her chest faces away from the camera and is hidden on the far side of her torso; "
                f"<Subject {m_subj}> is positioned behind her; both bodies remain clearly separated with distinct contours and only the named contact points touch; "
                "the character reference photos are for identity only and do not change this viewing angle."
            )
        elif orient == "side":
            anchor = (
                f"Camera & anatomy anchor: the camera views both subjects in side profile; "
                f"<Subject {f_subj}>'s back and buttocks are on the side away from <Subject {m_subj}>, her chest faces away/downward and is not directly exposed to the camera; "
                f"<Subject {m_subj}> is positioned behind/beside her; both bodies remain clearly separated with distinct contours and only the named contact points touch; "
                "the character reference photos are for identity only and do not change this viewing angle."
            )
        elif orient == "front":
            anchor = (
                f"Camera & anatomy anchor: the camera views <Subject {f_subj}> from the front/front three-quarter; "
                f"her face and chest face the camera, her back is hidden; <Subject {m_subj}> is positioned above/in front of her; "
                "both bodies remain clearly separated with distinct contours and only the named contact points touch; "
                "the character reference photos are for identity only and do not change this viewing angle."
            )
        else:
            return out

        def add_anchor(dd):
            dd = re.sub(r"\s*Camera\s*&\s*anatomy\s+anchor:.*$", "", dd, flags=re.I | re.S).strip()
            return (dd + "\n" + anchor).strip() if dd else anchor

        return _replace_prompt_section(out, ("detailed_description:", "integrated_multimodal_description:"), add_anchor)

    if target != "all" or len(segs) <= 1:
        idx = target if isinstance(target, int) else segs[0]["index"]
        return process_chunk(text, seg_map.get(idx))
    marks = list(SEG_MARKER_RE.finditer(text))
    if not marks:
        return process_chunk(text, segs[0])
    parts = [text[:marks[0].start()]]
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        idx = int(m.group(1))
        parts.append(text[m.start():m.end()])
        parts.append(process_chunk(text[m.end():end], seg_map.get(idx)))
    return "".join(parts)


def postprocess_render_prompt(prompt_text, photos):
    """渲染前对双人提示词做确定性后处理（替换易融合表述、补朝向锚点），兼容手动/旧提示词。"""
    try:
        from pathlib import Path
        from .ai_poselib import lookup_pose_by_filename
        items = []
        for idx, p in enumerate(photos or [], 1):
            name = Path(str(p)).name
            pose = lookup_pose_by_filename(name)
            items.append({"subject": idx, "pose": pose})
        if not items:
            return prompt_text
        seg = {"index": 1, "photos": items}
        return _postprocess_two_person_prompt(prompt_text, [seg], 1)
    except Exception:
        return prompt_text


def _maybe_repair_dialogue(cfg, system, user, text, truncated, mode, frames, segs, target, optimize=False, dialogue_scripts=None, seamless_merge=False):
    """若台词数量/重复/长度或语气描述不符合时长预算，自动追加最多两次针对性修复请求。"""
    text = _ensure_shot1_marker(text, segs, target)
    text = _normalize_dialogue_speaker_tags(text, segs, target)
    text = _postprocess_two_person_prompt(text, segs, target)
    warnings = validate_h3_output(text, mode, frames, segs, target, truncated=truncated, seamless_merge=seamless_merge)
    bad = _dialogue_warnings(warnings)
    if not bad:
        return text, truncated, warnings
    best_text, best_truncated, best_warnings, best_bad = text, truncated, warnings, bad
    for attempt in range(2):
        log.info(
            "AI 提示词台词/节奏校验未通过（%d 项），自动发起第 %d 次针对性修复: target=%s stats=%s",
            len(best_bad), attempt + 1, target, _dialogue_stats(best_text, segs, target),
        )
        repair_user = _build_dialogue_repair_message(
            user, best_text, mode, frames, segs, target,
            stats=_dialogue_stats(best_text, segs, target), dialogue_scripts=dialogue_scripts,
            seamless_merge=seamless_merge,
        )
        try:
            rtext, rtrunc = _chat_completion(cfg, system, repair_user, AI_SINGLE_MAX_TOKENS)
        except Exception as e:
            log.warning("AI 台词修复请求失败，保留已有结果: %s", e)
            break
        rtext = strip_voice_prompt(rtext)
        if target != "all":
            rtext = _strip_leading_segment_marker(rtext)
        else:
            rtext = normalize_ai_output(rtext, len(segs))
        if not rtext.strip():
            continue
        rwarnings = validate_h3_output(rtext, mode, frames, segs, target, truncated=rtrunc or best_truncated, seamless_merge=seamless_merge)
        rbad = _dialogue_warnings(rwarnings)
        if len(rbad) <= len(best_bad):
            best_text, best_truncated, best_warnings, best_bad = rtext, (rtrunc or best_truncated), rwarnings, rbad
        if not best_bad:
            log.info("AI 台词修复完成: 台词/节奏提醒已清零（第 %d 次修复）", attempt + 1)
            break
        log.info("AI 台词修复后仍有 %d 项台词提醒: %s", len(best_bad), best_bad[:2])
    return best_text, best_truncated, best_warnings


def _generate_prompt_for_segment(cfg, mode, frames, segs, global_instruction, chain_continue,
                                 style_preset, ref_text, target, optimize=False, dialogue_scripts=None, seamless_merge=False, prev_generated=""):
    """逐段生成：只请求目标分段的完整提示词，避免大批量单次输出过长触发网关超时。"""
    t0 = time.time()
    system = build_system_prompt(
        mode, frames, len(segs), target, chain_continue,
        style_preset=style_preset, optimize=optimize, seamless_merge=seamless_merge,
    )
    user = build_user_message(
        global_instruction, mode, frames, segs, target, chain_continue,
        ref_context=ref_text, focus_target=target, optimize=optimize, dialogue_scripts=dialogue_scripts,
        seamless_merge=seamless_merge, prev_generated=prev_generated,
    )
    log.info("AI 逐段%s开始: 第 %d/%d 段 system_chars=%d user_chars=%d",
             "优化" if optimize else "生成", target, len(segs), len(system), len(user))
    text, truncated = _chat_completion(cfg, system, user, AI_SINGLE_MAX_TOKENS)
    text = strip_voice_prompt(text)
    text = _strip_leading_segment_marker(text)
    text, truncated, _w = _maybe_repair_dialogue(
        cfg, system, user, text, truncated, mode, frames, segs, target, optimize=optimize,
        dialogue_scripts=dialogue_scripts, seamless_merge=seamless_merge,
    )
    log.info("AI 逐段%s完成: 第 %d/%d 段 耗时=%.2fs chars=%d truncated=%s",
             "优化" if optimize else "生成", target, len(segs), time.time() - t0, len(text), truncated)
    return target, text, truncated


def generate_ai_prompt(data):
    t0 = time.time()
    optimize = bool(data.get("optimize"))
    try:
        cfg, mode, frames, segs, global_instruction, chain_continue, target, seamless_merge = _resolve_request_context(data)
        if target == "global":
            raise ValueError("目标分段不正确")
        if optimize:
            if target == "all":
                missing = [s["index"] for s in segs if not s["existing"].strip()]
                if missing:
                    raise ValueError("第 " + "、".join(str(i) for i in missing) + " 段暂无现有提示词，无法优化全部；请先补全或仅优化有提示词的分段")
            else:
                ts = next((s for s in segs if s["index"] == target), None)
                if not ts or not ts["existing"].strip():
                    raise ValueError(f"第 {target} 段暂无现有提示词，无法优化")
        if not global_instruction and not any(s["instruction"] or s["existing"] for s in segs):
            raise ValueError("请填写整体描述，或至少配置一个分段的描述/现有提示词")
    except Exception as e:
        log.warning("AI 生成提示词请求被拒绝（参数/配置）: %s", e)
        raise
    style_preset = normalize_style_preset(data.get("style_preset"))
    use_ref_lib = bool(data.get("use_ref_lib", True))
    log.info(
        "AI %s提示词开始: model=%s mode=%s frames=%d segs=%d target=%s chain_continue=%s seamless_merge=%s style=%s ref_lib=%s global_chars=%d seg_instr_chars=%s",
        "优化" if optimize else "生成", cfg["model"], mode, frames, len(segs), target, chain_continue, seamless_merge, style_preset, use_ref_lib,
        len(global_instruction), [len(s["instruction"]) for s in segs],
    )
    try:
        ref_info = {"text": "", "sources": [], "chars": 0}
        if use_ref_lib and cfg.get("ref_dirs"):
            query_parts = [global_instruction] + [s["instruction"] or (s["existing"][:500] if optimize else "") for s in segs if s["instruction"] or (optimize and s["existing"])]
            ref_info = retrieve_reference_context(
                cfg["ref_dirs"],
                mode,
                "\n".join(query_parts),
                use_docs=True,
                use_few_shot=True,
            )
        warnings = None
        dialogue_scripts = _prepare_dialogue_scripts(cfg, frames, segs, global_instruction, target, seamless_merge=seamless_merge)
        if target == "all" and len(segs) > AI_PARALLEL_THRESHOLD:
            results = {}
            errors = []
            truncated = False
            if seamless_merge:
                log.info("分段视频合并开启：%d 段按顺序逐段%s并传递上一段结尾状态，保证段间无缝衔接",
                         len(segs), "优化" if optimize else "生成")
                prev_generated = ""
                for s in segs:
                    try:
                        k, body, seg_trunc = _generate_prompt_for_segment(
                            cfg, mode, frames, segs, global_instruction, chain_continue,
                            style_preset, ref_info["text"], s["index"], optimize, dialogue_scripts, True, prev_generated,
                        )
                        results[k] = body
                        prev_generated = body
                        if seg_trunc:
                            truncated = True
                            log.warning("AI 第 %d 段输出达到长度上限，可能已被截断", k)
                    except Exception as e:
                        errors.append((s["index"], e))
                        log.error("AI 第 %d 段生成失败: %s", s["index"], e, exc_info=True)
            else:
                log.info("AI 段数较多（%d 段 > %d），改为逐段并发%s（并发 %d），避免单次长响应被上游断开",
                         len(segs), AI_PARALLEL_THRESHOLD, "优化" if optimize else "生成", AI_PARALLEL_WORKERS)
                with ThreadPoolExecutor(max_workers=AI_PARALLEL_WORKERS, thread_name_prefix="ai-seg") as pool:
                    future_map = {
                        pool.submit(
                            _generate_prompt_for_segment,
                            cfg, mode, frames, segs, global_instruction, chain_continue,
                            style_preset, ref_info["text"], s["index"], optimize, dialogue_scripts, seamless_merge,
                        ): s["index"]
                        for s in segs
                    }
                    for fut in as_completed(future_map):
                        idx = future_map[fut]
                        try:
                            k, body, seg_trunc = fut.result()
                            results[k] = body
                            if seg_trunc:
                                truncated = True
                                log.warning("AI 第 %d 段输出达到长度上限，可能已被截断", k)
                        except Exception as e:
                            errors.append((idx, e))
                            log.error("AI 第 %d 段生成失败: %s", idx, e, exc_info=True)
            if errors:
                detail = "；".join(f"第 {i} 段（{e}）" for i, e in sorted(errors, key=lambda x: x[0]))
                raise RuntimeError(f"AI 逐段生成部分失败：{detail}")
            parts = []
            for s in segs:
                k = s["index"]
                if k not in results:
                    raise RuntimeError(f"AI 第 {k} 段未返回结果")
                parts.append(f"--- 第{k}段 ---\n{results[k]}")
            text = "\n\n".join(parts)
        else:
            system = build_system_prompt(
                mode, frames, len(segs), target, chain_continue,
                style_preset=style_preset, optimize=optimize, seamless_merge=seamless_merge,
            )
            focus = target if target != "all" else None
            user = build_user_message(
                global_instruction, mode, frames, segs, target, chain_continue,
                ref_context=ref_info["text"], focus_target=focus, optimize=optimize,
                dialogue_scripts=dialogue_scripts, seamless_merge=seamless_merge,
            )
            max_toks = (
                min(AI_MAX_TOKENS_CAP, max(AI_SINGLE_MAX_TOKENS, len(segs) * 3200))
                if (target == "all" and len(segs) > 1)
                else AI_SINGLE_MAX_TOKENS
            )
            log.info("AI 提示词上下文就绪: system_chars=%d user_chars=%d max_tokens=%d ref_sources=%d ref_chars=%d",
                     len(system), len(user), max_toks, len(ref_info["sources"]), ref_info["chars"])
            text, truncated = _chat_completion(cfg, system, user, max_toks)
            text = strip_voice_prompt(text)
            if target == "all":
                text = normalize_ai_output(text, len(segs))
            else:
                text = _strip_leading_segment_marker(text)
            text, truncated, warnings = _maybe_repair_dialogue(
                cfg, system, user, text, truncated, mode, frames, segs, target, optimize=optimize,
                dialogue_scripts=dialogue_scripts, seamless_merge=seamless_merge,
            )
        text = _postprocess_two_person_prompt(text, segs, target)
        warnings = validate_h3_output(text, mode, frames, segs, target, truncated=truncated, seamless_merge=seamless_merge)
    except Exception as e:
        log.error("AI 生成提示词失败: 耗时=%.2fs model=%s mode=%s segs=%d target=%s error=%s",
                  time.time() - t0, cfg["model"], mode, len(segs), target, e, exc_info=True)
        raise
    for w in warnings:
        log.warning("H3 规范校验提醒: %s", w)
    log.info("AI %s提示词完成: 耗时=%.2fs chars=%d warnings=%d truncated=%s ref_sources=%s",
             "优化" if optimize else "生成", time.time() - t0, len(text), len(warnings), truncated, ref_info["sources"])
    return {
        "prompt": text,
        "model": cfg["model"],
        "segments": len(segs),
        "target": target,
        "frames": frames,
        "effective_seconds": effective_seconds(frames),
        "style_preset": style_preset,
        "truncated": truncated,
        "warnings": warnings,
        "optimize": optimize,
        "seamless_merge": seamless_merge,
        "ref_used": {"sources": ref_info["sources"], "chars": ref_info["chars"]},
        "voice_refs": _collect_voice_refs(mode, segs, target),
    }


def build_describe_system_prompt(mode, frames, seg_count, target, chain_continue, seamless_merge=False):
    if target == "global":
        return f"""你是短视频分镜策划与 AI 视频提示词策划助手。请根据用户的分段配置、各段描述或现有提示词，概括生成一段「整体描述 / 全局要求」，供用户确认后再用于生成完整视频提示词。

要求：
1. 使用与用户内容相同的语言（默认中文）。
2. 输出 2–4 句话的整体描述：概括全片主题与剧情走向、人物关系、主要场景、整体风格（写实/电影感等）、光线色调、镜头节奏、声音/音乐氛围；不要逐段罗列，不要写具体台词。
3. 符合生成模式（{MODE_NAMES.get(mode, mode)}）与总时长（{seg_count} 段 × {frames} 帧 ≈ {frames / 24.0:.1f} 秒/段）。
4. 如果已有整体描述，请在其基础上优化或补全，保留用户明确要求的风格与情节，不要无故改写；如果各段已有描述或现有提示词，请从中提炼共性，确保整体描述与它们一致。
5. 尊重参考图与音色设定（只体现人物关系与声音氛围，不要写 <Audio> 或技术标签）。
6. 只输出整体描述正文，不要写“整体描述：”等前缀，不要写 subject_definitions 等 H3 字段，不要解释，不要 markdown 代码块。"""
    single = target != "all"
    if seamless_merge and seg_count > 1:
        cont_note = (
            "分段视频合并已开启：全片必须按一条连续长镜头拆分，第 2 段起精确承接上一段最后一帧的姿态、位置、机位、光线、环境声与动作阶段，"
            "段间零重叠、零重复，每段结尾停在动作进行中交棒下一段，不得重新开场或重复动作/台词，合并后须像一次连续生成"
        )
    elif chain_continue:
        cont_note = "第 2 段起需自然承接上一段末尾的画面、动作与情绪"
    else:
        cont_note = "各段独立成片，但人物、服装、场景风格与氛围保持一致"
    if single:
        out_rule = f"只输出【第 {target} 段】的分段描述正文，不要写段标记，不要输出其他段。"
    elif seg_count > 1:
        out_rule = f"按 --- 第1段 ---、--- 第2段 --- … --- 第{seg_count}段 --- 的标记分别输出每一段的描述，每段一段话，不要遗漏。"
    else:
        out_rule = "只输出该段的描述正文，不要写段标记。"
    return f"""你是短视频分镜策划与 AI 视频提示词策划助手。请根据用户给出的最终分段配置，为每个分段写出简洁、具体的中文分段描述，供用户确认后再生成完整视频提示词。

要求：
1. 使用与用户整体描述相同的语言（默认中文）。
2. 每段描述 1–3 句话，具体写出：画面主体与动作、关键台词（写明是谁说的）、镜头运动/景别、光线与氛围；不要空泛。
3. 生成模式：{MODE_NAMES.get(mode, mode)}；每段时长约 {frames} 帧（{frames / 24.0:.1f} 秒），台词长度必须匹配时长：台词短而自然、语速慢、句间留停顿；长片段（≥8 秒）安排 2-4 句不同台词，禁止重复同一句；安静私密场景用轻柔小声、贴合场景的语气，避免喊叫、语速过快或高音量。
4. 防变形与肢体稳定要求：每段只安排 1–2 个清晰连贯、节奏平稳的自然动作，明确写出人物手脚姿态或道具握持方式（如双手自然垂落、稳稳踩在地面、单手轻握麦克风），避免快速 360° 转身、剧烈肢体交缠、复杂快速手部动作或高频切镜，以免视频生成出现变形或手脚不全。
5. 第 1 段负责建立场景与人物；后续分段：{cont_note}。
6. 尊重每段配置的参考图与音色：有人物参考图时用人物称呼（如“女生/男生/人物 A”）；有音色绑定时只把它当作该人物声音特点的参考，不要写 <Audio> 或技术标签；不要编造不存在的参考图。
7. 如果某段已填写描述或提供了现有提示词，请在其基础上补全或调整，不要无故偏离；如果某段描述为空，请根据整体要求与前后段自然补全。
8. 只输出分段描述正文，不要写 subject_definitions / detailed_description 等 H3 字段，不要解释，不要 markdown 代码块。
9. {out_rule}"""


def build_describe_user_message(global_instruction, mode, frames, segs, target, chain_continue, seamless_merge=False):
    lines = []
    if target == "global":
        if global_instruction:
            lines += ["用户已有整体描述（请在基础上优化/补全，保留明确要求）：", global_instruction, ""]
        else:
            lines += ["用户已有整体描述：未填写（请根据分段配置与各段描述概括）", ""]
    elif global_instruction:
        lines += ["用户整体描述 / 全局要求：", global_instruction, ""]
    else:
        lines += ["用户整体描述：未填写（请根据各分段配置与现有提示词补全）", ""]
    if seamless_merge and len(segs) > 1:
        cont_line = (
            f"续写方式：分段视频合并（无缝衔接）—— 全片按一条连续长镜头拆分为 {len(segs)} 段，"
            "段间零重叠、零重复、无跳变；第 2 段起必须精确承接上一段最后一帧的状态，合并后须像一次连续生成"
        )
    else:
        cont_line = "续写方式：" + ("段间续写（第 2 段起接续上一段末尾画面）" if chain_continue and len(segs) > 1 else "每段独立生成")
    lines += [
        f"生成模式：{MODE_NAMES.get(mode, mode)}",
        f"总段数：{len(segs)}",
        f"每段时长：{frames} 帧（约 {frames / 24.0:.1f} 秒）",
        cont_line,
        "",
        "分段配置：",
    ]
    from .ai_poselib import format_pose_label
    for s in segs:
        i = s["index"]
        lines.append(f"【第 {i} 段】")
        if mode == "ref":
            if s["photos"]:
                parts = []
                for p in s["photos"]:
                    if p.get("pose"):
                        parts.append(f"姿势参考图（{format_pose_label(p['pose']) or '姿势参考'}）")
                    elif p.get("voice"):
                        parts.append(f"人物 {p['subject']}（有音色参考：{p['voice']}）")
                    else:
                        parts.append(f"人物 {p['subject']}")
                lines.append("- 本段参考图：" + "、".join(parts))
            else:
                lines.append("- 本段参考图人物：未选择参考图")
        elif mode == "i2v":
            lines.append("- 本段首帧图：" + ("已选择" if s["photos"] else "未选择"))
        else:
            lines.append("- 参考图：文生视频无需参考图")
        if seamless_merge and len(segs) > 1:
            lines.append("- 衔接：" + ("全片第 1 段（结尾停在动作进行中，便于下一段无缝接续）" if i == 1 else "无缝接续上一段最后一帧（相同姿势/位置/机位/光线/环境声/动作阶段，禁止重新开场或重复动作/台词）"))
        else:
            lines.append("- 衔接：" + ("全片第 1 段" if i == 1 else ("接续上一段末尾画面" if s.get("continue_from_prev") else "独立片段")))
        lines.append("- 本段已有描述：" + (s["instruction"] or "未填写"))
        if s["existing"]:
            lines.append("- 本段现有提示词（可参考其内容概括/补全描述，不要照抄整段结构）：")
            lines.append(s["existing"][:1200])
        lines.append("")
    if target == "global":
        lines.append("任务：请根据以上分段配置与已有内容，生成一段整体描述 / 全局要求正文。")
    elif target == "all":
        lines.append(f"任务：请输出全部 {len(segs)} 段的分段描述。")
    else:
        lines.append(f"任务：请只输出【第 {target} 段】的分段描述。")
    return "\n".join(lines)


SEG_DESC_HEADING_RE = re.compile(r"(?m)^[ \t]*(?:#{1,6}[ \t]*|\*\*[ \t]*)?第[ \t]*(\d+)[ \t]*段[ \t]*(?:\*\*)?[ \t]*[:：]?[ \t]*")


def _parse_descriptions(text, segs, target):
    if target == "global":
        t = _strip_leading_segment_marker(text)
        t = re.sub(r"^[ \t]*(?:#{1,6}[ \t]*|\*\*[ \t]*)?整体描述(?:[ \t]*/[ \t]*全局要求)?[ \t]*(?:\*\*)?[ \t]*[:：]?[ \t]*", "", t, count=1).strip()
        if not t:
            raise RuntimeError("AI 返回内容为空，请重试")
        return [{"index": "global", "text": t}]
    if target != "all":
        t = _strip_leading_segment_marker(text)
        t = re.sub(r"^[ \t]*(?:#{1,6}[ \t]*|\*\*[ \t]*)?第[ \t]*\d+[ \t]*段[ \t]*(?:\*\*)?[ \t]*[:：]?[ \t]*", "", t, count=1).strip()
        if not t:
            raise RuntimeError("AI 返回内容为空，请重试")
        return [{"index": target, "text": t}]
    text = SEG_ALT_HEADING_RE.sub(lambda m: f"--- 第{m.group(1)}段 ---", text).strip()
    marks = list(SEG_MARKER_RE.finditer(text))
    parts = {}
    if marks:
        if marks[0].start() > 0:
            head = text[:marks[0].start()].strip()
            if head:
                parts[1] = head
        for i, m in enumerate(marks):
            idx = int(m.group(1))
            start = m.end()
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            body = text[start:end].strip()
            if body:
                parts[idx] = body
    else:
        alt = list(SEG_DESC_HEADING_RE.finditer(text))
        if len(alt) > 1:
            for i, m in enumerate(alt):
                idx = int(m.group(1))
                start = m.end()
                end = alt[i + 1].start() if i + 1 < len(alt) else len(text)
                body = text[start:end].strip()
                if body:
                    parts[idx] = body
        elif len(segs) == 1:
            parts[segs[0]["index"]] = text
        else:
            raise RuntimeError("AI 返回的分段描述格式异常，请重试")
    out = []
    for s in segs:
        body = parts.get(s["index"], "").strip()
        if body:
            out.append({"index": s["index"], "text": body})
    if not out:
        raise RuntimeError("AI 返回内容为空，请重试")
    return out


def generate_ai_descriptions(data):
    t0 = time.time()
    try:
        cfg, mode, frames, segs, global_instruction, chain_continue, target, seamless_merge = _resolve_request_context(data)
        if not global_instruction and not any(s["instruction"] or s["existing"] for s in segs):
            if target == "global":
                raise ValueError("请先填写任一分段描述或现有提示词，再生成整体描述")
            raise ValueError("请先填写整体描述，或至少填写某一段的描述/现有提示词")
    except Exception as e:
        log.warning("AI 生成描述请求被拒绝（参数/配置）: %s", e)
        raise
    use_ref_lib = bool(data.get("use_ref_lib", True))
    log.info("AI 生成描述开始: model=%s mode=%s frames=%d segs=%d target=%s chain_continue=%s seamless_merge=%s ref_lib=%s global_chars=%d",
             cfg["model"], mode, frames, len(segs), target, chain_continue, seamless_merge, use_ref_lib, len(global_instruction))
    try:
        ref_info = {"text": "", "sources": [], "chars": 0}
        if use_ref_lib and cfg.get("ref_dirs"):
            query_parts = [global_instruction] + [s["instruction"] for s in segs if s["instruction"]]
            ref_info = retrieve_reference_context(
                cfg["ref_dirs"],
                mode,
                "\n".join(query_parts),
                use_docs=True,
                use_few_shot=False,
            )
        system = build_describe_system_prompt(mode, frames, len(segs), target, chain_continue, seamless_merge=seamless_merge)
        user = build_describe_user_message(global_instruction, mode, frames, segs, target, chain_continue, seamless_merge=seamless_merge)
        if ref_info["text"]:
            user += "\n\n---\n" + ref_info["text"]
        desc_max_toks = AI_SINGLE_MAX_TOKENS if (target == "all" and len(segs) > 4) else AI_DESC_SINGLE_MAX_TOKENS
        log.info("AI 描述上下文就绪: system_chars=%d user_chars=%d max_tokens=%d ref_sources=%d ref_chars=%d",
                 len(system), len(user), desc_max_toks, len(ref_info["sources"]), ref_info["chars"])
        text, _truncated = _chat_completion(cfg, system, user, desc_max_toks)
        try:
            descriptions = _parse_descriptions(text, segs, target)
        except Exception:
            log.error("AI 分段描述解析失败: model=%s target=%s 返回内容前 800 字符=%s",
                      cfg["model"], target, " ".join(text[:800].split()), exc_info=True)
            raise
    except Exception as e:
        log.error("AI 生成描述失败: 耗时=%.2fs model=%s mode=%s segs=%d target=%s error=%s",
                  time.time() - t0, cfg["model"], mode, len(segs), target, e, exc_info=True)
        raise
    log.info("AI 生成描述完成: 耗时=%.2fs 段数=%d", time.time() - t0, len(descriptions))
    return {
        "descriptions": descriptions,
        "model": cfg["model"],
        "segments": len(segs),
        "target": target,
        "ref_used": {"sources": ref_info["sources"], "chars": ref_info["chars"]},
    }
