"""
test_show_ended.py — a show that ends by itself. Esc in PowerPoint, Keynote or the PDF window, or a click past
the last slide, ends the show in that program; SlideQueue was not told, kept the deck LIVE and with it kept the
background between talks hidden: the Output stayed on the desktop (the owner, PC and Mac, 2026-12-27). A web
deck was the one kind where Esc did clear the deck. Now each player says "show_ended" and the core clears
the deck as Disarm does.

    python legacy/test_show_ended.py

The real CommandCore and the real players with fake programs: no PowerPoint, no Keynote, no window.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

try:
    import player  # noqa: E402
except ImportError:                                        # the Windows player: not on a Mac
    player = None
import player_mac  # noqa: E402
from playlist import DeckState, Playlist  # noqa: E402
from sq_core import CommandCore  # noqa: E402
from testkit import mac_gui_only, run_tests, windows_only  # noqa: E402

TMP = tempfile.mkdtemp(prefix="sq_show_ended_")


def deck(name):
    p = os.path.join(TMP, name)
    with open(p, "wb") as fh:
        fh.write(b"x")
    return p


# ── the core ─────────────────────────────────────────────────────────

class Rig:
    def __init__(self, *names):
        self.closed, self.states, self.logs = 0, [], []
        self.pl = Playlist()
        self.core = CommandCore(self.pl, lambda fn: fn(), open_item=lambda it: None, close_current=self._close,
                                slide=lambda *a: None, ui_state=self.states.append,
                                ui_log=lambda *a, **k: self.logs.append(a))
        self.paths = [deck(n) for n in names]
        for p in self.paths:
            assert self.core.add(p)["ok"]

    def _close(self):
        self.closed += 1

    def live(self, index=0):
        assert self.core.arm(index)["ok"]
        item = self.pl.get(index)
        self.core.on_player_event({"type": "open_done", "item_type": item.item_type, "path": item.path_or_url})
        assert item.state == DeckState.LIVE
        self.closed, self.states[:] = 0, []
        return item

    def ended(self, item_type, path):
        self.core.on_player_event({"type": "show_ended", "item_type": item_type, "path": path})


def test_a_show_that_ended_by_itself_clears_the_deck():
    r = Rig("talk.pptx")
    item = r.live()
    r.ended("pptx", r.paths[0])
    assert item.state == DeckState.IDLE
    assert r.closed == 1                                   # what is left of it is closed, as Disarm does
    assert r.states and r.states[-1]["live_state"] != "LIVE", r.states[-1].get("live_state")
    assert not item.open_error                             # nothing failed: no mark on the row
    assert any("ended" in " ".join(str(x) for x in line) for line in r.logs), r.logs


def test_the_background_comes_back_when_a_show_ended_by_itself():
    import holding
    store = holding.HoldingStore(tempfile.mkdtemp(prefix="sq_show_ended_bg_"))
    seen = []

    class Screen(holding.HoldingScreen):                   # what update() decides, without a window
        def _update(self, live_state):
            seen.append(live_state)

    screen = Screen(None, lambda: (0, 0, 800, 600), store)
    r = Rig("talk.pdf")
    r.core._ui_state = lambda snap: screen.update(snap.get("live_state"))
    r.live()
    assert seen[-1] == "LIVE", seen
    r.ended("pdf", r.paths[0])
    assert seen[-1] != "LIVE", seen


def test_a_late_word_about_another_deck_is_ignored():
    r = Rig("one.pptx", "two.pptx")
    item = r.live(1)
    r.ended("pptx", r.paths[0])                            # the deck before it, closed a moment ago
    assert item.state == DeckState.LIVE and r.closed == 0


def test_a_deck_still_loading_is_not_cleared():
    r = Rig("talk.pptx")
    assert r.core.arm(0)["ok"]
    r.closed = 0
    r.ended("pptx", r.paths[0])                            # the PDF window of the deck before it, closing
    assert r.pl.get(0).state == DeckState.LOADING and r.closed == 0


def test_nothing_live_nothing_happens():
    r = Rig("talk.pptx")
    r.ended("pptx", r.paths[0])
    assert r.closed == 0 and r.pl.get(0).state == DeckState.IDLE


# ── Windows: PowerPoint ───────────────────────────────────────────────────

class ComError(Exception):
    def __init__(self, hresult):
        super().__init__(hresult)
        self.hresult = hresult


BUSY = ComError(-2147418111)               # RPC_E_CALL_REJECTED: a dialog is open, PowerPoint answers later
GONE = ComError(-2147023174)               # RPC_S_SERVER_UNAVAILABLE: PowerPoint was quit or has crashed


class FakePowerPoint:
    """PowerPoint and the open deck as the idle poll sees them. show: "running", "ended", "busy" or "gone"."""

    def __init__(self):
        self.show = "running"
        self.position = 3

    # the deck
    @property
    def SlideShowWindow(self):
        if self.show == "running":
            return self
        raise {"busy": BUSY, "gone": GONE}.get(self.show, ComError(-2147352567))

    @property
    def View(self):
        return self

    @property
    def CurrentShowPosition(self):
        return self.position

    @property
    def Slides(self):
        return self

    # the program
    @property
    def SlideShowWindows(self):
        if self.show in ("busy", "gone"):
            raise BUSY if self.show == "busy" else GONE
        return self

    @property
    def Count(self):
        return 13 if self.show == "running" else 0


def powerpoint():
    events = []
    pp = FakePowerPoint()
    player.set_event_callback(events.append)
    player._pptx_app = player._pptx_presentation = pp
    player._pptx_path = "C:\\decks\\talk.pptx"
    player._current_type = "pptx"
    player._pptx_ended_polls = 0
    return pp, events


def polls(n):
    for _ in range(n):
        player._poll_pptx_slide()


def ended(events):
    return [e for e in events if e["type"] == "show_ended"]


def cleanup_powerpoint():
    player._pptx_app = player._pptx_presentation = None
    player._current_type = ""
    player.set_event_callback(None)


@windows_only
def test_windows_powerpoint_show_ended_is_told_once():
    pp, events = powerpoint()
    try:
        polls(3)
        assert ended(events) == []
        pp.show = "ended"                                  # Esc in the show, or a click past the last slide
        polls(1)
        assert ended(events) == [], "one answer is not enough: the next poll must agree"
        polls(5)
        assert ended(events) == [{"type": "show_ended", "item_type": "pptx", "path": "C:\\decks\\talk.pptx"}]
    finally:
        cleanup_powerpoint()


@windows_only
def test_windows_powerpoint_busy_is_not_an_ended_show():
    pp, events = powerpoint()
    try:
        pp.show = "busy"                                   # a dialog in PowerPoint: it answers nothing
        polls(20)
        assert ended(events) == []
        pp.show = "ended"
        polls(1)
        pp.show = "busy"
        polls(1)
        pp.show = "running"
        polls(1)
        pp.show = "ended"
        polls(1)
        assert ended(events) == [], "two answers in a row, not two in all"
    finally:
        cleanup_powerpoint()


@windows_only
def test_windows_powerpoint_quit_or_crashed_is_an_ended_show():
    pp, events = powerpoint()
    try:
        pp.show = "gone"
        polls(3)
        assert len(ended(events)) == 1, events
    finally:
        cleanup_powerpoint()


@windows_only
def test_windows_powerpoint_a_running_show_still_reports_its_slide():
    pp, events = powerpoint()
    try:
        pp.position = 7
        polls(1)
        assert {"type": "slide", "current": 7, "count": 13} in events, events
    finally:
        cleanup_powerpoint()


# ── the PDF window, both players ───────────────────────────────────────────

class FakeViewer:
    made = []

    def __init__(self, root, path, on_closed=None, **kw):
        self.path, self._on_closed = path, on_closed
        self.closed, self.page_count, self.current_page, self.open_error = False, 2, 1, ""
        FakeViewer.made.append(self)

    def open(self):
        pass

    def close(self):                                       # as pdf_viewer.PDFViewer.close: once, then the callback
        if self.closed:
            return
        self.closed = True
        if self._on_closed is not None:
            self._on_closed()


def pdf_in(module):
    import pdf_viewer
    events, told = [], []
    real = pdf_viewer.PDFViewer
    pdf_viewer.PDFViewer = FakeViewer
    FakeViewer.made = []
    module.set_event_callback(events.append)
    module._root_ref = object()
    try:
        module._open_pdf("/d/talk.pdf", on_closed=lambda: told.append("closed"))
    finally:
        pdf_viewer.PDFViewer = real
    return FakeViewer.made[-1], events, told


def _pdf_closed_by_esc(module):
    viewer, events, told = pdf_in(module)
    try:
        assert ended(events) == []
        viewer.close()                                     # Esc in the PDF window is bound to its close()
        assert ended(events) == [{"type": "show_ended", "item_type": "pdf", "path": "/d/talk.pdf"}], events
        assert told == ["closed"]                          # whoever asked to hear of the close still does
        assert module._pdf_viewer is None
    finally:
        module._pdf_viewer = None
        module.set_event_callback(None)


def _pdf_closed_by_slidequeue(module):
    viewer, events, told = pdf_in(module)
    try:
        module.close_pdf()                                 # Disarm, or the next deck
        assert viewer.closed and ended(events) == [], events
    finally:
        module._pdf_viewer = None
        module.set_event_callback(None)


@windows_only
def test_windows_pdf_window_closed_by_esc_is_an_ended_show():
    _pdf_closed_by_esc(player)


@windows_only
def test_windows_pdf_window_closed_by_slidequeue_is_not():
    _pdf_closed_by_slidequeue(player)


def test_mac_pdf_window_closed_by_esc_is_an_ended_show():
    _pdf_closed_by_esc(player_mac)


def test_mac_pdf_window_closed_by_slidequeue_is_not():
    _pdf_closed_by_slidequeue(player_mac)


# ── the real PDF window, small, in a corner of the first screen ─────────────────

_root = None


def _real_pdf_esc(module, small):
    """The real PDFViewer through the real player; Esc as Tk delivers it to the slide window."""
    global _root
    import tkinter as tk
    import fitz
    if _root is None:
        _root = tk.Tk()
        _root.withdraw()
    doc = fitz.open()
    for n in (1, 2):
        doc.new_page(width=320, height=180).insert_text((40, 90), "page %d" % n, fontsize=20)
    path = os.path.join(TMP, "real.pdf")
    doc.save(path)
    doc.close()
    events = []
    module.set_event_callback(events.append)
    module._root_ref = _root
    small()
    try:
        module._open_pdf(path)
        _root.update()
        viewer = module._pdf_viewer
        assert viewer is not None and not viewer.closed
        assert [e["type"] for e in events][:1] == ["open_done"], events
        viewer._window.event_generate("<Escape>")
        _root.update()
        assert viewer.closed
        assert ended(events) == [{"type": "show_ended", "item_type": "pdf", "path": path}], events
    finally:
        module.close_pdf()
        module.set_event_callback(None)
        _root.update()


@windows_only
def test_windows_real_pdf_window_esc_tells_the_core():
    def small():
        player._pptx_monitor_x, player._pptx_monitor_y, player._pptx_monitor_w, player._pptx_monitor_h = 40, 40, 320, 180
        player._pptx_presenter_view = False
    _real_pdf_esc(player, small)


@mac_gui_only
def test_mac_real_pdf_window_esc_tells_the_core():
    def small():
        player_mac._out, player_mac._presenter_view = (40, 40, 320, 180), False
    _real_pdf_esc(player_mac, small)


# ── the Mac: PowerPoint and Keynote ────────────────────────────────────────

def mac_deck(path):
    import test_player_mac as T
    events = T.reset()
    T.open_and_drain(path)
    return T, T.last_deck(), events


def test_mac_show_over_is_told_once():
    T, d, events = mac_deck("/d/t.key")
    try:
        time.sleep(0.6)
        assert ended(events) == []
        d.show_over = True                                 # mac_decks: no show any more
        time.sleep(1.5)
        assert ended(events) == [{"type": "show_ended", "item_type": "key", "path": "/d/t.key"}], events
    finally:
        player_mac.close_current()
        player_mac._drain(3)


def test_mac_powerpoint_end_screen_is_still_a_show():
    from mac_decks import Position
    T, d, events = mac_deck("/d/a.pptx")
    try:
        d.pos = Position(10, 10, False)                    # "End of slide show, click to exit": on the Output
        time.sleep(1.0)
        assert ended(events) == [], events
    finally:
        player_mac.close_current()
        player_mac._drain(3)


if __name__ == "__main__":
    code = run_tests(globals(), sys.argv[1:], "SHOW-ENDED")
    player_mac.shutdown()
    sys.exit(code)
