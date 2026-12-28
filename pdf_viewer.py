"""
pdf_viewer.py — Fullscreen PDF renderer using PyMuPDF + tkinter Toplevel.

IMPORTANT: All public methods must be called from the main (tkinter) thread.

The viewer opens fullscreen on the chosen presentation monitor.
If presenter_view=True and a second monitor is available, a separate
presenter panel opens on the other monitor showing current/next slide
thumbnails and a page counter.

Navigation
----------
Right / Space  → next page
Left           → previous page
Escape         → close viewer  (does NOT advance the queue)

The global Ctrl+Shift+N hotkey is handled at the app level; it calls
player.close_pdf() (main thread) then advances the queue.

Since 1.15.0 a page turn on the audience screen is a cut or a fade (fade=seconds, 0 = a cut): see
"The fade between pages" below.
"""
from __future__ import annotations

import time
import math
import sys
import tkinter as tk
import tkinter.font as tkfont
import unicodedata
from typing import Callable, List, Optional

import fitz  # PyMuPDF
from PIL import Image, ImageTk  # fast pixmap → Tk image (Tk's own base64-PNG decode is very slow at 4K)

try:                                     # 1.14.0: the app's own colours and typeface (legacy/theme.py)
    from theme import COLORS as _C, FONT as _FONT
except ImportError:                      # imported from the repo root without legacy/ on the path
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "legacy"))
    from theme import COLORS as _C, FONT as _FONT


# ── the fade between pages (1.15.0) ───────────────────────────────────
# The next page is put in a second window on top of the page, and that window's opacity goes from 0 to 1:
# Windows blends the two. (Blending the pictures here took 155 ms a frame at 3840 x 2160.)
FADE_MAX_S = 2.0
FADE_STEP_MS = 8
clock = time.monotonic                   # the fade's clock


def fade_seconds(value) -> float:
    """The length of the fade between pages, in seconds, as a setting gives it: 0 (a cut) for anything that
    is not a number above 0, and never more than FADE_MAX_S."""
    if isinstance(value, bool):
        return 0.0
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(seconds) or seconds <= 0:
        return 0.0
    return min(seconds, FADE_MAX_S)


# ── the presenter screen (1.13.0) ───────────────────────────────────────────────────────────────────
# A view of the presenter screen: "split" is the current slide's share of the width, "notes" the next
# slide's share of the right column's height, "text" the notes font size in points.
DEFAULT_VIEW = {"split": 0.62, "notes": 0.45, "text": 20}
TEXT_SIZES = (12, 14, 16, 18, 20, 24, 28, 32, 36, 42, 48, 56, 64)      # what A- and A+ step through
SPLIT_LIMITS = (0.2, 0.85)
NOTES_LIMITS = (0.15, 0.85)
END_OF_DECK = "End of presentation"
_RLE, _PDF = "\u202b", "\u202c"          # right-to-left embedding, and its end: around every such line of notes
_SASH = 9                                # the gap a divider is dragged by; the line drawn in it is 1 px
_MARK = 5                                # how thick a divider's grab mark is
# typed text and stamps are part of the slide; an attachment's "comment" is its file name; the rest hold none
_NOT_A_COMMENT = ("FreeText", "Popup", "Widget", "Link", "Stamp", "FileAttachment", "Sound")
_HIDDEN = 2                                                 # the PDF annotation flag "Hidden"


