# -*- coding: utf-8 -*-
"""Tela Studio - local web GUI for sfumato tela (stdlib only).

启动入口：实际实现位于同目录下的 studio 包（后端）与 static 目录（前端资源）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from studio.app import main  # noqa: E402

if __name__ == "__main__":
    main()
