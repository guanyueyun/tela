# -*- coding: utf-8 -*-
"""HTTP 服务启动入口。"""
import http.server
import json
import os
import platform
import sys
import threading
import webbrowser

from .config import LOG_DIR
from .http_handler import Handler
from .logging_setup import get_logger, install_excepthooks, setup_logging


class AppServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True


def _existing_instance(port):
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == "tela-studio"
    except Exception:
        return False


def _should_open_browser():
    if os.environ.get("TELA_GUI_NO_BROWSER") == "1":
        return False
    return os.environ.get("TELA_GUI_OPEN_BROWSER") == "1"


def main():
    setup_logging()
    install_excepthooks()
    log = get_logger("app")
    log.info(
        "Tela Studio 启动: python=%s platform=%s pid=%s cwd=%s log_dir=%s",
        platform.python_version(), platform.platform(), os.getpid(), os.getcwd(), LOG_DIR,
    )
    log.info(
        "环境: TELA_MODELS=%s TELA_CACHE=%s TELA_OUTPUT_DIR=%s TELA_LOG_LEVEL=%s",
        os.environ.get("TELA_MODELS", ""), os.environ.get("TELA_CACHE", ""),
        os.environ.get("TELA_OUTPUT_DIR", ""), os.environ.get("TELA_LOG_LEVEL", "INFO"),
    )
    try:
        _run_server(log)
    except SystemExit:
        raise
    except Exception:
        log.exception("Tela Studio 服务异常退出")
        raise


def _run_server(log):
    port = int(os.environ.get("TELA_GUI_PORT", "7860"))
    if _existing_instance(port):
        url = f"http://127.0.0.1:{port}"
        print(f"Tela Studio already running at {url}")
        log.info("检测到已有 Tela Studio 实例在运行: %s，本次不重复启动", url)
        if _should_open_browser():
            webbrowser.open(url)
        return
    server = None
    for p in range(port, port + 12):
        try:
            server = AppServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError as e:
            log.debug("端口 %d 绑定失败: %s", p, e)
            continue
    if server is None:
        print("No free port found")
        log.error("没有可用端口（尝试范围 %d-%d）", port, port + 11)
        sys.exit(1)
    url = f"http://127.0.0.1:{port}"
    print(f"Tela Studio running at {url}")
    log.info("HTTP 服务已监听: %s", url)
    if _should_open_browser():
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("收到 KeyboardInterrupt，服务停止")
    except Exception:
        log.exception("HTTP 服务运行异常")
        raise
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        log.info("Tela Studio 服务已停止")
