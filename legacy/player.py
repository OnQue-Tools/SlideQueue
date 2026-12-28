"""
player.py — Opens and closes each item type.

PowerPoint files  → win32com / PowerPoint.Application (STA worker thread)
Google Slides URLs → Selenium Chrome (positioned/fullscreen on target monitor)
PDF files         → pdf_viewer.PDFViewer (Toplevel, main thread only)

Thread safety
-------------
All COM (PowerPoint) operations are serialised through a single long-lived
worker thread that calls pythoncom.CoInitialize() once.  This prevents
cross-apartment COM errors.

PDF operations touch tkinter and MUST be called from the main thread.
call set_root(root) once at startup so _open_pdf() can create a Toplevel.

Extra dependencies (not in stdlib):
  undetected-chromedriver — pip install undetected-chromedriver
  selenium                — pip install selenium
  webdriver-manager       — pip install webdriver-manager
"""
from __future__ import annotations

import os
import pathlib
import queue
import threading
import webbrowser
import winreg
from typing import TYPE_CHECKING, Optional

import deck_views
import pv_input
import web_decks

if TYPE_CHECKING:
    import tkinter as tk
    from playlist import PlaylistItem






_root_ref: Optional["tk.Misc"] = None
_pdf_viewer: Optional[object] = None


_pptx_app = None
_pptx_presentation = None
_pptx_path = ""                    # the deck that is open, as the core named it
_pptx_ended_polls = 0              # idle polls in a row that found its show gone


_pptx_queue: queue.Queue = queue.Queue()
_pptx_thread: Optional[threading.Thread] = None
_pptx_thread_lock = threading.Lock()


_pptx_monitor: int = 1
_pptx_device_num: int = 1
_pptx_monitor_x: int = 0
_pptx_monitor_y: int = 0
_pptx_monitor_w: int = 1920
_pptx_monitor_h: int = 1080
_notes_monitor_w: int = 1920
_notes_monitor_h: int = 1080
_notes_monitor_x: int = 0
_notes_monitor_y: int = 0
_pptx_presenter_view: bool = True
_pdf_fade: float = 0.0                 # 1.15.0: the fade between a PDF's pages, in seconds (0 = a cut)
_all_monitors: list = []


_slides_driver = None
_slides_driver_profile: Optional[str] = None    # the profile _slides_driver was started with
_chrome_profile_path: Optional[str] = None
_slides_up = False                              # a Google Slides / web page is on the output screen
_signing_in = False                             # the Google sign-in window (google_signin.py) has the profile
_slides_lock = threading.RLock()                # one start of the automated Chrome at a time
_notes_up = False                               # Google's notes window is open for the deck on the screen
NOTES_CLOSED = "The speaker notes window is not open for this deck. Arm it again with Presenter View on, then save"


_current_type: str = ""



_live_slide: tuple = (0, 0)
# Bumped on every close, so a slide poll that started before the close can't report the old deck.
_slide_gen: int = 0




_event_cb = None


def set_event_callback(cb) -> None:
    """Register a callback invoked with event dicts, e.g. {'type':'open_done', ...}."""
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
        except Exception as exc:
            print(f"[player] event callback failed: {exc}")


def get_live_slide() -> tuple:
    """Return (current_1based, total) for the live presentation (0,0 if none/unknown)."""
    return _live_slide


def current_type() -> str:
    """Return the item_type of whatever is currently playing ('' if nothing)."""
    return _current_type






def set_root(root: "tk.Misc") -> None:
    """Store a reference to the tkinter root so PDFViewer can create Toplevels."""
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
    """Update display settings used for the next PPTX or PDF open."""
    global _pptx_monitor, _pptx_device_num, _pptx_monitor_x, _pptx_monitor_y, _pptx_monitor_w, _pptx_monitor_h
    global _pptx_presenter_view, _all_monitors
    global _notes_monitor_x, _notes_monitor_y, _notes_monitor_w, _notes_monitor_h
    _pptx_monitor = max(1, monitor_index)
    _pptx_device_num = device_num if device_num > 0 else max(1, monitor_index)
    _pptx_monitor_x = monitor_x
    _pptx_monitor_y = monitor_y
    _pptx_monitor_w = monitor_w or 1920
    _pptx_monitor_h = monitor_h or 1080
    _pptx_presenter_view = presenter_view
    if all_monitors is not None:
        _all_monitors = list(all_monitors)

    _notes_monitor_x = presenter_monitor_x
    _notes_monitor_y = presenter_monitor_y
    _notes_monitor_w = presenter_monitor_w or 1920
    _notes_monitor_h = presenter_monitor_h or 1080


def set_pdf_fade(seconds) -> None:
    """How a PDF goes from page to page on the audience screen: 0 is a cut, more is the length of the fade
    in seconds. Taken by the next PDF, and by the one on air. Main thread."""
    global _pdf_fade
    from pdf_viewer import fade_seconds
    _pdf_fade = fade_seconds(seconds)
    viewer = _pdf_viewer
    if viewer is not None and not viewer.closed:
        try:
            viewer.set_fade(_pdf_fade)
        except Exception as exc:                            # noqa: BLE001
            print(f"[player] the fade was not changed on the PDF on air: {exc}")


def output_rect() -> tuple:
    """The output (presentation) monitor as (x, y, width, height)."""
    return (_pptx_monitor_x, _pptx_monitor_y, _pptx_monitor_w, _pptx_monitor_h)


def set_chrome_profile(path: Optional[str]) -> None:
    """Set a dedicated Chrome user-data-dir for Google authentication.

    On first use, Chrome will open and the user must sign into Google.
    From then on SlideQueue can open any presentation that account can access.

    IMPORTANT: Chrome cannot run two windows from the same profile at the same
    time.  Use a dedicated folder (e.g. %LOCALAPPDATA%\\SlideQueue\\ChromeProfile),
    NOT the user's regular browsing profile.  If regular Chrome is open with
    that profile, Selenium will fail to launch.
    """
    global _chrome_profile_path
    _chrome_profile_path = path or None


def open_item(item: "PlaylistItem", on_pdf_closed=None, view: Optional[dict] = None) -> None:
    """
    Open *item*.

    * pptx / url → safe to call from any thread (pptx is queued to worker)
    * pdf        → MUST be called from the main thread

    *view* (1.11.0, PowerPoint only): the Presenter View this deck is shown with, {"split", "notes", "text"}
    as deck_views.Store.view_for gives it; None leaves Presenter View as PowerPoint has it.
    """
    global _current_type
    _current_type = item.item_type
    if item.item_type == "pptx":
        _enqueue_pptx(lambda: _open_pptx(item.path_or_url, view=view))
    elif item.item_type == "url":
        _open_url(item.path_or_url, view=view)
    elif item.item_type in ("html", "link"):
        # a page on this PC, or a link file: shown, turned and closed like any web deck
        _current_type = "url"
        if item.item_type == "html":
            where = pathlib.Path(item.path_or_url).resolve().as_uri()
        else:
            where = web_decks.link_in_file(item.path_or_url)
        if where is None:
            _emit("open_failed", item_type="url", path=item.path_or_url,
                  error=f"No web address in the link file {os.path.basename(item.path_or_url)}")
        else:
            # 1.12.0: a link file keeps its Google notes window's view; a page on this PC has none
            _open_url(where, view=view if item.item_type == "link" else None)
    elif item.item_type == "pdf":
        _open_pdf(item.path_or_url, on_closed=on_pdf_closed, view=view)
    else:
        print(f"[player] Unknown item type '{item.item_type}' for: {item.path_or_url}")


