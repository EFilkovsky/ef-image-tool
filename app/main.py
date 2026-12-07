"""EF Image Tool - by Eyal Filkovsky (eyalf.com).

The window, the settings file, the worker threads and the self-test. Started by launcher.py, which first
hands the files to a copy that is already open.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMenu, QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSlider, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

import converter as cv
import theme
import winheic
from logsetup import install_qt_message_handler, log_dir, setup_logging
from version import APP_VERSION

log = logging.getLogger("ef")

APP_NAME = "EF Image Tool"
APP_TAGLINE = "Convert and resize pictures"   # one line under the name, as the style sheet asks
DONATE_URL = "https://paypal.me/filkove"
SITE_URL = "https://www.eyalf.com/"
APP_USER_MODEL_ID = "Filkovsky.EFImageTool"     # the installer's shortcuts carry the same ID
SETTINGS_VERSION = 2
WINDOW_FIRST, WINDOW_MIN = (1240, 800), (980, 640)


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


# -------------------------------------------------------------- config store
def clean_config(cfg) -> dict:
    """Keep only well-formed values, so a hand-edited, older or newer settings.json can't stop the app."""
    if not isinstance(cfg, dict):
        cfg = {}
    look = cfg.get("theme")
    if cfg.get("version") is None and look == "dark":
        look = "eyal"   # 1.0.1's dark look is closest to Eyal's Theme; the new "dark" is the plain graphite one
    out = {"version": SETTINGS_VERSION,
           "theme": theme.normalize_look(look),
           "text_size": theme.normalize_text_size(cfg.get("text_size")),
           "row_spacing": theme.normalize_spacing(cfg.get("row_spacing")),
           "calm": cfg.get("calm") if isinstance(cfg.get("calm"), bool) else True,
           "last": cv.Settings.from_dict(cfg.get("last")).to_dict(),
           "presets": {}}
    if isinstance(cfg.get("presets"), dict):
        out["presets"] = {str(k)[:80]: cv.Settings.from_dict(v).to_dict()
                          for k, v in cfg["presets"].items() if isinstance(v, dict)}
    for key in ("last_dir", "window"):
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


