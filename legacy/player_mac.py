"""
player_mac.py — Opens and closes each item type on a Mac, behind the same module interface as player.py
(main.py and ui.py import it as `player` on macOS).

PowerPoint files → PowerPoint, or Keynote when "Play PowerPoint files with: Keynote" (config mac_pptx_app)
Keynote files    → Keynote (screens exact: Keynote's screen map is written before each show)
Google Slides    → a warm Chrome (mac_slides.py)
PDF files        → pdf_viewer.PDFViewer (Toplevel, main thread only), as on Windows

Thread model
------------
mac-worker   one thread runs every Keynote/PowerPoint call (opens, slide moves, closing), in order, and
             polls the live slide every 0.25 s when idle (clicker moves made in the app reach the core)
url          Google Slides opens/keys run on their own threads, one at a time (a lock)
main         PDFs, as on Windows

Events (any thread; the core moves them to the main thread): open_done, open_failed, slide, and notice
{"message"}: something the operator should know ("PowerPoint chose the screens: …").
"""
from __future__ import annotations

import os
import queue
import threading
import time
from typing import TYPE_CHECKING, Optional

import keynote_screens
import mac_decks
import mac_slides
from mac_decks import KEYNOTE_ID, POWERPOINT_ID, OpenCancelled, OpenStalled, Position, ShowWindow
from mac_script import ScriptError, user_message

if TYPE_CHECKING:
    import tkinter as tk
    from playlist import PlaylistItem

POLL_S = 0.25

# What the Mac answers for what it cannot do so far. Save view: PowerPoint's Presenter View is read and set
# through Accessibility (1.17.0), a PDF's is SlideQueue's own; Keynote's and a web deck's are not there yet.
SAVE_VIEW_NOT_HERE = "On a Mac, Save view works for PowerPoint and PDF decks"
NO_PRESENTER_VIEW = "PowerPoint's Presenter View is not on the screen"
VIEW_WAIT_S = 3.0                   # how long Presenter View gets to come up before a saved view is given up
SIGN_IN_NOT_ON_MAC = "Signing in to Google from Settings is not available on a Mac yet"

_root_ref: Optional["tk.Misc"] = None
_pdf_viewer = None
_pdf_fade: float = 0.0             # seconds between a PDF's pages on the audience screen (0 = a cut)
_found_view: Optional[dict] = None  # PowerPoint's Presenter View as first seen in this run (see _show_view)
_view_sink = None                   # kept for player.py's interface; PowerPoint's panes are Windows-only
_event_cb = None
_current_type: str = ""
_live_slide: tuple = (0, 0)
_slide_gen: int = 0                 # bumped on every close: a stale open or poll reports nothing

_pptx_app: str = "powerpoint"       # who plays .pptx/.ppt: "powerpoint" | "keynote"
_out: tuple = (0, 0, 1920, 1080)    # Output screen x, y, w, h
_pres: tuple = (0, 0, 1920, 1080)   # Presenter screen
_presenter_view: bool = True
_all_monitors: list = []
_chrome_profile_path: Optional[str] = None

_deck = None                        # the Keynote/PowerPoint deck that is open (worker thread only)
_jobs: queue.Queue = queue.Queue()
_pending = 0                        # jobs queued or running
_pending_lock = threading.Lock()
_thread: Optional[threading.Thread] = None
_thread_lock = threading.Lock()

_slides = None                      # mac_slides.SlidesShow on the warm Chrome
_url_lock = threading.Lock()

# Seams (tests replace these)
_installed = mac_decks.app_installed
_make_deck = lambda bundle_id: (mac_decks.KeynoteDeck() if bundle_id == KEYNOTE_ID  # noqa: E731
                                else mac_decks.PowerPointDeck())
_write_keynote_map = keynote_screens.write
_chrome_version = mac_slides.chrome_version


def _launch_slides():
    from paths import app_data_dir
    driver = mac_slides.launch(_profile_dir(), app_data_dir())
    return mac_slides.SlidesShow(driver, notice=_notice)


_make_slides = _launch_slides


# ── events ───────────────────────────────────────────────────────────────────

def set_event_callback(cb) -> None:
    global _event_cb
    _event_cb = cb


