# -*- coding: utf-8 -*-
"""音色库（上传/删除）与参考图片-音色绑定。"""
import json
import os
import re
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from . import state
from .config import UI_DIR, VOICE_DIR
from .utils import as_text, atomic_write_text, is_within_dir


ALLOWED_VOICE_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}
MAX_VOICE_REF_BYTES = 50 * 1024 * 1024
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


def resolve_voice_bindings(photos):
    """按当前分段实际使用的参考图顺序解析已绑定的音色，返回 Audio/Subject 编号映射。"""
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
        bindings.append({
            "subject": subject,
            "audio": len(bindings) + 1,
            "path": str(voice),
        })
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


def strip_voice_prompt(prompt_text):
    """剥离自动注入的 Tela Studio 音色绑定块，还原用户原始提示词。"""
    text = as_text(prompt_text)
    text = _strip_voice_block(text, VOICE_DEF_START, VOICE_DEF_END)
    text = _strip_voice_block(text, VOICE_RET_START, VOICE_RET_END)
    return text.strip()


def apply_voice_prompt(prompt_text, bindings):
    """向官方六段式提示词注入可重复执行的 Audio/Subject 绑定。"""
    text = as_text(prompt_text)
    text = _strip_voice_block(text, VOICE_DEF_START, VOICE_DEF_END)
    text = _strip_voice_block(text, VOICE_RET_START, VOICE_RET_END)
    if not bindings:
        return text
    definitions = "\n".join(
        f"<Audio {b['audio']}> is the voice-timbre reference for <Subject {b['subject']}> (S{b['subject']})."
        for b in bindings
    )
    retention = "\n".join(
        f"<Audio {b['audio']}>: reference - <Subject {b['subject']}> (S{b['subject']}) follows "
        f"<Audio {b['audio']}>'s voice timbre and delivery without copying the original signal."
        for b in bindings
    )
    def_block = VOICE_DEF_START + "\n" + definitions + "\n" + VOICE_DEF_END
    ret_block = VOICE_RET_START + "\n" + retention + "\n" + VOICE_RET_END
    text = _insert_voice_block(text, "subject_definitions", def_block, "summary", True)
    return _insert_voice_block(text, "retention_analysis", ret_block, "detailed_description", False)
