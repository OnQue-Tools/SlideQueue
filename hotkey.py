"""
hotkey.py — System-wide keyboard shortcut registration (Ctrl+Shift+N = next).

Windows: the `keyboard` library hooks low-level keyboard events, so the hotkey
fires even when the playlist window is not focused.
macOS: a Quartz event tap (needs the Accessibility permission; `keyboard` needs root there). The tap only
looks: every key event passes through unchanged. Without Accessibility the tap can't be made, and the hotkey
stays off (printed once).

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
    """Call *callback* whenever Esc is pressed, in any program. The key still reaches that program.
    Windows only: on a Mac nothing is registered (the tap watches Ctrl+Shift+N alone)."""
    global _escape
    if _MAC:
        return
    if _escape is None:
        import keyboard
        _escape = keyboard.add_hotkey("esc", callback, suppress=False)


def register_keys(callback) -> None:
    """Call *callback(event)* for every key press and release, in any program. The keys still reach it.
    Windows only: on a Mac nothing is registered."""
    global _keys
    if _MAC:
        return
    if _keys is None:
        import keyboard
        _keys = keyboard.hook(callback)


def unregister() -> None:
    """Remove the global hotkey registrations."""
    global _registered, _escape, _keys, _mac_loop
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
            if etype == Quartz.kCGEventKeyDown:
                code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                repeat = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat)
                if not repeat and is_hotkey(code, Quartz.CGEventGetFlags(event)):
                    try:
                        _dispatch()
                    except Exception as exc:                  # noqa: BLE001
                        print(f"[hotkey] {exc}")
            elif etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                Quartz.CGEventTapEnable(tap, True)            # macOS switched the tap off: switch it back on
            return event

        tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                      Quartz.kCGEventTapOptionDefault,
                                      Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown), on_event, None)
        if tap is None:
            print("[hotkey] Ctrl+Shift+N needs Accessibility "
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
