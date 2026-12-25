"""
test_pptx_direction.py — every PowerPoint deck is shown left-to-right, whatever direction it was saved with (1.10.3).

    python legacy/test_pptx_direction.py

Reported (2026-12-22): decks arrive made in Hebrew or in English, each with its own direction stored inside,
and a right-to-left deck reverses the clicker (forward goes back). Measured the same day on PowerPoint 16:
switching the open deck's LayoutDirection to right-to-left changed what the clicker did. The property is the
direction of PowerPoint's interface, not of the slide text.

No PowerPoint is started: the application, the deck and the slideshow are stand-ins that record what
_open_pptx does to them.

  D1  A deck saved right-to-left is left-to-right by the time the slideshow starts.
  D2  A deck that is already left-to-right is not written to.
  D3  A PowerPoint that refuses the direction does not stop the show from starting.
"""
from __future__ import annotations

import os
import sys
import types

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))

import player  # noqa: E402

LEFT_TO_RIGHT, RIGHT_TO_LEFT = 1, 2      # ppDirectionLeftToRight, ppDirectionRightToLeft


class Deck:
    """A stand-in presentation: remembers every direction it is given and the one it had when the show ran."""

    def __init__(self, direction, refuses=False):
        self._direction = direction
        self._refuses = refuses
        self.writes = []
        self.direction_when_show_ran = None
        self.SlideShowSettings = types.SimpleNamespace(ShowType=0, ShowPresenterView=0, DisplayMonitor=0,
                                                       Run=self._run)
        self.SlideShowWindow = types.SimpleNamespace(View=types.SimpleNamespace(CurrentShowPosition=1))
        self.Slides = types.SimpleNamespace(Count=3)

    @property
    def LayoutDirection(self):
        return self._direction

    @LayoutDirection.setter
    def LayoutDirection(self, value):
        if self._refuses:
            raise RuntimeError("PowerPoint refused the direction")
        self.writes.append(value)
        self._direction = value

    def _run(self):
        self.direction_when_show_ran = self._direction
        return types.SimpleNamespace(HWND=0x2001)


def open_deck(deck):
    """Run the real _open_pptx against the stand-in deck; return the events it emitted."""
    events = []
    app = types.SimpleNamespace(Visible=False, Presentations=types.SimpleNamespace(Open=lambda *a: deck))
    saved = {name: getattr(player, name) for name in
             ("_get_pptx_app", "_do_close_pptx", "_set_pptx_presenter_view_registry", "_arrange_pptx_windows",
              "_emit", "_pptx_presenter_view")}
    player._get_pptx_app = lambda: app
    player._do_close_pptx = lambda: None
    player._set_pptx_presenter_view_registry = lambda _on: None
    player._arrange_pptx_windows = lambda *a: None
    player._emit = lambda kind, **kw: events.append(kind)
    player._pptx_presenter_view = True
    try:
        player._open_pptx(os.path.join(HERE, "deck.pptx"))
    finally:
        for name, value in saved.items():
            setattr(player, name, value)
    return events


def test_d1_right_to_left_deck_is_shown_left_to_right():
    deck = Deck(RIGHT_TO_LEFT)
    open_deck(deck)
    assert deck.direction_when_show_ran == LEFT_TO_RIGHT, \
        f"the show started with direction {deck.direction_when_show_ran}"


def test_d2_left_to_right_deck_is_not_written_to():
    deck = Deck(LEFT_TO_RIGHT)
    open_deck(deck)
    assert deck.writes == [], f"an already left-to-right deck was given {deck.writes}"
    assert deck.direction_when_show_ran == LEFT_TO_RIGHT


def test_d3_show_still_starts_when_powerpoint_refuses_the_direction():
    deck = Deck(RIGHT_TO_LEFT, refuses=True)
    events = open_deck(deck)
    assert deck.direction_when_show_ran is not None, "the show never started"
    assert "open_done" in events and "open_failed" not in events, f"events: {events}"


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
    print(f"\nPPTX-DIRECTION {'PASS' if not fails else 'FAIL'}: {len(tests) - fails}/{len(tests)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
