# -*- coding: utf-8 -*-
"""音色库（上传/提取/删除）与参考图片-音色绑定。"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from . import state
from .config import FFMPEG, FFPROBE, NO_WINDOW, OUT_DIR, UI_DIR, VOICE_DIR
from .titles import load_titles
from .utils import as_text, atomic_write_text, build_env, is_within_dir
from .voice_prep import build_voice_refmod, prepare_voice_ref
from .voice_sep import normalize_clean_mode, process_audio
from .ai_h3_rules import dialogue_targets


ALLOWED_VOICE_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}
ALLOWED_EXTRACT_EXTS = ALLOWED_VOICE_EXTS | {
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".wmv", ".ts", ".3gp",
}
MAX_VOICE_REF_BYTES = 50 * 1024 * 1024
MAX_EXTRACT_UPLOAD_BYTES = 120 * 1024 * 1024
EXTRACT_MAX_SECONDS = 600
VOICE_META_FILE = UI_DIR / "voice_library.json"
VOICE_META_LOCK = threading.Lock()


def _clean_title(value, fallback):
    title = as_text(value).strip()[:120]
    return title or fallback


def load_voice_meta():
    try:
        data = json.loads(VOICE_META_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    raw_voices = data.get("voices") if isinstance(data.get("voices"), dict) else {}
    voices = {}
    for name, info in raw_voices.items():
        n = os.path.basename(as_text(name).strip())
        if not n or not (VOICE_DIR / n).is_file():
            continue
        title = info.get("title") if isinstance(info, dict) else ""
        voices[n] = {"title": _clean_title(title, n)}
    if VOICE_DIR.is_dir():
        for fp in VOICE_DIR.iterdir():
            if fp.is_file() and fp.suffix.lower() in ALLOWED_VOICE_EXTS and fp.name not in voices:
                voices[fp.name] = {"title": fp.name}
    raw_bind = data.get("bindings") if isinstance(data.get("bindings"), dict) else {}
    bindings = {}
    for img, voice in raw_bind.items():
        image_name = os.path.basename(as_text(img).strip())
        voice_name = os.path.basename(as_text(voice).strip())
        if image_name and voice_name in voices:
            bindings[image_name] = voice_name
    return {"voices": voices, "bindings": bindings}


def save_voice_meta(meta):
    try:
        atomic_write_text(VOICE_META_FILE, json.dumps(meta, ensure_ascii=False, indent=2))
    except Exception:
        pass


def voice_ref_item(path, title=""):
    st = path.stat()
    return {
        "name": path.name,
        "title": title or path.name,
        "path": str(path),
        "url": "/voice-refs/" + urllib.parse.quote(path.name),
        "size_kb": round(st.st_size / 1024, 1),
        "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        "mtime_ms": int(st.st_mtime * 1000),
    }


def _payload_from_meta(meta):
    items = []
    for name, info in meta["voices"].items():
        p = VOICE_DIR / name
        if not p.is_file():
            continue
        item = voice_ref_item(p, info.get("title") or name)
        item["bound_images"] = sorted(img for img, v in meta["bindings"].items() if v == name)
        items.append(item)
    items.sort(key=lambda x: x["mtime_ms"], reverse=True)
    return {"voices": items, "bindings": dict(meta["bindings"])}


def voice_library_payload():
    with VOICE_META_LOCK:
        meta = load_voice_meta()
    return _payload_from_meta(meta)


def save_voice_ref(raw_name, body):
    original_name = os.path.basename(as_text(raw_name).strip())[:120] or "voice.wav"
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_VOICE_EXTS:
        raise ValueError("音色参考仅支持 WAV / MP3 / M4A / AAC / FLAC / OGG")
    if not body:
        raise ValueError("音色参考文件内容为空")
    if len(body) > MAX_VOICE_REF_BYTES:
        raise ValueError("音色参考文件不能超过 50 MB")
    name = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6] + ext
    target = VOICE_DIR / name
    target.write_bytes(body)
    with VOICE_META_LOCK:
        meta = load_voice_meta()
        meta["voices"][name] = {"title": original_name}
        save_voice_meta(meta)
    return voice_ref_item(target, original_name)


def _media_tool(configured, name):
    """优先使用 bin/ 下的媒体工具，缺失时回退到系统 PATH。"""
    try:
        if Path(configured).is_file():
            return str(configured)
    except Exception:
        pass
    return shutil.which(name) or ""


def _parse_extract_time(raw, label):
    text = as_text(raw).strip()
    if not text:
        return None
    try:
        val = float(text)
    except ValueError:
        raise ValueError(f"{label}格式无效，请输入秒数（例如 0 或 12.5）")
    if val != val or val in (float("inf"), float("-inf")) or val < 0:
        raise ValueError(f"{label}必须为不小于 0 的秒数")
    return val


def _probe_audio_info(path):
    """返回 (duration, has_audio)；无法探测时返回 (0.0, None)。"""
    probe = _media_tool(FFPROBE, "ffprobe")
    if not probe:
        return 0.0, None
    try:
        p = subprocess.run(
            [probe, "-v", "error", "-show_entries", "format=duration:stream=codec_type",
             "-of", "json", str(path)],
            capture_output=True, timeout=60, env=build_env(), creationflags=NO_WINDOW,
        )
        data = json.loads(p.stdout.decode("utf-8", errors="replace") or "{}")
        duration = float((data.get("format") or {}).get("duration") or 0)
        has_audio = any(s.get("codec_type") == "audio" for s in (data.get("streams") or []))
        return duration, has_audio
    except Exception:
        return 0.0, None


def _extract_voice_to_library(src_path, fallback_title, title="", start=None, end=None, clean=None):
    """用 ffmpeg 提取媒体音轨并保存为音色库 WAV（单声道 44.1kHz）。"""
    clean_mode = normalize_clean_mode(clean)
    start_s = _parse_extract_time(start, "开始时间")
    end_s = _parse_extract_time(end, "结束时间")
    if start_s is not None and end_s is not None and end_s <= start_s:
        raise ValueError("结束时间必须大于开始时间")
    ff = _media_tool(FFMPEG, "ffmpeg")
    if not ff:
        raise ValueError("未找到 ffmpeg，请确认 bin/ffmpeg.exe 存在或系统 PATH 中已安装 ffmpeg")
    duration, has_audio = _probe_audio_info(src_path)
    if has_audio is False:
        raise ValueError("该文件没有音频轨道，无法提取音色")
    if duration > 0:
        if start_s is not None and start_s >= duration:
            raise ValueError(f"开始时间超出媒体时长（约 {duration:.1f} 秒）")
        if end_s is not None and end_s > duration:
            end_s = duration
            if start_s is not None and end_s <= start_s:
                raise ValueError(f"结束时间超出媒体时长（约 {duration:.1f} 秒）")
    eff_start = start_s if start_s is not None else 0.0
    if duration > 0:
        eff_end = end_s if end_s is not None else duration
        if eff_end - eff_start > EXTRACT_MAX_SECONDS:
            raise ValueError("提取时长不能超过 9 分钟，请设置开始/结束时间截取片段")
    elif start_s is not None and end_s is not None and (end_s - start_s) > EXTRACT_MAX_SECONDS:
        raise ValueError("提取时长不能超过 9 分钟，请缩短开始/结束时间")
    name = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6] + ".wav"
    target = VOICE_DIR / name
    try:
        actual_mode, warning = process_audio(ff, src_path, target, start_s, end_s, clean_mode)
        if not target.is_file() or target.stat().st_size <= 44:
            raise ValueError("音频提取失败：未生成有效音频文件")
        if target.stat().st_size > MAX_VOICE_REF_BYTES:
            raise ValueError("提取出的音频超过 50 MB，请截取更短的时间段")
        final_title = _clean_title(title, _clean_title(fallback_title, Path(src_path).stem))
        item = voice_ref_item(target, final_title)
        item["clean_mode"] = actual_mode
        if warning:
            item["warning"] = warning
        with VOICE_META_LOCK:
            meta = load_voice_meta()
            meta["voices"][name] = {"title": final_title}
            save_voice_meta(meta)
        return item
    except Exception:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def extract_voice_from_upload(raw_name, body, title="", start=None, end=None, clean=None):
    """从上传的本地视频/音频文件中提取音色。"""
    original_name = os.path.basename(as_text(raw_name).strip())[:120] or "media.mp4"
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTRACT_EXTS:
        raise ValueError("音色提取支持视频（MP4 / MOV / MKV / WEBM / AVI 等）与音频（WAV / MP3 / M4A / AAC / FLAC / OGG）")
    if not body:
        raise ValueError("上传文件内容为空")
    if len(body) > MAX_EXTRACT_UPLOAD_BYTES:
        raise ValueError("上传文件不能超过 120 MB")
    fd, tmp = tempfile.mkstemp(prefix="tela_voice_extract_", suffix=ext)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        return _extract_voice_to_library(Path(tmp), Path(original_name).stem, title, start, end, clean)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def list_extract_sources():
    """可提取音色的历史作品/输出视频列表。"""
    titles = load_titles()
    files = []
    if OUT_DIR.is_dir():
        for p in OUT_DIR.glob("*.mp4"):
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size > 0:
                files.append((st.st_mtime, p, st))
    files.sort(key=lambda x: x[0], reverse=True)
    out = []
    for _, p, st in files[:80]:
        out.append({
            "name": p.name,
            "title": titles.get(p.name, "") or p.stem,
            "url": "/files/" + urllib.parse.quote(p.name),
            "size_mb": round(st.st_size / 1048576, 2),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        })
    return out


def extract_voice_from_source(raw_source, title="", start=None, end=None, clean=None):
    """从输出目录的历史作品视频中提取音色。"""
    name = os.path.basename(as_text(raw_source).strip())
    if not name or name in (".", ".."):
        raise ValueError("请选择要提取音色的历史作品视频")
    target = (OUT_DIR / name).resolve()
    if not (is_within_dir(target, OUT_DIR) and target.is_file()):
        raise ValueError("找不到该历史作品视频文件")
    fallback = load_titles().get(name, "") or Path(name).stem
    return _extract_voice_to_library(target, fallback, title, start, end, clean)


def find_voices_in_use(raw_names):
    want = {os.path.basename(as_text(x).strip()) for x in (raw_names or []) if as_text(x).strip()}
    if not want:
        return []
    in_use_images = set()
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
                    in_use_images.add(bn)
    if not in_use_images:
        return []
    with VOICE_META_LOCK:
        meta = load_voice_meta()
        blocked = []
        for img in in_use_images:
            v = meta["bindings"].get(img)
            if v and v in want and v not in blocked:
                blocked.append(v)
        return blocked


def delete_voices(raw_names):
    names = [os.path.basename(as_text(x).strip()) for x in (raw_names or []) if as_text(x).strip()]
    deleted = []
    with VOICE_META_LOCK:
        meta = load_voice_meta()
        for name in names:
            if not name or name in (".", ".."):
                continue
            target = (VOICE_DIR / name).resolve()
            existed = False
            if is_within_dir(target, VOICE_DIR) and target.is_file():
                try:
                    target.unlink()
                    existed = True
                except OSError:
                    continue
            if name in meta["voices"]:
                meta["voices"].pop(name, None)
                existed = True
            before_binds = len(meta["bindings"])
            meta["bindings"] = {k: v for k, v in meta["bindings"].items() if v != name}
            if len(meta["bindings"]) != before_binds:
                existed = True
            if existed:
                deleted.append(name)
        save_voice_meta(meta)
    return deleted


def bind_voice(raw_image, raw_voice):
    image_name = os.path.basename(as_text(raw_image).strip())
    voice_name = os.path.basename(as_text(raw_voice).strip())
    if not image_name or image_name in (".", ".."):
        raise ValueError("缺少图片名称")
    with VOICE_META_LOCK:
        meta = load_voice_meta()
        if voice_name:
            if voice_name not in meta["voices"] or not (VOICE_DIR / voice_name).is_file():
                raise ValueError("音色文件不存在，请重新上传")
            meta["bindings"][image_name] = voice_name
        else:
            meta["bindings"].pop(image_name, None)
        save_voice_meta(meta)
    return _payload_from_meta(meta)


def unbind_images(raw_images):
    names = {os.path.basename(as_text(x).strip()) for x in (raw_images or []) if as_text(x).strip()}
    if not names:
        return
    with VOICE_META_LOCK:
        meta = load_voice_meta()
        changed = False
        for name in names:
            if name in meta["bindings"]:
                meta["bindings"].pop(name, None)
                changed = True
        if changed:
            save_voice_meta(meta)


def resolve_voice_ref(raw):
    value = as_text(raw).strip()
    if not value:
        return None
    root = VOICE_DIR.resolve()
    candidate = Path(value) if Path(value).is_absolute() else VOICE_DIR / os.path.basename(value)
    try:
        target = candidate.resolve()
    except OSError:
        return None
    if not str(target).startswith(str(root) + os.sep):
        return None
    if target.suffix.lower() not in ALLOWED_VOICE_EXTS or not target.is_file():
        return None
    return target


def resolve_voice_bindings(photos, frames=None):
    """按当前分段实际使用的参考图顺序解析已绑定的音色，返回 Audio/Subject 编号映射。

    frames 不为空时会把参考音频自动裁切到当前片段时长内最有代表性的片段
    （Tela 只读取参考音频的前 N 秒，N = 片段时长）。
    """
    with VOICE_META_LOCK:
        meta = load_voice_meta()
    bindings = []
    for subject, photo in enumerate(photos or [], 1):
        image_name = os.path.basename(as_text(photo).strip())
        voice_name = meta["bindings"].get(image_name)
        if not voice_name:
            continue
        voice = resolve_voice_ref(voice_name)
        if voice is None:
            continue
        binding = {
            "subject": subject,
            "audio": len(bindings) + 1,
            "path": str(voice),
            "source_path": str(voice),
        }
        if frames is not None:
            prep = prepare_voice_ref(voice, frames)
            if prep.get("prepared"):
                binding["path"] = str(prep["path"])
                binding["prepared_start"] = prep.get("start", 0.0)
                binding["prepared_duration"] = prep.get("duration", 0.0)
                binding["source_duration"] = prep.get("source_duration", 0.0)
                rm = build_voice_refmod(prep["path"], prep.get("cache_key"))
                if rm is not None:
                    binding["refmod"] = str(rm)
        bindings.append(binding)
    return bindings


def snapshot_audio_refs(photos):
    """记录生成时所用参考图实际解析出的音色快照（用于历史元数据）。"""
    with VOICE_META_LOCK:
        meta = load_voice_meta()
    out = []
    for photo in photos or []:
        image_name = os.path.basename(as_text(photo).strip())
        voice_name = meta["bindings"].get(image_name)
        if not voice_name:
            continue
        voice = resolve_voice_ref(voice_name)
        if voice is None:
            continue
        out.append({
            "photo": image_name,
            "path": str(voice),
            "name": meta["voices"].get(voice_name, {}).get("title") or voice_name,
        })
    return out


VOICE_DEF_START = "[Tela Studio voice definitions]"
VOICE_DEF_END = "[/Tela Studio voice definitions]"
VOICE_RET_START = "[Tela Studio voice retention]"
VOICE_RET_END = "[/Tela Studio voice retention]"


def _strip_voice_block(text, start, end):
    pattern = r"\n?[ \t]*" + re.escape(start) + r".*?" + re.escape(end) + r"[ \t]*\n?"
    return re.sub(pattern, "\n", text, flags=re.DOTALL)


def _insert_voice_block(text, heading, block, next_heading, prepend):
    match = re.search(r"(?im)^[ \t]*" + re.escape(heading) + r"[ \t]*:[ \t]*$", text)
    if match:
        return text[:match.end()] + "\n" + block + text[match.end():]
    next_match = re.search(r"(?im)^[ \t]*" + re.escape(next_heading) + r"[ \t]*:[ \t]*$", text)
    section = heading + ":\n" + block + "\n\n"
    if next_match:
        return text[:next_match.start()] + section + text[next_match.start():]
    return section + text if prepend else text.rstrip() + "\n\n" + section


VOICE_INJECTED_DEF_RE = re.compile(
    r"(?m)^[ \t]*<Audio\s+\d+>[ \t]+is[ \t]+the[ \t]+voice-timbre[ \t]+reference[ \t]+for[ \t]+<Subject\s+\d+>[ \t]+\(S\d+\)\.[ \t]*\n?"
)
VOICE_INJECTED_RET_RE = re.compile(
    r"(?m)^[ \t]*<Audio\s+\d+>[ \t]*:[ \t]*reference[ \t]+-[^\n]*\n?"
)
VOICE_INJECTED_CITE_RE = re.compile(
    r"(?m)^[ \t]*<Audio\s+\d+>[ \t]+is[ \t]+used[ \t]+strictly[ \t]+as[ \t]+the[ \t]+voice-timbre[ \t]+reference[^\n]*\n?"
)


def strip_voice_prompt(prompt_text):
    """剥离自动注入的 Tela Studio 音色绑定块，还原用户原始提示词。"""
    text = as_text(prompt_text)
    text = _strip_voice_block(text, VOICE_DEF_START, VOICE_DEF_END)
    text = _strip_voice_block(text, VOICE_RET_START, VOICE_RET_END)
    text = VOICE_INJECTED_DEF_RE.sub("", text)
    text = VOICE_INJECTED_RET_RE.sub("", text)
    text = VOICE_INJECTED_CITE_RE.sub("", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _ensure_audio_reference_prefix(text):
    """确保 summary 以 audio reference 任务前缀开头，避免模型直接复用参考音频。"""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^([ \t]*summary[ \t]*:[ \t]*)(.*)$", line, re.I)
        if not m:
            continue
        inline = m.group(2).strip()
        if inline:
            content_idx = i
            content = inline
            heading_prefix = m.group(1)
        else:
            content_idx = None
            content = ""
            heading_prefix = ""
            for j in range(i + 1, len(lines)):
                if lines[j].strip():
                    content_idx = j
                    content = lines[j].strip()
                    break
            if content_idx is None:
                return text
        cm = re.match(r"^\[([^\]]*)\](.*)$", content)
        if cm:
            tasks = [t.strip() for t in cm.group(1).split("+") if t.strip()]
            lows = [t.lower() for t in tasks]
            if "audio reuse" in lows:
                tasks = [t for t in tasks if t.lower() != "audio reuse"]
                lows = [t.lower() for t in tasks]
            if "audio reference" not in lows:
                tasks.append("audio reference")
            new_content = "[" + " + ".join(tasks) + "]" + cm.group(2)
        else:
            new_content = "[reference generation + audio reference] " + content
        if content_idx == i:
            lines[i] = heading_prefix + new_content
        else:
            indent = re.match(r"^([ \t]*)", lines[content_idx]).group(1)
            lines[content_idx] = indent + new_content
        return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    return text


def _inject_audio_citations(text, bindings):
    """在 detailed_description 中补充 <Audio N> 内联引用（缺失时），强化参考音色绑定。"""
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.match(r"^[ \t]*detailed_description[ \t]*:[ \t]*$", line, re.I):
            start = i
            break
    if start is None:
        return text
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(
            r"^[ \t]*(?:subject_definitions|summary|retention_analysis|detailed_description|"
            r"overall_soundscape|non_diegetic_music)[ \t]*:[ \t]*$",
            lines[j], re.I,
        ):
            end = j
            break
    section = "\n".join(lines[start + 1:end])
    missing = [
        b for b in bindings
        if not re.search(r"<Audio\s+" + str(int(b["audio"])) + r">", section, re.I)
    ]
    if not missing:
        return text
    cites = [
        f"<Audio {b['audio']}> is used strictly as the voice-timbre reference for "
        f"<Subject {b['subject']}> (S{b['subject']}) in this shot, without copying its speaking rate, volume, or emotion; "
        f"the speaking pace, volume, and tone follow the scene description."
        for b in missing
    ]
    head_lines = lines[:end]
    while head_lines and not head_lines[-1].strip():
        head_lines.pop()
    new_lines = head_lines + [""] + cites + [""] + lines[end:]
    return "\n".join(new_lines) + ("\n" if text.endswith("\n") else "")


def _sanitize_unbound_audio_refs(text):
    """未绑定参考音色时清理提示词里残留的 <Audio N> 引用与 audio reference 前缀，避免悬空音频引用干扰渲染。"""
    out = as_text(text)
    out = re.sub(r"\[reference generation\s*\+\s*audio reference\]", "[reference generation]", out, flags=re.I)
    out = re.sub(r"\b(?:the\s+)?bound\s+voice[- ]timbre\s+reference\b", "a natural voice", out, flags=re.I)
    out = re.sub(r"\b(?:the\s+)?bound\s+voice\s+reference\b", "a natural voice", out, flags=re.I)
    out = re.sub(r"\bstrictly\s+as\s+the\s+voice[- ]timbre\s+reference\b", "as the character's natural voice", out, flags=re.I)
    out = re.sub(r"\bas\s+the\s+voice[- ]timbre\s+reference\b", "as the character's natural voice", out, flags=re.I)
    out = re.sub(r"\bvoice[- ]timbre\s+reference\b", "natural voice", out, flags=re.I)
    out = re.sub(r"\s*<Audio\s+\d+>", "", out, flags=re.I)
    out = re.sub(r"\s+without\s+copying\s+the\s+original\s+(?:audio\s+)?signal", "", out, flags=re.I)
    out = re.sub(
        r",?\s*with\s+the\s+voice\s+timbre\s+defined\s+strictly\s+by\s+(?:a|her)\s+natural\s+voice"
        r"(?:,\s*used\s+only\s+as\s+a\s+timbre\s+guide)?",
        "", out, flags=re.I,
    )
    out = re.sub(
        r"\bthe\s+voice\s+timbre\s+taken\s+strictly\s+from\s+(?:a|her)\s+natural\s+voice",
        "speaking in a natural voice", out, flags=re.I,
    )
    out = re.sub(r",?\s*used\s+only\s+as\s+a\s+timbre\s+guide", "", out, flags=re.I)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _insert_delivery_guard(text, frames):
    """当提示词台词明显稀疏或重复时，在 detailed_description 末尾补充每句只念一次、不重复与轻声慢速约束。"""
    try:
        sec = float(frames) / 24.0
    except (TypeError, ValueError):
        return text
    dlg_raw = [m.group(1).strip() for m in re.finditer(r"<d>(.*?)</d>", text, re.S | re.I)]
    keys = []
    dup = False
    for raw in dlg_raw:
        key = re.sub(r"[\s…\.。,，!！?？~～\-—、；;：:'\"“”‘’（）()\[\]【】]+", "", re.sub(r"\[[^\]]*\]", "", raw)).lower()
        if not key:
            continue
        if key in keys:
            dup = True
            break
        keys.append(key)
    units = 0
    for raw in dlg_raw:
        s = re.sub(r"\[[^\]]*\]", "", raw)
        units += len(re.findall(r"[\u4e00-\u9fff]", s)) + len(re.findall(r"[A-Za-z][A-Za-z'\-]*", s)) * 2
    sparse = False
    if sec >= 4.0 and dlg_raw:
        t_min_lines, _t_max_lines, t_min_chars, _t_max_chars, _t_tail = dialogue_targets(sec)
        sparse = len(keys) < t_min_lines or units < t_min_chars
    if not (dup or sparse):
        return text
    guard = (
        " Each spoken line above is uttered exactly once at a slow, relaxed, unhurried pace and a soft, quiet indoor volume; "
        "never repeat, loop, echo, or re-say any dialogue line; after the dialogue, fill the remaining time with quiet breathing, "
        "soft sighs, ambient room tone, and subtle physical sounds."
    )
    m = re.search(r"(?im)^[ \t]*overall_soundscape[ \t]*:[ \t]*$", text)
    if m:
        return text[:m.start()].rstrip() + guard + "\n\n" + text[m.start():]
    return text.rstrip() + guard


BEAT_SEP_LINE_RE = re.compile(r"(?m)^[ \t]*\|[ \t]*\|[ \t]*$")


def split_prompt_beats(prompt_text):
    """按 tela 多窗口提示词节拍分隔符 `||` 拆分提示词。"""
    text = as_text(prompt_text)
    if not text.strip():
        return [text]
    parts = BEAT_SEP_LINE_RE.split(text)
    if len(parts) <= 1 and "||" in text:
        parts = re.split(r"\s\|\|\s", text)
    return [p.strip() for p in parts if p.strip()]


def join_prompt_beats(beats):
    return "\n||\n".join(b.strip() for b in beats if b.strip())


def apply_voice_prompt(prompt_text, bindings, frames=None):
    """向官方六段式提示词注入可重复执行的 Audio/Subject 绑定（多窗口 `||` 节拍逐段注入）。"""
    beats = split_prompt_beats(prompt_text)
    if len(beats) > 1:
        # 多窗口节拍已按窗口分配台词，不再按整段时长追加稀疏台词守卫
        return join_prompt_beats([apply_voice_prompt(b, bindings, frames=None) for b in beats])
    text = strip_voice_prompt(prompt_text)
    if not bindings:
        text = _sanitize_unbound_audio_refs(text)
    else:
        text = _ensure_audio_reference_prefix(text)
        definitions = "\n".join(
            f"<Audio {b['audio']}> is the voice-timbre reference for <Subject {b['subject']}> (S{b['subject']})."
            for b in bindings
        )
        retention = "\n".join(
            f"<Audio {b['audio']}>: reference - <Subject {b['subject']}> (S{b['subject']}) uses only "
            f"<Audio {b['audio']}>'s voice timbre, not its speaking rate, volume, emotion, or delivery; "
            f"the speaking pace, volume, and tone follow the scene description, without copying the original signal."
            for b in bindings
        )
        text = _insert_voice_block(text, "subject_definitions", definitions, "summary", True)
        text = _insert_voice_block(text, "retention_analysis", retention, "detailed_description", False)
        text = _inject_audio_citations(text, bindings)
    if frames:
        text = _insert_delivery_guard(text, frames)
    return text
