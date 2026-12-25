"""
tray.py — system-tray presence so SlideQueue runs as a background agent (like
Companion). Thin wrapper over pystray; the icon runs on its own thread and every
menu action is marshalled back onto the tk main loop via the injected `dispatch`
(root.after(0, fn)) — pystray callbacks fire on the tray thread and must never
touch tkinter directly.

Optional dependency: if pystray/Pillow are missing, TrayAgent.available is False
and the app just runs as a normal window.
"""
from __future__ import annotations

import threading

from i18n import t

try:
    import pystray
    from PIL import Image
    _OK = True
except Exception:                                    # pragma: no cover
    _OK = False


class TrayAgent:
    available = _OK

    def __init__(self, icon_path, dispatch, *, on_show, on_open_remote,
                 on_toggle_login, on_quit, status):
        """`status()` → dict(remote_url: str|None, login: bool). Menu text/checkmarks
        read it live so the tray reflects the current state."""
        self._dispatch = dispatch
        self._status = status
        self._icon = None
        if not _OK:
            return
        try:
            img = Image.open(icon_path)
        except Exception:
            img = Image.new("RGBA", (64, 64), (230, 57, 70, 255))

        def act(fn):
            return lambda icon, item: self._dispatch(fn)

        menu = pystray.Menu(
            pystray.MenuItem(t("Show window"), act(on_show), default=True),
            pystray.MenuItem(lambda item: self._remote_label(), act(on_open_remote)),
            pystray.MenuItem(t("Start at Windows login"), act(on_toggle_login),
                             checked=lambda item: bool(self._status().get("login"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(t("Quit SlideQueue"), act(on_quit)),
        )
        self._icon = pystray.Icon("SlideQueue", img, "SlideQueue", menu)

    def _remote_label(self):
        url = self._status().get("remote_url")
        return t("Open web remote  ({url})", url=url) if url else t("Web remote is off")

    def start(self):
        if self._icon is not None:
            threading.Thread(target=self._icon.run, name="tray", daemon=True).start()

    def refresh(self):
        if self._icon is not None:
            try:
                self._icon.update_menu()
            except Exception:
                pass

    def notify(self, message, title="SlideQueue"):
        if self._icon is not None:
            try:
                self._icon.notify(message, title)
            except Exception:
                pass

    def stop(self):
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
