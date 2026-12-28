"""
ui.py — CustomTkinter playlist window with drag-and-drop support (tkinterdnd2).

Note: CustomTkinter and tkinterdnd2 must share the same root via multiple
inheritance, e.g. class _App(TkinterDnD.Tk, ctk.CTk): ...
Also note that ctk.set_appearance_mode("dark") and
ctk.set_default_color_theme("dark-blue") should be called before creating
any widgets.

Layout
------
┌─────────────────────────────────────────┐
│  [logo]  SlideQueue             [⚙]     │  ← header (navy card)
├─────────────────────────────────────────┤
│  DISPLAY SETUP                          │
│  [Output ▼]  [Presenter ▼]  [✓ PV]     │
├─────────────────────────────────────────┤
│  ADD TO PLAYLIST                        │
│  [URL entry…________________] [Add]     │
│  ┌ ╌ drop zone ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ┐  │
│  │  ⬇  Drop .pptx or .pdf files here │  │
│  └ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ╌ ┘  │
├─────────────────────────────────────────┤
│  PLAYLIST  •  3 items                   │
│  ┌──────────────────────────────────┐   │
│  │ ▶ 1  PPT  Slides.pptx     ↑↓ ✕  │   │
│  └──────────────────────────────────┘   │
├─────────────────────────────────────────┤
│  [▶ Start] [Next ▶▶] [‹ ›] [Disarm]     │  ← footer
│                           ● Ready       │
└─────────────────────────────────────────┘
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog
from typing import Callable, Optional

import customtkinter as ctk
from tkinterdnd2 import DND_FILES, TkinterDnD

import google_signin
import icons
MAC = sys.platform == "darwin"
if MAC:
    import player_mac as player                  # Keynote/PowerPoint through AppleScript (player_mac.py)
else:
    import player
import display
from monitors import list_monitors
import scaling_guard
from playlist import DECK_TYPES, DeckState, Playlist, PlaylistItem, file_type
import i18n
from i18n import LANGUAGES, language, status_text, t
from theme import (COLORS, FONT, F_BODY, F_CAP, F_CTRL, F_HEAD, H_BAR, H_INPUT, H_SMALL, R_CARD, R_CTRL, TONES,
                   dark_title_bar)
from version import BUILD, COPYRIGHT_YEAR, ISSUES_URL, PUBLISHER, SUPPORT_EMAIL, SUPPORT_URL, WEBSITE, __version__

# Settings › Language: said in both languages, since the window still shows the old one until the restart.
RESTART_EN = "Restart SlideQueue to use the new language."
RESTART_HE = i18n.embed(i18n.HE[RESTART_EN])

# ---------------------------------------------------------------------------
# Appearance — must be set before any widget is created
# ---------------------------------------------------------------------------
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")
WIDGET_SCALING = 1.3
QUIET_LOOK_MS = 400                     # how often a scrollbar that shows its thumb checks it still should
ADD_FILE_PATTERNS = " ".join("*" + ext for ext in DECK_TYPES) + (" *.key" if MAC else "")   # "Add files": decks only
ctk.set_widget_scaling(WIDGET_SCALING)  # 30 % larger text and buttons
scaling_guard.install()                 # a window that changes screen stays solid (see scaling_guard.py)

# The colours, the type scale, the radii and the control heights live in theme.py (1.14.0), shared with the
# PDF presenter screen. Green is "on screen" (Start, Arm, the live deck), blue is the next action (Next, Add,
# Save), amber is "busy", red is only for removing and for errors.
# Legacy aliases — kept for any lingering references
BG       = COLORS["bg"]
TEXT     = COLORS["text"]
TEXT_DIM = COLORS["text_dim"]
ACCENT   = COLORS["accent"]
GREEN    = COLORS["success"]


# ---------------------------------------------------------------------------
# Themed widgets — every button, tick box and drop-down in the window is one of these
# ---------------------------------------------------------------------------

def _tone_of(fg_color) -> Optional[str]:
    """The outline tone a button asked for by its fill: red accent = the next action (blue),
    green = puts something on screen."""
    if fg_color == COLORS["accent"]:
        return "blue"
    if fg_color == COLORS["success"]:
        return "green"
    return None


class _Button(ctk.CTkButton):
    """A CallTime-style button. Callers keep saying what the button *is* with fg_color (accent =
    the main action, success = go live, a background colour = an ordinary button); it is drawn
    see-through with a thin outline in that tone instead of a solid fill. tone="red" / "green" /
    "blue" asks for a tone outright. Transparent buttons (row arrows, fold arrows) stay as they are.
    icon="gear" puts one of icons.py's drawings before the text (or alone, with text="")."""

    def __init__(self, master, tone: Optional[str] = None, icon: Optional[str] = None, icon_size: int = 16,
                 icon_color: Optional[str] = None, **kw):
        fg = kw.get("fg_color")
        tone = tone or _tone_of(fg)
        if tone:
            fill, hover, text, outline = TONES[tone]
            kw.update(fg_color=fill, hover_color=hover, text_color=text,
                      border_width=1, border_color=outline)
        elif fg in (COLORS["bg_input"], COLORS["bg_card"]):
            kw.setdefault("border_width", 1)
            kw.setdefault("border_color", COLORS["border"])
        kw.setdefault("text_color_disabled", COLORS["text_muted"])
        if icon:
            image = icons.ctk(icon, icon_color or kw.get("text_color") or COLORS["text"], icon_size)
            if image is not None:
                kw["image"] = image
                kw.setdefault("compound", "left")
        super().__init__(master, **kw)


class _Tip:
    """A small label that names a control when the pointer rests on it (icon-only buttons need one)."""

    def __init__(self, widget, text: str, delay_ms: int = 500):
        self._widget, self._text, self._delay = widget, text, delay_ms
        self._job = None
        self._win: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._arm, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _arm(self, _e=None) -> None:
        self._hide()
        try:
            self._job = self._widget.after(self._delay, self._show)
        except tk.TclError:
            self._job = None

    def _show(self) -> None:
        self._job = None
        try:
            x = self._widget.winfo_rootx()
            y = self._widget.winfo_rooty() + self._widget.winfo_height() + 6
            win = _Window(self._widget)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=COLORS["border"])
            tk.Label(win, text=self._text, font=(FONT, F_CAP), fg=COLORS["text"], bg=COLORS["bg_input"],
                     padx=8, pady=4, bd=0).pack(padx=1, pady=1)
            win.geometry(f"+{x}+{y}")
            self._win = win
        except tk.TclError:
            self._win = None

    def _hide(self, _e=None) -> None:
        if self._job is not None:
            try:
                self._widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None


class _CheckBox(ctk.CTkCheckBox):
    """A tick box: blue when ticked."""

    def __init__(self, master, **kw):
        if kw.get("fg_color") == COLORS["accent"]:
            kw.update(fg_color=COLORS["blue"], hover_color="#2f6fd6")
        super().__init__(master, **kw)


class _OptionMenu(ctk.CTkOptionMenu):
    """A drop-down: its arrow sits on dark blue."""

    def __init__(self, master, **kw):
        if kw.get("button_color") == COLORS["accent"]:
            kw.update(button_color=TONES["blue"][1], button_hover_color=COLORS["blue"])
        super().__init__(master, **kw)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def version_line(version: str, build: int) -> str:
    """About's first line. A build that is tried says which build it is; the published build (0) says the
    version alone."""
    if not build:
        return t("Version {version}", version=version)
    return t("Version {version}, build {build}", version=version, build=build)


def _open_file(path: str, platform: str = sys.platform, popen=None, startfile=None) -> None:
    """Open a file in the system's own program for it (the licence in a text editor)."""
    if platform == "darwin":
        if popen is None:
            import subprocess
            popen = subprocess.Popen
        popen(["open", path])
    else:
        (startfile or os.startfile)(path)


def _files_path(filename: str) -> str:
    """Return absolute path to a file in the bundled 'files/' folder."""
    # Packaged: files/ sits in _MEIPASS. From source: files/ is in the project root, one level above legacy/.
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "files", filename)


def _justify() -> str:
    """Lines of a multi-line label: flush right in Hebrew."""
    return "right" if language() == "he" else "left"


def _section_label(parent, text: str) -> ctk.CTkLabel:
    """Uppercase section header label."""
    return ctk.CTkLabel(
        parent, text=text,
        font=(FONT, F_BODY, "bold"),
        text_color=COLORS["text_dim"],
        anchor="w",
    )


