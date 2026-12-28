"""
hotkey.py — System-wide keyboard shortcut registration (Ctrl+Shift+N = next).

Windows: the `keyboard` library hooks low-level keyboard events, so the hotkey
fires even when the playlist window is not focused.
macOS: a Quartz event tap (needs the Accessibility permission; `keyboard` needs root there). The tap only
looks: every key event passes through unchanged. Without Accessibility the tap can't be made, and the hotkey
stays off (printed once); retry() makes it once the permission is given, without a restart.
Since 1.16.0 the same tap hears Esc and every key (the clicker, clicker.py), named as the Windows hook names
them (mac_key_events), so one set of rules serves both systems.

The registered callback is invoked from the hook / tap thread.
Callers are responsible for marshalling the work onto the main thread
(e.g. via root.after(0, callback)) before touching tkinter.
"""
from __future__ import annotations

import sys
import threading
from typing import Callable, Optional

HOTKEY = "ctrl+shift+n"

_MAC = sys.platform == "darwin"
_KEY_N = 45                                  # kVK_ANSI_N
_CTRL, _SHIFT, _OPT, _CMD = 0x40000, 0x20000, 0x80000, 0x100000   # kCGEventFlagMask…

_registered: bool = False
_callback: Optional[Callable[[], None]] = None
_escape = None                               # the Esc registration
_keys = None                                 # the every-key registration (clicker)
_mac_loop = None                             # the tap thread's CFRunLoop (to stop it)
_mac_escape: Optional[Callable[[], None]] = None     # Mac: called at every Esc press
_mac_keys = None                             # Mac: called with every key press and release (a _MacKey)
_mac_told = False                            # "needs Accessibility" was printed

# The tap's events (CGEventType) and key codes (Carbon's kVK_…), in the names the `keyboard` library gives.
_KEY_DOWN, _KEY_UP, _FLAGS_CHANGED = 10, 11, 12
_KEY_ESC = 53
_MAC_NAMES = {121: "page down", 116: "page up", 124: "right", 123: "left", 126: "up", 125: "down", 53: "esc",
              51: "backspace", 117: "delete", 36: "enter", 76: "enter", 48: "tab", 115: "home", 119: "end",
              49: "space"}
_MAC_LETTERS = {0: "a", 1: "s", 2: "d", 3: "f", 4: "h", 5: "g", 6: "z", 7: "x", 8: "c", 9: "v", 11: "b", 12: "q",
                13: "w", 14: "e", 15: "r", 16: "y", 17: "t", 18: "1", 19: "2", 20: "3", 21: "4", 22: "6", 23: "5",
                25: "9", 26: "7", 28: "8", 29: "0", 31: "o", 32: "u", 34: "i", 35: "p", 37: "l", 38: "j", 40: "k",
                45: "n", 46: "m"}
_MAC_MODIFIERS = {56: ("shift", _SHIFT), 60: ("shift", _SHIFT), 59: ("ctrl", _CTRL), 62: ("ctrl", _CTRL),
                  58: ("alt", _OPT), 61: ("alt", _OPT), 55: ("cmd", _CMD), 54: ("cmd", _CMD)}


class _MacKey:
    """What clicker.Clicker.on_event reads of a keyboard.KeyboardEvent."""
    __slots__ = ("name", "event_type")

    def __init__(self, name: str, down: bool) -> None:
        self.name, self.event_type = name, "down" if down else "up"


def mac_key_events(etype: int, keycode: int, flags: int) -> list:
    """One event of the tap as [(key name, down)]. A letter or digit is named by its place on a US keyboard
    (what matters is that one was typed); a modifier comes as "flags changed" and is down while its flag is
    set, so the left and the right one together are one key held."""
    if etype == _FLAGS_CHANGED:
        mod = _MAC_MODIFIERS.get(keycode)
        return [(mod[0], bool(flags & mod[1]))] if mod else []
    if etype not in (_KEY_DOWN, _KEY_UP):
        return []
    name = _MAC_NAMES.get(keycode) or _MAC_LETTERS.get(keycode) or f"key {keycode}"
    return [(name, etype == _KEY_DOWN)]


def _quietly(fn, *args) -> None:
    try:
        fn(*args)
    except Exception as exc:                                  # noqa: BLE001  the tap must go on
        print(f"[hotkey] {exc}")


def mac_event(etype: int, keycode: int, flags: int, repeat: bool) -> None:
    """One event of the tap, on the tap's thread: Ctrl+Shift+N, Esc, and every key for the clicker."""
    if etype == _KEY_DOWN and not repeat:
        if is_hotkey(keycode, flags):
            _quietly(_dispatch)
        if keycode == _KEY_ESC and _mac_escape is not None:
            _quietly(_mac_escape)
    keys = _mac_keys
    if keys is not None:
        for name, down in mac_key_events(etype, keycode, flags):
            _quietly(keys, _MacKey(name, down))


