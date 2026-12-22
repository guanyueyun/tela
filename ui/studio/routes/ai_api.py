# -*- coding: utf-8 -*-
"""AI 生成提示词接口。"""
import json

from ..ai_history import (
    add_global_history,
    clear_global_history,
    delete_global_history,
    list_global_history,
    update_global_history,
)
from ..ai_poselib import match_ai_poses
from ..ai_prompt import ai_status, generate_ai_descriptions, generate_ai_prompt, save_ai_config, switch_ai_model


def handle_get_ai_status(handler, path, parsed, qs, body):
    """GET /api/ai/status"""
    handler.send_json(ai_status())


def handle_post_ai_config(handler, path, parsed, qs, body):
    """POST /api/ai/config"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        status = save_ai_config(data)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload = {"ok": True}
    payload.update(status)
    handler.send_json(payload)


def handle_post_ai_switch(handler, path, parsed, qs, body):
    """POST /api/ai/switch"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        status = switch_ai_model(data.get("id"))
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload = {"ok": True}
    payload.update(status)
    handler.send_json(payload)


def handle_post_ai_prompt(handler, path, parsed, qs, body):
    """POST /api/ai/prompt"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        result = generate_ai_prompt(data)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    except RuntimeError as e:
        handler.send_json({"error": str(e)}, 502)
        return
    payload = {"ok": True}
    payload.update(result)
    handler.send_json(payload)


def handle_post_ai_describe(handler, path, parsed, qs, body):
    """POST /api/ai/describe"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        result = generate_ai_descriptions(data)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    except RuntimeError as e:
        handler.send_json({"error": str(e)}, 502)
        return
    payload = {"ok": True}
    payload.update(result)
    handler.send_json(payload)


def handle_post_ai_match_poses(handler, path, parsed, qs, body):
    """POST /api/ai/match-poses"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        result = match_ai_poses(data)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    except RuntimeError as e:
        handler.send_json({"error": str(e)}, 502)
        return
    payload = {"ok": True}
    payload.update(result)
    handler.send_json(payload)


def handle_get_ai_global_history(handler, path, parsed, qs, body):
    """GET /api/ai/global-history"""
    handler.send_json({"ok": True, "items": list_global_history()})


def handle_post_ai_global_history(handler, path, parsed, qs, body):
    """POST /api/ai/global-history"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        item, items = add_global_history(
            data.get("text"),
            source=data.get("source") or "manual",
            title=data.get("title") or "",
        )
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    handler.send_json({"ok": True, "item": item, "items": items})


def handle_post_ai_global_history_update(handler, path, parsed, qs, body):
    """POST /api/ai/global-history/update"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        item, items = update_global_history(
            data.get("id"),
            pinned=data.get("pinned") if "pinned" in data else None,
            title=data.get("title") if "title" in data else None,
        )
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    handler.send_json({"ok": True, "item": item, "items": items})


def handle_post_ai_global_history_delete(handler, path, parsed, qs, body):
    """POST /api/ai/global-history/delete"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    try:
        items = delete_global_history(data.get("id"))
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    handler.send_json({"ok": True, "items": items})


def handle_post_ai_global_history_clear(handler, path, parsed, qs, body):
    """POST /api/ai/global-history/clear"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    keep_pinned = bool(data.get("keep_pinned", True))
    items = clear_global_history(keep_pinned=keep_pinned)
    handler.send_json({"ok": True, "items": items})


GET_ROUTES = {
    "/api/ai/status": handle_get_ai_status,
    "/api/ai/global-history": handle_get_ai_global_history,
}


POST_ROUTES = {
    "/api/ai/prompt": handle_post_ai_prompt,
    "/api/ai/describe": handle_post_ai_describe,
    "/api/ai/match-poses": handle_post_ai_match_poses,
    "/api/ai/config": handle_post_ai_config,
    "/api/ai/switch": handle_post_ai_switch,
    "/api/ai/global-history": handle_post_ai_global_history,
    "/api/ai/global-history/update": handle_post_ai_global_history_update,
    "/api/ai/global-history/delete": handle_post_ai_global_history_delete,
    "/api/ai/global-history/clear": handle_post_ai_global_history_clear,
}
GET_PREFIX_ROUTES = []
