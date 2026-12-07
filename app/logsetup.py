"""Logging for EF Image Tool.

The Windows build has no console, so anything printed is lost. This writes one rotating log file the
person can find (About > Open log folder) and send, and hooks every place an error could otherwise
disappear: the main thread, other threads, Qt slots (PySide6 reports those through sys.excepthook),
"unraisable" errors and warnings.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import platform
import sys
import threading
from pathlib import Path

LOG_NAME = "ef-image-tool.log"


def log_dir(app_name: str) -> Path:
    """%LOCALAPPDATA%\\<app>\\logs on Windows (logs are machine-local, not roaming)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "state")
    return Path(base) / app_name / "logs"


def setup_logging(app_name: str, version: str) -> Path | None:
    log = logging.getLogger("ef")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    path = None
    try:
        folder = log_dir(app_name)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / LOG_NAME
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=5,
                                                       encoding="utf-8", delay=True)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"))
        root.addHandler(handler)
    except OSError:
        path = None  # no writable log folder: the app still runs
    if sys.stderr is not None:  # running from source: also show messages in the console
        root.addHandler(logging.StreamHandler())

    def excepthook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        log.critical("Unhandled error", exc_info=(exc_type, exc, tb))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread else "?"
        log.critical("Unhandled error in thread %s", name,
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    def unraisable_hook(u):
        log.error("Unraisable error: %s %r", u.err_msg or "", u.object,
                  exc_info=(u.exc_type, u.exc_value, u.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_hook
    sys.unraisablehook = unraisable_hook
    logging.captureWarnings(True)
    log.info("Starting %s %s on %s, Python %s", app_name, version, platform.platform(),
             platform.python_version())
    return path


def install_qt_message_handler():
    """Send Qt's own warnings (style sheet errors, plugin problems) to the log too."""
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    qt_log = logging.getLogger("ef.qt")
    levels = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}

    def handler(mode, _context, message):
        qt_log.log(levels.get(mode, logging.WARNING), "%s", message)

    qInstallMessageHandler(handler)
