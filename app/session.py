"""The list, kept on disk while the app is open, so a crash or a power cut never loses it.

The window writes list.json a moment after the list changes and removes it when it closes normally. If the
file is there when the app starts, the last session ended unexpectedly and its list comes back.
"""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

VERSION = 1
STATUSES = ("Waiting", "Done", "Error", "Skipped", "Canceled")
_TEXT_KEYS = ("disp", "kind", "size", "status", "detail", "output")


def save(path: Path, items: list[dict]) -> bool:
    """Write the list safely: to a temporary file that is flushed to disk, then swapped in."""
    rows = [{"path": str(i["path"]), "root": None if i.get("root") is None else str(i["root"]),
             **{k: str(i.get(k, "")) for k in _TEXT_KEYS}} for i in items]
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": VERSION, "items": rows}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except (OSError, TypeError, ValueError):
        return False


def load(path: Path) -> tuple[list[dict], int]:
    """(items, missing): the list a session left behind, and how many of its pictures are no longer on disk.

    Every entry is checked: a damaged entry is dropped, a picture that was being converted is Waiting again,
    and a converted picture keeps its result."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data["items"] if isinstance(data, dict) and isinstance(data.get("items"), list) else []
    except (OSError, ValueError, KeyError):
        return [], 0
    items, missing = [], 0
    for r in rows:
        if not (isinstance(r, dict) and isinstance(r.get("path"), str) and r["path"]):
            continue
        p = Path(r["path"])
        if not p.is_file():
            missing += 1
            continue
        root = r.get("root")
        item = {"path": p, "root": Path(root) if isinstance(root, str) and root else None}
        for k in _TEXT_KEYS:
            item[k] = r.get(k) if isinstance(r.get(k), str) else ""
        item["disp"] = item["disp"] or p.name
        if item["status"] not in STATUSES:
            item["status"], item["detail"] = "Waiting", ""   # "Converting" when the session ended
        if not item["size"]:
            item["size"] = "..."
        items.append(item)
    return items, missing


def discard(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()
