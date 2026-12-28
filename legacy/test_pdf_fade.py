"""
test_pdf_fade.py — a fade between the pages of a PDF on the audience screen (1.15.0).

    python legacy/test_pdf_fade.py

The fade is done by a second window on top of the page: it holds the next page and its opacity goes from 0
to 1 (Windows blends the two; at 4K, blending the pictures here took 155 ms a frame). When it is solid the
page window is given the same picture and the top window is hidden.

The PDFs are made in a temp folder. The windows are real Tk windows, placed off every screen. The fade's
clock is the test's own, and its steps are taken by hand, except in D8.

  D1  With the fade off a page turn is a cut, as before, and no second window is ever made.
  D2  With the fade on, the first page comes on without one. A turn puts the next page in the top window at
      opacity 0 and leaves the page window as it was; the slide number and the presenter screen change at
      once; when the time has passed the page window shows the new page and the top window is hidden.
  D3  The opacity only rises, in step with the time.
  D4  A turn during a fade finishes it at once and fades to the page after.
  D5  Back and go-to-page fade too.
  D6  Closing during a fade leaves no window and nothing running on a destroyed one.
  D7  If the top window cannot be made, the page still turns, as a cut, and the fade stays off for that deck.
  D8  Left to its own timer, a fade ends.
  D9  The length a setting may hold: nothing, text and negative numbers are a cut; it is never over 2 seconds.
  D10 The fade can be switched while a deck is on: off during a fade ends it at once.
  P1  Through the player: the next PDF takes the length set; a change reaches the PDF on air.
  M1  The app hands the saved length to the player at start and whenever the setting changes.
  S1  Settings > General has the choice: it shows what is saved, and picking one saves its length.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time
import tkinter as tk

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import warnings  # noqa: E402
warnings.simplefilter("ignore")
import fitz  # noqa: E402
from PIL import ImageTk  # noqa: E402
import pdf_viewer  # noqa: E402
from pdf_viewer import PDFViewer  # noqa: E402

TMP = tempfile.mkdtemp(prefix="sq_pdffade_")
OUT = (-6000, -4000, 800, 450)                # the "output screen": off every real screen
PRES = (-4500, -4000, 1600, 900)              # the "presenter screen"


def make_pdf(name="fade.pdf", pages=4):
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=960, height=540)
        page.insert_text((80, 120 + 60 * i), f"Slide {i + 1}", fontsize=40)
    path = os.path.join(TMP, name)
    doc.save(path)
    doc.close()
    return path


_root = None
ERRORS: list = []


def root():
    global _root
    if _root is None:
        _root = tk.Tk()
        _root.withdraw()
        _root.report_callback_exception = lambda *a: ERRORS.append(a)
    return _root


class _Named:
    """Stands in for a PhotoImage of which only the Tk name is known."""

    def __init__(self, name):
        self.tk, self._name = root().tk, name

    def __str__(self):
        return self._name

    def width(self):
        return int(self.tk.call("image", "width", self._name))

    def height(self):
        return int(self.tk.call("image", "height", self._name))


def picture(canvas) -> str:
    """What a canvas shows: a short hash of its one picture ("" when it shows none)."""
    names = [canvas.itemcget(i, "image") for i in canvas.find_all() if canvas.type(i) == "image"]
    if not names:
        return ""
    assert len(names) == 1, f"one picture on the canvas, not {len(names)}"
    return hashlib.sha1(ImageTk.getimage(_Named(names[0])).tobytes()).hexdigest()[:12]


class Clock:
    """The fade's clock, in the test's hands."""

    def __init__(self):
        self.now, self._real = 100.0, pdf_viewer.clock
        pdf_viewer.clock = lambda: self.now

    def restore(self):
        pdf_viewer.clock = self._real


def viewer(fade, pages=None, path=None):
    turned = [] if pages is None else pages
    v = PDFViewer(root(), path or make_pdf(), screen_x=OUT[0], screen_y=OUT[1], screen_w=OUT[2], screen_h=OUT[3],
                  presenter_view=True, all_monitors=[], presenter_x=PRES[0], presenter_y=PRES[1],
                  presenter_w=PRES[2], presenter_h=PRES[3],
                  on_page=lambda cur, n: turned.append((cur, n)), fade=fade)
    v.open()
    return v


_pages: dict = {}


def page_pictures() -> dict:
    """The picture of each page as a cut shows it: {page number: hash}."""
    if not _pages:
        v = viewer(0)
        try:
            for n in (1, 2, 3, 4):
                v.goto_page(n)
                _pages[n] = picture(v._canvas)
        finally:
            v.close()
        assert len(set(_pages.values())) == 4, f"four different pages: {_pages}"
    return _pages


def shows(canvas) -> int:
    """The page number a canvas shows (0: none of them)."""
    return {h: n for n, h in page_pictures().items()}.get(picture(canvas), 0)


def top_state(v) -> str:
    return v._fader.state() if v._fader is not None else "none"


def top_alpha(v) -> float:
    return float(v._fader.attributes("-alpha"))


def test_d01_off_is_a_cut():
    page_pictures()
    v = viewer(0)
    try:
        assert v.fade == 0 and shows(v._canvas) == 1
        v.next_page()
        assert shows(v._canvas) == 2 and not v.fading
        v.prev_page()
        assert shows(v._canvas) == 1
        assert v._fader is None, "no second window with the fade off"
    finally:
        v.close()


def test_d02_a_turn_fades():
    clock, turned = Clock(), []
    v = viewer(0.5, pages=turned)
    try:
        assert v.fade == 0.5
        assert shows(v._canvas) == 1 and not v.fading and top_state(v) in ("none", "withdrawn"), \
            "the first page comes on without a fade"
        v.next_page()
        assert v.fading
        assert shows(v._canvas) == 1, "the page window still shows the old page"
        assert top_state(v) == "normal" and top_alpha(v) == 0.0 and shows(v._fader_canvas) == 2
        geo = (v._fader.winfo_width(), v._fader.winfo_height(), v._fader.winfo_x(), v._fader.winfo_y())
        was = (v._window.winfo_width(), v._window.winfo_height(), v._window.winfo_x(), v._window.winfo_y())
        assert geo == was, f"the top window covers the page window: {geo} / {was}"
        assert v.current_page == 2 and turned[-1] == (2, 4), "the slide number changes at the turn"
        assert v._presenter_page_var.get().startswith("Slide 2"), v._presenter_page_var.get()
        clock.now += 0.25
        v._fade_step()
        assert v.fading and 0.45 <= top_alpha(v) <= 0.55 and shows(v._canvas) == 1
        clock.now += 0.3
        v._fade_step()
        assert not v.fading
        assert shows(v._canvas) == 2 and top_state(v) == "withdrawn"
    finally:
        v.close()
        clock.restore()


def test_d03_opacity_only_rises():
    clock = Clock()
    v = viewer(1.0)
    try:
        v.next_page()
        seen = [top_alpha(v)]
        for _ in range(9):
            clock.now += 0.1
            v._fade_step()
            seen.append(top_alpha(v))
        assert seen == sorted(seen) and seen[0] == 0.0 and 0.85 <= seen[-1] <= 0.95, seen
        assert all(abs(a - 0.1 * i) < 0.03 for i, a in enumerate(seen)), f"in step with the time: {seen}"
    finally:
        v.close()
        clock.restore()


def test_d04_a_turn_during_a_fade():
    clock = Clock()
    v = viewer(0.5)
    try:
        v.next_page()
        clock.now += 0.2
        v._fade_step()
        v.next_page()
        assert shows(v._canvas) == 2, "the first fade is finished at once"
        assert v.fading and top_alpha(v) == 0.0 and shows(v._fader_canvas) == 3
        clock.now += 0.2
        v._fade_step()
        assert v.fading and 0.35 <= top_alpha(v) <= 0.45, "the second fade runs its own full length"
        clock.now += 0.4
        v._fade_step()
        assert not v.fading and shows(v._canvas) == 3 and v.current_page == 3
    finally:
        v.close()
        clock.restore()


def test_d05_back_and_goto_fade():
    clock = Clock()
    v = viewer(0.3)
    try:
        v.goto_page(4)
        assert v.fading and shows(v._canvas) == 1 and shows(v._fader_canvas) == 4
        clock.now += 1
        v._fade_step()
        v.prev_page()
        assert v.fading and shows(v._canvas) == 4 and shows(v._fader_canvas) == 3
        clock.now += 1
        v._fade_step()
        assert shows(v._canvas) == 3
        v.goto_page(3)
        assert not v.fading, "going to the page it is on does nothing"
    finally:
        v.close()
        clock.restore()


def test_d06_closing_during_a_fade():
    del ERRORS[:]
    v = viewer(0.2)
    v.next_page()
    top = v._fader
    v.close()
    assert not top.winfo_exists() and not v.fading
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        root().update()
        time.sleep(0.01)
    assert not ERRORS, f"nothing runs on the closed deck: {ERRORS}"
    v._fade_step()                                   # a late step is nothing


def test_d07_no_top_window_is_a_cut():
    v = viewer(0.5)
    try:
        def broken():
            raise RuntimeError("no window today")
        v._make_fader = broken
        v.next_page()
        assert shows(v._canvas) == 2 and not v.fading, "the page still turns"
        assert v.fade == 0, "and the fade stays off for this deck"
        v.next_page()
        assert shows(v._canvas) == 3
    finally:
        v.close()


def test_d08_a_fade_ends_by_itself():
    del ERRORS[:]
    v = viewer(0.15)
    try:
        v.next_page()
        assert v.fading
        end = time.monotonic() + 3
        while v.fading and time.monotonic() < end:
            root().update()
            time.sleep(0.005)
        assert not v.fading and shows(v._canvas) == 2 and top_state(v) == "withdrawn"
        assert not ERRORS, ERRORS
    finally:
        v.close()


def test_d09_the_length_a_setting_may_hold():
    f = pdf_viewer.fade_seconds
    assert [f(x) for x in (None, "", "abc", -1, 0, False, True, [], {})] == [0.0] * 9
    assert f(0.3) == 0.3 and f("0.5") == 0.5 and f(1) == 1.0
    assert f(99) == 2.0 and f(float("inf")) == 0.0 and f(float("nan")) == 0.0


def test_d10_switched_while_on():
    clock = Clock()
    v = viewer(0)
    try:
        v.set_fade(0.5)
        v.next_page()
        assert v.fading and shows(v._canvas) == 1
        v.set_fade(0)
        assert not v.fading and shows(v._canvas) == 2 and top_state(v) == "withdrawn"
        v.next_page()
        assert not v.fading and shows(v._canvas) == 3
    finally:
        v.close()
        clock.restore()


def test_p1_through_the_player():
    import player
    import types
    names = ("_root_ref", "_emit", "_pdf_viewer", "_current_type", "_pptx_presenter_view", "_all_monitors",
             "_pptx_monitor_x", "_pptx_monitor_y", "_pptx_monitor_w", "_pptx_monitor_h",
             "_notes_monitor_x", "_notes_monitor_y", "_notes_monitor_w", "_notes_monitor_h", "_pdf_fade")
    assert player._pdf_fade == 0.0, "a cut unless the setting says otherwise"
    keep = {n: getattr(player, n) for n in names}
    try:
        player._root_ref, player._pptx_presenter_view, player._all_monitors = root(), True, []
        player._emit = lambda kind, **kw: None
        (player._pptx_monitor_x, player._pptx_monitor_y, player._pptx_monitor_w, player._pptx_monitor_h) = OUT
        (player._notes_monitor_x, player._notes_monitor_y, player._notes_monitor_w, player._notes_monitor_h) = PRES
        player.set_pdf_fade("junk")
        assert player._pdf_fade == 0.0
        player.set_pdf_fade(0.5)
        player.open_item(types.SimpleNamespace(item_type="pdf", path_or_url=make_pdf("p1.pdf")))
        root().update()
        assert player._pdf_viewer.fade == 0.5, "the next PDF takes the length set"
        player.set_pdf_fade(1)
        assert player._pdf_viewer.fade == 1.0, "a change reaches the PDF on air"
        player.set_pdf_fade(0)
        assert player._pdf_viewer.fade == 0.0
    finally:
        try:
            if player._pdf_viewer is not None:
                player._pdf_viewer.close()
        except Exception:                                   # noqa: BLE001
            pass
        for n, v in keep.items():
            setattr(player, n, v)


def test_m1_the_app_hands_it_to_the_player():
    import main as app_main
    import player
    keep, saved = player._pdf_fade, []
    keep_save = app_main._save_config
    try:
        app_main._save_config = lambda cfg: saved.append(dict(cfg))
        app = app_main.SlideQueueApp.__new__(app_main.SlideQueueApp)
        app._config = {}
        app._on_config_changed({"pdf": {"fade": 0.5}})
        assert player._pdf_fade == 0.5 and saved[-1]["pdf"] == {"fade": 0.5}
        app._on_config_changed({"language": "he"})
        assert player._pdf_fade == 0.5, "another setting leaves it alone"
        app._on_config_changed({"pdf": None})
        assert player._pdf_fade == 0.0
    finally:
        app_main._save_config = keep_save
        player._pdf_fade = keep
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    start = src.index("player.set_root(root)")
    assert "player.set_pdf_fade(" in src[start:start + 400], "main.py hands the saved length over at start"


def test_s1_settings_has_the_choice():
    """In a process of its own: the app's window is a second Tk, and its pictures must not land in this one."""
    import subprocess
    run = subprocess.run([sys.executable, os.path.abspath(__file__), "--settings"], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=180)
    assert run.returncode == 0 and "SETTINGS ok" in run.stdout, (run.stdout + run.stderr)[-600:]


