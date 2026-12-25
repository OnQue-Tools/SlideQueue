"""
pv_input.py — the Windows side of a deck's Presenter View (SlideQueue 1.11.0): every call that touches the
registry, PowerPoint's Presenter View window, the screen or the mouse. deck_views.py holds the rules;
player.py calls both from its PowerPoint worker thread.

What was measured on PowerPoint 16 (2026-12-22) and is relied on here:

  * The pane sizes are two REG_SZ fractions in HKCU\\Software\\Microsoft\\Office\\<ver>\\PowerPoint\\PresenterView.
    PowerPoint reads them at each show start and writes them when a show ends.
  * The notes text size changes with Ctrl + mouse wheel sent as real input while the pointer is over the notes.
    It needs neither keyboard focus nor the window in front. A wheel message posted to the window does nothing,
    and the window's controls are not reachable through UI Automation.
  * The window's class is PodiumParent. The notes are in the lower outer corner: on the left with a
    right-to-left Office (mirrored), on the right otherwise.
  * The clock and the timer are in the top 7% of the window, the slide counter in the bottom 4%: they change by
    themselves. Nothing else between them does, unless the slide itself moves (a video, an animation).

Windows gives a wheel notch to the window under the pointer at that instant, wherever SlideQueue put the
pointer a moment before: a hand on the mouse can have moved it. So every notch looks at where the pointer
really is, puts it back when it was moved, and looks again once Ctrl is down, right before the wheel.

Window positions, the pointer and pictures of the screen are only in the same units (screen pixels) when the
thread is DPI-aware: see physical_pixels().

Nothing here raises on a failure of Windows or PowerPoint: a function returns its "could not" value and prints
why, because none of this may ever stop a deck from going on air. grab() is the one exception (it has no value
to return).
"""
from __future__ import annotations

import ctypes
import time
import winreg
from contextlib import contextmanager
from ctypes import wintypes
from typing import Optional

PANES_SPLIT = "PodiumViewSlideAndSplitArea"        # the vertical divider
PANES_NOTES = "PodiumViewPreviewAndNotesArea"      # the divider between the next slide and the notes
PRESENTER_CLASS = "PodiumParent"

AIM_IN, AIM_DOWN = 0.04, 0.90                      # the aim point: 4% in from the outer edge, 90% down
BAND_TOP, BAND_BOTTOM = 0.14, 0.94                 # the part of the window watched for a change in the notes
POINTER_SLACK = 4                                  # px the pointer may be off the aim point (a resting hand)
PER_MONITOR_AWARE_V2 = -4                          # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
NOISE = 24                                         # a pixel differing by less is not a change
VK_CONTROL = 0x11
WHEEL_DELTA = 120

# Primary language ids (LCID & 0x3FF) of the right-to-left Office interface languages.
_RTL_LANGS = {0x01, 0x0D, 0x20, 0x29, 0x5A, 0x65}  # Arabic, Hebrew, Urdu, Persian, Syriac, Divehi


# ── the registry ──────────────────────────────────────────────────────────────────────────────────────────

def office_version(reg=winreg) -> Optional[str]:
    """The installed Office version key ("16.0"), newest first; None when there is none."""
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, r"Software\Microsoft\Office") as k:
            for ver in ("16.0", "15.0", "14.0"):
                try:
                    with reg.OpenKey(k, ver):
                        return ver
                except OSError:
                    continue
    except OSError:
        pass
    return None


def _panes_path(reg) -> Optional[str]:
    ver = office_version(reg)
    return None if ver is None else f"Software\\Microsoft\\Office\\{ver}\\PowerPoint\\PresenterView"


def is_fraction(value) -> bool:
    """A pane size as PowerPoint stores it: text holding a number strictly between 0 and 1."""
    if not isinstance(value, str):
        return False
    try:
        return 0.0 < float(value) < 1.0
    except ValueError:
        return False


def read_panes(reg=winreg) -> Optional[tuple]:
    """(split, notes) as PowerPoint stores them, or None when they are not there."""
    try:
        path = _panes_path(reg)
        if path is None:
            return None
        with reg.OpenKey(reg.HKEY_CURRENT_USER, path) as k:
            split, _ = reg.QueryValueEx(k, PANES_SPLIT)
            notes, _ = reg.QueryValueEx(k, PANES_NOTES)
        return (str(split), str(notes))
    except OSError:
        return None
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not read the pane sizes: {exc}")
        return None


