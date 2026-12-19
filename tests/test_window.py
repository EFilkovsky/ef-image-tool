"""The window's 1.0.3 behavior, checked offscreen: menus and shortcuts, Undo and Redo, Find, sorting, copy and
paste, the settings panel, crash recovery, CSV, the output folder note, disabled-button reasons and updates."""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import history  # noqa: E402
import main  # noqa: E402
import session  # noqa: E402
import updates  # noqa: E402
from version import APP_VERSION  # noqa: E402


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    """A window whose settings, backup and list files live in a temporary folder."""
    monkeypatch.setattr(main, "CONFIG_FILE", tmp_path / "cfg" / "settings.json")
    monkeypatch.setattr(main, "CONFIG_BACKUP", tmp_path / "cfg" / "settings.bak.json")
    monkeypatch.setattr(main, "SESSION_FILE", tmp_path / "local" / "list.json")
    (tmp_path / "cfg").mkdir()
    told = []
    monkeypatch.setattr(main, "tell", lambda _parent, title, text: told.append((title, text)))
    w = main.MainWindow()
    w.told = told
    w.resize(1240, 800)
    w.show()
    app.processEvents()
    yield w
    w._closing = False
    w.close()
    w.deleteLater()
    app.processEvents()


def wait_for(app, cond, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def pictures(folder: Path, *names) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for n in names:
        p = folder / n
        p.write_bytes(b"not really a picture")
        out.append(p)
    return out


def add(app, w, paths):
    w.add_paths([str(p) for p in paths])
    wait_for(app, lambda: w.scanner is None)


def names(w):
    return [i["path"].name for i in w.items]


def test_menu_bar_follows_windows_conventions(win):
    assert [a.text() for a in win.menuBar().actions()] == ["&File", "&Edit", "&View", "&Presets", "&Help"]
    keys = {k: [s.toString() for s in a.shortcuts()] for k, a in win.acts.items()}
    assert keys["add_files"] == ["Ctrl+O"] and keys["add_folder"] == ["Ctrl+Shift+O"]
    assert keys["convert"][0] == "Ctrl+Enter"
    assert keys["undo"] == ["Ctrl+Z"] and keys["redo"][0] == "Ctrl+Y"
    assert (keys["cut"], keys["copy"], keys["paste"]) == (["Ctrl+X"], ["Ctrl+C"], ["Ctrl+V"])
    assert keys["select_all"] == ["Ctrl+A"] and keys["find"] == ["Ctrl+F"] and keys["remove"] == ["Del"]
    assert keys["settings"] == ["Ctrl+,"] and keys["full"] == ["F11"] and keys["help"] == ["F1"]
    assert keys["bigger"][0] == "Ctrl+=" and keys["smaller"] == ["Ctrl+-"] and keys["normal_text"] == ["Ctrl+0"]
    assert win.acts["exit"].text().endswith("\tAlt+F4")
    text = win.shortcut_text()
    for line in ("Ctrl+O\tAdd files...", "Ctrl+Z\tUndo", "F11\tFull screen", "Ctrl+W\tClose the window"):
        assert line in text


def test_disabled_buttons_say_why(win):
    assert not win.btn_clear.isEnabled() and win.btn_clear.toolTip() == "The list is already empty."
    assert not win.btn_start.isEnabled() and win.btn_start.toolTip() == "Add pictures first."
    assert win.btn_cancel.toolTip() == "Nothing is being converted now."
    assert "Convert pictures first" in win.btn_open_out.toolTip()
    assert not win.acts["undo"].isEnabled() and win.acts["undo"].toolTip() == "Nothing to undo."
    win.o_beside.setChecked(True)
    assert not win.out_edit.isEnabled() and win.out_edit.toolTip() == "Pick In this folder to use this."
    win.strip.setChecked(True)
    assert win.keep_gps.toolTip() == "Off because Remove all photo details is ticked."


def test_undo_and_redo_cover_add_remove_and_clear(app, win, tmp_path):
    files = pictures(tmp_path / "pics", "beach.jpg", "city.jpg", "forest.png")
    add(app, win, files)
    assert names(win) == ["beach.jpg", "city.jpg", "forest.png"]
    assert win.acts["undo"].text() == "&Undo add 3 files"
    win._remove_rows([1])
    assert names(win) == ["beach.jpg", "forest.png"]
    win.undo()
    assert names(win) == ["beach.jpg", "city.jpg", "forest.png"]
    win.redo()
    assert names(win) == ["beach.jpg", "forest.png"]
    win._clear()
    assert win.items == [] and win.table.rowCount() == 0
    win.undo()
    assert names(win) == ["beach.jpg", "forest.png"] and win.table.rowCount() == 2
    win.undo()
    win.undo()
    assert win.items == []
    assert not win.acts["undo"].isEnabled()


def test_undo_keeps_each_pictures_latest_result(app, win, tmp_path):
    files = pictures(tmp_path / "pics", "a.jpg", "b.jpg")
    add(app, win, files)
    win._remove_rows([1])
    win.items[0].update(status="Done", detail="done", output=str(files[0]))   # as a batch would leave it
    win.undo()
    assert [(i["path"].name, i["status"]) for i in win.items] == [("a.jpg", "Done"), ("b.jpg", "Waiting")]


def test_find_shows_matches_and_esc_clears(app, win, tmp_path):
    add(app, win, pictures(tmp_path / "pics", "beach.jpg", "city.jpg", "beach-2.png"))
    win.find_edit.setText("beach")
    win._apply_filter()
    shown = [r for r in range(3) if not win.table.isRowHidden(r)]
    assert [win.items[r]["path"].name for r in shown] == ["beach.jpg", "beach-2.png"]
    assert "2 SHOWN" in win.queue_head.text()
    win._select_all()
    assert win._selected_rows() == shown                 # hidden rows are never acted on
    win.find_edit.setText("png beach")                    # every word must match, in name, type or status
    win._apply_filter()
    assert [r for r in range(3) if not win.table.isRowHidden(r)] == [2]
    win.find_edit.setText("lighthouse")
    win._apply_filter()
    assert win.table.isHidden() and "Nothing in the list matches" in win.empty_lbl.text()
    win._escape()
    assert win.find_edit.text() == "" and not any(win.table.isRowHidden(r) for r in range(3))


def test_copy_cut_and_paste_round_trip(app, win, tmp_path):
    files = pictures(tmp_path / "pics", "one.jpg", "two.jpg")
    add(app, win, files)
    win.table.selectRow(1)
    assert win.copy_rows() == 1
    assert QApplication.clipboard().text() == str(files[1])
    win.cut_rows()
    assert names(win) == ["one.jpg"]
    win.paste_files()
    wait_for(app, lambda: win.scanner is None)
    assert names(win) == ["one.jpg", "two.jpg"]
    QApplication.clipboard().setText("nothing useful")
    win.paste_files()
    assert names(win) == ["one.jpg", "two.jpg"]


def test_sorting_by_name_is_natural_and_reverses(app, win, tmp_path):
    add(app, win, pictures(tmp_path / "pics", "IMG_10.jpg", "IMG_2.jpg", "IMG_1.jpg"))
    win._sort_by(0)
    assert names(win) == ["IMG_1.jpg", "IMG_2.jpg", "IMG_10.jpg"]
    assert win.table.item(0, 0).text() == "IMG_1.jpg"
    win._sort_by(0)
    assert names(win) == ["IMG_10.jpg", "IMG_2.jpg", "IMG_1.jpg"]
    assert win.table.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder


def test_drag_out_gives_the_new_picture_when_there_is_one(app, win, tmp_path):
    files = pictures(tmp_path / "pics", "a.heic", "b.heic")
    new = pictures(tmp_path / "out", "a.jpg")[0]
    add(app, win, files)
    win.items[0].update(status="Done", output=str(new))
    win.table.selectAll()
    assert win.drag_paths() == [new, files[1]]


def test_settings_panel_hides_and_convert_moves_under_the_list(app, win):
    win._show_panel(False)
    app.processEvents()
    assert win.split.sizes()[1] == 0 and win.btn_start2.isVisibleTo(win)
    assert not win.acts["panel"].isChecked()
    win._show_panel(True)
    app.processEvents()
    assert win.split.sizes()[1] > 0 and not win.btn_start2.isVisibleTo(win)
    # a double-click gives back the same usual widths wherever the bar was (never below the panel's minimum)
    win.split.setSizes([900, 300])
    win._reset_split()
    first = win.split.sizes()
    win.split.setSizes([300, 900])
    win._reset_split()
    assert win.split.sizes() == first and first[1] > 0


def test_list_comes_back_after_a_crash(app, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "CONFIG_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(main, "CONFIG_BACKUP", tmp_path / "settings.bak.json")
    monkeypatch.setattr(main, "SESSION_FILE", tmp_path / "local" / "list.json")
    files = pictures(tmp_path / "pics", "kept.jpg", "done.jpg")
    items = [main.MainWindow._new_item(f, None) for f in files]
    items[1].update(status="Done", detail="1 × 1 → x", output=str(files[1]))
    gone = main.MainWindow._new_item(tmp_path / "pics" / "deleted.jpg", None)
    assert session.save(main.SESSION_FILE, [*items, gone])
    w = main.MainWindow()
    try:
        assert [(i["path"].name, i["status"]) for i in w.items] == [("kept.jpg", "Waiting"), ("done.jpg", "Done")]
        assert "did not close normally" in w.status_lbl.text() and "1 picture from it is no longer" in \
            w.status_lbl.text()
        w.undo()                          # Edit > Undo starts with an empty list instead
        assert w.items == []
    finally:
        w.close()
        w.deleteLater()
    assert not main.SESSION_FILE.exists()     # a normal close leaves nothing to bring back


def test_list_is_kept_on_disk_while_the_app_is_open(app, win, tmp_path):
    add(app, win, pictures(tmp_path / "pics", "a.jpg"))
    wait_for(app, lambda: main.SESSION_FILE.exists())
    assert json.loads(main.SESSION_FILE.read_text(encoding="utf-8"))["items"][0]["path"].endswith("a.jpg")


def test_csv_opens_in_excel_and_never_runs_formulas(tmp_path):
    item = main.MainWindow._new_item(tmp_path / "=HYPERLINK(1).jpg", None)
    item.update(size="4,032 × 3,024", status="Done", output="C:/out/x.jpg")
    out = tmp_path / "list.csv"
    main.write_csv(out, [item])
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    assert rows[0] == ["File", "Folder", "Type", "Size", "Status", "Details", "New file"]
    assert rows[1][0] == "'=HYPERLINK(1).jpg" and rows[1][3] == "4,032 × 3,024" and rows[1][4] == "Done"


def test_output_folder_is_checked_while_typing(win, tmp_path):
    win.o_folder.setChecked(True)
    win.out_edit.setText("Converted")
    win._check_out_folder()
    assert win.out_folder_note()[1] and "full folder path" in win.out_note.text()
    assert win.out_edit.text() == "Converted"             # never cleared
    win.out_edit.setText(str(tmp_path / "new"))
    assert win.out_folder_note() == ("This folder is not there yet. EF Image Tool makes it when you convert.", False)
    f = tmp_path / "a-file.txt"
    f.write_text("x")
    win.out_edit.setText(str(f))
    assert win.out_folder_note()[1]
    win.out_edit.setText(str(tmp_path))
    assert win.out_folder_note() == ("", False)


def test_space_saved_wording():
    assert main.MainWindow.saved_text(1000, 400).endswith("less space (60% smaller).")
    assert "more space than the originals" in main.MainWindow.saved_text(400, 1000)
    assert main.MainWindow.saved_text(0, 10) == "" and main.MainWindow.saved_text(10, 10) == ""


def test_recent_folders(app, win, tmp_path):
    folder = tmp_path / "Scranton trip"
    add(app, win, pictures(folder, "a.jpg"))
    assert win.cfg["recent"][0] == str(folder)
    win._fill_recent()
    assert win.recent_menu.actions()[0].toolTip() == str(folder)
    win._clear_recent()
    assert win.cfg["recent"] == []


def test_update_bar_shows_a_newer_version_only(win):
    newer = updates.Release("99.0.0", "https://github.com/EFilkovsky/ef-image-tool/releases/tag/v99.0.0", "")
    win._on_update_result(updates.Release(APP_VERSION, newer.page, ""), "", False)
    assert not win.update_wrap.isVisibleTo(win)
    win._on_update_result(newer, "", False)
    assert win.update_wrap.isVisibleTo(win) and "99.0.0 is out" in win.update_lbl.text()
    win._on_update_result(None, "offline", True)
    assert win.told[-1][0] == "Could not check for updates"


def test_dialogs_build(win):
    d = main.ShortcutsDialog(win)
    assert "Ctrl+F\tFind in list" in d.findChild(main.QPlainTextEdit).toPlainText()
    d.deleteLater()
    r = main.ReportDialog(win)
    assert r.details.toPlainText().startswith(f"EF Image Tool {APP_VERSION}")
    r._copy()
    assert QApplication.clipboard().text().startswith("EF Image Tool") and r.copy_btn.text() == "Copied"
    r.deleteLater()


def test_report_never_carries_picture_or_folder_names(app, win, tmp_path):
    """DEC-107 item 1: the report has counts and kinds of errors only, never a picture or folder name."""
    folder = tmp_path / "Fotografías de la playa en Bryansk 2026 - ñandú, niños y mar"
    add(app, win, pictures(folder, "niño-día junto al río (copia) 2026.jpg"))
    shown = win.items[0]["disp"]
    win.items[0].update(status="Error",
                        detail=f"could not open C:\\Users\\Zoë Testová\\Pictures\\{folder.name}\\{shown}")
    text = win.diagnostics()
    assert "Errors by file type: JPG 1" in text and "Error kinds, with counts" in text
    assert "  1 x could not open <path removed>" in text
    for secret in ("Bryansk", "ñandú", "niño-día", "playa", "Fotografías", "copia"):
        assert secret not in text, secret


def test_text_size_follows_windows_until_picked(monkeypatch):
    monkeypatch.setattr(main.theme, "system_text_size", lambda: "large")
    assert (main.clean_config({})["text_size"], main.clean_config({})["text_size_auto"]) == ("large", True)
    picked = main.clean_config({"text_size": "small", "text_size_auto": False})
    assert (picked["text_size"], picked["text_size_auto"]) == ("small", False)
    assert main.clean_config({"text_size": "normal"})["text_size"] == "normal"   # 1.0.2 settings keep theirs
    assert main.clean_config({"text_size": "normal", "text_size_auto": True})["text_size"] == "large"


# ---------------------------------------------------------------- modules
def test_history_limits_and_clears_redo():
    h = history.History(limit=2)
    h.push("a", [1])
    h.push("b", [2])
    h.push("c", [3])
    assert h.undo([4]) == [3] and h.undo([3]) == [2] and h.undo([2]) is None
    assert h.redo([2]) == [3]
    h.push("d", [9])
    assert h.redo_label == "" and h.undo_label == "d"


def test_session_round_trip(tmp_path):
    f = pictures(tmp_path, "a.jpg")[0]
    item = {"path": f, "root": None, "disp": "a.jpg", "kind": "JPG", "size": "", "status": "Converting",
            "detail": "", "output": ""}
    assert session.save(tmp_path / "list.json", [item])
    items, missing = session.load(tmp_path / "list.json")
    assert missing == 0 and items[0]["status"] == "Waiting" and items[0]["size"] == "..."
    (tmp_path / "bad.json").write_text("{not json")
    assert session.load(tmp_path / "bad.json") == ([], 0)
    assert session.load(tmp_path / "none.json") == ([], 0)


class _Answer:
    def __init__(self, data):
        self.data = json.dumps(data).encode()

    def read(self, _n):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_update_check_reads_githubs_answer():
    assert updates.is_newer("1.0.10", "1.0.9") and not updates.is_newer("1.0.3", "1.0.3")
    assert updates.is_newer("v1.1", "1.0.9") and not updates.is_newer("", "1.0.0")
    seen = {}

    def opener(req, timeout):
        seen["ua"], seen["url"] = req.get_header("User-agent"), req.full_url
        return _Answer({"tag_name": "v1.0.4",
                        "html_url": "https://github.com/EFilkovsky/ef-image-tool/releases/tag/v1.0.4",
                        "assets": [{"name": "EF-Image-Tool-1.0.4-portable.zip", "browser_download_url": "x"},
                                   {"name": "EF-Image-Tool-Setup-1.0.4.exe", "browser_download_url":
                                    "https://github.com/EFilkovsky/ef-image-tool/releases/download/v1.0.4/"
                                    "EF-Image-Tool-Setup-1.0.4.exe"}]})
    rel = updates.latest("1.0.3", opener=opener)
    assert rel.version == "1.0.4" and rel.installer.endswith("EF-Image-Tool-Setup-1.0.4.exe")
    assert seen == {"ua": "EF-Image-Tool/1.0.3", "url": updates.LATEST_API}
    with pytest.raises(ValueError):
        updates.latest("1.0.3", opener=lambda req, timeout: _Answer({"message": "Not Found"}))
