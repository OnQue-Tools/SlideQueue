"""
theme.py — the look every SlideQueue screen shares (1.14.0): the colours, the type scale, the corner radii and
control heights, and the dark title bar. The window (ui.py), the PDF presenter screen (pdf_viewer.py) and the
icons (icons.py) all take their values from here, so the screens cannot drift apart again.

Nothing here imports Tk or customtkinter: pdf_viewer.py and the tests can use it on its own.
"""
from __future__ import annotations

import sys

FONT = "Helvetica Neue" if sys.platform == "darwin" else "Segoe UI"

# The type scale: four sizes, regular or bold. (Before 1.14.0 the window used eight sizes and an italic.)
F_CAP = 10          # captions: help text, chips, the status bar
F_BODY = 11         # body text, labels, section titles
F_CTRL = 12         # controls: buttons, inputs, deck names
F_HEAD = 16         # headings: the app name, a dialog's title

# Corner radii: controls and cards. Bars that span the window are square.
R_CTRL = 9
R_CARD = 12

# Control heights: small (in a row, a chip button), an input or ordinary button, the transport bar.
H_SMALL = 26
H_INPUT = 32
H_BAR = 44

# An almost black window, dark grey cards with a hairline border, and see-through buttons with a thin coloured
# outline. Green is "on screen" (Start, Arm, the live deck), blue is the next action (Next, Add, Save), amber
# is "busy" or "needs a look", red is only for removing and for errors.
COLORS = {
    "bg":           "#09090a",
    "bg_card":      "#161618",
    "bg_input":     "#1f1f23",
    "bg_row":       "#121214",     # a deck row that is not on screen
    "border":       "#303036",
    "hairline":     "#2a2a2f",     # the border round a card or an idle row
    "text":         "#f4f4f6",
    "text_dim":     "#a0a0aa",
    "text_muted":   "#8b8b96",     # 1.14.0: was #6c6c76, 3.5:1 on a card; now 5.4:1
    "accent":       "#e5484d",     # red: remove, errors, "not reachable"
    "accent_hover": "#c93c41",
    "success":      "#2ecc71",
    "blue":         "#3b82f6",
    "amber":        "#f59e0b",
    "room_control": "#4CC9F0",     # OnQue Room Control's cyan (its on-air colour)
}

# An outlined button or row in one of the tones: (fill, fill when hovered, text, outline).
TONES = {
    "blue":  ("#0f1a30", "#16284a", "#a9c8ff", COLORS["blue"]),
    "green": ("#0e2419", "#143524", "#8ff0b8", COLORS["success"]),
    "red":   ("#2a1214", "#3d181b", "#ff9c9f", COLORS["accent"]),
    "amber": ("#2a2010", "#3a2a12", "#ffd08a", COLORS["amber"]),
}


def luminance(hex_color: str) -> float:
    """Relative luminance of "#rrggbb" (WCAG 2)."""
    def lin(v: int) -> float:
        c = v / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(fg: str, bg: str) -> float:
    """Contrast ratio of two colours (WCAG 2): 4.5 is the least for small text."""
    a, b = luminance(fg), luminance(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    return int(h[4:6] + h[2:4] + h[0:2], 16)          # Windows wants 0x00bbggrr


def dark_title_bar(window) -> bool:
    """Give a Tk window Windows' dark title bar, in the window's own black on Windows 11. True if Windows
    took it. A white title bar on a black window was the first thing that looked unfinished."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute

        def put(attr: int, value: int) -> int:
            v = ctypes.c_int(value)
            return dwm(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))

        ok = put(20, 1) == 0                              # DWMWA_USE_IMMERSIVE_DARK_MODE
        if not ok:
            ok = put(19, 1) == 0                          # the same, on Windows 10 before 20H1
        put(35, _colorref(COLORS["bg"]))                  # DWMWA_CAPTION_COLOR  (Windows 11; ignored before)
        put(34, _colorref(COLORS["border"]))              # DWMWA_BORDER_COLOR
        put(36, _colorref(COLORS["text"]))                # DWMWA_TEXT_COLOR
        return ok
    except Exception:                                     # noqa: BLE001
        return False


def has_dark_title_bar(window) -> bool:
    """What Windows says about the window's title bar (for the tests)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        v = ctypes.c_int(0)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v),
                                                           ctypes.sizeof(v)) == 0 and v.value:
                return True
        return False
    except Exception:                                     # noqa: BLE001
        return False
