"""The Donate page: one window that lists three ways to give.

It opens from the Donate button in the top bar, from the Help menu and from the footer link. Words, sizes and order
follow the design spec (donate.md, Piece 3, approved Dec 13, 2026). The codes are for $5. Each button opens its
payment page in the web browser, with the amount filled in where that page takes one.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from typing import NamedTuple

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

APP_NAME = "EF Image Tool"
AMOUNTS = ("3", "5", "10", None)     # None is the "Other" chip
DEFAULT_AMOUNT = "5"                  # the codes are for $5, so it is picked when the page opens
WIDTH = 760                           # px at 100 %: the spec's wide dialog
MAX_WIDTH_SHARE = 0.94                # never wider than this share of the window
MAX_HEIGHT_SHARE = 0.90               # never taller than this share of the window; past that it scrolls
QR_SIZE = 128
QR_TILE_PAD = 7

TITLE = f"Donate to {APP_NAME}"
OPENING = (f"{APP_NAME} is free. If it has saved you time on a shoot, you can give something back here. "
           "A donation unlocks nothing.")
PAYMENT_LINE = (f"PayPal, Venmo and Cash App handle the payment, so your card details do not pass through "
                f"{APP_NAME}.")
BROWSER_ERROR = f"{APP_NAME} could not open your web browser. The address is {{address}}."


def _paypal(amount: str | None) -> str:
    return f"https://paypal.me/filkove/{amount}USD" if amount else "https://paypal.me/filkove"


def _venmo(amount: str | None) -> str:
    amount_part = f"&amount={amount}" if amount else ""
    return f"https://venmo.com/?txn=pay&recipients=EyalF{amount_part}&note=EF%20Image%20Tool"


def _cash_app(amount: str | None) -> str:
    return f"https://cash.app/$EyalF/{amount}" if amount else "https://cash.app/$EyalF"


class Way(NamedTuple):
    name: str                                   # the card's name
    handle: str                                 # the handle the card shows
    line: str                                   # the one line under the handle
    button: str                                 # the button that opens the payment page
    qr: str                                     # the code's picture in assets/donate
    base: str                                   # the address shown if the browser does not open
    url: Callable[[str | None], str]            # the full link for an amount (None for Other)


WAYS = (
    Way("PayPal", "@filkove", "Card or PayPal balance", "Give with PayPal", "qr-paypal.png",
        "paypal.me/filkove", _paypal),
    Way("Venmo", "@EyalF", "US accounts only", "Give with Venmo", "qr-venmo.png", "venmo.com/EyalF", _venmo),
    Way("Cash App", "$EyalF", "US accounts only", "Give with Cash App", "qr-cashapp.png", "cash.app/$EyalF",
        _cash_app),
)


def chip_line(amount: str | None) -> str:
    """The line under the amount chips, for the chip picked."""
    if amount == DEFAULT_AMOUNT:
        return "Scan a code with your phone, or press a button to open it in your web browser."
    if amount is None:
        return "The codes are for $5. For your own amount, press a button and type it there."
    return f"The codes are for $5. To give ${amount}, press a button."


def _qr_pixmap(path: str, side: int, dpr: float) -> QPixmap:
    pm = QPixmap(path)
    if pm.isNull():
        return pm
    px = round(side * dpr)
    scaled = pm.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
    scaled.setDevicePixelRatio(dpr)
    return scaled


class DonateDialog(QDialog):
    """The Donate page. Modal; Esc closes it, Enter never does."""

    def __init__(self, parent: QWidget | None, assets_dir: str):
        super().__init__(parent)
        self.assets_dir = assets_dir
        self.amount: str | None = DEFAULT_AMOUNT
        self._error_url = ""
        self.setWindowTitle(APP_NAME)
        self.setModal(True)

        box = QFrame()
        box.setObjectName("DonateBox")
        v = QVBoxLayout(box)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(12)

        title = QLabel(TITLE)
        title.setObjectName("DialogTitle")
        v.addWidget(title)
        opening = QLabel(OPENING)
        opening.setObjectName("DialogText")
        opening.setWordWrap(True)
        v.addWidget(opening)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(5)
        amount_label = QLabel("Amount")
        amount_label.setObjectName("Hint")
        chips_row.addWidget(amount_label)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._chips: dict[str | None, QPushButton] = {}
        for amount in AMOUNTS:
            chip = QPushButton("Other" if amount is None else f"${amount}")
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            chip.setAutoDefault(True)
            chip.clicked.connect(lambda _checked=False, a=amount: self._pick(a))
            self._group.addButton(chip)
            self._chips[amount] = chip
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        v.addLayout(chips_row)
        self.chip_line_label = QLabel(chip_line(DEFAULT_AMOUNT))
        self.chip_line_label.setObjectName("Hint")
        self.chip_line_label.setWordWrap(True)
        v.addWidget(self.chip_line_label)
        self._chips[DEFAULT_AMOUNT].setChecked(True)

        cards = QHBoxLayout()
        cards.setSpacing(11)
        for way in WAYS:
            cards.addWidget(self._card(way), 1)
        v.addLayout(cards)

        self._error = QLabel()
        self._error.setObjectName("Message")
        self._error.setWordWrap(True)
        self._error.hide()
        v.addWidget(self._error)
        self._copy = QPushButton("Copy address")
        self._copy.setObjectName("TextLink")
        self._copy.setAutoDefault(False)
        self._copy.clicked.connect(self._copy_address)
        self._copy.hide()
        v.addWidget(self._copy, 0, Qt.AlignmentFlag.AlignLeft)

        foot = QHBoxLayout()
        payment = QLabel(PAYMENT_LINE)
        payment.setObjectName("Hint")
        payment.setWordWrap(True)
        foot.addWidget(payment, 1)
        close = QPushButton("Close")
        close.setObjectName("TextLink")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        foot.addWidget(close, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addSpacing(14)
        v.addLayout(foot)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(box)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self._fit(parent, box)

    def _fit(self, parent: QWidget | None, box: QFrame) -> None:
        width = WIDTH
        max_height = box.sizeHint().height()
        if parent is not None:
            width = min(WIDTH, int(parent.width() * MAX_WIDTH_SHARE))
            max_height = int(parent.height() * MAX_HEIGHT_SHARE)
        self.setFixedWidth(width)
        wanted = box.heightForWidth(width) if box.hasHeightForWidth() else box.sizeHint().height()
        self.resize(width, min(wanted, max_height))

    def _card(self, way: Way) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        col = QVBoxLayout(card)
        col.setContentsMargins(13, 15, 13, 15)
        col.setSpacing(8)

        name = QLabel(way.name)
        name.setObjectName("CardName")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(name)

        tile = QFrame()
        tile.setObjectName("QrTile")
        tile_col = QVBoxLayout(tile)
        tile_col.setContentsMargins(QR_TILE_PAD, QR_TILE_PAD, QR_TILE_PAD, QR_TILE_PAD)
        code = QLabel()
        code.setFixedSize(QR_SIZE, QR_SIZE)
        code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = _qr_pixmap(os.path.join(self.assets_dir, "donate", way.qr), QR_SIZE, self.devicePixelRatioF())
        if not pixmap.isNull():
            code.setPixmap(pixmap)
        tile_col.addWidget(code)
        col.addWidget(tile, 0, Qt.AlignmentFlag.AlignHCenter)

        handle = QLabel(way.handle)
        handle.setObjectName("Handle")
        handle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(handle)
        line = QLabel(way.line)
        line.setObjectName("Hint")
        line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line.setWordWrap(True)
        col.addWidget(line)
        col.addStretch(1)

        give = QPushButton(way.button)
        give.setAutoDefault(True)
        give.clicked.connect(lambda _checked=False, w=way: self._give(w))
        col.addWidget(give)
        return card

    def showEvent(self, event):  # noqa: N802 - Qt's name
        super().showEvent(event)
        self._chips[DEFAULT_AMOUNT].setFocus(Qt.FocusReason.OtherFocusReason)

    def _pick(self, amount: str | None) -> None:
        self.amount = amount
        self._chips[amount].setChecked(True)
        self.chip_line_label.setText(chip_line(amount))

    def _give(self, way: Way) -> None:
        url = way.url(self.amount)
        if QDesktopServices.openUrl(QUrl(url)):
            self._error.hide()
            self._copy.hide()
            return
        self._error_url = url
        self._error.setText(BROWSER_ERROR.format(address=way.base))
        self._error.show()
        self._copy.show()

    def _copy_address(self) -> None:
        QGuiApplication.clipboard().setText(self._error_url)


def open_page(parent: QWidget | None, assets_dir: str) -> None:
    """Show the Donate page and wait until it is closed. The page stays open after a Give button is pressed."""
    page = DonateDialog(parent, assets_dir)
    page.exec()
    page.deleteLater()
