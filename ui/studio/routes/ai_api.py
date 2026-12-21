# -*- coding: utf-8 -*-
"""AI 生成提示词接口。"""
import json

from ..ai_prompt import ai_status, generate_ai_descriptions, generate_ai_prompt, save_ai_config


def handle_get_ai_status(handler, path, parsed, qs, body):
    """GET /api/ai/status"""
    handler.send_json(ai_status())


def handle_post_ai_config(handler, path, parsed, qs, body):
    """POST /api/ai/config"""
    try:
        data = json.loads(body.decode("utf-8") or "{}")
    except Exception:
        handler.send_json({"error": "请求格式不正确"}, 400)
        return
    if not isinstance(data, dict):
        handler.send_json({"error": "请求格式不正确"}, 400)
        return
    try:
        status = save_ai_config(data)
    except ValueError as e:
        handler.send_json({"error": str(e)}, 400)
        return
    payload = {"ok": True}
    payload.update(status)
    handler.send_json(payload)


def handle_post_ai_prompt(handler, path, parsed, qs, body):
    """POST /api/ai/prompt"""
    try:
        data = json.loads(body.decode("utf-8") or "{}")
    except Exception:
        handler.send_json({"error": "请求格式不正确"}, 400)
        return
    if not isinstance(data, dict):
        handler.send_json({"error": "请求格式不正确"}, 400)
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


GET_ROUTES = {
    "/api/ai/status": handle_get_ai_status,
}
def handle_post_ai_describe(handler, path, parsed, qs, body):
    """POST /api/ai/describe"""
    try:
        data = json.loads(body.decode("utf-8") or "{}")
    except Exception:
        handler.send_json({"error": "请求格式不正确"}, 400)
        return
    if not isinstance(data, dict):
        handler.send_json({"error": "请求格式不正确"}, 400)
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


POST_ROUTES = {
    "/api/ai/prompt": handle_post_ai_prompt,
    "/api/ai/describe": handle_post_ai_describe,
    "/api/ai/config": handle_post_ai_config,
}
GET_PREFIX_ROUTES = []
