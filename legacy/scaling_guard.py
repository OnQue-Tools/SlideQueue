"""
scaling_guard.py — a window that changes screen is resized calmly (1.14.2).

SlideQueue becomes aware of per-screen display scaling a few seconds after it starts (the NDI check imports
dxcam, which switches the process over). From then on CustomTkinter resizes every widget of a window when the
window is on a screen with another scaling. Its own check does that the moment it notices, makes the window
15 % opaque meanwhile, and stops for good if anything in it fails. Seen in the field: Settings, then the main
window, turned see-through during a drag between a 150 % and a 125 % screen and stayed that way.

This module replaces that check (ScalingTracker.check_dpi_scaling):

  * the window's opacity is never touched;
  * the resize waits until the mouse button is up and the window has been on its new screen for SETTLE_S, so a
    drag over the edge of two screens costs one resize, not one per crossing;
  * a widget that fails is skipped (its error is printed once), the others are resized and the watch goes on.

install() is called by ui.py at import, before the first window exists.
"""
from __future__ import annotations

import sys
import time
import traceback

from customtkinter import ScalingTracker as _T

SETTLE_S = 0.4          # how long a window must have been on its new scaling before it is resized
INTERVAL_MS = 100       # how often the windows are looked at (CustomTkinter's own interval)

clock = time.monotonic


def _mouse_button_down() -> bool:
    """Whether the main mouse button is held (a window drag is one). Only reads the state."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        key = 0x02 if user32.GetSystemMetrics(23) else 0x01        # SM_SWAPBUTTON: left-handed mouse
        return bool(user32.GetAsyncKeyState(key) & 0x8000)
    except Exception:                                              # noqa: BLE001
        return False


button_down = _mouse_button_down

_waiting: dict = {}             # window -> (the scaling it reports, since when)
_reported: set = set()          # errors already printed, so a broken widget does not flood the console


def forget() -> None:
    """Drop what is being waited for (tests)."""
    _waiting.clear()
    _reported.clear()


def _resize(window) -> None:
    """Every widget of *window* takes the window's new scaling. One that fails is skipped."""
    scaling = _T.window_dpi_scaling_dict[window]
    if _T.deactivate_automatic_dpi_awareness:
        widget, win = _T.widget_scaling, _T.window_scaling
    else:
        widget, win = scaling * _T.widget_scaling, scaling * _T.window_scaling
    block, unblock = (getattr(window, "block_update_dimensions_event", None),
                      getattr(window, "unblock_update_dimensions_event", None))
    if block:
        block()
    try:
        for callback in list(_T.window_widgets_dict.get(window, ())):
            try:
                callback(widget, win)
            except Exception as exc:                               # noqa: BLE001
                key = f"{type(exc).__name__}: {exc}"
                if key not in _reported:
                    _reported.add(key)
                    print(f"[ui] a widget could not take the new display scaling ({key})")
                    traceback.print_exc()
    finally:
        if unblock:
            unblock()


def _look(window) -> None:
    """Resize *window* if it has settled on another scaling."""
    if not window.winfo_exists() or window.state() == "iconic":
        _waiting.pop(window, None)
        return
    reading = _T.get_window_dpi_scaling(window)
    if reading == _T.window_dpi_scaling_dict.get(window):
        _waiting.pop(window, None)                                 # where it was: nothing to do
        return
    now = clock()
    seen = _waiting.get(window)
    if button_down() or seen is None or seen[0] != reading:
        _waiting[window] = (reading, now)                          # still moving: start counting again
        return
    if now - seen[1] < SETTLE_S:
        return
    _waiting.pop(window, None)
    _T.window_dpi_scaling_dict[window] = reading
    _resize(window)


def _check(cls=_T) -> None:
    """In place of ScalingTracker.check_dpi_scaling. Never raises, always looks again."""
    try:
        for window in list(_T.window_widgets_dict):
            try:
                _look(window)
            except Exception as exc:                               # noqa: BLE001  (a window being closed)
                _waiting.pop(window, None)
                key = f"look {type(exc).__name__}: {exc}"
                if key not in _reported:
                    _reported.add(key)
                    print(f"[ui] display scaling: a window could not be looked at ({exc})")
    finally:
        for window in list(_T.window_widgets_dict):
            try:
                window.after(INTERVAL_MS, _T.check_dpi_scaling)
                return
            except Exception:                                      # noqa: BLE001
                continue
        _T.update_loop_running = False


def installed() -> bool:
    return getattr(_T.__dict__.get("check_dpi_scaling"), "__func__", None) is _check


def install() -> None:
    """Make CustomTkinter use this check. Safe to call more than once."""
    if not installed():
        _T.check_dpi_scaling = classmethod(_check)
