# -*- coding: utf-8 -*-
"""整体状态与当前任务轮询。"""
from ..prompts import load_prompts
from ..history import list_chains, list_history, list_sources
from ..job_queue import current_state_snapshot
from ..doctor import get_doctor
from ..uploads import list_uploads, load_uploads_meta


def handle_get_ping(handler, path, parsed, qs, body):
    """GET /api/ping"""
    handler.send_json({"app": "tela-studio"})


def handle_get_state(handler, path, parsed, qs, body):
    """GET /api/state"""
    snap, qv, tv = current_state_snapshot()
    umeta = load_uploads_meta()
    handler.send_json({
        "job": snap,
        "queue": qv,
        "trash": tv,
        "doctor": get_doctor(),
        "history": list_history(),
        "chains": list_chains(),
        "sources": list_sources(),
        "uploads": list_uploads(umeta),
        "upload_categories": umeta["categories"],
        "upload_pinned": umeta["pinned"],
        "prompts": load_prompts(),
    })


def handle_get_job(handler, path, parsed, qs, body):
    """GET /api/job"""
    snap, qv, tv = current_state_snapshot()
    handler.send_json({
        "job": snap,
        "queue": qv,
        "trash": tv,
    })


GET_ROUTES = {
    "/api/ping": handle_get_ping,
    "/api/state": handle_get_state,
    "/api/job": handle_get_job,
}
POST_ROUTES = {}
GET_PREFIX_ROUTES = []
