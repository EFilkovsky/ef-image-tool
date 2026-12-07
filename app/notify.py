"""A Windows notification for a batch that ends while the window is in the background.

Windows shows it for the app whose ID is on its Start menu shortcut (the installer adds that shortcut). The
portable copy has no shortcut, so there the taskbar button flashes instead; the window does that in any case.
"""
from __future__ import annotations

import logging
import sys
from xml.sax.saxutils import escape

log = logging.getLogger("ef")


def _show(app_id: str, title: str, text: str) -> None:
    from winrt.windows.data.xml.dom import XmlDocument
    from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager
    doc = XmlDocument()
    doc.load_xml("<toast><visual><binding template='ToastGeneric'>"
                 f"<text>{escape(title)}</text><text>{escape(text)}</text>"
                 "</binding></visual></toast>")
    ToastNotificationManager.create_toast_notifier(app_id).show(ToastNotification(doc))


def toast(app_id: str, title: str, text: str) -> bool:
    """Show a Windows notification. False when it could not be shown (not Windows, or Windows refused)."""
    if sys.platform != "win32":
        return False
    try:
        import winheic   # its threads are in the apartment Windows' notification calls need
        winheic._run(_show, app_id, title, text)
        return True
    except Exception as e:  # noqa: BLE001 - a notification is a courtesy; the window shows the result anyway
        log.info("The Windows notification was not shown: %r", e)
        return False
