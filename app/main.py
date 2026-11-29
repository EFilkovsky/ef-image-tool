"""EF Image Tool - by Eyal Filkovsky (eyalf.com)."""
from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import (Qt, QObject, QThread, Signal, QUrl, QTimer, QSize)
from PySide6.QtGui import (QDesktopServices, QFont, QFontDatabase, QIcon, QPixmap,
                           QColor, QKeySequence, QShortcut, QAction)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QComboBox, QSlider, QSpinBox, QRadioButton, QCheckBox,
    QButtonGroup, QFrame, QTableWidget, QTableWidgetItem, QHeaderView,
    QProgressBar, QFileDialog, QLineEdit, QDialog, QMessageBox, QInputDialog,
    QAbstractItemView, QMenu, QSizePolicy,
)

import converter as cv
from converter import Settings

APP_NAME = "EF Image Tool"
APP_VERSION = "1.0.0"
DONATE_URL = "https://paypal.me/filkove"
SITE_URL = "https://www.eyalf.com/"
GOLD = "#AE9A64"


def resource(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    p = Path(base) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


CONFIG_FILE = config_dir() / "settings.json"

# --------------------------------------------------------------------- themes
THEMES = {
    "dark": dict(bg="#282828", panel="#323232", field="#1f1f1f", border="#444444",
                 border2="#5B5B5B", text="#F0F0F0", muted="#A1A1A1", btn="#3D3D3D",
                 drop="#2E2C27", sel="#4a4434", ok="#8FC98A", warn="#FFCB05", err="#ED5A5F"),
    "light": dict(bg="#E9E9E9", panel="#F7F7F7", field="#FFFFFF", border="#CFCFCF",
                  border2="#A1A1A1", text="#232323", muted="#5B5B5B", btn="#E2E2E2",
                  drop="#F3EEE2", sel="#E4DBC4", ok="#2E7D32", warn="#9A6B00", err="#C62828"),
}


def stylesheet(t: dict) -> str:
    A = resource("assets").replace("\\", "/")
    return f"""
    QWidget {{ background:{t['bg']}; color:{t['text']}; font-family:'Open Sans'; font-size:10pt; }}
    QLabel {{ background:transparent; }}
    #TopBar, #Footer {{ background:{t['panel']}; }}
    #TopBar {{ border-bottom:1px solid {GOLD}; }}
    #AppTitle {{ font-family:'Jura'; font-size:16pt; font-weight:700; }}
    #ByLine, #FooterLink {{ color:{GOLD}; }}
    #Footer QLabel {{ color:{t['muted']}; font-size:9pt; }}
    QFrame#Panel {{ background:{t['panel']}; border:1px solid {t['border']}; border-radius:6px; }}
    QFrame#Panel QWidget {{ background:{t['panel']}; }}
    QLabel#Heading {{ color:{GOLD}; font-family:'Jura'; font-weight:700; font-size:10pt;
                     letter-spacing:1px; }}
    QFrame#Drop {{ background:{t['drop']}; border:2px dashed {GOLD}; border-radius:8px; }}
    QFrame#Drop QWidget {{ background:transparent; }}
    QFrame#Drop[hover="true"] {{ border:2px solid {GOLD}; }}
    QPushButton {{ background:{t['btn']}; border:1px solid {t['border2']}; border-radius:4px;
                  padding:5px 12px; }}
    QPushButton:hover {{ border-color:{GOLD}; }}
    QPushButton:disabled {{ color:{t['muted']}; }}
    QPushButton#Primary {{ background:{GOLD}; border:1px solid {GOLD}; color:#323232;
                          font-family:'Jura'; font-weight:700; font-size:13pt; padding:8px 30px; }}
    QPushButton#Primary:hover {{ background:#323232; color:{GOLD}; }}
    QPushButton#Primary:disabled {{ background:{t['btn']}; color:{t['muted']}; border-color:{t['border2']}; }}
    QPushButton#Donate {{ background:transparent; color:{GOLD}; border:1px solid {GOLD}; }}
    QPushButton#Donate:hover {{ background:{GOLD}; color:#323232; }}
    QComboBox, QSpinBox, QLineEdit {{ background:{t['field']}; border:1px solid {t['border2']};
                  border-radius:4px; padding:3px 6px; selection-background-color:{GOLD}; }}
    QSpinBox::up-button, QSpinBox::down-button {{ width:16px; border:none; background:transparent; }}
    QSpinBox::up-arrow {{ image:url({A}/up_gray.png); width:10px; height:6px; }}
    QSpinBox::down-arrow {{ image:url({A}/down_gray.png); width:10px; height:6px; }}
    QSpinBox::up-arrow:hover {{ image:url({A}/up_gold.png); }}
    QSpinBox::down-arrow:hover {{ image:url({A}/down_gold.png); }}
    QComboBox::drop-down {{ border:none; width:20px; }}
    QComboBox::down-arrow {{ image:url({A}/down_gold.png); width:10px; height:6px; }}
    QComboBox:focus, QSpinBox:focus, QLineEdit:focus {{ border-color:{GOLD}; }}
    QComboBox QAbstractItemView {{ background:{t['field']}; selection-background-color:{GOLD};
                  selection-color:#232323; }}
    QSlider::groove:horizontal {{ height:4px; background:{t['border2']}; border-radius:2px; }}
    QSlider::sub-page:horizontal {{ background:{GOLD}; border-radius:2px; }}
    QSlider::handle:horizontal {{ background:{GOLD}; width:14px; margin:-6px 0; border-radius:7px; }}
    QCheckBox, QRadioButton {{ spacing:6px; background:transparent; }}
    QCheckBox::indicator, QRadioButton::indicator {{ width:13px; height:13px;
                  border:1px solid #8C8B8B; background:{t['field']}; }}
    QCheckBox::indicator {{ border-radius:2px; }}
    QRadioButton::indicator {{ border-radius:7px; }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background:{GOLD};
                  border-color:{GOLD}; }}
    QCheckBox:disabled, QRadioButton:disabled {{ color:{t['muted']}; }}
    QTableWidget {{ background:{t['panel']}; border:none; gridline-color:{t['border']};
                   selection-background-color:{t['sel']}; selection-color:{t['text']}; }}
    QHeaderView::section {{ background:{t['panel']}; color:{t['muted']}; border:none;
                   border-bottom:1px solid {t['border']}; padding:4px; }}
    QTableCornerButton::section {{ background:{t['panel']}; border:none; }}
    QProgressBar {{ background:{t['btn']}; border:none; border-radius:4px; height:10px;
                   text-align:center; color:transparent; }}
    QProgressBar::chunk {{ background:{GOLD}; border-radius:4px; }}
    QScrollBar:vertical {{ background:{t['panel']}; width:10px; }}
    QScrollBar::handle:vertical {{ background:{t['border2']}; border-radius:4px; min-height:24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
    QMenu {{ background:{t['panel']}; border:1px solid {t['border2']}; }}
    QMenu::item:selected {{ background:{GOLD}; color:#232323; }}
    QToolTip {{ background:{t['panel']}; color:{t['text']}; border:1px solid {GOLD}; }}
    """


# -------------------------------------------------------------- config store
def load_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict):
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


