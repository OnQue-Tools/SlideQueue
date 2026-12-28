"""
test_pptx_warm.py — PowerPoint is started as soon as a PowerPoint deck is in the queue (1.16.0, Windows).

    python legacy/test_pptx_warm.py

Reported 2026-12-27: "On the Windows, it takes too long to throw the app windows." Measured on the PC that
day (two screens, Presenter View, a small deck): the first PowerPoint deck after SlideQueue starts had its
slide on the output screen after 5.4 s and was LIVE after 9.5 s, against 0.7 s and 2.6 s for the next ones.
PowerPoint was started only at that first Arm, and starting it took 5 of those seconds.

Starting PowerPoint ahead did not help by itself, and this was the larger part of it: whenever a deck was
closed (and before every deck is opened) SlideQueue tried to hide PowerPoint. PowerPoint refuses ("Hiding the
application window is not allowed"), and SlideQueue took the refusal for a PowerPoint that had died and let go
of it. Let go of, a PowerPoint that has shown nothing yet quits (2.5 s, measured with PowerPoint alone), so the
first deck started PowerPoint a second time; one that has shown a deck stays open, empty, and is never quit
when SlideQueue closes. Also found: closing SlideQueue did not wait for the worker that quits PowerPoint.

No PowerPoint is started here: the worker's queue and PowerPoint are stand-ins.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import player  # noqa: E402
from testkit import run_tests  # noqa: E402


class App:
    """A stand-in PowerPoint: *others* is how many presentations are open in it that are not SlideQueue's."""

    def __init__(self, others: int = 0):
        object.__setattr__(self, "log", [])
        object.__setattr__(self, "Presentations", type("P", (), {"Count": others})())

    def __setattr__(self, name, value):
        self.log.append(f"set {name}={value}")
        if name == "Visible" and not value:                        # what PowerPoint answers, word for word
            raise RuntimeError("Application.Visible : Invalid request.  Hiding the application window is "
                               "not allowed.")
        object.__setattr__(self, name, value)

    def Quit(self):
        time.sleep(self.quit_takes)                                # PowerPoint takes a moment to go
        self.log.append("quit")

    quit_takes = 0.0


class Rig:
    """player with its worker run inline and PowerPoint replaced by *app* (None: it cannot be started)."""

    def __init__(self, app=None):
        self.app, self.started = app, 0
        self._saved = {n: getattr(player, n) for n in ("_enqueue_pptx", "_get_pptx_app", "_pptx_app",
                                                       "_pptx_presentation", "_warm_seen")}
        player._enqueue_pptx = lambda fn: fn()
        player._get_pptx_app = self._get
        player._pptx_app = None
        player._pptx_presentation = None
        player._warm_seen = 0

    def _get(self):
        self.started += 1
        if self.app is None:
            raise RuntimeError("Invalid class string")            # no PowerPoint on this PC
        player._pptx_app = self.app
        return self.app

    def close(self):
        for name, value in self._saved.items():
            setattr(player, name, value)


def test_powerpoint_is_started_when_a_powerpoint_deck_is_in_the_queue():
    r = Rig(App())
    try:
        player.queue_holds(0)
        assert r.started == 0, "no PowerPoint deck: PowerPoint is not started"
        player.queue_holds(1)
        assert r.started == 1, r.started
        for _ in range(5):                                         # every state the core publishes
            player.queue_holds(1)
        assert r.started == 1, "an unchanged queue asks nothing of PowerPoint"
        player.queue_holds(2)                                      # one more: PowerPoint may have been closed
        assert r.started == 2, r.started
        player.queue_holds(0)
        player.queue_holds(1)
        assert r.started == 3, r.started
    finally:
        r.close()


def test_warming_never_shows_or_hides_powerpoint():
    """The PowerPoint found may be the operator's own, with their work open: its window is left as it is."""
    app = App(others=1)
    r = Rig(app)
    try:
        player.queue_holds(1)
        assert r.started == 1 and app.log == [], app.log
    finally:
        r.close()


def test_no_powerpoint_on_this_pc_is_not_an_error():
    r = Rig(None)
    try:
        player.queue_holds(1)                                      # must not raise
        assert r.started == 1
    finally:
        r.close()


def test_closing_a_deck_keeps_hold_of_powerpoint():
    """Before and after every deck: PowerPoint is not asked to hide (it refuses), and SlideQueue keeps it."""
    app = App(others=0)
    r = Rig(app)
    try:
        player.queue_holds(1)                                      # started for the queue, nothing shown yet
        player._do_close_pptx()                                    # what opening the first deck begins with
        assert player._pptx_app is app, "SlideQueue let go of PowerPoint: it quits, and is started again"
        assert app.log == [], app.log
    finally:
        r.close()


def test_a_powerpoint_that_is_gone_is_let_go():
    class Gone:
        @property
        def Presentations(self):
            raise RuntimeError("The RPC server is unavailable.")
    r = Rig(App())
    try:
        player._pptx_app = Gone()
        player._do_close_pptx()
        assert player._pptx_app is None
    finally:
        r.close()


def test_quitting_quits_a_powerpoint_that_holds_nothing_else():
    app = App(others=0)
    r = Rig(app)
    try:
        player.queue_holds(1)
        player._do_quit_pptx()
        assert app.log[-1:] == ["quit"] and player._pptx_app is None, app.log
    finally:
        r.close()


def test_quitting_leaves_a_powerpoint_with_other_work_open():
    """SlideQueue started PowerPoint for the queue, or found it running; the operator has a presentation of
    their own open in it. Closing SlideQueue must not close that."""
    app = App(others=1)
    r = Rig(app)
    try:
        player.queue_holds(1)
        player._do_quit_pptx()
        assert "quit" not in app.log and player._pptx_app is None, app.log
    finally:
        r.close()


def test_the_app_tells_the_player_what_the_queue_holds():
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    assert 'player.queue_holds(self._playlist.count("pptx"))' in src, "main.py does not pass the queue on"
    from playlist import Playlist
    pl = Playlist(platform="win32")
    assert pl.count("pptx") == 0
    pl.add(r"C:\decks\1 Welcome.pptx")
    pl.add(r"C:\decks\2 Plan.pdf")
    pl.add(r"C:\decks\3 Old.ppt")
    assert pl.count("pptx") == 2 and pl.count("pdf") == 1


def test_closing_slidequeue_waits_until_powerpoint_is_quit():
    """The real worker thread: shutdown() asked without a wait still comes back only after the quit."""
    saved = {n: getattr(player, n) for n in ("_pptx_app", "_pptx_presentation", "_pv_stop")}
    app = App(others=0)
    object.__setattr__(app, "quit_takes", 0.4)
    try:
        player._enqueue_pptx(lambda: None)                         # the worker runs, as after any deck
        player._pptx_app, player._pptx_presentation = app, None
        player.shutdown()
        assert "quit" in app.log, "SlideQueue would end while PowerPoint is still open: " + str(app.log)
    finally:
        for name, value in saved.items():
            setattr(player, name, value)


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "PPTX-WARM"))