# ---------------------------------------------------------------------------
# CTk-compatible TkinterDnD root
# ---------------------------------------------------------------------------
# When CTk widgets are created their scaling tracker calls
# block_update_dimensions_event / unblock_update_dimensions_event on the
# top-level host window.  Those methods live on ctk.CTk but not on
# TkinterDnD.Tk.  We subclass TkinterDnD.Tk and add them as stubs so the
# DPI-scaling callbacks don't crash.
class _DNDRoot(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self._block_update_dimensions_event = False

    def block_update_dimensions_event(self):
        self._block_update_dimensions_event = True

    def unblock_update_dimensions_event(self):
        self._block_update_dimensions_event = False


class _Window(tk.Toplevel):
    """Every pop-up window of the app (1.14.2). When a window lands on a screen with another display scaling,
    CustomTkinter makes it 15 % opaque, calls the two methods below, rescales its widgets and makes it solid
    again. A plain tk.Toplevel has no such methods: the call failed, the window stayed see-through, and
    CustomTkinter stopped watching the scaling of every window. (_DNDRoot has them for the main window.)"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._block_update_dimensions_event = False

    def block_update_dimensions_event(self):
        self._block_update_dimensions_event = True

    def unblock_update_dimensions_event(self):
        self._block_update_dimensions_event = False


# ---------------------------------------------------------------------------
# Main UI class
# ---------------------------------------------------------------------------
class PlaylistUI:
    """Main playlist window built with CustomTkinter."""

    def __init__(
        self,
        playlist: Playlist,
        controller,
    ) -> None:
        self._playlist         = playlist
        self._controller       = controller
        self._core             = None          # set via set_core() once the app builds it
        self._on_config_changed = controller._on_config_changed
        self._chrome_profile_path: Optional[str] = None
        self._slides_warning_shown: bool = False

        # Drag-to-reorder state
        self._drag_from: Optional[int] = None
        self._drag_target: Optional[int] = None   # insertion index (0..n) while dragging
        self._drag_ghost: Optional[tk.Toplevel] = None
        self._drag_indicator: Optional[tk.Frame] = None
        self._row_widgets: list[ctk.CTkFrame] = []
        self._row_parts: list[dict] = []        # per row: its name, Arm button and the columns that can go
        self._fit_memo: dict = {}               # how each row was last fitted, so a rebuild starts that way
        self._row_sigs: list = []               # per row: what it was built from (refresh builds a row again
                                                # only when this changed)
        self._empty_hint = None                 # the "No items yet" line of an empty queue
        self._fit_job = None

        # Build root — _DNDRoot (TkinterDnD.Tk + the block/unblock_update_dimensions_event
        # stubs) keeps tkdnd alive AND stops CustomTkinter's DPI-scaling tracker from crashing
        # mid-rescale, which otherwise leaves the window stuck semi-transparent (-alpha 0.15).
        self._root = _DNDRoot()
        if sys.platform == "win32":
            # 1.16.0: Windows is told about per-screen scaling before this window exists (main.py). Started
            # that way, Tk sizes a point by the main screen's scaling (2.0 px at 150 %). Until now Tk always
            # started at 96 dpi; keep that, so the PDF presenter screen's notes (a saved notes text size is in
            # points) and every other plain Tk text stay the size they were.
            self._root.tk.call("tk", "scaling", 96.0 / 72.0)
        self._root.title("SlideQueue")
        self._root.geometry("1145x1015")
        self._root.minsize(910, 780)
        self._root.configure(bg=COLORS["bg"])
        self._root.resizable(True, True)

        self._set_window_icons()

        self._status_var = tk.StringVar(value=t("Ready"))
        self._remote_log_var = tk.StringVar(value="")
        self._remote_status_var = tk.StringVar(value="")
        self._slide_var = tk.StringVar(value="– / –")     # this PC's live slide, "3 / 12"
        self._status_job = None                           # the wait before the status goes back to Ready

        # Other SlideQueues (see fleet.py): the Machines panel, one row per machine.
        self._machines: list = []
        self._machine_rows: dict = {}                     # mid → {widgets}
        self._ticked: set = set(controller.get_ticked())
        self._together_var = tk.BooleanVar(value=controller.get_together())
        self._alone_var = tk.BooleanVar(value=bool(controller.get_alone()))   # this machine works alone (1.16.0)

        self._build_ui()
        self._restore_window()
        dark_title_bar(self._root)

    def _set_window_icons(self) -> None:
        """SlideQueue's icon everywhere Windows shows one. `iconbitmap(default=…)` replaces Tk's feather as the
        window-class icon, which the taskbar and Alt-Tab use; `iconphoto` gives the window sharp large and small
        icons (iconbitmap alone loads only the 16 px one, blurry when shown big)."""
        if not MAC:                                   # the Mac's Dock icon comes from the app bundle (.icns)
            try:
                self._root.iconbitmap(default=_files_path("slidequeue_icon.ico"))
            except Exception:
                pass
        try:
            from PIL import Image, ImageTk
            src = Image.open(_files_path("slidequeue_icon_256.png")).convert("RGBA")
            lanczos = getattr(Image, "Resampling", Image).LANCZOS
            self._icon_photos = [ImageTk.PhotoImage(src.resize((s, s), lanczos), master=self._root)
                                 for s in (256, 48, 32, 16)]
            self._root.iconphoto(True, *self._icon_photos)
        except Exception:
            pass

    def _restore_window(self) -> None:
        """First launch: maximised, so everything shows (two columns on Full HD). Later launches: the window as
        it was left, maximised or at its size and position (kept on screen)."""
        win = self._ui_config().get("ui_window") or {}
        self._window_save_job = None
        if not win or win.get("zoomed"):
            self._root.after(0, self._zoom)
            return
        try:
            size, _, pos = str(win.get("geometry", "")).partition("+")
            w, h = (int(v) for v in size.split("x"))
            x, y = (int(v) for v in pos.split("+")) if pos else (40, 40)
            scr_w, scr_h = self._root.winfo_screenwidth(), self._root.winfo_screenheight()
            w, h = min(w, scr_w - 40), min(h, scr_h - 90)          # leave room for the title bar + taskbar
            x, y = min(max(x, 0), max(scr_w - w - 20, 0)), min(max(y, 0), max(scr_h - h - 80, 0))
            self._root.geometry(f"{w}x{h}+{x}+{y}")
        except (ValueError, TypeError):
            self._root.after(0, self._zoom)

    def _zoom(self) -> None:
        """Maximise. macOS has no "zoomed" window state for this: fill the screen below the menu bar instead
        (and never store "zoomed", so later launches restore the size and position)."""
        if MAC:
            w, h = self._root.winfo_screenwidth(), self._root.winfo_screenheight()
            self._root.geometry(f"{w}x{max(h - 90, 400)}+0+30")
        else:
            self._root.state("zoomed")

    def _schedule_window_save(self) -> None:
        job = getattr(self, "_window_save_job", None)
        if job:
            try:
                self._root.after_cancel(job)
            except tk.TclError:
                pass
        self._window_save_job = self._root.after(800, self._save_window)

    def _save_window(self) -> None:
        """Remember the window: maximised or not, and the last normal size and position."""
        self._window_save_job = None
        try:
            zoomed = not MAC and self._root.state() == "zoomed"
            win = {"zoomed": zoomed}
            win["geometry"] = (self._ui_config().get("ui_window") or {}).get("geometry") if zoomed \
                else self._root.geometry()
            self._on_config_changed({"ui_window": win})
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Command-core plumbing
    # ------------------------------------------------------------------

    def set_core(self, core) -> None:
        self._core = core
        self._refresh_remote_status()
        self.refresh()

    def _cmd(self, result):
        """Surface a command-core rejection on the status line; pass the result back."""
        if isinstance(result, dict) and not result.get("ok", True):
            self.set_status(result.get("error", "rejected"))
        return result

    def on_remote_log(self, event: dict) -> None:
        """Called on the main thread by the core for every logged action. An error (a deck that did not open,
        a view that was not saved) also goes in the banner, where it cannot be missed (1.14.0)."""
        src = event.get("source", "")
        msg = event.get("message", "")
        self._remote_log_var.set(t("{source}: {message}", source=t(src), message=status_text(msg)))
        if event.get("level") == "error":
            self._show_banner(status_text(msg), background=src in self._BACKGROUND_SOURCES)
        elif str(msg).startswith("armed deck"):
            self._close_banner()

    def on_core_state(self, snapshot: dict) -> None:
        """Called on the main thread whenever queue/deck state changes."""
        self.on_slide((snapshot or {}).get("slide") or {})
        self.refresh()

    def on_slide(self, slide: dict) -> None:
        """Main thread: this PC's live slide moved (from here, a remote, or PowerPoint itself)."""
        cur, count = int(slide.get("current", 0) or 0), int(slide.get("count", 0) or 0)
        self._slide_var.set(f"{cur} / {count}" if count else "– / –")

    def _refresh_remote_status(self) -> None:
        ctl = self._controller
        parts = []
        try:
            if self._room_control_on():
                parts.append(t("Room Control: on"))
            if ctl.remote_running():
                parts.append(t("Remote {url}", url=ctl.remote_url()))
            if ctl.osc_running():
                parts.append(t("OSC on"))
            if ctl.watch_enabled():
                parts.append(t("Watching folder"))
        except Exception:
            pass
        self._remote_status_var.set("   •   ".join(parts))

    # ------------------------------------------------------------------
    # Top-level layout
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self._build_header()
        self._build_days_bar()
        # The bottom bars are packed before the body so they always stay on screen.
        self._build_footer()
        self._build_remote_bar()
        self._build_banner()

        # Body: one split with the panels (Display setup, Add, Machines) on one side and the deck list on
        # the other. Two columns when the window is wide, one column (panels above the list) otherwise; the
        # divider can be dragged, and each panel folds to its title row. Folds and divider are remembered.
        cfg = self._ui_config()
        self._folded: dict = {k: bool(v) for k, v in (cfg.get("ui_folded") or {}).items()}
        self._split: dict = {"wide": cfg.get("ui_split_wide"), "narrow": cfg.get("ui_split_narrow")}
        self._layout: Optional[str] = None
        self._section_bodies: dict = {}
        self._section_titles: dict = {}
        self._fold_buttons: dict = {}
        self._fold_summaries: dict = {}
        self._section_cards: dict = {}

        # The body sits in a slot that takes the window's size at once; the body itself follows only when the
        # resizing pauses (1.10.4, see _on_slot_configure). Laying out and redrawing its thousand widgets for
        # every pixel of a resize made the window's edge move at one frame a second.
        self._body_slot = tk.Frame(self._root, bg=COLORS["bg"], bd=0, highlightthickness=0)
        self._body_slot.pack(fill="both", expand=True, padx=16, pady=(10, 0))
        self._body_size: Optional[tuple] = None        # the size the body was last given
        self._follow_job = None                        # the wait before the body follows the window
        self._body_unpainted = False                   # Windows was told not to repaint the body meanwhile

        # The divider is the gap between the two panes (the pointer turns into the resize arrows over it); it
        # was a grey bar, the second one beside the panels' scrollbar (1.14.0).
        # Dragging it moves a line and the panes follow on release (opaqueresize off), for the same reason.
        self._body = tk.PanedWindow(self._body_slot, orient="horizontal", sashwidth=8, sashrelief="flat",
                                    bg=COLORS["bg"], bd=0, showhandle=False, opaqueresize=False)
        self._body.place(x=0, y=0, width=1, height=1)

        self._panels_scroll = ctk.CTkScrollableFrame(
            self._body, fg_color=COLORS["bg"], corner_radius=0,
            scrollbar_button_color=COLORS["border"], scrollbar_button_hover_color=COLORS["blue"])
        self._panels_pane = self._panels_scroll._parent_frame
        self._list_pane = ctk.CTkFrame(self._body, fg_color=COLORS["bg"], corner_radius=0)
        self._body.add(self._panels_pane)
        self._body.add(self._list_pane)

        self._build_settings_section(self._panels_scroll)
        self._build_add_section(self._panels_scroll)
        self._build_machines_section(self._panels_scroll)
        self._build_playlist_section(self._list_pane)
        self._build_more_cue()
        self._refresh_fold_summaries()

        self._body.bind("<ButtonRelease-1>", lambda _e: self._save_split())
        self._root.bind("<Configure>", self._on_root_configure, add="+")
        self._body_slot.bind("<Configure>", self._on_slot_configure, add="+")
        self._root.after_idle(self._follow_window)

    # ------------------------------------------------------------------
    # Flexible layout: two columns when wide, foldable panels, draggable divider
    # ------------------------------------------------------------------

    WIDE_AT = 1400          # window width (px) from which the panels and the list sit side by side
    SIDE_WIDTH = 560        # default width of the panels column

    def _ui_config(self) -> dict:
        try:
            return dict(self._controller.get_config() or {})
        except Exception:
            return {}

    def _list_min(self) -> int:
        """Room for at least 4 decks (52 px each at the app's 1.3 scaling) plus the list's title row."""
        try:
            s = ctk.ScalingTracker.get_widget_scaling(self._list_pane) / 1.3
        except Exception:
            s = 1.0
        return int((4 * 52 + 70) * s)

    RESIZE_PAUSE_MS = 150   # the window's size has to be still this long before its body follows

    def _on_root_configure(self, e) -> None:
        if e.widget is self._root:
            self._schedule_window_save()                # the layout is picked when the body follows

    def _resizing_by_hand(self) -> bool:
        """Is the window's edge being dragged? Tk does not say; a mouse button held down while the size
        changes does (Windows). A size that changes by itself (first draw, maximise, a snap) is not."""
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            state = ctypes.windll.user32.GetAsyncKeyState
            return bool((state(0x01) | state(0x02)) & 0x8000)             # VK_LBUTTON, VK_RBUTTON
        except Exception:                                 # noqa: BLE001
            return False

    def _on_slot_configure(self, e) -> None:
        """The room for the body changed. Resized by hand, the body keeps its size until the window's size
        has been still for RESIZE_PAUSE_MS; any other change of size is followed at once."""
        if e.widget is not self._body_slot or (e.width, e.height) == self._body_size:
            return
        if self._body_size is None or not self._resizing_by_hand():
            self._follow_window()
            return
        self._cancel_follow()
        self._paint_body(False)
        # The pause is counted from when Tk has nothing left to do, so a slow step does not end it early.
        self._follow_job = self._root.after_idle(self._start_follow_pause)

    def _start_follow_pause(self) -> None:
        self._follow_job = self._root.after(self.RESIZE_PAUSE_MS, self._follow_window)

    def _cancel_follow(self) -> None:
        if self._follow_job is not None:
            try:
                self._root.after_cancel(self._follow_job)
            except (tk.TclError, ValueError):
                pass
            self._follow_job = None

    def _follow_window(self) -> None:
        """Give the body the room the window has for it now, pick the layout for it, repaint."""
        self._cancel_follow()
        try:
            size = (self._body_slot.winfo_width(), self._body_slot.winfo_height())
            if size != self._body_size and size[0] > 1 and size[1] > 1:
                self._body.place_configure(width=size[0], height=size[1])
                self._body_size = size
            self._apply_layout()
        except tk.TclError:
            pass
        finally:
            self._paint_body(True)                      # whatever happened: never leave the body unpainted

    def _paint_body(self, on: bool) -> None:
        """Tell Windows to repaint the body or not. While the window's edge moves the body does not change,
        yet Windows asked each of its widgets to redraw at every step. Elsewhere this does nothing."""
        if on == (not self._body_unpainted) or sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
            hwnd = self._body.winfo_id()
            user32.SendMessageW(hwnd, 0x000B, 1 if on else 0, 0)          # WM_SETREDRAW
            self._body_unpainted = not on
            if on:                                      # RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_FRAME
                user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0004 | 0x0080 | 0x0400)
        except Exception as exc:                         # noqa: BLE001
            print(f"[ui] repaint switch failed (ignored): {exc}")

    def _apply_layout(self) -> None:
        """Pick two columns or one from the window width; on a change, flip the split and restore its divider."""
        try:
            layout = "wide" if self._root.winfo_width() >= self.WIDE_AT else "narrow"
        except tk.TclError:
            return
        if layout == self._layout:
            return
        self._layout = layout
        if layout == "wide":
            self._body.configure(orient="horizontal")
            self._body.paneconfigure(self._panels_pane, minsize=320, stretch="never")
            self._body.paneconfigure(self._list_pane, minsize=420, stretch="always")
        else:
            self._body.configure(orient="vertical")
            self._body.paneconfigure(self._panels_pane, minsize=60, stretch="never")
            self._body.paneconfigure(self._list_pane, minsize=self._list_min(), stretch="always")
        self._root.after_idle(self._restore_split)

    def _restore_split(self) -> None:
        try:
            self._root.update_idletasks()
            if self._layout == "wide":
                x = int(self._split.get("wide") or self.SIDE_WIDTH)
                self._body.sash_place(0, x, 0)
            else:
                body_h = self._body.winfo_height()
                saved = self._split.get("narrow")
                want = int(saved) if saved else self._panels_scroll.winfo_reqheight() + 16
                self._body.sash_place(0, 0, max(60, min(want, body_h - self._list_min())))
        except (tk.TclError, ValueError, TypeError):
            pass

    def _save_split(self) -> None:
        """After a divider drag: remember where it was left, separately for each layout."""
        try:
            x, y = self._body.sash_coord(0)
        except tk.TclError:
            return
        key = "wide" if self._layout == "wide" else "narrow"
        self._split[key] = int(x if key == "wide" else y)
        self._on_config_changed({f"ui_split_{key}": self._split[key]})

    def _make_section(self, parent, key: str, title: str):
        """A panel card with a title row that folds the panel to that one row. Returns (card, title label, body)."""
        card = ctk.CTkFrame(parent, fg_color=COLORS["bg_card"], corner_radius=R_CARD,
                            border_width=1, border_color=COLORS["hairline"])
        title_row = ctk.CTkFrame(card, fg_color="transparent")
        title_row.pack(fill="x", padx=10, pady=(8, 6))
        btn = _Button(title_row, text="", icon="down", icon_size=14, icon_color=COLORS["text_dim"],
                      width=26, height=H_SMALL, corner_radius=R_CTRL,
                      fg_color="transparent", hover_color=COLORS["bg_input"],
                      command=lambda: self._set_folded(key, not self._folded.get(key, False)))
        btn.pack(side="left", padx=(0, 4))
        label = _section_label(title_row, title)
        label.pack(side="left")
        # Shown only while folded, so a folded panel still says what's in it.
        summary = ctk.CTkLabel(title_row, text="", font=(FONT, F_BODY), text_color=COLORS["text_muted"], anchor="w")
        body = ctk.CTkFrame(card, fg_color="transparent")
        self._section_bodies[key] = body
        self._section_titles[key] = title_row
        self._fold_buttons[key] = btn
        self._fold_summaries[key] = summary
        self._section_cards[key] = card
        self._show_fold(key)
        return card, label, body

    def _show_fold(self, key: str) -> None:
        body, summary = self._section_bodies[key], self._fold_summaries[key]
        folded = self._folded.get(key, False)
        self._fold_buttons[key].configure(image=icons.ctk("right" if folded else "down", COLORS["text_dim"], 14))
        if folded:
            body.pack_forget()
            summary.configure(text=self._fold_summary_text(key))
            summary.pack(side="left", fill="x", expand=True, padx=(10, 0))
        else:
            summary.pack_forget()
            # Inside the card's hairline: a body packed edge to edge drew over the border and the round corners.
            body.pack(fill="x", padx=3, pady=(0, 4))
        self._root.after_idle(self._update_more_cue)

    def _fold_summary_text(self, key: str) -> str:
        if key == "display":
            def short(var):
                v = var.get() if var is not None else ""
                return v.split(" (")[0].split("  ")[0] or "–"
            return t("·  Output: {output}  ·  Presenter: {presenter}",
                     output=short(getattr(self, '_monitor_var', None)),
                     presenter=short(getattr(self, '_presenter_monitor_var', None)))
        if key == "add":
            return t("·  paste a link, or drop files on the list")
        if key == "machines":
            mids = {m["mid"] for m in getattr(self, "_machines", [])}
            ticked = len(self._ticked & mids)
            return t("·  {n} ticked", n=ticked) if ticked else t("·  none ticked")
        return ""

    def _refresh_fold_summaries(self) -> None:
        for key, summary in self._fold_summaries.items():
            if self._folded.get(key, False):
                summary.configure(text=self._fold_summary_text(key))

    def _set_folded(self, key: str, folded: bool) -> None:
        self._folded[key] = bool(folded)
        self._show_fold(key)
        self._on_config_changed({"ui_folded": dict(self._folded)})

    # "More below" cue: when the panels don't fit their pane, a bar at its bottom names what is out of view.
    _CUE_NAMES = (("display", "Display setup"), ("add", "Add"), ("machines", "Machines"))

    def _build_more_cue(self) -> None:
        self._more_cue = _Button(
            self._panels_pane, text="", icon="down", icon_size=14, height=H_INPUT, corner_radius=0, anchor="center",
            fg_color=COLORS["bg_input"], hover_color=COLORS["border"], text_color=COLORS["text"],
            font=(FONT, F_BODY, "bold"), command=self._scroll_panels_to_end)
        canvas = self._panels_scroll._parent_canvas
        scrollbar_set = self._quiet_scrollbar(self._panels_scroll, COLORS["bg"])
        # The canvas reports every scroll and every change of its content's height here.
        canvas.configure(yscrollcommand=lambda a, b: (scrollbar_set(a, b), self._update_more_cue()))
        canvas.bind("<Configure>", lambda _e: self._root.after_idle(self._update_more_cue), add="+")

    @staticmethod
    def _quiet_scrollbar(scrollable, background: str):
        """The scrollbar of *scrollable* shows its thumb only when there is something to scroll (1.14.0: with
        everything in view it stood there as a full-height grey bar). Returns the canvas's new scroll command."""
        bar = scrollable._scrollbar
        canvas = scrollable._parent_canvas
        root = scrollable._root()                 # the timer is the main window's, as every other one here
        plain_set = bar.set
        state = {"shown": None, "look": None}

        def show(shown: bool) -> None:
            if shown != state["shown"]:
                state["shown"] = shown
                bar.configure(button_color=COLORS["border"] if shown else background,
                              button_hover_color=COLORS["blue"] if shown else background)

        def look_again() -> None:
            """1.16.0: while the thumb is shown, ask the list itself now and then. During a layout it can
            report a passing state (64 % in view) and never report that all of it is in view after all; the
            thumb then stood there, a grey bar the height of an empty queue (test_quiet_scrollbar.py)."""
            state["look"] = None
            try:
                lo, hi = canvas.yview()
                if lo <= 0.0 and hi >= 1.0:
                    plain_set(lo, hi)
                    show(False)
                elif state["shown"]:
                    state["look"] = root.after(QUIET_LOOK_MS, look_again)
            except tk.TclError:                   # the list was closed meanwhile
                pass

        def gone(event) -> None:
            if event.widget is scrollable and state["look"] is not None:
                try:
                    root.after_cancel(state["look"])
                except tk.TclError:
                    pass
                state["look"] = None

        def set_(lo, hi):
            plain_set(lo, hi)
            show(not (float(lo) <= 0.0 and float(hi) >= 1.0))
            if state["shown"] and state["look"] is None:
                state["look"] = root.after(QUIET_LOOK_MS, look_again)
        canvas.configure(yscrollcommand=set_)
        scrollable.bind("<Destroy>", gone, add="+")
        return set_

    def _update_more_cue(self) -> None:
        cue = getattr(self, "_more_cue", None)
        if cue is None:
            return
        try:
            canvas = self._panels_scroll._parent_canvas
            if canvas.yview()[1] >= 0.999:
                cue.place_forget()
                return
            view_bottom = canvas.canvasy(canvas.winfo_height())
            names = []
            for key, title in self._CUE_NAMES:
                card = self._section_cards.get(key)
                if card is not None and card.winfo_ismapped() and card.winfo_y() + card.winfo_height() > view_bottom + 2:
                    names.append(f"{t(title)} ({len(self._machines)})" if key == "machines" else t(title))
            cue.configure(text=t("More below: {names}", names=", ".join(names)) if names else t("More below"))
            cue.place(relx=0, rely=1, relwidth=1, anchor="sw")
            cue.lift()
        except tk.TclError:
            pass

    def _scroll_panels_to_end(self) -> None:
        self._panels_scroll._parent_canvas.yview_moveto(1.0)
        self._root.after_idle(self._update_more_cue)

    def _build_remote_bar(self) -> None:
        """Thin bar (above the footer) showing remote status + the last remote action."""
        bar = ctk.CTkFrame(self._root, fg_color=COLORS["bg"], corner_radius=0, height=26)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        self._remote_bar = bar
        ctk.CTkLabel(
            bar, textvariable=self._remote_status_var,
            font=(FONT, F_CAP), text_color=COLORS["text_muted"], anchor="w",
        ).pack(side="left", padx=(20, 0))
        # NDI sender chips (green streaming / red error / hidden when off), updated 1×/s.
        self._ndi_chip_aud = ctk.CTkLabel(bar, text="", font=(FONT, F_CAP, "bold"), anchor="w")
        self._ndi_chip_aud.pack(side="left", padx=(16, 0))
        self._ndi_chip_pre = ctk.CTkLabel(bar, text="", font=(FONT, F_CAP, "bold"), anchor="w")
        self._ndi_chip_pre.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(
            bar, textvariable=self._remote_log_var,
            font=(FONT, F_CAP), text_color=COLORS["text_dim"], anchor="e",
        ).pack(side="right", padx=(0, 20))
        self._poll_ndi_status()

    def _update_ndi_chip(self, widget, st, name, with_audio) -> None:
        state = (st or {}).get("state", "off")
        if not st or state == "off":
            widget.configure(text="")
            return
        if state == "error":
            widget.configure(text=t("NDI {name}: error", name=name), text_color=COLORS["accent"])
            return
        color = COLORS["success"]
        txt = t("NDI {name} {fps} fps", name=name, fps=int(round(st.get('fps', 0.0))))
        if with_audio and st.get("audio_state") == "error":
            color = COLORS["accent"]
            txt += t(" · no audio")
        widget.configure(text=txt, text_color=color)

    def _poll_ndi_status(self) -> None:
        try:
            st = self._controller.ndi_status() if self._controller else None
            self._update_ndi_chip(self._ndi_chip_aud, (st or {}).get("audience"), t("Audience"), True)
            self._update_ndi_chip(self._ndi_chip_pre, (st or {}).get("presenter"), t("Presenter"), False)
        except Exception:
            pass
        try:
            self._root.after(1000, self._poll_ndi_status)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Command helpers — every action goes through the shared command core
    # ------------------------------------------------------------------

    def _do_start(self) -> None:
        if self._core:
            self._cmd(self._core.start(source="local"))

    def _do_next_item(self) -> None:
        if self._core:
            self._cmd(self._core.next(source="local"))
        self._send_ticked("/queue/next")

    def _do_disarm(self) -> None:
        """Take the live deck off the output screen."""
        if self._core:
            self._cmd(self._core.disarm(source="local"))
        self._send_ticked("/deck/disarm")

    def _do_save_view(self) -> None:
        """Keep the Presenter View of the deck on air (pane sizes and notes text) for its next Arm."""
        if self._core:
            self._cmd(self._core.save_view(source="local"))

    def _do_slide_prev(self) -> None:
        if self._core:
            self._cmd(self._core.slide_prev(source="local"))
        self._send_ticked("/slide/prev")

    def _do_slide_next(self) -> None:
        if self._core:
            self._cmd(self._core.slide_next(source="local"))
        self._send_ticked("/slide/next")

    # ------------------------------------------------------------------
    # Machines — the other SlideQueues on the network
    # ------------------------------------------------------------------

    def _ticked_online(self) -> list:
        known = {m["mid"] for m in self._machines}
        return [mid for mid in self._ticked if mid in known]

    def _send_ticked(self, path: str) -> None:
        """With "also to ticked machines" on, a footer button goes to them too (at once)."""
        if not self._together_var.get() or self._alone_var.get():
            return
        targets = self._ticked_online()
        if targets:
            self._controller.machines_send(targets, path, {}, self._machines_result)

    def _send_machine(self, mid: str, path: str) -> None:
        if self._alone_var.get():
            self.set_status(self._ALONE_STATUS, soft=True)   # English here: the status line translates it
            return
        self._controller.machines_send([mid], path, {}, self._machines_result)

    _ALONE_STATUS = "This machine works alone: nothing is sent to other machines"

    def _toggle_alone(self) -> None:
        """The Work alone box: the app switches (and tells the web remote); the window then follows it."""
        self._controller.set_alone(self._alone_var.get())
        self.refresh_alone()

    def refresh_alone(self) -> None:
        """Main thread: show whether this machine works alone (switched here, on the web remote or by
        Companion). Working alone it takes no command from another SlideQueue and sends none."""
        on = bool(self._controller.get_alone())
        self._alone_var.set(on)
        box = getattr(self, "_together_box", None)
        if box is not None:
            box.configure(state="disabled" if on else "normal")
        badge = getattr(self, "_alone_badge", None)
        if badge is not None:
            if on and not badge.winfo_manager():
                badge.pack(side="right", padx=(0, 4))
            elif not on:
                badge.pack_forget()
        self._show_machines_card()

    def _machines_result(self, results: dict) -> None:
        names = {m["mid"]: m["name"] for m in self._machines}
        bad = [(names.get(mid, mid), str(r.get("error", "rejected"))) for mid, r in results.items() if not r.get("ok")]
        if bad:
            # A refusal ("no live deck", "end of playlist") is as mild from another machine as from this one.
            soft = all(error.lower().startswith(self._SOFT_STATUS) for _name, error in bad)
            self.set_status("  ·  ".join(f"{name}: {status_text(error)}" for name, error in bad), soft=soft)

    def _toggle_tick(self, mid: str, on: bool) -> None:
        (self._ticked.add if on else self._ticked.discard)(mid)
        self._controller.set_ticked(sorted(self._ticked))
        self._update_together_label()
        self._refresh_fold_summaries()

    def _toggle_together(self) -> None:
        self._controller.set_together(self._together_var.get())
        self._update_together_label()

    def _update_together_label(self) -> None:
        n = len(self._ticked_online())
        self._together_box.configure(
            text=(t("Buttons and clicker also go to 1 ticked machine") if n == 1
                  else t("Buttons and clicker also go to {n} ticked machines", n=n))
            if self._together_var.get() else t("Buttons and clicker also go to the ticked machines"))

    def on_machines(self, snap: dict) -> None:
        """Main thread: the list of other SlideQueues (or their state) changed."""
        self._machines = list((snap or {}).get("machines") or [])
        mids = [m["mid"] for m in self._machines]
        if mids != list(self._machine_rows):
            self._rebuild_machine_rows()
        for m in self._machines:
            self._update_machine_row(m)
        self._show_machines_card()
        self._machines_label.configure(text=t("MACHINES  •  {n}", n=len(self._machines)))
        self._update_together_label()
        self._refresh_fold_summaries()
        self._root.after_idle(self._update_more_cue)

    def _show_machines_card(self) -> None:
        """The card shows while another SlideQueue is listed, and while this machine works alone: a machine
        that added this one by address can send to it without being listed, and the box turns it off again."""
        card = getattr(self, "_machines_card", None)
        if card is None:
            return
        if self._machines or self._alone_var.get():
            if not card.winfo_manager():
                card.pack(fill="x", pady=(10, 0))                  # after Display setup and Add
        else:
            card.pack_forget()

    def _build_machines_section(self, parent) -> None:
        """Card listing the other SlideQueues; hidden until one is found or added; folds to its title row."""
        card, label, body = self._make_section(parent, "machines", t("MACHINES"))
        self._machines_card = card
        self._machines_label = label
        hdr = self._section_titles["machines"]
        # On: the footer's Next / Slide buttons, and the clicker (1.9.2), drive this PC AND the ticked machines.
        self._together_box = _CheckBox(
            hdr, text="", variable=self._together_var,
            command=self._toggle_together, font=(FONT, F_BODY), text_color=COLORS["text"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            border_color=COLORS["border"], checkmark_color=COLORS["text"], corner_radius=R_CTRL)
        self._together_box.pack(side="right")
        # Work alone (1.16.0): on its own line, so it fits the narrow panels column and is never mistaken for
        # the box above. On: no other SlideQueue drives this machine, and this one drives no other.
        self._alone_box = _CheckBox(
            body, text=t("Work alone"), variable=self._alone_var,
            command=self._toggle_alone, font=(FONT, F_BODY), text_color=COLORS["text"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            border_color=COLORS["border"], checkmark_color=COLORS["text"], corner_radius=R_CTRL)
        self._alone_box.pack(anchor="w", padx=12, pady=(0, 6))
        _Tip(self._alone_box, t("Other machines can't control this one, and it doesn't control them"))
        self._machines_rows_frame = ctk.CTkFrame(body, fg_color="transparent")
        self._machines_rows_frame.pack(fill="x", padx=8, pady=(0, 8))

    def _rebuild_machine_rows(self) -> None:
        for w in self._machines_rows_frame.winfo_children():
            w.destroy()
        self._machine_rows = {}
        for m in self._machines:
            mid = m["mid"]
            # Two lines, so a row fits the narrow panels column: tick + name + status on top, the controls below.
            row = ctk.CTkFrame(self._machines_rows_frame, fg_color=COLORS["bg_input"], corner_radius=R_CARD,
                               border_width=1, border_color=COLORS["border"])
            row.pack(fill="x", pady=2)
            top = ctk.CTkFrame(row, fg_color="transparent")
            top.pack(fill="x")
            controls = ctk.CTkFrame(row, fg_color="transparent")
            controls.pack(fill="x", pady=(0, 2))
            var = tk.BooleanVar(value=mid in self._ticked)
            _CheckBox(top, text="", variable=var, width=24,
                            command=lambda _m=mid, _v=var: self._toggle_tick(_m, _v.get()),
                            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
                            border_color=COLORS["border"], checkmark_color=COLORS["text"],
                            corner_radius=R_CTRL).pack(side="left", padx=(8, 2), pady=(6, 2))
            name = ctk.CTkLabel(top, text="", anchor="w", font=(FONT, F_CTRL, "bold"), text_color=COLORS["text"])
            name.pack(side="left")
            stat = ctk.CTkLabel(top, text="", anchor="w", font=(FONT, F_BODY), text_color=COLORS["text_dim"])
            stat.pack(side="left", fill="x", expand=True, padx=(10, 6))

            def _btn(text, cmd, width=60, fg=COLORS["bg_card"], icon=None):
                b = _Button(controls, text=text, icon=icon, icon_size=14, width=width, height=H_INPUT, fg_color=fg,
                                  hover_color=COLORS["border"], text_color=COLORS["text"],
                                  font=(FONT, F_BODY), corner_radius=R_CTRL, command=cmd)
                b.pack(side="right", padx=(0, 6), pady=(0, 4))
                return b
            b_open = _btn(t("Open"), lambda _m=mid: self._controller.open_machine_remote(_m))
            b_disarm = _btn(t("Disarm"), lambda _m=mid: self._send_machine(_m, "/deck/disarm"), width=68)
            b_next = _btn(t("Next"), lambda _m=mid: self._send_machine(_m, "/queue/next"), width=78,
                          fg=COLORS["accent"], icon="next")
            b_snext = _btn("", lambda _m=mid: self._send_machine(_m, "/slide/next"), width=44, icon="right")
            slide = ctk.CTkLabel(controls, text="", width=60, font=(FONT, F_BODY), text_color=COLORS["text_dim"])
            slide.pack(side="right", padx=(0, 6))
            b_prev = _btn("", lambda _m=mid: self._send_machine(_m, "/slide/prev"), width=44, icon="left")
            # packed right to left, so it reads:  ‹  3 / 12  ›  Next ▶▶  Disarm  Open
            self._machine_rows[mid] = {"name": name, "stat": stat, "slide": slide, "var": var,
                                       "prev": b_prev, "next_slide": b_snext, "next": b_next,
                                       "disarm": b_disarm, "open": b_open}

    def _update_machine_row(self, m: dict) -> None:
        r = self._machine_rows.get(m["mid"])
        if r is None:
            return
        r["name"].configure(text=m["name"])
        if m["status"] != "online":
            text, color = t(m["status"]), COLORS["accent"]
            if m["status"] == "needs token":
                text = t("needs a token (Settings › Machines)")
        elif m["live_name"]:
            text = f"{t(m['live_state'])} · {m['live_name']}"
            color = COLORS["success"] if m["live_state"] == "LIVE" else "#f59e0b"
        else:
            text, color = t("idle"), COLORS["text_muted"]
        if m["status"] == "online" and m.get("alone"):       # it will refuse what this machine sends it
            text = f"{text} · {t('works alone')}"
        r["stat"].configure(text=text, text_color=color)
        sl = m.get("slide") or {}
        r["slide"].configure(text=f"{sl.get('current', 0)} / {sl.get('count', 0)}"
                             if m["status"] == "online" and sl.get("count") else "")

    # ------------------------------------------------------------------
    # Header
    # ------------------------------------------------------------------

    def _build_header(self) -> None:
        hdr = ctk.CTkFrame(self._root, fg_color=COLORS["bg_card"], corner_radius=0, height=52)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)
        self._hdr = hdr
        ctk.CTkFrame(self._root, fg_color=COLORS["hairline"], corner_radius=0, height=1).pack(fill="x")

        logo_frame = ctk.CTkFrame(hdr, fg_color="transparent")
        logo_frame.pack(side="left", padx=(20, 0))

        try:
            from PIL import Image
            # The app's own icon, the one in the title bar, the taskbar and the installer (1.14.1: 1.14.0
            # showed a second, different mark here).
            img_raw = Image.open(_files_path("slidequeue_icon_256.png")).convert("RGBA")
            self._header_icon = ctk.CTkImage(light_image=img_raw, dark_image=img_raw, size=(28, 28))
            ctk.CTkLabel(logo_frame, image=self._header_icon, text="",
                         fg_color="transparent").pack(side="left", padx=(0, 10))
        except Exception:
            pass

        ctk.CTkLabel(logo_frame, text="SlideQueue", font=(FONT, F_HEAD, "bold"),
                     text_color=COLORS["text"], fg_color="transparent").pack(side="left")

        gear = _Button(hdr, text="", icon="gear", icon_size=18, icon_color=COLORS["text_dim"],
                       width=H_INPUT, height=H_INPUT, corner_radius=R_CTRL,
                       fg_color="transparent", hover_color=COLORS["bg_input"],
                       command=self._open_settings)
        gear.pack(side="right", padx=16)
        _Tip(gear, t("Settings"))

        # Shown while Room Control mode is on (OnQue Room Control drives this PC; room_control.py).
        self._rc_badge = ctk.CTkLabel(
            hdr, text="ROOM CONTROL", font=(FONT, F_CAP, "bold"), height=H_SMALL, corner_radius=R_CTRL,
            fg_color=COLORS["room_control"], text_color=COLORS["bg"], padx=8,
        )
        self.refresh_room_control_badge()
        # Shown while this machine works alone (the Machines card has the box; the web remote and Companion
        # can switch it too).
        self._alone_badge = ctk.CTkLabel(
            hdr, text=t("WORKS ALONE"), font=(FONT, F_CAP, "bold"), height=H_SMALL, corner_radius=R_CTRL,
            fg_color="#f59e0b", text_color=COLORS["bg"], padx=8,
        )
        self.refresh_alone()

    # ------------------------------------------------------------------
    # Day folders (1.10.0): the day on screen
    # ------------------------------------------------------------------

    def _build_days_bar(self) -> None:
        """Under the header, once OnQue Room Control has named the show: which day's decks the queue
        shows. Picking another day changes only the queue on screen, never the deck on air."""
        bar = ctk.CTkFrame(self._hdr, fg_color="transparent", corner_radius=0)    # 1.14.0: in the header
        self._days_bar = bar
        self._days_shown = False
        self._days_sig = None
        self._days_state = None
        self._day_labels: dict = {}                       # what the picker shows -> the day's folder name
        ctk.CTkLabel(bar, text=t("Day"), font=(FONT, F_BODY, "bold"),
                     text_color=COLORS["text_dim"]).pack(side="left", padx=(0, 8))
        self._day_var = tk.StringVar(value="")
        self._day_menu = ctk.CTkOptionMenu(
            bar, variable=self._day_var, values=[""], width=180, height=28, corner_radius=R_CTRL,
            font=(FONT, F_CTRL), dropdown_font=(FONT, F_CTRL), fg_color=COLORS["bg_input"],
            button_color=COLORS["border"], button_hover_color=COLORS["blue"], text_color=COLORS["text"],
            dynamic_resizing=False, command=self._pick_day)
        self._day_menu.pack(side="left")
        self._days_note = ctk.CTkLabel(bar, text="", font=(FONT, F_BODY), text_color=COLORS["text_dim"], anchor="w")
        self._days_note.pack(side="left", padx=12, fill="x", expand=True)

    @staticmethod
    def _day_label(day: str) -> str:
        """A day folder's name as the picker shows it: "Mon 21 Dec" for a date, the name itself otherwise."""
        if day == "":
            return t("Unsorted")
        try:
            y, m, d = (int(p) for p in day.split("-"))
            import datetime
            date = datetime.date(y, m, d)
        except (ValueError, TypeError):
            return day
        weekday = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[date.weekday()]
        month = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[m - 1]
        return t("{weekday} {d} {month}", weekday=t(weekday), d=d, month=t(month))

    def _refresh_days(self) -> None:
        bar = getattr(self, "_days_bar", None)
        if bar is None:
            return
        try:
            days = self._controller.get_days()
        except Exception:                                 # noqa: BLE001
            days = None
        if not isinstance(days, dict):
            self._days_state = None
            if self._days_shown:
                bar.pack_forget()
                self._days_shown = False
                self._days_sig = None
            return
        self._days_state = days
        now = days.get("day") or ""
        loose = int(days.get("loose") or 0)
        listed = list(days.get("list") or [])
        if now and now not in listed:
            listed.append(now)                            # its folder is gone: still named while it is picked
        if loose or now == "":
            listed.append("")
        sig = (days.get("show"), now, tuple(listed), loose, language())
        if sig != self._days_sig:
            self._days_sig = sig
            self._day_labels = {self._day_label(d): d for d in listed}
            self._day_menu.configure(values=list(self._day_labels))
            self._day_var.set(self._day_label(now))
            show = days.get("show") or ""
            if loose and now != "":
                note = (t("{show}   •   Unsorted: 1 loose deck", show=show) if loose == 1
                        else t("{show}   •   Unsorted: {n} loose decks", show=show, n=loose))
            else:
                note = show
            self._days_note.configure(text=note)
        if not self._days_shown:
            bar.pack(side="left", padx=(28, 8))
            self._days_shown = True

    def _pick_day(self, label: str) -> None:
        day = self._day_labels.get(label)
        if day is None:
            return
        self._cmd(self._controller.pick_day(day))
        self.refresh()

    def _room_control_on(self) -> bool:
        try:
            return bool((self._controller.get_room_control() or {}).get("enabled"))
        except Exception:
            return False

    def refresh_room_control_badge(self) -> None:
        badge = getattr(self, "_rc_badge", None)
        if badge is None:
            return
        if self._room_control_on():
            room = self._room_name()                # the hall this PC is in, once Room Control has said
            badge.configure(text=t("ROOM CONTROL  •  {room}", room=room) if room else "ROOM CONTROL")
            if not badge.winfo_manager():
                badge.pack(side="right", padx=(0, 4))
        else:
            badge.pack_forget()

    def _room_name(self) -> str:
        try:
            room = self._controller.get_room() or {}
        except Exception:
            return ""
        return (room.get("name") or room.get("key") or "") if room.get("key") else ""

    # ------------------------------------------------------------------
    # Display Setup section
    # ------------------------------------------------------------------

    def _build_settings_section(self, parent) -> None:
        outer, _label, body = self._make_section(parent, "display", t("DISPLAY SETUP"))
        outer.pack(fill="x")

        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(0, 12))
        row.columnconfigure(0, weight=1)

        monitors = list_monitors()
        monitor_labels = [m.label for m in monitors]
        self._monitors_cache = monitors

        # Output screen ───────────────────────────────────────────────
        out_col = ctk.CTkFrame(row, fg_color="transparent")
        out_col.grid(row=0, column=0, sticky="ew")

        # A row for each screen, its picker as wide as the panel allows (1.14.0: side by side they cut
        # "Monitor 1 (primary)  2560x1600" to "Monitor 1 (prima"). On a Mac a screen's name follows its size
        # ("…  1512×982  Built-in Retina Display"), which the picker beside its label cut too (1.16.0): there
        # the label sits above its picker, which gets the whole width.
        beside = "top" if MAC else "left"
        ctk.CTkLabel(out_col, text=t("Output screen"), width=118,
                     font=(FONT, F_BODY), text_color=COLORS["text_dim"],
                     anchor="w").pack(side=beside, anchor="w")

        self._monitor_var = tk.StringVar(
            value=monitor_labels[0] if monitor_labels else "Monitor 1"
        )
        self._monitor_menu = _OptionMenu(
            out_col,
            variable=self._monitor_var,
            values=monitor_labels if monitor_labels else ["Monitor 1"],
            fg_color=COLORS["bg_input"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_input"],
            dropdown_hover_color=COLORS["bg"],
            text_color=COLORS["text"],
            font=(FONT, F_BODY),
            corner_radius=R_CTRL,
            command=lambda _v: self._apply_pptx_settings(),
        )
        self._monitor_menu.pack(side=beside, fill="x", expand=True)

        # Presenter screen ────────────────────────────────────────────
        pres_col = ctk.CTkFrame(row, fg_color="transparent")
        pres_col.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        ctk.CTkLabel(pres_col, text=t("Presenter screen"), width=118,
                     font=(FONT, F_BODY), text_color=COLORS["text_dim"],
                     anchor="w").pack(side=beside, anchor="w")

        primary_label = monitor_labels[0] if monitor_labels else "Monitor 1"
        for m in monitors:
            if m.is_primary:
                primary_label = m.label
                break

        self._presenter_monitor_var = tk.StringVar(value=primary_label)
        self._presenter_monitor_menu = _OptionMenu(
            pres_col,
            variable=self._presenter_monitor_var,
            values=monitor_labels if monitor_labels else ["Monitor 1"],
            fg_color=COLORS["bg_input"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["bg_input"],
            dropdown_hover_color=COLORS["bg"],
            text_color=COLORS["text"],
            font=(FONT, F_BODY),
            corner_radius=R_CTRL,
            command=lambda _v: self._apply_pptx_settings(),
        )
        self._presenter_monitor_menu.pack(side=beside, fill="x", expand=True)

        # Presenter View checkbox ─────────────────────────────────────
        check_col = ctk.CTkFrame(row, fg_color="transparent")
        check_col.grid(row=2, column=0, sticky="ew", pady=(12, 0))

        self._presenter_view_var = tk.BooleanVar(value=True)
        _CheckBox(
            check_col,
            text=t("Presenter View"),
            variable=self._presenter_view_var,
            command=self._apply_pptx_settings,
            font=(FONT, F_BODY),
            text_color=COLORS["text"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_color=COLORS["border"],
            checkmark_color=COLORS["text"],
            corner_radius=R_CTRL,
        ).pack(side="left")

        # Re-scan connected displays (for when a monitor/projector is plugged in after launch).
        _Button(
            check_col, text=t("Refresh screens"), icon="refresh", icon_size=14, width=150, height=H_SMALL,
            command=self._refresh_monitors,
            fg_color=COLORS["bg_input"], hover_color=COLORS["border"],
            text_color=COLORS["text_dim"], font=(FONT, F_CAP), corner_radius=R_CTRL,
        ).pack(side="right")

        # The screens chosen last time, while they're still connected (display.choose).
        try:
            saved = (self._controller.get_config() or {}).get("display") or {}
        except Exception:
            saved = {}
        pick = display.choose(monitor_labels, primary_label, saved)
        self._monitor_var.set(pick["output"])
        self._presenter_monitor_var.set(pick["presenter"])
        self._presenter_view_var.set(pick["presenter_view"])

        self._apply_pptx_settings()

    def _refresh_monitors(self) -> None:
        """Re-enumerate connected displays and update the Output/Presenter pickers, keeping the
        current selection when it still exists (falls back to the first monitor otherwise)."""
        monitors = list_monitors()
        self._monitors_cache = monitors
        labels = [m.label for m in monitors] or ["Monitor 1"]
        primary = labels[0]
        for m in monitors:
            if m.is_primary:
                primary = m.label
                break
        pairs = (
            (self._monitor_var, getattr(self, "_monitor_menu", None), labels[0]),
            (self._presenter_monitor_var, getattr(self, "_presenter_monitor_menu", None), primary),
        )
        for var, menu, default in pairs:
            if menu is not None:
                menu.configure(values=labels)
            if var.get() not in labels:
                var.set(default)
        self._apply_pptx_settings()

    def _apply_pptx_settings(self) -> None:
        if getattr(self, "_fold_summaries", None):
            self._refresh_fold_summaries()
        try:
            monitors = list_monitors()
            out_label  = self._monitor_var.get()
            pres_label = self._presenter_monitor_var.get()
            out_mon  = monitors[0] if monitors else None
            pres_mon = monitors[0] if monitors else None
            for m in monitors:
                if m.label == out_label:
                    out_mon = m
                if m.label == pres_label:
                    pres_mon = m
            if out_mon and pres_mon:
                player.set_pptx_options(
                    out_mon.index, out_mon.x, out_mon.y, out_mon.width, out_mon.height,
                    self._presenter_view_var.get(), monitors,
                    out_mon.device_num,
                    presenter_monitor_x=pres_mon.x,
                    presenter_monitor_y=pres_mon.y,
                    presenter_monitor_w=pres_mon.width,
                    presenter_monitor_h=pres_mon.height,
                )
                core = getattr(self, "_core", None)
                if core is not None:
                    core.publish_state()          # the background between talks follows the output screen
        except Exception:
            pass
        self._remember_display()

    def _remember_display(self) -> None:
        """Keep the screens and Presenter View in config.json, and tell remotes they changed."""
        try:
            choice = {"output": self._monitor_var.get(), "presenter": self._presenter_monitor_var.get(),
                      "presenter_view": bool(self._presenter_view_var.get())}
            if (self._controller.get_config() or {}).get("display") != choice:
                self._controller._on_config_changed({"display": choice})
            hook = getattr(self._controller, "on_display_changed", None)
            if callable(hook):
                hook()
        except Exception:
            pass

    # The web remote's door to Display Setup (main thread; main.py checks requests with display.parse_set).
    def display_state(self) -> dict:
        return {"monitors": display.monitors_view(getattr(self, "_monitors_cache", None) or []),
                "output": self._monitor_var.get(), "presenter": self._presenter_monitor_var.get(),
                "presenter_view": bool(self._presenter_view_var.get())}

    def set_display(self, output=None, presenter=None, presenter_view=None) -> dict:
        if output is not None:
            self._monitor_var.set(output)
        if presenter is not None:
            self._presenter_monitor_var.set(presenter)
        if presenter_view is not None:
            self._presenter_view_var.set(bool(presenter_view))
        self._apply_pptx_settings()
        return self.display_state()

    def refresh_displays(self) -> dict:
        self._refresh_monitors()
        return self.display_state()

    # ------------------------------------------------------------------
    # Settings dialog
    # ------------------------------------------------------------------

    def _choose_pptx_app(self, label: str) -> None:
        """Settings → "Play PowerPoint files with" (Mac only)."""
        value = "keynote" if label == "Keynote" else "powerpoint"
        if getattr(self, "_pptx_app_var", None) is not None and self._pptx_app_var.get() != label:
            self._pptx_app_var.set(label)
        self._on_config_changed({"mac_pptx_app": value})
        player.set_pptx_app(value)

    def set_chrome_profile_path(self, path: Optional[str]) -> None:
        self._chrome_profile_path = path
        player.set_chrome_profile(path)

    def set_slides_warning_shown(self, value: bool) -> None:
        """Called by the app to restore the suppression flag from config."""
        self._slides_warning_shown = value

    def _open_settings(self) -> None:
        # Use tk.Toplevel instead of ctk.CTkToplevel — the CTk version dims the
        # parent window on grab_set() and never un-dims it (known CTk bug).
        dlg = _Window(self._root)
        dlg.title(t("Settings"))
        # Everything inside grows with the display scaling, so the window must too: at a fixed 800 px
        # the Browse… and Off buttons were outside it from 150 % up. Never larger than the screen.
        k = max(1.0, ctk.ScalingTracker.get_widget_scaling(self._root) / WIDGET_SCALING)
        w = min(int(1040 * k), self._root.winfo_screenwidth() - 40)
        h = min(int(720 * k), self._root.winfo_screenheight() - 100)
        dlg.geometry(f"{w}x{h}")
        dlg.minsize(min(w, int(940 * k)), min(h, int(520 * k)))
        dlg.resizable(False, True)
        dlg.configure(bg=COLORS["bg"])
        dlg.transient(self._root)
        dark_title_bar(dlg)
        dlg.grab_set()
        self._settings_dlg = dlg

        # 1.14.0: pages. A list of them on the left, one page on screen at a time, and one Save for all of them.
        # It was one scroll of eleven sections, about 3,100 px long, with five Apply buttons.
        shell = ctk.CTkFrame(dlg, fg_color=COLORS["bg"], corner_radius=0)
        shell.pack(fill="both", expand=True, padx=14, pady=(14, 8))
        nav = ctk.CTkFrame(shell, fg_color=COLORS["bg_card"], corner_radius=R_CARD, width=178,
                           border_width=1, border_color=COLORS["hairline"])
        nav.pack(side="left", fill="y", padx=(0, 10))
        nav.pack_propagate(False)
        host = ctk.CTkScrollableFrame(shell, fg_color=COLORS["bg_card"], corner_radius=R_CARD,
                                      border_width=1, border_color=COLORS["hairline"])
        host.pack(side="left", fill="both", expand=True)
        self._quiet_scrollbar(host, COLORS["bg_card"])
        pages: dict = {}
        page_names: dict = {}
        nav_buttons: dict = {}
        forms: list = []                                  # what Save applies: one per page that has fields

        def _show(key):
            for k, page in pages.items():
                if k != key:
                    page.pack_forget()
                elif not page.winfo_manager():
                    page.pack(fill="x", anchor="n")
            for k, button in nav_buttons.items():
                button.configure(fg_color=COLORS["bg_input"] if k == key else "transparent",
                                 text_color=COLORS["text"] if k == key else COLORS["text_dim"])
            host._parent_canvas.yview_moveto(0)

        def _page(key, name, heading=None):
            """A new page, its entry in the list, and its heading. The sections below build into `scroll`."""
            page = ctk.CTkFrame(host, fg_color="transparent")
            pages[key], page_names[key] = page, name
            button = _Button(nav, text=name, anchor="w", height=H_INPUT, corner_radius=R_CTRL,
                             fg_color="transparent", hover_color=COLORS["bg_input"],
                             text_color=COLORS["text_dim"], font=(FONT, F_BODY),
                             command=lambda: _show(key))
            button.pack(fill="x", padx=8, pady=(8 if not nav_buttons else 2, 0))
            nav_buttons[key] = button
            ctk.CTkLabel(page, text=heading or name, font=(FONT, F_HEAD, "bold"), text_color=COLORS["text"],
                         anchor="w").pack(anchor="w", padx=16, pady=(14, 8))
            return page

        def _form(key, get, apply):
            """Page *key* has fields: get() reads them, apply() saves them and says whether that worked."""
            forms.append({"page": key, "get": get, "apply": apply, "base": None})

        def _rebase(key=None):
            """The fields as they stand are what is saved (of page *key*, or of every page)."""
            for form in forms:
                if key is None or form["page"] == key:
                    form["base"] = form["get"]()

        scroll = _page("general", t("General"))

        def _sep():
            ctk.CTkFrame(scroll, fg_color=COLORS["border"], height=1).pack(
                fill="x", padx=16, pady=(10, 2))

        def _note(text):
            ctk.CTkLabel(scroll, text=text, font=(FONT, F_CAP), text_color=COLORS["text_muted"],
                         anchor="w", justify=_justify(), wraplength=520).pack(   # fits the page beside the list
                anchor="w", padx=16, pady=(2, 4))

        def _labeled(label, var, width=220, show=None):
            row = ctk.CTkFrame(scroll, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=4)
            ctk.CTkLabel(row, text=label, width=140, anchor="w",
                         font=(FONT, F_BODY), text_color=COLORS["text_dim"]).pack(side="left")
            e = ctk.CTkEntry(row, textvariable=var, width=width, show=show,
                             fg_color=COLORS["bg_input"], border_color=COLORS["border"],
                             text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL)
            e.pack(side="left", fill="x", expand=True)
            return row, e

        # ═══════════════ LANGUAGE ═══════════════
        # Named in both languages so it can be found whichever one shows. Used from the next start (main.py).
        _section_label(scroll, "LANGUAGE  ·  שפה").pack(anchor="w", padx=16, pady=(4, 6))
        lrow = ctk.CTkFrame(scroll, fg_color="transparent")
        lrow.pack(fill="x", padx=16, pady=4)
        lang_var = tk.StringVar(value=LANGUAGES.get(self._ui_config().get("language") or language(), "English"))
        lang_notes = [ctk.CTkLabel(scroll, text=txt, font=(FONT, F_BODY, "bold"), text_color=COLORS["room_control"],
                                   anchor="w") for txt in (RESTART_EN, RESTART_HE)]

        def _show_restart(code):
            """The notes show whenever the saved language isn't the one on screen (also on reopening Settings)."""
            for i, note in enumerate(lang_notes):
                if code != language():
                    note.pack(anchor="w", padx=16, after=lrow if i == 0 else lang_notes[0])
                else:
                    note.pack_forget()

        def _pick_language(name):
            code = next((c for c, n in LANGUAGES.items() if n == name), "en")
            self._on_config_changed({"language": code})
            _show_restart(code)
        _OptionMenu(lrow, variable=lang_var, values=list(LANGUAGES.values()), command=_pick_language,
                    fg_color=COLORS["bg_input"], button_color=COLORS["bg_input"],
                    button_hover_color=COLORS["border"], dropdown_fg_color=COLORS["bg_input"],
                    text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL, width=160).pack(side="left")
        _show_restart(self._ui_config().get("language") or language())
        _sep()

        # ═══════════════ CLICKER ═══════════════
        # The clicker's keys move the slide even when another program is in front (clicker.py); main.py reads
        # the setting at every key, so it takes effect at once.
        # On a Mac too since 1.16.0: there the keys are heard once SlideQueue has Accessibility (hotkey.py).
        _section_label(scroll, t("CLICKER")).pack(anchor="w", padx=16, pady=(10, 6))
        clicker_on = tk.BooleanVar(value=bool((self._ui_config().get("clicker") or {}).get("enabled", True)))
        _CheckBox(scroll, text=t("Clicker works when another program is in front"), variable=clicker_on,
                  command=lambda: self._on_config_changed({"clicker": {"enabled": bool(clicker_on.get())}}),
                  font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                  hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                  checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(2, 4))
        _note(t("While a deck is on screen, Page Up / Page Down and the left / right arrows move the slide even "
                "when another program, such as CallTime, is in front. The arrows are ignored for 10 seconds "
                "after typing."))
        if MAC and not getattr(self._controller, "clicker_ready", lambda: True)():
            _note(t("Not working yet: macOS has not allowed SlideQueue to hear keys in other programs. "
                    "Allow it in System Settings › Privacy & Security › Accessibility. "
                    "No restart is needed."))

        # ═══════════════ PDF ═══════════════
        # 1.15.0: a cut or a fade between a PDF's pages; main.py hands the length to the player at once.
        _section_label(scroll, "PDF").pack(anchor="w", padx=16, pady=(10, 6))
        prow = ctk.CTkFrame(scroll, fg_color="transparent")
        prow.pack(fill="x", padx=16, pady=4)
        ctk.CTkLabel(prow, text=t("Page change"), width=140, anchor="w",
                     font=(FONT, F_BODY), text_color=COLORS["text_dim"]).pack(side="left")
        fades = {0.0: t("Cut"), 0.3: t("Fade, 0.3 seconds"), 0.5: t("Fade, 0.5 seconds"), 1.0: t("Fade, 1 second")}
        pdf_saved = self._ui_config().get("pdf")
        pdf_saved = pdf_saved.get("fade") if isinstance(pdf_saved, dict) else None
        if isinstance(pdf_saved, bool) or not isinstance(pdf_saved, (int, float)):
            pdf_saved = 0.0
        fade_var = tk.StringVar(value=fades.get(float(pdf_saved), fades[0.0]))
        _OptionMenu(prow, variable=fade_var, values=list(fades.values()),
                    command=lambda name: self._on_config_changed(
                        {"pdf": {"fade": next((s for s, n in fades.items() if n == name), 0.0)}}),
                    fg_color=COLORS["bg_input"], button_color=COLORS["bg_input"],
                    button_hover_color=COLORS["border"], dropdown_fg_color=COLORS["bg_input"],
                    text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL, width=200).pack(side="left")
        _note(t("How a PDF goes from one page to the next on the audience screen. The presenter screen "
                "always changes at once."))

        # ═══════════════ PLAYBACK ON THIS MAC ═══════════════
        if MAC:
            _sep()
            _section_label(scroll, t("PLAYBACK ON THIS MAC")).pack(anchor="w", padx=16, pady=(10, 6))
            row = ctk.CTkFrame(scroll, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=4)
            ctk.CTkLabel(row, text=t("Play PowerPoint files with"), width=200, anchor="w",
                         font=(FONT, F_BODY), text_color=COLORS["text_dim"]).pack(side="left")
            current = (self._ui_config().get("mac_pptx_app") or "powerpoint")
            self._pptx_app_var = tk.StringVar(value="Keynote" if current == "keynote" else "PowerPoint")
            _OptionMenu(row, variable=self._pptx_app_var, values=["PowerPoint", "Keynote"],
                        command=self._choose_pptx_app,
                        fg_color=COLORS["bg_input"], button_color=COLORS["bg_input"],
                        button_hover_color=COLORS["border"], dropdown_fg_color=COLORS["bg_input"],
                        text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL,
                        width=200).pack(side="left")
            _note(t("Keynote files always play in Keynote. PowerPoint picks its own screens: for exact screens "
                    "with PowerPoint files, choose Keynote here, or make the presenter screen the main screen "
                    "in System Settings \u2192 Displays."))

        # ═══════════════ ROOM CONTROL (OnQue Room Control) ═══════════════
        scroll = _page("room", t("Room Control"), "OnQue Room Control")
        rcm = self._controller.get_room_control() or {}
        rcm_on = tk.BooleanVar(value=bool(rcm.get("enabled")))
        rcm_token = tk.StringVar(value=rcm.get("token") or "")
        _CheckBox(scroll, text=t("Room Control mode"), variable=rcm_on,
                        font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                        hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                        checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(2, 4))
        _labeled(t("Room Control token"), rcm_token)
        rcm_status_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w",
                                      text_color=COLORS["text_dim"])
        rcm_status_lbl.pack(anchor="w", padx=16, pady=(4, 0))
        # Which hall this PC is in (OnQue Room Control says): it lists and obeys only that hall's PCs.
        rcm_room_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w", justify=_justify(),
                                    wraplength=420, text_color=COLORS["text_dim"])
        rcm_room_lbl.pack(anchor="w", padx=16, pady=(2, 0))

        def _rcm_status(res=None):
            on = self._room_control_on()
            room = self._room_name()
            rcm_room_lbl.configure(text="" if not on else (
                t("Room: {room}. This PC lists and obeys only the SlideQueue PCs of that room.", room=room)
                if room else
                t("No room yet. This PC lists no other SlideQueue PC until OnQue Room Control puts it in a room.")))
            if res is not None and not res.get("ok"):
                rcm_status_lbl.configure(text=status_text(res.get("error", "failed")), text_color=COLORS["accent"])
            elif on:
                rcm_status_lbl.configure(text=t("On — OnQue Room Control can drive this PC"),
                                         text_color=COLORS["room_control"])
            else:
                rcm_status_lbl.configure(text=t("Off") if res is None else t("Off — the previous web remote "
                                         "settings are back"), text_color=COLORS["text_muted"])

        def _apply_room_control():
            res = self._controller.apply_room_control(rcm_on.get(), rcm_token.get().strip())
            now = self._controller.get_room_control() or {}
            rcm_on.set(bool(now.get("enabled")))
            if now.get("enabled"):
                rcm_token.set(now.get("token") or "")
            _rcm_status(res)
            _sync_remote_controls()
            self.refresh_room_control_badge()
            self._refresh_remote_status()
            return res is None or bool(res.get("ok"))
        _form("room", lambda: (bool(rcm_on.get()), rcm_token.get().strip()), _apply_room_control)
        rcm_port = (self._controller.get_remote_config() or {}).get("port") or 8760
        _note(t("Lets OnQue Room Control drive this PC over the network. Uses the web remote on the LAN, "
                "port {port}, with this token.", port=rcm_port))
        _rcm_status()

        # ═══════════════ BACKGROUND BETWEEN TALKS ═══════════════
        scroll = _page("background", t("Background"), t("Background between talks"))
        bg_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w", text_color=COLORS["text_dim"])
        bg_lbl.pack(anchor="w", padx=16, pady=(2, 4))

        def _bg_status(error=None):
            import holding
            info = self._controller.get_holding() if hasattr(self._controller, "get_holding") else None
            can_show = (self._controller.holding_can_show()
                        if hasattr(self._controller, "holding_can_show") else True)
            state, name = holding.page_status(info, can_show)
            if error:
                bg_lbl.configure(text=error, text_color=COLORS["accent"])
            elif state == "blocked":        # 1.14.2: say so here, the note below was easy to miss
                bg_lbl.configure(text=(name or t("Background set")) + "\n" + t(holding.BLOCKED_LINE),
                                 text_color=COLORS["accent"], justify=_justify(), wraplength=520)
            elif state == "set":
                bg_lbl.configure(text=name or t("Background set"), text_color=COLORS["text"])
            else:
                bg_lbl.configure(text=t("None: the output screen shows the desktop between talks"),
                                 text_color=COLORS["text_muted"])

        def _choose_bg():
            path = filedialog.askopenfilename(parent=dlg, title=t("Background between talks"),
                                              filetypes=[(t("Images"), "*.png *.jpg *.jpeg")])
            if path:
                res = self._controller.set_holding_from_file(path)
                _bg_status(None if res.get("ok") else res.get("error"))

        def _remove_bg():
            self._controller.clear_holding()
            _bg_status()

        bg_row = ctk.CTkFrame(scroll, fg_color="transparent")
        bg_row.pack(anchor="w", padx=16, pady=(2, 2))
        _Button(bg_row, text=t("Choose image…"), width=130, fg_color=COLORS["accent"],
                hover_color=COLORS["accent_hover"], text_color=COLORS["text"], font=(FONT, F_BODY),
                corner_radius=R_CTRL, command=_choose_bg).pack(side="left")
        _Button(bg_row, text=t("Remove"), width=90, tone="red", font=(FONT, F_BODY), corner_radius=R_CTRL,
                command=_remove_bg).pack(side="left", padx=(8, 0))
        _note(t("Shown full-screen on the output screen, stretched to fit, whenever no deck is live. OnQue Room "
              "Control can set it too. Not shown while the output is the main screen."))
        _bg_status()

        # ═══════════════ GOOGLE SLIDES (Chrome profile) ═══════════════
        scroll = _page("google", "Google Slides")
        profile_var = tk.StringVar(value=self._chrome_profile_path or "")
        prow, _ = _labeled(t("Chrome profile"), profile_var)

        def _browse_profile():
            chosen = filedialog.askdirectory(
                title=t("Select Chrome profile folder"),
                initialdir=profile_var.get() or os.path.expandvars(r"%LOCALAPPDATA%\SlideQueue"),
                parent=dlg)
            if chosen:
                profile_var.set(chosen)
        _Button(prow, text=t("Browse…"), width=84, fg_color=COLORS["bg_input"],
                      hover_color=COLORS["border"], text_color=COLORS["text"],
                      font=(FONT, F_BODY), corner_radius=R_CTRL,
                      command=_browse_profile).pack(side="left", padx=(6, 0))

        srow = ctk.CTkFrame(scroll, fg_color="transparent")
        srow.pack(fill="x", padx=16, pady=(2, 2))
        signin_status = tk.StringVar(value="")

        def _sign_in():
            path = profile_var.get().strip() or google_signin.default_profile()
            profile_var.set(path)
            self._apply_chrome_profile(path)
            _rebase("google")
            signin_status.set(t("Sign in in the Chrome window, then close that window."))
            google_signin.sign_in(path, lambda _ok, text: self._root.after(0, lambda: signin_status.set(status_text(text))))
        # Blue, like every "do this next" button: green is kept for what is on screen (1.14.0).
        _Button(srow, text=t("Sign in to Google"), width=160, tone="blue", font=(FONT, F_BODY),
                      corner_radius=R_CTRL, command=_sign_in).pack(side="left")

        def _apply_profile():
            self._apply_chrome_profile(profile_var.get().strip())
            return True
        _form("google", lambda: profile_var.get().strip(), _apply_profile)
        ctk.CTkLabel(srow, textvariable=signin_status, font=(FONT, F_BODY), text_color=COLORS["text_dim"],
                     anchor="w", justify=_justify(), wraplength=360).pack(side="left", padx=(10, 0))
        _note(t("Only for Slides decks that aren't shared with \"Anyone with the link\". Leave the folder empty to use "
              "SlideQueue's own; don't choose your everyday Chrome profile."))

        # ═══════════════ WATCH FOLDER ═══════════════
        scroll = _page("watch", t("Watch folder"))
        watch_var = tk.StringVar(value=self._controller.get_watch_folder())
        wrow, _ = _labeled(t("Folder"), watch_var)

        def _watch_status():
            watch_state_lbl.configure(
                text=(t("Watching") if self._controller.watch_enabled() else t("Off")),
                text_color=(COLORS["success"] if self._controller.watch_enabled()
                            else COLORS["text_muted"]))
            self._refresh_remote_status()

        def _browse_watch():
            chosen = filedialog.askdirectory(title=t("Select watch folder"),
                                             initialdir=watch_var.get() or None, parent=dlg)
            if chosen:
                watch_var.set(chosen)
                self._controller.set_watch_folder(chosen)
                _watch_status()
                _rebase("watch")

        def _clear_watch():
            watch_var.set("")
            self._controller.set_watch_folder("")
            _watch_status()
            _rebase("watch")

        def _apply_watch():
            """A folder typed by hand (1.14.0: typing one did nothing; only Browse set it)."""
            folder = watch_var.get().strip()
            if folder and not os.path.isdir(folder):
                watch_state_lbl.configure(text=t("Folder not found"), text_color=COLORS["accent"])
                return False
            self._controller.set_watch_folder(folder)
            _watch_status()
            return True
        _form("watch", lambda: watch_var.get().strip(), _apply_watch)
        _Button(wrow, text=t("Browse…"), width=84, fg_color=COLORS["bg_input"],
                      hover_color=COLORS["border"], text_color=COLORS["text"],
                      font=(FONT, F_BODY), corner_radius=R_CTRL,
                      command=_browse_watch).pack(side="left", padx=(6, 0))
        _Button(wrow, text=t("Off"), width=48, fg_color=COLORS["bg_input"],
                      hover_color=COLORS["border"], text_color=COLORS["text_dim"],
                      font=(FONT, F_BODY), corner_radius=R_CTRL,
                      command=_clear_watch).pack(side="left", padx=(6, 0))
        watch_state_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_CAP), anchor="w")
        watch_state_lbl.pack(anchor="w", padx=16)
        _watch_status()
        _note(t("New PowerPoint and PDF files in this folder join the queue once they have finished copying. "
                "Replacing a file that is in the queue offers a reload; deleting it marks the deck as missing. "
                "SlideQueue never removes a deck for you."))

        # ═══════════════ WEB REMOTE (HTTP) ═══════════════
        scroll = _page("remote", t("Web remote"))
        rc = self._controller.get_remote_config()
        remote_enabled = tk.BooleanVar(value=rc["enabled"])
        bind_choices = [t("This PC only"), t("Any device on the network")]
        remote_bind = tk.StringVar(value=bind_choices[1] if rc["host"] == "0.0.0.0" else bind_choices[0])
        remote_port = tk.StringVar(value=str(rc["port"]))
        remote_token = tk.StringVar(value=rc["token"])

        # While Room Control mode is on it owns these settings: shown, but locked.
        remote_rc_note = ctk.CTkLabel(scroll, text=t("Set by Room Control mode"), font=(FONT, F_CAP, "bold"),
                                      text_color=COLORS["room_control"], anchor="w")
        remote_cb = _CheckBox(scroll, text=t("Enable web remote"), variable=remote_enabled,
                                    font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                                    hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                                    checkmark_color=COLORS["text"], corner_radius=R_CTRL)
        remote_cb.pack(anchor="w", padx=16, pady=(2, 4))
        brow = ctk.CTkFrame(scroll, fg_color="transparent"); brow.pack(fill="x", padx=16, pady=4)
        ctk.CTkLabel(brow, text=t("Who can connect"), width=140, anchor="w", font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"]).pack(side="left")
        remote_bind_menu = _OptionMenu(brow, variable=remote_bind, values=bind_choices,
                                             fg_color=COLORS["bg_input"], button_color=COLORS["bg_input"],
                                             button_hover_color=COLORS["border"],
                                             dropdown_fg_color=COLORS["bg_input"],
                                             text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL)
        remote_bind_menu.pack(side="left")
        _, remote_port_entry = _labeled(t("Port"), remote_port, width=100)
        _, remote_token_entry = _labeled(t("Shared token"), remote_token)
        remote_status_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w",
                                         text_color=COLORS["text_dim"])
        remote_status_lbl.pack(anchor="w", padx=16, pady=(4, 0))

        def _apply_remote():
            host = "0.0.0.0" if remote_bind.get() == bind_choices[1] else "127.0.0.1"
            try:
                port = int(remote_port.get())
            except ValueError:
                port = rc["port"]; remote_port.set(str(port))
            res = self._controller.apply_remote_config(
                remote_enabled.get(), host, port, remote_token.get().strip())
            if res.get("ok"):
                if remote_enabled.get():
                    remote_status_lbl.configure(text=t("Running — open {url}", url=self._controller.remote_url()),
                                                text_color=COLORS["success"])
                else:
                    remote_status_lbl.configure(text=t("Stopped"), text_color=COLORS["text_muted"])
            else:
                remote_status_lbl.configure(text=status_text(res.get("error", "failed")), text_color=COLORS["accent"])
            self._refresh_remote_status()
            return bool(res.get("ok"))
        _form("remote", lambda: (bool(remote_enabled.get()), remote_bind.get(), remote_port.get().strip(),
                                 remote_token.get().strip()), _apply_remote)

        def _sync_remote_controls():
            """Show the remote settings as they are now; lock them while Room Control mode is on."""
            on = self._room_control_on()
            cur = self._controller.get_remote_config() or {}
            remote_enabled.set(bool(cur.get("enabled")))
            remote_bind.set(bind_choices[1] if cur.get("host") == "0.0.0.0" else bind_choices[0])
            remote_port.set(str(cur.get("port", 8760)))
            remote_token.set(cur.get("token") or "")
            for w in (remote_cb, remote_bind_menu, remote_port_entry, remote_token_entry):
                try:
                    w.configure(state="disabled" if on else "normal")
                except Exception:
                    pass
            if on:
                if not remote_rc_note.winfo_manager():
                    remote_rc_note.pack(anchor="w", padx=16, pady=(0, 2), before=remote_cb)
            else:
                remote_rc_note.pack_forget()
            mc_now = self._controller.get_machines_config() or {}
            if "find" in mc_now:
                m_find.set(bool(mc_now["find"]))              # Room Control turns discovery on
        _note(t("The web remote needs nothing installed on the device that controls: only a browser at the "
                "address above. Without a token, anyone who can reach this PC on the network can control "
                "SlideQueue. Keep it on “This PC only” when the operator sits at this PC; for other devices, "
                "choose “Any device on the network” and set a shared token."))

        # ═══════════════ MACHINES (other SlideQueues) ═══════════════
        scroll = _page("machines", t("Machines"), t("Machines: the other SlideQueues"))
        mc = self._controller.get_machines_config()
        m_name = tk.StringVar(value=mc["name"])
        m_find = tk.BooleanVar(value=mc["find"])
        m_token = tk.StringVar(value=mc["token"])
        _labeled(t("This PC's name"), m_name)
        _note(t("Blank uses the computer name ({name}).", name=socket.gethostname()))
        _CheckBox(scroll, text=t("Find other SlideQueues on the network"), variable=m_find,
                        font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                        hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                        checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(4, 4))
        _labeled(t("Token for the others"), m_token)
        # Work alone (1.16.0): the same switch as in the Machines card, here for when no machine is listed.
        # It acts at once, not with Save.
        _CheckBox(scroll, text=t("Work alone"), variable=self._alone_var, command=self._toggle_alone,
                  font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                  hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                  checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(4, 0))
        _note(t("Other machines can't control this one, and it doesn't control them. For a main and a backup "
                "that must each be able to carry the show. Its own window, clicker, web remote and Companion "
                "go on working."))
        arow = ctk.CTkFrame(scroll, fg_color="transparent"); arow.pack(fill="x", padx=16, pady=4)
        ctk.CTkLabel(arow, text=t("Add by address"), width=140, anchor="nw", font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"]).pack(side="left", anchor="n")
        m_added = ctk.CTkTextbox(arow, height=64, fg_color=COLORS["bg_input"], border_color=COLORS["border"],
                                 border_width=2, text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL)
        m_added.pack(side="left", fill="x", expand=True)
        m_added.insert("1.0", "\n".join(mc["added"]))
        m_status_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w", text_color=COLORS["text_dim"])
        m_status_lbl.pack(anchor="w", padx=16, pady=(4, 0))

        def _apply_machines():
            lines = [ln.strip() for ln in m_added.get("1.0", "end").splitlines() if ln.strip()]
            res = self._controller.apply_machines_config(m_name.get(), m_find.get(), m_token.get().strip(), lines)
            if res.get("ok"):
                m_status_lbl.configure(text=t("Saved — this PC shows as “{name}”", name=self._controller.identity()['name']),
                                       text_color=COLORS["success"])
            else:
                m_status_lbl.configure(text=status_text(res.get("error", "failed")), text_color=COLORS["accent"])
            return bool(res.get("ok"))
        _form("machines", lambda: (m_name.get(), bool(m_find.get()), m_token.get().strip(),
                                   m_added.get("1.0", "end").strip()), _apply_machines)
        _note(t("Each SlideQueue whose web remote is on LAN announces itself, so the others list it under "
              "Machines (here and in the web remote). Add one by address (one per line, e.g. 192.168.1.20 or "
              "stage-left:8760) where the network blocks that. If the others use a token, enter it above; "
              "blank uses this PC's own shared token."))

        def _new_machine_id():
            from tkinter import messagebox
            if not messagebox.askyesno(
                    t("New machine ID"),
                    t("Give this PC a new machine ID?\n\nUse this on a PC cloned from another one (both report the "
                      "same ID). OnQue Room Control and the other SlideQueues will see it as a new PC."),
                    parent=dlg):
                return
            res = self._controller.new_machine_id()
            if res.get("ok"):
                m_status_lbl.configure(text=t("New machine ID: {id}…", id=res['id'][:8]), text_color=COLORS["success"])
            else:
                m_status_lbl.configure(text=status_text(res.get("error", "failed")), text_color=COLORS["accent"])
        _Button(scroll, text=t("New machine ID"), width=140, fg_color=COLORS["bg_input"],
                      hover_color=COLORS["border"], text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL,
                      command=_new_machine_id).pack(anchor="w", padx=16, pady=(6, 2))
        _note(t("Only for a PC cloned from another one's disk image: both then report the same machine ID."))
        _sync_remote_controls()                 # lock the web remote section if Room Control is on

        # ═══════════════ OSC (Companion / QLab) ═══════════════
        scroll = _page("osc", "OSC", "OSC  (Companion / QLab)")
        oc = self._controller.get_osc_config()
        osc_enabled = tk.BooleanVar(value=oc["enabled"])
        osc_bind = tk.StringVar(value=bind_choices[1] if oc["host"] == "0.0.0.0" else bind_choices[0])
        osc_port = tk.StringVar(value=str(oc["port"]))
        _CheckBox(scroll, text=t("Enable OSC (UDP)"), variable=osc_enabled,
                        font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                        hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                        checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(2, 4))
        orow = ctk.CTkFrame(scroll, fg_color="transparent"); orow.pack(fill="x", padx=16, pady=4)
        ctk.CTkLabel(orow, text=t("Who can connect"), width=140, anchor="w", font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"]).pack(side="left")
        _OptionMenu(orow, variable=osc_bind, values=bind_choices,
                          fg_color=COLORS["bg_input"], button_color=COLORS["bg_input"],
                          button_hover_color=COLORS["border"], dropdown_fg_color=COLORS["bg_input"],
                          text_color=COLORS["text"], font=(FONT, F_BODY), corner_radius=R_CTRL).pack(side="left")
        _labeled(t("Port"), osc_port, width=100)
        osc_status_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w",
                                      text_color=COLORS["text_dim"])
        osc_status_lbl.pack(anchor="w", padx=16, pady=(4, 0))

        def _apply_osc():
            host = "0.0.0.0" if osc_bind.get() == bind_choices[1] else "127.0.0.1"
            try:
                port = int(osc_port.get())
            except ValueError:
                port = oc["port"]; osc_port.set(str(port))
            res = self._controller.apply_osc_config(osc_enabled.get(), host, port)
            if res.get("ok"):
                osc_status_lbl.configure(
                    text=(t("Listening") if osc_enabled.get() else t("Stopped")),
                    text_color=(COLORS["success"] if osc_enabled.get() else COLORS["text_muted"]))
            else:
                osc_status_lbl.configure(text=status_text(res.get("error", "failed")), text_color=COLORS["accent"])
            self._refresh_remote_status()
            return bool(res.get("ok"))
        _form("osc", lambda: (bool(osc_enabled.get()), osc_bind.get(), osc_port.get().strip()), _apply_osc)
        _note(t("Addresses: /slidequeue/arm <n>, /slidequeue/disarm, /slidequeue/next, "
                "/slidequeue/prev, /slidequeue/goto <n>, /slidequeue/queue/next. Deck numbers start at 1. "
                "A command is refused in the same cases as in this window, for example while a deck is loading."))

        # ═══════════════ NDI OUTPUT ═══════════════
        # On Windows the capture is DXGI and WASAPI; on a Mac (1.16.0) ScreenCaptureKit, which needs the
        # Screen Recording permission (ndi_mac.py). The page says what this system needs.
        scroll = _page("ndi", t("NDI output"))
        ndi_ok, ndi_err = self._controller.ndi_available()
        nc = self._controller.get_ndi_config()
        ndi_enabled = tk.BooleanVar(value=bool(nc.get("enabled")))
        ndi_presenter = tk.BooleanVar(value=bool(nc.get("presenter")))

        for _text, _var in ((t("Enable NDI output"), ndi_enabled),
                            (t("Also send the presenter screen (“SlideQueue Presenter View”)"), ndi_presenter)):
            _CheckBox(scroll, text=_text, variable=_var,
                      font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                      hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                      checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(2, 4))

        # 1.10.2: no screen to pick here. NDI sends the output screen of Display Setup, and follows it.
        ndi_sends_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w", text_color=COLORS["text_dim"])
        ndi_sends_lbl.pack(anchor="w", padx=16, pady=(2, 0))

        def _ndi_sends():
            try:
                sends = self._controller.ndi_sends() or {}
            except Exception:                             # noqa: BLE001
                sends = {}
            ndi_sends_lbl.configure(text=t("NDI sends the output screen: {screen}",
                                           screen=sends.get("audience") or "–"))
        _ndi_sends()

        ndi_status_lbl = ctk.CTkLabel(scroll, text="", font=(FONT, F_BODY), anchor="w",
                                      text_color=COLORS["text_dim"])
        ndi_status_lbl.pack(anchor="w", padx=16, pady=(4, 0))

        def _apply_ndi():
            res = self._controller.apply_ndi_config(ndi_enabled.get(), ndi_presenter.get()) or {}
            _ndi_sends()
            if res.get("ok"):
                ndi_status_lbl.configure(
                    text=(t("Streaming — appears in NDI as “SlideQueue Audience / Presenter View”")
                          if ndi_enabled.get() else t("Stopped")),
                    text_color=(COLORS["success"] if ndi_enabled.get() else COLORS["text_muted"]))
            else:
                ndi_status_lbl.configure(text=status_text(res.get("error", "failed")), text_color=COLORS["accent"],
                                         justify=_justify(), wraplength=520)
            return bool(res.get("ok"))
        _form("ndi", lambda: (bool(ndi_enabled.get()), bool(ndi_presenter.get())), _apply_ndi)
        import ndi_output
        ndi_texts = ndi_output.runtime_texts()                   # a PC's or a Mac's
        if not ndi_ok and ndi_err == ndi_output.NO_RUNTIME:      # 1.14.2: the runtime is not part of SlideQueue
            ndi_status_lbl.configure(text=t(ndi_texts["missing"], url=ndi_texts["url"]),
                                     text_color=COLORS["accent"], justify=_justify(), wraplength=520)
            _Button(scroll, text=t("Get the NDI runtime"), width=200, fg_color=COLORS["bg_input"],
                    hover_color=COLORS["border"], text_color=COLORS["text"], font=(FONT, F_BODY),
                    corner_radius=R_CTRL,
                    command=lambda: webbrowser.open(ndi_texts["url"])).pack(anchor="w", padx=16, pady=(6, 2))
        elif not ndi_ok:
            ndi_status_lbl.configure(text=t("NDI unavailable: {error}", error=ndi_err), text_color=COLORS["accent"])
        _note(t(ndi_texts["note"]))
        if MAC:
            # A Mac lets a program read the screen only with Screen Recording. Said here before NDI is
            # switched on; macOS itself is asked only when it is (ndi_output.NDIOutput.start).
            import mac_permissions
            import ndi_mac
            recording = ndi_mac.screen_recording_allowed()
            ctk.CTkLabel(scroll, text=(t("Screen Recording: allowed") if recording else
                                       t("Screen Recording: not allowed yet. macOS asks when NDI is switched on.")),
                         font=(FONT, F_BODY), anchor="w", justify=_justify(), wraplength=520,
                         text_color=COLORS["success"] if recording else COLORS["amber"]).pack(
                anchor="w", padx=16, pady=(6, 2))
            if not recording:
                _Button(scroll, text=t("Screen Recording settings"), width=220, fg_color=COLORS["bg_input"],
                        hover_color=COLORS["border"], text_color=COLORS["text"], font=(FONT, F_BODY),
                        corner_radius=R_CTRL,
                        command=lambda: mac_permissions.open_settings("screen_recording")).pack(
                    anchor="w", padx=16, pady=(2, 4))
                _note(t(ndi_mac.NEEDS_SCREEN_RECORDING))
            _note(t(ndi_mac.MONTHLY_NOTE))
            _note(t("Sends the screen the presentations play on as the NDI source “SlideQueue Audience”, with the "
                    "system audio. It follows Display Setup: change the output screen there and NDI goes with it. "
                    "NDI adds this Mac’s name automatically. Sending never interrupts playback; if the screen drops "
                    "out, the NDI mark in the main window turns red and SlideQueue tries again. Receive it in NDI "
                    "Video Monitor or OBS on the same network."))
        else:
            _note(t("Sends the screen the presentations play on as the NDI source “SlideQueue Audience”, with the "
                    "system audio. It follows Display Setup: change the output screen there and NDI goes with it. "
                    "NDI adds this PC’s name automatically. Sending never interrupts playback; if the screen drops "
                    "out, the NDI mark in the main window turns red and SlideQueue tries again. Receive it in NDI "
                    "Studio Monitor or OBS on the same network."))

        # ═══════════════ PERMISSIONS (Mac) ═══════════════
        # 1.16.0, the owner's rule: a feature that needs a macOS permission is there and asks for it; here
        # SlideQueue says what each permission gives it and what does not work without it (mac_permissions.py).
        if MAC:
            import mac_permissions
            scroll = _page("permissions", t(mac_permissions.PAGE))
            _note(t(mac_permissions.INTRO))
            perm_states = mac_permissions.states()
            for perm in mac_permissions.PERMISSIONS:
                state = perm_states.get(perm["key"], "")
                _sep()
                head = ctk.CTkFrame(scroll, fg_color="transparent")
                head.pack(fill="x", padx=16, pady=(6, 0))
                ctk.CTkLabel(head, text=perm["name"], font=(FONT, F_BODY, "bold"), text_color=COLORS["text"],
                             anchor="w").pack(side="left")
                ctk.CTkLabel(head, text=t(mac_permissions.STATE_TEXT[state]), font=(FONT, F_CAP),
                             text_color={"given": COLORS["success"], "not given": COLORS["amber"]}.get(
                                 state, COLORS["text_muted"]), anchor="w").pack(side="left", padx=(12, 0))
                _note(t(perm["access"]))
                _note(t(mac_permissions.USES, what=t(perm["uses"])))
                _note(t(mac_permissions.WITHOUT, what=t(perm["without"])))
                label, call = mac_permissions.button(perm["key"], state)     # "Ask macOS" or its page
                _Button(scroll, text=t(label), width=200, height=H_INPUT,
                        fg_color=COLORS["bg_input"], hover_color=COLORS["border"], text_color=COLORS["text"],
                        font=(FONT, F_BODY), corner_radius=R_CTRL,
                        command=lambda key=perm["key"], call=call: call(key)).pack(
                    anchor="w", padx=16, pady=(2, 6))
            _sep()
            _note(t(mac_permissions.RESTART_NOTE))

        # ═══════════════ STARTUP (on the General page) ═══════════════
        scroll = pages["general"]
        _sep()
        _section_label(scroll, t("STARTUP")).pack(anchor="w", padx=16, pady=(10, 6))
        login_var = tk.BooleanVar(value=self._controller.get_run_at_login())

        def _apply_login():
            self._controller.set_run_at_login(login_var.get())
        _CheckBox(scroll, text=(t("Start SlideQueue at Mac login (window hidden)") if MAC
                                else t("Start SlideQueue at Windows login (minimised to tray)")),
                        variable=login_var, command=_apply_login,
                        font=(FONT, F_BODY), text_color=COLORS["text"], fg_color=COLORS["accent"],
                        hover_color=COLORS["accent_hover"], border_color=COLORS["border"],
                        checkmark_color=COLORS["text"], corner_radius=R_CTRL).pack(anchor="w", padx=16, pady=(2, 4))
        if MAC:
            tray_txt = t("On a Mac, SlideQueue lives in the Dock: closing this window hides it and keeps serving "
                         "the web remote. Click the Dock icon to show it again; quit from the SlideQueue menu.")
        else:
            tray_txt = (t("SlideQueue lives in the system tray: closing this window hides it there and "
                          "keeps serving the web remote. Right-click the tray icon to open the remote, "
                          "show the window, or quit.")
                        if self._controller.tray_available() else
                        t("The tray icon is not available on this PC, so closing the window quits SlideQueue."))
        _note(tray_txt)

        # ═══════════════ REMINDERS (on the Google Slides page) ═══════════════
        scroll = pages["google"]
        _sep()
        _section_label(scroll, t("REMINDERS")).pack(anchor="w", padx=16, pady=(10, 6))
        reminder_row = ctk.CTkFrame(scroll, fg_color="transparent")
        reminder_row.pack(fill="x", padx=16, pady=(0, 12))
        self._reset_reminder_label = ctk.CTkLabel(reminder_row, text="", font=(FONT, F_CAP),
                                                  text_color=COLORS["success"], anchor="w")
        self._reset_reminder_label.pack(side="right", padx=(8, 0))

        def _reset_reminder():
            self._slides_warning_shown = False
            if self._on_config_changed:
                self._on_config_changed({"slides_warning_shown": False})
            self._reset_reminder_label.configure(text=t("Reminder reset"))
        _Button(reminder_row, text=t("Reset Google Slides reminder"), width=220,
                      fg_color=COLORS["bg_input"], hover_color=COLORS["border"],
                      text_color=COLORS["text_dim"], font=(FONT, F_BODY), corner_radius=R_CTRL,
                      command=_reset_reminder).pack(side="left")

        # ═══════════════ ABOUT ═══════════════
        scroll = _page("about", t("About"), "SlideQueue")
        ctk.CTkLabel(scroll, text=version_line(__version__, BUILD),
                     font=(FONT, F_CTRL),
                     text_color=COLORS["text"], anchor="w").pack(anchor="w", padx=16, pady=(0, 2))
        ctk.CTkLabel(scroll, text=t("The presentation playlist for live events."), font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"], anchor="w").pack(anchor="w", padx=16, pady=(0, 10))
        ctk.CTkLabel(scroll, text=t("© {year} {publisher}", year=COPYRIGHT_YEAR, publisher=PUBLISHER),
                     font=(FONT, F_BODY), text_color=COLORS["text_dim"], anchor="w").pack(anchor="w", padx=16)
        site = ctk.CTkLabel(scroll, text=WEBSITE.split("//")[-1], font=(FONT, F_BODY, "bold"),
                            text_color=COLORS["blue"], anchor="w", cursor="hand2")
        site.pack(anchor="w", padx=16, pady=(0, 12))
        site.bind("<Button-1>", lambda _e: webbrowser.open(WEBSITE))
        # 1.16.0: where to ask for something, and how to support the tools. Opened on a click, nothing before.
        asking = ctk.CTkFrame(scroll, fg_color="transparent")
        asking.pack(anchor="w", padx=16, pady=(0, 12))
        _Button(asking, text=t("Request a feature or report a problem"), width=300, height=H_INPUT,
                fg_color=COLORS["bg_input"], hover_color=COLORS["border"], text_color=COLORS["text"],
                font=(FONT, F_BODY), corner_radius=R_CTRL,
                command=lambda: webbrowser.open(ISSUES_URL)).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(asking, text=SUPPORT_EMAIL, font=(FONT, F_BODY), text_color=COLORS["text_dim"],
                     anchor="w").pack(side="left")
        ctk.CTkLabel(scroll, text=t("Free to use. If it saved your show, help me build the next one."),
                     font=(FONT, F_BODY), text_color=COLORS["text_dim"], anchor="w",
                     justify="left").pack(anchor="w", padx=16, pady=(0, 6))
        _Button(scroll, text=t("Support these tools"), width=190, height=H_INPUT, fg_color=COLORS["accent"],
                font=(FONT, F_BODY), corner_radius=R_CTRL,
                command=lambda: webbrowser.open(SUPPORT_URL)).pack(anchor="w", padx=16, pady=(0, 12))
        papers = ctk.CTkFrame(scroll, fg_color="transparent")
        papers.pack(anchor="w", padx=16, pady=(0, 12))
        # Shown when the file ships with the app: the licence, and the open-source components' notices.
        for label, filename in ((t("Licence"), "LICENSE.txt"), (t("Open-source notices"), "open_source_notices.txt")):
            path = _files_path(filename)
            if os.path.isfile(path):
                _Button(papers, text=label, width=170, height=H_INPUT, fg_color=COLORS["bg_input"],
                        hover_color=COLORS["border"], text_color=COLORS["text"], font=(FONT, F_BODY),
                        corner_radius=R_CTRL, command=lambda _p=path: _open_file(_p)).pack(side="left", padx=(0, 8))

        # ═══════════════ dialog buttons ═══════════════
        btns = ctk.CTkFrame(dlg, fg_color=COLORS["bg"])
        btns.pack(fill="x", padx=14, pady=(0, 12))
        save_note = ctk.CTkLabel(btns, text="", font=(FONT, F_BODY), text_color=COLORS["text_dim"], anchor="e")

        def _unsaved() -> list:
            return [form for form in forms if form["get"]() != form["base"]]

        def _save() -> bool:
            """Apply the pages whose fields changed; the others are left alone. False if one did not take."""
            changed = _unsaved()
            wanted = {id(form): form["get"]() for form in changed}
            failed, moved = [], []
            for form in changed:
                # Saving one page can take another page's fields over (Room Control sets the web remote's and
                # the machines'). Such a page is not applied with fields its user did not choose: it is shown.
                if form["get"]() != wanted[id(form)]:
                    moved.append(form)
                    continue
                try:
                    ok = form["apply"]()
                except Exception as exc:                  # noqa: BLE001
                    print(f"[settings] {form['page']}: {exc}")
                    ok = False
                if ok:
                    form.pop("failed", None)
                else:
                    failed.append(form)
                    form["failed"] = wanted[id(form)]
            for form in forms:
                if form not in failed:                    # a page that did not take stays "changed": Save tries again
                    form["base"] = form["get"]()
            if failed:
                # "Could not apply", not "not saved": a service's new settings can be stored, and the service
                # stopped, before its start fails (a port in use).
                _show(failed[0]["page"])
                save_note.configure(text=t("Could not apply: see {page}", page=page_names[failed[0]["page"]]),
                                    text_color=COLORS["accent"])
            elif moved:
                _show(moved[0]["page"])
                save_note.configure(text=t("Saved. {page} was changed by another page: check it",
                                           page=page_names[moved[0]["page"]]), text_color=COLORS["amber"])
            elif changed:
                save_note.configure(text=t("Saved"), text_color=COLORS["success"])
            else:
                save_note.configure(text=t("Nothing to save"), text_color=COLORS["text_muted"])
            return not failed

        def _close():
            from tkinter import messagebox
            pending = _unsaved()
            fresh = [form for form in pending if form.get("failed") != form["get"]()]
            if fresh:
                answer = messagebox.askyesnocancel(t("Settings"), t("Save the changes before closing?"), parent=dlg)
                if answer is None or (answer and not _save()):
                    return
            elif pending:                                 # only pages whose saving already failed
                names = ", ".join(page_names[form["page"]] for form in pending)
                if not messagebox.askokcancel(
                        t("Settings"), t("{page} could not be applied, and may be switched off until it is. "
                                         "Close anyway?", page=names), parent=dlg):
                    return
            dlg.destroy()

        _Button(btns, text=t("Save"), width=110, height=H_INPUT, tone="blue", font=(FONT, F_BODY, "bold"),
                corner_radius=R_CTRL, command=_save).pack(side="right")
        _Button(btns, text=t("Close"), width=90, height=H_INPUT, fg_color=COLORS["bg_input"],
                hover_color=COLORS["border"], text_color=COLORS["text"],
                font=(FONT, F_BODY), corner_radius=R_CTRL, command=_close).pack(side="right", padx=(0, 8))
        save_note.pack(side="right", padx=(0, 12))
        dlg.protocol("WM_DELETE_WINDOW", _close)

        _rebase()
        _show("general")
        # For the tests, and for anything that opens Settings on a page.
        dlg.settings = {"pages": pages, "show": _show, "save": _save, "close": _close,
                        "note": lambda: save_note.cget("text"),
                        "vars": {"osc_port": osc_port, "osc_enabled": osc_enabled, "remote_port": remote_port,
                                 "room_on": rcm_on, "room_token": rcm_token, "machines_find": m_find,
                                 "watch_folder": watch_var, "profile": profile_var}}
        dlg.settings["vars"]["ndi_enabled"] = ndi_enabled

    def prompt_room_control(self) -> None:
        """The one-time question (main.py asks at launch until it is answered): will OnQue Room
        Control drive this PC? "Turn on" needs the event's token; "Not now" records the answer.
        Closing the window answers nothing, so it is asked again at the next launch."""
        ctl = self._controller
        dlg = _Window(self._root)
        dlg.title("OnQue Room Control")
        dlg.resizable(False, False)
        dlg.configure(bg=COLORS["bg_card"])
        dlg.transient(self._root)
        dark_title_bar(dlg)

        def _center():
            dlg.update_idletasks()
            rw, rh = self._root.winfo_width(), self._root.winfo_height()
            rx, ry = self._root.winfo_rootx(), self._root.winfo_rooty()
            dw, dh = dlg.winfo_width(), dlg.winfo_height()
            dlg.geometry(f"+{rx + max((rw - dw) // 2, 0)}+{ry + max((rh - dh) // 2, 0)}")
        dlg.after(10, _center)

        outer = ctk.CTkFrame(dlg, fg_color=COLORS["bg_card"], corner_radius=0)
        outer.pack(fill="both", expand=True, padx=24, pady=20)
        ctk.CTkLabel(outer, text=t("Will OnQue Room Control drive this PC from the network?"),
                     font=(FONT, F_HEAD, "bold"), text_color=COLORS["text"], anchor="w",
                     justify=_justify(), wraplength=560).pack(anchor="w", pady=(0, 8))
        port = (ctl.get_remote_config() or {}).get("port") or 8760
        ctk.CTkLabel(outer, text=t("Turn on puts the web remote on the LAN (port {port}) with the token "
                                   "shown in OnQue Room Control, and lets it find this PC. You can change "
                                   "this later in Settings › Room Control.", port=port),
                     font=(FONT, F_BODY), text_color=COLORS["text_dim"], anchor="w", justify=_justify(),
                     wraplength=560).pack(anchor="w", pady=(0, 12))
        row = ctk.CTkFrame(outer, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text=t("Room Control token"), width=140, anchor="w", font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"]).pack(side="left")
        token = tk.StringVar(value="")
        entry = ctk.CTkEntry(row, textvariable=token, width=220, fg_color=COLORS["bg_input"],
                             border_color=COLORS["border"], text_color=COLORS["text"],
                             font=(FONT, F_CTRL), corner_radius=R_CTRL)
        entry.pack(side="left", fill="x", expand=True)
        err = ctk.CTkLabel(outer, text="", font=(FONT, F_CAP), text_color=COLORS["accent"], anchor="w")
        err.pack(anchor="w", pady=(4, 0))
        btns = ctk.CTkFrame(outer, fg_color="transparent")
        btns.pack(fill="x", pady=(8, 0))

        def _close():
            self.refresh_room_control_badge()
            self._refresh_remote_status()
            try:
                dlg.grab_release()
            except tk.TclError:
                pass
            dlg.destroy()

        def _turn_on():
            res = ctl.apply_room_control(True, token.get().strip())
            if (ctl.get_room_control() or {}).get("enabled"):
                if not res.get("ok"):               # on, but the remote did not start (port in use…)
                    self.set_status(status_text(f"Room Control: {res.get('error', 'failed')}"))
                _close()
            else:                                   # refused (blank token): nothing changed
                err.configure(text=status_text(res.get("error", "failed")))
                entry.focus_set()

        def _not_now():
            ctl.mark_room_control_asked()
            _close()

        _Button(btns, text=t("Turn on"), width=110, fg_color=COLORS["accent"],
                      hover_color=COLORS["accent_hover"], text_color=COLORS["text"],
                      font=(FONT, F_BODY, "bold"), corner_radius=R_CTRL, command=_turn_on).pack(side="right")
        _Button(btns, text=t("Not now"), width=100, fg_color=COLORS["bg_input"],
                      hover_color=COLORS["border"], text_color=COLORS["text_dim"],
                      font=(FONT, F_BODY), corner_radius=R_CTRL, command=_not_now).pack(side="right", padx=(0, 8))
        entry.bind("<Return>", lambda _e: _turn_on())
        dlg.grab_set()
        entry.focus_set()

    def _apply_chrome_profile(self, path: Optional[str]) -> None:
        self._chrome_profile_path = path or None
        player.set_chrome_profile(self._chrome_profile_path)
        if self._on_config_changed:
            self._on_config_changed({"chrome_profile_path": self._chrome_profile_path})

    # ------------------------------------------------------------------
    # Add-to-Playlist section
    # ------------------------------------------------------------------

    def _build_add_section(self, parent) -> None:
        outer, _label, body = self._make_section(parent, "add", t("ADD TO PLAYLIST"))
        outer.pack(fill="x", pady=(10, 0))

        # Two ways to add, each unmistakable: a link box here, a place to drop (or choose) files below.
        ctk.CTkLabel(body, text=t("Paste a link to Google Slides or any web page"),
                     font=(FONT, F_CAP), text_color=COLORS["text_dim"],
                     anchor="w").pack(anchor="w", padx=16, pady=(2, 4))

        url_row = ctk.CTkFrame(body, fg_color="transparent")
        url_row.pack(fill="x", padx=16, pady=(0, 12))

        ctk.CTkLabel(url_row, text="", image=icons.ctk("link", COLORS["text_dim"], 16),
                     width=22).pack(side="left", padx=(0, 6))

        self._url_var = tk.StringVar()
        url_entry = ctk.CTkEntry(
            url_row,
            textvariable=self._url_var,
            placeholder_text="https://",
            fg_color=COLORS["bg_input"],
            border_color=COLORS["border"],
            border_width=1,
            text_color=COLORS["text"],
            placeholder_text_color=COLORS["text_muted"],
            font=(FONT, F_BODY),
            height=H_INPUT,
            corner_radius=R_CTRL,
        )
        url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        url_entry.bind("<Return>", lambda _e: self._add_url())

        _Button(
            url_row,
            text=t("Add link"),
            width=96, height=H_INPUT,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            font=(FONT, F_BODY, "bold"),
            corner_radius=R_CTRL,
            command=self._add_url,
        ).pack(side="left")

        # Drop zone: drop files on it, or click it to choose them.
        self._dz_frame = ctk.CTkFrame(
            body,
            fg_color=COLORS["bg_row"],
            corner_radius=R_CARD,
            border_width=1,
            border_color=COLORS["border"],
            height=92,
            cursor="hand2",
        )
        self._dz_frame.pack(fill="x", padx=16, pady=(0, 12))
        self._dz_frame.pack_propagate(False)

        dz_inner = ctk.CTkFrame(self._dz_frame, fg_color="transparent", cursor="hand2")
        dz_inner.place(relx=0.5, rely=0.5, anchor="center")
        self._dz_icon = ctk.CTkLabel(dz_inner, text="", image=icons.ctk("drop", COLORS["text_dim"], 22),
                                     cursor="hand2")
        self._dz_icon.pack(side="left", padx=(0, 12))
        dz_text = ctk.CTkFrame(dz_inner, fg_color="transparent", cursor="hand2")
        dz_text.pack(side="left")
        self._dz_label = ctk.CTkLabel(dz_text, text=(t("Drop PowerPoint, Keynote or PDF files here") if MAC
                                            else t("Drop PowerPoint or PDF files here")), height=18,
                                      font=(FONT, F_BODY, "bold"), text_color=COLORS["text_dim"], anchor="w",
                                      cursor="hand2")
        self._dz_label.pack(anchor="w")
        dz_hint = ctk.CTkLabel(dz_text, text=t("or click to choose files"), height=16, font=(FONT, F_CAP),
                               text_color=COLORS["text_muted"], anchor="w", cursor="hand2")
        dz_hint.pack(anchor="w")

        for w in (self._dz_frame, dz_inner, self._dz_icon, dz_text, self._dz_label, dz_hint):
            w.bind("<Button-1>", self._browse_files, add="+")
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>",      self._handle_drop)
            w.dnd_bind("<<DragEnter>>", self._dz_enter)
            w.dnd_bind("<<DragLeave>>", self._dz_leave)

    def _dz_enter(self, _e) -> None:
        self._dz_frame.configure(fg_color=TONES["blue"][0], border_color=COLORS["blue"])
        self._dz_label.configure(text_color=COLORS["text"])

    def _dz_leave(self, _e) -> None:
        self._dz_frame.configure(fg_color=COLORS["bg_row"], border_color=COLORS["border"])
        self._dz_label.configure(text_color=COLORS["text_dim"])

    # ------------------------------------------------------------------
    # Playlist section
    # ------------------------------------------------------------------

    def _build_playlist_section(self, parent) -> None:
        outer = ctk.CTkFrame(parent, fg_color=COLORS["bg_card"], corner_radius=R_CARD,
                             border_width=1, border_color=COLORS["hairline"])
        outer.pack(fill="both", expand=True)

        hdr_row = ctk.CTkFrame(outer, fg_color="transparent")
        hdr_row.pack(fill="x", padx=16, pady=(10, 6))

        self._playlist_section_label = ctk.CTkLabel(
            hdr_row,
            text=t("PLAYLIST"),
            font=(FONT, F_BODY, "bold"),
            text_color=COLORS["text_dim"],
            anchor="w",
        )
        self._playlist_section_label.pack(side="left")

        self._scroll = ctk.CTkScrollableFrame(
            outer,
            fg_color=COLORS["bg_card"],
            scrollbar_button_color=COLORS["border"],
            scrollbar_button_hover_color=COLORS["blue"],
            corner_radius=0,
        )
        self._scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._quiet_scrollbar(self._scroll, COLORS["bg_card"])

        self._scroll.drop_target_register(DND_FILES)
        self._scroll.dnd_bind("<<Drop>>", self._handle_drop)

    # ------------------------------------------------------------------
    # Footer
    # ------------------------------------------------------------------

    def _build_footer(self) -> None:
        footer = ctk.CTkFrame(self._root, fg_color=COLORS["bg_card"], corner_radius=0, height=76)
        footer.pack(fill="x", side="bottom")
        footer.pack_propagate(False)
        ctk.CTkFrame(self._root, fg_color=COLORS["hairline"], corner_radius=0, height=1).pack(fill="x", side="bottom")

        inner = ctk.CTkFrame(footer, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=20, pady=16)
        self._footer_bar = inner

        def bar_button(text, icon, command, tone=None, width=116, tip=None):
            kw = dict(text=text, icon=icon, icon_size=16, width=width, height=H_BAR, corner_radius=R_CTRL,
                      font=(FONT, F_CTRL, "bold") if tone else (FONT, F_CTRL), command=command)
            if tone:
                kw["tone"] = tone
            else:
                kw.update(fg_color=COLORS["bg_input"], hover_color=COLORS["border"], text_color=COLORS["text"])
            button = _Button(inner, **kw)
            if tip:
                _Tip(button, tip)
            return button

        def divider():
            ctk.CTkFrame(inner, fg_color=COLORS["hairline"], width=1, corner_radius=0).pack(
                side="left", fill="y", padx=16, pady=4)

        # Decks: put the next one on screen.
        bar_button(t("Start"), "play", self._do_start, tone="green").pack(side="left", padx=(0, 8))
        bar_button(t("Next"), "next", self._do_next_item, tone="blue",
                   tip=t("Next deck (Ctrl+Shift+N)")).pack(side="left")
        divider()
        # Slides of the deck on air (drives PowerPoint / PDF / Slides directly), the counter between the arrows.
        bar_button("", "left", self._do_slide_prev, width=H_BAR, tip=t("Previous slide")).pack(side="left")
        ctk.CTkLabel(inner, textvariable=self._slide_var, width=78, font=(FONT, F_CTRL),
                     text_color=COLORS["text"]).pack(side="left", padx=4)
        bar_button("", "right", self._do_slide_next, width=H_BAR, tip=t("Next slide")).pack(side="left")
        divider()
        bar_button(t("Disarm"), "stop", self._do_disarm).pack(side="left")

        # Status: green when ready, amber when busy, red for an error.
        status_frame = ctk.CTkFrame(inner, fg_color="transparent")
        status_frame.pack(side="right")

        dot_canvas = tk.Canvas(status_frame, width=13, height=13, bg=COLORS["bg_card"], highlightthickness=0)
        dot_canvas.pack(side="left", padx=(0, 6), pady=2)
        self._status_dot = dot_canvas.create_oval(1, 1, 12, 12, fill=COLORS["success"], outline="")
        self._status_dot_canvas = dot_canvas

        ctk.CTkLabel(status_frame, textvariable=self._status_var, font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"]).pack(side="left")

    def _build_banner(self) -> None:
        """A red strip above the status bars for an error (1.14.0): a deck that did not open used to show
        only as one small grey line in a corner. It stays until it is closed or a deck goes on air."""
        fill, _hover, text, outline = TONES["red"]
        banner = ctk.CTkFrame(self._root, fg_color=fill, corner_radius=R_CTRL, border_width=1, border_color=outline)
        self._banner = banner
        self._banner_background = False               # what it shows came from a background service
        self._banner_muted = ""                       # a background error the operator closed: not shown again
        self._banner_wrap = 0
        # The close button is packed first, so the longest error text cannot push it out of the banner.
        close = _Button(banner, text="", icon="x", icon_size=14, icon_color=text, width=H_SMALL, height=H_SMALL,
                        corner_radius=R_CTRL, fg_color="transparent", hover_color=TONES["red"][1],
                        command=self._dismiss_banner)
        close.pack(side="right", padx=(6, 8), pady=4)
        _Tip(close, t("Close"))
        self._banner_close = close
        ctk.CTkLabel(banner, text="", image=icons.ctk("alert", text, 16), width=22).pack(
            side="left", padx=(12, 6), pady=6)
        self._banner_label = ctk.CTkLabel(banner, text="", font=(FONT, F_BODY, "bold"), text_color=text,
                                          anchor="w", justify=_justify())
        self._banner_label.pack(side="left", fill="x", expand=True, pady=6)

        def fit(event):                               # a long text breaks into lines inside the banner
            scale = ctk.ScalingTracker.get_widget_scaling(self._root) or 1.0
            wrap = max(240, int(event.width / scale) - 110)
            if wrap != self._banner_wrap:
                self._banner_wrap = wrap
                self._banner_label.configure(wraplength=wrap)
        banner.bind("<Configure>", fit, add="+")

    # Services that log the same error again at every retry (the NDI workers: every few seconds).
    _BACKGROUND_SOURCES = ("ndi",)
    _BANNER_MAX = 300

    def _show_banner(self, text: str, background: bool = False) -> None:
        """*background*: the error comes from a service that keeps retrying. It is shown, but not again once
        the operator closed it, and never in place of an error about a deck or a command."""
        if len(text) > self._BANNER_MAX:
            text = text[:self._BANNER_MAX - 1] + "…"
        showing = bool(self._banner.winfo_manager())
        if background and (text == self._banner_muted or (showing and not self._banner_background)):
            return
        self._banner_background = background
        self._banner_label.configure(text=text)
        if not showing:
            self._banner.pack(fill="x", side="bottom", padx=16, pady=(8, 0), before=self._body_slot)

    def _dismiss_banner(self) -> None:
        """The operator closed it."""
        if self._banner_background:
            self._banner_muted = self._banner_label.cget("text")
        self._close_banner()

    def _close_banner(self) -> None:
        self._banner.pack_forget()

    # ------------------------------------------------------------------
    # Drop / URL handlers
    # ------------------------------------------------------------------

    def _handle_drop(self, event) -> None:
        self._add_files(self._root.tk.splitlist(event.data))
        self._dz_leave(None)

    def _browse_files(self, _event=None) -> None:
        """Choose files to add (the drop zone and the empty queue's button). The dialog opens in the folder
        files were last added from, which SlideQueue keeps itself (1.14.1): left to Windows, it did not come
        back. A folder that is gone (a USB stick taken out) is not asked for."""
        last = str(self._ui_config().get("ui_add_folder") or "")
        where = {"initialdir": last} if last and os.path.isdir(last) else {}
        paths = filedialog.askopenfilenames(
            parent=self._root, title=t("Add files"),
            filetypes=[(t("Presentations"), ADD_FILE_PATTERNS), (t("All files"), "*.*")], **where)
        if paths:
            folder = os.path.dirname(os.path.abspath(str(paths[0])))
            if folder != last and self._on_config_changed:
                self._on_config_changed({"ui_add_folder": folder})
        self._add_files(paths or ())

    def _add_files(self, paths) -> None:
        added, refused = 0, []
        for path in paths:
            # PowerPoint, PDF, an .html page, a link file; on a Mac a Keynote file too. A .key on Windows
            # reaches the core, which refuses it with "Keynote files play on a Mac".
            if file_type(path) != "other" or file_type(path, "darwin") == "key":
                if self._core:
                    self._core.add(path, source="local")
                else:
                    self._playlist.add(path)
                added += 1
            else:
                refused.append(os.path.basename(str(path)))
        if added and not self._core:
            self.refresh()
        if refused:                                   # said out loud: a file used to be dropped without a word
            names = ", ".join(refused[:3]) + (" …" if len(refused) > 3 else "")
            self.set_status(status_text(f"cannot add {names}: not a presentation file"), soft=True)

    def _add_url(self) -> None:
        url = self._url_var.get().strip()
        if not url:
            return
        if "docs.google.com/presentation" in url and not self._slides_warning_shown:
            self._show_slides_warning(url, self._do_add_url)
        else:
            self._do_add_url(url)

    def _do_add_url(self, url: str) -> None:
        if self._core:
            self._core.add(url, source="local")
        else:
            self._playlist.add(url); self.refresh()
        self._url_var.set("")

    def show_permissions(self, keys: list, ask: Callable, skip: Callable, states: Callable):
        """SlideQueue's own pop-up for macOS permissions that are needed and missing (1.16.0 build 9; when it
        comes up is mac_permissions.Asker's business: ahead of a show, never during one). For each of *keys*:
        its name, what SlideQueue uses it for, what does not work without it, and one button that asks
        (ask(key): macOS's own box, or the page in System Settings where macOS has no box). It looks again
        every two seconds and closes by itself once everything is allowed. "Later" just closes it;
        "Don't ask again" hands the keys still missing to skip(). Returns the window."""
        import mac_permissions
        dlg = _Window(self._root)
        dlg.title(t(mac_permissions.ASK_TITLE))
        dlg.resizable(False, False)
        dlg.configure(bg=COLORS["bg_card"])
        dlg.transient(self._root)
        dark_title_bar(dlg)

        def _center():
            dlg.update_idletasks()
            x = self._root.winfo_rootx() + (self._root.winfo_width() - dlg.winfo_width()) // 2
            y = self._root.winfo_rooty() + (self._root.winfo_height() - dlg.winfo_height()) // 2
            dlg.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        dlg.after(10, _center)

        outer = ctk.CTkFrame(dlg, fg_color=COLORS["bg_card"], corner_radius=0)
        outer.pack(fill="both", expand=True, padx=24, pady=20)
        wrap = 520

        def _text(parent, text, color="text_dim", bold=False, size=F_BODY):
            label = ctk.CTkLabel(parent, text=text, font=(FONT, size, "bold") if bold else (FONT, size),
                                 text_color=COLORS[color], anchor="w", justify=_justify(), wraplength=wrap)
            label.pack(anchor="w", pady=(0, 4))
            return label

        _text(outer, t(mac_permissions.ASK_TITLE), "text", bold=True, size=F_HEAD)
        _text(outer, t(mac_permissions.ASK_INTRO))
        by_key = {p["key"]: p for p in mac_permissions.PERMISSIONS}
        rows = {}
        for key in keys:
            perm = by_key[key]
            card = ctk.CTkFrame(outer, fg_color=COLORS["bg_input"], corner_radius=R_CTRL)
            card.pack(fill="x", pady=(8, 0))
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=14, pady=10)
            head = ctk.CTkFrame(inner, fg_color="transparent")
            head.pack(fill="x")
            ctk.CTkLabel(head, text=perm["name"], font=(FONT, F_CTRL, "bold"), text_color=COLORS["text"],
                         anchor="w").pack(side="left")
            state = ctk.CTkLabel(head, text=t(mac_permissions.STATE_TEXT["not given"]), font=(FONT, F_CAP),
                                 text_color=COLORS["amber"], anchor="w")
            state.pack(side="left", padx=(12, 0))
            _text(inner, t(mac_permissions.USES, what=t(perm["uses"])))
            _text(inner, t(mac_permissions.WITHOUT, what=t(perm["without"])))
            if key == "full_disk":
                _text(inner, t(mac_permissions.FULL_DISK_HOW))
            label = mac_permissions.ASK_MACOS if perm.get("ask") == "macos" else mac_permissions.OPEN
            _Button(inner, text=t(label), width=200, height=H_INPUT, fg_color=TONES["blue"][0],
                    hover_color=TONES["blue"][1], text_color=TONES["blue"][2], border_width=1,
                    border_color=TONES["blue"][3], font=(FONT, F_BODY), corner_radius=R_CTRL,
                    command=lambda k=key: ask(k)).pack(anchor="w", pady=(4, 0))
            rows[key] = state

        timer = [None]

        def _close():
            if timer[0] is not None:
                try:
                    self._root.after_cancel(timer[0])
                except Exception:                           # noqa: BLE001
                    pass
                timer[0] = None
            if dlg.winfo_exists():
                dlg.destroy()

        def _missing() -> list:
            try:
                now = states()
            except Exception:                               # noqa: BLE001
                now = {}
            return [k for k in keys if now.get(k) != "given"]

        def look_again():
            timer[0] = None
            if not dlg.winfo_exists():
                return
            missing = _missing()
            for key, label in rows.items():
                given = key not in missing
                label.configure(text=t(mac_permissions.STATE_TEXT["given" if given else "not given"]),
                                text_color=COLORS["success" if given else "amber"])
            if not missing:
                _close()
                return
            timer[0] = self._root.after(2000, look_again)

        def _never():
            missing = _missing()
            _close()
            skip(missing)

        foot = ctk.CTkFrame(outer, fg_color="transparent")
        foot.pack(fill="x", pady=(14, 0))
        _Button(foot, text=t(mac_permissions.LATER), width=110, height=H_INPUT, fg_color=COLORS["bg_input"],
                hover_color=COLORS["border"], text_color=COLORS["text"], font=(FONT, F_BODY),
                corner_radius=R_CTRL, command=_close).pack(side="right")
        _Button(foot, text=t(mac_permissions.NEVER), width=150, height=H_INPUT, fg_color="transparent",
                hover_color=COLORS["border"], text_color=COLORS["text_dim"], font=(FONT, F_BODY),
                corner_radius=R_CTRL, command=_never).pack(side="right", padx=(0, 8))
        dlg.protocol("WM_DELETE_WINDOW", _close)
        dlg.look_again = look_again
        timer[0] = self._root.after(2000, look_again)
        return dlg

    def _show_slides_warning(self, url: str, on_proceed: Callable[[str], None]) -> None:
        """Show the Google Slides permissions reminder modal."""
        dlg = _Window(self._root)
        dlg.title(t("Google Slides — Permission required"))
        dlg.resizable(False, False)
        dlg.configure(bg=COLORS["bg_card"])
        dlg.transient(self._root)
        dark_title_bar(dlg)
        dlg.grab_set()

        # Center over main window once it has been drawn
        def _center():
            dlg.update_idletasks()
            rw = self._root.winfo_width()
            rh = self._root.winfo_height()
            rx = self._root.winfo_rootx()
            ry = self._root.winfo_rooty()
            dw = dlg.winfo_width()
            dh = dlg.winfo_height()
            dlg.geometry(f"+{rx + (rw - dw) // 2}+{ry + (rh - dh) // 2}")
        dlg.after(10, _center)

        outer = ctk.CTkFrame(dlg, fg_color=COLORS["bg_card"], corner_radius=0)
        outer.pack(fill="both", expand=True, padx=24, pady=24)

        # Header
        ctk.CTkLabel(
            outer, text=t("Make sure the link is accessible"),
            font=(FONT, F_HEAD, "bold"), text_color=COLORS["text"], anchor="w",
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            outer,
            text=t("SlideQueue can only display slides it has permission to view.\n"
                   "Choose one of the options below."),
            font=(FONT, F_CTRL), text_color=COLORS["text"],
            anchor="w", justify=_justify(),
        ).pack(anchor="w", pady=(0, 16))

        # Cards row
        cards = ctk.CTkFrame(outer, fg_color="transparent")
        cards.pack(fill="x", pady=(0, 16))
        cards.columnconfigure(0, weight=1)
        cards.columnconfigure(1, weight=1)

        # Card 1 — Make public
        c1 = ctk.CTkFrame(cards, fg_color=COLORS["bg_input"], corner_radius=R_CTRL)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        pill = ctk.CTkFrame(c1, fg_color=TONES["green"][0], corner_radius=R_CTRL, border_width=1,
                            border_color=COLORS["success"])
        pill.pack(anchor="w", padx=16, pady=(14, 6))
        ctk.CTkLabel(pill, text=t("Recommended"), image=icons.ctk("check", TONES["green"][2], 12), compound="left",
                     font=(FONT, F_CAP, "bold"), text_color=TONES["green"][2], height=18).pack(padx=10, pady=2)
        ctk.CTkLabel(c1, text=t("Make the slide public"),
                     font=(FONT, F_CTRL, "bold"), text_color=COLORS["text"],
                     anchor="w").pack(anchor="w", padx=16, pady=(0, 6))
        ctk.CTkLabel(
            c1,
            text=t('In Google Slides → Share\n→ General access\n→ "Anyone with the link" → Viewer'),
            font=(FONT, F_BODY), text_color=COLORS["text_dim"],
            anchor="w", justify=_justify(), wraplength=260,
        ).pack(anchor="w", padx=16, pady=(0, 16))

        # Card 2 — Sign in
        c2 = ctk.CTkFrame(cards, fg_color=COLORS["bg_input"], corner_radius=R_CTRL)
        c2.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ctk.CTkLabel(c2, text="", height=32).pack()  # spacer to align with pill
        ctk.CTkLabel(c2, text=t("Sign into a Google account"),
                     font=(FONT, F_CTRL, "bold"), text_color=COLORS["text"],
                     anchor="w").pack(anchor="w", padx=16, pady=(0, 6))
        ctk.CTkLabel(
            c2,
            text=t('Open Settings → "Sign in to Google"\nand use an account that has\naccess to the slide.'),
            font=(FONT, F_BODY), text_color=COLORS["text_dim"],
            anchor="w", justify=_justify(), wraplength=260,
        ).pack(anchor="w", padx=16, pady=(0, 16))

        # Don't show again checkbox
        dont_show_var = tk.BooleanVar(value=False)
        _CheckBox(
            outer, text=t("Don't show this again"),
            variable=dont_show_var,
            font=(FONT, F_BODY), text_color=COLORS["text_dim"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            border_color=COLORS["border"], checkmark_color=COLORS["text"],
            corner_radius=R_CTRL,
        ).pack(anchor="w", pady=(0, 16))

        # Footer
        def _got_it():
            if dont_show_var.get():
                self._slides_warning_shown = True
                if self._on_config_changed:
                    self._on_config_changed({"slides_warning_shown": True})
            dlg.destroy()
            on_proceed(url)

        _Button(
            outer, text=t("Got it"), width=100,
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"], font=(FONT, F_CTRL, "bold"), corner_radius=R_CTRL,
            command=_got_it,
        ).pack(anchor="e")

        dlg.update_idletasks()
        dlg.geometry(f"676x{dlg.winfo_reqheight()}")

    # ------------------------------------------------------------------
    # List actions
    # ------------------------------------------------------------------

    def _remove_item(self, index: int) -> None:
        if self._core:
            self._cmd(self._core.remove(index, source="local"))
        else:
            self._playlist.remove(index); self.refresh()

    def _move_item(self, from_idx: int, to_idx: int) -> None:
        if self._core:
            self._cmd(self._core.reorder(from_idx, to_idx, source="local"))
        else:
            self._playlist.move(from_idx, to_idx); self.refresh()

    def _arm_item(self, index: int) -> None:
        if self._core:
            self._cmd(self._core.arm(index, source="local"))

    def _reload_item(self, index: int) -> None:
        if self._core:
            self._cmd(self._core.reload_item(index, source="local"))

    # ------------------------------------------------------------------
    # Refresh — rebuild list rows
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Draw the queue as it is now. Only the rows that changed are built again (1.10.1): the core
        publishes a state for every deck added, every folder listing and every finished fingerprint, and
        building every row each time kept the window from answering for as long as a minute."""
        self._refresh_days()
        items = list(self._playlist.items)
        count = len(items)
        status = self._core_status()
        self._can_save_view = bool(status.get("can_save_view"))

        badge = ((t("PLAYLIST   •   1 item") if count == 1 else t("PLAYLIST   •   {n} items", n=count))
                 if count else t("PLAYLIST"))
        if self._playlist_section_label.cget("text") != badge:
            self._playlist_section_label.configure(text=badge)

        if not items:
            for w in self._row_widgets:
                w.destroy()
            self._row_widgets.clear()
            self._row_parts = []
            self._row_sigs = []
            if self._empty_hint is None:
                self._empty_hint = self._build_empty_state()
            return
        if self._empty_hint is not None:
            self._empty_hint.destroy()
            self._empty_hint = None

        busy = bool(status.get("busy"))
        sigs = [self._row_sig(i, item, count) for i, item in enumerate(items)]
        changed = False
        for i, item in enumerate(items):
            old = self._row_widgets[i] if i < len(self._row_widgets) else None
            if old is not None and i < len(self._row_sigs) and self._row_sigs[i] == sigs[i]:
                continue                                  # this row shows what it should already
            self._build_row(i, item, busy=busy, replace=old)
            changed = True
        for w in self._row_widgets[count:]:               # the queue got shorter
            w.destroy()
            changed = True
        del self._row_widgets[count:]
        del self._row_parts[count:]
        self._row_sigs = sigs
        self._set_arm_buttons(enabled=not busy)
        if changed:
            self._fit_memo = {k: v for k, v in self._fit_memo.items() if k[0] < count}
            self._schedule_fit()

    def _build_empty_state(self):
        """What an empty queue shows: what it is, how to fill it, and a button that does (1.14.0)."""
        box = ctk.CTkFrame(self._scroll, fg_color="transparent")
        box.pack(pady=(72, 24))
        ctk.CTkLabel(box, text="", image=icons.ctk("slides", COLORS["text_muted"], 44)).pack()
        ctk.CTkLabel(box, text=t("The queue is empty"), font=(FONT, F_HEAD, "bold"),
                     text_color=COLORS["text"]).pack(pady=(12, 2))
        ctk.CTkLabel(box, text=(t("Drop PowerPoint, Keynote or PDF files here, or add a link.") if MAC
                                else t("Drop PowerPoint or PDF files here, or add a link.")), font=(FONT, F_BODY),
                     text_color=COLORS["text_dim"], justify="center").pack()
        _Button(box, text=t("Add files…"), icon="plus", icon_size=14, tone="blue", width=136, height=H_INPUT,
                font=(FONT, F_BODY, "bold"), corner_radius=R_CTRL, command=self._browse_files).pack(pady=(16, 0))
        return box

    def _set_arm_buttons(self, enabled: bool) -> None:
        """Arm / Reload is off in every row while a deck loads. The buttons are switched where they stand
        (1.10.4): "a deck is loading" used to be part of what a row is built from, so every Arm built every
        row twice, and with 30 decks the window did not answer for 6 seconds."""
        want = "normal" if enabled else "disabled"
        for parts in self._row_parts:
            btn = parts.get("arm")
            try:
                if btn is not None and str(btn.cget("state")) != want:
                    btn.configure(state=want)
            except tk.TclError:                           # the row is being rebuilt
                pass

    def _offers_save_view(self, item: PlaylistItem) -> bool:
        """Does this row carry Save view? The deck on air, while the core says its Presenter View can be saved."""
        return bool(getattr(self, "_can_save_view", False) and item.state == DeckState.LIVE)

    def _core_status(self) -> dict:
        """The core's status, asked once per redraw, not once per row: is a deck loading, can a view be saved."""
        try:
            return (self._core.status() if self._core is not None else None) or {}
        except Exception:                                 # noqa: BLE001
            return {}

    def _busy_now(self) -> bool:
        """Is a deck loading? (Arm is off in every row meanwhile.)"""
        return bool(self._core_status().get("busy"))

    def _row_day(self, item: PlaylistItem) -> Optional[str]:
        """The day chip a row carries: a deck of another day than the one on screen keeps its day."""
        days = getattr(self, "_days_state", None)
        if days is None or item.is_url:
            return None
        try:
            item_day = self._controller.day_of(item.path_or_url)
        except Exception:                                 # noqa: BLE001
            return None
        if item_day is not None and item_day != (days.get("day") or ""):
            return item_day
        return None

    def _row_sig(self, index: int, item: PlaylistItem, count: int) -> tuple:
        """Everything a row is built from. Two equal signatures: the row on screen is right as it is.
        Not in it: whether a deck is loading. That only switches Arm, see _set_arm_buttons."""
        return (id(item), index, index == count - 1, item.state, item.item_type,
                item.label if item.label else item.display_name, item.source == "folder",
                bool(getattr(item, "updated_on_disk", False)), bool(getattr(item, "file_missing", False)),
                bool(getattr(item, "view_saved", False)), self._offers_save_view(item),
                self._row_day(item), language(), bool(getattr(item, "open_error", "")))

    # A row in a narrow list: the name gives way first (an ellipsis), then columns go in this order, in every
    # row alike so the names stay in line. The name, Arm / Reload and the warnings (failed, updated, missing) stay.
    HIDE_ORDER = ("view", "up", "down", "index", "type", "state", "play", "day", "remove")
    NAME_MIN_CHARS = 18

    def _schedule_fit(self) -> None:
        if self._fit_job is None:
            self._fit_job = self._root.after_idle(self._fit_rows)

    def _fit_rows(self) -> None:
        """Fit the rows to the list's width: every column if there is room, else names shorten, then columns go."""
        self._fit_job = None
        plans, depth = [], 0
        for p in list(self._row_parts):
            try:
                plan = self._row_need(p)
            except tk.TclError:                           # the row was rebuilt meanwhile
                continue
            if plan is not None:
                plans.append((p, plan))
                depth = max(depth, plan[0])
        hidden = frozenset(self.HIDE_ORDER[:depth])
        for p, (_depth, avail, measure, margin) in plans:
            try:
                total = sum(w.winfo_reqwidth() + p["pad"][w] for w in [p["arm"], *p["keep"]])
                for key, w in p["cols"].items():
                    if key in hidden:
                        if w.winfo_manager():
                            w.grid_remove()
                    else:
                        total += w.winfo_reqwidth() + p["pad"][w]
                        if not w.winfo_manager():
                            w.grid()
                text = self._ellipsize(p["full"], measure, max(0, avail - total - margin))
                if p["name"].cget("text") != text:
                    p["name"].configure(text=text)
                self._fit_memo[p["key"]] = (text, hidden)
            except tk.TclError:
                pass

    def _measurer(self, label):
        """Width in px of a text in *label*'s font as drawn (the scaled one, in pixels: a named copy rounds it)."""
        spec = label._label.cget("font")
        call = self._root.tk.call
        return lambda text: int(call("font", "measure", spec, text))

    @staticmethod
    def _ellipsize(text: str, measure, room: int) -> str:
        """*text* whole if it fits *room* px, else its start with an ellipsis."""
        if measure(text) <= room:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if measure(text[:mid].rstrip() + "…") <= room:
                lo = mid
            else:
                hi = mid - 1
        cut = text[:lo].rstrip()
        strong = [ch for ch in cut if ch.isalpha()]
        # After Hebrew the ellipsis belongs at the end of the Hebrew (its left), not at the far right of the line.
        mark = "\u200f" if strong and "\u0590" <= strong[-1] <= "\u05ff" else ""
        return cut + "…" + mark

    def _row_need(self, p: dict):
        """How many of HIDE_ORDER's columns this row needs gone to keep a readable name, and what to fit it with."""
        avail = p["inner"].winfo_width()
        if avail <= 1:
            return None
        measure = self._measurer(p["name"])
        now = p["name"].cget("text")                      # what the label adds round its text, plus a little air
        margin = max(0, min(16, p["name"]._label.winfo_reqwidth() - measure(now))) + 3
        name_min = min(measure(p["full"]), measure("0" * self.NAME_MIN_CHARS)) + margin
        pad = p["pad"]
        total = sum(w.winfo_reqwidth() + pad[w] for w in [p["arm"], *p["keep"], *p["cols"].values()])
        depth = 0
        for key in self.HIDE_ORDER:
            if total + name_min <= avail:
                break
            depth += 1
            w = p["cols"].get(key)
            if w is not None:
                total -= w.winfo_reqwidth() + pad[w]
        return depth, avail, measure, margin

    def _chip(self, parent, text: str, fg: str, bg: str, on_click=None, column: Optional[int] = None,
              icon: Optional[str] = None):
        """A small rounded status pill, as wide as its text; optionally clickable, optionally with an icon."""
        frame = ctk.CTkFrame(parent, fg_color=bg, corner_radius=R_CTRL)
        if column is None:
            frame.pack(side="left", padx=(0, 6))
        else:
            frame.grid(row=0, column=column, padx=(0, 6))
        parts = [frame]
        if icon:
            mark = ctk.CTkLabel(frame, text="", image=icons.ctk(icon, fg, 12), width=12, height=16)
            mark.pack(side="left", padx=(8, 0), pady=1)
            parts.append(mark)
        lbl = ctk.CTkLabel(frame, text=text, font=(FONT, F_CAP, "bold"), text_color=fg, height=16)
        lbl.pack(side="left", padx=(5 if icon else 8, 8), pady=1)
        parts.append(lbl)
        if on_click is not None:
            for w in parts:
                w.configure(cursor="hand2")
                w.bind("<Button-1>", on_click)
        return frame

    @staticmethod
    def _shown_name(item: PlaylistItem) -> str:
        """What a row calls a deck that has no label of its own. A file: its name. A pasted address: a short
        form (1.14.0; a Google Slides row used to be 80 characters of address). Renaming still shows it whole."""
        if not item.is_url:
            return item.display_name
        from urllib.parse import urlparse
        try:
            url = urlparse(item.display_name)
        except ValueError:
            return item.display_name
        host = (url.netloc or "").lower()
        host = host[4:] if host.startswith("www.") else host
        parts = [part for part in url.path.split("/") if part]
        if host == "docs.google.com" and parts[:2] == ["presentation", "d"] and len(parts) > 2:
            if parts[2] == "e" and len(parts) > 3:       # a published deck: these ids all begin alike
                return f"Google Slides  ·  …{parts[3][-8:]}"
            return f"Google Slides  ·  {parts[2][:8]}…"
        tail = parts[-1] if parts else ""
        short = f"{host}/{tail}" if tail else (host or item.display_name)
        return short if len(short) <= 48 else short[:47] + "…"

    def _build_row(self, index: int, item: PlaylistItem, busy: Optional[bool] = None, replace=None) -> None:
        """Build the row of *item*. *replace*: the row it takes the place of (same position in the list);
        without one the row goes at the end. A row says only what is out of the ordinary (1.14.0): a deck that
        waits carries no state chip and no "folder" chip; red is kept for trouble."""
        is_live = (item.state == DeckState.LIVE)
        is_loading = (item.state == DeckState.LOADING)
        is_active = is_live or is_loading
        # The deck on screen: a green outline round the whole row (amber while it loads).
        if is_live:
            row_bg, outline, outline_w = TONES["green"][0], COLORS["success"], 2
        elif is_loading:
            row_bg, outline, outline_w = TONES["amber"][0], COLORS["amber"], 2
        else:
            row_bg, outline, outline_w = COLORS["bg_row"], COLORS["hairline"], 1

        row_outer = ctk.CTkFrame(self._scroll, fg_color=row_bg, corner_radius=R_CARD,
                                 border_width=outline_w, border_color=outline)
        if replace is not None:
            row_outer.pack(fill="x", padx=2, pady=3, before=replace)
            self._row_widgets[index] = row_outer
        else:
            row_outer.pack(fill="x", padx=2, pady=3)
            self._row_widgets.append(row_outer)

        # Drag handle — bindings are on this widget only so rename click is unaffected
        grip_dim, grip_lit = icons.ctk("grip", COLORS["text_muted"], 16), icons.ctk("grip", COLORS["text"], 16)
        handle = ctk.CTkLabel(row_outer, text="", image=grip_dim, fg_color="transparent", cursor="fleur", width=22)
        handle.pack(side="left", fill="y", padx=(8, 0), pady=3)
        handle.bind("<Enter>",          lambda e, h=handle: h.configure(image=grip_lit))
        handle.bind("<Leave>",          lambda e, h=handle: h.configure(image=grip_dim))
        handle.bind("<ButtonPress-1>",   lambda e, i=index: self._drag_press(e, i))
        handle.bind("<B1-Motion>",       self._drag_motion)
        handle.bind("<ButtonRelease-1>", self._drag_release)

        inner = ctk.CTkFrame(row_outer, fg_color="transparent")
        inner.pack(side="left", fill="x", expand=True, padx=(4, 8), pady=5)
        inner.grid_columnconfigure(3, weight=1)           # the name takes what is left, and gives way first
        cols: dict = {}                                   # the columns that go when the list is narrow
        keep: list = []                                   # the ones that stay, besides the name and Arm
        pad: dict = {}                                    # each one's left + right gap

        def put(widget, column: int, padx, key: Optional[str] = None):
            if widget.winfo_manager() != "grid":
                widget.grid(row=0, column=column, padx=padx)
            else:
                widget.grid_configure(padx=padx)
            pad[widget] = self._row_px(widget, sum(padx) if isinstance(padx, tuple) else 2 * padx)
            if key is None:
                keep.append(widget)
            else:
                cols[key] = widget
            return widget

        # Play indicator: the deck on screen
        put(ctk.CTkLabel(inner, text="", width=20,
                         image=icons.ctk("play", COLORS["amber"] if is_loading else COLORS["success"], 14)
                         if is_active else None), 0, (2, 4), "play")

        # Index number
        put(ctk.CTkLabel(
            inner,
            text=f"{index + 1}.",
            font=(FONT, F_BODY),
            text_color=COLORS["text_dim"],
            width=28, anchor="e",
        ), 1, (0, 6), "index")

        # Type badge
        type_map = {
            "pptx": ("PPT", "#c9580a"),
            "key":  ("KEY", "#1d6fd6"),
            "url":  ("URL", COLORS["blue"]),
            "pdf":  ("PDF", COLORS["accent"]),
            "html": ("WEB", COLORS["blue"]),            # a page on this PC, shown in the browser
            "link": ("URL", COLORS["blue"]),            # a link file
            "other": ("FILE", COLORS["text_muted"]),
        }
        badge_text, badge_color = type_map.get(item.item_type, ("FILE", COLORS["text_muted"]))
        badge_frame = ctk.CTkFrame(inner, fg_color=badge_color, corner_radius=R_CTRL, width=40, height=20)
        put(badge_frame, 2, (0, 8), "type")
        ctk.CTkLabel(badge_frame, text=badge_text, font=(FONT, F_CAP, "bold"), height=16,
                     text_color="#ffffff").place(relx=0.5, rely=0.5, anchor="center")

        # Display name (click to rename). Shown whole when there is room, else shortened to fit (_fit_row).
        MAX = 50
        raw = item.label if item.label else self._shown_name(item)
        memo = self._fit_memo.get((index, raw))
        display = memo[0] if memo else (raw if len(raw) <= MAX else raw[:MAX - 1] + "…")

        name_frame = ctk.CTkFrame(inner, fg_color="transparent")
        name_frame.grid(row=0, column=3, sticky="ew")

        name_label = ctk.CTkLabel(
            name_frame,
            text=display,
            font=(FONT, F_CTRL),
            text_color=COLORS["text"],
            anchor="w",
            cursor="hand2",
        )
        name_label.pack(side="left", fill="x", expand=True)

        def _start_edit(_event=None, _item=item, _frame=name_frame, _lbl=name_label):
            if index < len(self._row_sigs):
                self._row_sigs[index] = None              # the box is open: the next redraw builds this row again
            _lbl.pack_forget()
            evar = tk.StringVar(value=_item.label if _item.label else _item.display_name)
            entry = ctk.CTkEntry(
                _frame, textvariable=evar,
                font=(FONT, F_CTRL),
                fg_color=COLORS["bg_input"],
                border_color=COLORS["border"],
                text_color=COLORS["text"],
                height=H_SMALL,
            )
            entry.pack(side="left", fill="x", expand=True)
            entry.focus_set()
            entry.select_range(0, "end")
            committed = [False]

            def _commit(_e=None):
                if committed[0]:
                    return
                committed[0] = True
                val = evar.get().strip()
                _item.label = val if val and val != _item.display_name else ""
                self.refresh()

            def _cancel(_e=None):
                if committed[0]:
                    return
                committed[0] = True
                self.refresh()

            entry.bind("<Return>", _commit)
            entry.bind("<Escape>", _cancel)
            entry.bind("<FocusOut>", _commit)

        name_label.bind("<Button-1>", _start_edit)

        # ── what is out of the ordinary ───────────────────────────────
        # Day folders: a deck of another day than the one on screen (the deck on air) keeps its day.
        item_day = self._row_day(item)
        if item_day is not None:
            put(self._chip(inner, self._day_label(item_day), COLORS["text"], COLORS["blue"], column=4),
                4, (0, 6), "day")
        if getattr(item, "open_error", ""):
            # 1.14.0: the deck did not open; the reason is in the banner and the activity line
            put(self._chip(inner, t("failed"), TONES["red"][2], TONES["red"][1], column=5, icon="alert"), 5, (0, 6))
        if getattr(item, "updated_on_disk", False):
            # clickable "updated on disk" reload offer (never auto-swaps)
            put(self._chip(inner, t("updated"), TONES["amber"][2], TONES["amber"][1], icon="refresh",
                           on_click=lambda _e, i=index: self._reload_item(i), column=6), 6, (0, 6))
        if getattr(item, "file_missing", False):
            put(self._chip(inner, t("missing"), TONES["red"][2], TONES["red"][1], column=7), 7, (0, 6))
        if getattr(item, "view_saved", False):
            # 1.11.0: this presentation's Presenter View is saved; it comes back on every Arm
            put(self._chip(inner, t("view saved"), COLORS["text_dim"], COLORS["bg_input"], column=8), 8, (0, 6), "view")

        # State: only of the deck on screen. A deck that waits says nothing.
        if is_live:
            put(self._chip(inner, t(item.state), TONES["green"][2], TONES["green"][1], column=9), 9, (0, 6), "state")
        elif is_loading:
            put(self._chip(inner, t(item.state), TONES["amber"][2], TONES["amber"][1], column=9), 9, (0, 6), "state")

        # Each deck keeps its Presenter View (1.11.0): the deck on air offers Save view, here in its own row
        # (the bottom bar has no room for it at the smallest window size). Like Arm, it never goes.
        save_btn = None
        if self._offers_save_view(item):
            save_btn = put(_Button(
                inner, text=t("Save view"), tone="blue", width=84, height=H_SMALL,
                font=(FONT, F_BODY, "bold"), corner_radius=R_CTRL,
                command=self._do_save_view,
            ), 10, (6, 0))

        # Right-side buttons. Arm / Reload (go live) never goes; it is disabled while any deck is loading.
        arm_txt = t("Reload") if is_live else t("Arm")
        arm_btn = _Button(
            inner, text=arm_txt, tone="green", width=66, height=H_SMALL,
            font=(FONT, F_BODY, "bold"), corner_radius=R_CTRL,
            command=lambda i=index: self._arm_item(i),
        )
        arm_btn.grid(row=0, column=11, padx=(6, 4))
        pad[arm_btn] = self._row_px(arm_btn, 10)
        if self._busy_now() if busy is None else busy:
            arm_btn.configure(state="disabled")

        n = len(self._playlist)

        def icon_button(icon, command, tip, hover=COLORS["bg_input"]):
            button = _Button(inner, text="", icon=icon, icon_size=14, icon_color=COLORS["text_dim"],
                             width=H_SMALL, height=H_SMALL, corner_radius=R_CTRL,
                             fg_color="transparent", hover_color=hover, command=command)
            _Tip(button, tip)
            return button

        if index > 0:
            put(icon_button("arrow_up", lambda i=index: self._move_item(i, i - 1), t("Move up")), 12, (1, 1), "up")

        if index < n - 1:
            put(icon_button("arrow_down", lambda i=index: self._move_item(i, i + 1), t("Move down")),
                13, (1, 1), "down")

        # Remove: grey until the pointer is on it, then red. (A red mark on every row left red meaning nothing.)
        remove = icon_button("x", lambda i=index: self._remove_item(i), t("Remove"), hover=TONES["red"][1])
        x_dim, x_red = icons.ctk("x", COLORS["text_muted"], 14), icons.ctk("x", TONES["red"][2], 14)
        remove.configure(image=x_dim)
        remove.bind("<Enter>", lambda _e, b=remove: b.configure(image=x_red), add="+")
        remove.bind("<Leave>", lambda _e, b=remove: b.configure(image=x_dim), add="+")
        put(remove, 14, (2, 4), "remove")

        parts = {"key": (index, raw), "row": row_outer, "inner": inner, "name": name_label, "full": raw,
                 "arm": arm_btn, "save": save_btn, "cols": cols, "keep": keep, "pad": pad}
        if replace is not None and index < len(self._row_parts):
            self._row_parts[index] = parts
        else:
            self._row_parts.append(parts)
        if memo:                                          # start as it was last fitted: no flicker on a rebuild
            for key in memo[1]:
                if key in cols:
                    cols[key].grid_remove()
        inner.bind("<Configure>", lambda _e: self._schedule_fit(), add="+")
        if replace is not None:
            replace.destroy()

    @staticmethod
    def _row_px(widget, gap: int) -> int:
        """A gap given in the app's units, in screen pixels (customtkinter scales padding like sizes)."""
        try:
            return int(round(gap * ctk.ScalingTracker.get_widget_scaling(widget)))
        except Exception:                                 # noqa: BLE001
            return gap



    # ------------------------------------------------------------------
    # Drag-to-reorder
    # ------------------------------------------------------------------

    def _drag_press(self, event, index: int) -> None:
        self._drag_from = index
        self._drag_target = index

        # Ghost window — floats near the cursor showing the item label
        ghost = _Window(self._root)
        ghost.overrideredirect(True)
        ghost.attributes("-topmost", True)
        ghost.attributes("-alpha", 0.85)
        ghost.configure(bg=COLORS["bg_input"])
        items = self._playlist.items
        if 0 <= index < len(items):
            item = items[index]
            raw = item.label if item.label else self._shown_name(item)
            display = raw if len(raw) <= 42 else raw[:41] + "…"
            tk.Label(
                ghost,
                text=f"  {display}  ",
                font=(FONT, F_BODY),
                fg=COLORS["text"],
                bg=COLORS["bg_input"],
                pady=6,
            ).pack()
        ghost.geometry(f"+{event.x_root + 16}+{event.y_root - 14}")
        self._drag_ghost = ghost

        # Drop indicator — thin coloured line placed on the root window
        indicator = tk.Frame(self._root, bg=COLORS["accent"])
        indicator.place(x=0, y=-4, width=1, height=3)  # off-screen until first motion
        self._drag_indicator = indicator

    def _drag_motion(self, event) -> None:
        if self._drag_ghost:
            self._drag_ghost.geometry(f"+{event.x_root + 16}+{event.y_root - 14}")

        target = self._compute_drop_target(event.y_root)
        self._drag_target = target

        if self._drag_indicator and self._row_widgets:
            n = len(self._row_widgets)
            if target <= 0:
                ref = self._row_widgets[0]
                y_screen = ref.winfo_rooty()
            elif target >= n:
                ref = self._row_widgets[-1]
                y_screen = ref.winfo_rooty() + ref.winfo_height()
            else:
                ref = self._row_widgets[target]
                y_screen = ref.winfo_rooty()
            y_in_root = y_screen - self._root.winfo_rooty()
            x_in_root = self._scroll.winfo_rootx() - self._root.winfo_rootx()
            w = self._scroll.winfo_width()
            self._drag_indicator.place(
                x=x_in_root + 4,
                y=y_in_root - 1,
                width=w - 8,
                height=3,
            )

    def _compute_drop_target(self, y_root: int) -> int:
        """Return insertion index (0..n) for the drag position at screen-y y_root."""
        n = len(self._row_widgets)
        if n == 0:
            return 0
        for i, frame in enumerate(self._row_widgets):
            try:
                fy = frame.winfo_rooty()
                fh = frame.winfo_height()
                if y_root < fy + fh // 2:
                    return i
            except Exception:
                pass
        return n

    def _drag_release(self, event) -> None:
        if self._drag_ghost:
            try:
                self._drag_ghost.destroy()
            except Exception:
                pass
            self._drag_ghost = None
        if self._drag_indicator:
            try:
                self._drag_indicator.destroy()
            except Exception:
                pass
            self._drag_indicator = None

        if self._drag_from is None:
            return
        from_idx = self._drag_from
        target = self._drag_target
        self._drag_from = None
        self._drag_target = None
        if target is None:
            return
        # Convert insertion index → list index for the reorder command
        dest = target if target <= from_idx else target - 1
        if dest != from_idx:
            self._move_item(from_idx, dest)

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    # A refusal that is no fault ("busy", "end of playlist") is amber and passes; anything else that is not
    # "Ready" is an error: red, and in the banner.
    _SOFT_STATUS = ("busy", "not ready", "end of playlist", "next: end of playlist", "playlist is empty",
                    "no live deck", "nothing to reload", "cannot ")

    def set_status(self, text: str, soft: Optional[bool] = None) -> None:
        """*text* is the English message; the line shows it in the chosen language, the dot still reads it.
        *soft*: the caller knows whether it is a mild refusal (True) or an error (False); None reads the text."""
        low = text.lower()
        mild = low.startswith(self._SOFT_STATUS) if soft is None else soft
        kind = "ok" if low.startswith("ready") else ("busy" if mild else "error")
        self._status_var.set(status_text(text))
        color = {"ok": COLORS["success"], "busy": COLORS["amber"], "error": COLORS["accent"]}[kind]
        self._status_dot_canvas.itemconfig(self._status_dot, fill=color)
        if self._status_job is not None:
            try:
                self._root.after_cancel(self._status_job)
            except tk.TclError:
                pass
            self._status_job = None
        if kind == "error":
            self._show_banner(status_text(text))
        if kind != "ok":                                  # it used to stay red until the next launch
            self._status_job = self._root.after(8000, self._status_back_to_ready)

    def _status_back_to_ready(self) -> None:
        self._status_job = None
        try:
            self._status_var.set(t("Ready"))
            self._status_dot_canvas.itemconfig(self._status_dot, fill=COLORS["success"])
        except tk.TclError:
            pass

    def get_root(self) -> TkinterDnD.Tk:
        return self._root

    def run(self) -> None:
        # Pre-launch the Slides browser in the background so first open is instant
        threading.Thread(target=player.warm_up_slides_browser, daemon=True).start()
        self._root.mainloop()
