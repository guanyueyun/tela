# -*- coding: utf-8 -*-
"""姿态库检索、图片与导入。"""
import json

from ..poselib import import_poselib_pose, poselib_image_path, search_poselib


def handle_get_poselib_poses(handler, path, parsed, qs, body):
    """GET /api/poselib/poses"""

    def q1(k, default=""):
        return (qs.get(k) or [default])[0]

    try:
        limit = max(1, min(200, int(q1("limit", "60"))))
        offset = max(0, int(q1("offset", "0")))
    except ValueError:
        limit, offset = 60, 0
    handler.send_json(search_poselib(q1("q"), q1("system"), q1("category"), limit, offset))


def handle_get_poselib_image(handler, path, parsed, qs, body):
    """GET /api/poselib/image"""
    target = poselib_image_path((qs.get("f") or [""])[0])
    if not target:
        handler.send_error(404)
        return
    handler.send_file(target)


def handle_post_poselib_import(handler, path, parsed, qs, body):
    """POST /api/poselib/import"""
    data = handler.read_json_dict(body)
    if data is None:
        return
    item, err = import_poselib_pose(data.get("id"))
    if err:
        handler.send_json({"error": err}, 404)
        return
    handler.send_json({"ok": True, "item": item})


GET_ROUTES = {
    "/api/poselib/poses": handle_get_poselib_poses,
    "/api/poselib/image": handle_get_poselib_image,
}
POST_ROUTES = {
    "/api/poselib/import": handle_post_poselib_import,
}
GET_PREFIX_ROUTES = []
