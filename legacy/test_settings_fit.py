"""
test_settings_fit.py — Settings and the Google Slides reminder keep their buttons inside the window at every
Windows display scaling.

    python legacy/test_settings_fit.py

Reported (2026-11-23): "I can't select a watch folder ... there is no Browse" on another PC. Measured before the
fix: the Settings window was 800 px wide whatever the scaling, while everything in it grows with it, so at 125 %
the watch folder's Off button was outside the window, and from 150 % up both Browse… buttons (watch folder and
Chrome profile) were too. The window could not be widened by hand either.

Builds the real window with a stand-in controller, once per scaling, and checks:
  1. Settings: both Browse… buttons and Off are shown and inside the window
  2. the Google Slides reminder: Got it is shown and inside the window
"""
from __future__ import annotations

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import customtkinter as ctk  # noqa: E402

import ui  # noqa: E402
from playlist import Playlist  # noqa: E402
from test_layout import Controller, close, pump  # noqa: E402

SCALINGS = (100, 125, 150, 175, 200, 250)
FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


class SettingsController(Controller):
    """test_layout's stand-in plus what the Settings window reads."""

    def __getattr__(self, name):
        d = {"get_remote_config": {"enabled": False, "host": "127.0.0.1", "port": 8760, "token": ""},
             "get_osc_config": {"enabled": False, "host": "127.0.0.1", "port": 8000},
             "get_ndi_config": {"enabled": False, "audience": "", "presenter": ""},
             "get_room_control": {"enabled": False, "token": ""},
             "get_machines_config": {"id": "me", "name": "", "find": True, "token": "", "added": [], "ticked": []},
             "remote_access": {"extra_tokens": [], "open_loopback": False},
             "remote_running": False, "osc_running": False}
        if name in d:
            return lambda *a, **k: d[name]
        return super().__getattr__(name)


def make():
    u = ui.PlaylistUI(Playlist(), SettingsController())
    pump(u, 5)
    return u


def buttons(w, out: list) -> list:
    for c in w.winfo_children():
        if isinstance(c, ctk.CTkButton):
            out.append(c)
        buttons(c, out)
    return out


def cut_off(dlg, wanted: dict) -> list:
    """Names of the *wanted* buttons ({text: how many}) that are missing, hidden or outside *dlg*.
    Since 1.14.0 Settings is pages: each page is put on screen in turn and its buttons counted there; the
    buttons that belong to no page (the list of pages, Close, Save) are counted once."""
    seen: dict = {}

    def count(found: list) -> None:
        left, right = dlg.winfo_rootx(), dlg.winfo_rootx() + dlg.winfo_width()
        for b in found:
            text = b.cget("text")
            if text in wanted and b.winfo_ismapped() and b.winfo_width() > 1 \
                    and b.winfo_rootx() >= left and b.winfo_rootx() + b.winfo_width() <= right:
                seen[text] = seen.get(text, 0) + 1

    settings = getattr(dlg, "settings", None)
    on_pages: list = []
    for key, page in (settings["pages"].items() if settings else ()):
        settings["show"](key)
        for _ in range(4):
            dlg.update_idletasks()
            dlg.update()
        mine = buttons(page, [])
        on_pages += mine
        count(mine)
    count([b for b in buttons(dlg, []) if b not in on_pages])
    return [f"{text} ({seen.get(text, 0)} of {n})" for text, n in wanted.items() if seen.get(text, 0) < n]


def main() -> int:
    u = make()
    here = ctk.ScalingTracker.get_widget_scaling(u._root) / ui.WIDGET_SCALING     # this screen's own scaling
    close(u)
    try:
        for percent in SCALINGS:
            # CTk multiplies this by the screen's scaling: ask for what a PC set to *percent* would get.
            ctk.set_widget_scaling(ui.WIDGET_SCALING * (percent / 100.0) / here)

            u = make()
            before = set(u._root.winfo_children())
            u._open_settings()
            pump(u)
            dlg = (set(u._root.winfo_children()) - before).pop()
            cut = cut_off(dlg, {"Browse…": 2, "Off": 1, "Save": 1, "Close": 1})
            check(not cut, f"1. {percent} %: Settings shows Browse… twice, Off, Save and Close "
                           f"(window {dlg.winfo_width()} px wide, cut off: {cut})")
            dlg.destroy()

            before = set(u._root.winfo_children())
            u._show_slides_warning("https://docs.google.com/presentation/d/x", lambda url: None)
            pump(u)
            dlg = (set(u._root.winfo_children()) - before).pop()
            cut = cut_off(dlg, {"Got it": 1})
            check(not cut, f"2. {percent} %: the Google Slides reminder shows Got it "
                           f"(window {dlg.winfo_width()} px wide, cut off: {cut})")
            dlg.destroy()
            close(u)
    finally:
        ctk.set_widget_scaling(ui.WIDGET_SCALING)

    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