def _emit(kind: str, **data) -> None:
    global _live_slide
    if kind == "slide":
        _live_slide = (int(data.get("current", 0)), int(data.get("count", 0)))
    cb = _event_cb
    if cb is not None:
        try:
            cb({"type": kind, **data})
        except Exception as exc:                                   # noqa: BLE001
            print(f"[player] event callback failed: {exc}")


def _notice(message: str) -> None:
    print(f"[player] {message}")
    _emit("notice", message=message)


def get_live_slide() -> tuple:
    return _live_slide


def current_type() -> str:
    return _current_type


# ── settings ─────────────────────────────────────────────────────────────────

def set_root(root: "tk.Misc") -> None:
    global _root_ref
    _root_ref = root


def set_pptx_options(
    monitor_index: int,
    monitor_x: int,
    monitor_y: int,
    monitor_w: int,
    monitor_h: int,
    presenter_view: bool,
    all_monitors: list = None,
    device_num: int = 0,
    primary_monitor_w: int = 1920,
    primary_monitor_h: int = 1080,
    presenter_monitor_x: int = 0,
    presenter_monitor_y: int = 0,
    presenter_monitor_w: int = 1920,
    presenter_monitor_h: int = 1080,
) -> None:
    """The screen settings for the next open (same signature as player.py). The Mac screen ids Keynote needs
    come from *all_monitors* (monitors.MonitorInfo.screen_id), matched by position at each open."""
    global _out, _pres, _presenter_view, _all_monitors
    _out = (monitor_x, monitor_y, monitor_w or 1920, monitor_h or 1080)
    _pres = (presenter_monitor_x, presenter_monitor_y, presenter_monitor_w or 1920, presenter_monitor_h or 1080)
    _presenter_view = presenter_view
    if all_monitors is not None:
        _all_monitors = list(all_monitors)


def set_pdf_fade(seconds) -> None:
    """How a PDF goes from page to page on the audience screen: 0 is a cut, more is the length of the fade
    in seconds. Taken by the next PDF, and by the one on air. Main thread. (Same as player.py.)"""
    global _pdf_fade
    from pdf_viewer import fade_seconds
    _pdf_fade = fade_seconds(seconds)
    viewer = _pdf_viewer
    if viewer is not None and not viewer.closed:
        try:
            viewer.set_fade(_pdf_fade)
        except Exception as exc:                                   # noqa: BLE001
            print(f"[player] the fade was not changed on the PDF on air: {exc}")


def output_rect() -> tuple:
    """The output (presentation) screen as (x, y, width, height)."""
    return tuple(_out)


def set_chrome_profile(path: Optional[str]) -> None:
    global _chrome_profile_path
    _chrome_profile_path = path or None


def set_pptx_app(app: str) -> None:
    """Who plays PowerPoint files on this Mac: "powerpoint" (default) or "keynote"."""
    global _pptx_app
    _pptx_app = "keynote" if app == "keynote" else "powerpoint"


def _profile_dir() -> str:
    from paths import app_data_dir
    return _chrome_profile_path or os.path.join(app_data_dir(), "ChromeProfile")


def _screens() -> tuple:
    """(Output MonitorInfo, Presenter MonitorInfo) for this show, falling back (with a notice) when a chosen
    screen is no longer connected. (None, None) without a screen list."""
    mons = _all_monitors
    if not mons:
        return None, None

    def at(rect):
        return next((m for m in mons if (m.x, m.y) == (rect[0], rect[1])), None)

    primary = next((m for m in mons if m.is_primary), mons[0])
    out, pres = at(_out), at(_pres)
    if out is None:
        out = next((m for m in mons if not m.is_primary), primary)
        _notice(f"Output screen not found: using Monitor {out.index}")
    if pres is None:
        pres = primary
        _notice(f"Presenter screen not found: using Monitor {pres.index}")
    return out, pres


def _rect(m, fallback: tuple) -> tuple:
    return (m.x, m.y, m.width, m.height) if m is not None else fallback


# ── the worker (Keynote / PowerPoint) ────────────────────────────────────────

def _enqueue(job) -> None:
    global _pending, _thread
    with _thread_lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_worker, name="mac-worker", daemon=True)
            _thread.start()
    with _pending_lock:
        _pending += 1
    _jobs.put(job)


def _worker() -> None:
    global _pending
    while True:
        try:
            job = _jobs.get(timeout=POLL_S)
        except queue.Empty:
            _poll()
            continue
        try:
            if job is None:
                return
            job()
        except Exception as exc:                                   # noqa: BLE001
            print(f"[mac-worker] {exc}")
        finally:
            with _pending_lock:
                _pending -= 1