def close_pdf() -> None:
    """Close the PDF viewer.  MUST be called from the main thread."""
    global _pdf_viewer
    viewer, _pdf_viewer = _pdf_viewer, None     # taken out first: a window still here when it closes closed itself
    if viewer is not None:
        try:
            viewer.close()
        except Exception:
            pass


def close_pptx() -> None:
    """Queue a close command for the current PowerPoint presentation."""
    _enqueue_pptx(_do_close_pptx)


def close_current() -> None:
    """Close whichever item type is currently playing."""
    if _current_type == "pptx":
        close_pptx()
    elif _current_type == "url":
        _close_url()
    elif _current_type == "pdf":
        close_pdf()
    global _live_slide, _slide_gen
    _slide_gen += 1
    _live_slide = (0, 0)


# ---------------------------------------------------------------------------






def _handles_key(deck_type: str, key: str, fg_exe: str, fg_is_pdf: bool, web_in_front: bool) -> bool:
    """Whether the deck on screen is the window in front AND acts on *key* itself (clicker.py).
    The PDF window binds Left/Right/Space only, so a Page Down clicker never moved a PDF."""
    if deck_type == "pptx":
        return fg_exe.lower() == "powerpnt.exe"
    if deck_type == "url":
        return web_in_front
    if deck_type == "pdf":
        return fg_is_pdf and key in ("right", "left")
    return False


def _foreground() -> tuple:
    """(program file name, top-level window handle) of the window in front; ("", 0) when there is none."""
    import ctypes
    import os
    from ctypes import wintypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.GetForegroundWindow.restype = wintypes.HWND
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    fg = u32.GetForegroundWindow()
    if not fg:
        return "", 0
    exe, pid = "", wintypes.DWORD(0)
    u32.GetWindowThreadProcessId(wintypes.HWND(fg), ctypes.byref(pid))
    h = k32.OpenProcess(0x1000, False, pid.value)                     # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                exe = os.path.basename(buf.value)
        finally:
            k32.CloseHandle(h)
    return exe, int(fg)


def deck_handles_key(key: str) -> bool:
    """Main thread. Whether the deck on screen is in front and acts on *key* itself: see _handles_key."""
    exe, fg = _foreground()
    is_pdf = False
    if fg and _current_type == "pdf":
        import ctypes
        from ctypes import wintypes
        get_root = ctypes.windll.user32.GetAncestor
        get_root.restype, get_root.argtypes = wintypes.HWND, [wintypes.HWND, wintypes.UINT]
        v = _pdf_viewer
        for w in (getattr(v, "_window", None), getattr(v, "_presenter_win", None)):
            try:
                if w is not None and int(get_root(wintypes.HWND(w.winfo_id()), 2) or 0) == fg:    # GA_ROOT
                    is_pdf = True
            except Exception:
                pass
    return _handles_key(_current_type, key, exe, is_pdf, web_deck_in_front())


def slide_next() -> None:
    _slide_command("next")


def slide_prev() -> None:
    _slide_command("prev")


def slide_goto(n: int) -> None:
    _slide_command("goto", int(n))


def _slide_command(action: str, n: int = 0) -> None:
    t = _current_type
    if t == "pptx":
        _enqueue_pptx(lambda: _pptx_slide(action, n))
    elif t == "pdf":
        _pdf_slide(action, n)
    elif t == "url":
        threading.Thread(target=lambda: _url_slide(action, n), daemon=True).start()


def _pptx_slide(action: str, n: int) -> None:
    """Runs inside the pptx worker thread."""
    if _pptx_presentation is None:
        return
    try:
        view = _pptx_presentation.SlideShowWindow.View
        if action == "next":
            view.Next()
        elif action == "prev":
            view.Previous()
        elif action == "goto":
            view.GotoSlide(max(1, int(n)))
        try:
            _emit("slide", current=int(view.CurrentShowPosition),
                  count=int(_pptx_presentation.Slides.Count))
        except Exception:
            pass
    except Exception as exc:
        print(f"[player] pptx slide '{action}' failed: {exc}")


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
    except Exception as exc:
        print(f"[player] pdf slide '{action}' failed: {exc}")


def _url_slide(action: str, n: int) -> None:
    if not _slides_up:
        return
    try:
        with _slides_lock:                   # one command at a time: a Claude deck switches to its frame and back
            if _slides_up:
                web_decks.turn(_slides_driver, action, n)
    except Exception as exc:
        print(f"[player] url slide '{action}' failed: {exc}")


def shutdown(wait_s: float = 0.0) -> None:
    """
    Graceful shutdown: close open presentations and stop the pptx worker.
    Call this after the tkinter main loop exits.

    *wait_s* (1.11.0): wait that long for the worker to finish. The worker is a daemon thread, so without a
    wait the process may end before a saved deck's pane sizes have been read (see panes_wanted).
    """
    global _pv_stop
    _pv_stop = True                # 1.11.0: no further notch for the notes text; one in flight finishes
    _shutdown_url()
    _enqueue_pptx(_do_quit_pptx)   # close the deck AND quit the warm PowerPoint process
    _pptx_queue.put(None)  # poison pill — worker exits after draining queue
    worker = _pptx_thread
    if _pv_busy:                   # the worker is sending notches: cut off half way it would leave Ctrl down
        wait_s = max(wait_s, _PV_QUIT_WAIT_S)
    # 1.16.0: the worker is a daemon thread, so without a wait the process ended before PowerPoint was quit
    # and PowerPoint stayed open, empty (seen 2026-12-27). There is a worker only if PowerPoint was asked for;
    # the wait ends as soon as it has quit.
    wait_s = max(wait_s, _PPTX_QUIT_WAIT_S)
    if wait_s > 0 and worker is not None:
        worker.join(wait_s)


# ---------------------------------------------------------------------------
# PowerPoint worker thread
# ---------------------------------------------------------------------------

def _ensure_pptx_worker() -> None:
    global _pptx_thread
    with _pptx_thread_lock:
        if _pptx_thread is None or not _pptx_thread.is_alive():
            _pptx_thread = threading.Thread(
                target=_pptx_worker_loop, daemon=True, name="pptx-worker"
            )
            _pptx_thread.start()


def _enqueue_pptx(func) -> None:
    _ensure_pptx_worker()
    _pptx_queue.put(func)


_PPTX_POLL_S = 0.25
_PPTX_ENDED_POLLS = 3              # this many in a row (0.75 s) before the show counts as ended
_PPTX_GONE = (-2147023174, -2147417848)    # RPC_S_SERVER_UNAVAILABLE, RPC_E_DISCONNECTED: quit or crashed
_PPTX_QUIT_WAIT_S = 4.0            # how long closing SlideQueue waits for PowerPoint to quit, at most


