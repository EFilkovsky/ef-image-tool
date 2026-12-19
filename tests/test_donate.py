"""The Donate page: its three ways to give, the words under the amount chips, and what the buttons do."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

import donate  # noqa: E402

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "assets")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_each_way_fills_in_the_amount_and_drops_it_for_other():
    paypal, venmo, cash = donate.WAYS
    assert paypal.url("5") == "https://paypal.me/filkove/5USD"
    assert paypal.url(None) == "https://paypal.me/filkove"
    assert venmo.url("10") == "https://venmo.com/?txn=pay&recipients=EyalF&amount=10&note=EF%20Image%20Tool"
    assert venmo.url(None) == "https://venmo.com/?txn=pay&recipients=EyalF&note=EF%20Image%20Tool"
    assert cash.url("3") == "https://cash.app/$EyalF/3"
    assert cash.url(None) == "https://cash.app/$EyalF"


def test_the_three_cards_are_in_order_with_their_words():
    assert [w.name for w in donate.WAYS] == ["PayPal", "Venmo", "Cash App"]
    assert [w.handle for w in donate.WAYS] == ["@filkove", "@EyalF", "$EyalF"]
    assert [w.line for w in donate.WAYS] == ["Card or PayPal balance", "US accounts only", "US accounts only"]
    assert [w.button for w in donate.WAYS] == ["Give with PayPal", "Give with Venmo", "Give with Cash App"]


def test_the_line_under_the_chips_follows_the_chip_picked():
    assert donate.chip_line("5") == ("Scan a code with your phone, or press a button to open it in your web "
                                     "browser.")
    assert donate.chip_line("3") == "The codes are for $5. To give $3, press a button."
    assert donate.chip_line("10") == "The codes are for $5. To give $10, press a button."
    assert donate.chip_line(None) == ("The codes are for $5. For your own amount, press a button and type it "
                                      "there.")


def test_each_code_picture_is_in_the_app():
    for way in donate.WAYS:
        assert os.path.isfile(os.path.join(ASSETS, "donate", way.qr)), way.qr


def test_page_has_four_chips_with_five_picked(qapp):
    page = donate.DonateDialog(None, ASSETS)
    chips = page.findChildren(QPushButton, "Chip")
    assert [c.text() for c in chips] == ["$3", "$5", "$10", "Other"]
    assert [c.text() for c in chips if c.isChecked()] == ["$5"]
    assert page.chip_line_label.text() == donate.chip_line("5")
    page.deleteLater()


def test_page_has_three_give_buttons_and_close(qapp):
    page = donate.DonateDialog(None, ASSETS)
    texts = [b.text() for b in page.findChildren(QPushButton) if b.text().startswith("Give with")]
    assert texts == ["Give with PayPal", "Give with Venmo", "Give with Cash App"]
    assert "Close" in [b.text() for b in page.findChildren(QPushButton)]
    page.deleteLater()


def test_picking_a_chip_changes_the_amount_and_the_line(qapp):
    page = donate.DonateDialog(None, ASSETS)
    page._pick("10")
    assert page.amount == "10"
    assert page.chip_line_label.text() == donate.chip_line("10")
    page._pick(None)
    assert page.amount is None
    assert page.chip_line_label.text() == donate.chip_line(None)
    page.deleteLater()


def test_a_give_button_opens_its_page_with_the_amount(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(donate.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    page = donate.DonateDialog(None, ASSETS)
    page._pick("3")
    page._give(donate.WAYS[2])
    assert opened == ["https://cash.app/$EyalF/3"]
    assert page._error.isHidden()
    page.deleteLater()


def test_when_the_browser_does_not_open_the_page_says_so(qapp, monkeypatch):
    monkeypatch.setattr(donate.QDesktopServices, "openUrl", lambda url: False)
    page = donate.DonateDialog(None, ASSETS)
    page._give(donate.WAYS[0])
    assert not page._error.isHidden()
    assert page._error.text() == ("EF Image Tool could not open your web browser. The address is "
                                  "paypal.me/filkove.")
    page.deleteLater()