def _drain(timeout: float) -> bool:
    """Wait until every queued Keynote/PowerPoint job has run (tests, shutdown)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _pending_lock:
            if _pending <= 0:
                return True
        time.sleep(0.01)
    return False


def _poll() -> None:
    """Idle: report slide moves made in Keynote/PowerPoint itself (clicker, keyboard), and a show that ended."""
    if _deck is None or _current_type not in ("pptx", "key"):
        return
    gen = _slide_gen
    try:
        pos = _deck.position()
    except Exception:                                              # noqa: BLE001
        return                                                     # busy, a dialog, or closing
    if gen == _slide_gen and (pos.current, pos.count) != _live_slide:
        _emit("slide", current=pos.current, count=pos.count)


def _close_deck() -> None:
    global _deck
    d, _deck = _deck, None
    if d is not None:
        try:
            d.close()
        except Exception as exc:                                   # noqa: BLE001
            print(f"[player] close failed: {exc}")


def _slides_window(wins: list, out, pres):
    """The show's slides window: PowerPoint names it ("slides"); Keynote's carry the deck's name, so take the
    window that exactly fills a screen other than the presenter screen."""
    named = next((w for w in wins if w.title == "slides"), None)
    if named is not None:
        return named
    fills = [w for w in wins
             if any((w.x, w.y, w.w, w.h) == (m.x, m.y, m.width, m.height) for m in _all_monitors)]
    if _presenter_view and pres is not None and pres != out:
        fills = [w for w in fills if mac_decks.screen_of(w, _all_monitors) != pres]
    return fills[0] if fills else None


def _place_and_check(deck, out, pres) -> None:
    if out is None:
        return
    try:
        wins = deck.windows()
    except Exception as exc:                                       # noqa: BLE001
        print(f"[player] could not read the show's windows: {exc}")
        return
    if deck.bundle_id == POWERPOINT_ID:
        slides = next((w for w in wins if w.title == "slides"), None)
        presenter = next((w for w in wins if w.title == "presenter"), None)
        if slides is not None:
            moves, note = mac_decks.place_show(slides, presenter, out, pres, _all_monitors)
            if note:
                _notice(note)
                return                                             # that notice already names the screen
            for role, x, y in moves:
                deck.move_window(role, x, y)
            if moves:
                wins = deck.windows()
    note = mac_decks.check_placement(_slides_window(wins, out, pres), out, _all_monitors)
    if note:
        _notice(note)


def _wait_view(deck, cancelled) -> Optional[dict]:
    """PowerPoint's Presenter View once it is on the screen (it comes up a moment after the show)."""
    end = time.monotonic() + VIEW_WAIT_S
    while True:
        now = deck.read_view()
        if now is not None or cancelled() or time.monotonic() >= end:
            return now
        time.sleep(POLL_S)


def _show_view(deck, view: Optional[dict], cancelled) -> None:
    """Give the PowerPoint show that just came up its Presenter View. *view*: the deck's saved view; {} for a
    deck with nothing saved in a queue where another deck has one; None to leave PowerPoint alone.

    PowerPoint keeps the last show's left divider and notes size for the next show (it stores nothing, and
    forgets them when it quits). So a deck with nothing saved is given the view PowerPoint had the first time
    SlideQueue saw it in this run, which is read at the first show even when nothing is saved yet: a view
    saved later in the run then has something to give the others back. The show is live either way."""
    global _found_view
    try:
        if view is None:
            if _found_view is None:
                _found_view = deck.read_view()             # one look; not there yet: the next show's turn
            return
        now = _wait_view(deck, cancelled)
        if cancelled():
            return
        if now is None:
            if view:
                _notice("The saved view was not applied: " + NO_PRESENTER_VIEW)
            return
        if _found_view is None:
            _found_view = now
        if not deck.apply_view(view or _found_view) and view:
            _notice("The saved view does not fit this screen: PowerPoint took only part of it")
    except Exception as exc:                                       # noqa: BLE001
        why = user_message(exc, "PowerPoint") if isinstance(exc, ScriptError) else str(exc)
        if view:
            _notice(f"The saved view was not applied: {why}")
        else:
            print(f"[player] Presenter View not read: {why}")