# ------------------------------------------------------------ conflict dialog
class ConflictDialog(QDialog):
    def __init__(self, parent, dest: Path, remaining: int):
        super().__init__(parent)
        self.setWindowTitle("File already exists")
        self.choice = "skip"
        lay = QVBoxLayout(self)
        msg = QLabel(f"<b>{dest.name}</b> already exists in<br>{dest.parent}"
                     "<br><br>What would you like to do?")
        msg.setWordWrap(True)
        lay.addWidget(msg)
        self.apply_all = QCheckBox(f"Do this for all remaining conflicts")
        lay.addWidget(self.apply_all)
        row = QHBoxLayout()
        for label, key in (("Overwrite", "overwrite"), ("Skip", "skip"),
                           ("Keep both (add number)", "rename")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self._pick(k))
            row.addWidget(b)
        lay.addLayout(row)

    def _pick(self, k):
        self.choice = k
        self.accept()


# -------------------------------------------------------------------- worker
class Worker(QObject):
    item_status = Signal(int, str, str)       # row, status, detail
    progress = Signal(int, int, int, int)     # done, total, skipped, errors
    ask_conflict = Signal(str, int)           # dest path, remaining
    finished = Signal(int, int, int, bool, str)  # ok, skipped, errors, cancelled, first_out_dir

    def __init__(self, jobs, settings: Settings):
        super().__init__()
        self.jobs = jobs  # list of (row, src Path, root Path|None)
        self.s = settings
        self.cancel = False
        self._conflict_lock = threading.Lock()
        self._answer = None
        self._answer_evt = threading.Event()
        self._sticky = None
        self._reserved = set()
        self._reserve_lock = threading.Lock()
        self._counts_lock = threading.Lock()
        self.done = self.skipped = self.errors = self.ok = 0
        self.first_dir = ""

    def provide_answer(self, choice, apply_all):
        if apply_all:
            self._sticky = choice
        self._answer = choice
        self._answer_evt.set()

    def _resolve(self, dest: Path, remaining: int):
        """Return final destination path or None to skip."""
        with self._conflict_lock:
            with self._reserve_lock:
                exists = dest.exists() or os.path.normcase(str(dest)) in self._reserved
            if exists:
                mode = self.s.conflict if self.s.conflict != "ask" else self._sticky
                if mode is None:
                    self._answer_evt.clear()
                    self.ask_conflict.emit(str(dest), remaining)
                    self._answer_evt.wait()
                    mode = self._answer
                if mode == "skip":
                    return None
                if mode == "rename":
                    with self._reserve_lock:
                        i = 1
                        while True:
                            cand = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
                            if not cand.exists() and os.path.normcase(str(cand)) not in self._reserved:
                                dest = cand
                                break
                            i += 1
            with self._reserve_lock:
                self._reserved.add(os.path.normcase(str(dest)))
            return dest

    def _do(self, job, idx, total):
        row, src, root = job
        if self.cancel:
            return
        try:
            dest = cv.planned_destination(src, root, self.s)
            dest = self._resolve(dest, total - idx)
            if dest is None:
                self.item_status.emit(row, "Skipped", "File already exists")
                with self._counts_lock:
                    self.skipped += 1
            else:
                if self.cancel:
                    return
                self.item_status.emit(row, "Converting", "")
                w, h = cv.convert_one(src, dest, self.s)
                self.item_status.emit(row, "Done", f"{w}×{h} → {dest}")
                with self._counts_lock:
                    self.ok += 1
                    if not self.first_dir:
                        self.first_dir = str(dest.parent)
        except Exception as e:
            self.item_status.emit(row, "Error", f"{type(e).__name__}: {e}")
            with self._counts_lock:
                self.errors += 1
        finally:
            with self._counts_lock:
                self.done += 1
                self.progress.emit(self.done, total, self.skipped, self.errors)

    def run(self):
        total = len(self.jobs)
        workers = max(1, min(4, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(self._do, j, i, total) for i, j in enumerate(self.jobs)]
            for f in futs:
                f.result()
        self.finished.emit(self.ok, self.skipped, self.errors, self.cancel, self.first_dir)


class Prober(QObject):
    sized = Signal(int, str)

    def __init__(self, items):
        super().__init__()
        self.items = items
        self.stop = False

    def run(self):
        for row, path in self.items:
            if self.stop:
                return
            s = cv.probe_size(path)
            self.sized.emit(row, f"{s[0]}×{s[1]}" if s else "?")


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

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


def panel(title: str):
    f = QFrame()
    f.setObjectName("Panel")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(12, 10, 12, 12)
    lay.setSpacing(6)
    h = QLabel(title.upper())
    h.setObjectName("Heading")
    lay.addWidget(h)
    return f, lay, h


# ------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    COLS = ("File", "Type", "Size", "Status")

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource("assets/app.ico")))
        self.resize(1100, 720)
        self.setAcceptDrops(True)
        self.cfg = load_config()
        self.theme = self.cfg.get("theme", "dark")
        self.items = []   # list of dicts: path, root
        self.keys = set()
        self.thread = None
        self.worker = None
        self.probe_threads = []
        self._build()
        self._apply_settings(Settings.from_dict(self.cfg.get("last", {})))
        self._refresh_presets()
        self._apply_theme()

    # ----------------------------------------------------------- layout
    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # top bar
        top = QWidget(); top.setObjectName("TopBar")
        th = QHBoxLayout(top); th.setContentsMargins(14, 8, 14, 8)
        self.logo = QLabel()
        th.addWidget(self.logo)
        tcol = QVBoxLayout(); tcol.setSpacing(0)
        t1 = QLabel(APP_NAME); t1.setObjectName("AppTitle")
        t2 = QLabel("by Eyal Filkovsky"); t2.setObjectName("ByLine")
        tcol.addWidget(t1); tcol.addWidget(t2)
        th.addLayout(tcol)
        th.addStretch(1)
        th.addWidget(QLabel("Preset"))
        self.preset_box = QComboBox(); self.preset_box.setMinimumWidth(150)
        self.preset_box.activated.connect(self._load_preset)
        th.addWidget(self.preset_box)
        b = QPushButton("Save preset"); b.clicked.connect(self._save_preset); th.addWidget(b)
        b = QPushButton("Delete"); b.setToolTip("Delete the selected preset")
        b.clicked.connect(self._delete_preset); th.addWidget(b)
        self.theme_btn = QPushButton(); self.theme_btn.clicked.connect(self._toggle_theme)
        th.addWidget(self.theme_btn)
        b = QPushButton("About"); b.clicked.connect(self._about); th.addWidget(b)
        b = QPushButton("♥ Donate"); b.setObjectName("Donate")
        b.setToolTip(DONATE_URL); b.clicked.connect(self._donate); th.addWidget(b)
        v.addWidget(top)

        body = QHBoxLayout(); body.setContentsMargins(12, 12, 12, 12); body.setSpacing(12)
        v.addLayout(body, 1)

        # ---- left column
        left = QVBoxLayout(); left.setSpacing(10)
        self.drop = DropFrame(); self.drop.dropped.connect(self.add_paths)
        dl = QVBoxLayout(self.drop); dl.setContentsMargins(12, 14, 12, 14)
        lab = QLabel("Drag files or folders here"); lab.setAlignment(Qt.AlignCenter)
        dl.addWidget(lab)
        dr = QHBoxLayout(); dr.addStretch(1)
        b = QPushButton("Add files"); b.clicked.connect(self._pick_files); dr.addWidget(b)
        b = QPushButton("Add folder"); b.clicked.connect(self._pick_folder); dr.addWidget(b)
        self.chk_sub = QCheckBox("Include subfolders"); dr.addSpacing(8); dr.addWidget(self.chk_sub)
        dr.addStretch(1); dl.addLayout(dr)
        left.addWidget(self.drop)

        qp, ql, self.queue_head = panel("Queue — 0 files")
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(self.COLS)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.doubleClicked.connect(lambda i: self._open_item(i.row()))
        ql.addWidget(self.table)
        left.addWidget(qp, 1)
        QShortcut(QKeySequence.Delete, self.table, activated=self._remove_selected)

        sp = QFrame(); sp.setObjectName("Panel")
        sl = QVBoxLayout(sp); sl.setContentsMargins(12, 10, 12, 12)
        srow = QHBoxLayout()
        self.status_lbl = QLabel("Add images to get started.")
        srow.addWidget(self.status_lbl, 1)
        self.btn_open_out = QPushButton("Open output folder"); self.btn_open_out.setEnabled(False)
        self.btn_open_out.clicked.connect(self._open_out)
        self.btn_clear = QPushButton("Clear"); self.btn_clear.clicked.connect(self._clear)
        self.btn_cancel = QPushButton("Cancel"); self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        for b in (self.btn_open_out, self.btn_clear, self.btn_cancel):
            srow.addWidget(b)
        sl.addLayout(srow)
        self.bar = QProgressBar(); self.bar.setFixedHeight(10); self.bar.setValue(0)
        sl.addWidget(self.bar)
        left.addWidget(sp)
        body.addLayout(left, 135)

        # ---- right column
        right = QVBoxLayout(); right.setSpacing(10)
        cp, cl, _ = panel("Convert to")
        r = QHBoxLayout(); r.addWidget(QLabel("Format"))
        self.fmt = QComboBox(); self.fmt.addItems(list(cv.OUTPUT_FORMATS))
        self.fmt.currentTextChanged.connect(self._fmt_changed)
        r.addWidget(self.fmt); r.addStretch(1); cl.addLayout(r)
        r = QHBoxLayout(); self.q_lbl = QLabel("Quality"); r.addWidget(self.q_lbl)
        self.quality = QSlider(Qt.Horizontal); self.quality.setRange(1, 100)
        self.q_val = QLabel("85"); self.q_val.setMinimumWidth(26)
        self.quality.valueChanged.connect(lambda x: self.q_val.setText(str(x)))
        r.addWidget(self.quality, 1); r.addWidget(self.q_val); cl.addLayout(r)
        self.fmt_note = QLabel(); self.fmt_note.setWordWrap(True)
        self.fmt_note.setStyleSheet("color:#8C8B8B; font-size:9pt;")
        cl.addWidget(self.fmt_note)
        right.addWidget(cp)

        rp, rl, _ = panel("Resize")
        self.rg = QButtonGroup(self)
        g = QGridLayout(); g.setHorizontalSpacing(8); g.setVerticalSpacing(6)
        self.r_none = QRadioButton("None"); self.r_pct = QRadioButton("Percent")
        self.r_exact = QRadioButton("Fit inside"); self.r_long = QRadioButton("Max long edge")
        for i, rb in enumerate((self.r_none, self.r_pct, self.r_exact, self.r_long)):
            self.rg.addButton(rb, i)
        self.pct = QSpinBox(); self.pct.setRange(1, 1000); self.pct.setSuffix(" %")
        self.ew = QSpinBox(); self.ew.setRange(1, 65000); self.ew.setPrefix("W ")
        self.eh = QSpinBox(); self.eh.setRange(1, 65000); self.eh.setPrefix("H ")
        self.lock = QLabel("")
        self.r_exact.setToolTip("Shrinks or grows the image to fit inside W × H.\n"
                                "Proportions are always kept — images are never stretched.")
        self.le = QSpinBox(); self.le.setRange(1, 65000); self.le.setSuffix(" px")
        for sb in (self.pct, self.ew, self.eh, self.le):
            sb.setFixedWidth(110)
        g.addWidget(self.r_none, 0, 0)
        g.addWidget(self.r_pct, 1, 0); g.addWidget(self.pct, 1, 1)
        g.addWidget(self.r_exact, 2, 0)
        er = QHBoxLayout(); er.addWidget(self.ew); er.addWidget(QLabel("×")); er.addWidget(self.eh)
        er.addWidget(self.lock); er.addStretch(1)
        g.addLayout(er, 2, 1)
        g.addWidget(self.r_long, 3, 0); g.addWidget(self.le, 3, 1, Qt.AlignLeft)
        g.setColumnStretch(1, 1)
        rl.addLayout(g)
        pr = QHBoxLayout()
        for name, px in cv.RESIZE_PRESETS.items():
            b = QPushButton(name); b.setToolTip(f"Max long edge {px} px")
            b.clicked.connect(lambda _=False, p=px: self._quick_size(p))
            pr.addWidget(b)
        pr.addStretch(1); rl.addLayout(pr)
        self.no_enlarge = QCheckBox("Don't enlarge smaller images")
        rl.addWidget(self.no_enlarge)
        self.rg.idToggled.connect(self._resize_enable)
        right.addWidget(rp)

        op, ol, _ = panel("Output")
        self.og = QButtonGroup(self)
        self.o_beside = QRadioButton("Next to originals")
        self.o_folder = QRadioButton("Folder")
        self.og.addButton(self.o_beside, 0); self.og.addButton(self.o_folder, 1)
        ol.addWidget(self.o_beside)
        r = QHBoxLayout(); r.addWidget(self.o_folder)
        self.out_edit = QLineEdit(); self.out_edit.setPlaceholderText("Choose a folder…")
        r.addWidget(self.out_edit, 1)
        self.btn_browse = QPushButton("Browse"); self.btn_browse.clicked.connect(self._browse_out)
        r.addWidget(self.btn_browse); ol.addLayout(r)
        self.mirror = QCheckBox("Mirror subfolder structure"); ol.addWidget(self.mirror)
        r = QHBoxLayout(); r.addWidget(QLabel("If file exists"))
        self.conflict = QComboBox()
        for label, key in (("Ask me", "ask"), ("Keep both (add number)", "rename"),
                           ("Skip", "skip"), ("Overwrite", "overwrite")):
            self.conflict.addItem(label, key)
        r.addWidget(self.conflict); r.addStretch(1); ol.addLayout(r)
        self.strip = QCheckBox("Strip photo details (EXIF / GPS)"); ol.addWidget(self.strip)
        self.og.idToggled.connect(self._out_enable)
        right.addWidget(op)

        right.addStretch(1)
        sr = QHBoxLayout(); sr.addStretch(1)
        self.btn_start = QPushButton("START"); self.btn_start.setObjectName("Primary")
        self.btn_start.clicked.connect(self._start)
        sr.addWidget(self.btn_start); right.addLayout(sr)
        body.addLayout(right, 100)

        # footer
        foot = QWidget(); foot.setObjectName("Footer")
        fh = QHBoxLayout(foot); fh.setContentsMargins(14, 5, 14, 5)
        site = QLabel(f'<a href="{SITE_URL}" style="color:#8C8B8B;text-decoration:none">'
                      'eyalf.com</a> · Photographer / Filmmaker')
        site.setOpenExternalLinks(True)
        fh.addWidget(site); fh.addStretch(1)
        don = QLabel(f'Enjoying the app? Donate at <a href="{DONATE_URL}" style="color:{GOLD};'
                     'text-decoration:none">paypal.me/filkove</a>')
        don.setOpenExternalLinks(True)
        fh.addWidget(don)
        v.addWidget(foot)

    # ----------------------------------------------------- settings <-> UI
    def _apply_settings(self, s: Settings):
        self.fmt.setCurrentText(s.out_format)
        self.quality.setValue(s.quality)
        {"none": self.r_none, "percent": self.r_pct, "exact": self.r_exact,
         "long_edge": self.r_long}.get(s.resize_mode, self.r_none).setChecked(True)
        self.pct.setValue(s.percent); self.ew.setValue(s.width); self.eh.setValue(s.height)
        self.le.setValue(s.long_edge)
        self.no_enlarge.setChecked(s.no_enlarge)
        (self.o_beside if s.output_mode == "beside" else self.o_folder).setChecked(True)
        self.out_edit.setText(s.output_folder)
        self.mirror.setChecked(s.mirror_subfolders)
        self.chk_sub.setChecked(s.include_subfolders)
        i = self.conflict.findData(s.conflict); self.conflict.setCurrentIndex(max(0, i))
        self.strip.setChecked(s.strip_metadata)
        self._fmt_changed(self.fmt.currentText()); self._resize_enable(); self._out_enable()

    def current_settings(self) -> Settings:
        modes = {0: "none", 1: "percent", 2: "exact", 3: "long_edge"}
        return Settings(
            out_format=self.fmt.currentText(), quality=self.quality.value(),
            resize_mode=modes.get(self.rg.checkedId(), "none"), percent=self.pct.value(),
            width=self.ew.value(), height=self.eh.value(),
            long_edge=self.le.value(), no_enlarge=self.no_enlarge.isChecked(),
            output_mode="beside" if self.o_beside.isChecked() else "folder",
            output_folder=self.out_edit.text().strip(),
            mirror_subfolders=self.mirror.isChecked(),
            include_subfolders=self.chk_sub.isChecked(),
            conflict=self.conflict.currentData(), strip_metadata=self.strip.isChecked())

    def _fmt_changed(self, f):
        lossy = f in ("JPG", "WebP")
        self.quality.setEnabled(lossy); self.q_lbl.setEnabled(lossy)
        notes = {
            "JPG": "Smallest photos. Transparency is filled with white.",
            "PNG": "Lossless, keeps transparency.",
            "BMP": "Uncompressed Windows bitmap.",
            "GIF": "256 colors. Animated GIFs stay animated.",
            "WebP": "Small web images. Quality 100 = lossless.",
            "TIFF": "Lossless (LZW), good for print and archiving.",
            "ICO": "Windows icon, sizes 16–256 px built in.",
        }
        self.fmt_note.setText(notes.get(f, ""))

    def _resize_enable(self, *_):
        i = self.rg.checkedId()
        self.pct.setEnabled(i == 1)
        for w in (self.ew, self.eh, self.lock):
            w.setEnabled(i == 2)
        self.le.setEnabled(i == 3)
        self.no_enlarge.setEnabled(i != 0)

    def _out_enable(self, *_):
        f = self.o_folder.isChecked()
        self.out_edit.setEnabled(f); self.btn_browse.setEnabled(f); self.mirror.setEnabled(f)

    def _quick_size(self, px):
        self.r_long.setChecked(True); self.le.setValue(px)

    # ------------------------------------------------------------ presets
    def _refresh_presets(self, select=None):
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        self.preset_box.addItem("— choose —")
        for name in sorted(self.cfg.get("presets", {})):
            self.preset_box.addItem(name)
        if select:
            self.preset_box.setCurrentText(select)
        self.preset_box.blockSignals(False)

    def _load_preset(self, idx):
        name = self.preset_box.itemText(idx)
        p = self.cfg.get("presets", {}).get(name)
        if p:
            self._apply_settings(Settings.from_dict(p))

    def _save_preset(self):
        cur = self.preset_box.currentText()
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:",
                                        text="" if cur.startswith("—") else cur)
        name = name.strip()
        if ok and name:
            self.cfg.setdefault("presets", {})[name] = self.current_settings().to_dict()
            save_config(self.cfg)
            self._refresh_presets(select=name)

    def _delete_preset(self):
        name = self.preset_box.currentText()
        if name in self.cfg.get("presets", {}):
            if QMessageBox.question(self, "Delete preset", f"Delete preset “{name}”?") \
                    == QMessageBox.Yes:
                del self.cfg["presets"][name]
                save_config(self.cfg)
                self._refresh_presets()

    # -------------------------------------------------------------- theme
    def _apply_theme(self):
        QApplication.instance().setStyleSheet(stylesheet(THEMES[self.theme]))
        self.theme_btn.setText("☀ Light" if self.theme == "dark" else "☾ Dark")
        self.theme_btn.setToolTip("Switch theme")
        f = "logo_header.png" if self.theme == "dark" else "logo_header_dark.png"
        self.logo.setPixmap(QPixmap(resource(f"assets/{f}")).scaledToHeight(
            44, Qt.SmoothTransformation))
        for r in range(self.table.rowCount()):
            self._color_status(r)

    def _toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.cfg["theme"] = self.theme
        save_config(self.cfg)
        self._apply_theme()

    # --------------------------------------------------------------- queue
    def _pick_files(self):
        exts = " ".join(f"*{e}" for e in sorted(cv.INPUT_EXTS))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add images", self.cfg.get("last_dir", ""),
            f"Images ({exts});;All files (*.*)")
        if files:
            self.cfg["last_dir"] = str(Path(files[0]).parent)
            self.add_paths(files)

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add folder", self.cfg.get("last_dir", ""))
        if d:
            self.cfg["last_dir"] = d
            self.add_paths([d])

    def add_paths(self, paths):
        if self.thread is not None:
            QMessageBox.information(self, APP_NAME, "Please wait for the current batch to finish.")
            return
        new = []
        for f, root in cv.scan(paths, self.chk_sub.isChecked()):
            key = os.path.normcase(str(f.resolve()))
            if key in self.keys:
                continue
            self.keys.add(key)
            row = self.table.rowCount()
            self.table.insertRow(row)
            disp = str(f.relative_to(root.parent)) if root is not None else f.name
            it = QTableWidgetItem(disp); it.setToolTip(str(f))
            self.table.setItem(row, 0, it)
            self.table.setItem(row, 1, QTableWidgetItem(cv.kind_of(f)))
            self.table.setItem(row, 2, QTableWidgetItem("…"))
            self.table.setItem(row, 3, QTableWidgetItem("Waiting"))
            self._color_status(row)
            self.items.append({"path": f, "root": root})
            new.append((row, f))
        if not new and paths:
            self.status_lbl.setText("No new supported images found.")
        self._update_head()
        if new:
            self._probe(new)

    def _probe(self, items):
        pr = Prober(items)
        pr.sized.connect(lambda r, t, pr=pr: None if pr.stop else self._set_size(r, t))
        self.probe_threads.append(pr)
        def run():
            try:
                pr.run()
            finally:
                pr.done = True
        threading.Thread(target=run, daemon=True).start()
        self.probe_threads = [p for p in self.probe_threads if not getattr(p, "done", False)]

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
        extra = f" ({', '.join(kinds[:6])}{'…' if len(kinds) > 6 else ''})" if kinds else ""
        self.queue_head.setText(f"QUEUE — {n} FILE{'S' if n != 1 else ''}{extra}")
        if n and self.thread is None:
            self.status_lbl.setText(f"{n} file{'s' if n != 1 else ''} ready.")
        elif not n:
            self.status_lbl.setText("Add images to get started.")

    def _color_status(self, row):
        it = self.table.item(row, 3)
        if it is None:
            return
        t = THEMES[self.theme]
        c = {"Done": t["ok"], "Converting": t["warn"], "Error": t["err"],
             "Skipped": t["muted"], "Waiting": t["muted"]}.get(it.text(), t["text"])
        it.setForeground(QColor(c))

    def _remove_rows(self, rows):
        for r in sorted(set(rows), reverse=True):
            item = self.items.pop(r)
            self.keys.discard(os.path.normcase(str(item["path"].resolve())))
            self.table.removeRow(r)
        self._stop_probes()
        self._update_head()

    def _stop_probes(self):
        for pr in list(self.probe_threads):
            pr.stop = True
        self.probe_threads = []
        # re-probe remaining unknown sizes
        pending = [(r, self.items[r]["path"]) for r in range(self.table.rowCount())
                   if self.table.item(r, 2) and self.table.item(r, 2).text() == "…"]
        if pending:
            QTimer.singleShot(200, lambda: self._probe(pending))

    def _remove_selected(self):
        if self.thread is None:
            self._remove_rows([i.row() for i in self.table.selectionModel().selectedRows()])

    def _table_menu(self, pos):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        if not rows:
            return
        m = QMenu(self)
        a1 = m.addAction("Open image"); a2 = m.addAction("Show in folder")
        a4 = m.addAction("Show error details") if any(
            self.table.item(r, 3).text() == "Error" for r in rows) else None
        m.addSeparator()
        a3 = m.addAction("Remove from queue"); a3.setEnabled(self.thread is None)
        act = m.exec(self.table.viewport().mapToGlobal(pos))
        if act == a1:
            self._open_item(rows[0])
        elif act == a2:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.items[rows[0]]["path"].parent)))
        elif act == a3:
            self._remove_rows(rows)
        elif a4 is not None and act == a4:
            msgs = [f"{self.table.item(r, 0).text()}:\n  {self.table.item(r, 3).toolTip()}"
                    for r in rows if self.table.item(r, 3).text() == "Error"]
            QMessageBox.warning(self, "Errors", "\n\n".join(msgs))

    def _open_item(self, row):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.items[row]["path"])))

    def _clear(self):
        if self.thread is None:
            self._stop_probes_all()
            self.table.setRowCount(0); self.items.clear(); self.keys.clear()
            self.bar.setValue(0); self.btn_open_out.setEnabled(False)
            self._update_head()

    def _stop_probes_all(self):
        for pr in list(self.probe_threads):
            pr.stop = True
        self.probe_threads = []

    # ---------------------------------------------------------------- run
    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder",
                                             self.out_edit.text() or self.cfg.get("last_dir", ""))
        if d:
            self.out_edit.setText(os.path.normpath(d))

    def _start(self):
        if not self.items:
            QMessageBox.information(self, APP_NAME, "Add some images first.")
            return
        s = self.current_settings()
        if s.output_mode == "folder" and not s.output_folder:
            self._browse_out()
            s = self.current_settings()
            if not s.output_folder:
                return
        self.cfg["last"] = s.to_dict(); save_config(self.cfg)
        jobs = []
        for r, it in enumerate(self.items):
            self.table.item(r, 3).setText("Waiting"); self.table.item(r, 3).setToolTip("")
            self._color_status(r)
            jobs.append((r, it["path"], it["root"]))
        self.bar.setMaximum(len(jobs)); self.bar.setValue(0)
        self.thread = QThread()
        self.worker = Worker(jobs, s)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.item_status.connect(self._on_status)
        self.worker.progress.connect(self._on_progress)
        self.worker.ask_conflict.connect(self._on_conflict)
        self.worker.finished.connect(self._on_finished)
        self._set_running(True)
        self.status_lbl.setText(f"0 of {len(jobs)}")
        self.thread.start()

    def _set_running(self, on):
        self.btn_start.setEnabled(not on); self.btn_cancel.setEnabled(on)
        self.btn_clear.setEnabled(not on); self.drop.setEnabled(not on)

    def _cancel(self):
        if self.worker:
            self.worker.cancel = True
            self.status_lbl.setText("Cancelling…")

    def _on_status(self, row, status, detail):
        it = self.table.item(row, 3)
        if it:
            it.setText(status); it.setToolTip(detail); self._color_status(row)
            if status == "Converting":
                self.table.scrollToItem(it)

    def _on_progress(self, done, total, skipped, errors):
        self.bar.setValue(done)
        self.status_lbl.setText(f"{done} of {total} · {skipped} skipped · {errors} error"
                                f"{'s' if errors != 1 else ''}")

    def _on_conflict(self, dest, remaining):
        dlg = ConflictDialog(self, Path(dest), remaining)
        dlg.exec()
        self.worker.provide_answer(dlg.choice, dlg.apply_all.isChecked())

    def _on_finished(self, ok, skipped, errors, cancelled, first_dir):
        self.thread.quit(); self.thread.wait()
        self.thread = None; self.worker = None
        self._set_running(False)
        self.last_out = first_dir
        self.btn_open_out.setEnabled(bool(first_dir))
        word = "Cancelled" if cancelled else "Finished"
        self.status_lbl.setText(f"{word}: {ok} converted · {skipped} skipped · {errors} error"
                                f"{'s' if errors != 1 else ''}")
        for r in range(self.table.rowCount()):
            if self.table.item(r, 3).text() in ("Waiting", "Converting") and cancelled:
                self.table.item(r, 3).setText("Cancelled")
                self._color_status(r)
        if errors:
            QMessageBox.warning(self, APP_NAME, f"{errors} file(s) could not be converted.\n"
                                "Right-click a red row and choose “Show error details”.")

    def _open_out(self):
        if getattr(self, "last_out", ""):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_out))

    # -------------------------------------------------------------- misc
    def _donate(self):
        QDesktopServices.openUrl(QUrl(DONATE_URL))

    def _about(self):
        heif = "yes" if cv.HEIF_OK else "no"
        raw = "yes" if cv.RAW_OK else "no"
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP_NAME}")
        box.setIconPixmap(QPixmap(resource("assets/logo_header.png")).scaledToHeight(
            96, Qt.SmoothTransformation))
        box.setTextFormat(Qt.RichText)
        box.setText(
            f"<h3 style='font-family:Jura'>{APP_NAME} {APP_VERSION}</h3>"
            "<p>Convert and resize images in bulk.<br>"
            "By <b>Eyal Filkovsky</b> — Photographer / Filmmaker<br>"
            f"<a href='{SITE_URL}' style='color:{GOLD}'>eyalf.com</a></p>"
            "<p>Free to use. If it saves you time, donations are appreciated:<br>"
            f"<a href='{DONATE_URL}' style='color:{GOLD}'>paypal.me/filkove</a></p>"
            f"<p style='color:#8C8B8B'>HEIC support: {heif} · RAW support: {raw}<br>"
            "Built with Pillow, pillow-heif, rawpy (LibRaw), and Qt.<br>"
            "Fonts: Jura and Open Sans (SIL Open Font License).</p>")
        box.exec()

    def closeEvent(self, e):
        if self.thread is not None:
            if QMessageBox.question(self, APP_NAME, "A conversion is running. Cancel and quit?") \
                    != QMessageBox.Yes:
                e.ignore(); return
            self.worker.cancel = True
            self.worker.provide_answer("skip", True)
            self.thread.quit(); self.thread.wait(5000)
        self._stop_probes_all()
        self.cfg["last"] = self.current_settings().to_dict()
        save_config(self.cfg)
        super().closeEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])


