"""EF Tools looks for EF Image Tool, built only from the tokens in assets/ef-tools-tokens.json.

That file is the JSON block of "EF Tools Style Detail and Brand Standards", copied unchanged. No screen
holds a raw color or size: everything below reads a token, so switching the look recolors the app.
"""
from __future__ import annotations

import json
import os
import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QIcon, QLinearGradient, QPainter,
                           QPalette, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QApplication, QLabel, QWidget

LOOKS = ("eyal", "light", "dark")                       # stored in settings.json as "theme"
TEXT_SIZES = {"small": 0.9, "normal": 1.0, "large": 1.15, "extra_large": 1.3}
SPACINGS = ("snug", "comfortable", "roomy")
FONT_DISPLAY, FONT_TEXT = "Fraunces", "Inter"

_tokens: dict | None = None


def tokens(assets_dir: str) -> dict:
    global _tokens
    if _tokens is None:
        with open(os.path.join(assets_dir, "ef-tools-tokens.json"), encoding="utf-8") as f:
            _tokens = json.load(f)
    return _tokens


def normalize_look(value) -> str:
    """The sheet's rule: anything other than eyal, light or dark means eyal."""
    return value if value in LOOKS else "eyal"


def normalize_text_size(value) -> str:
    return value if value in TEXT_SIZES else "normal"


def normalize_spacing(value) -> str:
    return value if value in SPACINGS else "comfortable"


def qcolor(value: str) -> QColor:
    """A token color, written '#rrggbb' or 'rgba(r, g, b, a)' with alpha from 0 to 1."""
    m = re.fullmatch(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\s*\)", value.strip())
    if m:
        r, g, b, a = m.groups()
        return QColor(int(r), int(g), int(b), round(float(a) * 255))
    return QColor(value)


def colors(assets_dir: str, look: str) -> dict:
    return tokens(assets_dir)["looks"][normalize_look(look)]["color"]


def load_fonts(assets_dir: str):
    """Register the two bundled typefaces. The sheet's fallbacks apply if a file is missing."""
    for name in ("Fraunces-Variable.ttf", "Inter-Variable.ttf"):
        path = os.path.join(assets_dir, "fonts", name)
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


class SpacedLabel(QLabel):
    """A label with letter spacing in em, for the sheet's uppercase section labels. Qt style sheets cannot
    set letter-spacing, and a style sheet change replaces the font, so the spacing is put back each time."""

    def __init__(self, text: str = "", spacing_em: float = 0.1, parent=None):
        super().__init__(text, parent)
        self._em = spacing_em
        self._apply()

    def _apply(self):
        f = self.font()
        px = f.pixelSize() if f.pixelSize() > 0 else f.pointSizeF() * self.logicalDpiY() / 72
        want = round(px * self._em, 2)
        if f.letterSpacingType() != QFont.SpacingType.AbsoluteSpacing or abs(f.letterSpacing() - want) > 0.01:
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, want)
            self.setFont(f)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.FontChange:
            self._apply()


def system_reduce_motion() -> bool:
    """True when Windows' "Animation effects" setting is off (Settings > Accessibility > Visual effects)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        on = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # SPI_GETCLIENTAREAANIMATION
        return not on.value
    except (AttributeError, OSError):
        return False


def system_high_contrast() -> bool:
    """True when Windows' high contrast (contrast themes) is on: the app then keeps the system's colors."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        class HIGHCONTRAST(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwFlags", ctypes.c_uint), ("lpszDefaultScheme", ctypes.c_wchar_p)]

        hc = HIGHCONTRAST(ctypes.sizeof(HIGHCONTRAST), 0, None)
        ctypes.windll.user32.SystemParametersInfoW(0x0042, hc.cbSize, ctypes.byref(hc), 0)  # SPI_GETHIGHCONTRAST
        return bool(hc.dwFlags & 0x1)                                                    # HCF_HIGHCONTRASTON
    except (AttributeError, OSError):
        return False


def system_text_size() -> str:
    """The app's text size closest to Windows' "Text size" setting (Settings > Accessibility > Text size),
    used until the person picks one in Settings."""
    if os.name != "nt":
        return "normal"
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as k:
            factor = int(winreg.QueryValueEx(k, "TextScaleFactor")[0])   # 100 to 225 (%)
    except (OSError, ValueError, TypeError):
        return "normal"
    return "extra_large" if factor >= 130 else "large" if factor >= 115 else "normal"


