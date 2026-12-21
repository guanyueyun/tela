# -*- coding: utf-8 -*-
"""页面与静态文件（HTML / 模板 / 输出视频 / 分段 / 上传图片 / 前端资源）。"""
import os

from ..config import OUT_DIR, SEG_DIR, UI_DIR, UPLOAD_DIR, VOICE_DIR


def handle_get_index(handler, path, parsed, qs, body):
    """GET /、/index.html"""
    handler.send_file(UI_DIR / "index.html", "text/html; charset=utf-8")


def handle_get_prompt_import_template_txt(handler, path, parsed, qs, body):
    """GET /prompt_import_template.txt"""
    handler.send_file(UI_DIR / "prompt_import_template.txt", "text/plain; charset=utf-8")


def handle_get_prompt_import_template_json(handler, path, parsed, qs, body):
    """GET /prompt_import_template.json"""
    handler.send_file(UI_DIR / "prompt_import_template.json", "application/json; charset=utf-8")


def handle_get_output_file(handler, path, parsed, qs, body):
    """GET /files/"""
    name = path[len("/files/"):]
    if "/" in name or "\\" in name or ".." in name:
        handler.send_error(400)
        return
    handler.send_file(OUT_DIR / name)


def handle_get_segment_file(handler, path, parsed, qs, body):
    """GET /segments/"""
    rel = path[len("/segments/"):]
    parts = rel.split("/")
    if len(parts) != 2 or any((not p) or ("/" in p) or ("\\" in p) or (".." in p) for p in parts):
        handler.send_error(400)
        return
    root = SEG_DIR.resolve()
    target = (SEG_DIR / parts[0] / parts[1]).resolve()
    if not str(target).startswith(str(root) + os.sep):
        handler.send_error(400)
        return
    handler.send_file(target)


def handle_get_upload_file(handler, path, parsed, qs, body):
    """GET /uploads/"""
    name = path[len("/uploads/"):]
    if "/" in name or "\\" in name or ".." in name:
        handler.send_error(400)
        return
    handler.send_file(UPLOAD_DIR / name)


def handle_get_voice_ref_file(handler, path, parsed, qs, body):
    """GET /voice-refs/"""
    name = path[len("/voice-refs/"):]
    if "/" in name or "\\" in name or ".." in name:
        handler.send_error(400)
        return
    handler.send_file(VOICE_DIR / name)


GET_ROUTES = {
    "/": handle_get_index,
    "/index.html": handle_get_index,
    "/prompt_import_template.txt": handle_get_prompt_import_template_txt,
    "/prompt_import_template.json": handle_get_prompt_import_template_json,
}
POST_ROUTES = {}
GET_PREFIX_ROUTES = [
    ("/files/", handle_get_output_file),
    ("/segments/", handle_get_segment_file),
    ("/uploads/", handle_get_upload_file),
    ("/voice-refs/", handle_get_voice_ref_file),
]
