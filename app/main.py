"""EF Image Tool - by Eyal Filkovsky (eyalf.com).

The window, the settings file, the worker threads and the self-test. Started by launcher.py, which first
hands the files to a copy that is already open.
"""
from __future__ import annotations

import contextlib
import csv
import json
import logging
import os
import platform
import re
import shutil
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QByteArray, QLocale, QMimeData, QObject, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QDrag, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSlider,
    QSpinBox, QSplitter, QSplitterHandle, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

import converter as cv
import donate
import history
import notify
import scrub
import session
import theme
import updates
import winheic
from logsetup import install_qt_message_handler, log_dir, setup_logging
from version import APP_VERSION

log = logging.getLogger("ef")

APP_NAME = "EF Image Tool"
APP_TAGLINE = "Convert and resize pictures"   # one line under the name, as the style sheet asks
SITE_URL = "https://www.eyalf.com/"
HELP_URL = "https://www.eyalf.com/efimagetool.html"
CONTACT_URL = "https://www.eyalf.com/#contact"
APP_USER_MODEL_ID = "Filkovsky.EFImageTool"     # the installer's shortcuts carry the same ID
SETTINGS_VERSION = 2
WINDOW_FIRST, WINDOW_MIN = (1240, 800), (980, 640)
RECENT_MAX = 8                 # folders under File > Recent folders
UPDATE_EVERY = 20 * 3600       # seconds between automatic update checks (about once a day)
SPLIT_DEFAULT = (135, 100)     # list : settings, the widths a double-click on the bar between them gives back


def resource(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


ASSETS = resource("assets")


def plural(n: int, word: str) -> str:
    return f"{n:,} {word if n == 1 else word + 's'}"


def config_dir() -> Path:
    """%APPDATA%\\EF Image Tool: settings roam with the person. Never next to the exe."""
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / APP_NAME
    with contextlib.suppress(OSError):
        p.mkdir(parents=True, exist_ok=True)
    return p


CONFIG_FILE = config_dir() / "settings.json"
CONFIG_BACKUP = CONFIG_FILE.with_name("settings.bak.json")
# The list while the app is open (see session.py): machine-local, next to the logs.
SESSION_FILE = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "state")) / APP_NAME / "list.json"


# -------------------------------------------------------------- config store
def clean_config(cfg) -> dict:
    """Keep only well-formed values, so a hand-edited, older or newer settings.json can't stop the app."""
    if not isinstance(cfg, dict):
        cfg = {}
    look = cfg.get("theme")
    if cfg.get("version") is None and look == "dark":
        look = "eyal"   # 1.0.1's dark look is closest to Eyal's Theme; the new "dark" is the plain graphite one
    # Until the person picks a text size, the app follows Windows' own Text size setting.
    auto_size = cfg.get("text_size") is None or cfg.get("text_size_auto") is True
    out = {"version": SETTINGS_VERSION,
           "theme": theme.normalize_look(look),
           "text_size": theme.system_text_size() if auto_size else theme.normalize_text_size(cfg.get("text_size")),
           "text_size_auto": auto_size,
           "row_spacing": theme.normalize_spacing(cfg.get("row_spacing")),
           "calm": cfg.get("calm") if isinstance(cfg.get("calm"), bool) else True,
           "check_updates": cfg.get("check_updates") if isinstance(cfg.get("check_updates"), bool) else True,
           "update_checked": cfg.get("update_checked") if isinstance(cfg.get("update_checked"), (int, float)) else 0,
           "recent": [p for p in cfg.get("recent", []) if isinstance(p, str) and p][:RECENT_MAX]
           if isinstance(cfg.get("recent"), list) else [],
           "last": cv.Settings.from_dict(cfg.get("last")).to_dict(),
           "presets": {}}
    if isinstance(cfg.get("presets"), dict):
        out["presets"] = {str(k)[:80]: cv.Settings.from_dict(v).to_dict()
                          for k, v in cfg["presets"].items() if isinstance(v, dict)}
    for key in ("last_dir", "window", "split"):
        if isinstance(cfg.get(key), str):
            out[key] = cfg[key]
    return out


def _read_json(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise ValueError("the file does not hold a JSON object")
    return data


def load_config() -> dict:
    """Settings from settings.json. A damaged file is kept aside as settings.broken-<time>.json and the
    last good copy (settings.bak.json) is used instead, so the app always starts."""
    try:
        return clean_config(_read_json(CONFIG_FILE))
    except FileNotFoundError:
        return clean_config({})
    except (OSError, ValueError) as e:
        log.warning("settings.json could not be read: %s", e)
        broken = CONFIG_FILE.with_name(time.strftime("settings.broken-%Y%m%d-%H%M%S.json"))
        with contextlib.suppress(OSError):
            CONFIG_FILE.replace(broken)
            log.warning("The damaged file was kept as %s", broken.name)
    try:
        return clean_config(_read_json(CONFIG_BACKUP))
    except (OSError, ValueError):
        return clean_config({})


def save_config(cfg: dict) -> bool:
    """Write settings.json safely: the new text goes to a temporary file that is flushed to disk and then
    swapped in, so a crash or power cut can never leave a half-written file. The previous good file is
    kept as settings.bak.json."""
    tmp = CONFIG_FILE.with_name("settings.json.tmp")
    try:
        data = json.dumps(cfg, indent=2, ensure_ascii=False)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if CONFIG_FILE.exists():
            with contextlib.suppress(OSError):
                shutil.copy2(CONFIG_FILE, CONFIG_BACKUP)
        os.replace(tmp, CONFIG_FILE)
        return True
    except (OSError, TypeError, ValueError):
        log.exception("Settings could not be saved to %s", CONFIG_FILE)
        return False


def is_online_only(path) -> bool:
    """True for a OneDrive (or other cloud) file that is not on this PC yet: reading it downloads it."""
    try:
        attrs = os.stat(path).st_file_attributes  # Windows only
    except (AttributeError, OSError):
        return False
    # RECALL_ON_DATA_ACCESS, RECALL_ON_OPEN, OFFLINE
    return bool(attrs & (0x400000 | 0x40000 | 0x1000))


# ------------------------------------------------------------ dialogs
def ask(parent, title: str, text: str, action: str, danger: bool = False) -> bool:
    """A question in the EF Tools form: the title asks it, one or two sentences say what happens, the
    primary button names the action and Cancel backs out. Returns True for the action."""
    box = QMessageBox(parent)
    box.setWindowTitle(APP_NAME)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)   # the words can be copied
    box.setText(title)
    box.setInformativeText(text)
    yes = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    yes.setObjectName("Danger" if danger else "Primary")
    no = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no if danger else yes)
    box.setEscapeButton(no)
    box.exec()
    ok = box.clickedButton() is yes
    box.deleteLater()
    return ok


def tell(parent, title: str, text: str):
    """A plain message with one Close button."""
    box = QMessageBox(parent)
    box.setWindowTitle(APP_NAME)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)   # the words can be copied
    box.setText(title)
    box.setInformativeText(text)
    box.addButton("Close", QMessageBox.ButtonRole.AcceptRole).setObjectName("Primary")
    box.exec()
    box.deleteLater()


class ConflictDialog(QDialog):
    """What to do when a picture's new name is already taken by a file on disk. The safe answer, Keep
    both, is the default: pressing Enter never replaces a file."""

    def __init__(self, parent, dest: Path, remaining: int):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(520)      # the sheet's dialog width
        self.choice = "skip"            # Esc or closing the dialog skips this picture
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)
        title = QLabel("Keep both files?")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        msg = QLabel(f"{dest.name} is already in {dest.parent}. EF Image Tool can save the new picture "
                     "with a number added, replace the old file, or skip this picture.")
        msg.setTextFormat(Qt.TextFormat.PlainText)   # file names are shown as they are, never as HTML
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg.setWordWrap(True)
        msg.setObjectName("Soft")
        lay.addWidget(msg)
        self.apply_all = QCheckBox(f"Do the same for the other {plural(remaining - 1, 'picture')} in this batch")
        self.apply_all.setVisible(remaining > 1)
        lay.addWidget(self.apply_all)
        row = QHBoxLayout()
        row.setSpacing(9)
        for label, key, name in (("Keep both", "rename", "Primary"), ("Skip", "skip", ""),
                                 ("Replace the old file", "overwrite", "Danger")):
            b = QPushButton(label)
            if name:
                b.setObjectName(name)
            b.setAutoDefault(key == "rename")
            b.setDefault(key == "rename")
            b.clicked.connect(lambda _=False, k=key: self._pick(k))
            row.addWidget(b)
            if key == "rename":
                self._keep = b
        row.addStretch(1)
        lay.addSpacing(11)
        lay.addLayout(row)

    def showEvent(self, e):
        super().showEvent(e)
        self._keep.setFocus(Qt.FocusReason.OtherFocusReason)

    def _pick(self, k):
        self.choice = k
        self.accept()