def apply_motion(calm: bool):
    """Calm animations (on at first start) or the system's reduce-motion setting: menus, lists and tooltips
    open in place, with no slide or fade."""
    QApplication.setEffectEnabled(Qt.UIEffect.UI_General, not (calm or system_reduce_motion()))


def apply_palette(app: QApplication, assets_dir: str, look: str):
    """Window color before the first paint is the look's page color, so it never flashes white."""
    c = colors(assets_dir, look)
    pal = app.palette()
    for role, key in ((QPalette.ColorRole.Window, "page"), (QPalette.ColorRole.Base, "deep"),
                      (QPalette.ColorRole.AlternateBase, "row"), (QPalette.ColorRole.Text, "text"),
                      (QPalette.ColorRole.WindowText, "text"), (QPalette.ColorRole.ButtonText, "text"),
                      (QPalette.ColorRole.Button, "panel"), (QPalette.ColorRole.ToolTipBase, "panel"),
                      (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.PlaceholderText, "text-mute"),
                      (QPalette.ColorRole.Highlight, "accent"), (QPalette.ColorRole.Link, "text-soft")):
        pal.setColor(role, qcolor(c[key]))
    pal.setColor(QPalette.ColorRole.HighlightedText, qcolor(c["on-accent"]))
    app.setPalette(pal)


