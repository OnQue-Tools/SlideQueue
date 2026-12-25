"""
hotkey.py — System-wide keyboard shortcut registration.

Uses the `keyboard` library which hooks into low-level Windows keyboard
events, so the hotkey fires even when the playlist window is not focused.

The registered callback is invoked from the keyboard hook thread.
Callers are responsible for marshalling the work onto the main thread
(e.g. via root.after(0, callback)) before touching tkinter.
"""
from __future__ import annotations

from typing import Callable, Optional
import keyboard

HOTKEY = "ctrl+shift+n"

_registered: bool = False
_callback: Optional[Callable[[], None]] = None
_escape = None                               # the Esc registration
_keys = None                                 # the every-key registration (clicker)


def register(callback: Callable[[], None]) -> None:
    """
    Register *callback* as the Ctrl+Shift+N handler.

    Safe to call multiple times; subsequent calls replace the callback
    but do not install a second hook.
    """
    global _callback, _registered
    _callback = callback
    if not _registered:
        keyboard.add_hotkey(HOTKEY, _dispatch, suppress=False)
        _registered = True


def register_escape(callback: Callable[[], None]) -> None:
    """Call *callback* whenever Esc is pressed, in any program. The key still reaches that program."""
    global _escape
    if _escape is None:
        _escape = keyboard.add_hotkey("esc", callback, suppress=False)


def register_keys(callback) -> None:
    """Call *callback(event)* for every key press and release, in any program. The keys still reach it."""
    global _keys
    if _keys is None:
        _keys = keyboard.hook(callback)


def unregister() -> None:
    """Remove the global hotkey registrations."""
    global _registered, _escape, _keys
    if _keys is not None:
        try:
            keyboard.unhook(_keys)
        except Exception:
            pass
        _keys = None
    if _escape is not None:
        try:
            keyboard.remove_hotkey(_escape)
        except Exception:
            pass
        _escape = None
    if _registered:
        try:
            keyboard.remove_hotkey(HOTKEY)
        except Exception:
            pass
        _registered = False


def _dispatch() -> None:
    """Internal handler called by the keyboard hook thread."""
    if _callback is not None:
        _callback()
