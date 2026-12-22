# -*- coding: utf-8 -*-
"""音色库列表、上传、提取、删除与图片-音色绑定接口。"""
import json

from ..voice_refs import (
    bind_voice,
    delete_voices,
    extract_voice_from_source,
    extract_voice_from_upload,
    find_voices_in_use,
    list_extract_sources,
    save_voice_ref,
    voice_library_payload,
)
from ..voice_sep import install_deep_component, voice_sep_status


def handle_get_voices(handler, path, parsed, qs, body):
    """GET /api/voices"""
    handler.send_json(voice_library_payload())


def handle_get_voice_extract_sources(handler, path, parsed, qs, body):
    """GET /api/voices/extract/sources"""
    handler.send_json({"sources": list_extract_sources()})


def handle_post_voice_ref_upload(handler, path, parsed, qs, body):
    """POST /api/voice-ref/upload"""
    raw_name = (qs.get("name") or ["voice.wav"])[0]
    try:
        item = save_voice_ref(raw_name, body)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload = voice_library_payload()
    payload.update({"ok": True, "voice": item})
    handler.send_json(payload)


def handle_get_voice_sep_status(handler, path, parsed, qs, body):
    """GET /api/voices/sep/status"""
    payload = voice_sep_status()
    payload["ok"] = True
    handler.send_json(payload)


def handle_post_voice_sep_install(handler, path, parsed, qs, body):
    """POST /api/voices/sep/install（安装 Demucs 深度人声分离组件）"""
    try:
        payload = install_deep_component()
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload["ok"] = True
    handler.send_json(payload)


def handle_post_voice_extract(handler, path, parsed, qs, body):
    """POST /api/voices/extract（请求体为本地视频/音频二进制，参数走查询串）"""
    raw_name = (qs.get("name") or ["media.mp4"])[0]
    title = (qs.get("title") or [""])[0]
    start = (qs.get("start") or [""])[0]
    end = (qs.get("end") or [""])[0]
    clean = (qs.get("clean") or [""])[0]
    try:
        item = extract_voice_from_upload(raw_name, body, title=title, start=start, end=end, clean=clean)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload = voice_library_payload()
    payload.update({"ok": True, "voice": item})
    handler.send_json(payload)


def handle_post_voice_extract_source(handler, path, parsed, qs, body):
    """POST /api/voices/extract/source"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        item = extract_voice_from_source(
            data.get("source"),
            title=data.get("title") or "",
            start=data.get("start"),
            end=data.get("end"),
            clean=data.get("clean"),
        )
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload = voice_library_payload()
    payload.update({"ok": True, "voice": item})
    handler.send_json(payload)


def handle_post_voices_bind(handler, path, parsed, qs, body):
    """POST /api/voices/bind"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        payload = bind_voice(data.get("image"), data.get("voice"))
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload["ok"] = True
    handler.send_json(payload)


def handle_post_voices_delete(handler, path, parsed, qs, body):
    """POST /api/voices/delete"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    raw = data.get("names")
    if not isinstance(raw, list):
        raw = [data.get("name") or ""]
    blocked = find_voices_in_use(raw)
    if blocked:
        handler.send_json({
            "error": "以下音色正被运行中或排队中任务的参考图使用，无法删除：" + "、".join(blocked),
            "in_use": blocked,
        }, 409)
        return
    deleted = delete_voices(raw)
    payload = voice_library_payload()
    payload.update({"ok": True, "deleted": deleted})
    handler.send_json(payload)


GET_ROUTES = {
    "/api/voices": handle_get_voices,
    "/api/voices/extract/sources": handle_get_voice_extract_sources,
    "/api/voices/sep/status": handle_get_voice_sep_status,
}
POST_ROUTES = {
    "/api/voice-ref/upload": handle_post_voice_ref_upload,
    "/api/voices/extract": handle_post_voice_extract,
    "/api/voices/extract/source": handle_post_voice_extract_source,
    "/api/voices/sep/install": handle_post_voice_sep_install,
    "/api/voices/bind": handle_post_voices_bind,
    "/api/voices/delete": handle_post_voices_delete,
}
GET_PREFIX_ROUTES = []