def write_panes(split: str, notes: str, reg=winreg) -> bool:
    """Set the pane sizes PowerPoint will read at the next show start. Refuses anything but two fractions."""
    if not (is_fraction(split) and is_fraction(notes)):
        print(f"[pv] pane sizes not written, not fractions: {split!r} {notes!r}")
        return False
    try:
        path = _panes_path(reg)
        if path is None:
            return False
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, path, 0, reg.KEY_SET_VALUE) as k:
            reg.SetValueEx(k, PANES_SPLIT, 0, reg.REG_SZ, split)
            reg.SetValueEx(k, PANES_NOTES, 0, reg.REG_SZ, notes)
        return True
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not write the pane sizes: {exc}")
        return False


# ── which way round the window is ─────────────────────────────────────────────────────────────────────────

def is_rtl_lcid(lcid: int) -> bool:
    return (int(lcid) & 0x3FF) in _RTL_LANGS


def office_mirrored(app) -> Optional[bool]:
    """Whether Office's interface language is right-to-left, which mirrors Presenter View (the deck's own
    direction does not). *app* is PowerPoint.Application. None when it cannot say: the caller then sends no
    input at all, because a wrong guess would aim at the side the current slide is on."""
    try:
        return is_rtl_lcid(app.LanguageSettings.LanguageID(2))        # 2 = msoLanguageIDUI
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] Office did not say its interface language: {exc}")
        return None


# ── the window, the point, the strip ──────────────────────────────────────────────────────────────────────

SHOW_CLASS = "screenClass"                         # the slide show window (the audience's)
EDIT_CLASS = "PPTFrameClass"                       # PowerPoint's editing window


def find_presenter_window(pid: int = 0) -> Optional[tuple]:
    """(hwnd, (x, y, w, h)) of the visible Presenter View window. It is found by its class, which only
    PowerPoint has: PowerPoint will not give its window handles to a connection like SlideQueue's (HWND fails
    with "Member not found" on 64-bit Office), so there is no handle or process id to go by. With *pid*, only
    a window of that process counts."""
    try:
        import win32gui
        import win32process
        found = []

        def _each(hwnd, _):
            try:
                if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == PRESENTER_CLASS
                        and (not pid or win32process.GetWindowThreadProcessId(hwnd)[1] == pid)):
                    x, y, r, b = win32gui.GetWindowRect(hwnd)
                    if r - x >= 200 and b - y >= 200:
                        found.append((int(hwnd), (x, y, r - x, b - y)))
            except Exception:                              # noqa: BLE001
                pass
            return True

        win32gui.EnumWindows(_each, None)
        return found[0] if found else None
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not look for the Presenter View window: {exc}")
        return None


def _describe(rows) -> str:
    """rows of (class, visible, minimized, w, h) as one line of text."""
    out = []
    for cls, visible, minimized, w, h in rows[:6]:
        out.append(f"{cls} hidden" if not visible else f"{cls} minimized" if minimized else f"{cls} {w}x{h}")
    return ", ".join(out)


def find_show_window(presenter_hwnd: int) -> int:
    """The slide show window (the audience's) of the PowerPoint that owns that Presenter View window; 0 when
    there is none to be found."""
    try:
        import win32gui
        import win32process
        pid = win32process.GetWindowThreadProcessId(int(presenter_hwnd))[1]
        found = []

        def _each(hwnd, _):
            try:
                if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == SHOW_CLASS
                        and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
                    x, y, r, b = win32gui.GetWindowRect(hwnd)
                    if r - x >= 200 and b - y >= 200:
                        found.append(int(hwnd))
            except Exception:                              # noqa: BLE001
                pass
            return True

        win32gui.EnumWindows(_each, None)
        return found[0] if len(found) == 1 else 0           # two: which is the audience's cannot be told
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not look for the slide show window: {exc}")
        return 0