def _poll_pptx_slide() -> None:
    """Runs inside the pptx worker thread when it is idle. A clicker, the keyboard or a mouse
    click in PowerPoint moves the slide without SlideQueue knowing, so read the position and
    report it when it changed (the remote, the window and other machines show it)."""
    global _pptx_ended_polls
    if _pptx_presentation is None or _current_type != "pptx":
        return
    gen = _slide_gen
    try:
        view = _pptx_presentation.SlideShowWindow.View
        pos = (int(view.CurrentShowPosition), int(_pptx_presentation.Slides.Count))
    except Exception:
        # The show ended (Esc in it, a click past the last slide, the deck or PowerPoint closed), or
        # PowerPoint is only busy (a dialog). 1.16.0: an ended show is told, so the deck is cleared and the
        # background comes back; until then SlideQueue kept it LIVE over an empty Output.
        _pptx_ended_polls = _pptx_ended_polls + 1 if _pptx_show_gone() else 0
        if _pptx_ended_polls == _PPTX_ENDED_POLLS and gen == _slide_gen:
            _emit("show_ended", item_type="pptx", path=_pptx_path)
        return
    _pptx_ended_polls = 0
    if gen == _slide_gen and pos != _live_slide:
        _emit("slide", current=pos[0], count=pos[1])


def _pptx_show_gone() -> bool:
    """True when PowerPoint itself says that no slide show runs, or is no longer there. False while it gives
    no answer (a dialog is open, it is busy): then nothing is known, and nothing is done."""
    try:
        return int(_pptx_app.SlideShowWindows.Count) == 0
    except Exception as exc:                                # noqa: BLE001
        return getattr(exc, "hresult", None) in _PPTX_GONE


def _pptx_worker_loop() -> None:
    """Runs in a dedicated thread.  COM is initialised once for this thread."""
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except ImportError:
        pass  # pythoncom not available; let calls fail naturally

    try:
        while True:
            try:
                cmd = _pptx_queue.get(timeout=_PPTX_POLL_S)
            except queue.Empty:
                _poll_pptx_slide()   # idle: pick up slide moves made in PowerPoint itself
                continue
            if cmd is None:          # poison pill
                break
            try:
                cmd()
            except Exception as exc:
                print(f"[pptx-worker] {exc}")
    finally:
        try:
            import pythoncom
            pythoncom.CoUninitialize()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# PowerPoint helpers (run inside worker thread)
# ---------------------------------------------------------------------------

def _set_pptx_presenter_view_registry(enable: bool) -> None:
    """Write PowerPoint's UsePresenterView to the Windows registry."""
    try:
        version = pv_input.office_version()
        if version is None:
            return
        opts_path = f"Software\\Microsoft\\Office\\{version}\\PowerPoint\\Options"
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, opts_path, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.SetValueEx(k, "UsePresenterView", 0, winreg.REG_DWORD, 1 if enable else 0)
    except Exception as exc:
        print(f"[player] Registry write failed: {exc}")


def _enum_pptx_hwnds() -> dict:
    """Return HWNDs of visible top-level PowerPoint windows, keyed by class.
    Returns dict: {'screenClass': [hwnd, ...], 'PPTFrameClass': [hwnd, ...]}
    """
    import ctypes, ctypes.wintypes
    result = {"screenClass": [], "PPTFrameClass": []}
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_size_t, ctypes.c_size_t)
    def _cb(hwnd, _):
        if ctypes.windll.user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
            cls = buf.value
            if cls in result:
                result[cls].append(hwnd)
        return True
    ctypes.windll.user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return result



def _enum_screen_class_hwnds() -> list:
    return _enum_pptx_hwnds()['screenClass']


def _chrome_major_version():
    """Best-effort major version of the installed Chrome, read fast from the registry (no Chrome
    launch). undetected-chromedriver's own auto-detect can be slow; giving it the version keeps the
    first Google Slides open quick while still tracking Chrome auto-updates. Returns int or None."""
    try:
        import winreg
        keys = (
            (winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Google\Chrome\BLBeacon"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Google Chrome"),
        )
        for hive, sub in keys:
            try:
                with winreg.OpenKey(hive, sub) as k:
                    for name in ("version", "Version"):
                        try:
                            val, _ = winreg.QueryValueEx(k, name)
                            return int(str(val).split(".")[0])
                        except Exception:
                            continue
            except Exception:
                continue
    except Exception:
        pass
    return None


def _force_foreground(hwnd) -> None:
    """Bring hwnd to the foreground *reliably*. Plain SetForegroundWindow is silently blocked by
    Windows' foreground lock unless the caller is already the foreground process (so remote-driven
    opens don't focus). Briefly attaching our input queue to the current foreground thread lifts
    that lock. Best-effort with a plain fallback."""
    try:
        import ctypes
        import win32gui, win32process, win32con
        user32 = ctypes.windll.user32
        cur = ctypes.windll.kernel32.GetCurrentThreadId()
        fg = win32gui.GetForegroundWindow()
        fg_thread = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        tgt_thread = win32process.GetWindowThreadProcessId(hwnd)[0]
        attached = []
        for t in {fg_thread, tgt_thread}:
            if t and t != cur:
                try:
                    if user32.AttachThreadInput(cur, t, True):
                        attached.append(t)
                except Exception:
                    pass
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            for t in attached:
                try:
                    user32.AttachThreadInput(cur, t, False)
                except Exception:
                    pass
    except Exception:
        try:
            import win32gui
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass


def _focus_slides_window() -> None:
    """Bring the Chrome *presentation* window (the one on the OUTPUT monitor) to the foreground.

    After presenter view opens there are two Chrome windows (slides + notes). Picking merely the
    largest can foreground the notes window when the presenter monitor is as big or bigger, which
    left the actual presentation hidden behind it — so prefer the window on the output monitor."""
    try:
        import win32gui, win32process
        candidates = []
        ours = getattr(_slides_driver, "browser_pid", None)     # not the operator's own Chrome windows

        def _cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1" \
                    and ours in (None, win32process.GetWindowThreadProcessId(hwnd)[1]):
                try:
                    x, y, r, b = win32gui.GetWindowRect(hwnd)
                    w, h = r - x, b - y
                    if w > 400 and h > 300 and x > -1500:  # on-screen only
                        candidates.append((hwnd, x, y, w, h))
                except Exception:
                    pass
            return True

        win32gui.EnumWindows(_cb, None)
        if not candidates:
            return

        def _score(c):
            _hwnd, x, y, w, h = c
            on_output = abs(x - _pptx_monitor_x) < 120 and abs(y - _pptx_monitor_y) < 120
            return (1 if on_output else 0, w * h)   # output-monitor window wins, else the largest

        _force_foreground(max(candidates, key=_score)[0])
    except Exception as exc:
        print(f"[player] _focus_slides_window: {exc}")


