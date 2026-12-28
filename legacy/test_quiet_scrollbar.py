"""
test_quiet_scrollbar.py — a scrollbar shows its thumb only while there is something to scroll (1.14.0), also
when the last thing the list said about itself was a passing state (1.16.0).

    python legacy/test_quiet_scrollbar.py      (opens the real window)

Seen 2026-12-27 with the window built at the screen's scaling from the start (test_window_start.py): while the
window was being laid out the queue said once that only 64 % of it was in view, and never said that all of it
was in view a moment later. The thumb stayed, a grey bar the height of an empty queue. Until then the resize
of the whole window that followed every start had covered this up.

  1. The list reports part of itself in view, then says nothing more, while all of it is in view: the thumb
     goes within a second.
  2. A queue that really is longer than the window keeps its thumb.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ui  # noqa: E402
from test_layout import close, make, pump, settle  # noqa: E402
from testkit import run_tests  # noqa: E402


def wait(u, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        pump(u, 1)
        time.sleep(0.02)


def thumb_shown(scrollable) -> bool:
    return scrollable._scrollbar.cget("button_color") == ui.COLORS["border"]


def test_a_passing_report_does_not_leave_the_thumb():
    u, _c = make()
    try:
        settle(u, 1900, 990)
        canvas = u._scroll._parent_canvas
        assert canvas.yview() == (0.0, 1.0) and not thumb_shown(u._scroll), canvas.yview()
        u._root.tk.call(canvas.cget("yscrollcommand"), 0.0, 0.637)     # what the queue said during the layout
        assert thumb_shown(u._scroll)
        wait(u, 1.5)
        assert canvas.yview() == (0.0, 1.0)
        assert not thumb_shown(u._scroll), "everything is in view and the thumb is still there"
    finally:
        close(u)


def test_a_long_queue_keeps_its_thumb():
    u, _c = make()
    try:
        for i in range(40):
            u._playlist.add(f"C:/decks/{i + 10} More {i + 10}.pptx")
        u.refresh()
        settle(u, 1900, 990)
        canvas = u._scroll._parent_canvas
        assert canvas.yview()[1] < 1.0, canvas.yview()
        wait(u, 1.5)
        assert thumb_shown(u._scroll), "a queue longer than the window lost its thumb"
    finally:
        close(u)


if __name__ == "__main__":
    sys.exit(run_tests(globals(), sys.argv[1:], "QUIET-SCROLLBAR"))