def _open_deck(item, gen: int, view: Optional[dict] = None) -> None:
    global _deck
    path, kind = item.path_or_url, item.item_type
    keynote = kind == "key" or _pptx_app == "keynote"
    bundle = KEYNOTE_ID if keynote else POWERPOINT_ID
    name = "Keynote" if keynote else "PowerPoint"

    def cancelled() -> bool:
        return gen != _slide_gen

    if cancelled():
        return
    if not _installed(bundle):
        _emit("open_failed", item_type=kind, path=path, error=f"{name} is not installed")
        return
    _close_deck()
    out, pres = _screens()
    if keynote and out is not None:
        try:
            _write_keynote_map(*keynote_screens.targets(out.screen_id, pres.screen_id, _presenter_view))
        except keynote_screens.NeedsFullDiskAccess as exc:
            _notice(str(exc))                                      # the show still plays, on Keynote's own screens
        except Exception as exc:                                   # noqa: BLE001
            _notice(f"Keynote's screens could not be set: {exc}")
    deck = _make_deck(bundle)
    _deck = deck
    try:
        deck.open(path, cancelled)
        pos = deck.start(cancelled)
        if cancelled():
            raise OpenCancelled()
        _place_and_check(deck, out, pres)
    except OpenCancelled:
        _close_deck()
        return
    except ScriptError as exc:
        _close_deck()
        _emit("open_failed", item_type=kind, path=path, error=user_message(exc, name))
        return
    except (OpenStalled, Exception) as exc:                        # noqa: BLE001
        _close_deck()
        _emit("open_failed", item_type=kind, path=path, error=str(exc))
        return
    if cancelled():
        _close_deck()
        return
    _emit("open_done", item_type=kind, path=path)
    _emit("slide", current=pos.current, count=pos.count)
    if not keynote and _presenter_view:
        _show_view(deck, view, cancelled)


def _deck_slide(action: str, n: int) -> None:
    d = _deck
    if d is None:
        return
    gen = _slide_gen
    try:
        if action == "next":
            d.next()
        elif action == "prev":
            d.prev()
        elif action == "goto":
            d.goto(int(n))
    except Exception as exc:                                       # noqa: BLE001
        print(f"[player] {action} failed: {exc}")                  # e.g. next on a show that ended
    try:
        pos = d.position()
    except Exception:                                              # noqa: BLE001
        return
    if gen == _slide_gen:
        _emit("slide", current=pos.current, count=pos.count)


# ── the interface ────────────────────────────────────────────────────────────

def open_item(item: "PlaylistItem", on_pdf_closed=None, view: Optional[dict] = None) -> None:
    """Open *item*. Decks and links: any thread (queued); PDF: the main thread. *view*: the deck's saved
    Presenter View (sq_core.view_for): a PDF's for SlideQueue's own presenter screen, a PowerPoint deck's
    for PowerPoint's (see _show_view)."""
    global _current_type
    _current_type = item.item_type
    gen = _slide_gen
    if item.item_type in ("pptx", "key"):
        _enqueue(lambda: _open_deck(item, gen, view))
    elif item.item_type == "url":
        threading.Thread(target=_open_url, args=(item.path_or_url, gen), name="url-open", daemon=True).start()
    elif item.item_type == "pdf":
        _open_pdf(item.path_or_url, on_closed=on_pdf_closed, view=view)
    else:
        print(f"[player] Unknown item type '{item.item_type}' for: {item.path_or_url}")


def close_current() -> None:
    """Close whatever is playing (a deck being opened stops opening)."""
    global _live_slide, _slide_gen
    t = _current_type
    _slide_gen += 1
    _live_slide = (0, 0)
    if t in ("pptx", "key"):
        _enqueue(_close_deck)
    elif t == "url":
        threading.Thread(target=_park_url, name="url-park", daemon=True).start()
    elif t == "pdf":
        close_pdf()


def close_pdf() -> None:
    global _pdf_viewer
    if _pdf_viewer is not None:
        try:
            _pdf_viewer.close()
        except Exception:                                          # noqa: BLE001
            pass
        _pdf_viewer = None


def slide_next() -> None:
    _slide_command("next")


def slide_prev() -> None:
    _slide_command("prev")


def slide_goto(n: int) -> None:
    _slide_command("goto", int(n))