def _arrange_pptx_windows(show_hwnd: int = 0) -> None:
    """Identify and place the three PowerPoint windows on the right monitors.

    Called after ss.Run() when presenter view is enabled.
      PPTFrameClass  — editing window   → minimize
      the slideshow  — slideshow        → output monitor
      PodiumParent   — presenter view   → notes monitor

    `show_hwnd` is the slideshow window PowerPoint itself names (SlideShowWindow.HWND, from
    ss.Run()). With it, that window and ONLY that window goes to the output monitor; any other
    show window of the same PowerPoint is the presenter view, whatever its class. Telling them apart
    by class alone sent a presenter view that PowerPoint creates as a second `screenClass` window
    onto the slides display a second after it opened in the right place (2026-11-17). Windows of
    other programs are never touched.
    """
    try:
        import win32gui, win32con, time as _t
        show_pid = 0
        if show_hwnd:
            try:
                import win32process
                show_pid = win32process.GetWindowThreadProcessId(show_hwnd)[1]
            except Exception as exc:
                print(f"[player] PPTX arrange: slideshow handle unusable ({exc}) - going by class")
                show_hwnd = 0
        # Wait for PowerPoint to create its windows. Break as soon as the slideshow is up (that's
        # all the show needs); give the presenter window only a short grace so a missing/renamed
        # PodiumParent can't stall every switch for the full 10 s.
        _slideshow_seen = -1
        for _i in range(50):
            _t.sleep(0.2)
            edit_windows = []
            slideshow_windows = []
            presenter_windows = []

            def _enum(hwnd, _):
                if not win32gui.IsWindowVisible(hwnd):
                    return
                cls = win32gui.GetClassName(hwnd)
                title = win32gui.GetWindowText(hwnd)
                x, y, r, b = win32gui.GetWindowRect(hwnd)
                w, h = r - x, b - y
                if w < 200 or h < 200:
                    return
                if show_pid and win32process.GetWindowThreadProcessId(hwnd)[1] != show_pid:
                    return                                  # not this PowerPoint
                info = {"hwnd": hwnd, "class": cls, "title": title,
                        "x": x, "y": y, "w": w, "h": h}
                if cls == "PPTFrameClass":
                    edit_windows.append(info)
                elif show_hwnd:
                    if hwnd == show_hwnd:
                        slideshow_windows.append(info)
                    elif cls in ("screenClass", "PodiumParent"):
                        presenter_windows.append(info)  # the other show window IS the presenter view
                elif cls == "screenClass":
                    slideshow_windows.append(info)
                elif cls == "PodiumParent":
                    presenter_windows.append(info)

            win32gui.EnumWindows(_enum, None)
            if slideshow_windows and presenter_windows:
                break
            if slideshow_windows:
                if _slideshow_seen < 0:
                    _slideshow_seen = _i
                elif _i - _slideshow_seen >= 8:       # ~1.6 s grace for the presenter window
                    break

        print(f"[player] PPTX arrange: edit={len(edit_windows)} "
              f"slideshow={len(slideshow_windows)} presenter={len(presenter_windows)}")
        for kind, lst in [("edit", edit_windows), ("slideshow", slideshow_windows),
                          ("presenter", presenter_windows)]:
            for item in lst:
                print(f"  [{kind}] {item['class']!r} '{item['title']}' "
                      f"@ ({item['x']},{item['y']}) {item['w']}x{item['h']}")

        # 1. Minimize all edit windows so they stop surfacing
        for item in edit_windows:
            try:
                win32gui.ShowWindow(item["hwnd"], win32con.SW_MINIMIZE)
            except Exception as exc:
                print(f"[player] Could not minimize edit window: {exc}")

        # 2. Move slideshow window to the OUTPUT monitor — ONE window. With no handle from PowerPoint
        # and several screenClass windows up, which is the slideshow can't be known: leave them all
        # where PowerPoint put them (it places both right) rather than send its presenter view onto
        # the slides display.
        if not show_hwnd and len(slideshow_windows) > 1:
            print(f"[player] PPTX arrange: {len(slideshow_windows)} screenClass windows and no "
                  f"slideshow handle - leaving them where PowerPoint put them")
            slideshow_windows = []
        for item in slideshow_windows:
            try:
                win32gui.SetWindowPos(
                    item["hwnd"], win32con.HWND_TOP,
                    _pptx_monitor_x, _pptx_monitor_y,
                    _pptx_monitor_w, _pptx_monitor_h,
                    win32con.SWP_SHOWWINDOW,
                )
            except Exception as exc:
                print(f"[player] Could not move slideshow: {exc}")

        # 3. Move presenter view window to the NOTES monitor
        for item in presenter_windows:
            try:
                win32gui.SetWindowPos(
                    item["hwnd"], win32con.HWND_TOP,
                    _notes_monitor_x, _notes_monitor_y,
                    _notes_monitor_w, _notes_monitor_h,
                    win32con.SWP_SHOWWINDOW,
                )
            except Exception as exc:
                print(f"[player] Could not move presenter view: {exc}")
            # Force PowerPoint to recalculate its layout by briefly shrinking
            # the window then restoring it — fixes blank white rendering after move
            try:
                import time as _t
                win32gui.SetWindowPos(
                    item["hwnd"], win32con.HWND_TOP,
                    _notes_monitor_x, _notes_monitor_y,
                    _notes_monitor_w - 50, _notes_monitor_h - 50,
                    win32con.SWP_SHOWWINDOW,
                )
                _t.sleep(0.3)
                win32gui.SetWindowPos(
                    item["hwnd"], win32con.HWND_TOP,
                    _notes_monitor_x, _notes_monitor_y,
                    _notes_monitor_w, _notes_monitor_h,
                    win32con.SWP_SHOWWINDOW,
                )
                _t.sleep(0.3)
                win32gui.InvalidateRect(item["hwnd"], None, True)
                win32gui.UpdateWindow(item["hwnd"])
            except Exception as exc:
                print(f"[player] Could not redraw presenter view: {exc}")

        # Re-focus the slideshow so the slide remote works
        for item in slideshow_windows:
            _force_foreground(item["hwnd"])

    except Exception as exc:
        print(f"[player] _arrange_pptx_windows failed: {exc}")


def _get_pptx_app():
    """Return a live PowerPoint.Application, reusing the warm instance when possible.

    Launching POWERPNT.exe cold costs several seconds, so we keep the process alive
    between decks and only relaunch if the previous instance has died. Runs on the
    pptx worker thread (COM is initialised there)."""
    global _pptx_app
    import win32com.client
    if _pptx_app is not None:
        try:
            _ = _pptx_app.Presentations.Count      # cheap liveness probe
            return _pptx_app
        except Exception:
            _pptx_app = None                       # instance gone — relaunch below
    _pptx_app = win32com.client.Dispatch("PowerPoint.Application")
    return _pptx_app


def prewarm_pptx() -> None:
    """Start PowerPoint in the background so the FIRST deck opens fast too (see queue_holds). Best effort: a
    PC without PowerPoint just says so in the log. A PowerPoint started this way has no window; one that was
    already running may be the operator's own, with their work in it, so its window is never touched here."""
    def _warm():
        try:
            _get_pptx_app()
        except Exception as exc:
            print(f"[player] PowerPoint was not started ahead of the first deck: {exc}")
    _enqueue_pptx(_warm)


def _show_left_to_right(presentation) -> None:
    """Show the deck left-to-right whatever direction it was saved with.

    A deck made right-to-left reverses the clicker (forward goes back). LayoutDirection is the direction
    of PowerPoint's interface, not of the slide text, and it is changed in memory only: the file is never
    saved. A deck that is already left-to-right is left untouched; a PowerPoint that refuses is ignored."""
    try:
        if int(presentation.LayoutDirection) != 1:     # 1 = ppDirectionLeftToRight
            presentation.LayoutDirection = 1
            print("[player] PPTX: deck was right-to-left, showing it left-to-right")
    except Exception as exc:
        print(f"[player] PPTX: could not set the deck's direction (ignored): {exc}")


_PV_WAIT_S = 1.0        # how long to wait for the Presenter View window before giving the notes text up


