"""
test_icons.py — the taskbar shows SlideQueue's icon, not Tk's feather.

    python legacy/test_icons.py

Reported (2026-11-18): the taskbar button showed a feather. Measured on the running 1.4.1: the window's own icon
was the new one but only 16 px (blurry when big), and the window CLASS icon — which the taskbar used — was still
Tk's default feather.

  1. the window class icon (taskbar / Alt-Tab) is SlideQueue's icon, not the feather
  2. the window's big icon is a real large image (>= 32 px), not the 16 px one stretched
  3. the window's small icon (title bar) is SlideQueue's icon
  4. running from source finds files/ too (the header logo and icons load outside the packaged app)
"""
from __future__ import annotations

import ctypes
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32ui  # noqa: E402

import test_layout as T  # noqa: E402  (stand-in controller + helpers)
import ui  # noqa: E402

FAILS: list[str] = []
user32 = ctypes.windll.user32
user32.GetParent.restype = ctypes.c_void_p
user32.SendMessageW.restype = ctypes.c_void_p
user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
user32.GetClassLongPtrW.restype = ctypes.c_void_p
user32.GetClassLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
WM_GETICON, ICON_SMALL, ICON_BIG, GCLP_HICON = 0x007F, 0, 1, -14


def check(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def pixels(hicon, size=48):
    """Draw an icon on white and return its pixels (list of RGB tuples)."""
    screen = win32ui.CreateDCFromHandle(win32gui.GetDC(0))
    bmp = win32ui.CreateBitmap(); bmp.CreateCompatibleBitmap(screen, size, size)
    mem = screen.CreateCompatibleDC(); mem.SelectObject(bmp)
    mem.FillSolidRect((0, 0, size, size), 0x00FFFFFF)
    win32gui.DrawIconEx(mem.GetHandleOutput(), 0, 0, int(hicon), size, size, 0, None, win32con.DI_NORMAL)
    raw = bmp.GetBitmapBits(True)   # BGRA
    return [(raw[i + 2], raw[i + 1], raw[i]) for i in range(0, len(raw), 4)]


def navy_share(hicon) -> float:
    """Share of pixels in the icon's dark navy (#1A1A2E): ~half of SlideQueue's icon, none of the blue feather."""
    if not hicon:
        return 0.0
    px = pixels(hicon)
    return sum(1 for r, g, b in px if abs(r - 0x1A) < 18 and abs(g - 0x1A) < 18 and abs(b - 0x2E) < 22) / len(px)


def icon_size(hicon) -> int:
    if not hicon:
        return 0
    info = win32gui.GetIconInfo(int(hicon))
    bm = win32gui.GetObject(info[4] or info[3])
    return bm.bmWidth


def main() -> int:
    # 4. source run: files/ is found without the packaged app's _MEIPASS
    path = ui._files_path("slidequeue_icon.ico")
    check(os.path.exists(path), f"4. from source, files/ is found ({path})")

    u, _c = T.make()
    T.pump(u, 10)
    hwnd = user32.GetParent(u._root.winfo_id()) or u._root.winfo_id()
    cls_big = user32.GetClassLongPtrW(hwnd, GCLP_HICON)
    # What Windows actually shows: the window's own icon when it has one, otherwise its class icon.
    win_big = user32.SendMessageW(hwnd, WM_GETICON, ICON_BIG, 0) or cls_big
    win_small = user32.SendMessageW(hwnd, WM_GETICON, ICON_SMALL, 0) or user32.GetClassLongPtrW(hwnd, -34)
    check(navy_share(cls_big) > 0.25, f"1. class icon (taskbar) is SlideQueue's, not the feather (navy share {navy_share(cls_big):.2f})")
    check(navy_share(win_big) > 0.25 and icon_size(win_big) >= 32,
          f"2. big icon is SlideQueue's at >= 32 px (navy {navy_share(win_big):.2f}, size {icon_size(win_big)})")
    check(navy_share(win_small) > 0.25, f"3. small icon is SlideQueue's (navy share {navy_share(win_small):.2f})")
    T.close(u)

    print(f"\n{'FAILED: ' + str(len(FAILS)) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
