"""
icons.py — SlideQueue's own icons (1.14.0), drawn as vector shapes instead of symbol characters.

Before, the window's icons were characters of whatever font Windows fell back to ("⚙", "🔗", "⬇", "✕"…):
they changed look from one PC to the next, and the drop arrow came out as an empty box on some. Each icon here
is a 24 x 24 line drawing, rendered through MuPDF (already in the app for PDFs) at the size and in the colour
asked for, so it is sharp at any display scaling and the same everywhere.

    icons.image("gear", "#a0a0aa", 64)           -> a PIL RGBA image
    icons.ctk("gear", "#a0a0aa", 16)             -> a CTkImage for a CTk button or label
    icons.tk("gear", "#a0a0aa", 24, master)      -> a Tk PhotoImage (for plain Tk widgets)
"""
from __future__ import annotations

import math
import warnings

_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
        'stroke="#000" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
_SOLID = 'fill="#000" stroke="none"'


def _p(*paths: str) -> str:
    return "".join(f'<path d="{d}"/>' for d in paths)


def _gear() -> str:
    teeth = []
    for i in range(8):
        a = math.radians(i * 45)
        x1, y1 = 12 + 6.4 * math.cos(a), 12 + 6.4 * math.sin(a)
        x2, y2 = 12 + 9.2 * math.cos(a), 12 + 9.2 * math.sin(a)
        teeth.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke-width="3.4" '
                     f'stroke-linecap="butt"/>')
    return "".join(teeth) + '<circle cx="12" cy="12" r="6.2"/><circle cx="12" cy="12" r="2.4"/>'


def _grip() -> str:
    return "".join(f'<circle cx="{x}" cy="{y}" r="1.6" {_SOLID}/>' for x in (9, 15) for y in (6, 12, 18))


SHAPES = {
    "gear":      _gear(),
    "link":      _p("M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71",
                    "M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"),
    "drop":      _p("M12 3v12", "M7 10l5 5 5-5", "M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"),
    "refresh":   _p("M20 12a8 8 0 1 1-2.6-5.9", "M20 4v5h-5"),
    "play":      f'<polygon points="7,4.5 19.5,12 7,19.5" {_SOLID}/><polygon points="7,4.5 19.5,12 7,19.5"/>',
    "next":      (f'<polygon points="5,5 15,12 5,19" {_SOLID}/><polygon points="5,5 15,12 5,19"/>'
                  '<path d="M19 5v14"/>'),
    "stop":      f'<rect x="6" y="6" width="12" height="12" rx="2" {_SOLID}/>',
    "left":      _p("M15 6l-6 6 6 6"),
    "right":     _p("M9 6l6 6-6 6"),
    "down":      _p("M6 9l6 6 6-6"),
    "grip":      _grip(),
    "arrow_up":  _p("M12 19V5", "M6 11l6-6 6 6"),
    "arrow_down": _p("M12 5v14", "M6 13l6 6 6-6"),
    "x":         _p("M6 6l12 12", "M18 6L6 18"),
    "check":     _p("M5 12.5l4.5 4.5L19 7.5"),
    "plus":      _p("M12 5v14", "M5 12h14"),
    "alert":     _p("M12 3.5L2.5 20h19z", "M12 10v4.5") + f'<circle cx="12" cy="17.2" r="0.6" {_SOLID}/>'
                 '<circle cx="12" cy="17.2" r="0.6"/>',
    "info":      '<circle cx="12" cy="12" r="9"/>' + _p("M12 11v6") + '<circle cx="12" cy="7.6" r="0.6"/>',
    "slides":    '<rect x="3" y="4" width="18" height="12" rx="2"/>' + _p("M12 16v4", "M8 20h8", "M7 12V10",
                                                                          "M11 12V8", "M15 12v-3"),
    "monitor":   '<rect x="3" y="4" width="18" height="12" rx="2"/>' + _p("M12 16v4", "M8 20h8"),
    "bookmark":  _p("M7 4h10a1 1 0 0 1 1 1v15l-6-4-6 4V5a1 1 0 0 1 1-1z"),
    "folder":    _p("M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"),
}

_images: dict = {}
_ctk: dict = {}


def image(name: str, color: str, px: int):
    """The icon *name* in *color*, *px* pixels square, as a PIL RGBA image."""
    from PIL import Image
    key = (name, color, int(px))
    if key not in _images:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import fitz
        doc = fitz.open(stream=_SVG.format(body=SHAPES[name]).encode("utf-8"), filetype="svg")
        try:
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(px / 24.0, px / 24.0), alpha=True)
            shape = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples).getchannel("A")
        finally:
            doc.close()
        if shape.size != (px, px):
            shape = shape.resize((px, px))
        out = Image.new("RGBA", (px, px), color)
        out.putalpha(shape)
        _images[key] = out
    return _images[key]


_ctk_root = None


def ctk(name: str, color: str, size: int = 16):
    """A CTkImage of the icon, *size* units square (CTk applies the display scaling); None if it cannot be
    drawn, so a button falls back to its text."""
    # A CTkImage keeps Tk pictures of the window it was first drawn in. A new window (tests open several, one
    # after another) starts the cache again, or it would hand out pictures of a window that is gone.
    global _ctk_root
    import tkinter
    root = getattr(tkinter, "_default_root", None)
    if root is not _ctk_root:
        _ctk.clear()
        _ctk_root = root
    key = (name, color, int(size))
    if key not in _ctk:
        try:
            import customtkinter
            img = image(name, color, int(size) * 4)             # drawn large: CTk scales it down per screen
            _ctk[key] = customtkinter.CTkImage(light_image=img, dark_image=img, size=(size, size))
        except Exception:                                       # noqa: BLE001
            _ctk[key] = None
    return _ctk[key]


def tk(name: str, color: str, px: int, master=None):
    """A Tk PhotoImage of the icon (the caller keeps the reference)."""
    from PIL import ImageTk
    return ImageTk.PhotoImage(image(name, color, int(px)), master=master)
