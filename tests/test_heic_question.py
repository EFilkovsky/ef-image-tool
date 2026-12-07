"""The question the window asks after a batch in which HEIC photos failed for missing Windows add-ons."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main  # noqa: E402
import winheic  # noqa: E402


def test_heic_question_offers_both_store_pages_and_stays_open(monkeypatch):
    app = QApplication.instance() or QApplication([])
    opened = []
    monkeypatch.setattr(main, "QDesktopServices", SimpleNamespace(openUrl=lambda url: opened.append(url.toString())))
    dlg = main.HeicExtensionsDialog(None)
    buttons = {b.text(): b for b in dlg.findChildren(QPushButton)}
    assert set(buttons) == {"Get HEIF Image Extensions", "Get HEVC Video Extensions", "Cancel"}
    dlg.show()
    app.processEvents()
    buttons["Get HEIF Image Extensions"].click()
    buttons["Get HEVC Video Extensions"].click()
    assert opened == [winheic.HEIF_STORE_URL, winheic.HEVC_STORE_URL]
    assert dlg.isVisible()                       # both can be fetched before closing it
    buttons["Cancel"].click()
    assert not dlg.isVisible()
    dlg.deleteLater()