def _show_running() -> bool:
    """Whether this deck's slide show is up in PowerPoint. Asked of the show itself, not of its window handle:
    PowerPoint does not hand that to SlideQueue's kind of connection (SlideShowWindow.HWND fails with "Member
    not found" on 64-bit Office; found on 2026-12-23, when every Save view was refused because of it)."""
    try:
        int(_pptx_presentation.SlideShowWindow.View.CurrentShowPosition)
        return True
    except Exception:
        return False


def _presenter_window() -> Optional[tuple]:
    """(hwnd, (x, y, w, h)) of this show's Presenter View window, waiting up to _PV_WAIT_S for it; or None.
    None at once when the show is not running: a Presenter View left over from a show started by hand in
    PowerPoint is not this deck's."""
    import time as _t
    if not _show_running():
        return None
    deadline = _t.monotonic() + _PV_WAIT_S
    while True:
        found = pv_input.find_presenter_window()
        if found is not None or _t.monotonic() >= deadline:
            return found
        _t.sleep(0.2)


_PV_QUIT_WAIT_S = 3.0   # how long closing SlideQueue waits for the worker while it is sending notches
_pv_busy = False        # the worker is inside a Load or a Save count (the pointer and Ctrl are borrowed)
_pv_stop = False        # SlideQueue is closing: send no further notch


def view_busy() -> bool:
    """Whether the worker is setting or counting the notes text right now."""
    return _pv_busy


def _output_screen(presenter_hwnd: int) -> tuple:
    """(x, y, w, h) of the screen the show is on, in the units the pointer is in. Asked of Windows for the
    slide show window of the same PowerPoint; the stored monitor rectangle is the fallback."""
    try:
        show = pv_input.find_show_window(presenter_hwnd)
        rect = pv_input.monitor_rect(show) if show else None
        if rect is not None:
            return rect
    except Exception:
        pass
    return output_rect()


def _notes_target():
    """Where notches go: (hwnd, point, rect, the output screen), or the reason there is nowhere to send them.
    Call inside pv_input.physical_pixels()."""
    found = _presenter_window()
    if found is None:
        return _no_presenter_reason()
    mirrored = pv_input.office_mirrored(_pptx_app)
    if mirrored is None:                   # a guess could aim at the side the current slide is on
        return deck_views.SIDE
    hwnd, rect = found
    return (hwnd, pv_input.aim_point(rect, mirrored), rect, _output_screen(hwnd))


def _send_notch(hwnd: int, point: tuple, direction: int) -> bool:
    """One notch, unless SlideQueue is closing."""
    return (not _pv_stop) and pv_input.notch(hwnd, point, direction)


def _apply_notes_level(level: int) -> None:
    """Set the notes text of Presenter View to *level* (0..8). Runs on the worker thread, after the deck is on
    air. PowerPoint does not say which size the notes are on, so the pointer goes to the notes and Ctrl + wheel
    notches go to one end of the ladder and count back (deck_views.notches_to). Never raises."""
    global _pv_busy
    _pv_busy = True
    try:
        with pv_input.physical_pixels():
            target = _notes_target()
            if isinstance(target, str):
                print(f"[player] PPTX: the notes text is left as it is ({target})")
                return
            hwnd, point, _rect, screen = target
            with pv_input.pointer_at(point, screen):
                for direction in deck_views.notches_to(level):
                    if not _send_notch(hwnd, point, direction):
                        print("[player] PPTX: the notes text was not set (Presenter View is covered, "
                              "or SlideQueue is closing)")
                        return
        print(f"[player] PPTX: notes text set to size {int(level) + 1} of {deck_views.LEVELS}")
    except Exception as exc:
        print(f"[player] PPTX: could not set the notes text (ignored): {exc}")
    finally:
        _pv_busy = False


# ── Save view (1.11.0) ─────────────────────────────────────────────────────────────────────────────────────

NOT_ON_SCREEN = "Presenter View is not on screen"
NO_SHOW = "The slide show is not running in PowerPoint. Arm the deck again, then save"


def _no_presenter_reason() -> str:
    """Why there is no Presenter View window to work on, with what was seen: the installed app has no log."""
    if not _show_running():                 # it was ended in PowerPoint (Esc); SlideQueue cannot see that
        return NO_SHOW
    seen = pv_input.describe_windows()
    return NOT_ON_SCREEN + (f" (PowerPoint shows: {seen})" if seen else "")

_panes_wanted: str = ""         # the deck (by name) whose pane sizes are to be read when its show ends
_view_sink = None               # cb(name, split, notes): where those pane sizes go; called on the worker thread

_PANES_WAIT_S = 1.0             # how long PowerPoint is given to write the pane sizes after the show ends
_fresh_panes = None             # (deck key, split, notes) collected at the last show end, for a Reload at once

_CHANGE_WAIT_S = 0.5            # how long the notes are given to show a change after a notch
_CHANGE_POLL_S = 0.06
_SETTLE_WAIT_S = 0.8            # how long a change is given to finish drawing; still changing then = a video
_STILL_WAIT_S = 1.2             # how long the picture is given to hold still before the count starts
_STILL_GAP_S = 0.15             # between two pictures that must be the same
_POINTER_SETTLE_S = 0.15        # after the pointer arrives on the notes (a scrollbar may light up under it)


def set_view_sink(cb) -> None:
    """Register cb(name, split, notes), called ON THE WORKER THREAD with a saved deck's pane sizes when its
    show ends (PowerPoint writes them only then)."""
    global _view_sink
    _view_sink = cb


def panes_wanted() -> str:
    """The name of the deck whose pane sizes are still to be read at the end of its show ("" = none)."""
    return _panes_wanted


def save_view(name: str) -> None:
    """Save the Presenter View of the deck on air, under *name*. Any thread; the result comes as a
    "view_saved" event: {"name", "text": level or None, "error": "" or the reason nothing was saved}, and for
    a web deck (1.12.0, Google Slides) "web": {"zoom", "split"} as read off its notes window, or None; for a
    PDF (1.13.0) "pdf": {"split", "notes"?, "text"?} as its presenter screen is at this moment, or None."""
    if _current_type == "pdf":
        # the PDF's screen is a Tk window: it is read on the main thread (where the core calls from)
        if threading.current_thread() is threading.main_thread() or _root_ref is None:
            _do_save_pdf_view(name)
        else:
            _root_ref.after(0, lambda: _do_save_pdf_view(name))
    elif _current_type == "url":
        threading.Thread(target=_do_save_web_view, args=(name, _slide_gen), daemon=True,
                         name="save-web-view").start()
    else:
        _enqueue_pptx(lambda: _do_save_view(name))


def notes_open() -> bool:
    """Whether the deck on the screen has its notes on the presenter screen, to be saved: Google's notes
    window for a web deck, the whole presenter screen for a PDF (1.13.0). Any thread."""
    if _current_type == "pdf":
        viewer = _pdf_viewer
        return bool(viewer is not None and viewer.has_presenter_screen())
    return bool(_slides_up and _notes_up)


def _do_save_pdf_view(name: str) -> None:
    """Read the presenter screen of the PDF on air and answer with a "view_saved" event. Main thread."""
    got, error = None, ""
    try:
        viewer = _pdf_viewer
        got = viewer.presenter_view_state() if viewer is not None else None
    except Exception as exc:                                # noqa: BLE001
        got, error = None, str(exc)
    if got is None and not error:
        error = "The presenter screen is not open for this deck"
    _emit("view_saved", name=name, text=None, error=error, pdf=got)


