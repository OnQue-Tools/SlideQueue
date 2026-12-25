"""
test_pptx_deck_view.py — a deck's Presenter View is loaded as it goes on air, and saved on request (1.11.0).

    python legacy/test_pptx_deck_view.py

No PowerPoint is started, no registry is written, the mouse is not moved: the deck, the registry calls, the
Presenter View window, the pointer and the notch are stand-ins that write what happens, in order, to one log.

Load (player._open_pptx with a view):
  L1  The pane sizes are written before the show starts; the notes text is set after the deck is on air.
  L2  No view: nothing new happens (a show that never saved a view behaves as before).
  L3  Presenter View off: nothing new happens.
  L4  No Presenter View window: no input is sent, and the deck is still on air.
  L5  A failing registry or input never stops the deck going on air.
  L6  A covered Presenter View stops the notches at the first one.
  L7  Office will not say which way round Presenter View is: no pointer, no notch (a guess could aim at the slide).
  L8  SlideQueue is closing: no further notch is sent, and closing waits for a notch in flight (Ctrl is never
      left down by a worker cut off half way).

Save (player._do_save_view) and the panes at show end (player._do_close_pptx):
  S1  Save counts the notes text level, reports it, and marks the deck for its panes.
  S2  The slide on screen has no notes but the deck has some: refused with the reason, nothing marked.
  S3  A deck with no notes anywhere: panes only, and no input is sent.
  S4  No Presenter View window: refused.
  S5  The panes are read after the show ends and before the next deck's are written.
  S6  Shutdown waits for the worker when asked, so the panes of a deck on air are not lost.
  S7  Something moves by itself in the picture (a video on the slide): Save is refused with the reason before
      any notch is sent, and nothing is marked.
  S8  It starts moving half way through the count: refused, and the notches already counted are taken back.
  S9  Save, then Reload of the same deck: it comes up with the panes just collected, not the ones the core
      knew when Reload was pressed. The next deck gets its own.
  S10 Office will not say which way round Presenter View is: Save is refused with a reason, no input sent.
  (Every test runs against a deck that hands out no window handle, as PowerPoint does on 64-bit Office:
  on 2026-12-23 every Save view was refused, and every Load did nothing, because the code asked for one.)
  S11 The slide show is no longer running (ended with Esc in PowerPoint; SlideQueue still shows the deck on
      air): refused with that reason, which says what to do. The installed app has no log to look in, so a
      refusal for a missing Presenter View window also says which windows PowerPoint does have.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import types
from contextlib import contextmanager

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import deck_views  # noqa: E402
import player  # noqa: E402
import pv_input  # noqa: E402

VIEW = {"split": "0.624413", "notes": "0.441524", "text": 7}
WINDOW = (0x77, (0, 0, 3840, 2400))                 # the Presenter View window: (hwnd, (x, y, w, h))
NS = types.SimpleNamespace


def _no_handle():
    """PowerPoint's HWND as SlideQueue's kind of connection gets it (seen on 2026-12-23, 64-bit Office): the
    property comes back as a method, and calling it fails."""
    raise RuntimeError("(-2147352573, 'Member not found.', None, None)")


class _ShowWindow:
    def __init__(self, deck, position):
        self.View = NS(CurrentShowPosition=position, Slide=deck._slide(position),
                       Exit=lambda: deck.log.append("exit_show"))
        self.HWND = _no_handle


class Deck:
    """A stand-in presentation: *notes* is the notes text of each slide, *position* the slide on screen.
    *running*: the slide show is up; when it is not, asking for its window fails, as in PowerPoint."""

    def __init__(self, notes=("hello",), position=1, log=None):
        self.log = [] if log is None else log
        self.notes = list(notes)
        self.running = True
        self.LayoutDirection = 1
        self.SlideShowSettings = NS(ShowType=0, ShowPresenterView=0, DisplayMonitor=0, Run=self._run)
        self.Slides = NS(Count=len(self.notes), Item=self._slide)
        self._window = _ShowWindow(self, position)

    @property
    def SlideShowWindow(self):
        if not self.running:
            raise RuntimeError("Presentation.SlideShowWindow: there is no slide show window")
        return self._window

    def _slide(self, i):
        body = NS(Type=14, PlaceholderFormat=NS(Type=2), TextFrame=NS(TextRange=NS(Text=self.notes[i - 1])))
        picture = NS(Type=14, PlaceholderFormat=NS(Type=101), TextFrame=NS(TextRange=NS(Text="")))
        return NS(NotesPage=NS(Shapes=[picture, body]))

    def _run(self):
        self.log.append("run")
        return NS(HWND=_no_handle)

    def Close(self):
        self.log.append("close")


class Ladder:
    """PowerPoint's notes text size, 9 levels, as the picture of the notes shows it. *video*: something else in
    the picture changes at every look, whatever the notes do; *video_after*: it starts after that many notches."""

    def __init__(self, level, video=False, video_after=None):
        self.level, self.video, self.video_after, self._frame, self.sent = level, video, video_after, 0, 0

    def notch(self, d):
        self.sent += 1
        self.level = max(0, min(8, self.level + d))
        if self.video_after is not None and self.sent >= self.video_after:
            self.video = True

    def picture(self):
        self._frame += 1
        return (self.level, self._frame if self.video else 0)


class Stage:
    """Everything _open_pptx and _do_save_view reach outside themselves, replaced for one test and put back."""

    PLAYER = ("_get_pptx_app", "_do_close_pptx", "_set_pptx_presenter_view_registry", "_arrange_pptx_windows",
              "_emit", "_pptx_presenter_view", "_PV_WAIT_S", "_pptx_presentation", "_pptx_app",
              "_panes_wanted", "_view_sink", "_PANES_WAIT_S", "_CHANGE_WAIT_S", "_CHANGE_POLL_S",
              "_POINTER_SETTLE_S", "_STILL_WAIT_S", "_STILL_GAP_S", "_SETTLE_WAIT_S", "_fresh_panes", "_pv_stop")
    PV = ("write_panes", "find_presenter_window", "notch", "pointer_at", "office_mirrored", "read_panes", "grab",
          "differs", "monitor_rect", "physical_pixels", "describe_windows", "find_show_window")

    def __init__(self, deck, presenter_view=True, window=WINDOW, write_raises=False, notch_raises=False,
                 notch_result=True, ladder=None, real_close=False, panes=("0.5", "0.4"), mirrored=True,
                 notch_takes=0.0):
        self.deck, self.log, self.events = deck, deck.log, []
        self.ladder, self.real_close, self.panes = ladder, real_close, panes
        self.mirrored, self.notch_takes = mirrored, notch_takes
        self._saved = {}
        self._cfg = (presenter_view, window, write_raises, notch_raises, notch_result)

    def __enter__(self):
        presenter_view, window, write_raises, notch_raises, notch_result = self._cfg
        log = self.log
        self._saved = {("player", n): getattr(player, n) for n in self.PLAYER if hasattr(player, n)}
        self._saved.update({("pv", n): getattr(pv_input, n) for n in self.PV})
        app = NS(Visible=False, Presentations=NS(Open=lambda *a: self.deck, Count=1),
                 Quit=lambda: log.append("quit"))
        self.app = app
        player._get_pptx_app = lambda: app
        if not self.real_close:
            player._do_close_pptx = lambda: None
        player._pptx_presentation = None
        player._panes_wanted = ""
        player._view_sink = lambda name, split, notes: log.append(("sink", name, split, notes))
        player._PANES_WAIT_S = player._CHANGE_WAIT_S = player._CHANGE_POLL_S = player._POINTER_SETTLE_S = 0.0
        player._STILL_GAP_S = 0.0
        player._STILL_WAIT_S = player._SETTLE_WAIT_S = 0.02       # a picture that keeps moving is given up fast
        player._fresh_panes = None
        player._pv_stop = False
        player._set_pptx_presenter_view_registry = lambda _on: None
        player._arrange_pptx_windows = lambda *a: log.append("arrange")
        player._pptx_presenter_view = presenter_view
        player._PV_WAIT_S = 0.0

        def emit(kind, **kw):
            log.append(kind)
            self.events.append({"type": kind, **kw})
        player._emit = emit

        def write_panes(split, notes):
            if write_raises:
                raise RuntimeError("the registry refused")
            log.append(("write_panes", split, notes))
            return True

        def notch(hwnd, point, direction):
            log.append(("notch", direction))
            if notch_raises:
                raise RuntimeError("the input refused")
            if self.notch_takes:
                time.sleep(self.notch_takes)
            if self.ladder is not None:
                self.ladder.notch(direction)
            log.append(("notch_done", direction))
            return notch_result

        def read_panes():
            log.append(("read_panes",))
            return self.panes

        @contextmanager
        def pointer_at(point, keep_off):
            log.append(("pointer", point, keep_off))
            yield

        @contextmanager
        def physical_pixels():
            yield

        pv_input.write_panes = write_panes
        pv_input.find_presenter_window = lambda: window
        pv_input.find_show_window = lambda presenter_hwnd: 0x2001
        pv_input.notch = notch
        pv_input.pointer_at = pointer_at
        pv_input.office_mirrored = lambda app: self.mirrored
        pv_input.read_panes = read_panes
        pv_input.grab = lambda box: self.ladder.picture()
        pv_input.differs = lambda a, b: a != b                    # two pictures of the stand-in ladder
        pv_input.monitor_rect = lambda hwnd: None                 # the output screen: player.output_rect()
        pv_input.describe_windows = lambda: "screenClass 3840x2160, PPTFrameClass minimized"
        pv_input.physical_pixels = physical_pixels
        return self

    def __exit__(self, *a):
        for (where, name), value in self._saved.items():
            setattr(player if where == "player" else pv_input, name, value)
        return False


def open_deck(deck, view=None, **stage):
    """Run the real _open_pptx against the stand-in deck; return the log of what happened, in order."""
    with Stage(deck, **stage):
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=view)
    return deck.log


def _new(log):
    return [e for e in log if isinstance(e, tuple) and e[0] in ("write_panes", "notch", "pointer")]


def test_l1_panes_are_written_before_the_show_starts_and_notes_after_it_is_on_air():
    log = open_deck(Deck(), view=VIEW)
    assert log.index(("write_panes", "0.624413", "0.441524")) < log.index("run") < log.index("open_done"), log
    notches = [e[1] for e in log if isinstance(e, tuple) and e[0] == "notch"]
    assert notches == deck_views.notches_to(7), notches
    assert log.index("open_done") < log.index(("notch", 1)), log
    pointer = [e for e in log if isinstance(e, tuple) and e[0] == "pointer"]
    assert pointer == [("pointer", pv_input.aim_point(WINDOW[1], True), player.output_rect())], pointer
    assert log.index(pointer[0]) < log.index(("notch", 1))


def test_l2_no_view_means_nothing_new_happens():
    log = open_deck(Deck(), view=None)
    assert _new(log) == [] and "open_done" in log, log


def test_l3_presenter_view_off_means_nothing_new_happens():
    log = open_deck(Deck(), view=VIEW, presenter_view=False)
    assert _new(log) == [] and "open_done" in log, log


def test_l4_no_presenter_window_sends_no_input():
    log = open_deck(Deck(), view=VIEW, window=None)
    assert [e for e in _new(log) if e[0] in ("notch", "pointer")] == [], log
    assert "open_done" in log and "open_failed" not in log, log


def test_l5_a_failing_registry_or_input_never_stops_the_deck():
    log = open_deck(Deck(), view=VIEW, write_raises=True, notch_raises=True)
    assert "run" in log and "open_done" in log and "open_failed" not in log, log


def test_l6_a_covered_window_stops_the_notches():
    log = open_deck(Deck(), view=VIEW, notch_result=False)
    assert len([e for e in log if isinstance(e, tuple) and e[0] == "notch"]) == 1, log


def test_l7_office_not_saying_which_way_round_means_no_pointer_and_no_notch():
    log = open_deck(Deck(), view=VIEW, mirrored=None)
    assert [e for e in _new(log) if e[0] in ("notch", "pointer")] == [], log
    assert ("write_panes", "0.624413", "0.441524") in log and "open_done" in log, log


def test_l8_closing_stops_the_notches_and_waits_for_the_one_in_flight():
    deck = Deck()
    with Stage(deck, notch_takes=0.15):
        player._pptx_presentation = deck              # the deck on air, its show running
        done = threading.Event()

        def load():
            player._apply_notes_level(7)
            done.set()
        player._enqueue_pptx(load)                    # on the real worker thread, as after an Arm
        deadline = time.monotonic() + 5
        while ("notch", 1) not in deck.log and time.monotonic() < deadline:
            time.sleep(0.01)
        assert player.view_busy(), "a load in flight is not reported"
        player._pptx_app = NS(Presentations=NS(Count=0), Visible=True, Quit=lambda: deck.log.append("quit"))
        player.shutdown()                             # asked without a wait: it must wait for the notch all the same
        sent = [e for e in deck.log if e[0] == "notch"]
        assert done.is_set(), "shutdown came back while a notch was in flight (Ctrl could be left down)"
        assert len(sent) == len([e for e in deck.log if e[0] == "notch_done"]), deck.log
        assert len(sent) <= 2, f"notches went on after closing was asked ({len(sent)})"
        assert not player.view_busy()


def save(deck, **stage):
    """Open the stand-in deck, then run the real _do_save_view on it; return (the view_saved events, the log,
    the name still marked for its panes)."""
    stage.setdefault("ladder", Ladder(7))
    with Stage(deck, **stage) as st:
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=None)
        del deck.log[:]
        player._do_save_view("A.pptx")
        return [e for e in st.events if e["type"] == "view_saved"], list(deck.log), player.panes_wanted()


def test_s1_save_counts_the_text_level_and_reports_it():
    for level in range(9):
        ladder = Ladder(level)
        events, log, wanted = save(Deck(notes=["hello", "", "x"], position=1), ladder=ladder)
        assert events == [{"type": "view_saved", "name": "A.pptx", "text": level, "error": ""}], (level, events)
        assert wanted == "A.pptx" and ladder.level == level, (level, wanted, ladder.level)
    assert ("pointer", pv_input.aim_point(WINDOW[1], True), player.output_rect()) in log


def test_s2_slide_on_screen_without_notes_is_refused():
    events, log, wanted = save(Deck(notes=["hello", "", "x"], position=2))
    assert len(events) == 1 and events[0]["error"] == "Show a slide with notes, then save again", events
    assert events[0]["text"] is None and wanted == "" and not [e for e in log if e[0] == "notch"], (wanted, log)


def test_s3_deck_without_any_notes_saves_panes_only_and_sends_no_input():
    events, log, wanted = save(Deck(notes=["", "  ", ""], position=1))
    assert events == [{"type": "view_saved", "name": "A.pptx", "text": None, "error": ""}], events
    assert wanted == "A.pptx" and not [e for e in log if e[0] in ("notch", "pointer")], (wanted, log)


def test_s4_no_presenter_window_is_refused():
    events, log, wanted = save(Deck(notes=["hello"], position=1), window=None)
    assert len(events) == 1 and events[0]["error"].startswith("Presenter View is not on screen"), events
    assert "screenClass 3840x2160" in events[0]["error"], f"the refusal does not say what PowerPoint shows: {events}"
    assert wanted == "" and not [e for e in log if e[0] == "notch"]


def test_s5_panes_are_read_after_the_show_ends_and_before_the_next_deck_writes_its_own():
    log = []
    a, b = Deck(notes=["hello"], log=log), Deck(log=log)
    with Stage(a, real_close=True, ladder=Ladder(7), panes=("0.5", "0.4")) as st:
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=None)
        player._do_save_view("A.pptx")
        assert player.panes_wanted() == "A.pptx"
        st.deck = b
        player._open_pptx(os.path.join(HERE, "B.pptx"), view=VIEW)
        assert player.panes_wanted() == ""
    sink = ("sink", "A.pptx", "0.5", "0.4")
    assert log.count(sink) == 1, log
    assert log.index("exit_show") < log.index(sink) < log.index(("write_panes", "0.624413", "0.441524")), log
    assert log.index(("write_panes", "0.624413", "0.441524")) < len(log) - 1 - log[::-1].index("run"), log


def test_s6_shutdown_waits_for_the_worker_when_asked():
    deck = Deck(notes=["hello"])
    with Stage(deck, real_close=True, ladder=Ladder(7)):
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=None)
        player._do_save_view("A.pptx")
        player._pptx_app = NS(Presentations=NS(Count=0), Visible=True, Quit=lambda: deck.log.append("quit"))
        player._PANES_WAIT_S = 0.3                    # the read takes a moment, as on a real PowerPoint
        player.shutdown(wait_s=5.0)
        assert ("sink", "A.pptx", "0.5", "0.4") in deck.log, deck.log
        assert "quit" in deck.log and player.panes_wanted() == ""


def test_s7_a_video_in_the_picture_refuses_the_save_before_any_notch():
    ladder = Ladder(6, video=True)
    events, log, wanted = save(Deck(notes=["hello"], position=1), ladder=ladder)
    assert len(events) == 1 and events[0]["text"] is None and events[0]["error"] == deck_views.MOVING, events
    assert wanted == "" and ladder.level == 6 and not [e for e in log if e[0] == "notch"], (wanted, log)


def test_s8_a_video_starting_half_way_refuses_the_save_and_takes_the_notches_back():
    for start in (3, 6):
        ladder = Ladder(start, video_after=2)         # two notches are counted cleanly, then it starts
        events, log, wanted = save(Deck(notes=["hello"], position=1), ladder=ladder)
        assert len(events) == 1 and events[0]["text"] is None and events[0]["error"] == deck_views.MOVING, events
        assert wanted == "" and ladder.level in (start, start + 1), (start, ladder.level)


def test_s9_reload_right_after_save_comes_up_with_the_panes_just_collected():
    log = []
    a, b = Deck(notes=["hello"], log=log), Deck(log=log)
    stale = {"split": "0.333333", "notes": "0.666667", "text": 7}    # what the core knew when Reload was pressed
    with Stage(a, real_close=True, ladder=Ladder(7), panes=("0.61", "0.44")) as st:
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=None)
        player._do_save_view("A.pptx")
        player._open_pptx(os.path.join(HERE, "a.PPTX"), view=dict(stale))         # Reload
        assert ("write_panes", "0.61", "0.44") in log, [e for e in log if e[0] == "write_panes"]
        assert ("write_panes", "0.333333", "0.666667") not in log, "the rehearsed panes were overwritten"
        st.deck = b
        del log[:]
        player._open_pptx(os.path.join(HERE, "B.pptx"), view=dict(VIEW))          # another deck: its own view
        assert ("write_panes", "0.624413", "0.441524") in log, log
        del log[:]
        st.deck = a
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=dict(VIEW))          # later: what the core says
        assert ("write_panes", "0.624413", "0.441524") in log, log


def test_s11_a_show_that_is_no_longer_running_is_refused_with_what_to_do():
    deck = Deck(notes=["hello"], position=1)
    with Stage(deck, ladder=Ladder(7)) as st:
        player._open_pptx(os.path.join(HERE, "A.pptx"), view=None)
        deck.running = False                          # Esc in PowerPoint: the show is gone, the deck still "on air"
        del deck.log[:]
        player._do_save_view("A.pptx")
        events = [e for e in st.events if e["type"] == "view_saved"]
        assert len(events) == 1 and events[0]["error"] == player.NO_SHOW and "Arm" in player.NO_SHOW, events
        assert player.panes_wanted() == "" and not [e for e in deck.log if e[0] in ("notch", "pointer")]


def test_s10_office_not_saying_which_way_round_refuses_the_save():
    events, log, wanted = save(Deck(notes=["hello"], position=1), mirrored=None)
    assert len(events) == 1 and events[0]["text"] is None and events[0]["error"] == deck_views.SIDE, events
    assert wanted == "" and not [e for e in log if e[0] in ("notch", "pointer")], log


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    fails = 0
    for fn in tests:
        try:
            fn()
            print(f"ok   {fn.__name__}")
        except Exception as exc:                          # noqa: BLE001
            fails += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\nPPTX-DECK-VIEW {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
