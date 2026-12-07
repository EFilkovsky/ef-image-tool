"""One window for EF Image Tool, however many copies Explorer starts.

Uses only the standard library, so a second copy started from the right-click menu can pass its files
to the first copy within a fraction of a second, before it loads Qt, numpy, rawpy or the HEIC codec.

How it stays safe:
- On Windows the first copy creates the named pipe with FILE_FLAG_FIRST_PIPE_INSTANCE (Python's
  multiprocessing does this), so a second copy can never become a second "first copy".
- A random key in the person's own app-data folder must be known to send anything (HMAC handshake),
  so other programs and other users cannot push paths into the app.
- Messages are JSON, at most 1 MB and 10,000 paths. Nothing is unpickled.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import threading
import time
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
from pathlib import Path

APP_NAME = "EF Image Tool"
MAX_MESSAGE = 1_000_000
MAX_PATHS = 10_000


def _state_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "state")
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def _session_id() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes
    sid = ctypes.c_ulong(0)
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid))
    return sid.value


def address() -> tuple[str, str]:
    """(address, family) for this Windows user and sign-in session."""
    who = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME') or os.environ.get('USER') or 'user'}"
    tag = hashlib.sha256(f"{who}|{_session_id()}".encode()).hexdigest()[:16]
    if sys.platform == "win32":
        return rf"\\.\pipe\EFImageTool-{tag}", "AF_PIPE"
    return str(_state_dir() / f"instance-{tag}.sock"), "AF_UNIX"


def authkey() -> bytes:
    """The per-user key. The first copy ever started creates it; every other copy reads it."""
    f = _state_dir() / "instance.key"
    for _ in range(100):
        try:
            with open(f, "xb") as fh:
                key = secrets.token_bytes(32)
                fh.write(key)
                return key
        except FileExistsError:
            key = f.read_bytes()
            if len(key) == 32:
                return key
            time.sleep(0.02)  # another copy is writing it at this moment
    raise OSError("The single-instance key could not be read.")


def allow_foreground():
    """Let the first copy bring its window to the front when this copy hands over (Windows only)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY


def send(paths, addr, family, key) -> bool:
    """Hand paths to the running copy. True if it took them."""
    try:
        with Client(addr, family=family, authkey=key) as conn:
            conn.send_bytes(json.dumps({"paths": [str(p) for p in paths][:MAX_PATHS]}).encode("utf-8"))
        return True
    except (OSError, EOFError, AuthenticationError):
        return False


class Primary:
    """The listener of the first copy. on_paths(list[str]) is called from a background thread."""

    def __init__(self, listener: Listener):
        self.listener = listener
        self.on_paths = None
        self._thread = threading.Thread(target=self._serve, name="instance-listener", daemon=True)

    def start(self, on_paths):
        self.on_paths = on_paths
        self._thread.start()

    def _serve(self):
        while True:
            try:
                conn = self.listener.accept()   # also checks the key; a wrong key raises here
            except (AuthenticationError, EOFError, ConnectionError):
                continue
            except OSError:
                return  # listener closed at shutdown
            try:
                with conn:
                    msg = json.loads(conn.recv_bytes(MAX_MESSAGE).decode("utf-8"))
                paths = msg.get("paths", []) if isinstance(msg, dict) else []
                paths = [p for p in paths[:MAX_PATHS] if isinstance(p, str) and os.path.isabs(p)]
            except (OSError, EOFError, ValueError):
                continue
            if self.on_paths is not None:
                self.on_paths(paths)

    def close(self):
        try:
            self.listener.close()
        except OSError:
            pass


def _listen(addr, family, key):
    try:
        return Listener(addr, family=family, authkey=key)
    except OSError:
        return None


def hand_off_or_become_primary(paths, wait_seconds: float = 5.0):
    """Return ("handed_off", None), ("primary", Primary) or ("alone", None).

    If another copy is starting at this very moment (Explorer starts one copy per selected file), its
    listener may not be up yet: keep trying for a few seconds instead of opening a second window.
    """
    key = authkey()
    addr, family = address()
    allow_foreground()
    if send(paths, addr, family, key):
        return "handed_off", None
    listener = _listen(addr, family, key)
    if listener is None and family == "AF_UNIX" and not send(paths, addr, family, key):
        # a crashed copy left its socket file behind; nobody answers on it
        try:
            os.unlink(addr)
        except OSError:
            pass
        listener = _listen(addr, family, key)
    if listener is not None:
        return "primary", Primary(listener)
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(0.15)
        if send(paths, addr, family, key):
            return "handed_off", None
    return "alone", None