def _do_save_web_view(name: str, gen: Optional[int] = None) -> None:
    """Read the notes window of the Google deck on the screen and answer with a "view_saved" event. *gen*:
    _slide_gen at the press; the deck it was pressed for must still be the one on the screen."""
    got, error = None, ""
    try:
        with _slides_lock:                   # not while a slide key is sent, or a deck is opened or closed
            if gen is not None and gen != _slide_gen:
                error = "The deck went off air before its view was read. Save again"
            elif _slides_driver is None or not notes_open():
                error = NOTES_CLOSED
            else:
                got = web_decks.read_notes_view(_slides_driver)
                if got is None:
                    error = NOTES_CLOSED
    except Exception as exc:
        got, error = None, f"The speaker notes window did not answer ({str(exc)[:120]}). Save again"
    _emit("view_saved", name=name, text=None, error=error, web=got)


def _slide_has_notes(slide) -> bool:
    """Whether the slide's notes page has text in its body placeholder."""
    try:
        for shape in slide.NotesPage.Shapes:
            try:
                if int(shape.Type) == 14 and int(shape.PlaceholderFormat.Type) == 2:      # placeholder, body
                    if str(shape.TextFrame.TextRange.Text).strip():
                        return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def _still_picture(box: tuple):
    """A picture of *box* once two in a row are the same; None when it will not hold still (a video, an
    animation). A scrollbar fading in under the pointer is waited out."""
    import time as _t
    deadline = _t.monotonic() + _STILL_WAIT_S
    picture = pv_input.grab(box)
    while True:
        _t.sleep(_STILL_GAP_S)
        again = pv_input.grab(box)
        if not pv_input.differs(picture, again):
            return again
        if _t.monotonic() >= deadline:
            return None
        picture = again


def _count_notes_level(target: tuple) -> tuple:
    """Read the notes text level off the screen: (level, "") or (None, reason). The pointer goes to the notes,
    Ctrl + wheel notches go up until the picture stops changing, and come back down. A picture that moves by
    itself cannot be counted on: the count is refused before it starts, or given up when it starts moving."""
    import time as _t
    global _pv_busy
    hwnd, point, rect, screen = target
    box = pv_input.band(rect)
    _pv_busy = True
    try:
        with pv_input.pointer_at(point, screen):
            _t.sleep(_POINTER_SETTLE_S)
            start = _still_picture(box)
            if start is None:
                return None, deck_views.MOVING
            last = [start]

            def changed():
                """True: the picture changed and came to rest. False: it did not change. None: it changed and
                will not come to rest (something else is moving)."""
                deadline = _t.monotonic() + _CHANGE_WAIT_S
                while True:
                    picture = pv_input.grab(box)
                    if pv_input.differs(last[0], picture):
                        settle = _t.monotonic() + _SETTLE_WAIT_S   # the text may still be redrawing
                        while True:
                            _t.sleep(_CHANGE_POLL_S)
                            again = pv_input.grab(box)
                            if not pv_input.differs(picture, again):
                                break
                            if _t.monotonic() >= settle:
                                return None
                            picture = again
                        last[0] = picture
                        return True
                    if _t.monotonic() >= deadline:
                        return False
                    _t.sleep(_CHANGE_POLL_S)

            return deck_views.count_level(lambda d: _send_notch(hwnd, point, d), changed)
    finally:
        _pv_busy = False


def _do_save_view(name: str) -> None:
    """Runs inside the pptx worker thread. Never raises: the answer is always a "view_saved" event."""
    global _panes_wanted

    def done(text=None, error: str = "") -> None:
        _emit("view_saved", name=name, text=text, error=error)

    try:
        pres = _pptx_presentation
        if pres is None:
            return done(error=NO_SHOW)
        with pv_input.physical_pixels():
            if _presenter_window() is None:
                return done(error=_no_presenter_reason())
            if not _slide_has_notes(pres.SlideShowWindow.View.Slide):
                count = int(pres.Slides.Count)
                if any(_slide_has_notes(pres.Slides.Item(i)) for i in range(1, count + 1)):
                    return done(error=deck_views.NO_NOTES)
                _panes_wanted = name                # a deck with no notes anywhere: its panes only
                return done()
            target = _notes_target()
            if isinstance(target, str):
                return done(error=target)
            level, reason = _count_notes_level(target)
        if level is None:
            return done(error=reason)
        _panes_wanted = name
        done(text=level)
    except Exception as exc:
        print(f"[player] PPTX: Save view failed: {exc}")
        done(error=f"could not save the view: {exc}")


def _collect_panes(name: str, before) -> None:
    """The show of a saved deck has ended: read the pane sizes PowerPoint has just written and hand them over.
    *before*: the values read before the show was ended, to see the new ones arrive."""
    import time as _t
    global _fresh_panes
    try:
        deadline = _t.monotonic() + _PANES_WAIT_S
        while True:
            now = pv_input.read_panes()
            if (now is not None and now != before) or _t.monotonic() >= deadline:
                break
            _t.sleep(0.1)
        if now is None:
            print(f"[player] PPTX: no pane sizes to save for {name}")
            return
        # A Reload of this deck may already be queued, with the view the core knew before these arrived.
        _fresh_panes = (deck_views.deck_key(name), now[0], now[1])
        cb = _view_sink
        if cb is not None:
            cb(name, now[0], now[1])
    except Exception as exc:
        print(f"[player] PPTX: could not save the pane sizes of {name}: {exc}")


def _open_pptx(path: str, view: Optional[dict] = None) -> None:
    import os
    global _pptx_app, _pptx_presentation, _fresh_panes, _pptx_path, _pptx_ended_polls
    _do_close_pptx()   # close any existing presentation first
    _pptx_path, _pptx_ended_polls = str(path), 0
    fresh, _fresh_panes = _fresh_panes, None      # pane sizes that close has just collected, if any
    # Ensure absolute path with backslashes — required by PowerPoint COM
    abs_path = os.path.normpath(os.path.abspath(str(path)))
    try:
        _pptx_app = _get_pptx_app()                # reuse the warm instance when possible
        _pptx_app.Visible = True
        # Use positional args: Open(FileName, ReadOnly, Untitled, WithWindow)
        # Named keyword args are unreliable with late-binding COM dispatch
        _pptx_presentation = _pptx_app.Presentations.Open(
            abs_path, False, False, True
        )
        _show_left_to_right(_pptx_presentation)

        ss = _pptx_presentation.SlideShowSettings
        print(f"[player] PPTX: monitor={_pptx_monitor}, presenter_view={_pptx_presenter_view}")
        print(f"[player] PPTX: about to call ss.Run()")
        ss.ShowType = 1                    # ppShowTypeSpeaker — full presenter control
        try:
            ss.DisplayMonitor = _pptx_monitor  # 1-based monitor position index
        except Exception as exc:
            print(f"[player] PPTX: DisplayMonitor not supported (ignored): {exc}")
        # MsoTriState: msoTrue = -1, msoFalse = 0  (Python's True/False = 1/0 is wrong)
        if _pptx_presenter_view:
            try:
                ss.ShowPresenterView = -1  # msoTrue
            except Exception as exc:
                print(f"[player] ShowPresenterView not supported: {exc}")
        else:
            try:
                ss.ShowPresenterView = 0   # msoFalse
            except Exception:
                pass
        # Force app-level presenter view setting via registry before Run()
        _set_pptx_presenter_view_registry(_pptx_presenter_view)
        # 1.11.0: this deck's pane sizes. PowerPoint reads them as the show starts.
        with_view = view is not None and _pptx_presenter_view
        if with_view:
            try:
                split, notes = view["split"], view["notes"]
                if fresh is not None and fresh[0] == deck_views.deck_key(path):
                    # Save, then Reload of the same deck: *view* was worked out before the show that was just
                    # closed gave its pane sizes. Those are the rehearsed ones.
                    split, notes = fresh[1], fresh[2]
                pv_input.write_panes(split, notes)
            except Exception as exc:
                print(f"[player] PPTX: could not set the pane sizes (ignored): {exc}")

        ssw = ss.Run()
        print(f"[player] PPTX: ss.Run() completed")

        if _pptx_presenter_view:
            # The slideshow window by PowerPoint's own word: only it goes to the output monitor.
            show_hwnd = 0
            try:
                show_hwnd = int(ssw.HWND)
            except Exception as exc:
                print(f"[player] PPTX: no slideshow handle from PowerPoint ({exc})")
            _arrange_pptx_windows(show_hwnd)

        _emit("open_done", item_type="pptx", path=str(path))
        try:
            show_view = _pptx_presentation.SlideShowWindow.View
            _emit("slide", current=int(show_view.CurrentShowPosition),
                  count=int(_pptx_presentation.Slides.Count))
        except Exception:
            pass
        # 1.11.0: this deck's notes text, once it is on air (Arm is not made slower by it).
        if with_view:
            try:
                _apply_notes_level(int(view["text"]))
            except Exception as exc:
                print(f"[player] PPTX: could not set the notes text (ignored): {exc}")
    except Exception as exc:
        print(f"[player] Failed to open PPTX '{path}': {exc}")
        _emit("open_failed", item_type="pptx", path=str(path), error=str(exc))


