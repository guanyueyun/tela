# -*- coding: utf-8 -*-
"""运行时共享状态：当前任务、队列、删除列表（统一经由本模块读写）。"""
import threading


CURRENT = None
LAST_FINISHED = None
QUEUE = []
TRASH = []
MERGING_CHAINS = set()
CURRENT_LOCK = threading.Lock()
