# -*- coding: utf-8 -*-
"""运行日志配置：主日志 / 错误日志文件轮转与未捕获异常钩子。"""
import logging
import os
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler

from .config import LOG_DIR

LOGGER_NAME = "tela"
LOG_FORMAT = "%(asctime)s.%(msecs)03d [%(levelname)s] [%(threadName)s] %(name)s:%(lineno)d %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_lock = threading.Lock()
_configured = False


def get_logger(name=""):
    """获取 Tela 统一命名空间下的 logger。"""
    return logging.getLogger(LOGGER_NAME + (f".{name}" if name else ""))


def _level_from_env():
    raw = os.environ.get("TELA_LOG_LEVEL", "INFO").strip().upper()
    lvl = getattr(logging, raw, None)
    return lvl if isinstance(lvl, int) else logging.INFO


def setup_logging():
    """初始化日志：主日志写 cache/logs/tela-studio.log，警告及以上另写 error.log。"""
    global _configured
    with _lock:
        if _configured:
            return get_logger()
        _configured = True
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        logger = logging.getLogger(LOGGER_NAME)
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
        formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
        level = _level_from_env()
        try:
            main_handler = RotatingFileHandler(
                LOG_DIR / "tela-studio.log", maxBytes=5 * 1024 * 1024,
                backupCount=5, encoding="utf-8",
            )
            main_handler.setLevel(level)
            main_handler.setFormatter(formatter)
            logger.addHandler(main_handler)
        except OSError:
            pass
        try:
            error_handler = RotatingFileHandler(
                LOG_DIR / "error.log", maxBytes=3 * 1024 * 1024,
                backupCount=5, encoding="utf-8",
            )
            error_handler.setLevel(logging.WARNING)
            error_handler.setFormatter(formatter)
            logger.addHandler(error_handler)
        except OSError:
            pass
        if sys.stderr is not None:
            try:
                stream_handler = logging.StreamHandler(sys.stderr)
                stream_handler.setLevel(level)
                stream_handler.setFormatter(formatter)
                logger.addHandler(stream_handler)
            except Exception:
                pass
        return logger


def install_excepthooks():
    """记录主线程与子线程未捕获异常（含完整 traceback）。"""
    log = get_logger("uncaught")

    def _print_stderr(exc_type, exc, tb):
        try:
            if sys.__stderr__ is not None:
                traceback.print_exception(exc_type, exc, tb, file=sys.__stderr__)
        except Exception:
            pass

    def _sys_hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            _print_stderr(exc_type, exc, tb)
            return
        try:
            log.critical("进程未捕获异常: %s: %s", exc_type.__name__, exc,
                         exc_info=(exc_type, exc, tb))
        except Exception:
            pass
        _print_stderr(exc_type, exc, tb)

    sys.excepthook = _sys_hook

    def _thread_hook(args):
        if args.exc_type is SystemExit:
            return
        try:
            log.critical("线程未捕获异常 [%s]: %s: %s",
                         getattr(args.thread, "name", "?"),
                         args.exc_type.__name__, args.exc_value,
                         exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        except Exception:
            pass

    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_hook