def describe_windows() -> str:
    """PowerPoint's top-level windows (show, Presenter View, editor), as one line of text: what a refusal
    shows when the Presenter View window was not found. The installed app has no log, so the reason has to
    carry what was seen. Shown windows first. "" when there is nothing to say."""
    try:
        import win32gui
        rows = []

        def _each(hwnd, _):
            try:
                cls = win32gui.GetClassName(hwnd)
                if cls not in (PRESENTER_CLASS, SHOW_CLASS, EDIT_CLASS):
                    return True
                visible = bool(win32gui.IsWindowVisible(hwnd))
                if not visible and cls == EDIT_CLASS:
                    return True
                x, y, r, b = win32gui.GetWindowRect(hwnd)
                rows.append((cls, visible, bool(win32gui.IsIconic(hwnd)), r - x, b - y))
            except Exception:                              # noqa: BLE001
                pass
            return True

        win32gui.EnumWindows(_each, None)
        rows.sort(key=lambda row: (not row[1], row[2]))
        return _describe(rows)
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not list PowerPoint's windows: {exc}")
        return ""


def aim_point(rect: tuple, mirrored: bool) -> tuple:
    """Where the pointer goes: a fixed point in the lower outer corner of the notes side. It needs no pane
    sizes (at Save they are out of date: the speaker has just dragged the dividers) and it can never be on the
    current slide, which is on the other side of the window."""
    x, y, w, h = rect
    side = AIM_IN if mirrored else 1.0 - AIM_IN
    return (int(round(x + side * w)), int(round(y + AIM_DOWN * h)))


def band(rect: tuple) -> tuple:
    """The part of the window watched for a change in the notes, as a screen box (left, top, right, bottom):
    the full width and nearly the full height, so the notes are in it wherever the dividers are and however
    short they are. Left out: the clock and timer at the top and the slide counter at the bottom."""
    x, y, w, h = rect
    return (x, int(round(y + BAND_TOP * h)), x + w, int(round(y + BAND_BOTTOM * h)))


def grab(box: tuple):
    """A greyscale picture of that box of the screen. Raises when the screen cannot be read."""
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=box, all_screens=True).convert("L")


def _changed_pixels(a, b):
    from PIL import ImageChops
    return ImageChops.difference(a, b).point(lambda v: 255 if v > NOISE else 0)


def differs(a, b) -> bool:
    """Whether picture *b* shows a change against *a*. (There is no mask for 'what moves by itself': a video
    does not stay in the pixels it first moved in. The caller refuses to count while the picture moves.)"""
    if a.size != b.size:
        return True
    return _changed_pixels(a, b).getbbox() is not None


# ── units ─────────────────────────────────────────────────────────────────────────────────────────────────

def _set_thread_dpi(value: int):
    fn = ctypes.windll.user32.SetThreadDpiAwarenessContext
    fn.restype = ctypes.c_void_p
    fn.argtypes = [ctypes.c_void_p]
    return fn(ctypes.c_void_p(value))


@contextmanager
def physical_pixels(set_ctx=None):
    """For the block, this thread sees window positions and the pointer in screen pixels, on every screen,
    whatever its scaling: the units a picture of the screen (grab) is in. SlideQueue's process is not always
    DPI-aware, and then Windows hands out scaled positions that do not match the picture. On a Windows that
    cannot do this the block runs as it is."""
    set_ctx = set_ctx or _set_thread_dpi
    old = None
    try:
        old = set_ctx(PER_MONITOR_AWARE_V2)
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not switch this thread to screen pixels: {exc}")
    try:
        yield
    finally:
        if old:
            try:
                set_ctx(old)
            except Exception:                              # noqa: BLE001
                pass


def monitor_rect(hwnd: int) -> Optional[tuple]:
    """(x, y, w, h) of the screen the window is on, in this thread's units; None when it cannot be told."""
    try:
        import win32api
        info = win32api.GetMonitorInfo(win32api.MonitorFromWindow(int(hwnd), 2))   # 2 = nearest
        x, y, r, b = info["Monitor"]
        return (x, y, r - x, b - y)
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not read the output screen's place: {exc}")
        return None


# ── the pointer and the notch ─────────────────────────────────────────────────────────────────────────────

_u32 = ctypes.windll.user32
_u32.WindowFromPoint.restype = wintypes.HWND
_u32.WindowFromPoint.argtypes = [wintypes.POINT]
_u32.GetAncestor.restype = wintypes.HWND
_u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_void_p)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_void_p)]