_warm_seen = 0                                  # PowerPoint decks in the queue at the last look


def queue_holds(pptx_decks: int) -> None:
    """The queue holds *pptx_decks* PowerPoint decks (told on every state the core publishes). When one comes
    in, PowerPoint is started in the background, so that it is running by the time a deck is armed.

    1.16.0. Measured on 2026-12-27 (two screens, Presenter View, a small deck): PowerPoint was started only
    at the first Arm, and that deck had its slide on the output screen after 5.4 s and was LIVE after 9.5 s,
    against 0.7 s and 2.6 s once PowerPoint ran. It is asked again for every further deck: if PowerPoint was
    closed meanwhile it is started again, if it runs nothing happens."""
    global _warm_seen
    more = pptx_decks > _warm_seen
    _warm_seen = pptx_decks
    if more:
        prewarm_pptx()


def _do_close_pptx() -> None:
    global _pptx_app, _pptx_presentation, _panes_wanted
    # 1.11.0: a deck whose view was saved in this run gives its pane sizes now. PowerPoint writes them as the
    # show ends, and the next deck's are written only after this function returns.
    wanted, before = _panes_wanted, None
    _panes_wanted = ""
    if wanted:
        try:
            before = pv_input.read_panes()
        except Exception:
            before = None
    if _pptx_presentation is not None:
        try:
            ssw = _pptx_presentation.SlideShowWindow
            if ssw is not None:
                ssw.View.Exit()
        except Exception:
            pass
        try:
            _pptx_presentation.Close()
        except Exception:
            pass
        _pptx_presentation = None
    if wanted:
        _collect_panes(wanted, before)

    # Keep the PowerPoint process warm for the next deck instead of quitting it: a cold relaunch costs
    # seconds. The held COM reference keeps it. If the instance has died, drop the reference so the next open
    # relaunches cleanly. (Full Quit happens only on app shutdown.)
    #
    # Until 1.16.0 build 6 the empty editor window was also hidden here (Visible = False). PowerPoint refuses
    # that ("Hiding the application window is not allowed"), and the refusal was taken for a dead instance:
    # the reference was dropped after every deck and before the first one. Dropped, a PowerPoint that has shown
    # nothing yet quits (2.5 s) and the first deck started it again; one that has shown a deck stayed open,
    # empty, after SlideQueue was closed. Measured 2026-12-27, see test_pptx_warm.py.
    if _pptx_app is not None:
        try:
            _ = _pptx_app.Presentations.Count       # liveness only
        except Exception:
            _pptx_app = None


def _do_quit_pptx() -> None:
    """Quit the warm PowerPoint instance, only on app shutdown, and only when nothing else is open in it:
    there is one PowerPoint per PC, so a presentation the operator opened themselves is in this same one
    (1.16.0; before, closing SlideQueue quit PowerPoint with whatever was open in it)."""
    global _pptx_app
    _do_close_pptx()
    if _pptx_app is not None:
        try:
            if _pptx_app.Presentations.Count == 0:
                _pptx_app.Quit()
            else:
                print("[player] PowerPoint is left running: another presentation is open in it")
        except Exception:
            pass
        _pptx_app = None


# ---------------------------------------------------------------------------



_PARKED = (-2000, -2000, 800, 600)              # where the warm browser waits, off every screen


def web_deck_in_front() -> bool:
    """Whether a web deck is on the output and its Chrome is the window in use. Any thread."""
    if not _slides_up:
        return False
    try:
        import win32gui, win32process
        pid = win32process.GetWindowThreadProcessId(win32gui.GetForegroundWindow())[1]
        return pid == _slides_driver.browser_pid
    except Exception:
        return False


def _close_url() -> None:
    """Park the Chrome driver off-screen (keeps it warm for the next Slides item)."""
    global _slides_driver, _slides_up, _notes_up
    _slides_up = _notes_up = False
    # 1.12.0: under the lock. A Save view may be reading the notes window, with the driver switched to it:
    # parking and blanking then would hit the notes window and leave the slide on the output.
    with _slides_lock:
        if _slides_driver is not None:
            try:
                web_decks.place(_slides_driver, _PARKED)
                _slides_driver.get("about:blank")
            except Exception:

                try:
                    _slides_driver.quit()
                except Exception:
                    pass
                _slides_driver = None


def _shutdown_url() -> None:
    """Fully quit the Chrome driver: on app shutdown, or when it has to let go of its profile."""
    global _slides_driver, _slides_up, _notes_up
    _slides_up = _notes_up = False
    with _slides_lock:                       # 1.12.0: not while a Save view is reading the notes window
        if _slides_driver is not None:
            try:
                _slides_driver.quit()
            except Exception:
                pass
            _slides_driver = None


def _start_slides_driver() -> None:
    """Start the automated Chrome on the current profile, as _slides_driver."""
    global _slides_driver, _slides_driver_profile
    import undetected_chromedriver as uc

    opts = uc.ChromeOptions()
    opts.add_argument("--disable-infobars")
    opts.add_argument("--kiosk")             # or Chrome writes "To exit full screen..." over the first slide
    profile = _chrome_profile_path
    if profile:
        opts.add_argument(f"--user-data-dir={profile}")

    # Target the installed Chrome version (detected fast from the registry). Passing it keeps
    # the first open quick and, unlike a hard-coded pin, tracks Chrome's auto-updates.
    _slides_driver = uc.Chrome(options=opts, use_subprocess=True, version_main=_chrome_major_version())
    _slides_driver_profile = profile