class HeicExtensionsDialog(QDialog):
    """Asked once after a batch in which HEIC photos failed because Windows lacks its HEIF or HEVC extension.
    Each Get button opens that add-on's Microsoft Store page and leaves the question open, so both can be
    fetched; Cancel closes it."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(520)      # the sheet's dialog width
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)
        title = QLabel("Install the HEIC extensions?")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        msg = QLabel("Windows needs HEIF Image Extensions and HEVC Video Extensions to open iPhone photos. "
                     "Install them from the Microsoft Store, then convert these photos again.")
        msg.setWordWrap(True)
        msg.setObjectName("Soft")
        lay.addWidget(msg)
        row = QHBoxLayout()
        row.setSpacing(9)
        # One accent button, as the style sheet asks: HEIF first, since Windows reads the photo with it
        for label, url, name in (("Get HEIF Image Extensions", winheic.HEIF_STORE_URL, "Primary"),
                                 ("Get HEVC Video Extensions", winheic.HEVC_STORE_URL, "")):
            b = QPushButton(label)
            if name:
                b.setObjectName(name)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(b)
        cancel = QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        row.addStretch(1)
        lay.addSpacing(11)
        lay.addLayout(row)


class SettingsDialog(QDialog):
    """Look, text size and row spacing. A press changes the app at once; there is no Save button."""

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(520)      # the sheet's dialog width
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(6)
        title = QLabel("Settings")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        cfg = window.cfg
        self._group(lay, "Look", "Pick the colors for the app.",
                    [("Eyal's Theme", "eyal"), ("Light", "light"), ("Dark", "dark")],
                    cfg["theme"], window.set_look)
        self._group(lay, "Text size", "Ctrl and + or - also change it.",
                    [("Small", "small"), ("Normal", "normal"), ("Large", "large"), ("Extra large", "extra_large")],
                    cfg["text_size"], window.set_text_size)
        self._group(lay, "Row spacing", "How much room the rows of the list have.",
                    [("Snug", "snug"), ("Comfortable", "comfortable"), ("Roomy", "roomy")],
                    cfg["row_spacing"], window.set_row_spacing)
        lay.addSpacing(10)
        calm = QCheckBox("Calm animations (turn off movement)")
        calm.setChecked(cfg["calm"])
        calm.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        calm.toggled.connect(window.set_calm)
        lay.addWidget(calm)
        hint = QLabel("Menus and lists open in place, with no slide or fade. It changes right away.")
        hint.setObjectName("Hint")
        lay.addWidget(hint)
        lab = theme.SpacedLabel("UPDATES", 0.1)
        lab.setObjectName("SectionLabel")
        lay.addSpacing(10)
        lay.addWidget(lab)
        upd = QCheckBox("Check for a newer version once a day")
        upd.setChecked(cfg["check_updates"])
        upd.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        upd.toggled.connect(window.set_check_updates)
        lay.addWidget(upd)
        hint = QLabel("EF Image Tool asks GitHub for the number of the latest version. Nothing about you or your "
                      "pictures is sent. You can also check any time with Help > Check for updates.")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        close = QPushButton("Close")
        close.setObjectName("Primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        self._close = close
        row = QHBoxLayout()
        row.addWidget(close)
        row.addStretch(1)
        lay.addSpacing(11)
        lay.addLayout(row)

    def showEvent(self, e):
        super().showEvent(e)
        self._close.setFocus(Qt.FocusReason.OtherFocusReason)

    def _group(self, lay, title, hint, options, current, apply):
        lab = theme.SpacedLabel(title.upper(), 0.1)
        lab.setObjectName("SectionLabel")
        lay.addSpacing(10)
        lay.addWidget(lab)
        h = QLabel(hint)
        h.setObjectName("Hint")
        lay.addWidget(h)
        row = QHBoxLayout()
        row.setSpacing(5)
        group = QButtonGroup(self)
        for label, key in options:
            b = QPushButton(label)
            b.setObjectName("Chip")
            b.setCheckable(True)
            b.setChecked(key == current)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _=False, k=key: apply(k))
            group.addButton(b)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)


class ShortcutsDialog(QDialog):
    """Help > Keyboard shortcuts: every shortcut of the menus, read from the menus themselves, so the list
    is always right. The text can be selected and copied."""

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(520)      # the sheet's dialog width
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)
        title = QLabel("Keyboard shortcuts")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        hint = QLabel("Alt and a menu's underlined letter open that menu. Tab and Shift+Tab move between controls.")
        hint.setObjectName("Soft")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setAccessibleName("Keyboard shortcuts")
        text.setPlainText(window.shortcut_text())
        text.setTabStopDistance(150)
        text.setMinimumHeight(360)
        lay.addWidget(text, 1)
        close = QPushButton("Close")
        close.setObjectName("Primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(close)
        row.addStretch(1)
        lay.addSpacing(11)
        lay.addLayout(row)


class ReportDialog(QDialog):
    """Help > Report a problem: the details that help find the cause, ready to copy into a message sent
    through the contact form on eyalf.com. Nothing is sent from the app."""

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self.setWindowTitle(APP_NAME)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)
        title = QLabel("Report a problem")
        title.setObjectName("DialogTitle")
        lay.addWidget(title)
        msg = QLabel("Tell Eyal what happened through the contact form on eyalf.com. Copy the details below and "
                     "paste them into your message: they help find the cause. They hold the app and Windows "
                     "versions and counts of errors. No file names, folder paths or user names are in them.")
        msg.setObjectName("Soft")
        msg.setWordWrap(True)
        lay.addWidget(msg)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Details for the report")
        self.details.setPlainText(window.diagnostics())
        self.details.setMinimumHeight(190)
        lay.addWidget(self.details, 1)
        row = QHBoxLayout()
        row.setSpacing(9)
        self.copy_btn = QPushButton("Copy details")
        self.copy_btn.setObjectName("Primary")
        self.copy_btn.setDefault(True)
        self.copy_btn.clicked.connect(self._copy)
        row.addWidget(self.copy_btn)
        form = QPushButton("Open the contact form")
        form.setToolTip(CONTACT_URL)
        form.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(CONTACT_URL)))
        row.addWidget(form)
        logs = QPushButton("Open log folder")
        logs.clicked.connect(window.open_log_folder)
        row.addWidget(logs)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        row.addStretch(1)
        lay.addSpacing(11)
        lay.addLayout(row)

    def _copy(self):
        QApplication.clipboard().setText(self.details.toPlainText())
        self.copy_btn.setText("Copied")


# -------------------------------------------------------------------- worker
class Worker(QObject):
    item_status = Signal(int, str, str, str)     # row, status, detail, new picture's path (when Done)
    progress = Signal(int, int, int, int)        # done, total, skipped, errors
    ask_conflict = Signal(str, int)              # dest path, remaining
    finished = Signal(int, int, int, bool, str)  # ok, skipped, errors, cancelled, folder to open

    HEAVY_BYTES = 40_000_000   # files this large, and every RAW file, are decoded one at a time

    def __init__(self, jobs, settings: cv.Settings, output_root: str = ""):
        super().__init__()
        self.jobs = jobs  # list of (row, src Path, root Path|None)
        self.s = settings
        self.output_root = output_root
        self.cancel = False
        self._conflict_lock = threading.Lock()
        self._answer = None
        self._answer_evt = threading.Event()
        self._sticky = None
        self._reserve_lock = threading.Lock()
        self._reserved = set()                                    # outputs this batch will write
        self._sources = {self._key(src) for _, src, _ in jobs}    # never written over
        self._heavy = threading.Semaphore(1)
        self._counts_lock = threading.Lock()
        self.done = self.skipped = self.errors = self.ok = 0
        self.first_dir = ""
        self.missing_heic = 0          # pictures that failed because Windows lacks its HEIC extensions
        self.bytes_in = self.bytes_out = 0    # sizes of the converted originals and of their new pictures

    @staticmethod
    def _key(p) -> str:
        return os.path.normcase(os.path.abspath(p))

    def _emit(self, signal, *args):
        with contextlib.suppress(RuntimeError):  # the window is already gone at shutdown
            signal.emit(*args)

    def provide_answer(self, choice, apply_all):
        if apply_all:
            self._sticky = choice
        self._answer = choice
        self._answer_evt.set()

    def _free_name(self, dest: Path) -> Path:
        """dest with " (1)", " (2)" ... added: a name that is not on disk, not used by this batch and
        not one of its source files. Call with _reserve_lock held."""
        i = 1
        while True:
            cand = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
            k = self._key(cand)
            if not cand.exists() and k not in self._reserved and k not in self._sources:
                return cand
            i += 1

    def _resolve(self, dest: Path, remaining: int):
        """The final destination, or None to skip.

        - A name that is one of this batch's source files is never written: a number is added.
        - A name that another picture of this batch will use is never replaced: a number is added.
        - Only a file that was already on disk follows the chosen rule (ask, keep both, skip, replace).
        The lock makes the questions come one at a time when several workers hit a conflict.
        """
        with self._conflict_lock:
            key = self._key(dest)
            with self._reserve_lock:
                if key in self._sources or key in self._reserved:
                    dest = self._free_name(dest)
                    self._reserved.add(self._key(dest))
                    return dest
            if dest.exists():
                mode = self.s.conflict if self.s.conflict != "ask" else self._sticky
                if mode is None:
                    if self.cancel:
                        return None
                    self._answer_evt.clear()
                    self._emit(self.ask_conflict, str(dest), remaining)
                    self._answer_evt.wait()
                    mode = self._answer
                if mode == "skip" or self.cancel:
                    return None
                if mode == "rename":
                    with self._reserve_lock:
                        dest = self._free_name(dest)
            with self._reserve_lock:
                self._reserved.add(self._key(dest))
            return dest

    def _is_heavy(self, src: Path) -> bool:
        if cv.kind_of(src) == "RAW":
            return True
        try:
            return src.stat().st_size > self.HEAVY_BYTES
        except OSError:
            return False

    def _do(self, job, idx, total):
        row, src, root = job
        if self.cancel:
            return
        try:
            dest = self._resolve(cv.planned_destination(src, root, self.s), total - idx)
            if dest is None:
                self._emit(self.item_status, row, "Skipped", "A file with this name is already there.", "")
                with self._counts_lock:
                    self.skipped += 1
            elif not self.cancel:
                self._emit(self.item_status, row, "Converting", "", "")
                with self._heavy if self._is_heavy(src) else contextlib.nullcontext():
                    w, h, note = cv.convert_one(src, dest, self.s)
                self._emit(self.item_status, row, "Done", f"{w:,} × {h:,} → {dest}" + (f" {note}" if note else ""),
                           str(dest))
                try:
                    sizes = (src.stat().st_size, dest.stat().st_size)
                except OSError:
                    sizes = (0, 0)
                with self._counts_lock:
                    self.ok += 1
                    if sizes[0] and sizes[1]:
                        self.bytes_in += sizes[0]
                        self.bytes_out += sizes[1]
                    if not self.first_dir:
                        self.first_dir = str(dest.parent)
        except Exception as e:  # noqa: BLE001 - one bad file fails its own row, never the batch
            heic = isinstance(e, cv.MissingWindowsHeicCodecError)
            if heic:
                log.warning("Could not convert %s: %s", src, e)
            else:
                log.exception("Could not convert %s", src)
            self._emit(self.item_status, row, "Error", cv.friendly_error(e), "")
            with self._counts_lock:
                self.errors += 1
                self.missing_heic += heic
        finally:
            with self._counts_lock:
                self.done += 1
                self._emit(self.progress, self.done, total, self.skipped, self.errors)

    def run(self):
        total = len(self.jobs)
        workers = max(1, min(4, (os.cpu_count() or 2) - 1))
        try:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="convert") as ex:
                for f in [ex.submit(self._do, j, i, total) for i, j in enumerate(self.jobs)]:
                    f.result()
        except Exception:  # noqa: BLE001 - logged; the window is told the batch ended
            log.exception("The batch stopped unexpectedly")
        self._emit(self.finished, self.ok, self.skipped, self.errors, self.cancel,
                   self.output_root or self.first_dir)


class Prober(QObject):
    """Reads picture sizes for the list on a background thread."""
    sized = Signal(int, str)

    def __init__(self, items):
        super().__init__()
        self.items = items
        self.stop = False
        self.done = False

    def run(self):
        for row, path in self.items:
            if self.stop:
                return
            if is_online_only(path):
                self.sized.emit(row, "In the cloud")   # reading it now would download it
                continue
            s = cv.probe_size(path)
            self.sized.emit(row, f"{s[0]:,} × {s[1]:,}" if s else "?")


class Scanner(QObject):
    """Finds the pictures in dropped files and folders on a background thread, so a big folder or a slow
    network share never freezes the window. Results arrive in batches of up to 250."""
    found = Signal(list)    # [(Path, Path | None, key)]
    done = Signal(int)

    def __init__(self, paths, include_subfolders: bool, exclude: str | None):
        super().__init__()
        self.paths, self.include, self.exclude = paths, include_subfolders, exclude
        self.stop = False

    def run(self):
        batch, total = [], 0
        try:
            for f, root in cv.scan(self.paths, self.include, exclude=self.exclude):
                if self.stop:
                    break
                batch.append((f, root, os.path.normcase(os.path.realpath(f))))
                total += 1
                if len(batch) >= 250:
                    self.found.emit(batch)
                    batch = []
        except Exception:  # noqa: BLE001 - logged; whatever was found so far is kept
            log.exception("Looking for pictures failed")
        if batch:
            self.found.emit(batch)
        self.done.emit(total)


class PathBridge(QObject):
    """Carries file paths from the single-instance listener thread to the window's thread."""
    received = Signal(list)


# ------------------------------------------------------------------ widgets
class DropFrame(QFrame):
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("Drop")
        self.setAcceptDrops(True)

    def _hover(self, on):
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.source() is None:   # not rows dragged out of the list itself
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, _e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


class FileTable(QTableWidget):
    """The list. Selected rows can be dragged out to File Explorer, an email or another app: a converted
    row gives its new picture and any other row its original. Dragging out always copies; nothing moves."""

    def __init__(self, window):
        super().__init__(0, 4)
        self._window = window
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

    def startDrag(self, _actions):
        paths = self._window.drag_paths()
        if not paths:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)


class _SplitHandle(QSplitterHandle):
    def mouseDoubleClickEvent(self, _e):
        self.splitter().reset.emit()


class Splitter(QSplitter):
    """The bar between the list and the settings: drag it to share the room, drag it all the way right to
    hide the settings, double-click it to go back to the usual widths (as in EF Komanda)."""
    reset = Signal()

    def createHandle(self):
        h = _SplitHandle(self.orientation(), self)
        h.setToolTip("Drag to resize. Double-click to reset.")
        return h


class UpdateBridge(QObject):
    """Carries the answer of an update check from its thread to the window: (release or None, problem, manual)."""
    done = Signal(object, str, bool)


def card(title: str):
    """A card (glass fill, 1 px line, radius 8) with a section label."""
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(13, 11, 13, 11)
    lay.setSpacing(8)
    h = theme.SpacedLabel(title.upper(), 0.1)   # the sheet's section label: uppercase, 12 px, 600, 0.1em
    h.setObjectName("SectionLabel")
    lay.addWidget(h)
    return f, lay, h