def active() -> bool:
    """Whether keys in other programs are heard. On a Mac: the tap is up (Accessibility was given)."""
    return _registered if _MAC else (_registered or _escape is not None or _keys is not None)


def accessibility_given() -> bool:
    """Mac: whether this program has the Accessibility permission. Asks macOS; shows nothing."""
    try:
        import ctypes
        lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except Exception:                                         # noqa: BLE001
        return False


def retry() -> bool:
    """Mac: make the tap now if it could not be made before and the permission has been given since."""
    global _registered
    if _MAC and not _registered and (_callback or _mac_escape or _mac_keys) and accessibility_given():
        _registered = _start_mac_tap()
    return active()


def is_hotkey(keycode: int, flags: int) -> bool:
    """Ctrl+Shift+N, and not with Command or Option."""
    return (keycode == _KEY_N and bool(flags & _CTRL) and bool(flags & _SHIFT)
            and not flags & (_OPT | _CMD))


def register(callback: Callable[[], None]) -> None:
    """
    Register *callback* as the Ctrl+Shift+N handler.

    Safe to call multiple times; subsequent calls replace the callback
    but do not install a second hook.
    """
    global _callback, _registered
    _callback = callback
    if not _registered:
        if _MAC:
            _registered = _start_mac_tap()
        else:
            import keyboard
            keyboard.add_hotkey(HOTKEY, _dispatch, suppress=False)
            _registered = True


def register_escape(callback: Callable[[], None]) -> None:
    """Call *callback* whenever Esc is pressed, in any program. The key still reaches that program."""
    global _escape, _mac_escape, _registered
    if _MAC:
        _mac_escape = callback
        if not _registered:
            _registered = _start_mac_tap()
        return
    if _escape is None:
        import keyboard
        _escape = keyboard.add_hotkey("esc", callback, suppress=False)


def register_keys(callback) -> None:
    """Call *callback(event)* for every key press and release, in any program. The keys still reach it.
    *event* has .name and .event_type ("down" / "up"), on both systems."""
    global _keys, _mac_keys, _registered
    if _MAC:
        _mac_keys = callback
        if not _registered:
            _registered = _start_mac_tap()
        return
    if _keys is None:
        import keyboard
        _keys = keyboard.hook(callback)


def unregister() -> None:
    """Remove the global hotkey registrations."""
    global _registered, _escape, _keys, _mac_loop, _mac_escape, _mac_keys
    _mac_escape = _mac_keys = None
    if _keys is not None:
        try:
            import keyboard
            keyboard.unhook(_keys)
        except Exception:
            pass
        _keys = None
    if _escape is not None:
        try:
            import keyboard
            keyboard.remove_hotkey(_escape)
        except Exception:
            pass
        _escape = None
    if not _registered:
        return
    if _MAC:
        try:
            import Quartz
            if _mac_loop is not None:
                Quartz.CFRunLoopStop(_mac_loop)
        except Exception:
            pass
        _mac_loop = None
    else:
        try:
            import keyboard
            keyboard.remove_hotkey(HOTKEY)
        except Exception:
            pass
    _registered = False


def _dispatch() -> None:
    """Internal handler called by the keyboard hook thread."""
    if _callback is not None:
        _callback()


def _start_mac_tap() -> bool:
    """Start the key-down tap on its own thread; True when it is running."""
    made = threading.Event()
    result = {"ok": False}

    def run():
        global _mac_loop
        import Quartz

        def on_event(_proxy, etype, event, _refcon):
            if etype in (_KEY_DOWN, _KEY_UP, _FLAGS_CHANGED):
                try:
                    mac_event(etype, Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode),
                              Quartz.CGEventGetFlags(event),
                              bool(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat)))
                except Exception as exc:                      # noqa: BLE001
                    print(f"[hotkey] {exc}")
            elif etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                Quartz.CGEventTapEnable(tap, True)            # macOS switched the tap off: switch it back on
            return event

        global _mac_told
        mask = (Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown) | Quartz.CGEventMaskBit(Quartz.kCGEventKeyUp)
                | Quartz.CGEventMaskBit(Quartz.kCGEventFlagsChanged))
        tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                      Quartz.kCGEventTapOptionDefault, mask, on_event, None)
        if tap is None:
            if not _mac_told:
                _mac_told = True
                print("[hotkey] Ctrl+Shift+N, the clicker and Esc in other programs need Accessibility "
                      "(System Settings → Privacy & Security → Accessibility)")
            made.set()
            return
        source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        _mac_loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(_mac_loop, source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap, True)
        result["ok"] = True
        made.set()
        Quartz.CFRunLoopRun()

    threading.Thread(target=run, name="hotkey-tap", daemon=True).start()
    made.wait(3.0)
    return result["ok"]
