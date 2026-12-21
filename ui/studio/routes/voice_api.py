# -*- coding: utf-8 -*-
"""音色库列表、上传、删除与图片-音色绑定接口。"""
import json

from ..voice_refs import (
    bind_voice,
    delete_voices,
    find_voices_in_use,
    save_voice_ref,
    voice_library_payload,
)


def handle_get_voices(handler, path, parsed, qs, body):
    """GET /api/voices"""
    handler.send_json(voice_library_payload())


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
}
POST_ROUTES = {
    "/api/voice-ref/upload": handle_post_voice_ref_upload,
    "/api/voices/bind": handle_post_voices_bind,
    "/api/voices/delete": handle_post_voices_delete,
}
GET_PREFIX_ROUTES = []