def page_notes(page) -> str:
    """The speaker's notes of a page: its comments (sticky notes, and the comments attached to highlights and
    the like), from the top of the page down, a blank line between them. "" when it has none."""
    found = []
    try:
        for annot in page.annots() or ():
            if annot.type[1] in _NOT_A_COMMENT or annot.irt_xref:      # a reply, or "Accepted set by …"
                continue
            text = str((annot.info or {}).get("content") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            if text:
                found.append((round(annot.rect.y0), round(annot.rect.x0), len(found), text))
    except Exception as exc:
        print(f"[pdf_viewer] comments not read: {exc}")
    return "\n\n".join(item[3] for item in sorted(found))


def hide_sticky_notes(page) -> None:
    """Keep the sticky-note icons off the picture of the page: their text is shown as notes. In memory only;
    the file is never saved. Highlights and text typed onto the page are left, they are part of the slide."""
    try:
        for annot in page.annots() or ():
            if annot.type[1] == "Text" and not annot.flags & _HIDDEN:
                annot.set_flags(annot.flags | _HIDDEN)
                annot.update()
    except Exception as exc:
        print(f"[pdf_viewer] sticky notes not hidden: {exc}")


def is_rtl(text: str) -> bool:
    """Whether the text reads right to left: by its first letter, as a text editor decides."""
    for ch in text or "":
        kind = unicodedata.bidirectional(ch)
        if kind in ("R", "AL"):
            return True
        if kind == "L":
            return False
    return False


def fmt_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def _held(value, limits: tuple, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    if number != number:                        # NaN
        number = default
    return max(limits[0], min(limits[1], number))


def _text_size(value) -> int:
    """The size on the ladder nearest to *value*; the default for nonsense."""
    try:
        wanted = float(value)
    except (TypeError, ValueError):
        return DEFAULT_VIEW["text"]
    return min(TEXT_SIZES, key=lambda size: abs(size - wanted))


class PDFViewer:
    """Fullscreen PDF viewer backed by a tk.Toplevel window."""

    def __init__(
        self,
        master: tk.Misc,
        path: str,
        screen_x: int = 0,
        screen_y: int = 0,
        screen_w: int = 0,
        screen_h: int = 0,
        presenter_view: bool = True,
        all_monitors: Optional[List] = None,
        presenter_x: int = 0,
        presenter_y: int = 0,
        presenter_w: int = 0,
        presenter_h: int = 0,
        on_closed: Optional[Callable[[], None]] = None,
        on_page: Optional[Callable[[int, int], None]] = None,
        view: Optional[dict] = None,
        fade: float = 0.0,
    ) -> None:
        # 1.15.0: the fade between pages on the audience screen (seconds; 0 = a cut)
        self._fade_s: float = fade_seconds(fade)
        self._fader: Optional[tk.Toplevel] = None           # the window on top that holds the next page
        self._fader_canvas: Optional[tk.Canvas] = None
        self._fade_photo = None                             # the page being faded to (None: no fade running)
        self._fade_start: float = 0.0
        self._fade_job = None
        self._centre: tuple = (0, 0)
        # 1.13.0: the saved view of the presenter screen ({"split", "notes", "text"}, any part may be missing)
        view = view if isinstance(view, dict) else {}
        self._split = _held(view.get("split"), SPLIT_LIMITS, DEFAULT_VIEW["split"])
        self._notes_share = _held(view.get("notes"), NOTES_LIMITS, DEFAULT_VIEW["notes"])
        self._text_pt = _text_size(view.get("text")) if view.get("text") is not None else DEFAULT_VIEW["text"]
        self._grips: list = []                  # 1.14.0: each divider's line and grab mark
        self._text_buttons: list = []           # 1.14.0: the notes' A- and A+ buttons
        self._notes: dict = {}                  # page index → its notes (its comments), read once
        self._started: float = 0.0              # when the deck came on (the timer counts from here)
        self._full_panel: bool = False          # the whole-screen presenter screen is open (two screens)
        self._body: Optional[tk.PanedWindow] = None
        self._right: Optional[tk.PanedWindow] = None
        self._notes_box: Optional[tk.Text] = None
        self._clock_var: Optional[tk.StringVar] = None
        self._timer_var: Optional[tk.StringVar] = None
        self._tick_job = None
        self._next_text: str = ""
        self._notes_side: str = "left"
        self._notes_font = None                 # the notes' font (a tkfont.Font: measured to break lines)
        self._notes_lines: list = []            # the notes as laid out: (display line, "left" | "right")
        self._notes_width: int = 0              # the pane width they were laid out for
        self.open_error: str = ""               # why open() showed nothing ("" = it did, or was closed)
        self._master = master
        self._path = path
        self._screen_x = screen_x
        self._screen_y = screen_y
        self._screen_w = screen_w
        self._screen_h = screen_h
        self._presenter_view = presenter_view
        self._all_monitors: List = all_monitors or []
        # The operator's chosen presenter screen (from Settings). Used to place the presenter
        # panel fullscreen on the right monitor.
        self._presenter_x = presenter_x
        self._presenter_y = presenter_y
        self._presenter_w = presenter_w
        self._presenter_h = presenter_h
        self._on_closed = on_closed
        # called with (current 1-based, count) after every page turn, whoever turned it
        self._on_page = on_page

        self._doc: Optional[fitz.Document] = None
        self._page_index: int = 0
        self._window: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None
        self._photo: Optional[tk.PhotoImage] = None
        self._closed: bool = False

        # Presenter panel
        self._presenter_win: Optional[tk.Toplevel] = None
        self._presenter_page_var: Optional[tk.StringVar] = None
        self._presenter_cur_canvas: Optional[tk.Canvas] = None
        self._presenter_nxt_canvas: Optional[tk.Canvas] = None
        self._presenter_cur_photo: Optional[tk.PhotoImage] = None
        self._presenter_nxt_photo: Optional[tk.PhotoImage] = None

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def open(self) -> None:
        """Open the document and show the fullscreen window."""
        try:
            self._doc = fitz.open(self._path)
        except Exception as exc:
            print(f"[pdf_viewer] Cannot open '{self._path}': {exc}")
            return

        if self._doc.needs_pass:
            self.open_error = "the PDF is password-protected"
            print(f"[pdf_viewer] Cannot open '{self._path}': {self.open_error}")
            self._doc.close()
            self._doc = None
            return

        self._started = time.monotonic()
        for index in range(len(self._doc)):      # the comments of every page, and their icons off the slides
            try:
                self._page(index)
            except Exception as exc:             # a page that cannot be read has no notes; the rest still play
                print(f"[pdf_viewer] page {index + 1} not read: {exc}")
                self._notes[index] = ""

        win = tk.Toplevel(self._master)
        win.title("SlideQueue — PDF Viewer")
        win.configure(bg="black")

        # ---------------------------------------------------------------
        # Use the exact monitor geometry to fill the target display.
        # overrideredirect removes the title bar and lets us set the
        # geometry precisely — more reliable than -fullscreen on Windows
        # because -fullscreen with a prior geometry move can race on which
        # monitor to fill.
        # ---------------------------------------------------------------
        sw = self._screen_w or win.winfo_screenwidth()
        sh = self._screen_h or win.winfo_screenheight()
        geo = f"{sw}x{sh}+{self._screen_x}+{self._screen_y}"
        win.overrideredirect(True)
        win.geometry(geo)
        win.update_idletasks()
        # Topmost is what actually makes it cover the whole screen: without it the always-on-top
        # Windows taskbar (and any other topmost window) sits over the bottom of the slide, so it
        # looks like it isn't full-screen. Re-assert the geometry after the window is realised —
        # overrideredirect can drop the requested size/position on first map.
        win.attributes("-topmost", True)
        win.geometry(geo)
        win.update()
        if self._closed:                         # a Disarm queued on the main loop ran inside update()
            try:
                win.destroy()
            except Exception:
                pass
            return
        if sys.platform == "darwin":
            # macOS: topmost still sits under the menu bar every screen shows; go above it
            from mac_window import raise_above_menu_bar
            raise_above_menu_bar("SlideQueue — PDF")
        win.lift()
        win.focus_force()

        win.bind("<Escape>", lambda _e: self.close())
        win.bind("<Right>",  lambda _e: self._next_page())
        win.bind("<space>",  lambda _e: self._next_page())
        win.bind("<Left>",   lambda _e: self._prev_page())
        win.protocol("WM_DELETE_WINDOW", self.close)

        canvas = tk.Canvas(win, bg="black", highlightthickness=0)
        canvas.pack(fill=tk.BOTH, expand=True)

        self._window = win
        self._canvas = canvas
        self._page_index = 0

        win.update_idletasks()
        self._render_page()

        # Open presenter panel on the other monitor if requested
        if self._presenter_view:
            self._open_presenter_panel()

        # The presenter panel is created last, so keyboard focus lands on it — pull it back to the
        # audience slide window so Right/Left/Space drive the show (both windows bind the keys, but
        # focus must sit on one of them).
        try:
            win.lift()
            win.after(60, lambda: (win.focus_force(), win.focus_set()))
        except Exception:
            pass

    def close(self) -> None:
        """Close the viewer and fire on_closed callback (idempotent)."""
        if self._closed:
            return
        self._closed = True
        self._full_panel = False

        if self._presenter_win is not None:
            if self._tick_job is not None:
                try:
                    self._presenter_win.after_cancel(self._tick_job)
                except Exception:
                    pass
                self._tick_job = None
            try:
                self._presenter_win.destroy()
            except Exception:
                pass
            self._presenter_win = None

        self._fade_photo = None
        self._cancel_fade_job()
        self._drop_fader()

        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
            self._window = None

        if self._doc is not None:
            self._doc.close()
            self._doc = None

        if self._on_closed is not None:
            self._on_closed()

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _next_page(self) -> None:
        if self._doc and self._page_index < len(self._doc) - 1:
            self._page_index += 1
            self._render_page()

    def _prev_page(self) -> None:
        if self._page_index > 0:
            self._page_index -= 1
            self._render_page()

    # ── public navigation (for the remote; must be called on the main thread) ──
    def next_page(self) -> None:
        self._next_page()

    def prev_page(self) -> None:
        self._prev_page()

    def goto_page(self, one_based: int) -> None:
        """Jump to page *one_based* (1 = first). Clamped to the valid range."""
        if not self._doc:
            return
        idx = max(0, min(int(one_based) - 1, len(self._doc) - 1))
        if idx != self._page_index:
            self._page_index = idx
            self._render_page()

    @property
    def page_count(self) -> int:
        return len(self._doc) if self._doc else 0

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def current_page(self) -> int:
        """1-based current page (0 if nothing open)."""
        return self._page_index + 1 if self._doc else 0

    # ------------------------------------------------------------------
    # Rendering — main slide
    # ------------------------------------------------------------------

    def _render_page(self) -> None:
        if self._doc is None or self._canvas is None or self._window is None:
            return
        self._finish_fade()                      # a turn during a fade: that page is on, now

        # Use actual window dimensions after fullscreen; fall back to passed values
        self._window.update_idletasks()
        sw = self._window.winfo_width()
        sh = self._window.winfo_height()
        if sw < 10 or sh < 10:
            sw = self._screen_w or self._window.winfo_screenwidth()
            sh = self._screen_h or self._window.winfo_screenheight()

        page = self._page(self._page_index)
        rect = page.rect

        scale = min(sw / rect.width, sh / rect.height)
        mat = fitz.Matrix(scale, scale)

        pix = page.get_pixmap(matrix=mat, alpha=False)
        # Pillow → ImageTk is ~orders of magnitude faster than base64-PNG → tk.PhotoImage,
        # which is what made a fullscreen (4K) slide take 10-20s to appear.
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        photo = ImageTk.PhotoImage(img)
        self._centre = (sw // 2, sh // 2)
        if self._fade_s > 0 and self._photo is not None:
            self._fade_in(photo)
        else:
            self._show(photo)

        if self._window is not None:
            self._window.title(
                f"SlideQueue — PDF  [{self._page_index + 1} / {len(self._doc)}]"
            )

        self._update_presenter_panel()

        if self._on_page is not None:
            try:
                self._on_page(self._page_index + 1, len(self._doc))
            except Exception:
                pass

    def _show(self, photo) -> None:
        """The page window shows *photo*, now."""
        self._photo = photo
        self._canvas.delete("all")
        self._canvas.create_image(*self._centre, anchor=tk.CENTER, image=photo)

    # ------------------------------------------------------------------
    # The fade between pages (1.15.0)
    # ------------------------------------------------------------------

    @property
    def fade(self) -> float:
        """The length of the fade between pages in seconds (0: a cut)."""
        return self._fade_s

    @property
    def fading(self) -> bool:
        return self._fade_photo is not None

    def set_fade(self, seconds) -> None:
        """Change the fade while the deck is on. Switched off during a fade, that page is on at once."""
        self._fade_s = fade_seconds(seconds)
        if self._fade_s <= 0:
            self._finish_fade()

    def _make_fader(self) -> None:
        """The window on top: as large as the page window, invisible until a fade."""
        win = self._window
        top = tk.Toplevel(self._master)
        top.withdraw()
        top.overrideredirect(True)
        top.configure(bg="black")
        top.attributes("-alpha", 0.0)
        top.geometry(f"{win.winfo_width()}x{win.winfo_height()}+{win.winfo_x()}+{win.winfo_y()}")
        top.attributes("-topmost", True)
        canvas = tk.Canvas(top, bg="black", highlightthickness=0)
        canvas.pack(fill=tk.BOTH, expand=True)
        # it never asks for the keyboard, but a click on it mid-fade would hand it over: the same keys
        top.bind("<Escape>", lambda _e: self.close())
        top.bind("<Right>",  lambda _e: self._next_page())
        top.bind("<space>",  lambda _e: self._next_page())
        top.bind("<Left>",   lambda _e: self._prev_page())
        self._fader, self._fader_canvas = top, canvas

    def _drop_fader(self) -> None:
        top, self._fader, self._fader_canvas = self._fader, None, None
        if top is not None:
            try:
                top.destroy()
            except Exception:
                pass

    def _cancel_fade_job(self) -> None:
        job, self._fade_job = self._fade_job, None
        if job is not None and self._window is not None:
            try:
                self._window.after_cancel(job)
            except Exception:
                pass

    def _fade_in(self, photo) -> None:
        """Fade from the page on screen to *photo*. Anything that goes wrong makes this turn a cut and
        switches the fade off for the rest of the deck: a page turn must never wait on it."""
        try:
            if self._fader is None:
                self._make_fader()
            top, canvas = self._fader, self._fader_canvas
            canvas.delete("all")
            canvas.create_image(*self._centre, anchor=tk.CENTER, image=photo)
            top.attributes("-alpha", 0.0)
            top.deiconify()
            top.lift()
            if self._presenter_win is not None and not self._full_panel:
                self._presenter_win.lift()       # one screen: the small panel stays over the slide
            top.update_idletasks()
        except Exception as exc:                 # noqa: BLE001
            print(f"[pdf_viewer] no fade between pages for this deck: {exc}")
            self._fade_s = 0.0
            self._drop_fader()
            self._show(photo)
            return
        self._fade_photo = photo
        self._fade_start = clock()
        self._fade_job = self._window.after(FADE_STEP_MS, self._fade_step)

    def _fade_step(self) -> None:
        self._cancel_fade_job()
        if self._closed or self._fade_photo is None or self._fader is None or self._window is None:
            return
        done = (clock() - self._fade_start) / self._fade_s if self._fade_s > 0 else 1.0
        if done >= 1.0:
            self._finish_fade()
            return
        try:
            self._fader.attributes("-alpha", max(0.0, done))
        except Exception:                        # noqa: BLE001
            self._finish_fade()
            return
        self._fade_job = self._window.after(FADE_STEP_MS, self._fade_step)

    def _finish_fade(self) -> None:
        """The page being faded to is on: the page window takes its picture, then the top window goes."""
        self._cancel_fade_job()
        photo, self._fade_photo = self._fade_photo, None
        if photo is None:
            return
        try:
            self._show(photo)
            self._window.update_idletasks()      # painted before the window over it is taken away
        except Exception:                        # noqa: BLE001
            pass
        try:
            self._fader.withdraw()
            self._fader.attributes("-alpha", 0.0)
        except Exception:                        # noqa: BLE001
            pass

    # ------------------------------------------------------------------
    # Presenter panel
    # ------------------------------------------------------------------

    def _presenter_monitor_rect(self):
        """(x, y, w, h) of the presenter screen, or None when it's the same physical screen as
        the audience output (a single-monitor setup, where a fullscreen panel would just cover
        the slide). The operator's explicit choice in Settings wins; otherwise the first monitor
        that isn't the audience monitor."""
        if self._presenter_w and (self._presenter_x != self._screen_x or self._presenter_y != self._screen_y):
            return (self._presenter_x, self._presenter_y, self._presenter_w, self._presenter_h)
        for m in self._all_monitors:
            if m.x != self._screen_x or m.y != self._screen_y:
                return (m.x, m.y, m.width, m.height)
        return None

    def _page(self, index: int):
        """The page, with its notes read and its sticky-note icons kept off its picture (once a page)."""
        page = self._doc[index]
        if index not in self._notes:
            self._notes[index] = page_notes(page)
            hide_sticky_notes(page)
        return page

    def _open_presenter_panel(self) -> None:
        """Presenter view. With a presenter screen it fills that screen (1.13.0): the time, the slide number
        and a timer on top; the current slide large; beside it the next slide over the notes, which are the
        comments on the page. With one screen it stays the small floating panel."""
        rect = self._presenter_monitor_rect()
        if rect is None:
            self._open_small_panel()
        else:
            self._open_full_panel(rect)

    # 1.14.0: the app's own colours (theme.py), so this screen and the window are one product
    _BG, _LINE, _DIM, _FG, _BLUE, _GREEN = (_C["bg"], _C["border"], _C["text_dim"], _C["text"], _C["blue"],
                                            _C["success"])
    _CARD, _FIELD, _MUTED, _HAIR = _C["bg_card"], _C["bg_input"], _C["text_muted"], _C["hairline"]
    _NOTES_PAD = 16

    def _open_full_panel(self, rect: tuple) -> None:
        px, py, pwd, pht = rect
        pw = tk.Toplevel(self._master)
        pw.title("SlideQueue — Presenter View")
        pw.configure(bg=self._BG)
        pw.protocol("WM_DELETE_WINDOW", lambda: None)
        geo = f"{pwd}x{pht}+{px}+{py}"
        pw.overrideredirect(True)
        pw.geometry(geo)
        pw.update_idletasks()
        pw.attributes("-topmost", True)
        pw.geometry(geo)                           # re-assert after realise (as the audience window)

        pw.bind("<Escape>", lambda _e: self.close())
        pw.bind("<Right>",  lambda _e: self._next_page())
        pw.bind("<space>",  lambda _e: self._next_page())
        pw.bind("<Left>",   lambda _e: self._prev_page())

        big = (_FONT, max(18, pht // 34), "bold")
        small = max(11, pht // 80)                 # pane titles, and
        ctrl = max(12, pht // 72)                  # the text-size buttons: both grow with the screen
        hdr = tk.Frame(pw, bg=self._BG)
        hdr.pack(fill=tk.X)
        hdr.grid_columnconfigure(0, weight=1, uniform="hdr")
        hdr.grid_columnconfigure(1, weight=1, uniform="hdr")
        hdr.grid_columnconfigure(2, weight=1, uniform="hdr")
        self._clock_var = tk.StringVar(master=pw, value="")
        self._presenter_page_var = tk.StringVar(master=pw, value="")
        self._timer_var = tk.StringVar(master=pw, value="")
        tk.Label(hdr, textvariable=self._clock_var, bg=self._BG, fg=self._FG, font=big
                 ).grid(row=0, column=0, sticky="w", padx=24, pady=12)
        tk.Label(hdr, textvariable=self._presenter_page_var, bg=self._BG, fg=self._DIM, font=big
                 ).grid(row=0, column=1, pady=12)
        tk.Label(hdr, textvariable=self._timer_var, bg=self._BG, fg=self._GREEN, font=big
                 ).grid(row=0, column=2, sticky="e", padx=24, pady=12)
        tk.Frame(pw, bg=self._LINE, height=1).pack(fill=tk.X)

        def pane(parent, **kw):
            # The gap between two panes is the window's own black; _make_grip draws the divider in it.
            p = tk.PanedWindow(parent, bg=self._BG, bd=0, sashwidth=_SASH, sashpad=0, sashrelief=tk.FLAT,
                               opaqueresize=False, **kw)
            try:
                p.configure(proxybackground=self._BLUE, proxyrelief=tk.FLAT, proxyborderwidth=0)
            except tk.TclError:                    # an older Tk: its own proxy line
                pass
            return p

        def titled(parent, title):
            frame = tk.Frame(parent, bg=self._BG)
            head = tk.Frame(frame, bg=self._BG)
            head.pack(fill=tk.X)
            tk.Label(head, text=title, bg=self._BG, fg=self._DIM, font=(_FONT, small, "bold")
                     ).pack(side=tk.LEFT, padx=14, pady=(10, 4))
            return frame, head

        body = pane(pw, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        cur_frame, _ = titled(body, "CURRENT")
        self._presenter_cur_canvas = tk.Canvas(cur_frame, bg=self._BG, highlightthickness=0)
        self._presenter_cur_canvas.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        has_notes = any(self._notes.values())
        right = pane(body, orient=tk.VERTICAL) if has_notes else None
        nxt_frame, _ = titled(right if has_notes else body, "NEXT")
        self._presenter_nxt_canvas = tk.Canvas(nxt_frame, bg=self._BG, highlightthickness=0)
        self._presenter_nxt_canvas.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        body.add(cur_frame, minsize=120, stretch="always")
        if has_notes:
            notes_frame, head = titled(right, "NOTES")
            self._text_buttons = []
            for label, step in (("A+", 1), ("A\u2212", -1)):          # packed from the right: A- then A+
                edge = tk.Frame(head, bg=self._LINE)                    # the button's hairline outline
                edge.pack(side=tk.RIGHT, padx=(0, 10), pady=(8, 2))
                btn = tk.Button(edge, text=label, command=lambda s=step: self._step_text(s), bg=self._FIELD,
                                fg=self._FG, activebackground=self._LINE, activeforeground=self._FG,
                                relief=tk.FLAT, bd=0, highlightthickness=0, font=(_FONT, ctrl, "bold"),
                                padx=ctrl, pady=max(1, ctrl // 6), takefocus=0, cursor="hand2")
                btn.pack(padx=1, pady=1)
                btn.bind("<Enter>", lambda _e, w=btn: w.configure(bg=self._LINE))
                btn.bind("<Leave>", lambda _e, w=btn: w.configure(bg=self._FIELD))
                self._text_buttons.append(btn)
            self._notes_font = tkfont.Font(root=pw, family=_FONT, size=self._text_pt)
            self._notes_box = tk.Text(notes_frame, bg=self._BG, fg=self._FG, wrap="word", relief=tk.FLAT, bd=0,
                                      highlightthickness=0, padx=self._NOTES_PAD, pady=8, cursor="arrow",
                                      takefocus=0, font=self._notes_font, spacing1=2, spacing3=6)
            self._notes_box.pack(fill=tk.BOTH, expand=True)
            self._notes_box.tag_configure("ltr", justify="left")
            self._notes_box.tag_configure("rtl", justify="right", wrap="none")     # its lines are broken here
            self._notes_box.configure(state="disabled")
            self._notes_box.bind("<Configure>", lambda _e: self._notes_resized())
            right.add(nxt_frame, minsize=80, stretch="always")
            right.add(notes_frame, minsize=80, stretch="always")
            body.add(right, minsize=120, stretch="always")
        else:
            body.add(nxt_frame, minsize=120, stretch="always")

        # Re-render the slides to fill their panes once they have their real size, and after a divider moves.
        self._presenter_cur_canvas.bind("<Configure>", lambda _e: self._draw_presenter_thumb(True))
        self._presenter_nxt_canvas.bind("<Configure>", lambda _e: self._draw_presenter_thumb(False))

        self._presenter_win, self._body, self._right = pw, body, right
        self._full_panel = True
        self._grips = [self._make_grip(body, cur_frame, True, pht)]
        if has_notes:
            self._grips.append(self._make_grip(right, nxt_frame, False, pht))
        pw.update_idletasks()
        # A divider stops where the limits of a saved view are, so what Save keeps is what is on the screen.
        width = body.winfo_width()
        body.paneconfigure(cur_frame, minsize=math.ceil(SPLIT_LIMITS[0] * width))
        body.paneconfigure(right if has_notes else nxt_frame,
                           minsize=max(1, math.ceil((1 - SPLIT_LIMITS[1]) * width) - _SASH))
        self.set_split(self._split)
        if has_notes:
            pw.update_idletasks()
            height = right.winfo_height()
            right.paneconfigure(nxt_frame, minsize=math.ceil(NOTES_LIMITS[0] * height))
            right.paneconfigure(notes_frame, minsize=max(1, math.ceil((1 - NOTES_LIMITS[1]) * height) - _SASH))
            self.set_notes_share(self._notes_share)
        self._tick()
        self._update_presenter_panel()

    # ── a divider's look (1.14.0) ────────────────────────────────────────────────────────────────────
    def _make_grip(self, paned, first, across: bool, screen_h: int) -> dict:
        """A hairline down the middle of the gap two panes are dragged by, and a short grab mark on it.
        *across* is the divider between the two columns. Dragging the mark moves the line with the pointer
        and the panes follow when it is let go, as when the gap itself is dragged."""
        cursor = "sb_h_double_arrow" if across else "sb_v_double_arrow"
        line = tk.Frame(paned, bg=self._HAIR, cursor=cursor)
        mark = tk.Frame(paned, bg=self._MUTED, cursor=cursor)
        grip = {"paned": paned, "line": line, "mark": mark, "across": across,
                "long": max(36, screen_h // 20), "grab": None}

        def pointer(event) -> int:
            return event.x_root - paned.winfo_rootx() if across else event.y_root - paned.winfo_rooty()

        def held(at: int) -> int:                           # a divider stops where a saved view's limits are
            size = max(1, paned.winfo_width() if across else paned.winfo_height())
            low, high = SPLIT_LIMITS if across else NOTES_LIMITS
            return max(math.ceil(low * size), min(int(high * size), at))

        def press(event):
            x, y = paned.sash_coord(0)
            grip["grab"] = pointer(event) - (x if across else y)
            for part in (line, mark):
                part.configure(bg=self._BLUE)

        def drag(event):
            if grip["grab"] is not None:
                self._place_grip(grip, held(pointer(event) - grip["grab"]))

        def drop(event):
            if grip["grab"] is None:
                return
            at = held(pointer(event) - grip["grab"])
            grip["grab"] = None
            line.configure(bg=self._HAIR)
            mark.configure(bg=self._MUTED)
            size = max(1, paned.winfo_width() if across else paned.winfo_height())
            (self.set_split if across else self.set_notes_share)(at / size)
            self._place_grip(grip)

        for part in (line, mark):
            part.bind("<Button-1>", press)
            part.bind("<B1-Motion>", drag)
            part.bind("<ButtonRelease-1>", drop)
        mark.bind("<Enter>", lambda _e: mark.configure(bg=self._BLUE))
        mark.bind("<Leave>", lambda _e: grip["grab"] is None and mark.configure(bg=self._MUTED))
        # The line follows its divider however it moved: a saved view, a drag of the gap, another screen size.
        first.bind("<Configure>", lambda _e: self._place_grip(grip), add="+")
        paned.bind("<Configure>", lambda _e: self._place_grip(grip), add="+")
        return grip

    def _place_grip(self, grip: dict, at: Optional[int] = None) -> None:
        """Draw a divider's line and grab mark where its gap is now, or at *at* while the mark is dragged."""
        if self._closed or (at is None and grip["grab"] is not None):
            return
        paned, line, mark, long_side = grip["paned"], grip["line"], grip["mark"], grip["long"]
        try:
            if at is None:
                x, y = paned.sash_coord(0)
                at = x if grip["across"] else y
            mid = at + _SASH // 2
            if grip["across"]:
                height = paned.winfo_height()
                line.place(x=mid, y=0, width=1, height=height)
                mark.place(x=mid - _MARK // 2, y=(height - long_side) // 2, width=_MARK, height=long_side)
            else:
                width = paned.winfo_width()
                line.place(x=0, y=mid, width=width, height=1)
                mark.place(x=(width - long_side) // 2, y=mid - _MARK // 2, width=long_side, height=_MARK)
            line.lift()
            mark.lift()
        except Exception:
            pass

    # ── what the presenter screen shows, and how it is set (1.13.0) ─────────────────────────────────────
    def _tick(self) -> None:
        """The time of day and the timer, four times a second while the panel is open."""
        self._tick_job = None
        win = self._presenter_win
        if self._closed or win is None or self._clock_var is None:
            return
        try:
            self._clock_var.set(time.strftime("%H:%M:%S"))
            self._timer_var.set(fmt_elapsed(time.monotonic() - self._started))
            self._tick_job = win.after(250, self._tick)
        except Exception:
            self._tick_job = None

    def _wrapped(self, paragraph: str, width: int) -> list:
        """A paragraph broken into lines no wider than *width* pixels (a word wider than that stands alone)."""
        font = self._notes_font
        if font is None or width <= 0:
            return [paragraph]
        lines, line = [], ""
        for word in paragraph.split(" "):
            longer = word if not line else f"{line} {word}"
            if line and font.measure(longer) > width:
                lines.append(line)
                line = word
            else:
                line = longer
        lines.append(line)
        return lines

    def _laid_out(self, text: str, width: int) -> list:
        """The notes as they are put in the box: (display line, "left" | "right"). The direction is decided a
        paragraph at a time, by its first letter. Tk lays every display line out left to right on its own, so
        a right-to-left paragraph is broken into lines here and each line is made its own right-to-left
        embedding: that keeps a Latin word inside a Hebrew sentence, and the closing full stop, in place."""
        out = []
        for paragraph in text.split("\n"):
            if is_rtl(paragraph):
                out.extend((f"{_RLE}{line}{_PDF}", "right") for line in self._wrapped(paragraph, width))
            else:
                out.append((paragraph, "left"))
        return out

    def _show_notes(self, keep_scroll: bool = False) -> None:
        box = self._notes_box
        if box is None or self._doc is None:
            return
        text = self._notes.get(self._page_index, "")
        self._notes_side = "right" if is_rtl(text) else "left"
        try:
            self._notes_width = box.winfo_width()
            room = self._notes_width - 2 * self._NOTES_PAD - 6
            self._notes_lines = self._laid_out(text, room) if text else []
            at = box.yview()[0] if keep_scroll else 0.0
            box.configure(state="normal")
            box.delete("1.0", tk.END)
            for count, (line, side) in enumerate(self._notes_lines):
                box.insert(tk.END, line if count == len(self._notes_lines) - 1 else line + "\n",
                           ("rtl" if side == "right" else "ltr",))
            box.configure(state="disabled")
            box.yview_moveto(at)
        except Exception:
            pass

    def _notes_resized(self) -> None:
        """The notes pane has another width (a divider moved, or the first layout): break the lines again."""
        box = self._notes_box
        if box is None or self._closed:
            return
        try:
            if box.winfo_width() != self._notes_width:
                self._show_notes(keep_scroll=True)
        except Exception:
            pass

    def _step_text(self, step: int) -> None:
        at = TEXT_SIZES.index(_text_size(self._text_pt))
        self._text_pt = TEXT_SIZES[max(0, min(len(TEXT_SIZES) - 1, at + step))]
        if self._notes_font is not None:
            try:
                self._notes_font.configure(size=self._text_pt)
                self._show_notes(keep_scroll=True)
            except Exception:
                pass

    def notes_display(self) -> list:
        """The notes as laid out on the screen: (display line, "left" | "right"), marks included."""
        return list(self._notes_lines)

    def notes_bigger(self) -> None:
        self._step_text(1)

    def notes_smaller(self) -> None:
        self._step_text(-1)

    def notes_font_size(self) -> int:
        return self._text_pt

    def notes_text(self) -> str:
        """The notes of the page on screen ("" when it has none, or nothing is open)."""
        return self._notes.get(self._page_index, "") if self._doc is not None and not self._closed else ""

    def notes_justify(self) -> str:
        return self._notes_side

    def has_presenter_screen(self) -> bool:
        """Whether the whole presenter screen is open (two screens). Reads two flags only: any thread."""
        return self._full_panel and not self._closed

    def has_notes_pane(self) -> bool:
        return self._notes_box is not None and not self._closed

    def set_split(self, share: float) -> None:
        """Put the divider between the current slide and the right column (*share* of the width)."""
        if not self._full_panel or self._body is None:
            return
        self._split = _held(share, SPLIT_LIMITS, DEFAULT_VIEW["split"])
        try:
            self._body.update_idletasks()
            self._body.sash_place(0, int(round(self._split * self._body.winfo_width())), 0)
        except Exception:
            pass

    def set_notes_share(self, share: float) -> None:
        """Put the divider between the next slide and the notes (*share* of the right column's height)."""
        if not self._full_panel or self._right is None:
            return
        self._notes_share = _held(share, NOTES_LIMITS, DEFAULT_VIEW["notes"])
        try:
            self._right.update_idletasks()
            self._right.sash_place(0, 0, int(round(self._notes_share * self._right.winfo_height())))
        except Exception:
            pass

    def presenter_view_state(self) -> Optional[dict]:
        """The view as it is on the presenter screen now, for Save view: {"split"} and, with a notes pane,
        {"notes", "text"}. None when the whole-screen panel is not open (one screen, or closed)."""
        if not self._full_panel or self._closed or self._body is None:
            return None
        try:
            self._body.update_idletasks()
            width = max(1, self._body.winfo_width())
            state = {"split": round(_held(self._body.sash_coord(0)[0] / width, SPLIT_LIMITS,
                                          DEFAULT_VIEW["split"]), 4)}
            if self._right is not None:
                height = max(1, self._right.winfo_height())
                state["notes"] = round(_held(self._right.sash_coord(0)[1] / height, NOTES_LIMITS,
                                             DEFAULT_VIEW["notes"]), 4)
                state["text"] = self._text_pt
            return state
        except Exception as exc:
            print(f"[pdf_viewer] presenter screen not read: {exc}")
            return None

    def presenter_texts(self) -> dict:
        """What the panel's labels say now (for the tests, and for anyone who mirrors the panel)."""
        def said(var):
            try:
                return var.get() if var is not None else ""
            except Exception:
                return ""
        return {"clock": said(self._clock_var), "counter": said(self._presenter_page_var),
                "timer": said(self._timer_var), "next": self._next_text}

    def _open_small_panel(self) -> None:
        """One screen: a small floating panel (the current slide, the next one, the slide number), so it
        cannot cover the slide. As before 1.13.0."""
        rect = None

        pw = tk.Toplevel(self._master)
        pw.title("SlideQueue — Presenter View")
        pw.configure(bg=self._BG)
        pw.protocol("WM_DELETE_WINDOW", lambda: None)

        if rect is not None:
            px, py, pwd, pht = rect
            geo = f"{pwd}x{pht}+{px}+{py}"
            pw.overrideredirect(True)
            pw.geometry(geo)
            pw.update_idletasks()
            pw.attributes("-topmost", True)
            pw.geometry(geo)                       # re-assert after realise (as the audience window)
        else:
            pw.attributes("-topmost", True)
            pw.geometry("760x460+40+40")

        # Navigate / exit from the presenter screen too (it may hold keyboard focus).
        pw.bind("<Escape>", lambda _e: self.close())
        pw.bind("<Right>",  lambda _e: self._next_page())
        pw.bind("<space>",  lambda _e: self._next_page())
        pw.bind("<Left>",   lambda _e: self._prev_page())

        # Header: title + live slide counter
        hdr = tk.Frame(pw, bg=self._CARD)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="PRESENTER VIEW", bg=self._CARD, fg=self._FG,
                 font=(_FONT, 13, "bold")).pack(side=tk.LEFT, padx=18, pady=10)
        self._presenter_page_var = tk.StringVar(value="")
        tk.Label(hdr, textvariable=self._presenter_page_var, bg=self._CARD, fg=self._GREEN,
                 font=(_FONT, 14, "bold")).pack(side=tk.RIGHT, padx=18, pady=10)

        # Body: big NOW SHOWING (left) + UP NEXT (right)
        body = tk.Frame(pw, bg=self._BG)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=62, uniform="col")
        body.grid_columnconfigure(1, weight=38, uniform="col")

        cur_frame = tk.Frame(body, bg=self._CARD)
        cur_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(cur_frame, text="NOW SHOWING", bg=self._CARD, fg=self._DIM,
                 font=(_FONT, 10, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        self._presenter_cur_canvas = tk.Canvas(cur_frame, bg=self._BG, highlightthickness=0)
        self._presenter_cur_canvas.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        nxt_frame = tk.Frame(body, bg=self._CARD)
        nxt_frame.grid(row=0, column=1, sticky="nsew")
        tk.Label(nxt_frame, text="UP NEXT", bg=self._CARD, fg=self._DIM,
                 font=(_FONT, 10, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        self._presenter_nxt_canvas = tk.Canvas(nxt_frame, bg=self._BG, highlightthickness=0)
        self._presenter_nxt_canvas.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        # Re-render thumbnails to fill the canvases once they get their real size (and on resize).
        self._presenter_cur_canvas.bind("<Configure>", lambda _e: self._draw_presenter_thumb(True))
        self._presenter_nxt_canvas.bind("<Configure>", lambda _e: self._draw_presenter_thumb(False))

        self._presenter_win = pw
        self._update_presenter_panel()

    def _draw_presenter_thumb(self, current: bool) -> None:
        """Render the current (or next) slide to fill its canvas, centered."""
        if self._doc is None:
            return
        canvas = self._presenter_cur_canvas if current else self._presenter_nxt_canvas
        if canvas is None:
            return
        cw, ch = canvas.winfo_width(), canvas.winfo_height()
        if cw <= 1 or ch <= 1:
            return   # not realised yet — the <Configure> event will call us again
        idx = self._page_index if current else self._page_index + 1
        canvas.delete("all")
        if idx < 0 or idx >= len(self._doc):
            canvas.create_text(cw // 2, ch // 2, text=END_OF_DECK if self._full_panel else "(end of file)",
                               fill=self._MUTED, font=(_FONT, 16 if self._full_panel else 12))
            if current:
                self._presenter_cur_photo = None
            else:
                self._presenter_nxt_photo = None
            return
        # Drawn at the size of its pane, so a slide grows when its divider is dragged. There was a cap of
        # 1280 x 800 here from when a picture went to Tk as a base64 PNG; through Pillow a photo-heavy slide
        # at 3200 px wide takes about a tenth of a second.
        photo = self._render_thumbnail(idx, max(1, cw - 8), max(1, ch - 8))
        if current:
            self._presenter_cur_photo = photo    # keep a reference so it isn't GC'd
        else:
            self._presenter_nxt_photo = photo
        if photo:
            canvas.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=photo)
        else:
            canvas.create_text(cw // 2, ch // 2, text="(no preview)", fill=self._MUTED,
                               font=(_FONT, 12))

    def _update_presenter_panel(self) -> None:
        if self._presenter_win is None or self._doc is None:
            return
        total = len(self._doc)
        if self._presenter_page_var is not None:
            self._presenter_page_var.set(f"Slide {self._page_index + 1} of {total}")
        self._next_text = END_OF_DECK if self._full_panel and self._page_index + 1 >= total else ""
        self._show_notes()
        self._draw_presenter_thumb(True)
        self._draw_presenter_thumb(False)

    def _render_thumbnail(
        self, page_idx: int, max_w: int, max_h: int
    ) -> Optional[tk.PhotoImage]:
        if self._doc is None:
            return None
        try:
            page = self._page(page_idx)
            rect = page.rect
            scale = min(max_w / rect.width, max_h / rect.height)
            mat = fitz.Matrix(scale, scale)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            return ImageTk.PhotoImage(img)
        except Exception:
            return None