class _U(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(kind: str, value: int) -> None:
    """Real input through SendInput: ("key_down" | "key_up", virtual key) or ("wheel", delta)."""
    i = _INPUT()
    if kind == "wheel":
        i.type = 0                                          # INPUT_MOUSE
        i.u.mi.mouseData = value & 0xFFFFFFFF
        i.u.mi.dwFlags = 0x0800                             # MOUSEEVENTF_WHEEL
    else:
        i.type = 1                                          # INPUT_KEYBOARD
        i.u.ki.wVk = value
        i.u.ki.dwFlags = 2 if kind == "key_up" else 0       # KEYEVENTF_KEYUP
    if _u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(_INPUT)) != 1:
        raise OSError(f"SendInput refused {kind}")


def window_under(point: tuple) -> int:
    """The top-level window at that point of the screen (0 when there is none)."""
    h = _u32.WindowFromPoint(wintypes.POINT(int(point[0]), int(point[1])))
    return int(_u32.GetAncestor(h, 2) or 0) if h else 0     # 2 = GA_ROOT


def _get_pointer() -> tuple:
    p = wintypes.POINT()
    _u32.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y)


def _put_pointer(point: tuple) -> None:
    _u32.SetCursorPos(int(point[0]), int(point[1]))


def _inside(point: tuple, rect: tuple) -> bool:
    x, y, w, h = rect
    return x <= point[0] < x + w and y <= point[1] < y + h


@contextmanager
def pointer_at(point: tuple, keep_off: tuple, get=None, put=None):
    """Hold the pointer at *point* for the block. Afterwards it goes back where it was, unless that was on the
    output screen (*keep_off*, as x, y, w, h): moving the pointer there could show it to the audience, so it
    stays on the notes."""
    get, put = get or _get_pointer, put or _put_pointer
    before = get()
    put(point)
    try:
        yield
    finally:
        if not _inside(before, keep_off):
            try:
                put(before)
            except Exception as exc:                       # noqa: BLE001
                print(f"[pv] could not put the pointer back: {exc}")


def _near(pos: tuple, point: tuple) -> bool:
    return abs(pos[0] - point[0]) <= POINTER_SLACK and abs(pos[1] - point[1]) <= POINTER_SLACK


def _pointer_on_notes(hwnd: int, point: tuple, get, put) -> bool:
    """Whether the pointer is at *point* with Presenter View under it, right now. A hand may have moved it:
    then it is put back first. False when it will not stay, or another window is under it."""
    try:
        pos = get()
        if not _near(pos, point):
            put(point)
            pos = get()
            if not _near(pos, point):
                print("[pv] the pointer will not stay on the notes: nothing sent")
                return False
        if window_under(pos) != hwnd:
            print("[pv] Presenter View is not the window under the pointer: nothing sent")
            return False
        return True
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] could not tell where the pointer is: {exc}")
        return False


def notch(hwnd: int, point: tuple, direction: int, send=None, get=None, put=None) -> bool:
    """One Ctrl + wheel notch at *point* (+1 larger, -1 smaller). The wheel goes to the window under the
    pointer, so the pointer's real place is looked at twice: before anything is sent, and again once Ctrl is
    down, right before the wheel. No wheel is sent unless the pointer is at *point* and the Presenter View
    window *hwnd* is under it. Ctrl is held only around the wheel and is released whatever happens."""
    send, get, put = send or _send, get or _get_pointer, put or _put_pointer
    if not _pointer_on_notes(hwnd, point, get, put):
        return False
    ok = False
    try:
        send("key_down", VK_CONTROL)
        time.sleep(0.04)
        if _pointer_on_notes(hwnd, point, get, put):       # a hand may have moved it while Ctrl went down
            send("wheel", WHEEL_DELTA * (1 if direction > 0 else -1))
            time.sleep(0.06)
            ok = True
    except Exception as exc:                               # noqa: BLE001
        print(f"[pv] notch not sent: {exc}")
    finally:
        try:
            send("key_up", VK_CONTROL)
        except Exception as exc:                           # noqa: BLE001
            print(f"[pv] could not release Ctrl: {exc}")
    return ok