# ------------------------------------------------------------ single instance
SERVER_NAME = "EFImageTool-" + (os.environ.get("USERNAME") or os.environ.get("USER") or "user")


def send_to_running(paths) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(400):
        return False
    sock.write(("\n".join(paths) + "\n").encode("utf-8"))
    sock.flush(); sock.waitForBytesWritten(1000); sock.disconnectFromServer()
    return True


class InstanceServer(QObject):
    received = Signal(list)

    def __init__(self):
        super().__init__()
        self.server = QLocalServer()
        self.buffer = []
        self.timer = QTimer(); self.timer.setSingleShot(True); self.timer.setInterval(300)
        self.timer.timeout.connect(self._flush)
        self.server.newConnection.connect(self._conn)

    def listen(self) -> bool:
        if self.server.listen(SERVER_NAME):
            return True
        QLocalServer.removeServer(SERVER_NAME)
        return self.server.listen(SERVER_NAME)

    def _conn(self):
        s = self.server.nextPendingConnection()
        data = bytearray()

        def read():
            data.extend(bytes(s.readAll()))

        def done():
            read()
            self.buffer += [p for p in data.decode("utf-8", "ignore").splitlines() if p.strip()]
            self.timer.start()
        s.readyRead.connect(read)
        s.disconnected.connect(done)

    def _flush(self):
        b, self.buffer = self.buffer, []
        if b:
            self.received.emit(b)