def _slide_command(action: str, n: int = 0) -> None:
    t = _current_type
    if t in ("pptx", "key"):
        _enqueue(lambda: _deck_slide(action, n))
    elif t == "pdf":
        _pdf_slide(action, n)
    elif t == "url":
        threading.Thread(target=_url_slide, args=(action, n), name="url-key", daemon=True).start()


def shutdown(wait_s: float = 0.0) -> None:
    """Close the deck (Keynote and PowerPoint stay running: other documents may be open in them), quit the
    Slides Chrome, stop the worker. *wait_s* is player.py's (PowerPoint's pane sizes); here the worker is
    always waited for."""
    global _slides
    _enqueue(_close_deck)
    _jobs.put(None)
    _drain(10)
    with _url_lock:
        if _slides is not None:
            try:
                _slides.quit()
            except Exception:                                      # noqa: BLE001
                pass
            _slides = None


# ── Google Slides ────────────────────────────────────────────────────────────

def warm_up_slides_browser() -> None:
    """Start the Slides Chrome in the background (parked) so the first link opens fast. Any thread."""
    global _slides
    if _chrome_version() is None:
        return
    with _url_lock:
        if _slides is None:
            try:
                _slides = _make_slides()
                print("[player] browser warmed up")
            except Exception as exc:                               # noqa: BLE001
                print(f"[player] warm-up failed: {exc}")
                _slides = None


def _open_url(url: str, gen: Optional[int] = None) -> None:
    """Show *url* full screen on the Output screen (a Slides deck with Google's presenter view on the Presenter
    screen). Blocks: run it on a thread."""
    global _slides
    shown = mac_slides.normalise_url(url)
    if _chrome_version() is None:
        _emit("open_failed", item_type="url", path=shown, error="Google Chrome is not installed")
        return
    with _url_lock:
        out, pres = _screens()
        for attempt in (1, 2):
            try:
                if _slides is None:
                    _slides = _make_slides()
                _slides.start(url, _rect(out, _out), _rect(pres, _pres), _presenter_view)
                break
            except Exception as exc:                               # noqa: BLE001
                print(f"[player] URL open failed (try {attempt}): {exc}")
                try:
                    if _slides is not None:
                        _slides.quit()
                except Exception:                                  # noqa: BLE001
                    pass
                _slides = None
                if attempt == 2:
                    _emit("open_failed", item_type="url", path=shown, error=str(exc))
                    return
    if gen is not None and gen != _slide_gen:
        _park_url()
        return
    _emit("open_done", item_type="url", path=shown)


def _park_url() -> None:
    with _url_lock:
        if _slides is not None:
            try:
                _slides.park()
            except Exception as exc:                               # noqa: BLE001
                print(f"[player] park failed: {exc}")


def _url_slide(action: str, n: int) -> None:
    with _url_lock:
        if _slides is not None:
            try:
                _slides.keys(action, n)
            except Exception as exc:                               # noqa: BLE001
                print(f"[player] url slide '{action}' failed: {exc}")


# ── PDF (main thread), as player.py ──────────────────────────────────────────

def _pdf_slide(action: str, n: int) -> None:
    v = _pdf_viewer
    if v is None:
        return
    try:
        if action == "next":
            v.next_page()
        elif action == "prev":
            v.prev_page()
        elif action == "goto":
            v.goto_page(int(n))
        _emit("slide", current=v.current_page, count=v.page_count)
    except Exception as exc:                                       # noqa: BLE001
        print(f"[player] pdf slide '{action}' failed: {exc}")


def _on_pdf_page(current: int, count: int) -> None:
    if (current, count) != _live_slide:
        _emit("slide", current=current, count=count)


