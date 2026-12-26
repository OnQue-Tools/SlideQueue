"""
mac_window.py — put one of SlideQueue's own Tk windows above the macOS menu bar (the PDF slides window).

A Tk window that is "-topmost" sits at the floating level (19 on macOS 26), below the menu bar, which every
screen shows when "Displays have separate Spaces" is on, so the top of the slide would be hidden. The screen-saver
level (1000) is above it, and the window joins every Space, including another app's full-screen one.
"""
from __future__ import annotations

import sys

SCREEN_SAVER_LEVEL = 1000                 # NSScreenSaverWindowLevel
_JOIN_ALL_SPACES = 1 << 0                 # NSWindowCollectionBehaviorCanJoinAllSpaces
_FULL_SCREEN_AUXILIARY = 1 << 8           # NSWindowCollectionBehaviorFullScreenAuxiliary


def raise_above_menu_bar(title: str) -> bool:
    """Raise this app's window whose title starts with *title*; False when there is none (or off macOS)."""
    if sys.platform != "darwin":
        return False
    try:
        from AppKit import NSApplication
        for w in NSApplication.sharedApplication().windows():
            if str(w.title() or "").startswith(title):
                w.setLevel_(SCREEN_SAVER_LEVEL)
                w.setCollectionBehavior_(_JOIN_ALL_SPACES | _FULL_SCREEN_AUXILIARY)
                return True
    except Exception as exc:                                   # noqa: BLE001
        print(f"[mac_window] {exc}")
    return False