def settings_check():
    import customtkinter as ctk
    import i18n
    import ui
    from playlist import Playlist
    from test_layout import close, pump
    from test_settings_fit import SettingsController

    def menu_of(dlg):
        found = []

        def walk(w):
            for c in w.winfo_children():
                if isinstance(c, ctk.CTkOptionMenu) and "Cut" in list(c.cget("values")):
                    found.append(c)
                walk(c)
        walk(dlg.settings["pages"]["general"])
        assert len(found) == 1, f"one page-change choice on the General page, not {len(found)}"
        return found[0]

    for saved, shown in (({}, "Cut"), ({"pdf": {"fade": 0.5}}, "Fade, 0.5 seconds"), ({"pdf": {"fade": 0.4}}, "Cut")):
        u = ui.PlaylistUI(Playlist(), SettingsController(saved))
        pump(u, 5)
        try:
            before = set(u._root.winfo_children())
            u._open_settings()
            pump(u)
            dlg = (set(u._root.winfo_children()) - before).pop()
            menu = menu_of(dlg)
            assert list(menu.cget("values")) == ["Cut", "Fade, 0.3 seconds", "Fade, 0.5 seconds", "Fade, 1 second"]
            assert menu.get() == shown, f"saved {saved}: shows {menu.get()!r}"
            menu.set("Fade, 1 second")
            menu._command("Fade, 1 second")
            assert u._controller.config["pdf"] == {"fade": 1.0}, u._controller.config.get("pdf")
            menu._command("Cut")
            assert u._controller.config["pdf"] == {"fade": 0.0}
            dlg.destroy()
        finally:
            close(u)
    for text in ("PDF", "Page change", "Cut", "Fade, 0.3 seconds", "Fade, 0.5 seconds", "Fade, 1 second",
                 "How a PDF goes from one page to the next on the audience screen. The presenter screen "
                 "always changes at once."):
        assert text == "PDF" or text in i18n.HE, f"no Hebrew for {text!r}"


def main() -> int:
    if "--settings" in sys.argv:
        settings_check()
        print("SETTINGS ok")
        return 0
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = 0
    for fn in tests:
        try:
            fn()
            print(f"ok   {fn.__name__}")
        except Exception as exc:                          # noqa: BLE001
            fails += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    try:
        if _root is not None:
            _root.destroy()
    except Exception:                                     # noqa: BLE001
        pass
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"\nPDF-FADE {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