# ------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    COLS = ("File", "Type", "Size", "Status")
    STATUS_DOT = {"Done": "ok", "Converting": "warn", "Error": "error"}
    QUIET_STATUS = ("Waiting", "Skipped", "Canceled")

    def __init__(self, primary=None):
        super().__init__()
        self.primary = primary
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource("assets/app.ico")))
        self.setMinimumSize(*WINDOW_MIN)
        self.setAcceptDrops(True)
        self.cfg = load_config()
        # The list: one dict per picture (see _new_item). Row r of the table always shows self.items[r].
        self.items = []
        self.keys = set()
        self.history = history.History()
        self.acts = {}
        self.thread = None
        self.worker = None
        self.scanner = None
        self._scan_before = None      # the list before the current add, for Undo
        self.pending_paths = []
        self.probe_threads = []
        self.last_out = ""
        self._closing = False
        self._incoming = []
        self._sort = (-1, Qt.SortOrder.AscendingOrder)
        self._release = None          # a newer version found by the update check
        self._update_busy = False
        self._was_maximized = False
        self._split_sizes = None
        self._incoming_timer = self._timer(300, self._flush_incoming)
        self._find_timer = self._timer(150, self._apply_filter)
        self._out_timer = self._timer(300, self._check_out_folder)
        self._session_timer = self._timer(1500, self._save_session)
        self._settings_timer = self._timer(2000, self._save_last_settings)
        self._updates = UpdateBridge()
        self._updates.done.connect(self._on_update_result)
        self._dots = {k: theme.status_dot(theme.colors(ASSETS, "eyal")[k]) for k in ("ok", "warn", "error")}
        self._build()
        self._build_menus()
        self._apply_settings(cv.Settings.from_dict(self.cfg.get("last")))
        self._watch_settings()
        self._refresh_presets()
        self.apply_look()
        self._restore_geometry()
        self._restore_session()
        self._update_buttons()
        # Nothing shows a focus ring until the person presses Tab (the backdrop takes focus, not Tab).
        self.backdrop.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.backdrop.setFocus()

    def _timer(self, ms: int, slot) -> QTimer:
        t = QTimer(self)
        t.setSingleShot(True)
        t.setInterval(ms)
        t.timeout.connect(slot)
        return t

    # ----------------------------------------------------------- layout
    def _build(self):
        self.backdrop = theme.Backdrop(ASSETS, self.cfg["theme"])
        self.setCentralWidget(self.backdrop)
        self.message = QLabel(self.backdrop)
        self.message.setObjectName("Message")
        self.message.hide()
        self._message_timer = self._timer(2600, self.message.hide)
        v = QVBoxLayout(self.backdrop)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # top bar: the EF mask mark, the app name over its tagline, then the window's own actions
        top = QWidget()
        top.setObjectName("TopBar")
        th = QHBoxLayout(top)
        th.setContentsMargins(16, 10, 16, 10)
        th.setSpacing(9)
        self.logo = QLabel()
        th.addWidget(self.logo)
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        t1 = QLabel(APP_NAME)
        t1.setObjectName("AppName")
        t2 = QLabel(APP_TAGLINE)
        t2.setObjectName("Tagline")
        tcol.addWidget(t1)
        tcol.addWidget(t2)
        th.addSpacing(10)
        th.addLayout(tcol)
        th.addStretch(1)
        for text, slot, tip in (("Settings...", self._open_settings, "Look, text size, row spacing, animations "
                                 "and updates (Ctrl+,)"),
                                ("About...", self._about, None),
                                ("Donate", self._donate, "Ways to give")):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if tip:
                b.setToolTip(tip)
            th.addWidget(b)
        v.addWidget(top)

        # a newer version: a quiet bar under the top bar, never a window that takes the focus
        self.update_wrap = QWidget()
        uw = QHBoxLayout(self.update_wrap)
        uw.setContentsMargins(20, 12, 20, 0)
        bar = QFrame()
        bar.setObjectName("UpdateBar")
        ub = QHBoxLayout(bar)
        ub.setContentsMargins(13, 8, 13, 8)
        ub.setSpacing(9)
        self.update_lbl = QLabel()
        self.update_lbl.setWordWrap(True)
        self.update_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ub.addWidget(self.update_lbl, 1)
        for text, slot, tip in (("Download", self._download_update,
                                 "Downloads the installer from GitHub. Run it to update; your settings stay."),
                                ("What's new", self._open_release_page, "Opens the new version's page on GitHub"),
                                ("Not now", self._hide_update_bar, "Hides this until EF Image Tool starts again")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            ub.addWidget(b)
        uw.addWidget(bar)
        self.update_wrap.hide()
        v.addWidget(self.update_wrap)

        body = QHBoxLayout()
        body.setContentsMargins(20, 16, 20, 16)
        v.addLayout(body, 1)

        # ---- left column
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(11)
        self._columns = [left]
        self.drop = DropFrame()
        self.drop.dropped.connect(self.add_paths)
        dl = QVBoxLayout(self.drop)
        dl.setContentsMargins(13, 14, 13, 14)
        lab = QLabel("Drop pictures or folders here")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lab.setObjectName("Soft")
        dl.addWidget(lab)
        dr = QHBoxLayout()
        dr.setSpacing(9)
        dr.addStretch(1)
        self.btn_add_files = QPushButton("Add files...")
        self.btn_add_files.setToolTip("Add pictures (Ctrl+O)")
        self.btn_add_files.clicked.connect(self._pick_files)
        dr.addWidget(self.btn_add_files)
        self.btn_add_folder = QPushButton("Add folder...")
        self.btn_add_folder.setToolTip("Add every picture in a folder (Ctrl+Shift+O)")
        self.btn_add_folder.clicked.connect(self._pick_folder)
        dr.addWidget(self.btn_add_folder)
        dr.addStretch(1)
        dl.addLayout(dr)
        cr = QHBoxLayout()
        cr.addStretch(1)
        self.chk_sub = QCheckBox("Include subfolders")
        cr.addWidget(self.chk_sub)
        cr.addStretch(1)
        dl.addLayout(cr)
        left.addWidget(self.drop)

        qp, ql, self.queue_head = card("Queue")
        ql.removeWidget(self.queue_head)
        head = QHBoxLayout()
        head.setSpacing(9)
        head.addWidget(self.queue_head, 1)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Find in the list")
        self.find_edit.setAccessibleName("Find in the list")
        self.find_edit.setToolTip("Shows only the pictures whose name, type or status has these words (Ctrl+F). "
                                  "Esc clears it.")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.setMaximumWidth(240)
        self.find_edit.textChanged.connect(lambda _t: self._find_timer.start())
        head.addWidget(self.find_edit)
        ql.insertLayout(0, head)
        self.table = FileTable(self)
        self.table.setAccessibleName("Pictures in the list")
        self.table.setHorizontalHeaderLabels([c.upper() for c in self.COLS])
        hh = self.table.horizontalHeader()
        # Fixed widths the person can drag. ResizeToContents re-measured every row on every change and
        # froze the window for seconds with a few thousand files.
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)   # widths: _fit_columns
        hh.setSectionsClickable(True)
        hh.setSortIndicatorShown(True)
        hh.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        hh.setToolTip("Click a column title to sort the list. Click it again to reverse the order.")
        hh.sectionClicked.connect(self._sort_by)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.activated.connect(lambda i: self._open_item(i.row()))   # double-click or Enter
        ql.addWidget(self.table, 1)
        self.empty_lbl = QLabel()
        self.empty_lbl.setObjectName("Empty")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        ql.addWidget(self.empty_lbl, 1)
        left.addWidget(qp, 1)

        sp = QFrame()
        sp.setObjectName("Card")
        sl = QVBoxLayout(sp)
        sl.setContentsMargins(13, 11, 13, 11)
        self.status_lbl = QLabel("Add pictures to get started.")
        self.status_lbl.setObjectName("Soft")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sl.addWidget(self.status_lbl)
        self.bar = QProgressBar()
        self.bar.setValue(0)
        self.bar.setAccessibleName("Progress")
        sl.addWidget(self.bar)
        srow = QHBoxLayout()
        srow.setSpacing(9)
        srow.addStretch(1)
        self.btn_open_out = QPushButton("Open output folder")
        self.btn_open_out.clicked.connect(self._open_out)
        self.btn_clear = QPushButton("Clear list")
        self.btn_clear.clicked.connect(self._clear)
        self.btn_cancel = QPushButton("Stop")
        self.btn_cancel.clicked.connect(self._cancel)
        # Convert also shows here while the settings panel is hidden, so it is never out of reach
        self.btn_start2 = QPushButton("Convert")
        self.btn_start2.setObjectName("Primary")
        self.btn_start2.clicked.connect(self._start)
        self.btn_start2.hide()
        for b in (self.btn_open_out, self.btn_clear, self.btn_cancel, self.btn_start2):
            srow.addWidget(b)
        sl.addLayout(srow)
        left.addWidget(sp)

        # ---- right column (scrolls, so it fits at Extra large text in the smallest window)
        right_box = QWidget()
        right_box.setObjectName("RightColumn")
        right = QVBoxLayout(right_box)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(11)
        self._columns.append(right)
        pp, pl, _ = card("Preset")
        self.preset_box = QComboBox()
        self.preset_box.setAccessibleName("Preset")
        self.preset_box.activated.connect(self._load_preset)
        pl.addWidget(self.preset_box)
        prow = QHBoxLayout()
        prow.setSpacing(9)
        for text, slot, tip in (("Save preset...", self._save_preset, "Save the settings below as a preset"),
                                ("Delete preset...", self._delete_preset, "Delete the chosen preset")):
            b = QPushButton(text)
            b.clicked.connect(slot)
            b.setToolTip(tip)
            prow.addWidget(b)
        prow.addStretch(1)
        pl.addLayout(prow)
        right.addWidget(pp)
        cp, cl, _ = card("Convert to")
        r = QHBoxLayout()
        r.addWidget(QLabel("Format"))
        self.fmt = QComboBox()
        self.fmt.setAccessibleName("Format")
        self.fmt.addItems(list(cv.OUTPUT_FORMATS))
        self.fmt.currentTextChanged.connect(self._fmt_changed)
        r.addWidget(self.fmt)
        r.addStretch(1)
        cl.addLayout(r)
        r = QHBoxLayout()
        self.q_lbl = QLabel("Quality")
        r.addWidget(self.q_lbl)
        self.quality = QSlider(Qt.Orientation.Horizontal)
        self.quality.setAccessibleName("Quality")
        self.quality.setRange(1, 100)
        self.quality.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.q_val = QLabel("85")
        self.q_val.setMinimumWidth(26)
        self.quality.valueChanged.connect(lambda x: self.q_val.setText(str(x)))
        r.addWidget(self.quality, 1)
        r.addWidget(self.q_val)
        cl.addLayout(r)
        self.fmt_note = QLabel()
        self.fmt_note.setWordWrap(True)
        self.fmt_note.setObjectName("Hint")
        cl.addWidget(self.fmt_note)
        right.addWidget(cp)

        rp, rl, _ = card("Resize")
        self.rg = QButtonGroup(self)
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        self.r_none = QRadioButton("None")
        self.r_pct = QRadioButton("Percent")
        self.r_exact = QRadioButton("Fit inside")
        self.r_long = QRadioButton("Longest side")
        for i, rb in enumerate((self.r_none, self.r_pct, self.r_exact, self.r_long)):
            self.rg.addButton(rb, i)
        self.pct = QSpinBox()
        self.pct.setRange(1, 1000)
        self.pct.setSuffix(" %")
        self.ew = QSpinBox()
        self.ew.setRange(1, 65000)
        self.ew.setPrefix("W ")
        self.eh = QSpinBox()
        self.eh.setRange(1, 65000)
        self.eh.setPrefix("H ")
        self.r_exact.setToolTip("Shrinks or grows the picture to fit inside W × H.\n"
                                "Proportions are always kept. Pictures are never stretched.")
        self.le = QSpinBox()
        self.le.setRange(1, 65000)
        self.le.setSuffix(" px")
        for sb, name in ((self.pct, "Percent"), (self.ew, "Width"), (self.eh, "Height"), (self.le, "Longest side")):
            sb.setFixedWidth(118)
            sb.setAccessibleName(name)
        g.addWidget(self.r_none, 0, 0)
        g.addWidget(self.r_pct, 1, 0)
        g.addWidget(self.pct, 1, 1)
        g.addWidget(self.r_exact, 2, 0)
        er = QHBoxLayout()
        er.addWidget(self.ew)
        er.addWidget(QLabel("×"))
        er.addWidget(self.eh)
        er.addStretch(1)
        g.addLayout(er, 2, 1)
        g.addWidget(self.r_long, 3, 0)
        g.addWidget(self.le, 3, 1, Qt.AlignmentFlag.AlignLeft)
        g.setColumnStretch(1, 1)
        rl.addLayout(g)
        pr = QHBoxLayout()
        pr.setSpacing(9)
        for name, (mode, size) in cv.RESIZE_PRESETS.items():
            b = QPushButton(name)
            b.setObjectName("Small")
            if mode == "exact":
                b.setToolTip(f"Fit inside {size[0]:,} × {size[1]:,} px")
            else:
                b.setToolTip(f"Longest side {size:,} px")
            b.clicked.connect(lambda _=False, m=mode, sz=size: self._quick_size(m, sz))
            pr.addWidget(b)
        pr.addStretch(1)
        rl.addLayout(pr)
        self.no_enlarge = QCheckBox("Don't enlarge smaller pictures")
        rl.addWidget(self.no_enlarge)
        self.rg.idToggled.connect(self._resize_enable)
        right.addWidget(rp)

        op, ol, _ = card("Output")
        self.og = QButtonGroup(self)
        self.o_beside = QRadioButton("Next to the originals")
        self.o_folder = QRadioButton("In this folder")
        self.og.addButton(self.o_beside, 0)
        self.og.addButton(self.o_folder, 1)
        ol.addWidget(self.o_beside)
        ol.addWidget(self.o_folder)
        r = QHBoxLayout()
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("Choose a folder...")
        self.out_edit.setAccessibleName("Output folder")
        self.out_edit.textChanged.connect(lambda _t: self._out_timer.start())
        r.addWidget(self.out_edit, 1)
        self.btn_browse = QPushButton("Choose folder...")
        self.btn_browse.clicked.connect(self._browse_out)
        r.addWidget(self.btn_browse)
        ol.addLayout(r)
        # what is wrong with a typed folder, said while typing (the box is never cleared)
        self.out_note = QLabel()
        self.out_note.setObjectName("FieldNote")
        self.out_note.setWordWrap(True)
        self.out_note.hide()
        ol.addWidget(self.out_note)
        self.mirror = QCheckBox("Keep the subfolders")
        ol.addWidget(self.mirror)
        r = QHBoxLayout()
        r.addWidget(QLabel("When a name is taken"))
        self.conflict = QComboBox()
        self.conflict.setAccessibleName("When a name is taken")
        for label, key in (("Ask me", "ask"), ("Keep both (add a number)", "rename"),
                           ("Skip", "skip"), ("Replace the old file", "overwrite")):
            self.conflict.addItem(label, key)
        r.addWidget(self.conflict)
        r.addStretch(1)
        ol.addLayout(r)
        self.strip = QCheckBox("Remove all photo details (camera, date and place)")
        ol.addWidget(self.strip)
        self.keep_gps = QCheckBox("Keep where the photo was taken (GPS)")
        ol.addWidget(self.keep_gps)
        self.strip.toggled.connect(self._gps_enable)
        self.og.idToggled.connect(self._out_enable)
        right.addWidget(op)

        right.addStretch(1)
        scroll = QScrollArea()
        self.right_scroll, self.right_box = scroll, right_box
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(right_box)
        scroll.viewport().setAutoFillBackground(False)
        right_box.setAutoFillBackground(False)
        # Convert stays in view below the settings, however small the window or large the text
        right_w = QWidget()
        right_outer = QVBoxLayout(right_w)
        right_outer.setContentsMargins(0, 0, 0, 0)
        right_outer.setSpacing(11)
        right_outer.addWidget(scroll, 1)
        sr = QHBoxLayout()
        sr.addStretch(1)
        self.btn_start = QPushButton("Convert")
        self.btn_start.setObjectName("Primary")
        self.btn_start.clicked.connect(self._start)
        sr.addWidget(self.btn_start)
        right_outer.addLayout(sr)

        # the list and the settings share the width; the bar between them moves, hides the settings, resets
        self.split = Splitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(11)
        self.split.addWidget(left_w)
        self.split.addWidget(right_w)
        self.split.setCollapsible(0, False)
        self.split.setCollapsible(1, True)
        self.split.setStretchFactor(0, SPLIT_DEFAULT[0])
        self.split.setStretchFactor(1, SPLIT_DEFAULT[1])
        self.split.splitterMoved.connect(self._split_moved)
        self.split.reset.connect(self._reset_split)
        body.addWidget(self.split)

        # footer
        foot = QWidget()
        foot.setObjectName("Footer")
        fh = QHBoxLayout(foot)
        fh.setContentsMargins(20, 6, 20, 6)
        self.site_link = QLabel()
        self.site_link.setObjectName("Link")
        self.site_link.setOpenExternalLinks(True)
        fh.addWidget(self.site_link)
        fh.addStretch(1)
        self.donate_link = QLabel()
        self.donate_link.setObjectName("Link")
        self.donate_link.linkActivated.connect(lambda _href: self._donate())   # the link opens the Donate page
        fh.addWidget(self.donate_link)
        v.addWidget(foot)

        # buttons are reached with Tab; a mouse click does not leave a focus ring behind
        for b in self.findChildren(QPushButton) + self.findChildren(QCheckBox) + self.findChildren(QRadioButton):
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)   # the focus ring shows after Tab, not after a click
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.close)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._escape)

    def _act(self, menu: QMenu, text: str, slot, keys=(), tip: str = "", checkable: bool = False) -> QAction:
        a = QAction(text, self)
        if keys:
            a.setShortcuts([QKeySequence(k) for k in keys])
        if tip:
            a.setToolTip(tip)
        if checkable:
            a.setCheckable(True)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(lambda _checked=False, f=slot: f())
        menu.addAction(a)
        return a

    def _build_menus(self):
        """The Windows menu bar: Alt and the underlined letter open a menu, and every command shows its
        shortcut. Menu items that can't be used now say why when the pointer rests on them."""
        mb = self.menuBar()
        A = self.acts
        f = mb.addMenu("&File")
        A["add_files"] = self._act(f, "&Add files...", self._pick_files, ["Ctrl+O"])
        A["add_folder"] = self._act(f, "Add &folder...", self._pick_folder, ["Ctrl+Shift+O"])
        self.recent_menu = f.addMenu("&Recent folders")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        f.addSeparator()
        A["open_out"] = self._act(f, "Open &output folder", self._open_out)
        A["save_csv"] = self._act(f, "&Save list as CSV...", self._save_csv, ["Ctrl+S"])
        f.addSeparator()
        A["convert"] = self._act(f, "&Convert", self._start, ["Ctrl+Enter", "Ctrl+Return"])
        A["stop"] = self._act(f, "S&top", self._cancel)
        f.addSeparator()
        A["exit"] = self._act(f, "E&xit\tAlt+F4", self.close)
        e = mb.addMenu("&Edit")
        A["undo"] = self._act(e, "&Undo", self.undo, ["Ctrl+Z"])
        A["redo"] = self._act(e, "&Redo", self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        e.addSeparator()
        A["cut"] = self._act(e, "Cu&t", self.cut_rows, ["Ctrl+X"])
        A["copy"] = self._act(e, "&Copy", self.copy_rows, ["Ctrl+C"])
        A["paste"] = self._act(e, "&Paste", self.paste_files, ["Ctrl+V"],
                               tip="Adds pictures or folders copied in File Explorer")
        e.addSeparator()
        A["select_all"] = self._act(e, "Select &all", self._select_all, ["Ctrl+A"])
        A["find"] = self._act(e, "&Find in list", self._focus_find, ["Ctrl+F"])
        e.addSeparator()
        A["remove"] = self._act(e, "Re&move from list", self._remove_selected, ["Del"])
        A["clear"] = self._act(e, "C&lear list", self._clear)
        w = mb.addMenu("&View")
        A["settings"] = self._act(w, "&Settings...", self._open_settings, ["Ctrl+,"])
        w.addSeparator()
        A["bigger"] = self._act(w, "&Bigger text", lambda: self._step_text(1), ["Ctrl+=", "Ctrl++"])
        A["smaller"] = self._act(w, "S&maller text", lambda: self._step_text(-1), ["Ctrl+-"])
        A["normal_text"] = self._act(w, "&Normal text size", lambda: self.set_text_size("normal"), ["Ctrl+0"])
        w.addSeparator()
        A["panel"] = self._act(w, "Settings &panel", self._show_panel, checkable=True,
                               tip="Hide the settings to give the list the whole width. Convert then shows "
                                   "under the list.")
        A["panel"].setChecked(True)
        A["full"] = self._act(w, "&Full screen", self._full_screen, ["F11"], checkable=True)
        self.presets_menu = mb.addMenu("&Presets")
        self.presets_menu.aboutToShow.connect(self._fill_presets_menu)
        self._fill_presets_menu()
        h = mb.addMenu("&Help")
        A["help"] = self._act(h, "&How to use EF Image Tool (eyalf.com)",
                              lambda: QDesktopServices.openUrl(QUrl(HELP_URL)), ["F1"], tip=HELP_URL)
        A["keys"] = self._act(h, "&Keyboard shortcuts", self._show_shortcuts, ["Ctrl+/"])
        h.addSeparator()
        A["updates"] = self._act(h, "Check for &updates...", lambda: self.check_updates(manual=True))
        A["report"] = self._act(h, "&Report a problem...", self._report)
        A["logs"] = self._act(h, "Open &log folder", self.open_log_folder)
        A["licenses"] = self._act(h, "&Third-party licenses", self._open_licenses)
        h.addSeparator()
        A["donate"] = self._act(h, "&Donate", self._donate, tip="Ways to give")
        A["about"] = self._act(h, "&About EF Image Tool", self._about)
        for m in (f, e, w, self.presets_menu, h, self.recent_menu):
            m.setToolTipsVisible(True)

    def shortcut_text(self) -> str:
        """Every shortcut, menu by menu, as lines of "keys<Tab>command"."""
        out = []
        for top in self.menuBar().actions():
            menu = top.menu()
            rows = []
            for a in menu.actions():
                keys = [k.toString(QKeySequence.SequenceFormat.NativeText) for k in a.shortcuts()[:1]]
                name, _, shown = a.text().replace("&&", "\0").replace("&", "").replace("\0", "&").partition("\t")
                if a in (self.acts.get("undo"), self.acts.get("redo")):
                    name = name.split(" ")[0]          # not the change it would undo now
                if shown:
                    keys.append(shown)
                if keys:
                    rows.append(f"{keys[0]}\t{name}")
            if rows:
                out += [menu.title().replace("&", ""), *rows, ""]
        out += ["Anywhere",
                "Ctrl+W\tClose the window",
                "Esc\tClose a dialog, clear the search or leave full screen",
                "Tab, Shift+Tab\tMove to the next or previous control",
                "Space\tTick a box or press the highlighted button",
                "Enter\tOpen the chosen picture, or press a dialog's main button",
                "Alt\tShow the underlined letters of the menus"]
        return "\n".join(out)

    # ----------------------------------------------------- settings <-> UI
    def _apply_settings(self, s: cv.Settings):
        self.fmt.setCurrentText(s.out_format)
        self.quality.setValue(s.quality)
        {"none": self.r_none, "percent": self.r_pct, "exact": self.r_exact,
         "long_edge": self.r_long}.get(s.resize_mode, self.r_none).setChecked(True)
        self.pct.setValue(s.percent)
        self.ew.setValue(s.width)
        self.eh.setValue(s.height)
        self.le.setValue(s.long_edge)
        self.no_enlarge.setChecked(s.no_enlarge)
        (self.o_beside if s.output_mode == "beside" else self.o_folder).setChecked(True)
        self.out_edit.setText(s.output_folder)
        self.mirror.setChecked(s.mirror_subfolders)
        self.chk_sub.setChecked(s.include_subfolders)
        self.conflict.setCurrentIndex(max(0, self.conflict.findData(s.conflict)))
        self.strip.setChecked(s.strip_metadata)
        self.keep_gps.setChecked(s.keep_location)
        self._gps_enable(s.strip_metadata)
        self._fmt_changed(self.fmt.currentText())
        self._resize_enable()
        self._out_enable()

    def _watch_settings(self):
        """The settings on the right are saved a moment after any change, so a crash never loses them."""
        def changed(*_):
            self._settings_timer.start()
        for sig in (self.fmt.currentTextChanged, self.quality.valueChanged, self.rg.idToggled,
                    self.pct.valueChanged, self.ew.valueChanged, self.eh.valueChanged, self.le.valueChanged,
                    self.no_enlarge.toggled, self.og.idToggled, self.out_edit.textChanged, self.mirror.toggled,
                    self.chk_sub.toggled, self.conflict.currentIndexChanged, self.strip.toggled,
                    self.keep_gps.toggled):
            sig.connect(changed)

    def _save_last_settings(self):
        self.cfg["last"] = self.current_settings().to_dict()
        save_config(self.cfg)

    def current_settings(self) -> cv.Settings:
        modes = {0: "none", 1: "percent", 2: "exact", 3: "long_edge"}
        return cv.Settings(
            out_format=self.fmt.currentText(), quality=self.quality.value(),
            resize_mode=modes.get(self.rg.checkedId(), "none"), percent=self.pct.value(),
            width=self.ew.value(), height=self.eh.value(),
            long_edge=self.le.value(), no_enlarge=self.no_enlarge.isChecked(),
            output_mode="beside" if self.o_beside.isChecked() else "folder",
            output_folder=self.out_edit.text().strip(),
            mirror_subfolders=self.mirror.isChecked(),
            include_subfolders=self.chk_sub.isChecked(),
            conflict=self.conflict.currentData(), strip_metadata=self.strip.isChecked(),
            keep_location=self.keep_gps.isChecked()).normalized()

    @staticmethod
    def _tip(w, enabled: bool, on_tip: str, off_tip: str):
        """Enable or disable a control. A disabled one always says why, on hover and to screen readers."""
        w.setEnabled(enabled)
        text = on_tip if enabled else off_tip
        w.setToolTip(text)
        if isinstance(w, QWidget):
            w.setAccessibleDescription(text)

    def _fmt_changed(self, f):
        lossy = f in ("JPG", "WebP")
        notes = {
            "JPG": "Smallest photos. Transparency is filled with white. Above 95, files grow with no visible gain.",
            "PNG": "Lossless, keeps transparency.",
            "BMP": "Uncompressed Windows bitmap.",
            "GIF": "256 colors. Animated GIFs stay animated.",
            "WebP": "Small web pictures. Quality 100 is lossless. At most 16,383 pixels a side.",
            "TIFF": "Lossless, for print and archiving. Keeps all pages of a multi-page TIFF.",
            "ICO": "Windows icon with every size from 16 to 256 px.",
        }
        self.fmt_note.setText(notes.get(f, ""))
        self._tip(self.quality, lossy, "", "Quality applies to JPG and WebP only.")
        self.q_lbl.setEnabled(lossy)

    def _resize_enable(self, *_):
        i = self.rg.checkedId()
        self._tip(self.pct, i == 1, "", "Pick Percent to use this.")
        for w in (self.ew, self.eh):
            self._tip(w, i == 2, "", "Pick Fit inside to use this.")
        self._tip(self.le, i == 3, "", "Pick Longest side to use this.")
        self._tip(self.no_enlarge, i != 0, "", "Pick a way to resize first.")

    def _out_enable(self, *_):
        f = self.o_folder.isChecked()
        for w in (self.out_edit, self.btn_browse, self.mirror):
            self._tip(w, f, "", "Pick In this folder to use this.")
        self._check_out_folder()

    def _gps_enable(self, strip: bool):
        self._tip(self.keep_gps, not strip, "Off by default: shared pictures do not show where they were taken.",
                  "Off because Remove all photo details is ticked.")

    def out_folder_note(self) -> tuple[str, bool]:
        """(what to say under the output folder box, whether it is a problem) for the text typed in it."""
        if not self.o_folder.isChecked():
            return "", False
        t = self.out_edit.text().strip()
        if not t:
            return "Choose the folder the new pictures go to.", False
        if not os.path.isabs(t):
            return "Type a full folder path, like C:\\Pictures\\Converted, or use Choose folder...", True
        p = Path(t)
        if p.exists() and not p.is_dir():
            return "That is a file, not a folder. Choose a folder.", True
        if not p.exists():
            return "This folder is not there yet. EF Image Tool makes it when you convert.", False
        return "", False

    def _check_out_folder(self):
        note, problem = self.out_folder_note()
        self.out_note.setText(note)
        self.out_note.setVisible(bool(note))
        for w, prop, val in ((self.out_note, "objectName", "FieldError" if problem else "FieldNote"),
                             (self.out_edit, "error", "true" if problem else "false")):
            if prop == "objectName":
                w.setObjectName(val)
            else:
                w.setProperty(prop, val)
            w.style().unpolish(w)
            w.style().polish(w)

    def _quick_size(self, mode, size):
        if mode == "exact":
            self.r_exact.setChecked(True)
            self.ew.setValue(size[0])
            self.eh.setValue(size[1])
        else:
            self.r_long.setChecked(True)
            self.le.setValue(size)

    # ------------------------------------------------------------ presets
    def _refresh_presets(self, select=None):
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        self.preset_box.addItem("Choose a preset")
        for name in sorted(self.cfg.get("presets", {})):
            self.preset_box.addItem(name)
        if select:
            self.preset_box.setCurrentText(select)
        self.preset_box.blockSignals(False)

    def _fill_presets_menu(self):
        m = self.presets_menu
        m.clear()
        names = sorted(self.cfg.get("presets", {}))
        a = m.addAction("&Save preset...")
        a.setToolTip("Save the settings on the right as a preset")
        a.triggered.connect(lambda _=False: self._save_preset())
        dm = m.addMenu("&Delete preset")
        dm.setToolTipsVisible(True)
        dm.menuAction().setEnabled(bool(names))
        dm.menuAction().setToolTip("" if names else "No presets are saved yet.")
        for name in names:
            dm.addAction(name.replace("&", "&&")).triggered.connect(
                lambda _=False, n=name: self._delete_named_preset(n))
        m.addSeparator()
        if not names:
            a = m.addAction("No presets yet")
            a.setEnabled(False)
            a.setToolTip("Saved presets show here. Choose one to use its settings.")
        for name in names:
            a = m.addAction(name.replace("&", "&&"))
            a.setToolTip("Use these settings")
            a.triggered.connect(lambda _=False, n=name: self._use_preset(n))

    def _use_preset(self, name):
        p = self.cfg.get("presets", {}).get(name)
        if p:
            self._apply_settings(cv.Settings.from_dict(p))
            self._refresh_presets(select=name)
            self.show_message(f"Using the {name} preset.")

    def _load_preset(self, idx):
        if idx <= 0:
            return
        p = self.cfg.get("presets", {}).get(self.preset_box.itemText(idx))
        if p:
            self._apply_settings(cv.Settings.from_dict(p))

    def _save_preset(self):
        cur = self.preset_box.currentText() if self.preset_box.currentIndex() > 0 else ""
        dlg = QInputDialog(self)
        dlg.setWindowTitle(APP_NAME)
        dlg.setLabelText("Name for this preset:")
        dlg.setTextValue(cur)
        dlg.setOkButtonText("Save preset")
        ok = dlg.exec()
        name = dlg.textValue().strip()[:80]
        dlg.deleteLater()
        if not (ok and name):
            return
        if name in self.cfg["presets"] and not ask(self, f"Replace the {name} preset?",
                                                   "The saved settings of this preset change to the ones "
                                                   "on the right.", "Replace preset"):
            return
        self.cfg["presets"][name] = self.current_settings().to_dict()
        save_config(self.cfg)
        self._refresh_presets(select=name)
        self.show_message("Saved.")

    def _delete_preset(self):
        if self.preset_box.currentIndex() <= 0:
            tell(self, "Choose a preset first", "Pick the preset to delete in the Preset list.")
            return
        self._delete_named_preset(self.preset_box.currentText())

    def _delete_named_preset(self, name):
        if name in self.cfg["presets"] and ask(self, f"Delete the {name} preset?",
                                               "The preset is removed. Your pictures and other presets stay.",
                                               "Delete preset"):
            del self.cfg["presets"][name]
            save_config(self.cfg)
            self._refresh_presets()
            self.show_message("Deleted 1 preset.")

    # ----------------------------------------------------------- the look
    def apply_look(self):
        app = QApplication.instance()
        look, size, spacing = self.cfg["theme"], self.cfg["text_size"], self.cfg["row_spacing"]
        theme.apply_motion(self.cfg["calm"])
        if theme.system_high_contrast():
            # Windows contrast themes win over every look: no style sheet, the system's own colors.
            app.setPalette(app.style().standardPalette())
            app.setStyleSheet("")
        else:
            theme.apply_palette(app, ASSETS, look)
            app.setStyleSheet(theme.stylesheet(ASSETS, look, size, spacing))
        self.backdrop.set_look(look)
        c = theme.colors(ASSETS, look)
        self.logo.setPixmap(self._logo_pixmap(look == "light"))
        link = (f'<a href="{{}}" style="color:{c["text-soft"]}; text-decoration:underline">{{}}</a>')
        self.site_link.setText(link.format(SITE_URL, "eyalf.com") + " · Photographer and filmmaker")
        self.donate_link.setText("Enjoying the app? " + link.format("donate", "Donate"))
        self._update_head()
        pad_v, pad_h, gap = theme.card_spacing(ASSETS, spacing)
        for f in self.findChildren(QFrame, "Card"):
            f.layout().setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        for col in self._columns:
            col.setSpacing(gap)
        for r in range(self.table.rowCount()):
            self._color_status(r)
        k = theme.TEXT_SIZES[size]
        self.find_edit.setMaximumWidth(round(240 * k))
        QTimer.singleShot(0, self._fit_columns)

    def _fit_columns(self):
        """Give the settings column the width its contents need at this text size; the list takes the rest."""
        need = self.right_box.minimumSizeHint().width() + self.right_scroll.verticalScrollBar().sizeHint().width() + 6
        self.right_scroll.setMinimumWidth(need)
        k = theme.TEXT_SIZES[self.cfg["text_size"]]
        for col, base in ((1, 64), (2, 104), (3, 112)):
            self.table.setColumnWidth(col, round(base * k))
        self._fit_table()

    def _fit_table(self):
        """The file name keeps most of the room: the Type column hides when the list is narrow."""
        k = theme.TEXT_SIZES[self.cfg["text_size"]]
        self.table.setColumnHidden(1, self.table.width() < round(560 * k))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_table()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.WindowStateChange and "full" in self.acts:
            a = self.acts["full"]
            a.blockSignals(True)
            a.setChecked(self.isFullScreen())
            a.blockSignals(False)

    def _logo_pixmap(self, light: bool) -> QPixmap:
        pm = QPixmap(resource(f"assets/{'logo_header_dark.png' if light else 'logo_header.png'}"))
        dpr = self.devicePixelRatioF()
        pm = pm.scaledToHeight(round(40 * dpr), Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)   # sharp on 150 % and 200 % screens
        return pm

    def set_look(self, look):
        self.cfg["theme"] = theme.normalize_look(look)
        save_config(self.cfg)
        self.apply_look()

    def set_text_size(self, size):
        self.cfg["text_size"] = theme.normalize_text_size(size)
        self.cfg["text_size_auto"] = False    # the person's choice now wins over Windows' setting
        save_config(self.cfg)
        self.apply_look()

    def set_row_spacing(self, spacing):
        self.cfg["row_spacing"] = theme.normalize_spacing(spacing)
        save_config(self.cfg)
        self.apply_look()

    def set_calm(self, calm):
        self.cfg["calm"] = bool(calm)
        save_config(self.cfg)
        theme.apply_motion(self.cfg["calm"])

    def set_check_updates(self, on):
        self.cfg["check_updates"] = bool(on)
        save_config(self.cfg)

    def show_message(self, text: str, seconds: float = 2.6):
        """The sheet's message: bottom center, panel fill, accent border, gone after 2.6 seconds."""
        self.message.setText(text)
        self.message.adjustSize()
        m = self.message
        m.move((self.backdrop.width() - m.width()) // 2, self.backdrop.height() - m.height() - 18 - 30)
        m.show()
        m.raise_()
        self._message_timer.start(round(seconds * 1000))

    def _step_text(self, step):
        order = list(theme.TEXT_SIZES)
        i = order.index(self.cfg["text_size"]) + step
        self.set_text_size(order[min(len(order) - 1, max(0, i))])

    def _open_settings(self):
        dlg = SettingsDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _restore_geometry(self):
        geo = self.cfg.get("window")
        if not (geo and self.restoreGeometry(QByteArray.fromBase64(geo.encode("ascii")))):
            self.resize(*WINDOW_FIRST)   # Qt moves a window whose screen is gone onto the main screen
        split = self.cfg.get("split")
        if split:
            self.split.restoreState(QByteArray.fromBase64(split.encode("ascii")))
        QTimer.singleShot(0, self._split_moved)

    # ------------------------------------------------- panes and full screen
    def _split_moved(self, *_):
        collapsed = self.split.sizes()[1] == 0
        self.btn_start2.setVisible(collapsed)
        a = self.acts.get("panel")
        if a is not None and a.isChecked() == collapsed:
            a.blockSignals(True)
            a.setChecked(not collapsed)
            a.blockSignals(False)
        self._fit_table()

    def _reset_split(self):
        total = sum(self.split.sizes()) or self.split.width()
        a, b = SPLIT_DEFAULT
        self.split.setSizes([round(total * a / (a + b)), round(total * b / (a + b))])
        self._split_moved()

    def _show_panel(self, on):
        sizes = self.split.sizes()
        if on:
            if self._split_sizes and self._split_sizes[1] > 0:
                self.split.setSizes(self._split_sizes)
            else:
                self._reset_split()
        else:
            self._split_sizes = sizes
            self.split.setSizes([sum(sizes), 0])
        self._split_moved()

    def _full_screen(self, on):
        if on and not self.isFullScreen():
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
            self.show_message("Full screen. Press F11 or Esc to leave it.")
        elif not on and self.isFullScreen():
            if self._was_maximized:
                self.showMaximized()
            else:
                self.showNormal()

    def _escape(self):
        if self.isFullScreen():
            self._full_screen(False)
        elif self.find_edit.text():
            self.find_edit.clear()
            self._apply_filter()
            self.table.setFocus(Qt.FocusReason.OtherFocusReason)

    # --------------------------------------------------------------- queue
    def _pick_files(self):
        exts = " ".join(f"*{e}" for e in sorted(cv.INPUT_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "Add pictures", self.cfg.get("last_dir", ""),
                                                f"Pictures ({exts});;All files (*.*)")
        if files:
            self.cfg["last_dir"] = str(Path(files[0]).parent)
            self.add_paths(files)

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add a folder", self.cfg.get("last_dir", ""))
        if d:
            self.cfg["last_dir"] = d
            self.add_paths([d])

    def _output_folder_or_none(self):
        s = self.current_settings()
        return s.output_folder if s.output_mode == "folder" and os.path.isabs(s.output_folder) else None

    def _list_editable(self) -> bool:
        return self.thread is None and self.scanner is None

    def add_paths(self, paths):
        """Add files and folders. While a batch runs or a folder is being read, they wait their turn."""
        paths = [p for p in paths if p]
        if not paths:
            return
        self._remember_folders(paths)
        if not self._list_editable():
            self.pending_paths.extend(paths)
            self.status_lbl.setText("These are added when the current work finishes.")
            return
        sc = Scanner(paths, self.chk_sub.isChecked(), self._output_folder_or_none())
        sc.found.connect(self._add_found)
        sc.done.connect(self._scan_done)
        self.scanner = sc
        self._scan_before = self._snapshot()
        self.status_lbl.setText("Looking for pictures...")
        self._update_buttons()
        threading.Thread(target=sc.run, name="scan", daemon=True).start()

    @staticmethod
    def _key(path) -> str:
        return os.path.normcase(os.path.realpath(path))

    @staticmethod
    def _new_item(f: Path, root) -> dict:
        """One picture of the list: what the row shows (disp, kind, size, status, detail) and the new
        picture once it is converted (output)."""
        return {"path": f, "root": root, "disp": str(f.relative_to(root.parent)) if root is not None else f.name,
                "kind": cv.kind_of(f), "size": "...", "status": "Waiting", "detail": "", "output": ""}

    def _fill_row(self, r: int, item: dict):
        it = QTableWidgetItem(item["disp"])
        it.setToolTip(str(item["path"]))
        font = it.font()
        font.setWeight(font.Weight.DemiBold)
        it.setFont(font)
        self.table.setItem(r, 0, it)
        self.table.setItem(r, 1, QTableWidgetItem(item["kind"]))
        self.table.setItem(r, 2, QTableWidgetItem(item["size"]))
        st = QTableWidgetItem(item["status"])
        st.setToolTip(item["detail"])
        self.table.setItem(r, 3, st)
        self._color_status(r)

    def _add_found(self, batch):
        new = []
        match = self._matcher()
        self.table.setUpdatesEnabled(False)
        try:
            for f, root, key in batch:
                if key in self.keys:
                    continue
                self.keys.add(key)
                item = self._new_item(f, root)
                self.items.append(item)
                row = self.table.rowCount()
                self.table.insertRow(row)
                self._fill_row(row, item)
                self.table.setRowHidden(row, not match(item))
                new.append((row, f))
        finally:
            self.table.setUpdatesEnabled(True)
        self._update_head()
        if new:
            self._probe(new)

    def _scan_done(self, total):
        self.scanner = None
        before, self._scan_before = self._scan_before, None
        added = len(self.items) - len(before) if before is not None else 0
        if added > 0:
            self.history.push(f"add {plural(added, 'file')}", before)
            self._set_sort(-1)          # new rows go at the end, so the list is no longer in order
            self._list_changed()
        self._update_buttons()
        self._update_head()
        if total == 0:
            self.status_lbl.setText("No pictures EF Image Tool can open were found there.")
        elif added == 0:
            self.status_lbl.setText("Those pictures are already in the list.")
        if self.pending_paths:
            paths, self.pending_paths = self.pending_paths, []
            self.add_paths(paths)

    def bring_forward(self, paths):
        """Files handed over by another copy (Explorer starts one per selected file): collect them for
        300 ms, add them in one go, and show the window without changing its size."""
        self._incoming.extend(paths)
        self._incoming_timer.start()

    def _flush_incoming(self):
        paths, self._incoming = self._incoming, []
        self.add_paths(paths)
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _probe(self, items):
        pr = Prober(items)
        pr.sized.connect(lambda r, t, pr=pr: None if pr.stop else self._set_size(r, t))
        self.probe_threads = [p for p in self.probe_threads if not p.done] + [pr]

        def run():
            try:
                pr.run()
            finally:
                pr.done = True
        threading.Thread(target=run, name="probe", daemon=True).start()

    def _set_size(self, row, text):
        if 0 <= row < len(self.items):
            self.items[row]["size"] = text
        it = self.table.item(row, 2)
        if it is not None:
            it.setText(text)

    def _update_head(self):
        n = len(self.items)
        if n == 0 and self.find_edit.text():
            self.find_edit.blockSignals(True)
            self.find_edit.clear()       # an empty list never hides the next pictures behind an old search
            self.find_edit.blockSignals(False)
        kinds = []
        for i in self.items:
            if i["kind"] not in kinds:
                kinds.append(i["kind"])
        extra = f" ({', '.join(kinds[:6])}{'...' if len(kinds) > 6 else ''})" if kinds else ""
        finding = self.find_edit.text().strip()
        shown = sum(not self.table.isRowHidden(r) for r in range(n)) if finding else n
        head = f"Queue · {plural(n, 'file')}{extra}" + (f" · {shown:,} shown" if finding else "")
        self.queue_head.setText(head.upper())
        self.find_edit.setVisible(n > 0)
        show_table = n > 0 and shown > 0
        if n and not shown:
            self.empty_lbl.setText(f"Nothing in the list matches “{finding}”. "
                                   f"Press Esc to see all {plural(n, 'file')}.")
        else:
            self.empty_lbl.setText("No pictures yet. Drop them on this window, use Add files... or paste them "
                                   "with Ctrl+V.")
        self.table.setVisible(show_table)
        self.empty_lbl.setVisible(not show_table)
        if self._list_editable():
            self.status_lbl.setText(f"{plural(n, 'file')} ready." if n else "Add pictures to get started.")
        self._update_buttons()

    def _color_status(self, row):
        it = self.table.item(row, 3)
        if it is None:
            return
        c = theme.colors(ASSETS, self.cfg["theme"])
        key = self.STATUS_DOT.get(it.text())
        it.setIcon(self._dots[key] if key else QIcon())
        it.setForeground(theme.qcolor(c["text-mute"] if it.text() in self.QUIET_STATUS else c["text-soft"]))

    # ----------------------------------------------------- find and sort
    def _matcher(self):
        """A test for "does this picture match the words in the Find box" (all of them, any case)."""
        words = self.find_edit.text().lower().split()
        if not words:
            return lambda _item: True
        return lambda i: all(w in f"{i['disp']} {i['kind']} {i['status']}".lower() for w in words)

    def _apply_filter(self):
        self._find_timer.stop()
        match = self._matcher()
        self.table.setUpdatesEnabled(False)
        try:
            for r, item in enumerate(self.items):
                self.table.setRowHidden(r, not match(item))
        finally:
            self.table.setUpdatesEnabled(True)
        self._update_head()

    def _focus_find(self):
        if not self.items:
            self.show_message("The list is empty. Add pictures first.")
            return
        self.find_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.find_edit.selectAll()

    @staticmethod
    def _natural(text: str):
        """Sort key that puts IMG_2 before IMG_10, as File Explorer does."""
        return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text.casefold())]

    @staticmethod
    def _pixels(size: str) -> int:
        nums = re.findall(r"\d[\d,]*", size)
        return int(nums[0].replace(",", "")) * int(nums[1].replace(",", "")) if len(nums) >= 2 else -1

    def _set_sort(self, col, order=Qt.SortOrder.AscendingOrder):
        self._sort = (col, order)
        self.table.horizontalHeader().setSortIndicator(col, order)

    def _sort_by(self, col):
        if not self._list_editable():
            self._set_sort(*self._sort)
            self.show_message("The list can be sorted when the current work is finished.")
            return
        asc, desc = Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder
        order = desc if self._sort == (col, asc) else asc
        keys = (lambda i: self._natural(i["disp"]), lambda i: i["kind"], lambda i: self._pixels(i["size"]),
                lambda i: i["status"])
        self.items.sort(key=keys[col], reverse=order == desc)
        self._set_sort(col, order)
        self._render()
        self._list_changed()

    # ------------------------------------------------------ undo and redo
    def _snapshot(self) -> list:
        return [dict(i) for i in self.items]

    def _render(self):
        """Show self.items in the table again, after Undo, Redo, sorting or bringing a list back."""
        self._stop_probes_all()
        match = self._matcher()
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(0)
            self.table.setRowCount(len(self.items))
            for r, item in enumerate(self.items):
                self._fill_row(r, item)
                self.table.setRowHidden(r, not match(item))
        finally:
            self.table.setUpdatesEnabled(True)
        self.keys = {self._key(i["path"]) for i in self.items}
        self._update_head()
        pending = [(r, i["path"]) for r, i in enumerate(self.items) if i["size"] == "..."]
        if pending:
            self._probe(pending)

    def _restore(self, items):
        """Show a list kept for Undo or Redo. Each picture keeps its latest result: a row put back after a
        batch shows what the batch did to it."""
        latest = {self._key(i["path"]): i for i in self.items}
        self.items = [dict(latest.get(self._key(i["path"]), i)) for i in items]
        self._set_sort(-1)
        self._render()
        self._list_changed()

    def undo(self):
        if not self._list_editable():
            self.show_message("Wait until the current work is finished.")
            return
        label = self.history.undo_label
        items = self.history.undo(self._snapshot())
        if items is None:
            self.show_message("Nothing to undo.")
            return
        self._restore(items)
        self.show_message(f"Undone: {label}.")

    def redo(self):
        if not self._list_editable():
            self.show_message("Wait until the current work is finished.")
            return
        label = self.history.redo_label
        items = self.history.redo(self._snapshot())
        if items is None:
            self.show_message("Nothing to redo.")
            return
        self._restore(items)
        self.show_message(f"Redone: {label}.")

    # ----------------------------------------------- remove, copy and paste
    def _selected_rows(self) -> list[int]:
        """The selected rows the person can see (rows hidden by Find are never acted on)."""
        return sorted({i.row() for i in self.table.selectionModel().selectedRows()
                       if not self.table.isRowHidden(i.row())})

    def _remove_rows(self, rows, verb="remove"):
        rows = sorted(set(rows), reverse=True)
        if not rows:
            return
        before = self._snapshot()
        for r in rows:
            item = self.items.pop(r)
            self.keys.discard(self._key(item["path"]))
            self.table.removeRow(r)
        self.history.push(f"{verb} {plural(len(rows), 'file')}", before)
        self._stop_probes()
        self._update_head()
        self._list_changed()
        if verb == "remove":
            self.show_message(f"Removed {plural(len(rows), 'file')} from the list. Ctrl+Z puts them back.")

    def _stop_probes(self):
        """Row numbers change when rows are removed: stop the probes and re-probe what is left."""
        self._stop_probes_all()
        pending = [(r, i["path"]) for r, i in enumerate(self.items) if i["size"] == "..."]
        if pending:
            QTimer.singleShot(200, lambda: self._probe(pending))

    def _stop_probes_all(self):
        for pr in self.probe_threads:
            pr.stop = True
        self.probe_threads = []

    def _remove_selected(self):
        if not self._list_editable():
            self.show_message("Wait until the current work is finished.")
            return
        rows = self._selected_rows()
        if rows:
            self._remove_rows(rows)
        else:
            self.show_message("Select the pictures to remove first.")

    def _select_all(self):
        if self.items:
            self.table.setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.table.selectAll()

    def copy_rows(self) -> int:
        """Copy the full paths of the selected pictures, one a line, for any other app (or Paste here)."""
        rows = self._selected_rows()
        if not rows:
            self.show_message("Select pictures in the list first.")
            return 0
        QApplication.clipboard().setText("\n".join(str(self.items[r]["path"]) for r in rows))
        self.show_message(f"Copied the {'path' if len(rows) == 1 else 'paths'} of {plural(len(rows), 'file')}.")
        return len(rows)

    def cut_rows(self):
        if not self._list_editable():
            self.show_message("Wait until the current work is finished.")
            return
        rows = self._selected_rows()
        if self.copy_rows():
            self._remove_rows(rows, verb="cut")
            paths = "its path is" if len(rows) == 1 else "their paths are"
            self.show_message(f"Cut {plural(len(rows), 'file')}: {paths} copied. Ctrl+Z puts them back.")

    def paste_files(self):
        """Add pictures and folders copied in File Explorer, or paths copied as text (one a line)."""
        md = QApplication.clipboard().mimeData()
        paths = []
        if md is not None and md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        elif md is not None and md.hasText():
            for line in md.text().splitlines()[:10000]:
                p = line.split("\t")[0].strip().strip('"')
                if p and os.path.isabs(p) and os.path.exists(p):
                    paths.append(p)
        if paths:
            self.add_paths(paths)
        elif md is not None and md.hasImage():
            self.show_message("To add a copied picture, save it as a file first, then paste or drop the file.")
        else:
            self.show_message("Nothing to paste. Copy pictures or folders in File Explorer, then paste them here.")

    def drag_paths(self) -> list[Path]:
        """What dragging the selected rows out gives: the new picture of a converted row, else the original."""
        out = []
        for r in self._selected_rows():
            i = self.items[r]
            new = Path(i["output"]) if i["status"] == "Done" and i["output"] else None
            out.append(new if new is not None and new.exists() else i["path"])
        return out

    def _table_menu(self, pos):
        rows = self._selected_rows()
        if not rows:
            return
        m = QMenu(self)
        a_open = m.addAction("Open picture")
        a_show = m.addAction("Show in folder")
        done = [r for r in rows if self.items[r]["status"] == "Done" and self.items[r]["output"]]
        a_new = m.addAction("Show the new picture in its folder") if done else None
        failed = [r for r in rows if self.items[r]["status"] == "Error"]
        a_err = m.addAction("Show error details...") if failed else None
        m.addSeparator()
        m.addAction(self.acts["copy"])
        m.addAction(self.acts["remove"])
        act = m.exec(self.table.viewport().mapToGlobal(pos))
        m.deleteLater()   # a menu with a parent would otherwise stay in memory until the window closes
        if act is None:
            return
        if act is a_open:
            self._open_item(rows[0])
        elif act is a_show:
            self._show_in_folder(self.items[rows[0]]["path"])
        elif a_new is not None and act is a_new:
            self._show_in_folder(Path(self.items[done[0]]["output"]))
        elif a_err is not None and act is a_err:
            msgs = [f"{self.items[r]['disp']}: {self.items[r]['detail']}" for r in failed]
            tell(self, "Why these could not be converted",
                 "\n\n".join(msgs) + "\n\nThe full details are in the log (Help > Open log folder).")

    @staticmethod
    def _show_in_folder(path: Path):
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(["explorer", "/select,", str(path)])  # noqa: S603,S607 - fixed program, list form
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _open_item(self, row):
        if 0 <= row < len(self.items):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.items[row]["path"])))

    def _clear(self):
        if not self._list_editable():
            self.show_message("Wait until the current work is finished.")
            return
        if not self.items:
            return
        before = self._snapshot()
        self._stop_probes_all()
        self.table.setRowCount(0)
        self.items.clear()
        self.keys.clear()
        self.bar.setValue(0)
        self.history.push("clear the list", before)
        self._update_head()
        self._list_changed()
        self.show_message("Cleared the list. Ctrl+Z puts it back.")

    # ------------------------------------------- recent folders and CSV
    def _remember_folders(self, paths):
        folders = []
        for p in paths[:50]:
            d = os.path.normpath(p if os.path.isdir(p) else os.path.dirname(p))
            if d and d != "." and os.path.normcase(d) not in {os.path.normcase(x) for x in folders}:
                folders.append(d)
        if folders:
            seen = {os.path.normcase(x) for x in folders}
            self.cfg["recent"] = (folders + [r for r in self.cfg["recent"]
                                             if os.path.normcase(r) not in seen])[:RECENT_MAX]
            save_config(self.cfg)

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        if not self.cfg["recent"]:
            a = m.addAction("No folders yet")
            a.setEnabled(False)
            a.setToolTip("Folders you add pictures from show here.")
            return
        for n, folder in enumerate(self.cfg["recent"], 1):
            shown = folder if len(folder) <= 72 else f"{folder[:30]}…{folder[-40:]}"
            a = m.addAction(f"&{n} {shown.replace('&', '&&')}" if n < 10 else shown.replace("&", "&&"))
            a.setToolTip(folder)
            a.triggered.connect(lambda _=False, d=folder: self._open_recent(d))
        m.addSeparator()
        m.addAction("&Clear recent folders").triggered.connect(lambda _=False: self._clear_recent())

    def _open_recent(self, folder):
        if os.path.isdir(folder):
            self.add_paths([folder])
        else:
            self.cfg["recent"] = [r for r in self.cfg["recent"] if r != folder]
            save_config(self.cfg)
            self.show_message("That folder is not there anymore, so it was taken off Recent folders.")

    def _clear_recent(self):
        self.cfg["recent"] = []
        save_config(self.cfg)
        self.show_message("Recent folders cleared.")

    def _save_csv(self):
        if not self.items:
            self.show_message("The list is empty. Add pictures first.")
            return
        start = os.path.join(self.cfg.get("last_dir", "") or str(Path.home()), "EF Image Tool list.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save the list as CSV", start, "CSV files (*.csv)")
        if not path:
            return
        try:
            write_csv(Path(path), self.items)
        except OSError as e:
            tell(self, "The list could not be saved",
                 f"{e.strerror or e}. Choose another folder or name and try again.")
            return
        self.status_lbl.setText(f"Saved the list of {plural(len(self.items), 'file')} to {path}")
        self.show_message("Saved.")

    # ---------------------------------------------------- crash recovery
    def _list_changed(self):
        self._session_timer.start()

    def _save_session(self):
        if self.items:
            session.save(SESSION_FILE, self.items)
        else:
            session.discard(SESSION_FILE)

    def _restore_session(self):
        """A list.json left behind means the app did not close normally: bring that list back."""
        items, missing = session.load(SESSION_FILE)
        if not items:
            session.discard(SESSION_FILE)
            return
        self.items = items
        self._render()
        self.history.push("bring back the list", [])
        gone = (f" {plural(missing, 'picture')} from it {'is' if missing == 1 else 'are'} no longer there."
                if missing else "")
        self.status_lbl.setText(f"EF Image Tool did not close normally last time, so its list of "
                                f"{plural(len(items), 'picture')} is back.{gone} To start with an empty list, "
                                "choose Edit > Undo.")
        log.info("Brought back a list of %d pictures from a session that did not close (%d missing)",
                 len(items), missing)

    # ---------------------------------------------------------------- run
    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "Choose the output folder",
                                             self.out_edit.text() or self.cfg.get("last_dir", ""))
        if d:
            self.out_edit.setText(os.path.normpath(d))

    def _update_buttons(self):
        running, scanning = self.thread is not None, self.scanner is not None
        busy = running or scanning
        has = bool(self.items)
        wait = "Wait until the batch finishes." if running else "Wait until the list is ready."
        empty = "The list is empty. Add pictures first."
        can_start = has and not busy
        start_off = "A batch is running." if running else wait if scanning else "Add pictures first."
        for b in (self.btn_start, self.btn_start2):
            self._tip(b, can_start, "Convert the pictures in the list (Ctrl+Enter)", start_off)
        self._tip(self.btn_clear, has and not busy, "Take every picture off the list. Ctrl+Z puts them back.",
                  wait if busy else "The list is already empty.")
        stopping = bool(self.worker and self.worker.cancel)
        self._tip(self.btn_cancel, running and not stopping, "Stop after the pictures being converted now",
                  "Already stopping." if stopping else "Nothing is being converted now.")
        self._tip(self.btn_open_out, bool(self.last_out) and not running, f"Open {self.last_out}",
                  "Wait until the batch finishes." if running else
                  "Convert pictures first. This then opens the folder they went to.")
        if not self.acts:
            return
        A = self.acts
        self._tip(A["convert"], can_start, "", start_off)
        self._tip(A["stop"], running and not stopping, "", "Nothing is being converted now.")
        self._tip(A["open_out"], bool(self.last_out) and not running, self.last_out,
                  self.btn_open_out.toolTip())
        self._tip(A["save_csv"], has, "", empty)
        self._tip(A["clear"], has and not busy, "", self.btn_clear.toolTip())
        for key in ("cut", "remove"):
            self._tip(A[key], has and not busy, "", wait if busy else empty)
        for key in ("copy", "select_all", "find"):
            self._tip(A[key], has, "", empty)
        for key, label, none in (("undo", self.history.undo_label, "Nothing to undo."),
                                 ("redo", self.history.redo_label, "Nothing to redo.")):
            A[key].setText(f"&{key.capitalize()} {label}" if label else f"&{key.capitalize()}")
            self._tip(A[key], bool(label) and not busy, "", wait if busy and label else none)

    def _start(self):
        if not self.items or not self._list_editable():
            return
        s = self.current_settings()
        out_root = ""
        if s.output_mode == "folder":
            if not s.output_folder:
                self._browse_out()
                s = self.current_settings()
                if not s.output_folder:
                    return
            out = Path(s.output_folder)
            if not out.is_absolute():
                tell(self, "Choose the output folder again",
                     f"“{s.output_folder}” is not a full folder path. Use Choose folder... to pick one.")
                return
            if out.exists() and not out.is_dir():
                tell(self, "Choose the output folder again", "That path is a file, not a folder.")
                return
            out_root = str(out)
        self.cfg["last"] = s.to_dict()
        save_config(self.cfg)
        jobs = []
        for r, it in enumerate(self.items):
            it.update(status="Waiting", detail="", output="")
            self.table.item(r, 3).setText("Waiting")
            self.table.item(r, 3).setToolTip("")
            self._color_status(r)
            jobs.append((r, it["path"], it["root"]))
        self.bar.setMaximum(len(jobs))
        self.bar.setValue(0)
        self.thread = QThread()
        self.worker = Worker(jobs, s, out_root)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.item_status.connect(self._on_status)
        self.worker.progress.connect(self._on_progress)
        self.worker.ask_conflict.connect(self._on_conflict)
        self.worker.finished.connect(self._on_finished)
        self.status_lbl.setText(f"0 of {len(jobs):,}")
        self._update_buttons()
        self._list_changed()
        self.thread.start()

    def _cancel(self):
        if self.worker:
            self.worker.cancel = True
            self.status_lbl.setText("Stopping after the pictures being converted now...")
            self._update_buttons()

    def _on_status(self, row, status, detail, output):
        if not 0 <= row < len(self.items):
            return
        item = self.items[row]
        item.update(status=status, detail=detail, output=output if status == "Done" else "")
        it = self.table.item(row, 3)
        if it:
            it.setText(status)
            it.setToolTip(detail)
            self._color_status(row)
        if self.find_edit.text().strip():
            self.table.setRowHidden(row, not self._matcher()(item))

    def _on_progress(self, done, total, skipped, errors):
        self.bar.setValue(done)
        if self.worker is not None and not self.worker.cancel:
            self.status_lbl.setText(f"{done:,} of {total:,} · {skipped:,} skipped · {plural(errors, 'error')}")
        if not self._session_timer.isActive():
            self._session_timer.start()     # during a batch the list is kept at most every 1.5 seconds

    def _on_conflict(self, dest, remaining):
        if self.worker is None:
            return
        if self.worker.cancel:
            self.worker.provide_answer("skip", True)
            return
        dlg = ConflictDialog(self, Path(dest), remaining)
        dlg.exec()
        choice, apply_all = dlg.choice, dlg.apply_all.isChecked()
        dlg.deleteLater()   # otherwise every question stays in memory until the window closes
        self.worker.provide_answer(choice, apply_all)

    @staticmethod
    def saved_text(bytes_in: int, bytes_out: int) -> str:
        """How much space the new pictures save (or take) compared with their originals."""
        if bytes_in <= 0 or bytes_out <= 0 or bytes_in == bytes_out:
            return ""
        size = lambda n: QLocale.system().formattedDataSize(  # noqa: E731
            n, 1, QLocale.DataSizeFormat.DataSizeTraditionalFormat)
        diff = bytes_in - bytes_out
        if diff > 0:
            pct = round(100 * diff / bytes_in)
            return f"The new pictures take {size(diff)} less space" + (f" ({pct}% smaller)." if pct else ".")
        return f"The new pictures take {size(-diff)} more space than the originals."

    def _on_finished(self, ok, skipped, errors, cancelled, out_dir):
        w = self.worker
        missing_heic = w.missing_heic if w is not None else 0
        saved = self.saved_text(w.bytes_in, w.bytes_out) if w is not None and ok else ""
        self.thread.quit()
        self.thread.wait()
        self.thread = None
        self.worker = None
        self.last_out = out_dir
        for r, item in enumerate(self.items):
            if cancelled and item["status"] in ("Waiting", "Converting"):
                item["status"] = "Canceled"
                self.table.item(r, 3).setText("Canceled")
                self._color_status(r)
        self._update_head()
        word = "Canceled" if cancelled else "Finished"
        self.status_lbl.setText(f"{word}: {ok:,} converted · {skipped:,} skipped · {plural(errors, 'error')}"
                                + (f". {saved}" if saved else ""))
        self._update_buttons()
        self._list_changed()
        if self._closing:
            QTimer.singleShot(0, self.close)
            return
        self._tell_done(ok, errors, cancelled, saved)
        if ok and not cancelled:
            self.show_message(f"Converted {plural(ok, 'picture')}.")
        if missing_heic:
            dlg = HeicExtensionsDialog(self)
            dlg.exec()
            dlg.deleteLater()
        if errors > missing_heic:
            tell(self, f"{plural(errors - missing_heic, 'picture')} could not be converted",
                 "Their rows say Error. Right-click one and choose Show error details...")
        if self.pending_paths:
            paths, self.pending_paths = self.pending_paths, []
            self.add_paths(paths)

    def _tell_done(self, ok, errors, cancelled, saved):
        """A batch that ends while the window is in the background flashes its taskbar button and shows a
        Windows notification. Nothing pops up over other apps."""
        if self.isActiveWindow() and not self.isMinimized():
            return
        QApplication.alert(self)
        text = f"{plural(ok, 'picture')} converted" + (f", {plural(errors, 'error')}" if errors else "") + "."
        notify.toast(APP_USER_MODEL_ID, "Stopped converting" if cancelled else "Finished converting",
                     f"{text} {saved}".strip())

    def _open_out(self):
        if self.last_out:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_out))

    # ------------------------------------------------------------ updates
    def maybe_check_updates(self):
        """The once-a-day check, if it is on in Settings."""
        if self.cfg["check_updates"] and time.time() - self.cfg.get("update_checked", 0) > UPDATE_EVERY:
            self.check_updates(manual=False)

    def check_updates(self, manual=True):
        if self._update_busy:
            if manual:
                self.show_message("Already checking for updates...")
            return
        self._update_busy = True
        if manual:
            self.show_message("Checking for updates...")
        bridge = self._updates

        def run():
            try:
                rel, problem = updates.latest(APP_VERSION), ""
            except Exception as e:  # noqa: BLE001 - an update check never stops the app
                rel, problem = None, str(e) or type(e).__name__
                log.info("The update check did not work: %s", problem)
            with contextlib.suppress(RuntimeError):   # the window is already gone
                bridge.done.emit(rel, problem, manual)
        threading.Thread(target=run, name="update-check", daemon=True).start()

    def _on_update_result(self, rel, _problem, manual):
        self._update_busy = False
        if rel is None:
            if manual:
                tell(self, "Could not check for updates",
                     "EF Image Tool could not reach GitHub. Check that this PC is online, then try again "
                     "with Help > Check for updates.")
            return
        self.cfg["update_checked"] = time.time()
        save_config(self.cfg)
        if updates.is_newer(rel.version, APP_VERSION):
            self._release = rel
            self.update_lbl.setText(f"EF Image Tool {rel.version} is out. You have {APP_VERSION}.")
            self.update_wrap.show()
        elif manual:
            tell(self, "You have the latest version", f"EF Image Tool {APP_VERSION} is the newest version.")

    def _download_update(self):
        if self._release:
            QDesktopServices.openUrl(QUrl(self._release.installer or self._release.page))
            self.show_message("Run the installer when it has downloaded. Your settings and presets stay.", 5)

    def _open_release_page(self):
        if self._release:
            QDesktopServices.openUrl(QUrl(self._release.page))

    def _hide_update_bar(self):
        self.update_wrap.hide()

    # -------------------------------------------------------------- misc
    def _donate(self):
        donate.open_page(self, ASSETS)

    def open_log_folder(self):
        folder = log_dir(APP_NAME)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _open_licenses(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(resource("THIRD-PARTY-NOTICES.txt")))

    def _show_shortcuts(self):
        dlg = ShortcutsDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def diagnostics(self) -> str:
        """What Help > Report a problem offers to copy: versions, settings, and counts and kinds of errors.
        Never a picture's name, a folder path or the Windows user name (DEC-107, DEC-079): scrub.py removes
        them from the text, and the names of this list are passed to it."""
        failed = [i for i in self.items if i["status"] == "Error"]
        system = (f"Windows {platform.release()} (build {platform.version()}), {platform.machine()}"
                  if sys.platform == "win32" else platform.platform())
        lines = [f"{APP_NAME} {APP_VERSION}", f"System: {system}",
                 f"HEIC through Windows: {winheic.status() or 'still checking'}",
                 f"RAW support: {'on' if cv.RAW_OK else 'off'}",
                 f"Look: {self.cfg['theme']}, text size: {self.cfg['text_size']}",
                 f"Pictures in the list: {len(self.items):,}, {plural(len(failed), 'error')}",
                 "Log folder: %LOCALAPPDATA%\\EF Image Tool\\logs"]
        if failed:
            by_type = Counter(i["kind"] for i in failed)
            lines.append("Errors by file type: " + ", ".join(f"{k} {n:,}" for k, n in by_type.most_common()))
            by_kind = Counter(i["detail"] for i in failed)
            lines.append("Error kinds, with counts (the most common 10):")
            lines += [f"  {n:,} x {text}" for text, n in by_kind.most_common(10)]
        return scrub.scrub("\n".join(lines), names=self._report_names())

    def _report_names(self) -> list[str]:
        """Every picture name and folder name in the list, so the report can remove each one."""
        names = set()
        for i in self.items:
            p = Path(i["path"])
            names.update({p.name, p.parent.name, i["disp"]})
            if i.get("output"):
                out = Path(i["output"])
                names.update({out.name, out.parent.name})
        return [n for n in names if len(n) >= 3]

    def _report(self):
        dlg = ReportDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _about(self):
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIconPixmap(self._logo_pixmap(self.cfg["theme"] == "light"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.setText(f"{APP_NAME} {APP_VERSION}")
        heic = winheic.status() or "checking whether they work on this PC"
        raw = "on" if cv.RAW_OK else "off"
        box.setInformativeText(
            "Convert and resize pictures in batches.\n"
            "By Eyal Filkovsky, photographer and filmmaker. eyalf.com\n\n"
            "Free to use. If it saves you time, you can donate from the Donate button.\n"
            "If you share this app or build on its code, please give visible credit to Eyal Filkovsky and "
            "EF Tools. This is a request, not a condition of the license.\n\n"
            f"HEIC: through Windows' HEIF and HEVC extensions, {heic}.\n"
            f"RAW support: {raw}\n"
            "Built with Python, Qt (PySide6), Pillow, rawpy (LibRaw) and PyWinRT. "
            "Fonts: Fraunces and Inter (SIL Open Font License).")
        logs = box.addButton("Open log folder", QMessageBox.ButtonRole.ActionRole)
        lic = box.addButton("Third-party licenses", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Close", QMessageBox.ButtonRole.AcceptRole).setObjectName("Primary")
        box.exec()
        clicked = box.clickedButton()
        box.deleteLater()
        if clicked is logs:
            self.open_log_folder()
        elif clicked is lic:
            self._open_licenses()

    def closeEvent(self, e):
        if self.thread is not None:
            if not self._closing:
                if not ask(self, "Stop converting and close?",
                           "EF Image Tool finishes the pictures it is working on, then closes. "
                           "Pictures already saved stay.", "Stop and close"):
                    e.ignore()
                    return
                self._closing = True
                self.worker.cancel = True
                self.worker.provide_answer("skip", True)
                self.status_lbl.setText("Finishing the pictures being converted now, then closing...")
                self._update_buttons()
            e.ignore()  # the window closes for real when the batch reports that it has finished
            return
        if self.scanner is not None:
            self.scanner.stop = True
        self._stop_probes_all()
        for t in (self._session_timer, self._settings_timer):
            t.stop()
        self.cfg["last"] = self.current_settings().to_dict()
        self.cfg["window"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        self.cfg["split"] = bytes(self.split.saveState().toBase64()).decode("ascii")
        save_config(self.cfg)
        session.discard(SESSION_FILE)    # a normal close: the next start begins with an empty list
        if self.primary is not None:
            self.primary.close()
        super().closeEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.source() is None:   # not rows dragged out of the list itself
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.source() is None:
            self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


def write_csv(path: Path, items) -> None:
    """The list as a CSV file that Excel opens as it is (UTF-8 with a byte order mark). A cell that Excel
    would read as a formula (a name starting with =, +, - or @) is written as text."""
    def cell(v) -> str:
        v = str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["File", "Folder", "Type", "Size", "Status", "Details", "New file"])
        for i in items:
            p = Path(i["path"])
            w.writerow([cell(x) for x in (p.name, p.parent, i["kind"], "" if i["size"] == "..." else i["size"],
                                          i["status"], i["detail"], i["output"])])


# --------------------------------------------------------------- self-test
def selftest(args):
    """Developer check run by the build: convert every file in a folder to every format and check that
    no output is a single flat color (which would mean the pixels were lost).

    Usage: "EF Image Tool.exe" --selftest <source folder> <new empty output folder>
    Exit code 0: all good. 1: failures (see selftest.txt). 2: wrong arguments. 3: output folder not empty.
    """
    from PIL import Image
    if len(args) != 2 or not Path(args[0]).is_dir():
        return 2
    src, out = Path(args[0]), Path(args[1])
    if out.exists() and any(out.iterdir()):
        return 3   # never writes over anything
    out.mkdir(parents=True, exist_ok=True)
    report = [f"HEIC through Windows: {winheic.check(Path(resource('assets/heic-check.heic')))}",
              f"RAW_OK={cv.RAW_OK}"]
    bad = 0
    if sys.platform == "win32":
        ok, line = _selftest_windows_decoder(src)
        bad += not ok
        report.append(line)
        ok, line = _selftest_notification_bindings()
        bad += not ok
        report.append(line)
    try:   # the update check needs secure connections (no connection is made here)
        import ssl
        ctx = ssl.create_default_context()
        report.append(f"OK   Update check: secure connections ready ({ssl.OPENSSL_VERSION}, "
                      f"{len(ctx.get_ca_certs()) if sys.platform == 'win32' else 'n/a'} certificates)")
    except Exception as e:  # noqa: BLE001 - every failure is listed in the report
        bad += 1
        report.append(f"FAIL Update check: {e!r}")
    for f, root in cv.scan([src], True):
        if f.suffix.lower() in winheic.HEIF_EXTS and sys.platform != "win32":
            report.append(f"SKIP {f.name}: HEIC photos are decoded by Windows, and this is not Windows")
            continue
        for fmt in cv.OUTPUT_FORMATS:
            s = cv.Settings(out_format=fmt, resize_mode="long_edge", long_edge=640,
                            output_mode="folder", output_folder=str(out))
            try:
                dest = cv.planned_destination(f, root, s)
                dest = dest.with_name(f"{f.suffix[1:]}_{dest.name}")
                try:
                    w, h, note = cv.convert_one(f, dest, s)
                except cv.MissingWindowsHeicCodecError as e:
                    report.append(f"SKIP {f.name} -> {fmt}: {e}")   # expected where Windows lacks the add-ons
                    continue
                with Image.open(dest) as o:
                    flat_out = o.convert("L").getextrema()
                if flat_out[0] == flat_out[1]:
                    if f.suffix.lower() in winheic.HEIF_EXTS:   # the HEIC sample is a gradient, never flat
                        raise ValueError(f"output is one flat color {flat_out[0]}")
                    with Image.open(f) as i:
                        flat_in = i.convert("L").getextrema()
                    if flat_in[0] != flat_in[1]:
                        raise ValueError(f"output is one flat color {flat_out[0]}")
                report.append(f"OK   {f.name} -> {dest.name} {w}x{h} {note}".rstrip())
            except Exception as e:  # noqa: BLE001 - every failure is listed in the report
                bad += 1
                report.append(f"FAIL {f.name} -> {fmt}: {e!r}")
    (out / "selftest.txt").write_text("\n".join(report), encoding="utf-8")
    return 1 if bad else 0


def _selftest_windows_decoder(src: Path):
    """Windows' own decoder, through the same loader HEIC photos use, must turn rotated-6.jpg (stored on its
    side, with EXIF orientation 6 and a red corner at the stored top left) upright. Proves the PyWinRT
    bindings are packaged and work. Returns (passed, report line)."""
    sample = src / "rotated-6.jpg"
    if not sample.exists():
        return False, "FAIL Windows decoder: rotated-6.jpg is missing from the samples"
    try:
        im = winheic.load_heic_via_windows(sample).convert("RGB")
        w, h = im.size
        right, left = im.getpixel((w - 4, 3)), im.getpixel((3, 3))
        upright = (w, h) == (240, 320) and right[0] > 180 and right[1] < 90 and left[0] < 180
        line = f"Windows decoder: rotated-6.jpg -> {w}x{h}, top right {right}, top left {left}"
        return upright, ("OK   " if upright else "FAIL ") + line
    except Exception as e:  # noqa: BLE001 - every failure is listed in the report
        return False, f"FAIL Windows decoder: {e!r}"


def _selftest_notification_bindings():
    """The Windows notification bindings must be in the program and work: build a notification's text
    (nothing is shown). Returns (passed, report line)."""
    def build():
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastNotification
        doc = XmlDocument()
        doc.load_xml("<toast><visual><binding template='ToastGeneric'><text>Self-test</text></binding>"
                     "</visual></toast>")
        ToastNotification(doc)
        return doc.get_xml()
    try:
        xml = winheic._run(build)
        return "Self-test" in xml, f"{'OK  ' if 'Self-test' in xml else 'FAIL'} Windows notifications: bindings work"
    except Exception as e:  # noqa: BLE001 - every failure is listed in the report
        return False, f"FAIL Windows notifications: {e!r}"


def main(paths=None, primary=None):
    """Show the window. paths: files from the command line. primary: the single-instance listener
    from launcher.py (None when the app runs without hand-off)."""
    setup_logging(APP_NAME, APP_VERSION)
    winheic.start_check(Path(resource("assets/heic-check.heic")))   # in the background; About... shows it
    if not cv.RAW_OK:
        log.warning("RAW support is off: %s", cv.RAW_ERROR)
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    app = QApplication([sys.argv[0]])   # file names are never read as Qt options
    install_qt_message_handler()
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(resource("assets/app.ico")))
    theme.load_fonts(ASSETS)
    w = MainWindow(primary)
    if primary is not None:
        bridge = PathBridge()
        bridge.received.connect(w.bring_forward)
        primary.start(bridge.received.emit)   # called on the listener thread, delivered on this one
    w.show()
    if paths:
        QTimer.singleShot(150, lambda: w.add_paths(paths))
    QTimer.singleShot(5000, w.maybe_check_updates)   # after the window is up, so it never slows the start
    sys.exit(app.exec())


if __name__ == "__main__":
    from launcher import run
    run()