def _open_pdf(path: str, on_closed=None, view: Optional[dict] = None) -> None:
    """Create and show a PDFViewer. Main thread. *view*: the saved view of its presenter screen,
    {"split", "notes", "text"}, or None for the defaults. (Same steps as player.py.)"""
    global _pdf_viewer
    if _root_ref is None:
        print("[player] Cannot open PDF: root reference not set.")
        return
    from pdf_viewer import PDFViewer
    viewer = _pdf_viewer = PDFViewer(
        _root_ref, path,
        screen_x=_out[0], screen_y=_out[1], screen_w=_out[2], screen_h=_out[3],
        presenter_view=_presenter_view,
        all_monitors=_all_monitors,
        presenter_x=_pres[0], presenter_y=_pres[1], presenter_w=_pres[2], presenter_h=_pres[3],
        on_closed=on_closed,
        on_page=_on_pdf_page,
        view=view,
        fade=_pdf_fade,
    )
    # Held in a local from here: a Disarm queued on the main loop can run inside open() and clear _pdf_viewer.
    error = ""
    try:
        viewer.open()
    except Exception as exc:                                       # noqa: BLE001
        error = f"could not open PDF: {exc}"
        print(f"[player] {error}")
    if not error and viewer.closed:
        return                                  # closed while it was opening: whoever closed it has the deck
    if not error and viewer.page_count > 0:
        _emit("open_done", item_type="pdf", path=str(path))
        _emit("slide", current=viewer.current_page, count=viewer.page_count)
        return
    error = error or (f"could not open PDF: {viewer.open_error}" if viewer.open_error else "could not open PDF")
    try:
        viewer.close()                          # nothing of it stays on a screen
    except Exception:                                              # noqa: BLE001
        pass
    if _pdf_viewer is viewer:
        _pdf_viewer = None
    _emit("open_failed", item_type="pdf", path=str(path), error=error)


# ── Presenter View per deck (player.py's interface) ────────────────────────────────
# On Windows SlideQueue saves PowerPoint's Presenter View panes and Google's notes window. Neither is on
# the Mac yet. A PDF's presenter screen is SlideQueue's own window, so its view is saved here as well.

def set_view_sink(cb) -> None:
    """player.py reports PowerPoint's pane sizes here when a show ends. Never called on a Mac."""
    global _view_sink
    _view_sink = cb


def panes_wanted() -> str:
    """The deck whose pane sizes are still to be read at the end of its show: none on a Mac."""
    return ""


def notes_open() -> bool:
    """Whether the deck on the screen has notes on the presenter screen that Save view can read: on a Mac
    only a PDF with its presenter screen. Any thread."""
    if _current_type == "pdf":
        viewer = _pdf_viewer
        return bool(viewer is not None and viewer.has_presenter_screen())
    return False


def save_view(name: str) -> None:
    """Save the Presenter View of the deck on air, under *name*. The result comes as a "view_saved" event
    (see player.py). A PDF's and PowerPoint's are read; for Keynote and a web deck the event says it is not
    on the Mac yet."""
    if _current_type == "pptx":
        _enqueue(lambda: _do_save_deck_view(name))                # the deck is the worker's
    elif _current_type != "pdf":
        _emit("view_saved", name=name, text=None, error=SAVE_VIEW_NOT_HERE)
    elif threading.current_thread() is threading.main_thread() or _root_ref is None:
        _do_save_pdf_view(name)
    else:
        _root_ref.after(0, lambda: _do_save_pdf_view(name))       # the PDF's screen is a Tk window


def _do_save_deck_view(name: str) -> None:
    """PowerPoint's Presenter View as it is at the press: both dividers and the notes size. Worker thread."""
    d = _deck
    if d is not None and d.bundle_id != POWERPOINT_ID:            # a PowerPoint file playing in Keynote
        _emit("view_saved", name=name, text=None, error=SAVE_VIEW_NOT_HERE)
        return
    got, error = None, ""
    try:
        got = d.read_view() if d is not None else None
    except Exception as exc:                                       # noqa: BLE001
        error = user_message(exc, "PowerPoint") if isinstance(exc, ScriptError) else str(exc)
    if got is None and not error:
        error = NO_PRESENTER_VIEW
    _emit("view_saved", name=name, text=None, error=error, mac=got)


def _do_save_pdf_view(name: str) -> None:
    got, error = None, ""
    try:
        viewer = _pdf_viewer
        got = viewer.presenter_view_state() if viewer is not None else None
    except Exception as exc:                                       # noqa: BLE001
        got, error = None, str(exc)
    if got is None and not error:
        error = "The presenter screen is not open for this deck"
    _emit("view_saved", name=name, text=None, error=error, pdf=got)


# ── Windows-only parts of player.py's interface ────────────────────────────────
# The clicker hook, Esc for a web deck and the Google sign-in window are not on the Mac yet: these answer so.

def deck_handles_key(key: str) -> bool:
    return False


def web_deck_in_front() -> bool:
    return False


def begin_sign_in() -> Optional[str]:
    """Why the Google sign-in window can't open (None would mean it can)."""
    return SIGN_IN_NOT_ON_MAC


def end_sign_in() -> None:
    pass


def google_signed_in() -> bool:
    return False
