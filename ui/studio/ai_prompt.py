# -*- coding: utf-8 -*-
"""AI 生成提示词：调用 OpenAI 兼容接口，按 Tela Studio / MiniMax-H3 规范产出提示词。"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import UI_DIR
from .logging_setup import get_logger
from .utils import as_text, atomic_write_text
from .voice_refs import strip_voice_prompt
from .ai_h3_rules import (
    MODE_NAMES,
    build_h3_system_prompt,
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
AI_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_INSTRUCTION_CHARS = 4000
MAX_EXISTING_CHARS = 8000
MAX_SEGMENTS = 20
MAX_FRAMES = 651
# 段数超过该值时改为逐段并发生成：单次生成 5+ 段输出过长，容易被上游网关在约 120 秒断开连接
AI_PARALLEL_THRESHOLD = 4
AI_PARALLEL_WORKERS = 2


def load_ai_config():
    cfg = {}
    try:
        data = json.loads(AI_CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg = data
    except Exception:
        cfg = {}
    base_url = as_text(os.environ.get("TELA_AI_BASE_URL") or cfg.get("base_url") or DEFAULT_AI_BASE_URL).strip().rstrip("/")
    api_key = as_text(os.environ.get("TELA_AI_API_KEY") or cfg.get("api_key") or "").strip()
    model = as_text(os.environ.get("TELA_AI_MODEL") or cfg.get("model") or DEFAULT_AI_MODEL).strip()
    env_refs = os.environ.get("TELA_AI_REF_DIRS")
    ref_dirs = normalize_ref_dirs(env_refs if env_refs is not None else cfg.get("ref_dirs"))
    return {"base_url": base_url, "api_key": api_key, "model": model, "ref_dirs": ref_dirs}


def _mask_key(key):
    if not key:
        return ""
    if len(key) <= 10:
        return "*" * len(key)
    return key[:6] + "****" + key[-4:]


def ai_status():
    cfg = load_ai_config()
    ref_status = inspect_ref_dirs(cfg["ref_dirs"])
    return {
        "configured": bool(cfg["api_key"]),
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "api_key_hint": _mask_key(cfg["api_key"]),
        "ref_dirs": cfg["ref_dirs"],
        "ref_status": ref_status,
        "style_presets": style_presets_info(),
    }


def _load_ai_config_file():
    try:
        data = json.loads(AI_CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_ai_config(data):
    if not isinstance(data, dict):
        raise ValueError("请求格式不正确")
    with AI_CONFIG_LOCK:
        stored = _load_ai_config_file()
        base_url = as_text(data.get("base_url") if "base_url" in data else (stored.get("base_url") or DEFAULT_AI_BASE_URL)).strip().rstrip("/")
        if not base_url:
            base_url = DEFAULT_AI_BASE_URL
        if not re.match(r"^https?://", base_url, re.I):
            raise ValueError("接口地址需以 http:// 或 https:// 开头")
        model = as_text(data.get("model") if "model" in data else (stored.get("model") or DEFAULT_AI_MODEL)).strip()
        if not model:
            raise ValueError("模型名称不能为空")
        if data.get("clear_api_key"):
            api_key = ""
        else:
            api_key = as_text(data.get("api_key") or "").strip()
            if not api_key:
                api_key = as_text(stored.get("api_key") or "").strip()
        if len(base_url) > 300 or len(model) > 120 or len(api_key) > 400:
            raise ValueError("配置内容过长")
        ref_dirs = normalize_ref_dirs(data.get("ref_dirs")) if "ref_dirs" in data else normalize_ref_dirs(stored.get("ref_dirs"))
        cfg = {"base_url": base_url, "api_key": api_key, "model": model, "ref_dirs": ref_dirs}
        AI_CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(AI_CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        log.info("AI 模型配置已保存: base_url=%s model=%s api_key=%s ref_dirs=%s",
                 base_url, model, _mask_key(api_key) or "未设置", ref_dirs)
    return ai_status()


def build_system_prompt(mode, frames, seg_count, target, chain_continue, style_preset="standard"):
    return build_h3_system_prompt(mode, frames, seg_count, target, chain_continue, style_preset=style_preset)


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


def build_user_message(global_instruction, mode, frames, segs, target, chain_continue, ref_context="", focus_target=None):
    lines = []
    if global_instruction:
        lines += ["用户整体要求 / 全局描述：", global_instruction, ""]
    else:
        lines += ["用户整体要求：未填写（请根据各分段配置创作）", ""]
    lines += [
        f"生成模式：{MODE_NAMES.get(mode, mode)}",
        f"总段数：{len(segs)}",
        f"每段时长：{duration_text(frames)}",
        "续写方式：" + ("段间续写（第 2 段起接续上一段末尾画面）" if chain_continue and len(segs) > 1 else "每段独立生成"),
        "",
        "分段配置（每段的参考图与音色按该段实际生效的图片计算，请严格使用）：",
    ]
    for s in segs:
        i = s["index"]
        if focus_target is not None and i != focus_target:
            brief = " ".join((s["instruction"] or "").split())[:120]
            lines.append(f"【第 {i} 段概览】{brief or '未填写'}（仅用于把握前后衔接与风格一致，不要输出本段）")
            continue
        lines.append(f"【第 {i} 段】")
        if mode == "ref":
            if s["photos"]:
                parts = []
                for p in s["photos"]:
                    subj = p["subject"]
                    if p.get("voice"):
                        parts.append(f"<Picture {subj}> / <Subject {subj}>（已绑定音色：{p['voice']}，说话人用 (S{subj})）")
                    else:
                        parts.append(f"<Picture {subj}> / <Subject {subj}>（未绑定音色，AI 自动音色）")
                lines.append("- 本段参考图：" + "；".join(parts))
            else:
                lines.append("- 本段参考图：未选择（请用 1-2 个通用 <Subject N> / <Picture N> 编写）")
        elif mode == "i2v":
            lines.append("- 本段首帧图：" + ("已选择，对应 <Picture 1>" if s["photos"] else "未选择"))
        else:
            lines.append("- 本段参考图：文生视频无需参考图")
        if i == 1:
            lines.append("- 衔接：全片第 1 段")
        elif s.get("continue_from_prev"):
            lines.append("- 衔接：接续上一段末尾画面继续发展")
        else:
            lines.append("- 衔接：独立片段（不接续上一段画面）")
        if s["instruction"]:
            lines.append("- 本段要求：" + s["instruction"])
        else:
            lines.append("- 本段要求：未填写" + ("（第 2 段起请自然承接上一段）" if i > 1 else "（请根据整体要求创作）"))
        if s["existing"]:
            lines.append("- 现有提示词（作为修改基础：保留有效结构与细节，只改动要求调整的部分）：")
            lines.append(s["existing"])
        else:
            lines.append("- 现有提示词：无")
        lines.append("")
    if target == "all":
        if len(segs) > 1:
            lines.append(f"任务：请根据以上最终配置生成全部 {len(segs)} 段提示词，严格使用 --- 第1段 --- 至 --- 第{len(segs)}段 --- 标记，每段完整包含规定字段。")
        else:
            lines.append("任务：请根据以上最终配置生成提示词。")
    else:
        lines.append(f"任务：请只输出【第 {target} 段】的提示词，不要输出段标记，也不要输出其他段。")
        ts = next((s for s in segs if s["index"] == target), None)
        if ts and ts["existing"]:
            lines.append("该段提供了现有提示词：请在此基础上按要求修改（保留有效的字段结构、参考图/音色/台词等细节，只改动需要调整的部分；若本段要求为空，则按整体要求优化，不要无故重写）。")
        elif ts and not ts["instruction"] and not global_instruction:
            lines.append("请根据该段配置与前后段规划补全该段提示词。")
    if ref_context:
        lines += ["", "---", ref_context]
    return "\n".join(lines)


def _normalize_photos(raw):
    photos = []
    for p in (raw or [])[:8]:
        if not isinstance(p, dict):
            continue
        try:
            subj = int(p.get("subject"))
        except (TypeError, ValueError):
            continue
        if 1 <= subj <= 8:
            photos.append({"subject": subj, "voice": as_text(p.get("voice") or "").strip()[:80]})
    photos.sort(key=lambda x: x["subject"])
    return photos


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
    chain_continue = bool(data.get("chain_continue"))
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
    return cfg, mode, frames, segs, global_instruction, chain_continue, target


def _chat_completion(cfg, system, user, max_tokens=4096):
    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.7,
        "max_tokens": max_tokens,
        "stream": False,
    }
    url = cfg["base_url"] + "/chat/completions"
    body_bytes = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": "Bearer " + cfg["api_key"],
        "User-Agent": AI_USER_AGENT,
    }
    log.info("AI 接口请求: model=%s url=%s max_tokens=%d system_chars=%d user_chars=%d payload_bytes=%d",
             cfg["model"], url, max_tokens, len(system), len(user), len(body_bytes))
    raw = None
    last_err = ""
    for attempt in range(3):
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        t_attempt = time.time()
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                raw = resp.read().decode("utf-8", "replace")
                http_code = resp.status
            log.info("AI 接口响应: HTTP %s attempt=%d/%d 耗时=%.2fs 响应字符=%d",
                     http_code, attempt + 1, 3, time.time() - t_attempt, len(raw))
            break
        except urllib.error.HTTPError as e:
            elapsed = time.time() - t_attempt
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:2000]
            except Exception:
                pass
            msg = f"AI 接口返回错误（HTTP {e.code}）：{detail or e.reason}"
            retryable = e.code >= 500 or e.code == 429
            if retryable and attempt < 2:
                last_err = msg
                log.warning("AI 接口临时错误: attempt=%d/3 HTTP %s 耗时=%.2fs model=%s url=%s detail=%s；%.1fs 后重试",
                            attempt + 1, e.code, elapsed, cfg["model"], url,
                            " ".join(detail.split())[:800], 1.5 * (attempt + 1))
                time.sleep(1.5 * (attempt + 1))
                continue
            log.error("AI 接口返回错误: attempt=%d/3 HTTP %s 耗时=%.2fs model=%s url=%s detail=%s",
                      attempt + 1, e.code, elapsed, cfg["model"], url, " ".join(detail.split())[:1500])
            raise RuntimeError(msg)
        except Exception as e:
            elapsed = time.time() - t_attempt
            last_err = f"AI 接口请求失败：{e}"
            if attempt < 2:
                log.warning("AI 接口请求异常: attempt=%d/3 耗时=%.2fs model=%s url=%s %s: %s；%.1fs 后重试",
                            attempt + 1, elapsed, cfg["model"], url, type(e).__name__, e,
                            1.5 * (attempt + 1), exc_info=True)
                time.sleep(1.5 * (attempt + 1))
                continue
            log.error("AI 接口请求最终失败: attempt=%d/3 耗时=%.2fs model=%s url=%s %s: %s",
                      attempt + 1, elapsed, cfg["model"], url, type(e).__name__, e, exc_info=True)
            raise RuntimeError(last_err)
    if raw is None:
        log.error("AI 接口请求失败（无响应）: model=%s url=%s error=%s", cfg["model"], url, last_err)
        raise RuntimeError(last_err or "AI 接口请求失败")
    try:
        obj = json.loads(raw)
        choice = obj["choices"][0]
        content = choice["message"]["content"]
        finish_reason = as_text(choice.get("finish_reason") or "").strip().lower()
        usage = obj.get("usage") or {}
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    except Exception as e:
        log.error("AI 接口返回格式异常: %s: %s；响应前 800 字符=%s", type(e).__name__, e,
                  " ".join(raw[:800].split()), exc_info=True)
        raise RuntimeError("AI 接口返回格式异常")
    text = as_text(content).strip()
    text = re.sub(r"^```[a-zA-Z]*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text).strip()
    if not text:
        log.error("AI 返回内容为空: finish_reason=%s usage=%s 响应前 800 字符=%s",
                  finish_reason or "-", usage, " ".join(raw[:800].split()))
        raise RuntimeError("AI 返回内容为空，请重试")
    log.info("AI 回复解析完成: chars=%d finish_reason=%s truncated=%s usage=%s",
             len(text), finish_reason or "-", finish_reason == "length", usage)
    return text, (finish_reason == "length")


def _generate_prompt_for_segment(cfg, mode, frames, segs, global_instruction, chain_continue,
                                 style_preset, ref_text, target):
    """逐段生成：只请求目标分段的完整提示词，避免大批量单次输出过长触发网关超时。"""
    t0 = time.time()
    system = build_system_prompt(mode, frames, len(segs), target, chain_continue, style_preset=style_preset)
    user = build_user_message(
        global_instruction, mode, frames, segs, target, chain_continue,
        ref_context=ref_text, focus_target=target,
    )
    log.info("AI 逐段生成开始: 第 %d/%d 段 system_chars=%d user_chars=%d",
             target, len(segs), len(system), len(user))
    text, truncated = _chat_completion(cfg, system, user, 4096)
    text = strip_voice_prompt(text)
    text = _strip_leading_segment_marker(text)
    log.info("AI 逐段生成完成: 第 %d/%d 段 耗时=%.2fs chars=%d truncated=%s",
             target, len(segs), time.time() - t0, len(text), truncated)
    return target, text, truncated


def generate_ai_prompt(data):
    t0 = time.time()
    try:
        cfg, mode, frames, segs, global_instruction, chain_continue, target = _resolve_request_context(data)
        if target == "global":
            raise ValueError("目标分段不正确")
        if not global_instruction and not any(s["instruction"] or s["existing"] for s in segs):
            raise ValueError("请填写整体描述，或至少配置一个分段的描述/现有提示词")
    except Exception as e:
        log.warning("AI 生成提示词请求被拒绝（参数/配置）: %s", e)
        raise
    style_preset = normalize_style_preset(data.get("style_preset"))
    use_ref_lib = bool(data.get("use_ref_lib", True))
    log.info(
        "AI 生成提示词开始: model=%s mode=%s frames=%d segs=%d target=%s chain_continue=%s style=%s ref_lib=%s global_chars=%d seg_instr_chars=%s",
        cfg["model"], mode, frames, len(segs), target, chain_continue, style_preset, use_ref_lib,
        len(global_instruction), [len(s["instruction"]) for s in segs],
    )
    try:
        ref_info = {"text": "", "sources": [], "chars": 0}
        if use_ref_lib and cfg.get("ref_dirs"):
            query_parts = [global_instruction] + [s["instruction"] for s in segs if s["instruction"]]
            ref_info = retrieve_reference_context(
                cfg["ref_dirs"],
                mode,
                "\n".join(query_parts),
                use_docs=True,
                use_few_shot=True,
            )
        if target == "all" and len(segs) > AI_PARALLEL_THRESHOLD:
            log.info("AI 段数较多（%d 段 > %d），改为逐段并发生成（并发 %d），避免单次长响应被上游断开",
                     len(segs), AI_PARALLEL_THRESHOLD, AI_PARALLEL_WORKERS)
            results = {}
            errors = []
            truncated = False
            with ThreadPoolExecutor(max_workers=AI_PARALLEL_WORKERS, thread_name_prefix="ai-seg") as pool:
                future_map = {
                    pool.submit(
                        _generate_prompt_for_segment,
                        cfg, mode, frames, segs, global_instruction, chain_continue,
                        style_preset, ref_info["text"], s["index"],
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
            system = build_system_prompt(mode, frames, len(segs), target, chain_continue, style_preset=style_preset)
            user = build_user_message(
                global_instruction, mode, frames, segs, target, chain_continue, ref_context=ref_info["text"]
            )
            max_toks = min(16384, max(4096, len(segs) * 1400)) if (target == "all" and len(segs) > 1) else 4096
            log.info("AI 提示词上下文就绪: system_chars=%d user_chars=%d max_tokens=%d ref_sources=%d ref_chars=%d",
                     len(system), len(user), max_toks, len(ref_info["sources"]), ref_info["chars"])
            text, truncated = _chat_completion(cfg, system, user, max_toks)
            text = strip_voice_prompt(text)
            if target == "all":
                text = normalize_ai_output(text, len(segs))
            else:
                text = _strip_leading_segment_marker(text)
        warnings = validate_h3_output(text, mode, frames, segs, target, truncated=truncated)
    except Exception as e:
        log.error("AI 生成提示词失败: 耗时=%.2fs model=%s mode=%s segs=%d target=%s error=%s",
                  time.time() - t0, cfg["model"], mode, len(segs), target, e, exc_info=True)
        raise
    for w in warnings:
        log.warning("H3 规范校验提醒: %s", w)
    log.info("AI 生成提示词完成: 耗时=%.2fs chars=%d warnings=%d truncated=%s ref_sources=%s",
             time.time() - t0, len(text), len(warnings), truncated, ref_info["sources"])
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
        "ref_used": {"sources": ref_info["sources"], "chars": ref_info["chars"]},
    }


def build_describe_system_prompt(mode, frames, seg_count, target, chain_continue):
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
    cont_note = (
        "第 2 段起需自然承接上一段末尾的画面、动作与情绪"
        if chain_continue
        else "各段独立成片，但人物、服装、场景风格与氛围保持一致"
    )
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
3. 生成模式：{MODE_NAMES.get(mode, mode)}；每段时长约 {frames} 帧（{frames / 24.0:.1f} 秒），台词长度必须匹配时长。
4. 防变形与肢体稳定要求：每段只安排 1–2 个清晰连贯、节奏平稳的自然动作，明确写出人物手脚姿态或道具握持方式（如双手自然垂落、稳稳踩在地面、单手轻握麦克风），避免快速 360° 转身、剧烈肢体交缠、复杂快速手部动作或高频切镜，以免视频生成出现变形或手脚不全。
5. 第 1 段负责建立场景与人物；后续分段：{cont_note}。
6. 尊重每段配置的参考图与音色：有人物参考图时用人物称呼（如“女生/男生/人物 A”）；有音色绑定时只把它当作该人物声音特点的参考，不要写 <Audio> 或技术标签；不要编造不存在的参考图。
7. 如果某段已填写描述或提供了现有提示词，请在其基础上补全或调整，不要无故偏离；如果某段描述为空，请根据整体要求与前后段自然补全。
8. 只输出分段描述正文，不要写 subject_definitions / detailed_description 等 H3 字段，不要解释，不要 markdown 代码块。
9. {out_rule}"""


