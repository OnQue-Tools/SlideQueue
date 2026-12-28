"""
clicker.py — the clicker moves the slide when another program is in front (1.8.8).

A clicker is a keyboard: its keys go to the window in front. On a PC that also runs CallTime, one click on
CallTime leaves it in front and the presentation stops moving (reported at the hotel event, 2026-12-20).
SlideQueue already hooks the keyboard (hotkey.py) and moves slides without focus, so it listens for the
clicker's keys itself.

On a Mac (1.16.0) the keys come from hotkey.py's event tap under the same names, and the same rules decide.

Clicker.key() holds the key rules and runs on the keyboard hook thread; it calls act(action, key) and the
app (main.py) decides on the main thread whether to move the slide: the setting is on, a deck is on screen,
and the presentation isn't the window that acts on that key itself (so a press never counts twice).

  Page Down / Right  = next        Page Up / Left = previous   (Logitech models send one pair or the other)
  arrows are ignored for 10 s after a letter, a digit or an editing key: someone is typing, the arrows are
    for the text box
  a held key counts once; a key with Ctrl, Alt, Shift or the Windows key is someone at the keyboard. Windows is
    asked whether the modifier is really down: after Win+L or Ctrl+Alt+Del its release never arrives here
"""
from __future__ import annotations

import sys
import time

PAGES = {"page down": "next", "page up": "prev"}
ARROWS = {"right": "next", "left": "prev"}
EDITING = {"backspace", "delete", "enter", "tab", "up", "down", "home", "end"}
TYPING_QUIET_S = 10.0


def mac_modifiers_held(flags_now=None) -> bool:
    """Whether macOS says Shift, Control, Option or Command is down right now (1.16.0). *flags_now*: the
    session's modifier flags, for the tests. When it cannot be told: as if held, so no slide moves by mistake."""
    try:
        if flags_now is None:
            import Quartz
            flags_now = lambda: Quartz.CGEventSourceFlagsState(     # noqa: E731
                Quartz.kCGEventSourceStateCombinedSessionState)
        return bool(int(flags_now()) & (0x20000 | 0x40000 | 0x80000 | 0x100000))
    except Exception:
        return True


def modifiers_held() -> bool:
    """Whether the system says Shift, Ctrl, Alt or a Windows (on a Mac: Command) key is down right now."""
    if sys.platform == "darwin":
        return mac_modifiers_held()
    try:
        import ctypes
        state = ctypes.windll.user32.GetAsyncKeyState
        return any(state(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C))
    except Exception:
        return True


def _is_modifier(name: str) -> bool:
    return any(m in name for m in ("ctrl", "alt", "shift", "windows", "cmd"))


class Clicker:
    def __init__(self, act, now=time.monotonic, mods_held=modifiers_held):
        self._act = act                    # act(action, key): "next" / "prev", the key's name
        self._now = now
        self._mods_held = mods_held
        self._typed_at = None              # when a letter or digit was last typed
        self._down: set = set()            # keys held (Windows repeats the key-down)
        self._mods: set = set()

    def on_event(self, event) -> None:
        """For keyboard.hook: every key press and release, in any program."""
        name = getattr(event, "name", None)
        if name:
            self.key(str(name).lower(), getattr(event, "event_type", "") == "down")

    def key(self, name: str, down: bool) -> None:
        if _is_modifier(name):
            (self._mods.add if down else self._mods.discard)(name)
            return
        if not down:
            self._down.discard(name)
            return
        if name in self._down:
            return
        self._down.add(name)
        if (len(name) == 1 and name.isalnum()) or name in EDITING:
            self._typed_at = self._now()
            return
        if self._mods:
            if self._mods_held():
                return
            self._mods.clear()             # a release that never arrived (Win+L, Ctrl+Alt+Del, AltGr)
        if name in PAGES:
            self._act(PAGES[name], name)
        elif name in ARROWS:
            if self._typed_at is None or self._now() - self._typed_at >= TYPING_QUIET_S:
                self._act(ARROWS[name], name)