def begin_sign_in() -> Optional[str]:
    """The Google sign-in window is about to open: let go of the profile. Returns why not, or None."""
    global _signing_in
    with _slides_lock:
        if _signing_in:
            return "The sign-in window is already open."
        if _slides_up:
            return "Clear the screen first: a Google Slides deck is on it."
        _signing_in = True
        _shutdown_url()
        return None


def end_sign_in() -> None:
    global _signing_in
    _signing_in = False


def google_signed_in() -> bool:
    """Whether the automated Chrome's profile holds a signed-in Google account."""
    try:
        cookies = _slides_driver.execute_cdp_cmd("Network.getAllCookies", {})["cookies"]
    except Exception:
        return False
    return any(c.get("name") == "SID" and str(c.get("domain", "")).endswith("google.com") for c in cookies)


def warm_up_slides_browser() -> None:
    """Pre-launch the Chrome driver so the first Google Slides open is instant.

    Parks the window off-screen.  Call from a background daemon thread.
    """
    with _slides_lock:
        if _slides_driver is None and not _signing_in:
            _warm_up()


def _warm_up() -> None:
    global _slides_driver
    try:
        _start_slides_driver()
        web_decks.place(_slides_driver, _PARKED)
        _slides_driver.get("about:blank")
        print("[player] browser warmed up")
    except Exception as exc:
        print(f"[player] warm-up failed: {exc}")
        _slides_driver = None


def _open_url(url: str, view: Optional[dict] = None) -> None:
    """Open a URL in a positioned/fullscreen Chrome window via undetected-chromedriver. *view* (1.12.0): the
    saved view of a Google deck's notes window, {"zoom"?, "split"?}, or None to leave it as Google opens it."""
    if _signing_in:
        _emit("open_failed", item_type="url", path=url,
              error="The Google sign-in window is open on this PC: finish signing in and close it first")
        return
    with _slides_lock:
        _show_url(url, view)


def _show_url(url: str, view: Optional[dict] = None) -> None:
    global _slides_up

    # The browser keeps the profile it was started with: another one chosen since needs a new browser.
    if _slides_driver is not None and _slides_driver_profile != _chrome_profile_path:
        _shutdown_url()

    for warm in (True, False):
        if warm and _slides_driver is None:
            continue
        try:
            if not warm:
                _start_slides_driver()
            problem = _present_url(url, view)
        except Exception as exc:
            print(f"[player] {'Warm driver reuse' if warm else 'Opening'} failed for '{url}': {exc}")
            _shutdown_url()                  # it holds the profile, and may have left a window on the screen
            problem = str(exc)
            if warm:
                continue
        if problem:
            _emit("open_failed", item_type="url", path=url, error=problem)
        else:
            _slides_up = True
            _emit("open_done", item_type="url", path=url)
        return


def _present_url(url: str, view: Optional[dict] = None) -> Optional[str]:
    """Load `url` off-screen, then show it full-screen on the output. Returns why it can't be shown, or None."""
    global _notes_up
    _notes_up = False
    d = _slides_driver
    output = output_rect()
    notes = (_notes_monitor_x, _notes_monitor_y, _notes_monitor_w, _notes_monitor_h)
    web_decks.place(d, _PARKED)
    d.get(web_decks.address(web_decks.follow(url)))
    slides = web_decks.address(d.current_url)
    if not d.current_url.startswith(slides):
        d.get(slides)                        # a short link (canva.link, bit.ly) led to a deck
    problem = web_decks.account_needed(d)
    if problem:
        _close_url()
        return problem
    if web_decks.fill_with_deck(d):
        web_decks.present(d, from_the_start="#slide-" not in url)
    notes_shown = False
    if _pptx_presenter_view and notes[:2] != output[:2] and web_decks.is_google(d.current_url):
        notes_shown = web_decks.open_notes(d, notes)
        if not notes_shown:
            print("[player] Slides: no notes window appeared")
    try:
        web_decks.right_is_next(d)           # 1.16.0: Google's arrows in a right-to-left page; never stops the deck
    except Exception as exc:
        print(f"[player] Slides: the arrow keys were left as Google has them: {exc}")
    web_decks.place(d, output, "fullscreen")
    _focus_slides_window()
    _notes_up = bool(notes_shown)
    if notes_shown and view:                 # 1.12.0: after the slide is on the output; never stops the deck
        try:
            if not web_decks.apply_notes_view(d, view):
                print(f"[player] Slides: the saved view was not fully reached ({view})")
        except Exception as exc:
            print(f"[player] Slides: the saved view was not applied: {exc}")
    return None


# ---------------------------------------------------------------------------
# PDF helper (main thread only)
# ---------------------------------------------------------------------------

def _on_pdf_page(current: int, count: int) -> None:
    """The PDF viewer turned a page — its own keys or a command. Main thread."""
    if (current, count) != _live_slide:
        _emit("slide", current=current, count=count)


def _open_pdf(path: str, on_closed=None, view: Optional[dict] = None) -> None:
    """Create and show a PDFViewer Toplevel.  Must run on the main thread. *view* (1.13.0): the saved view of
    its presenter screen, {"split", "notes", "text"}, or None for the defaults."""
    global _pdf_viewer
    if _root_ref is None:
        print("[player] Cannot open PDF: root reference not set.")
        return
    from pdf_viewer import PDFViewer
    viewer = _pdf_viewer = PDFViewer(
        _root_ref, path,
        screen_x=_pptx_monitor_x,
        screen_y=_pptx_monitor_y,
        screen_w=_pptx_monitor_w,
        screen_h=_pptx_monitor_h,
        presenter_view=_pptx_presenter_view,
        all_monitors=_all_monitors,
        presenter_x=_notes_monitor_x,
        presenter_y=_notes_monitor_y,
        presenter_w=_notes_monitor_w,
        presenter_h=_notes_monitor_h,
        on_closed=lambda: _pdf_closed(viewer, str(path), on_closed),
        on_page=_on_pdf_page,
        view=view,
        fade=_pdf_fade,
    )
    # Held in a local from here: a Disarm queued on the main loop can run inside open() and clear _pdf_viewer.
    error = ""
    try:
        viewer.open()
    except Exception as exc:                                # noqa: BLE001
        error = f"could not open PDF: {exc}"
        print(f"[player] {error}")
    if not error and viewer.closed:
        return                                  # closed while it was opening: whoever closed it has the deck
    if not error and viewer.page_count > 0:
        _emit("open_done", item_type="pdf", path=str(path))
        _emit("slide", current=viewer.current_page, count=viewer.page_count)
        return
    error = error or (f"could not open PDF: {viewer.open_error}" if viewer.open_error else "could not open PDF")
    if _pdf_viewer is viewer:
        _pdf_viewer = None
    try:
        viewer.close()                          # nothing of it stays on a screen
    except Exception:                           # noqa: BLE001
        pass
    _emit("open_failed", item_type="pdf", path=str(path), error=error)


def _pdf_closed(viewer, path: str, then=None) -> None:
    """The PDF window has closed. Still the one on air: it closed itself (Esc in it), and the core is told
    that the show ended (1.16.0: it kept the deck LIVE and the background hidden). SlideQueue's own closes
    take the window out of _pdf_viewer first. Main thread."""
    global _pdf_viewer
    if _pdf_viewer is viewer:
        _pdf_viewer = None
        _emit("show_ended", item_type="pdf", path=path)
    if then is not None:
        then()