def build_describe_user_message(global_instruction, mode, frames, segs, target, chain_continue):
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
    lines += [
        f"生成模式：{MODE_NAMES.get(mode, mode)}",
        f"总段数：{len(segs)}",
        f"每段时长：{frames} 帧（约 {frames / 24.0:.1f} 秒）",
        "续写方式：" + ("段间续写（第 2 段起接续上一段末尾画面）" if chain_continue and len(segs) > 1 else "每段独立生成"),
        "",
        "分段配置：",
    ]
    for s in segs:
        i = s["index"]
        lines.append(f"【第 {i} 段】")
        if mode == "ref":
            if s["photos"]:
                parts = []
                for p in s["photos"]:
                    if p.get("voice"):
                        parts.append(f"人物 {p['subject']}（有音色参考：{p['voice']}）")
                    else:
                        parts.append(f"人物 {p['subject']}")
                lines.append("- 本段参考图人物：" + "、".join(parts))
            else:
                lines.append("- 本段参考图人物：未选择参考图")
        elif mode == "i2v":
            lines.append("- 本段首帧图：" + ("已选择" if s["photos"] else "未选择"))
        else:
            lines.append("- 参考图：文生视频无需参考图")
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
        cfg, mode, frames, segs, global_instruction, chain_continue, target = _resolve_request_context(data)
        if not global_instruction and not any(s["instruction"] or s["existing"] for s in segs):
            if target == "global":
                raise ValueError("请先填写任一分段描述或现有提示词，再生成整体描述")
            raise ValueError("请先填写整体描述，或至少填写某一段的描述/现有提示词")
    except Exception as e:
        log.warning("AI 生成描述请求被拒绝（参数/配置）: %s", e)
        raise
    use_ref_lib = bool(data.get("use_ref_lib", True))
    log.info("AI 生成描述开始: model=%s mode=%s frames=%d segs=%d target=%s chain_continue=%s ref_lib=%s global_chars=%d",
             cfg["model"], mode, frames, len(segs), target, chain_continue, use_ref_lib, len(global_instruction))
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
        system = build_describe_system_prompt(mode, frames, len(segs), target, chain_continue)
        user = build_describe_user_message(global_instruction, mode, frames, segs, target, chain_continue)
        if ref_info["text"]:
            user += "\n\n---\n" + ref_info["text"]
        log.info("AI 描述上下文就绪: system_chars=%d user_chars=%d ref_sources=%d ref_chars=%d",
                 len(system), len(user), len(ref_info["sources"]), ref_info["chars"])
        text, _truncated = _chat_completion(cfg, system, user, 4096)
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
