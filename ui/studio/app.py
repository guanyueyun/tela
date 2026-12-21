# -*- coding: utf-8 -*-
"""HTTP 服务启动入口。"""
import http.server
import json
import os
import sys
import threading
import webbrowser

from .http_handler import Handler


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
    port = int(os.environ.get("TELA_GUI_PORT", "7860"))
    if _existing_instance(port):
        url = f"http://127.0.0.1:{port}"
        print(f"Tela Studio already running at {url}")
        if _should_open_browser():
            webbrowser.open(url)
        return
    server = None
    for p in range(port, port + 12):
        try:
            server = AppServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    if server is None:
        print("No free port found")
        sys.exit(1)
    url = f"http://127.0.0.1:{port}"
    print(f"Tela Studio running at {url}")
    if _should_open_browser():
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
