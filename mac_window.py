"""
mac_window.py — put one of SlideQueue's own Tk windows above the macOS menu bar (the PDF slides window, the
background between talks).

A Tk window that is "-topmost" sits at the floating level (19 on macOS 26), below the menu bar (24), which every
screen shows when "Displays have separate Spaces" is on, so the top of the slide would be hidden; a plain one
sits at 0. The PDF slides go to the screen-saver level (1000) and join every Space, including another app's
full-screen one. The background goes just above the menu bar and stays in its own Space: a deck still opens
above it, and it is never on top of Chrome's full screen (measured on macOS 27.2, 2026-12-27).
"""
from __future__ import annotations

import sys

SCREEN_SAVER_LEVEL = 1000                 # NSScreenSaverWindowLevel
ABOVE_MENU_BAR = 25                       # NSMainMenuWindowLevel (24) + 1
_JOIN_ALL_SPACES = 1 << 0                 # NSWindowCollectionBehaviorCanJoinAllSpaces
_FULL_SCREEN_AUXILIARY = 1 << 8           # NSWindowCollectionBehaviorFullScreenAuxiliary


def raise_window(windows, title: str, level: int = SCREEN_SAVER_LEVEL, every_space: bool = True) -> bool:
    """Raise the first of *windows* (NSWindows) whose title starts with *title*; False when there is none."""
    for w in windows:
        if str(w.title() or "").startswith(title):
            w.setLevel_(level)
            if every_space:
                w.setCollectionBehavior_(_JOIN_ALL_SPACES | _FULL_SCREEN_AUXILIARY)
            return True
    return False


def raise_above_menu_bar(title: str, level: int = SCREEN_SAVER_LEVEL, every_space: bool = True) -> bool:
    """Raise this app's window whose title starts with *title*; False when there is none (or off macOS)."""
    if sys.platform != "darwin":
        return False
    try:
        from AppKit import NSApplication
        return raise_window(NSApplication.sharedApplication().windows(), title, level, every_space)
    except Exception as exc:                                   # noqa: BLE001
        print(f"[mac_window] {exc}")
    return False