def selftest(args):
    """Headless check used by the build: convert every file in a folder to every format."""
    src, out = Path(args[0]), Path(args[1])
    out.mkdir(parents=True, exist_ok=True)
    report = [f"HEIF_OK={cv.HEIF_OK} RAW_OK={cv.RAW_OK}"]
    bad = 0
    for f, root in cv.scan([src], True):
        for fmt in cv.OUTPUT_FORMATS:
            s = Settings(out_format=fmt, resize_mode="long_edge", long_edge=640,
                         output_mode="folder", output_folder=str(out), conflict="overwrite")
            try:
                dest = cv.planned_destination(f, root, s)
                dest = dest.with_name(f"{f.suffix[1:]}_{dest.name}")
                size = cv.convert_one(f, dest, s)
                report.append(f"OK   {f.name} -> {dest.name} {size}")
            except Exception as e:
                bad += 1
                report.append(f"FAIL {f.name} -> {fmt}: {e!r}")
    (out / "selftest.txt").write_text("\n".join(report), encoding="utf-8")
    return 1 if bad else 0


def main():
    args = [a for a in sys.argv[1:]]
    if args[:1] == ["--selftest"]:
        sys.exit(selftest(args[1:]))
    paths = [os.path.abspath(a) for a in args if not a.startswith("--")]

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Filkovsky.EFImageTool")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(resource("assets/app.ico")))

    if send_to_running(paths):
        sys.exit(0)
    server = InstanceServer()
    if not server.listen():
        # another instance may be starting at this moment (multi-select in Explorer)
        QThread.msleep(600)
        if send_to_running(paths):
            sys.exit(0)

    for f in ("Jura.ttf", "OpenSans.ttf"):
        QFontDatabase.addApplicationFont(resource(f"assets/fonts/{f}"))
    app.setFont(QFont("Open Sans", 10))

    w = MainWindow()
    server.received.connect(lambda p: (w.add_paths(p), w.raise_(), w.activateWindow(),
                                       w.showNormal()))
    w.show()
    if paths:
        QTimer.singleShot(150, lambda: w.add_paths(paths))
    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log = config_dir() / "crash.log"
        log.write_text(traceback.format_exc(), encoding="utf-8")
        raise