def status_dot(color: str, px: int = 10) -> QIcon:
    """The sheet's status dot: a circle in ok, warn or error, always shown beside words."""
    pm = QPixmap(px * 2, px * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(qcolor(color))
    p.drawEllipse(QRectF(0, 0, px, px))
    p.end()
    return QIcon(pm)


class Backdrop(QWidget):
    """The window background of each look. Eyal's Theme: a red glow at the bottom right and a slate-blue
    glow at the top left over a near-black gradient, exactly as the sheet's CSS draws it (in CSS the two
    sizes of radial-gradient(760px 420px ...) are the ellipse's horizontal and vertical radii)."""

    def __init__(self, assets_dir: str, look: str):
        super().__init__()
        self.assets_dir, self.look = assets_dir, normalize_look(look)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def set_look(self, look: str):
        self.look = normalize_look(look)
        self.update()

    def paintEvent(self, _event):
        if system_high_contrast():
            return                                  # the system's contrast colors show instead
        bg = tokens(self.assets_dir)["looks"][self.look]["background"]["layers_top_first"]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        for layer in reversed(bg):                      # bottom layer first
            if layer["kind"] == "solid":
                p.fillRect(self.rect(), qcolor(layer["color"]))
            elif layer["kind"] == "linear":
                g = QLinearGradient(0, 0, 0, h)
                g.setColorAt(0, qcolor(layer["from"]))
                g.setColorAt(1, qcolor(layer["to"]))
                p.fillRect(self.rect(), g)
            elif layer["kind"] == "radial":
                cx = w if "right" in layer["center"] else 0
                cy = h if "bottom" in layer["center"] else 0
                color = qcolor(layer["color"])
                clear = QColor(color)
                clear.setAlpha(0)                       # fade to the same hue, as CSS does
                g = QRadialGradient(QPointF(0, 0), 1.0)
                g.setColorAt(0, color)
                g.setColorAt(layer["transparent_at"], clear)
                g.setColorAt(1, clear)
                p.save()
                p.translate(cx, cy)
                p.scale(layer["width"], layer["height"])
                p.fillRect(QRectF(-1, -1, 2, 2), QBrush(g))
                p.restore()
        p.end()


def _px(v: float, k: float) -> str:
    return f"{round(v * k, 1)}px"


def stylesheet(assets_dir: str, look: str, text_size: str = "normal", spacing: str = "comfortable") -> str:
    """Qt style sheet for one look, text size and row spacing, from the tokens only."""
    t = tokens(assets_dir)
    c = colors(assets_dir, look)
    k = TEXT_SIZES[normalize_text_size(text_size)]       # scales the whole screen, not only the text
    sp = t["space"][normalize_spacing(spacing)]
    dark = normalize_look(look) != "light"
    icons = os.path.join(assets_dir, "icons").replace("\\", "/")
    tone = "dark" if dark else "light"
    q = lambda v: _px(v, k)  # noqa: E731
    pad_in_v, pad_in_h = sp["pad-input"]
    pad_card_v, pad_card_h = sp["pad-card"]
    # The sheet: status colors mark dots and borders only in Light, and error words not in Dark either.
    danger_text = c["error"] if normalize_look(look) == "eyal" else c["text"]

    def solid(over, under):  # a see-through color as it looks over another one, for parts outside the backdrop
        a, b = qcolor(c[over]), qcolor(c[under])
        k = a.alphaF()
        return "#{:02x}{:02x}{:02x}".format(*(round(x * k + y * (1 - k)) for x, y in
                                               ((a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue()))))

    def unavailable(token):  # the sheet's "unavailable" state: 45 % opacity
        col = qcolor(c[token])
        return f"rgba({col.red()}, {col.green()}, {col.blue()}, 0.45)"

    return f"""
    QWidget {{ color: {c['text']}; font-family: "{FONT_TEXT}", "Segoe UI"; font-size: {q(14)}; }}
    QMainWindow, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget#RightColumn {{ background: transparent; }}
    QScrollArea {{ border: none; }}
    QLabel {{ background: transparent; }}
    QLabel#AppName {{ font-family: "{FONT_DISPLAY}", Georgia; font-size: {q(17)}; font-weight: 600; }}
    QLabel#Hint {{ color: {c['text-mute']}; font-size: {q(12)}; }}
    QLabel#Tagline {{ color: {c['text-mute']}; font-size: {q(11)}; }}
    QLabel#Soft {{ color: {c['text-soft']}; }}
    QLabel#DialogTitle {{ font-family: "{FONT_DISPLAY}", Georgia; font-size: {q(20)}; font-weight: 600; }}
    QLabel#SectionLabel {{ color: {c['text-mute']}; font-size: {q(12)}; font-weight: 600; }}
    QLabel#Link {{ color: {c['text-soft']}; font-size: {q(13)}; }}
    QLabel#DialogText {{ color: {c['text-soft']}; font-size: {q(13)}; }}
    QLabel#CardName {{ font-family: "{FONT_DISPLAY}", Georgia; font-size: {q(16)}; font-weight: 600; }}
    QLabel#Handle {{ font-size: {q(13)}; }}
    QFrame#DonateBox {{ background: {c['panel']}; border: 1px solid {c['line']}; border-radius: {q(10)}; }}
    QFrame#QrTile {{ background: #ece8e1; border-radius: {q(7)}; }}
    QPushButton#TextLink {{ background: transparent; border: none; color: {c['text-soft']}; font-size: {q(13)};
                  font-weight: 400; padding: 0; }}
    QPushButton#TextLink:focus {{ border: 2px solid {c['accent-text']}; }}
    QLabel#Empty {{ color: {c['text-mute']}; padding: {q(30)}; }}
    QLabel#Message {{ background: {c['panel']}; border: 1px solid {c['accent']}; border-radius: {q(8)};
                  padding: {q(9)} {q(16)}; font-size: {q(13)}; color: {c['text']}; }}
    QWidget#TopBar {{ background: {c['sidebar']}; border-bottom: 1px solid {c['line']}; }}
    QWidget#Footer {{ background: transparent; border-top: 1px solid {c['line']}; }}
    QFrame#Card {{ background: {c['glass']}; border: 1px solid {c['line']}; border-radius: {q(8)}; }}
    QFrame#Drop {{ background: {c['glass']}; border: 1px dashed {c['line-strong']}; border-radius: {q(8)}; }}
    QFrame#Drop[hover="true"] {{ border: 1px solid {c['accent']}; background: {c['accent-tint']}; }}
    QDialog, QMessageBox, QInputDialog {{ background: {c['panel']}; }}
    QMessageBox QLabel#qt_msgbox_label {{ font-family: "{FONT_DISPLAY}", Georgia; font-size: {q(20)};
                  font-weight: 600; }}
    QMessageBox QLabel#qt_msgbox_informativelabel {{ color: {c['text-soft']}; }}

    QPushButton {{ background: {c['panel']}; color: {c['text']}; border: 1px solid {c['line-strong']};
                  border-radius: {q(6)}; padding: {q(7)} {q(14)}; font-size: {q(12.5)}; font-weight: 600; }}
    QPushButton:focus {{ border: 2px solid {c['accent-text']}; padding: {q(6)} {q(13)}; }}
    QPushButton:disabled {{ color: {unavailable('text')}; border-color: {unavailable('line-strong')}; }}
    QPushButton#Primary {{ background: {c['accent']}; border: 1px solid {c['accent']}; color: {c['on-accent']};
                          font-size: {q(14)}; padding: {q(9)} {q(18)}; }}
    QPushButton#Primary:focus {{ border: 2px solid {c['accent-text']}; padding: {q(8)} {q(17)}; }}
    QPushButton#Primary:disabled {{ background: {unavailable('accent')}; border-color: {unavailable('accent')};
                                   color: {unavailable('on-accent')}; }}
    QPushButton#Danger {{ border: 1px solid {c['error']}; color: {danger_text}; }}
    QPushButton#Danger:focus {{ border: 2px solid {c['accent-text']}; }}
    QPushButton#Chip {{ background: transparent; border: 1px solid {c['line']}; border-radius: {q(14)};
                       padding: {q(3)} {q(9)}; font-size: {q(11.5)}; font-weight: 400; color: {c['text-soft']}; }}
    QPushButton#Chip:checked {{ border-color: {c['accent']}; background: {c['accent-tint']}; color: {c['text']}; }}
    QPushButton#Chip:focus {{ border: 2px solid {c['accent-text']}; padding: {q(2)} {q(8)}; }}
    QPushButton#Small {{ font-size: {q(11.5)}; padding: {q(4)} {q(9)}; }}

    QLineEdit, QSpinBox, QComboBox {{ background: {c['deep']}; color: {c['text']}; border: 1px solid {c['line']};
                  border-radius: {q(6)}; padding: {q(pad_in_v)} {q(pad_in_h)}; font-size: {q(14)};
                  selection-background-color: {c['accent']}; selection-color: {c['on-accent']}; }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 2px solid {c['accent']};
                  padding: {q(pad_in_v - 1)} {q(pad_in_h - 1)}; }}
    QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {unavailable('text')};
                  border-color: {unavailable('line')}; }}
    QComboBox::drop-down {{ border: none; width: {q(22)}; }}
    QComboBox::down-arrow {{ image: url("{icons}/chevron-down-on-{tone}.svg"); width: {q(12)}; height: {q(12)}; }}
    QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: {q(18)}; }}
    QSpinBox::up-arrow {{ image: url("{icons}/chevron-up-on-{tone}.svg"); width: {q(10)}; height: {q(10)}; }}
    QSpinBox::down-arrow {{ image: url("{icons}/chevron-down-on-{tone}.svg"); width: {q(10)}; height: {q(10)}; }}
    QComboBox QAbstractItemView {{ background: {c['panel']}; border: 1px solid {c['line']}; padding: {q(6)};
                  selection-background-color: {c['selected-nav']}; selection-color: {c['text']}; outline: 0; }}

    QSlider::groove:horizontal {{ height: {q(6)}; background: {c['deep']}; border: 1px solid {c['line']};
                  border-radius: {q(3)}; }}
    QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: {q(3)}; }}
    QSlider::handle:horizontal {{ background: {c['text']}; width: {q(14)}; margin: {q(-5)} 0; border-radius: {q(7)}; }}
    QSlider:focus {{ border: 2px solid {c['accent-text']}; border-radius: {q(6)}; }}
    QCheckBox, QRadioButton {{ background: transparent; spacing: {q(8)}; }}
    QCheckBox::indicator, QRadioButton::indicator {{ width: {q(16)}; height: {q(16)}; background: {c['deep']};
                  border: 1px solid {c['line-strong']}; }}
    QCheckBox::indicator {{ border-radius: {q(4)}; }}
    QRadioButton::indicator {{ border-radius: {q(8)}; }}
    QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']};
                  image: url("{icons}/check-on-accent.svg"); }}
    QRadioButton::indicator:checked {{ border-color: {c['accent']}; background: qradialgradient(cx:0.5, cy:0.5,
                  radius:0.5, fx:0.5, fy:0.5, stop:0 {c['accent']}, stop:0.42 {c['accent']}, stop:0.5 {c['deep']},
                  stop:1 {c['deep']}); }}
    QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ border-color: {unavailable('line-strong')}; }}
    QCheckBox:focus, QRadioButton:focus {{ border: 2px solid {c['accent-text']}; border-radius: {q(4)}; }}
    QCheckBox:disabled, QRadioButton:disabled {{ color: {unavailable('text')}; }}

    QTableWidget {{ background: {c['glass']}; alternate-background-color: {c['row']}; color: {c['text-soft']};
                   border: 1px solid {c['line']}; border-radius: {q(6)}; gridline-color: {c['line']};
                   font-size: {q(12.5)}; selection-background-color: {c['accent-tint-row']};
                   selection-color: {c['text']}; outline: 0; }}
    QTableWidget::item {{ padding: {q(sp['pad-row'])} {q(sp['pad-cell'])}; border-bottom: 1px solid {c['line']}; }}
    QTableWidget::item:hover {{ background: {c['hover']}; }}
    QTableWidget:focus {{ border: 2px solid {c['accent-text']}; }}
    QHeaderView::section {{ background: {c['deep']}; color: {c['text-mute']}; border: none;
                   border-bottom: 1px solid {c['line']}; border-right: 1px solid {c['line']};
                   padding: {q(max(0, sp['pad-row'] - 1))} {q(sp['pad-cell'])}; font-size: {q(10.5)}; }}
    QTableCornerButton::section {{ background: {c['deep']}; border: none; }}
    QProgressBar {{ background: {c['deep']}; border: none; border-radius: {q(3)}; max-height: {q(6)};
                   min-height: {q(6)}; text-align: center; color: transparent; }}
    QProgressBar::chunk {{ background: {c['accent']}; border-radius: {q(3)}; }}
    QScrollBar:vertical {{ background: transparent; width: {q(10)}; }}
    QScrollBar::handle:vertical {{ background: {c['line-strong']}; border-radius: {q(4)}; min-height: {q(24)}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QMenu {{ background: {c['panel']}; border: 1px solid {c['line']}; border-radius: {q(6)}; padding: {q(6)}; }}
    QMenu::item {{ padding: {q(5)} {q(8)}; border-radius: {q(4)}; font-size: {q(13)}; }}
    QMenu::item:selected {{ background: {c['selected-nav']}; color: {c['text']}; }}
    QMenu::item:disabled {{ color: {unavailable('text')}; }}
    QMenu::separator {{ height: 1px; background: {c['line']}; margin: {q(4)} 0; }}
    QToolTip {{ background: {c['panel']}; color: {c['text']}; border: 1px solid {c['line']}; padding: {q(4)} {q(6)}; }}
    QMenuBar {{ background: {solid('sidebar', 'page')}; color: {c['text']}; font-size: {q(13)};
                  padding: {q(2)} {q(10)} 0; }}
    QMenuBar::item {{ background: transparent; padding: {q(4)} {q(9)}; border-radius: {q(4)}; }}
    QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {c['selected-nav']}; color: {c['text']}; }}
    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:hover {{ background: {c['line']}; border-radius: {q(3)}; }}
    QLabel#FieldNote {{ color: {c['text-mute']}; font-size: {q(12)}; }}
    QLabel#FieldError {{ color: {danger_text}; font-size: {q(12)}; border-left: 2px solid {c['error']};
                  padding-left: {q(6)}; }}
    QLineEdit[error="true"] {{ border-color: {c['error']}; }}
    QFrame#UpdateBar {{ background: {c['accent-tint']}; border: 1px solid {c['accent']}; border-radius: {q(8)}; }}
    QPlainTextEdit {{ background: {c['deep']}; color: {c['text']}; border: 1px solid {c['line']};
                  border-radius: {q(6)}; padding: {q(6)}; font-size: {q(12.5)};
                  selection-background-color: {c['accent']}; selection-color: {c['on-accent']}; }}
    QPlainTextEdit:focus {{ border: 2px solid {c['accent']}; }}
    """


def card_spacing(assets_dir: str, spacing: str) -> tuple[int, int, int]:
    """(card padding top and bottom, card padding left and right, gap between cards) for a spacing."""
    sp = tokens(assets_dir)["space"][normalize_spacing(spacing)]
    return sp["pad-card"][0], sp["pad-card"][1], sp["gap-card"]