# -------------------------------------------------------------------- worker
class Worker(QObject):
    item_status = Signal(int, str, str)          # row, status, detail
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
                self._emit(self.item_status, row, "Skipped", "A file with this name is already there.")
                with self._counts_lock:
                    self.skipped += 1
            elif not self.cancel:
                self._emit(self.item_status, row, "Converting", "")
                with self._heavy if self._is_heavy(src) else contextlib.nullcontext():
                    w, h, note = cv.convert_one(src, dest, self.s)
                self._emit(self.item_status, row, "Done", f"{w:,} × {h:,} → {dest}" + (f" {note}" if note else ""))
                with self._counts_lock:
                    self.ok += 1
                    if not self.first_dir:
                        self.first_dir = str(dest.parent)
        except Exception as e:  # noqa: BLE001 - one bad file fails its own row, never the batch
            heic = isinstance(e, cv.MissingWindowsHeicCodecError)
            if heic:
                log.warning("Could not convert %s: %s", src, e)
            else:
                log.exception("Could not convert %s", src)
            self._emit(self.item_status, row, "Error", cv.friendly_error(e))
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
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, _e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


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
        self.items = []   # list of dicts: path, root
        self.keys = set()
        self.thread = None
        self.worker = None
        self.scanner = None
        self.pending_paths = []
        self.probe_threads = []
        self.last_out = ""
        self._closing = False
        self._incoming = []
        self._incoming_timer = QTimer(self)
        self._incoming_timer.setSingleShot(True)
        self._incoming_timer.setInterval(300)
        self._incoming_timer.timeout.connect(self._flush_incoming)
        self._dots = {k: theme.status_dot(theme.colors(ASSETS, "eyal")[k]) for k in ("ok", "warn", "error")}
        self._build()
        self._apply_settings(cv.Settings.from_dict(self.cfg.get("last")))
        self._refresh_presets()
        self.apply_look()
        self._restore_geometry()
        self._update_buttons()
        # Nothing shows a focus ring until the person presses Tab (the backdrop takes focus, not Tab).
        self.backdrop.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.backdrop.setFocus()

    # ----------------------------------------------------------- layout
    def _build(self):
        self.backdrop = theme.Backdrop(ASSETS, self.cfg["theme"])
        self.setCentralWidget(self.backdrop)
        self.message = QLabel(self.backdrop)
        self.message.setObjectName("Message")
        self.message.hide()
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(self.message.hide)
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
        for text, slot, tip in (("Settings...", self._open_settings, "Look, text size, row spacing and animations"),
                                ("About...", self._about, None),
                                ("Donate", self._donate, DONATE_URL)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if tip:
                b.setToolTip(tip)
            th.addWidget(b)
        v.addWidget(top)

        body = QHBoxLayout()
        body.setContentsMargins(20, 16, 20, 16)
        body.setSpacing(11)
        v.addLayout(body, 1)

        # ---- left column
        left = QVBoxLayout()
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
        self.btn_add_files.clicked.connect(self._pick_files)
        dr.addWidget(self.btn_add_files)
        self.btn_add_folder = QPushButton("Add folder...")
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
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([c.upper() for c in self.COLS])
        hh = self.table.horizontalHeader()
        # Fixed widths the person can drag. ResizeToContents re-measured every row on every change and
        # froze the window for seconds with a few thousand files.
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)   # widths: _fit_columns
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.doubleClicked.connect(lambda i: self._open_item(i.row()))
        ql.addWidget(self.table, 1)
        self.empty_lbl = QLabel("No pictures yet. Drop them on this window, or use Add files...")
        self.empty_lbl.setObjectName("Empty")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        ql.addWidget(self.empty_lbl, 1)
        left.addWidget(qp, 1)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.table, activated=self._remove_selected)

        sp = QFrame()
        sp.setObjectName("Card")
        sl = QVBoxLayout(sp)
        sl.setContentsMargins(13, 11, 13, 11)
        self.status_lbl = QLabel("Add pictures to get started.")
        self.status_lbl.setObjectName("Soft")
        self.status_lbl.setWordWrap(True)
        sl.addWidget(self.status_lbl)
        self.bar = QProgressBar()
        self.bar.setValue(0)
        sl.addWidget(self.bar)
        srow = QHBoxLayout()
        srow.setSpacing(9)
        srow.addStretch(1)
        self.btn_open_out = QPushButton("Open output folder")
        self.btn_open_out.clicked.connect(self._open_out)
        self.btn_clear = QPushButton("Clear list")
        self.btn_clear.clicked.connect(self._clear)
        self.btn_cancel = QPushButton("Stop")
        self.btn_cancel.setToolTip("Stop after the pictures being converted now")
        self.btn_cancel.clicked.connect(self._cancel)
        for b in (self.btn_open_out, self.btn_clear, self.btn_cancel):
            srow.addWidget(b)
        sl.addLayout(srow)
        left.addWidget(sp)
        body.addLayout(left, 135)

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
        self.fmt.addItems(list(cv.OUTPUT_FORMATS))
        self.fmt.currentTextChanged.connect(self._fmt_changed)
        r.addWidget(self.fmt)
        r.addStretch(1)
        cl.addLayout(r)
        r = QHBoxLayout()
        self.q_lbl = QLabel("Quality")
        r.addWidget(self.q_lbl)
        self.quality = QSlider(Qt.Orientation.Horizontal)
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
        for sb in (self.pct, self.ew, self.eh, self.le):
            sb.setFixedWidth(118)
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
        r.addWidget(self.out_edit, 1)
        self.btn_browse = QPushButton("Choose folder...")
        self.btn_browse.clicked.connect(self._browse_out)
        r.addWidget(self.btn_browse)
        ol.addLayout(r)
        self.mirror = QCheckBox("Keep the subfolders")
        ol.addWidget(self.mirror)
        r = QHBoxLayout()
        r.addWidget(QLabel("When a name is taken"))
        self.conflict = QComboBox()
        for label, key in (("Ask me", "ask"), ("Keep both (add a number)", "rename"),
                           ("Skip", "skip"), ("Replace the old file", "overwrite")):
            self.conflict.addItem(label, key)
        r.addWidget(self.conflict)
        r.addStretch(1)
        ol.addLayout(r)
        self.strip = QCheckBox("Remove all photo details (camera, date and place)")
        ol.addWidget(self.strip)
        self.keep_gps = QCheckBox("Keep where the photo was taken (GPS)")
        self.keep_gps.setToolTip("Off by default: shared pictures do not show where they were taken.")
        ol.addWidget(self.keep_gps)
        self.strip.toggled.connect(lambda on: self.keep_gps.setEnabled(not on))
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
        right_outer = QVBoxLayout()
        right_outer.setSpacing(11)
        right_outer.addWidget(scroll, 1)
        sr = QHBoxLayout()
        sr.addStretch(1)
        self.btn_start = QPushButton("Convert")
        self.btn_start.setObjectName("Primary")
        self.btn_start.clicked.connect(self._start)
        sr.addWidget(self.btn_start)
        right_outer.addLayout(sr)
        body.addLayout(right_outer, 100)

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
        self.donate_link.setOpenExternalLinks(True)
        fh.addWidget(self.donate_link)
        v.addWidget(foot)

        # buttons are reached with Tab; a mouse click does not leave a focus ring behind
        for b in self.findChildren(QPushButton) + self.findChildren(QCheckBox) + self.findChildren(QRadioButton):
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)   # the focus ring shows after Tab, not after a click
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        QShortcut(QKeySequence(QKeySequence.StandardKey.ZoomIn), self, activated=lambda: self._step_text(1))
        QShortcut(QKeySequence(QKeySequence.StandardKey.ZoomOut), self, activated=lambda: self._step_text(-1))
        QShortcut(QKeySequence("Ctrl+0"), self, activated=lambda: self.set_text_size("normal"))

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
        self.keep_gps.setEnabled(not s.strip_metadata)
        self._fmt_changed(self.fmt.currentText())
        self._resize_enable()
        self._out_enable()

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

    def _fmt_changed(self, f):
        lossy = f in ("JPG", "WebP")
        self.quality.setEnabled(lossy)
        self.q_lbl.setEnabled(lossy)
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
        if not lossy:
            self.quality.setToolTip("Quality applies to JPG and WebP only.")
        else:
            self.quality.setToolTip("")

    def _resize_enable(self, *_):
        i = self.rg.checkedId()
        self.pct.setEnabled(i == 1)
        for w in (self.ew, self.eh):
            w.setEnabled(i == 2)
        self.le.setEnabled(i == 3)
        self.no_enlarge.setEnabled(i != 0)

    def _out_enable(self, *_):
        f = self.o_folder.isChecked()
        self.out_edit.setEnabled(f)
        self.btn_browse.setEnabled(f)
        self.mirror.setEnabled(f)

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
        name = self.preset_box.currentText()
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
        self.donate_link.setText("Enjoying the app? " + link.format(DONATE_URL, "Donate on PayPal"))
        self._update_head()
        pad_v, pad_h, gap = theme.card_spacing(ASSETS, spacing)
        for f in self.findChildren(QFrame, "Card"):
            f.layout().setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        for col in self._columns:
            col.setSpacing(gap)
        for r in range(self.table.rowCount()):
            self._color_status(r)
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

    def add_paths(self, paths):
        """Add files and folders. While a batch runs or a folder is being read, they wait their turn."""
        paths = [p for p in paths if p]
        if not paths:
            return
        if self.thread is not None or self.scanner is not None:
            self.pending_paths.extend(paths)
            self.status_lbl.setText("These are added when the current work finishes.")
            return
        sc = Scanner(paths, self.chk_sub.isChecked(), self._output_folder_or_none())
        sc.found.connect(self._add_found)
        sc.done.connect(self._scan_done)
        self.scanner = sc
        self.status_lbl.setText("Looking for pictures...")
        self._update_buttons()
        threading.Thread(target=sc.run, name="scan", daemon=True).start()

    def _add_found(self, batch):
        new = []
        self.table.setUpdatesEnabled(False)
        try:
            for f, root, key in batch:
                if key in self.keys:
                    continue
                self.keys.add(key)
                row = self.table.rowCount()
                self.table.insertRow(row)
                disp = str(f.relative_to(root.parent)) if root is not None else f.name
                it = QTableWidgetItem(disp)
                it.setToolTip(str(f))
                font = it.font()
                font.setWeight(font.Weight.DemiBold)
                it.setFont(font)
                self.table.setItem(row, 0, it)
                self.table.setItem(row, 1, QTableWidgetItem(cv.kind_of(f)))
                self.table.setItem(row, 2, QTableWidgetItem("..."))
                self.table.setItem(row, 3, QTableWidgetItem("Waiting"))
                self._color_status(row)
                self.items.append({"path": f, "root": root})
                new.append((row, f))
        finally:
            self.table.setUpdatesEnabled(True)
        self._update_head()
        if new:
            self._probe(new)

    def _scan_done(self, total):
        self.scanner = None
        self._update_buttons()
        self._update_head()
        if total == 0:
            self.status_lbl.setText("No pictures EF Image Tool can open were found there.")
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
        it = self.table.item(row, 2)
        if it is not None:
            it.setText(text)

    def _update_head(self):
        n = len(self.items)
        kinds = []
        for i in self.items:
            k = cv.kind_of(i["path"])
            if k not in kinds:
                kinds.append(k)
        extra = f" ({', '.join(kinds[:6])}{'...' if len(kinds) > 6 else ''})" if kinds else ""
        self.queue_head.setText(f"Queue · {plural(n, 'file')}{extra}".upper())
        self.table.setVisible(n > 0)
        self.empty_lbl.setVisible(n == 0)
        if self.thread is None and self.scanner is None:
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

    def _remove_rows(self, rows):
        for r in sorted(set(rows), reverse=True):
            item = self.items.pop(r)
            self.keys.discard(os.path.normcase(os.path.realpath(item["path"])))
            self.table.removeRow(r)
        self._stop_probes()
        self._update_head()

    def _stop_probes(self):
        """Row numbers change when rows are removed: stop the probes and re-probe what is left."""
        self._stop_probes_all()
        pending = [(r, self.items[r]["path"]) for r in range(self.table.rowCount())
                   if self.table.item(r, 2) and self.table.item(r, 2).text() == "..."]
        if pending:
            QTimer.singleShot(200, lambda: self._probe(pending))

    def _stop_probes_all(self):
        for pr in self.probe_threads:
            pr.stop = True
        self.probe_threads = []

    def _remove_selected(self):
        if self.thread is None and self.scanner is None:
            self._remove_rows([i.row() for i in self.table.selectionModel().selectedRows()])

    def _table_menu(self, pos):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        if not rows:
            return
        m = QMenu(self)
        a1 = m.addAction("Open picture")
        a2 = m.addAction("Show in folder")
        a4 = m.addAction("Show error details...") if any(
            self.table.item(r, 3).text() == "Error" for r in rows) else None
        m.addSeparator()
        a3 = m.addAction("Remove from the list")
        a3.setEnabled(self.thread is None and self.scanner is None)
        act = m.exec(self.table.viewport().mapToGlobal(pos))
        m.deleteLater()   # a menu with a parent would otherwise stay in memory until the window closes
        if act is None:
            return
        if act == a1:
            self._open_item(rows[0])
        elif act == a2:
            self._show_in_folder(self.items[rows[0]]["path"])
        elif act == a3:
            self._remove_rows(rows)
        elif a4 is not None and act == a4:
            msgs = [f"{self.table.item(r, 0).text()}: {self.table.item(r, 3).toolTip()}"
                    for r in rows if self.table.item(r, 3).text() == "Error"]
            tell(self, "Why these could not be converted",
                 "\n\n".join(msgs) + "\n\nThe full details are in the log (About... > Open log folder).")

    @staticmethod
    def _show_in_folder(path: Path):
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(["explorer", "/select,", str(path)])  # noqa: S603,S607 - fixed program, list form
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _open_item(self, row):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.items[row]["path"])))

    def _clear(self):
        if self.thread is None and self.scanner is None:
            self._stop_probes_all()
            self.table.setRowCount(0)
            self.items.clear()
            self.keys.clear()
            self.bar.setValue(0)
            self.last_out = ""
            self._update_head()

    # ---------------------------------------------------------------- run
    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "Choose the output folder",
                                             self.out_edit.text() or self.cfg.get("last_dir", ""))
        if d:
            self.out_edit.setText(os.path.normpath(d))

    def _update_buttons(self):
        running, scanning = self.thread is not None, self.scanner is not None
        can_start = bool(self.items) and not running and not scanning
        self.btn_start.setEnabled(can_start)
        self.btn_start.setToolTip("" if can_start else
                                  "A batch is running." if running else
                                  "Wait until the list is ready." if scanning else "Add pictures first.")
        self.btn_clear.setEnabled(not running and not scanning and bool(self.items))
        self.btn_cancel.setEnabled(running and not (self.worker and self.worker.cancel))
        self.btn_open_out.setEnabled(bool(self.last_out) and not running)
        for b in (self.btn_add_files, self.btn_add_folder):
            b.setEnabled(not running)

    def _start(self):
        if not self.items or self.thread is not None or self.scanner is not None:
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
        self.thread.start()

    def _cancel(self):
        if self.worker:
            self.worker.cancel = True
            self.status_lbl.setText("Stopping after the pictures being converted now...")
            self._update_buttons()

    def _on_status(self, row, status, detail):
        it = self.table.item(row, 3)
        if it:
            it.setText(status)
            it.setToolTip(detail)
            self._color_status(row)

    def _on_progress(self, done, total, skipped, errors):
        self.bar.setValue(done)
        if self.worker is not None and not self.worker.cancel:
            self.status_lbl.setText(f"{done:,} of {total:,} · {skipped:,} skipped · {plural(errors, 'error')}")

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

    def _on_finished(self, ok, skipped, errors, cancelled, out_dir):
        missing_heic = self.worker.missing_heic if self.worker is not None else 0
        self.thread.quit()
        self.thread.wait()
        self.thread = None
        self.worker = None
        self.last_out = out_dir
        word = "Canceled" if cancelled else "Finished"
        self.status_lbl.setText(f"{word}: {ok:,} converted · {skipped:,} skipped · {plural(errors, 'error')}")
        for r in range(self.table.rowCount()):
            if self.table.item(r, 3).text() in ("Waiting", "Converting") and cancelled:
                self.table.item(r, 3).setText("Canceled")
                self._color_status(r)
        self._update_buttons()
        if self._closing:
            QTimer.singleShot(0, self.close)
            return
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

    def _open_out(self):
        if self.last_out:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_out))

    # -------------------------------------------------------------- misc
    def _donate(self):
        QDesktopServices.openUrl(QUrl(DONATE_URL))

    def _about(self):
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIconPixmap(self._logo_pixmap(self.cfg["theme"] == "light"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"{APP_NAME} {APP_VERSION}")
        heic = winheic.status() or "checking whether they work on this PC"
        raw = "on" if cv.RAW_OK else "off"
        box.setInformativeText(
            "Convert and resize pictures in batches.\n"
            "By Eyal Filkovsky, photographer and filmmaker. eyalf.com\n\n"
            "Free to use. If it saves you time, donations are welcome: paypal.me/filkove\n\n"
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
            folder = log_dir(APP_NAME)
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        elif clicked is lic:
            QDesktopServices.openUrl(QUrl.fromLocalFile(resource("THIRD-PARTY-NOTICES.txt")))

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
        self.cfg["last"] = self.current_settings().to_dict()
        self.cfg["window"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        save_config(self.cfg)
        if self.primary is not None:
            self.primary.close()
        super().closeEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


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
    sys.exit(app.exec())


if __name__ == "__main__":
    from launcher import run
    run()
