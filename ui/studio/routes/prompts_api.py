# -*- coding: utf-8 -*-
"""提示词库与 JSON 导入。"""
import json
import uuid

from ..prompts import PROMPTS_LOCK, load_prompts, save_prompts
from ..importer import normalize_import_json


def handle_get_prompts(handler, path, parsed, qs, body):
    """GET /api/prompts"""
    handler.send_json({"prompts": load_prompts()})


def handle_post_import_json(handler, path, parsed, qs, body):
    """POST /api/import/json"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    obj = data.get("json") if "json" in data else data
    plan, errs = normalize_import_json(obj)
    if plan is None:
        handler.send_json({"error": "；".join(errs)}, 400)
        return
    handler.send_json({"ok": True, "plan": plan})


def handle_post_prompts_save(handler, path, parsed, qs, body):
    """POST /api/prompts/save"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    name = (data.get("name") or "").strip()
    text = data.get("text") or ""
    mode = data.get("mode") or "ref"
    pid = data.get("id") or ""
    if not name:
        handler.send_json({"error": "请填写提示词名称"}, 400)
        return
    with PROMPTS_LOCK:
        items = load_prompts()
        if pid:
            found = False
            for it in items:
                if it.get("id") == pid:
                    it["name"] = name
                    it["mode"] = mode
                    it["text"] = text
                    found = True
                    break
            if not found:
                items.append({"id": uuid.uuid4().hex[:10], "name": name, "mode": mode, "text": text})
        else:
            items.append({"id": uuid.uuid4().hex[:10], "name": name, "mode": mode, "text": text})
        save_prompts(items)
    handler.send_json({"ok": True, "prompts": items})


def handle_post_prompts_delete(handler, path, parsed, qs, body):
    """POST /api/prompts/delete"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    pid = data.get("id") or ""
    with PROMPTS_LOCK:
        items = [it for it in load_prompts() if it.get("id") != pid]
        save_prompts(items)
    handler.send_json({"ok": True, "prompts": items})


GET_ROUTES = {
    "/api/prompts": handle_get_prompts,
}
POST_ROUTES = {
    "/api/import/json": handle_post_import_json,
    "/api/prompts/save": handle_post_prompts_save,
    "/api/prompts/delete": handle_post_prompts_delete,
}
GET_PREFIX_ROUTES = []
