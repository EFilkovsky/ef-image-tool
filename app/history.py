"""Undo and redo for the list. Each change keeps a copy of the list as it was before the change."""
from __future__ import annotations


class History:
    """Undo puts back the list kept before the last change and keeps the current list for Redo.
    A new change clears Redo. At most `limit` changes are kept."""

    def __init__(self, limit: int = 50):
        self.limit = limit
        self._undo: list[tuple[str, list]] = []
        self._redo: list[tuple[str, list]] = []

    def push(self, label: str, before: list) -> None:
        """Record a change. label says what the change did, for example "remove 3 files"."""
        self._undo.append((label, before))
        del self._undo[:-self.limit]
        self._redo.clear()

    def undo(self, current: list) -> list | None:
        """The list to show after Undo, or None when there is nothing to undo."""
        if not self._undo:
            return None
        label, before = self._undo.pop()
        self._redo.append((label, current))
        return before

    def redo(self, current: list) -> list | None:
        """The list to show after Redo, or None when there is nothing to redo."""
        if not self._redo:
            return None
        label, after = self._redo.pop()
        self._undo.append((label, current))
        return after

    @property
    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    @property
    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
