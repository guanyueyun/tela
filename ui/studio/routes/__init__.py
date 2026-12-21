# -*- coding: utf-8 -*-
"""路由注册表：汇总各业务模块的接口。

每个处理函数签名统一为 ``handler(handler, path, parsed, qs, body)``：
    handler  当前请求的 Handler 实例（提供 send_json / send_file / send_error）
    path     已解码的请求路径
    parsed   urllib.parse.urlparse 结果
    qs       解析后的查询参数 dict
    body     请求体 bytes（GET 请求为 b""）
"""
from . import (
    ai_api,
    assets,
    history_api,
    jobs_api,
    poselib_api,
    prompts_api,
    state_api,
    static_files,
    system_api,
    uploads_api,
    voice_api,
)

_MODULES = (
    static_files,
    assets,
    state_api,
    jobs_api,
    history_api,
    prompts_api,
    uploads_api,
    voice_api,
    ai_api,
    poselib_api,
    system_api,
)

GET_ROUTES = {}
POST_ROUTES = {}
GET_PREFIX_ROUTES = []

for _m in _MODULES:
    for _table, _src in ((GET_ROUTES, _m.GET_ROUTES), (POST_ROUTES, _m.POST_ROUTES)):
        for _path, _fn in _src.items():
            if _path in _table:
                raise RuntimeError(f"duplicate route: {_path}")
            _table[_path] = _fn
    GET_PREFIX_ROUTES.extend(_m.GET_PREFIX_ROUTES)


def find_get(path):
    fn = GET_ROUTES.get(path)
    if fn is not None:
        return fn
    for prefix, fn in GET_PREFIX_ROUTES:
        if path.startswith(prefix):
            return fn
    return None


def find_post(path):
    return POST_ROUTES.get(path)
