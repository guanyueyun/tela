# -*- coding: utf-8 -*-
"""运行时共享状态：当前任务、队列、删除列表（统一经由本模块读写）。"""
import threading

from .trash_store import load_trash


CURRENT = None
LAST_FINISHED = None
QUEUE = []
TRASH = load_trash()
MERGING_CHAINS = set()
CURRENT_LOCK = threading.Lock()
